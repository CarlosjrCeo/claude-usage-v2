"""Tests for claude_usage.context_window: which conversations are open and
how full each one's context window is."""

from __future__ import annotations

import json
import os

import pytest

from claude_usage.context_window import (
    SESSION_MAX_IDLE_SECONDS,
    ContextRow,
    context_window_for,
    format_tokens,
    scan_context_rows,
)

NOW = 1_796_900_000.0
LONG_AGO = NOW - SESSION_MAX_IDLE_SECONDS - 60


def session(tmp, sid, cwd="/home/u/proj", started=NOW - 600, updated=NOW,
            name="", kind="interactive", pid=1):
    path = tmp / "sessions" / f"{pid}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        "pid": pid, "sessionId": sid, "cwd": cwd, "kind": kind, "name": name,
        "startedAt": int(started * 1000), "updatedAt": int(updated * 1000),
    }), encoding="utf-8")


def transcript(tmp, sid, lines, project="p", mtime=NOW):
    path = tmp / "projects" / project / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    os.utime(path, (mtime, mtime))


def reply(tokens, model="claude-opus-5-5", **extra):
    fresh, written = min(tokens, 3), min(max(tokens - 3, 0), 1000)
    return {
        "type": "assistant",
        "message": {"role": "assistant", "model": model, "usage": {
            "input_tokens": fresh,
            "cache_creation_input_tokens": written,
            "cache_read_input_tokens": tokens - fresh - written,
            "output_tokens": 999,
        }},
        **extra,
    }


def compact(post):
    return {"type": "system", "subtype": "compact_boundary",
            "compactMetadata": {"trigger": "manual", "postTokens": post}}


def scan(tmp):
    return scan_context_rows(str(tmp), now=NOW)


@pytest.mark.parametrize("model,window", [
    ("claude-opus-5-5", 1_000_000), ("claude-fable-5-2", 1_000_000),
    ("claude-mythos-preview", 1_000_000), ("claude-opus-4-6", 1_000_000),
    ("claude-sonnet-4-6", 1_000_000), ("claude-haiku-5-5", 1_000_000),
    ("claude-opus-5", 1_000_000), ("claude-opus-4-5[1m]", 1_000_000),
    ("claude-opus-4-5-20251101", 200_000), ("claude-opus-4-20250514", 200_000),
    ("claude-haiku-4-5-20251001", 200_000), ("claude-3-5-sonnet-20241022", 200_000),
    ("claude-newfamily-1", None), ("gpt-5", None), ("", None),
])
def test_context_window_for(model, window):
    assert context_window_for(model) == window


def test_format_tokens():
    assert [format_tokens(n) for n in (950, 63_077, 206_060, 999_999, 1_000_000)] == \
        ["950", "63k", "206k", "999k", "1M"]


def test_row_text_and_pct():
    row = ContextRow("a", 206_060, 1_000_000)
    assert (row.detail, int(row.pct * 100)) == ("206k / 1M", 20)
    assert ContextRow("a", 22_794, 1_000_000, estimated=True).detail == "~22k / 1M"
    unknown = ContextRow("a", 206_060, None)
    assert (unknown.detail, unknown.pct) == ("206k", None)
    assert ContextRow("a", 250_000, 200_000).pct == 1.0


def test_last_reply_wins(tmp_path):
    session(tmp_path, "s", cwd="/home/u/api-server")
    transcript(tmp_path, "s", [reply(50_000), reply(63_077)])
    assert scan(tmp_path) == [ContextRow("api-server", 63_077, 1_000_000)]


def test_ignores_subagent_synthetic_and_empty_replies(tmp_path):
    session(tmp_path, "s")
    transcript(tmp_path, "s", [
        reply(63_077), reply(9_000, isSidechain=True),
        reply(5, model="<synthetic>"), reply(0),
    ])
    assert [r.used_tokens for r in scan(tmp_path)] == [63_077]


def test_compaction_is_an_estimate_until_next_reply(tmp_path):
    session(tmp_path, "s")
    lines = [reply(206_060), compact(22_794)]
    transcript(tmp_path, "s", lines)
    assert scan(tmp_path) == [ContextRow("proj", 22_794, 1_000_000, estimated=True)]
    transcript(tmp_path, "s", lines + [reply(66_000)])
    assert scan(tmp_path) == [ContextRow("proj", 66_000, 1_000_000)]


def test_compaction_without_post_tokens_hides_row(tmp_path):
    # The old number is known to be wrong, so no bar beats a stale one.
    session(tmp_path, "s")
    transcript(tmp_path, "s", [
        reply(206_060),
        {"type": "system", "subtype": "compact_boundary", "compactMetadata": {}},
    ])
    assert scan(tmp_path) == []


def test_unknown_model_has_no_window(tmp_path):
    session(tmp_path, "s")
    transcript(tmp_path, "s", [reply(63_077, model="claude-newfamily-1")])
    assert scan(tmp_path) == [ContextRow("proj", 63_077, None)]


def test_only_open_interactive_recent(tmp_path):
    session(tmp_path, "good", cwd="/w/good", pid=1)
    session(tmp_path, "headless", cwd="/w/headless", kind="print", pid=2)
    session(tmp_path, "stale", cwd="/w/stale", updated=LONG_AGO, pid=3)
    for sid in ("good", "headless", "closed"):
        transcript(tmp_path, sid, [reply(10_000)])
    transcript(tmp_path, "stale", [reply(10_000)], mtime=LONG_AGO)
    assert [r.label for r in scan(tmp_path)] == ["good"]


def test_long_turn_stays_visible(tmp_path):
    session(tmp_path, "s", updated=LONG_AGO)
    transcript(tmp_path, "s", [reply(10_000)], mtime=NOW)
    assert len(scan(tmp_path)) == 1


def test_three_most_recent_in_opening_order(tmp_path):
    for n, idle in ((1, 30), (2, 900), (3, 20), (4, 10)):
        session(tmp_path, f"s{n}", cwd=f"/w/p{n}", started=NOW - 5000 + n,
                updated=NOW - idle, pid=10 - n)
        transcript(tmp_path, f"s{n}", [reply(10_000)], mtime=NOW - idle)
    assert [r.label for r in scan(tmp_path)] == ["p1", "p3", "p4"]


def test_same_project_uses_conversation_name(tmp_path):
    session(tmp_path, "a", cwd="/w/site", name="Fix bug", started=NOW - 20, pid=1)
    session(tmp_path, "b", cwd="/w/site", name="", started=NOW - 10, pid=2)
    transcript(tmp_path, "a", [reply(10_000)])
    transcript(tmp_path, "b", [reply(20_000)])
    assert [r.label for r in scan(tmp_path)] == ["Fix bug", "site"]


def test_no_reply_yet_is_hidden(tmp_path):
    session(tmp_path, "s")
    transcript(tmp_path, "s", [])
    assert scan(tmp_path) == []


def test_missing_claude_dir(tmp_path):
    assert scan(tmp_path / "nope") == []


def test_duplicate_session_files_give_one_row(tmp_path):
    # A killed terminal leaves its file behind; resuming adds a second one.
    session(tmp_path, "s", updated=LONG_AGO, pid=1)
    session(tmp_path, "s", pid=2)
    transcript(tmp_path, "s", [reply(10_000)])
    assert len(scan(tmp_path)) == 1


def test_bad_session_file_is_skipped(tmp_path):
    session(tmp_path, "s", cwd="/w/good", pid=9)
    transcript(tmp_path, "s", [reply(10_000)])
    for i, text in enumerate((
        '{"pid": 1', "[]", "{}",
        '{"sessionId": "s2", "kind": "interactive", "cwd": null, "startedAt": "x"}',
    )):
        (tmp_path / "sessions" / f"bad{i}.json").write_text(text, encoding="utf-8")
    transcript(tmp_path, "s2", [{"type": "assistant", "message": {
        "role": "assistant", "model": None, "usage": {"input_tokens": "x"}}}])
    assert [r.label for r in scan(tmp_path)] == ["good"]


def test_moved_transcript_newest_wins(tmp_path):
    session(tmp_path, "s")
    transcript(tmp_path, "s", [reply(10_000)], project="old", mtime=NOW - 60)
    transcript(tmp_path, "s", [reply(20_000)], project="new", mtime=NOW)
    assert [r.used_tokens for r in scan(tmp_path)] == [20_000]


def test_project_name_is_ambiguous_even_if_its_twin_has_no_bar(tmp_path):
    for n, cwd, idle in ((1, "/w/site", 10), (2, "/w/b", 20), (3, "/w/c", 30), (4, "/w/site", 900)):
        session(tmp_path, f"s{n}", cwd=cwd, name=f"chat {n}", started=NOW - 5000 + n,
                updated=NOW - idle, pid=n)
        transcript(tmp_path, f"s{n}", [reply(10_000)], mtime=NOW - idle)
    assert [r.label for r in scan(tmp_path)] == ["chat 1", "b", "c"]
