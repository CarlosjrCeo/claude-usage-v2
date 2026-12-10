"""The per-conversation context bars on the OSD.

Uses Qt's offscreen platform so the tests run headless on CI.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

import claude_usage.overlay as overlay_module
from claude_usage.collector import UsageStats
from claude_usage.context_window import ContextRow
from claude_usage.overlay import (
    SCOPED_ROW_HEIGHT,
    VIEW_MODE_BARS,
    VIEW_MODE_GAUGE,
    UsageOverlay,
)
from claude_usage.skins import SKIN_MODULES
from claude_usage.themes import THEMES

_app = QApplication.instance() or QApplication([])

A = ContextRow("web-shop", 206_060, 1_000_000)
B = ContextRow("api-server", 63_077, 1_000_000)
NORD = THEMES["nord"]


def _image(ov: UsageOverlay) -> QImage:
    img = QImage(ov.size(), QImage.Format_ARGB32)
    img.fill(0)
    ov.render(img, QPoint(0, 0))
    return img


def _bar_colour(img: QImage, row: int, x: int = 22) -> str:
    """Colour inside the bar of context row *row*, below Session and Weekly."""
    return QColor(img.pixel(x, 26 + SCOPED_ROW_HEIGHT * (2 + row) + 14 + 3)).name()


def test_each_row_adds_one_row_height():
    ov = UsageOverlay({"theme": "nord"})
    base = ov.height()
    ov.set_context_rows([A, B])
    assert ov.height() == base + 2 * SCOPED_ROW_HEIGHT
    ov.set_context_rows([])
    assert ov.height() == base


def test_toggle_hides_and_restores_rows():
    ov = UsageOverlay({"theme": "nord"})
    base = ov.height()
    ov.set_context_rows([A])
    ov.set_context_enabled(False)
    assert ov.height() == base
    assert not ov.is_context_enabled()
    ov.set_context_enabled(True)
    assert ov.height() == base + SCOPED_ROW_HEIGHT


def test_config_starts_disabled():
    ov = UsageOverlay({"theme": "nord", "show_context": False})
    base = ov.height()
    ov.set_context_rows([A])
    assert ov.height() == base


@pytest.mark.parametrize("theme", sorted(SKIN_MODULES))
def test_skins_unchanged(theme):
    ov = UsageOverlay({"theme": theme})
    ov.update_stats(UsageStats(session_utilization=0.24, weekly_utilization=0.7))
    size, before = ov.size(), _image(ov)
    ov.set_context_rows([A, B])
    assert ov.size() == size
    assert _image(ov) == before


def test_rows_follow_a_view_or_theme_switch():
    ov = UsageOverlay({"theme": "nord"})
    base = ov.height()
    ov.set_context_rows([A])
    ov.set_view_mode(VIEW_MODE_GAUGE)
    ov.set_view_mode(VIEW_MODE_BARS)
    assert ov.height() == base + SCOPED_ROW_HEIGHT
    ov.set_theme("terminal")
    ov.set_theme("nord")
    assert ov.height() == base + SCOPED_ROW_HEIGHT


def test_rows_paint_threshold_colours():
    ov = UsageOverlay({"theme": "nord"})
    ov.set_context_rows([ContextRow("x", n, 1_000_000) for n in (200_000, 600_000, 850_000)])
    img = _image(ov)
    assert [_bar_colour(img, i) for i in range(3)] == \
        [NORD["bar_blue"], NORD["warn"], NORD["crit"]]


def test_unknown_window_draws_empty_track():
    ov = UsageOverlay({"theme": "nord"})
    ov.set_context_rows([ContextRow("x", 206_060, None)])
    img = _image(ov)
    empty = _bar_colour(img, -1)  # Weekly, at 0%
    assert {_bar_colour(img, 0, x) for x in range(20, ov.width() - 20)} == {empty}


def _row_texts(ov: UsageOverlay, **kwargs) -> list[tuple[float, float, str]]:
    """``(left, right, text)`` of everything _draw_row writes."""
    img = QImage(400, 100, QImage.Format_ARGB32)
    calls = []

    class Recorder(QPainter):
        def drawText(self, pos: QPointF, text: str) -> None:
            calls.append((pos.x(), pos.x() + self.fontMetrics().horizontalAdvance(text), text))

    p = Recorder(img)
    ov._draw_row(p, 10, 260, 14, 232, 6, 3, 10, 7.5, **kwargs)
    p.end()
    return calls


def test_long_label_does_not_overlap_numbers():
    ov = UsageOverlay({"theme": "nord"})
    texts = {t: (left, right) for left, right, t in _row_texts(
        ov, label="a" * 60, pct=0.2, reset_label="206k / 1M", elide=True)}
    label = next(t for t in texts if t.startswith("a"))
    assert label.endswith("…")
    assert texts[label][1] < texts["206k / 1M"][0]


def test_unknown_window_shows_no_percentage():
    ov = UsageOverlay({"theme": "nord"})
    texts = _row_texts(ov, label="x", pct=None, reset_label="206k", elide=True)
    assert sorted(t for _, _, t in texts) == ["206k", "x"]
    assert max(right for _, right, _ in texts) == pytest.approx(260 - 14)


def test_minimized_tooltip_lists_conversations():
    ov = UsageOverlay({"theme": "nord"})
    ov.toggle_minimized()
    ov.set_context_rows([A, ContextRow("x", 206_060, None)])
    lines = ov.toolTip().splitlines()
    assert "web-shop: 20% · 206k / 1M" in lines
    assert "x: 206k" in lines


def test_unchanged_rows_do_not_repaint():
    ov = UsageOverlay({"theme": "nord"})
    ov.set_context_rows([A])
    ov._render_static_layer()
    layer = ov._static_layer
    ov.set_context_rows([ContextRow("web-shop", 206_060, 1_000_000)])
    assert ov._static_layer is layer
    ov.set_context_rows([B])
    assert ov._static_layer is None


def _shown_at_bottom(position: str = "custom") -> UsageOverlay:
    ov = UsageOverlay({"theme": "nord"})
    geo = ov.screen().availableGeometry()
    ov = UsageOverlay({
        "theme": "nord", "osd_position": position,
        "osd_x": geo.x() + 40, "osd_y": geo.bottom() + 1 - ov.height(),
    })
    ov.show()
    return ov


@pytest.mark.parametrize("position", ["custom", "bottom-left", "bottom-right"])
def test_growth_near_bottom_stays_on_screen_and_returns(position):
    ov = _shown_at_bottom(position)
    start, bottom = ov.pos(), ov.geometry().bottom()
    ov.set_context_rows([A, B, A])
    assert ov.geometry().bottom() == bottom
    assert ov.x() == start.x()
    ov.set_context_rows([])
    assert ov.pos() == start
    ov.close()


def test_growth_with_room_below_keeps_position():
    ov = UsageOverlay({"theme": "nord", "osd_position": "custom", "osd_x": 40, "osd_y": 50})
    ov.show()
    ov.set_context_rows([A])
    assert ov.pos() == QPoint(40, 50)
    ov.close()


def test_bars_coming_and_going_do_not_drift_the_panel():
    ov = UsageOverlay({"theme": "nord", "osd_position": "top-right"})
    ov.show()
    start = ov.pos()
    for _ in range(3):
        ov.set_context_rows([A])
        ov.set_context_rows([])
    assert ov.pos() == start
    ov.close()


def test_growth_during_drag_does_not_move():
    ov = _shown_at_bottom()
    start = ov.pos()
    ov._press_pos = QPoint(5, 5)
    ov.set_context_rows([A])
    assert ov.pos() == start
    ov.close()


@pytest.mark.parametrize("mode", [VIEW_MODE_BARS, VIEW_MODE_GAUGE])
@pytest.mark.parametrize("opacity", [0.25, 1.0])
def test_transparent_bg_is_invisible_but_clickable(mode, opacity):
    def blank_alpha(theme: str) -> int:
        ov = UsageOverlay({"theme": theme, "osd_opacity": opacity})
        ov.set_view_mode(mode)
        return QColor.fromRgba(_image(ov).pixel(5, ov.height() // 2)).alpha()

    assert blank_alpha("nord-red") == 1
    assert blank_alpha("nord") == pytest.approx(255 * opacity, abs=1)


def _counting(n: int) -> list[ContextRow]:
    return [ContextRow("x", 100_000 + n, 1_000_000)]


@pytest.mark.parametrize("state", ["shown", "minimized", "gauge", "mid-drag"])
def test_token_updates_do_not_move_the_panel(state):
    ov = UsageOverlay({"theme": "nord", "osd_position": "custom", "osd_x": 300, "osd_y": 50})
    ov.show()
    ov.set_context_rows(_counting(0))
    if state == "minimized":
        ov.toggle_minimized()
    elif state == "gauge":
        ov.set_view_mode(VIEW_MODE_GAUGE)
    elif state == "mid-drag":
        ov._press_pos = QPoint(5, 5)
    start = ov.pos()
    for n in range(1, 20):
        ov.set_context_rows(_counting(n))
    assert ov.pos() == start
    ov.close()


def _bottom_gap(ov: UsageOverlay) -> int:
    """Pixels between the panel and the screen's bottom; negative = cut off."""
    return ov.screen().availableGeometry().bottom() - ov.geometry().bottom()


def test_scoped_row_arriving_after_the_bars_stays_on_screen():
    ov = _shown_at_bottom()
    x = ov.x()
    ov.set_context_rows([A, B])
    ov.update_stats(UsageStats(scoped_label="Fable", scoped_utilization=0.3))
    assert _bottom_gap(ov) == 0
    assert ov.x() == x
    ov.close()


@pytest.mark.parametrize("away,back", [
    (lambda ov: ov.set_view_mode(VIEW_MODE_GAUGE), lambda ov: ov.set_view_mode(VIEW_MODE_BARS)),
    (lambda ov: ov.set_theme("strip"), lambda ov: ov.set_theme("nord")),
    (lambda ov: ov.set_ticker_enabled(False), lambda ov: ov.set_ticker_enabled(True)),
], ids=["view", "theme", "ticker"])
def test_switching_back_to_the_bars_stays_on_screen(away, back):
    ov = _shown_at_bottom()
    ov.set_context_rows([A, B, A])
    start = ov.pos()
    away(ov)
    back(ov)
    assert ov.pos() == start
    ov.close()


def test_restoring_a_bottom_preset_with_bars_stays_on_screen():
    ov = UsageOverlay({"theme": "nord", "osd_position": "bottom-left"})
    ov.show()
    ov.toggle_minimized()
    ov.set_context_rows([A, B, A])
    ov.toggle_minimized()
    assert _bottom_gap(ov) >= 0
    ov.close()


def test_token_figure_is_readable():
    """The dim colour of the reset times is 1.7:1 on Nord's background."""
    ov = UsageOverlay({"theme": "nord"})
    img = QImage(400, 100, QImage.Format_ARGB32)
    pens = {}

    class Recorder(QPainter):
        def drawText(self, pos: QPointF, text: str) -> None:
            pens[text] = self.pen().color().name()

    ov.set_context_rows([A])
    p = Recorder(img)
    ov._paint_full(p, 260, 160)
    p.end()
    assert pens["206k / 1M"] == NORD["text_secondary"]


@pytest.mark.parametrize("scoped", ["", "Fable"])
def test_gauge_stacks_the_bars_below_everything_else(scoped):
    ov = UsageOverlay({"theme": "nord"})
    ov.set_view_mode(VIEW_MODE_GAUGE)
    ov.update_stats(UsageStats(
        session_utilization=0.24, weekly_utilization=0.7,
        scoped_label=scoped, scoped_utilization=0.3))
    height, before = ov.height(), _image(ov)
    ov.set_context_rows([ContextRow("x", n, 1_000_000) for n in (200_000, 600_000, 850_000)])
    assert ov.height() == height + 3 * SCOPED_ROW_HEIGHT
    img = _image(ov)
    # Rings and scoped row keep their pixels; 14 skips the rounded corners.
    kept = QRect(14, 0, ov.width() - 28, height - 2)
    assert img.copy(kept) == before.copy(kept)
    colours = [QColor(img.pixel(22, height + SCOPED_ROW_HEIGHT * (i + 1) - 15)).name()
               for i in range(3)]
    assert colours == [NORD["bar_blue"], NORD["warn"], NORD["crit"]]


class _Screen:
    def __init__(self, *rect: int) -> None:
        self._rect = QRect(*rect)

    def availableGeometry(self) -> QRect:
        return self._rect


@pytest.mark.parametrize("saved,expected", [
    ((2028, 610), (2028, 610)),  # second monitor: stays there
    ((3800, 610), (3840 - 260, 610)),  # ...and is clamped to it
    ((300, 200), (300, 200)),
    ((9000, 610), (1920 - 260, 610)),  # monitor unplugged: back to primary
])
def test_saved_spot_on_a_second_monitor_survives_a_restart(monkeypatch, saved, expected):
    primary, second = _Screen(0, 0, 1920, 1080), _Screen(1920, 0, 1920, 1080)

    class App:
        primaryScreen = staticmethod(lambda: primary)
        screens = staticmethod(lambda: [primary, second])

    monkeypatch.setattr(overlay_module, "QApplication", App)
    ov = UsageOverlay({
        "theme": "nord", "osd_position": "custom", "osd_x": saved[0], "osd_y": saved[1]})
    assert (ov.x(), ov.y()) == expected
