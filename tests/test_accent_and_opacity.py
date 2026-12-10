"""The accent-colour picker and the whole-widget opacity slider."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import colorsys

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QIcon, QImage
from PySide6.QtWidgets import QApplication

from claude_usage.config import DEFAULT_CONFIG
from claude_usage.overlay import UsageOverlay
from claude_usage.skins import SKIN_MODULES
from claude_usage.themes import ACCENT_PRESETS, THEMES, get_theme
from claude_usage.widget import ClaudeUsageApp, ContextPoller

_app = QApplication.instance() or QApplication([])
CLASSIC = sorted(set(THEMES) - set(SKIN_MODULES))


# ------------------------------------------------------------------ palette

def _hue_gap(a: str, b: str) -> float:
    ha, hb = (colorsys.rgb_to_hsv(*QColor(c).getRgbF()[:3])[0] * 360 for c in (a, b))
    return min(abs(ha - hb), 360 - abs(ha - hb))


def test_accent_replaces_bars_and_links_only():
    changed = {k for k, v in get_theme("nord", "#3b82f6").items() if v != THEMES["nord"][k]}
    assert changed == {"bar_blue", "text_link"}
    assert get_theme("nord", "#3b82f6")["bar_blue"] == "#3b82f6"


@pytest.mark.parametrize("accent", ["", "red", "#12", "#gggggg", None])
def test_no_or_bad_accent_keeps_the_theme(accent):
    assert get_theme("nord-red", accent) == THEMES["nord-red"]


@pytest.mark.parametrize("theme", CLASSIC)
@pytest.mark.parametrize("name,accent", [p for p in ACCENT_PRESETS if p[0] != "White"])
def test_alert_colours_stay_apart_from_the_accent(theme, name, accent):
    palette = get_theme(theme, accent)
    assert _hue_gap(palette["warn"], accent) >= 20
    assert _hue_gap(palette["crit"], accent) >= 20


def test_skins_ignore_the_accent():
    assert get_theme("terminal", "#3b82f6") == THEMES["terminal"]


# ------------------------------------------------------------------ overlay

def test_overlay_accent_survives_a_theme_switch_and_can_be_cleared():
    ov = UsageOverlay({"theme": "nord", "accent_color": "#22c55e"})
    assert ov._theme["bar_blue"] == "#22c55e"
    ov.set_theme("dracula")
    assert ov._theme["bar_blue"] == "#22c55e"
    ov.set_accent("")
    assert ov._theme == THEMES["dracula"]


def test_total_opacity_applies_to_the_whole_window():
    ov = UsageOverlay({"theme": "nord", "osd_total_opacity": 0.6})
    assert ov.windowOpacity() == pytest.approx(0.6, abs=0.01)
    ov.set_total_opacity(0.0)  # never so faint that it can't be found again
    assert ov.total_opacity() == 0.1
    assert ov.windowOpacity() == pytest.approx(0.1, abs=0.01)


@pytest.mark.parametrize("bad", [None, "x", -3, float("nan")])
def test_bad_total_opacity_in_config_still_shows_the_widget(bad):
    assert UsageOverlay({"osd_total_opacity": bad}).total_opacity() >= 0.1


@pytest.mark.parametrize("total", [1.0, 0.5, 0.1])
def test_transparent_theme_stays_clickable_when_faded(total):
    ov = UsageOverlay({"theme": "nord-red", "osd_total_opacity": total})
    img = QImage(ov.size(), QImage.Format_ARGB32)
    img.fill(0)
    ov.render(img, QPoint(0, 0))
    alpha = QColor.fromRgba(img.pixel(5, ov.height() // 2)).alpha()
    assert 1 <= alpha * total < 2


# --------------------------------------------------------------------- menu

@pytest.fixture
def app(monkeypatch):
    saved = []
    monkeypatch.setattr(ClaudeUsageApp, "_refresh_async", lambda self: None)
    monkeypatch.setattr(ClaudeUsageApp, "_check_update", lambda self: None)
    monkeypatch.setattr(ClaudeUsageApp, "_persist_config",
                        lambda self: saved.append(dict(self.config)))
    monkeypatch.setattr(ContextPoller, "start", lambda self: None)
    a = ClaudeUsageApp({**DEFAULT_CONFIG, "theme": "nord"})
    a.saved = saved
    yield a
    a._timer.stop()
    a._update_timer.stop()
    a.overlay.close()


def test_defaults():
    assert DEFAULT_CONFIG["accent_color"] == ""
    assert DEFAULT_CONFIG["osd_total_opacity"] == 1.0


def test_preset_applies_everywhere_and_is_saved(app):
    app._accent_actions["#22c55e"].trigger()
    assert app.overlay._theme["bar_blue"] == "#22c55e"
    assert app.popup._theme["bar_blue"] == "#22c55e"
    assert app._menu_palette()["accent"] == "#22c55e"
    assert app.saved[-1]["accent_color"] == "#22c55e"
    app._on_pick_theme("dracula")
    assert app.overlay._theme["bar_blue"] == app.popup._theme["bar_blue"] == "#22c55e"
    app._accent_actions[""].trigger()
    assert app.overlay._theme == THEMES["dracula"]
    assert app.saved[-1]["accent_color"] == ""


def test_custom_colour_previews_then_saves(app):
    app._on_custom_accent()
    dialog = app._accent_dialog
    dialog.setCurrentColor(QColor("#123456"))
    assert app.overlay._theme["bar_blue"] == "#123456"
    assert app.saved == []
    dialog.accept()
    assert app.saved[-1]["accent_color"] == "#123456"
    app._sync_menu_state()
    assert app._act_accent_custom.isChecked()


def test_cancelling_the_custom_colour_restores_the_old_one(app):
    app._accent_actions["#22c55e"].trigger()
    app.saved.clear()
    app._on_custom_accent()
    app._accent_dialog.setCurrentColor(QColor("#123456"))
    app._accent_dialog.reject()
    assert app.overlay._theme["bar_blue"] == "#22c55e"
    assert app.config["accent_color"] == "#22c55e"
    assert app.saved == []


def test_slider_is_live_and_saves_once_it_settles(app):
    for value in (90, 70, 40):
        app._opacity_slider.slider.setValue(value)
        assert app.overlay.total_opacity() == pytest.approx(value / 100)
    assert "40%" in app._opacity_slider.label.text()
    assert app.saved == []
    app._opacity_slider.flush()
    assert [cfg["osd_total_opacity"] for cfg in app.saved] == [0.4]
    app._opacity_slider.flush()
    assert len(app.saved) == 1


def test_slider_starts_at_the_saved_value_without_saving(app):
    app.overlay.set_total_opacity(0.3)
    app._sync_menu_state()
    assert app._opacity_slider.slider.value() == 30
    app._opacity_slider.flush()
    assert app.saved == []


def test_options_without_effect_are_greyed_out(app):
    def enabled():
        app._sync_menu_state()
        return app._accent_menu.isEnabled(), app._opacity_menu.isEnabled()

    assert enabled() == (True, True)
    app._on_pick_theme("nord-red")  # no background to fade
    assert enabled() == (True, False)
    app._on_pick_theme("terminal")  # skins bring their own colours
    assert enabled()[0] is False


@pytest.mark.parametrize("menu", ["_context_menu", "_accent_menu", "_theme_menu", "_opacity_menu"])
def test_menus_keep_the_theme_background(app, menu):
    shot = getattr(app, menu).grab().toImage()
    corner = shot.pixelColor(shot.width() - 8, shot.height() - 4)
    assert corner.name() == THEMES["nord"]["bg"]


def test_menu_title_and_swatch_show_the_current_accent(app):
    app._accent_actions["#22c55e"].trigger()
    app._sync_menu_state()
    assert app._accent_menu.title().endswith("· green")
    icon = app._accent_actions["#22c55e"].icon()
    on, off = (icon.pixmap(14, 14, QIcon.Normal, state).toImage() for state in (QIcon.On, QIcon.Off))
    assert on != off
    app._on_pick_accent("#123456")
    app._sync_menu_state()
    assert app._accent_menu.title().endswith("· #123456")
    app._on_pick_accent("")
    app._sync_menu_state()
    assert app._accent_menu.title().endswith("· theme")
