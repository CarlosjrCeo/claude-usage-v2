"""How full the context window of each open Claude Code conversation is.

Claude Code keeps one ``~/.claude/sessions/<pid>.json`` per running
conversation and removes it on a normal exit; the conversation itself is
``~/.claude/projects/<proj>/<sessionId>.jsonl``, where every reply records
the tokens its request carried. Together they say which conversations are
open and how much context each one holds, with no API call.

Pure module: filesystem reads only, no GUI, no threads.
"""

from __future__ import annotations

import glob
import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any, NamedTuple

from claude_usage.jsonl_tail import JsonlTail

# A killed terminal leaves its session file behind, and the pid can't settle
# it: the widget may run on Windows while the pids belong to WSL. So a
# conversation nobody touched for this long is taken as closed.
SESSION_MAX_IDLE_SECONDS = 4 * 3600
MAX_CONTEXT_ROWS = 3

_LARGE_WINDOW = 1_000_000
_SMALL_WINDOW = 200_000
# First (major, minor) of each family with the large window.
# https://platform.claude.com/docs/en/build-with-claude/context-windows
_LARGE_SINCE = {
    "fable": (5, 0),
    "mythos": (5, 0),
    "opus": (4, 6),
    "sonnet": (4, 6),
    "haiku": (5, 5),
}
# The minor version is one or two digits; eight are a release date.
_MODEL_RE = re.compile(r"^claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?(?![\d])")
_CLAUDE_3_RE = re.compile(r"^claude-3-(?:\d-)?(?:opus|sonnet|haiku)\b")


@dataclass(frozen=True)
class ContextRow:
    """One conversation's bar on the OSD."""

    label: str
    used_tokens: int
    window_tokens: int | None  # None: unknown model, so no percentage
    estimated: bool = False    # just compacted, no reply yet

    @property
    def pct(self) -> float | None:
        if not self.window_tokens:
            return None
        return max(0.0, min(1.0, self.used_tokens / self.window_tokens))

    @property
    def detail(self) -> str:
        used = ("~" if self.estimated else "") + format_tokens(self.used_tokens)
        if not self.window_tokens:
            return used
        return f"{used} / {format_tokens(self.window_tokens)}"


class _Mark(NamedTuple):
    """What a transcript line says about the context size."""

    model: str            # "" on a compaction, which doesn't name one
    tokens: int | None    # None: compacted to an unknown size


class _Session(NamedTuple):
    session_id: str
    project: str
    name: str
    started: float
    active: float
    transcript: str


def context_window_for(model: str) -> int | None:
    """Context window of *model* in tokens, or None when it isn't known."""
    if model.startswith("claude-") and model.endswith("[1m]"):
        return _LARGE_WINDOW
    if model.startswith("claude-mythos-preview"):
        return _LARGE_WINDOW
    if _CLAUDE_3_RE.match(model):
        return _SMALL_WINDOW
    m = _MODEL_RE.match(model)
    if m is None or m.group(1) not in _LARGE_SINCE:
        return None
    version = (int(m.group(2)), int(m.group(3) or 0))
    return _LARGE_WINDOW if version >= _LARGE_SINCE[m.group(1)] else _SMALL_WINDOW


def format_tokens(n: int) -> str:
    """Short token count, rounded down: ``950``, ``63k``, ``1M``."""
    if n >= 1_000_000:
        return f"{n // 100_000 / 10:g}M"
    if n >= 1000:
        return f"{n // 1000}k"
    return str(n)


def _extract_mark(entry: dict) -> _Mark | None:
    if entry.get("type") == "system" and entry.get("subtype") == "compact_boundary":
        meta = entry.get("compactMetadata")
        post = meta.get("postTokens") if isinstance(meta, dict) else None
        return _Mark("", post if isinstance(post, int) and post > 0 else None)
    msg = entry.get("message")
    # Subagents have a context of their own.
    if entry.get("isSidechain") or not isinstance(msg, dict) or msg.get("role") != "assistant":
        return None
    usage, model = msg.get("usage"), msg.get("model")
    if not isinstance(usage, dict) or not isinstance(model, str) or model == "<synthetic>":
        return None
    try:
        # Same sum as Claude Code's own percentage: output isn't counted
        # until the next request sends it back as input.
        tokens = sum(int(usage.get(key) or 0) for key in (
            "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    except (TypeError, ValueError):
        return None
    # A failed request reports no usage and says nothing about the context.
    return _Mark(model, tokens) if tokens > 0 else None


# Each transcript line is decoded once, when it is appended.
_TAIL = JsonlTail(_extract_mark)


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def _load_session(path: str, projects_dir: str) -> _Session | None:
    """The interactive conversation a session file describes, or None."""
    try:
        with open(path, encoding="utf-8") as f:
            data: Any = json.load(f)
        if data["kind"] != "interactive":
            return None
        session_id, cwd = str(data["sessionId"]), str(data["cwd"] or "")
        started = float(data["startedAt"]) / 1000
        updated = float(data.get("updatedAt") or 0) / 1000
    except (OSError, ValueError, KeyError, TypeError):
        return None  # unreadable, or caught half-written: next scan gets it
    # `/cd` can leave the conversation under two project folders.
    found = glob.glob(os.path.join(glob.escape(projects_dir), "*", glob.escape(session_id) + ".jsonl"))
    if not found:
        return None
    transcript = max(found, key=_mtime)
    return _Session(
        session_id=session_id,
        project=re.split(r"[\\/]", cwd.rstrip("\\/"))[-1] or "Context",
        name=str(data.get("name") or "").strip(),
        started=started,
        # The session file alone can go quiet during a very long turn.
        active=max(updated, _mtime(transcript)),
        transcript=transcript,
    )


def _context_of(transcript: str) -> tuple[int, str, bool] | None:
    """``(tokens, model, estimated)`` now, or None when there's no telling."""
    marks = _TAIL.records(transcript)
    if not marks or marks[-1].tokens is None:
        return None
    last = marks[-1]
    model = next((m.model for m in reversed(marks) if m.model), "")
    return last.tokens, model, not last.model


def scan_context_rows(claude_dir: str, now: float | None = None) -> list[ContextRow]:
    """Rows for the open conversations used most recently, oldest first.

    At most :data:`MAX_CONTEXT_ROWS`, ordered by when each was opened so the
    bars don't trade places as the user moves between conversations.
    """
    now_ts = now if now is not None else time.time()
    projects_dir = os.path.join(claude_dir, "projects")

    # Keyed by conversation: resuming one whose terminal was killed leaves two
    # session files for it.
    sessions: dict[str, _Session] = {}
    for path in glob.glob(os.path.join(glob.escape(claude_dir), "sessions", "*.json")):
        sess = _load_session(path, projects_dir)
        if sess is None or now_ts - sess.active > SESSION_MAX_IDLE_SECONDS:
            continue
        known = sessions.get(sess.session_id)
        if known is None or sess.started > known.started:
            sessions[sess.session_id] = sess

    shown = []
    for sess in sorted(sessions.values(), key=lambda s: s.active, reverse=True):
        context = _context_of(sess.transcript)
        if context is not None:
            shown.append((sess, context))
        if len(shown) == MAX_CONTEXT_ROWS:
            break
    _TAIL.forget_untouched()

    shown.sort(key=lambda item: item[0].started)
    # Over every open conversation: one without a bar is still a candidate
    # when the user reads a bare project name.
    per_project = Counter(sess.project for sess in sessions.values())
    return [
        ContextRow(
            label=(sess.name if per_project[sess.project] > 1 else "") or sess.project,
            used_tokens=tokens,
            window_tokens=context_window_for(model),
            estimated=estimated,
        )
        for sess, (tokens, model, estimated) in shown
    ]


__all__ = [
    "MAX_CONTEXT_ROWS",
    "SESSION_MAX_IDLE_SECONDS",
    "ContextRow",
    "context_window_for",
    "format_tokens",
    "scan_context_rows",
]
