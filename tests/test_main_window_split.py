# -*- coding: utf-8 -*-
"""MainWindow 拆分回归：模块回导、mixin 依赖方向与 offscreen 构建冒烟。"""
from __future__ import annotations

import ast
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QFrame, QMainWindow

from tradingflow.config import ConfigStore
from tradingflow.logging import StructuredLogger
from tradingflow.native import (
    chart_toolbar,
    main_window,
    main_window_chrome,
    main_window_popouts,
)
from tradingflow.native.bridge import NativeBridge
from tradingflow.native.main_window import MainWindow
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController

NATIVE_DIR = Path(main_window.__file__).resolve().parent

CHROME_METHODS = (
    "_build_topbar",
    "_build_panel_menu",
    "_build_chart_toolbar",
    "_build_footer",
    "_vsep",
    "_foot_sep",
)
POPOUT_METHODS = (
    "_toggle_fullscreen",
    "_on_popout_requested",
    "_on_dock_popout_requested",
    "_focus_existing_popout",
    "_open_reparent_popout",
    "_open_card_popout",
    "_safe_refresh_bt",
    "_popout_depth_tick",
    "_popout_logs_tick",
    "_on_dock_popout_opened",
    "_restore_dock_after_popout",
    "_close_popout",
    "_on_popout_closed",
    "_close_all_popouts",
    "_sync_chart_popout_header",
    "_on_chart_grid_detached",
    "_on_chart_grid_restored",
    "_sync_popouts_snapshot",
    "_sync_popouts_scheme",
    "_refresh_popout_backtest",
)
SPLIT_MODULES = ("chart_toolbar.py", "main_window_chrome.py", "main_window_popouts.py")


def _imported_modules(path: Path) -> set:
    """返回源码中 import/from-import 涉及的全部模块名（相对导入解析到包路径）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = "tradingflow.native." + base
            base = base.rstrip(".")
            if base:
                modules.add(base)
            for alias in node.names:
                if base:
                    modules.add((base + "." + alias.name).rstrip("."))
    return modules


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def _pump(app, seconds: float = 0.0) -> None:
    deadline = time.monotonic() + seconds
    while True:
        app.processEvents()
        if time.monotonic() >= deadline:
            break
        time.sleep(0.01)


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
    _pump(qt_app, 0.15)
    yield win, bridge
    if win._fullscreen_active:
        win._toggle_fullscreen()
        _pump(qt_app, 0.05)
    win.shutdown()
    win.close()
    _pump(qt_app, 0.05)


# ---------------------------------------------------------------------------
# 回导 / 类身份 / 依赖方向
# ---------------------------------------------------------------------------
def test_chart_toolbar_reexported_from_main_window():
    assert main_window._ChartToolbar is chart_toolbar._ChartToolbar
    assert main_window._ChartToolbar is chart_toolbar.ChartToolbar
    assert "_ChartToolbar" in main_window.__all__
    assert issubclass(main_window._ChartToolbar, QFrame)
    # Signal 只能定义在 QObject 子类上；拆分后仍由 _ChartToolbar 自己持有。
    assert issubclass(main_window._ChartToolbar, QObject)
    assert isinstance(vars(main_window._ChartToolbar).get("compactChanged"), Signal)


def test_main_window_inherits_and_reexports_mixins():
    assert main_window.MainWindowChromeMixin is main_window_chrome.MainWindowChromeMixin
    assert main_window.MainWindowPopoutsMixin is main_window_popouts.MainWindowPopoutsMixin
    assert issubclass(MainWindow, main_window_chrome.MainWindowChromeMixin)
    assert issubclass(MainWindow, main_window_popouts.MainWindowPopoutsMixin)
    assert issubclass(MainWindow, QMainWindow)
    assert MainWindow.__mro__[1] is main_window_chrome.MainWindowChromeMixin
    assert MainWindow.__mro__[2] is main_window_popouts.MainWindowPopoutsMixin


def test_mixins_are_plain_python_and_define_no_signals():
    for mixin in (main_window_chrome.MainWindowChromeMixin, main_window_popouts.MainWindowPopoutsMixin):
        assert not issubclass(mixin, QObject)
        assert "__init__" not in mixin.__dict__
        assert not any(isinstance(value, Signal) for value in vars(mixin).values())


def test_split_modules_do_not_import_main_window():
    for name in SPLIT_MODULES:
        path = NATIVE_DIR / name
        modules = _imported_modules(path)
        assert "tradingflow.native.main_window" not in modules, (name, sorted(modules))
        assert not any(m == "main_window" or m.endswith(".main_window") for m in modules), (name, sorted(modules))
    for module in (chart_toolbar, main_window_chrome, main_window_popouts):
        assert not hasattr(module, "MainWindow"), module.__name__


def test_moved_methods_remain_accessible_via_mixins():
    for name in CHROME_METHODS:
        assert hasattr(MainWindow, name), name
        assert getattr(MainWindow, name) is getattr(main_window_chrome.MainWindowChromeMixin, name), name
        assert name not in MainWindow.__dict__, name
    for name in POPOUT_METHODS:
        assert hasattr(MainWindow, name), name
        assert getattr(MainWindow, name) is getattr(main_window_popouts.MainWindowPopoutsMixin, name), name
        assert name not in MainWindow.__dict__, name
    # 未迁移的核心入口仍直接属于 MainWindow。
    for name in ("__init__", "_build_ui", "_init_layout", "_connect_signals", "_setup_timers", "_setup_shortcuts", "_sync_topbar", "_sync_footer", "_toggle_depth", "_open_settings"):
        assert name in MainWindow.__dict__, name


# ---------------------------------------------------------------------------
# 控件行为
# ---------------------------------------------------------------------------
def test_chart_toolbar_compact_mode_contract(qt_app):
    tb = chart_toolbar._ChartToolbar({})
    assert tb.objectName() == "chartToolbar"
    assert tb.height() == 40
    assert tb.is_compact() is False
    changes = []
    tb.compactChanged.connect(changes.append)
    tb.resize(700, 40)
    tb._evaluate_compact()
    assert tb.is_compact() is True
    assert changes == [True]
    # 仅行情模式阈值 840：800 宽仍紧凑。
    tb.set_only_mode(True)
    tb.resize(800, 40)
    tb._evaluate_compact()
    assert tb.is_compact() is True
    assert changes == [True]
    tb.set_only_mode(False)
    assert tb.is_compact() is False
    assert changes == [True, False]


# ---------------------------------------------------------------------------
# offscreen MainWindow 构建 / 全屏 / detach 冒烟
# ---------------------------------------------------------------------------
def test_offscreen_main_window_builds_with_split_modules(window, qt_app):
    win, _bridge = window
    _pump(qt_app, 0.05)

    assert win.windowTitle() == "TradingFlow · 量化终端"
    assert win.centralWidget() is win._central
    assert win.centralWidget().objectName() == "centralRoot"
    assert win.topbar.objectName() == "topBar"
    assert win.topbar.height() == 54
    assert win.footer.objectName() == "footerBar"
    assert win.footer.height() == 26
    assert win.chart_toolbar.objectName() == "chartToolbar"
    assert win.chart_toolbar.height() == 40
    assert win.chart_toolbar.parent() is win.chart_column
    assert win.chart_column.objectName() == "chartColumn"
    assert win.chart_grid.objectName() == "chartGridRoot"
    assert win.chart_grid.parent() is win.chart_column
    assert win.chart is win.chart_grid.primary_chart
    assert win.root_splitter.objectName() == "rootSplitter"
    assert win.center_splitter.objectName() == "centerSplitter"

    # 测试与功能依赖的关键状态属性保持不变。
    assert win._fullscreen_active is False
    assert win._chart_fullscreen_window is None
    assert win._popped == {"watchlist": False, "order": False, "chart": False}
    assert win._popouts == {}
    assert win._chart_popouts == {}
    # 默认布局键与宽度保存逻辑保持原样（具体宽度由 config/ui.json 的 layout 决定；
    # 仓库默认配置为行情观察 258 / 交易侧栏 334，代码缺省回退仍为 220 / 334）。
    assert win._default_layout["watchlist_width"] == win._wl_width_saved
    assert win._default_layout["order_panel_width"] == win._op_width_saved == 334
    assert win._wl_width_saved == win.watchlist.width() >= 220
    assert win._toolbar_compact is False
    assert win.chart_toolbar.is_compact() is False
    sizes = win.root_splitter.sizes()
    assert sizes[0] == win._wl_width_saved
    assert sizes[-1] == 334

    # 顶栏 / 面板菜单 / 工具栏 / 底栏关键属性。
    assert set(win._panel_actions) == {"watchlist", "order", "dock"}
    assert win._panel_menu is not None
    for name in (
        "mode_seg",
        "env_pill",
        "env_dot",
        "env_label",
        "clock_label",
        "auto_switch",
        "arm_btn",
        "panel_btn",
        "settings_btn",
        "help_btn",
        "tb_symbol",
        "tb_type",
        "tb_only",
        "tb_source",
        "_tb_sep1",
        "_tb_sep2",
        "tf_seg",
        "view_seg",
        "ma_btn",
        "vol_btn",
        "vol_overlay_btn",
        "grid_btn",
        "replay_btn",
        "all_history_btn",
        "reset_btn",
        "popout_chart_btn",
        "chart_status",
        "indicator_btn",
    ):
        assert hasattr(win, name), name
    assert win.replay_btn.objectName() == "chartReplayBtn"
    assert win.all_history_btn.objectName() == "chartAllHistoryBtn"
    assert win.indicator_btn.objectName() == "indicatorBtn"
    for name in (
        "foot_dot",
        "foot_conn",
        "foot_source",
        "foot_scheme",
        "foot_mode",
        "foot_risk",
        "foot_disclaimer",
        "foot_updated",
        "foot_latency",
    ):
        assert hasattr(win, name), name

    # 1180 宽时中心列不足 720 → 紧凑模式；恢复 1366 后退出紧凑模式。
    win.resize(1180, 720)
    _pump(qt_app, 0.15)
    assert win.chart_toolbar.is_compact() is True
    assert win._toolbar_compact is True
    win.resize(1366, 768)
    _pump(qt_app, 0.15)
    assert win.chart_toolbar.is_compact() is False
    assert win._toolbar_compact is False


def test_fullscreen_toggle_works_via_popouts_mixin(window, qt_app):
    win, _bridge = window
    assert MainWindow._toggle_fullscreen is main_window_popouts.MainWindowPopoutsMixin._toggle_fullscreen
    win._toggle_fullscreen()
    _pump(qt_app, 0.1)
    assert win._fullscreen_active is True
    workspace = win._chart_fullscreen_window
    assert workspace is not None
    assert workspace.isFullScreen() is True
    win._toggle_fullscreen()
    _pump(qt_app, 0.1)
    assert win._fullscreen_active is False
    assert win._chart_fullscreen_window is None
    assert win.chart_column.isAncestorOf(win.chart)


def test_chart_detach_restore_through_popouts_mixin(window, qt_app):
    win, _bridge = window
    detached = win.chart_grid.detach_chart(0)
    _pump(qt_app, 0.15)
    assert detached is not None
    assert win.chart_grid.is_detached(0)
    assert win._chart_popouts.get(0) is detached
    assert win._popped["chart"] is True
    detached.close()
    _pump(qt_app, 0.15)
    assert not win.chart_grid.is_detached(0)
    assert 0 not in win._chart_popouts
    assert win._popped["chart"] is False
