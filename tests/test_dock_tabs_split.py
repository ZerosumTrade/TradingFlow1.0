# -*- coding: utf-8 -*-
"""底部 Dock 拆分回归：兼容回导、类身份、单向依赖与 offscreen 基本实例化。

拆分后 ``dock_tabs`` 继续对外暴露 ``DockTabs`` 以及被移动的
``StrategyPage`` / ``DepthPage`` / ``LogsPage``、页面内部行控件与共享 helper；
本测试锁定这些兼容契约，并确认三个新模块不反向 import ``dock_tabs``。
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QWidget

from tradingflow.native import dock_depth_page, dock_logs_page, dock_strategy_page, dock_tabs
from tradingflow.native.dock_depth_page import DepthPage
from tradingflow.native.dock_logs_page import LogsPage, _LogDetailDialog
from tradingflow.native.dock_strategy_page import StrategyPage
from tradingflow.native.dock_tabs import DockTabs

ROOT = Path(__file__).resolve().parent.parent
NATIVE = ROOT / "tradingflow" / "native"

# 从 dock_tabs.py 移出的全部顶层名字（保持原名回导）。
STRATEGY_EXPORTS = (
    "_OP_TEXT",
    "_short_factor_name",
    "_fmt_param_value",
    "_fmt_params",
    "_elide_for_label",
    "_wrap_fit_text",
    "_paint_elided",
    "StrategyPage",
)
DEPTH_EXPORTS = ("_RatioBar", "_DepthRow", "_TradeRow", "DepthPage")
LOGS_EXPORTS = ("_log_data_summary", "_LogDetailDialog", "_LogRow", "LogsPage", "row_ts")


class _BridgeStub:
    """仅用于 offscreen 构造；页面初始化阶段不会真正发起异步请求。"""

    def logs(self, category=None, limit=120):
        return {"logs": [], "categories": []}

    def orderbook(self, symbol, depth=16):
        return {}

    def trades(self, symbol, limit=30):
        return []


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()


def _pump(app, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _defined_names(filename: str) -> set:
    """新模块顶层定义的函数 / 类 / 常量名字（不含 import）。"""
    source = (NATIVE / filename).read_text(encoding="utf-8")
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def _imported_module_names(filename: str) -> set:
    tree = ast.parse((NATIVE / filename).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module)
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
    return names


def test_reexports_all_moved_names():
    assert set(STRATEGY_EXPORTS) == _defined_names("dock_strategy_page.py")
    assert set(DEPTH_EXPORTS) == _defined_names("dock_depth_page.py")
    assert set(LOGS_EXPORTS) == _defined_names("dock_logs_page.py")
    for module, names in (
        (dock_strategy_page, STRATEGY_EXPORTS),
        (dock_depth_page, DEPTH_EXPORTS),
        (dock_logs_page, LOGS_EXPORTS),
    ):
        for name in names:
            assert hasattr(dock_tabs, name), name
            assert getattr(dock_tabs, name) is getattr(module, name), name
    # 公开 __all__ 与拆分前一致，保证 ``from ... import *`` 兼容。
    assert dock_tabs.__all__ == ["DockTabs", "StrategyPage", "DepthPage", "LogsPage"]


def test_class_identity_and_home_modules():
    assert dock_tabs.DockTabs is DockTabs
    assert DockTabs.__module__ == "tradingflow.native.dock_tabs"
    assert issubclass(DockTabs, QWidget)
    for module, cls in (
        (dock_strategy_page, StrategyPage),
        (dock_depth_page, DepthPage),
        (dock_logs_page, LogsPage),
    ):
        assert getattr(dock_tabs, cls.__name__) is cls
        assert getattr(module, cls.__name__) is cls
        assert cls.__module__ == module.__name__
        assert issubclass(cls, QWidget)
    for module in (dock_strategy_page, dock_depth_page, dock_logs_page):
        assert not hasattr(module, "DockTabs")


@pytest.mark.parametrize(
    "filename",
    ["dock_strategy_page.py", "dock_depth_page.py", "dock_logs_page.py"],
)
def test_new_modules_do_not_import_dock_tabs(filename):
    names = _imported_module_names(filename)
    bad = [name for name in names if name == "dock_tabs" or name.endswith(".dock_tabs")]
    assert not bad, (filename, bad)
    source = (NATIVE / filename).read_text(encoding="utf-8")
    assert "from .dock_tabs import" not in source


def test_new_modules_load_without_dock_tabs():
    code = "\n".join(
        [
            "import sys",
            "import tradingflow.native.dock_strategy_page",
            "import tradingflow.native.dock_depth_page",
            "import tradingflow.native.dock_logs_page",
            "assert 'tradingflow.native.dock_tabs' not in sys.modules",
        ]
    )
    env = os.environ.copy()
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stderr


def test_moved_helpers_keep_behavior():
    assert dock_tabs._short_factor_name("EMA (fast)") == "EMA"
    assert dock_tabs._short_factor_name("") == "—"
    assert dock_tabs._fmt_param_value(True) == "true"
    assert dock_tabs._fmt_param_value(1.5) == "1.5"
    assert dock_tabs._fmt_param_value([1, 2]) == "[1, 2]"
    assert dock_tabs._fmt_params({"period": 9, "flag": True}) == "period=9, flag=true"
    assert dock_tabs._fmt_params({}) == "默认参数"
    assert dock_tabs._log_data_summary(None) == "—"
    assert dock_tabs._log_data_summary({"a": 1}) == '{"a":1}'
    assert dock_tabs.row_ts({"ts_ms": 1700000000000}) == 1700000000000.0
    assert dock_tabs.row_ts(None) is None


def test_offscreen_strategy_page_instantiation(qt_app):
    page = StrategyPage({})
    try:
        assert page.objectName() == "strategyPage"
        assert hasattr(page, "openStudioRequested")
        assert hasattr(page, "runBacktestRequested")
        page.resize(1200, 300)
        page.set_scheme(
            {
                "id": "split_demo",
                "name": "拆分回归演示方案",
                "description": "用于验证策略页拆分后渲染与信号文案保持一致。",
                "timeframe": "15m",
                "symbols": ["BTC-USDT-SWAP"],
                "tags": ["趋势", "动量"],
                "factors": [
                    {
                        "id": "ema_fast",
                        "name": "EMA Fast",
                        "indicator": "ema",
                        "params": {"period": 9},
                        "enabled": True,
                    }
                ],
                "signals": {
                    "long_entry": {"left": "ema_fast", "op": ">", "right": 0.0},
                },
            }
        )
        page.set_snapshot(
            {
                "mode": "live",
                "last_signal": {
                    "symbol": "BTC-USDT-SWAP",
                    "action": "BUY",
                    "time": 1700000000000,
                    "evaluated_at_ms": 1700000000000,
                    "reasons": ["EMA 上穿"],
                },
            }
        )
        _pump(qt_app)
        assert page.scheme_name.toolTip() == "拆分回归演示方案"
        assert page.factor_count.text() == "1 / 1 启用"
        assert page.latest_action_badge.text() == "买入开多"
        assert page.latest_symbol.text() == "BTC/USDT"
        assert page.latest_reason.toolTip() == "EMA 上穿"
    finally:
        page.deleteLater()
        _pump(qt_app)


def test_offscreen_depth_page_instantiation(qt_app):
    page = DepthPage(_BridgeStub(), {})
    try:
        assert page.objectName() == "depthPage"
        page.resize(1000, 300)
        page.apply_ui({"depth": {"orderbook_depth": 8, "trades_limit": 10, "refresh_ms": 800}})
        page.set_symbol("BTC-USDT-SWAP", {"price_precision": 2})
        page.set_snapshot({"mode": "live", "tickers": {"BTC-USDT-SWAP": {"price": 100.5}}})
        assert page._depth == 8
        assert page._trades_limit == 10
        assert page.symbol_label.text() == "BTC/USDT"
        page._on_loaded(
            page._seq,
            "BTC-USDT-SWAP",
            {
                "ob": {
                    "asks": [{"price": 101.0, "size": 2.0}],
                    "bids": [{"price": 100.0, "size": 3.0}],
                    "last_price": 100.5,
                    "spread": 1.0,
                    "ts": 1700000000000,
                },
                "trades": [
                    {"ts": 1700000000000, "price": 100.5, "size": 1.0, "side": "buy"},
                ],
            },
        )
        _pump(qt_app)
        assert len(page._ask_rows) == 8
        assert len(page._bid_rows) == 8
        assert len(page._trade_rows) == 10
        assert page.last_label.text() == "100.50"
        assert page.spread_label.text() == "1.00"
        assert page.ratio_label.text() == "1.50"
        assert page.ratio_bar._bid == 3.0
        assert page.ratio_bar._ask == 2.0
        assert page.book_stack.currentIndex() == 0
        assert page.trades_stack.currentIndex() == 0
    finally:
        page.deleteLater()
        _pump(qt_app)


def test_offscreen_logs_page_instantiation(qt_app):
    page = LogsPage(_BridgeStub(), {})
    try:
        assert page.objectName() == "logsPage"
        page.resize(1100, 280)
        page.apply_bootstrap({})
        page.apply_ui({})
        row = {
            "ts_ms": 1700000000000,
            "category": "signals",
            "level": "INFO",
            "message": "策略信号已触发",
            "data": {"symbol": "BTC-USDT-SWAP"},
        }
        page._on_loaded({"logs": [row], "categories": ["signals", "orders"]})
        _pump(qt_app)
        assert page._loaded is True
        assert len(page._logs) == 1
        assert page.stack.currentIndex() == 0
        assert "signals" in page._chips and "orders" in page._chips
        assert "1 条" in page.status_label.property("fullText")

        detail = _LogDetailDialog(row, {}, page)
        try:
            assert detail.windowTitle() == "日志详情"
            assert detail.isModal()
        finally:
            detail.deleteLater()
            _pump(qt_app)
    finally:
        page.deleteLater()
        _pump(qt_app)


def test_offscreen_dock_tabs_instantiation(qt_app):
    tabs = DockTabs(_BridgeStub(), {})
    try:
        assert tabs.objectName() == "dockTabs"
        assert isinstance(tabs.strategy_page, StrategyPage)
        assert isinstance(tabs.depth_page, DepthPage)
        assert isinstance(tabs.logs_page, LogsPage)
        assert tabs.current_tab() == "strategy"
        assert list(tabs.tab_buttons) == ["strategy", "backtest", "depth", "logs"]
        for name in (
            "openStudioRequested",
            "runBacktestRequested",
            "collapseRequested",
            "popoutRequested",
            "tabChanged",
            "backtestResult",
            "backtestStarted",
            "backtestFinished",
            "errorOccurred",
            "toastRequested",
        ):
            assert hasattr(tabs, name), name
        tabs.resize(1400, 280)
        _pump(qt_app)
        tabs.select_tab("depth", refresh=False)
        assert tabs.current_tab() == "depth"
        assert tabs.content.currentWidget() is tabs.depth_page
        tabs.select_tab("logs", refresh=False)
        assert tabs.current_tab() == "logs"
        assert tabs.content.currentWidget() is tabs.logs_page
        tabs.select_tab("strategy", refresh=False)
        assert tabs.current_tab() == "strategy"
        assert tabs.content.currentWidget() is tabs.strategy_page
        tabs.stop()
    finally:
        tabs.deleteLater()
        _pump(qt_app)
