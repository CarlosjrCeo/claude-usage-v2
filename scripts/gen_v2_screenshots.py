#!/usr/bin/env python3
"""Render the README images of the v2 features, offscreen.

Every number and name here is made up: unlike ``gen_screenshots.py``, nothing
is read from the account or from ``~/.claude``.

Run from the repo root:
    .venv/bin/python scripts/gen_v2_screenshots.py
"""

from __future__ import annotations

import os
import sys
import time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication

from claude_usage.collector import UsageStats
from claude_usage.config import DEFAULT_CONFIG
from claude_usage.context_window import ContextRow
from claude_usage.live_stream import LiveActivity
from claude_usage.overlay import UsageOverlay
from claude_usage.ticker import TickerItem
from claude_usage.widget import ClaudeUsageApp, ContextPoller

OUTPUT_DIR = os.path.join(REPO_ROOT, "screenshots")
NOW = int(time.time())
ROWS = [
    ContextRow("web-shop", 206_060, 1_000_000),
    ContextRow("api-server", 648_000, 1_000_000),
    ContextRow("docs", 22_794, 1_000_000, estimated=True),
]


def _stats() -> UsageStats:
    turns = [("Bash", 0.0342, 156), ("Read", 0.0891, 412), ("Edit", 0.1243, 780),
             ("Write", 0.2054, 2571), ("", 0.1604, 306), ("Read+2", 0.2873, 1840)]
    return UsageStats(
        session_utilization=0.24, session_reset=NOW + 3 * 3600 + 120,
        weekly_utilization=0.51, weekly_reset=NOW + 3 * 86400,
        active_subagent_count=2,
        live_activity=LiveActivity(True, 6200.0, 31_000, float(NOW)),
        ticker_items=[
            TickerItem(ts=float(NOW - i * 30), msg_id=f"demo_{i}", cost_usd=cost,
                       tool=tool, output_tokens=out, model="claude-opus-5-5")
            for i, (tool, cost, out) in enumerate(turns)
        ],
    )


def _wallpaper(w: int, h: int) -> QPixmap:
    """A dark, rounded backdrop: nord-red has no background of its own."""
    pix = QPixmap(w, h)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, w, h, 16, 16)
    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0, QColor("#1b2130"))
    grad.setColorAt(1, QColor("#0c0f16"))
    p.fillPath(path, grad)
    p.end()
    return pix


def _shoot(name: str, rows: list[ContextRow], scale: float = 2.0, **config) -> None:
    ov = UsageOverlay({"osd_opacity": 1.0, "osd_scale": scale, **config})
    ov.update_stats(_stats())
    ov.set_context_rows(rows)
    ov._ticker_offset = 260.0 * scale
    shot = QPixmap(ov.size())
    shot.fill(Qt.transparent)
    ov.render(shot, QPoint(0, 0))
    if config["theme"] == "nord-red":
        backdrop = _wallpaper(shot.width(), shot.height())
        p = QPainter(backdrop)
        p.drawPixmap(0, 0, shot)
        p.end()
        shot = backdrop
    shot.save(os.path.join(OUTPUT_DIR, name))


def _shoot_menu(app: QApplication) -> None:
    for method in ("_refresh_async", "_check_update", "_persist_config"):
        setattr(ClaudeUsageApp, method, lambda self: None)
    ContextPoller.start = lambda self: None
    widget = ClaudeUsageApp({
        **DEFAULT_CONFIG, "theme": "nord", "accent_color": "#22c55e", "osd_total_opacity": 0.7})
    widget._apply_stats(_stats())
    widget._sync_menu_state()
    shots = []
    for menu in (widget._context_menu, widget._accent_menu):
        menu.popup(QPoint(0, 0))
        app.processEvents()
        shots.append(menu.grab())
    gap = 14
    out = QPixmap(sum(s.width() for s in shots) + gap, max(s.height() for s in shots))
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, shots[0])
    p.drawPixmap(shots[0].width() + gap, 0, shots[1])
    p.end()
    out.save(os.path.join(OUTPUT_DIR, "v2-menu.png"))


def main() -> int:
    app = QApplication([])
    _shoot("v2-context-bars.png", ROWS, theme="nord")
    _shoot("v2-context-gauge.png", ROWS, theme="nord-red", osd_view_mode="gauge")
    _shoot("osd-nord-red.png", [], 1.0, theme="nord-red")
    _shoot("osd-gauge-nord-red.png", [], 1.0, theme="nord-red", osd_view_mode="gauge")
    _shoot_menu(app)
    print(f"Saved to {OUTPUT_DIR}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
