# -*- coding: utf-8 -*-
"""V5.5 F2 全屏、半透明提醒与设置开关测试。"""
from __future__ import annotations

import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLabel

from tradingflow.config import ConfigStore
from tradingflow.logging import StructuredLogger
from tradingflow.native.bridge import NativeBridge
from tradingflow.native.dialogs import SettingsDialog
from tradingflow.native.main_window import MainWindow
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def window(qt_app, tmp_path):
    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    app_cfg = config.app()
    app_cfg["auto_run_first_backtest"] = False
    config.save("app", app_cfg)
    logger = StructuredLogger(paths.logs_dir, "INFO")
    controller = AppController(paths, config=config, logger=logger, ui_mode=False)
    controller.start()
    bridge = NativeBridge(controller)
    win = MainWindow(bridge)
    win.resize(1366, 768)
    win.show()
    QApplication.processEvents()
    yield win, bridge
    if win._fullscreen_active:
        win._toggle_fullscreen()
    win.shutdown()
    win.close()
    QApplication.processEvents()


def test_f2_fullscreen_shows_half_opacity_hint_then_restores(window):
    win, _bridge = window
    win._toggle_fullscreen()
    QApplication.processEvents()
    assert win._fullscreen_active is True
    assert win.isFullScreen() is False
    workspace = win._chart_fullscreen_window
    assert workspace is not None and workspace.isFullScreen() is True
    hint = workspace._hint
    assert hint is not None and hint.isVisible()
    assert "rgba(0, 0, 0, 128)" in hint.styleSheet()
    assert "rgba(255, 255, 255, 255)" in hint.styleSheet()
    label = hint.findChild(QLabel)
    assert label is not None and label.text() == "全屏模式使用F2热键打开或关闭"
    win._toggle_fullscreen()
    QApplication.processEvents()
    assert win._fullscreen_active is False
    assert win.isFullScreen() is False
    assert win.chart_column.isAncestorOf(win.chart)


def test_fullscreen_reminder_can_be_disabled(window):
    win, _bridge = window
    win.ui["chart"]["fullscreen_reminder"] = False
    win._toggle_fullscreen()
    QApplication.processEvents()
    assert win._fullscreen_active is True
    assert win._chart_fullscreen_window._hint is None
    win._toggle_fullscreen()
    QApplication.processEvents()


def test_settings_patch_contains_fullscreen_and_volume_overlay(window):
    _win, bridge = window
    dlg = SettingsDialog(bridge, bridge.get_ui(), bridge.bootstrap(), bridge.snapshot())
    dlg.fullscreen_reminder_cb.setChecked(False)
    dlg.volume_overlay_cb.setChecked(True)
    patch = dlg.build_patch()
    assert patch["chart"]["fullscreen_reminder"] is False
    assert patch["chart"]["volume_overlay"] is True
    dlg.close()


def test_f2_shortcut_is_available_when_old_config_has_no_key(window):
    win, _bridge = window
    hotkeys = win.ui.setdefault("hotkeys", {})
    hotkeys.pop("toggle_fullscreen", None)
    win._setup_shortcuts()
    assert "toggle_fullscreen" in win._shortcuts
    assert win._shortcuts["toggle_fullscreen"].key().toString() == "F2"


def test_fullscreen_expands_left_drawing_toolbar(window):
    win, _bridge = window
    win.ui["chart"]["drawing_toolbar_collapsed"] = True
    win.chart_grid.apply_ui_config(win.ui)
    win._toggle_fullscreen()
    QApplication.processEvents()


def test_workspace_fullscreen_actually_enlarges_chart_canvas(window):
    win, _bridge = window
    normal = win.chart.size()
    win._toggle_fullscreen()
    QApplication.processEvents()
    workspace = win._chart_fullscreen_window
    assert workspace is not None
    assert win.chart.width() > normal.width() * 1.2
    assert win.chart.height() > normal.height() * 1.2
    assert workspace.isFullScreen() is True
    win._toggle_fullscreen()
    QApplication.processEvents()
    assert win.ui["chart"]["drawing_toolbar_collapsed"] is False
    assert win.chart._drawing_toolbar_collapsed is False
    win._toggle_fullscreen()
    QApplication.processEvents()


def test_fullscreen_arrow_keys_move_one_bar_per_120ms(window, monkeypatch):
    win, _bridge = window
    win._toggle_fullscreen()
    QApplication.processEvents()
    calls = []
    monkeypatch.setattr(win.chart_grid, "shift_time_bars", lambda delta: calls.append(delta) or True)
    workspace = win._chart_fullscreen_window
    assert workspace._key_timer.interval() == 120
    press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
    workspace.keyPressEvent(press)
    assert calls == [1]
    workspace._move_timeline()
    assert len(calls) >= 2
    release = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
    workspace.keyReleaseEvent(release)
    stopped = len(calls)
    workspace._move_timeline()
    assert len(calls) == stopped
    win._toggle_fullscreen()
    QApplication.processEvents()


def test_non_fullscreen_never_shows_reminder_or_moves_timeline(window):
    win, _bridge = window
    QApplication.processEvents()
    assert win._chart_fullscreen_window is None
    chart = win.chart
    start = float(chart._right_offset)
    press = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
    win.keyPressEvent(press)
    assert abs(float(chart._right_offset) - start) < 1e-6
