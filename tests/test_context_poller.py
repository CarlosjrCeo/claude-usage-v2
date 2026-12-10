"""ContextPoller: scans off the GUI thread, one at a time, never stale."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading
import time
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from claude_usage.context_window import ContextRow
from claude_usage.overlay import UsageOverlay
from claude_usage.widget import ClaudeUsageApp, ContextPoller

_app = QApplication.instance() or QApplication([])
ROWS = [ContextRow("a", 1000, 1_000_000)]


def _pump(until, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _app.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return False


def _poller(scan_fn):
    poller, got = ContextPoller(scan_fn), []
    poller.rows_ready.connect(got.append)
    return poller, got


class BlockingScan:
    def __init__(self):
        self.calls = 0
        self.release = threading.Event()

    def __call__(self):
        self.calls += 1
        self.release.wait(3)
        return ROWS


def test_polls_every_five_seconds():
    assert ContextPoller.INTERVAL_MS == 5000


def test_start_scans_immediately_off_the_gui_thread():
    threads = []
    poller, got = _poller(lambda: threads.append(threading.get_ident()) or ROWS)
    assert not poller.is_running()
    poller.start()
    assert poller.is_running()
    assert _pump(lambda: got)
    poller.stop()
    assert got == [ROWS]
    assert threads[0] != threading.get_ident()


def test_slow_scan_is_not_stacked():
    scan = BlockingScan()
    poller, got = _poller(scan)
    poller.start()
    assert _pump(lambda: scan.calls == 1)
    poller._tick()
    poller._tick()
    scan.release.set()
    assert _pump(lambda: got)
    assert scan.calls == 1
    poller._tick()
    assert _pump(lambda: len(got) == 2)
    assert scan.calls == 2
    poller.stop()


def test_failed_scan_clears_rows_and_keeps_polling():
    results = [RuntimeError("boom"), ROWS]

    def scan():
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    poller, got = _poller(scan)
    poller.start()
    assert _pump(lambda: got)
    poller._tick()
    assert _pump(lambda: len(got) == 2)
    assert got == [[], ROWS]
    poller.stop()


def test_result_after_stop_is_dropped():
    scan = BlockingScan()
    poller, got = _poller(scan)
    poller.start()
    assert _pump(lambda: scan.calls == 1)
    poller.stop()
    scan.release.set()
    assert not _pump(lambda: got, timeout=0.2)


def test_restart_during_a_scan_still_delivers():
    # Toggled off and on while a scan is in flight.
    scan = BlockingScan()
    poller, got = _poller(scan)
    poller.start()
    assert _pump(lambda: scan.calls == 1)
    poller.stop()
    poller.start()
    scan.release.set()
    assert _pump(lambda: got)
    poller.stop()


def test_menu_toggle_drives_overlay_poller_and_config():
    overlay = UsageOverlay({"theme": "nord"})
    saved = []
    app = SimpleNamespace(
        overlay=overlay, config={}, _context_poller=ContextPoller(lambda: ROWS),
    )
    app._persist_config = lambda: saved.append(dict(app.config))
    for on in (False, True, False):
        ClaudeUsageApp._on_toggle_context(app, on)
        assert overlay.is_context_enabled() is on
        assert app._context_poller.is_running() is on
    assert [cfg["show_context"] for cfg in saved] == [False, True, False]
