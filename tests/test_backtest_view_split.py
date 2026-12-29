# -*- coding: utf-8 -*-
"""回测报告拆分回归：兼容回导、类身份与 offscreen 基本实例化。

拆分后 ``backtest_view`` 继续对外暴露 ``BacktestTab`` / ``MetricCard`` / ``_EmptyChartArt``
以及被移动的权益曲线、AI 对话框和纯 helper 名字；本测试锁定这些兼容契约。
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

from tradingflow.native import (
    ai_errors,
    backtest_ai_dialogs,
    backtest_equity_curve,
    backtest_view,
    backtest_view_helpers,
)
from tradingflow.native.backtest_ai_dialogs import AIAnalysisDialog, AIAnalysisErrorDialog
from tradingflow.native.backtest_equity_curve import EquityCurveWidget
from tradingflow.native.backtest_view import BacktestTab, MetricCard, _EmptyChartArt
from tradingflow.native.bridge import shutdown_async
from tradingflow.native.theme import palette

ROOT = Path(__file__).resolve().parent.parent
NATIVE = ROOT / "tradingflow" / "native"

# 从 backtest_view.py 移出的全部纯 helper / 常量（保持原名回导）。
HELPER_EXPORTS = (
    "BT_RANGE_CUSTOM_TIME",
    "BT_RANGE_CUSTOM_TIME_LABEL",
    "BT_RANGE_DEFAULT_BARS",
    "BT_RANGE_MAX_BARS",
    "BT_RANGE_MAX_LABEL",
    "BT_RANGE_MAX_PRESET",
    "BT_RANGE_MIN_BARS",
    "BT_RANGE_PRESETS",
    "BT_RANGE_STEP",
    "BT_RANGE_TF_MINUTES",
    "BT_SOURCE_OKX_DISPLAY",
    "BT_SOURCE_SYNTHETIC_DISPLAY",
    "BT_TIME_FMT",
    "_BT_MIN_ANNUALIZE_SPAN_MS",
    "_BT_YEAR_MS",
    "_EXIT_REASON_CN",
    "_bt_align_now",
    "_bt_annualized_return",
    "_bt_clamp_bars",
    "_bt_fetch_source",
    "_bt_fmt_duration",
    "_bt_last_closed_open_ms",
    "_bt_long_short_stats",
    "_bt_match_preset_days",
    "_bt_normalize_source_info",
    "_bt_period_days",
    "_bt_period_text",
    "_bt_preset_bars",
    "_bt_profit_text",
    "_bt_range_closed_bars",
    "_bt_range_estimate",
    "_bt_result_source_info",
    "_bt_result_span_ms",
    "_bt_source_display",
    "_bt_source_fallback",
    "_bt_tf_minutes",
    "_bt_total_return_pct",
    "_compose_error",
    "_exit_reason_label",
    "_finite_or_none",
    "_fmt_money",
    "_fmt_pct",
    "_fmt_price",
    "_fmt_time",
    "_num",
    "_parse_time_ms",
    "_qcolor",
    "_result_cache_key",
    "_short_symbol",
)

SHARED_METRIC_EXPORTS = (
    "_bt_shared_annualized",
    "_bt_shared_long_short_stats",
    "_bt_shared_period_days",
)


def _helper_defined_names() -> set:
    """helpers 模块顶层定义的函数 / 常量名字（不含 import）。"""
    source = (NATIVE / "backtest_view_helpers.py").read_text(encoding="utf-8")
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()


def _pump(app, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _result() -> dict:
    now = 1_700_000_000_000
    return {
        "result_id": "split_result",
        "scheme_id": "split_demo",
        "scheme_name": "拆分回归演示方案",
        "timeframe": "15m",
        "symbols": ["BTC-USDT-SWAP"],
        "source": "synthetic",
        "source_display_name": "合成演示数据",
        "metrics": {
            "initial_balance": 100000.0,
            "final_equity": 103250.0,
            "total_return_pct": 3.25,
            "max_drawdown_pct": 1.75,
            "sharpe": 1.2,
            "profit_factor": 1.8,
            "win_rate_pct": 60.0,
            "total_trades": 5,
            "net_profit": 3250.0,
            "period_days": 30.0,
            "annualized_return_pct": 44.0,
        },
        "equity_curve": [
            {
                "time": now + index * 900_000,
                "equity": 100000.0 + index * 125.0,
                "benchmark": 100000.0 + index * 40.0,
            }
            for index in range(25)
        ],
        "trades": [
            {
                "side": "long",
                "entry_time": now + 3 * 900_000,
                "exit_time": now + 8 * 900_000,
                "entry_price": 100.0,
                "exit_price": 101.5,
                "pnl": 12.5,
                "symbol": "BTC-USDT-SWAP",
            }
        ],
    }


def test_backtest_view_reexports_moved_helpers():
    assert set(HELPER_EXPORTS) == _helper_defined_names()
    for name in HELPER_EXPORTS:
        assert hasattr(backtest_view, name), name
        assert getattr(backtest_view, name) is getattr(backtest_view_helpers, name), name
    for name in SHARED_METRIC_EXPORTS:
        assert hasattr(backtest_view, name), name
        assert getattr(backtest_view, name) is getattr(backtest_view_helpers, name), name
    # 既有测试依赖的 ai_errors 别名保持同一对象。
    assert backtest_view._redact_sensitive is ai_errors.redact_sensitive
    assert backtest_view._sanitize_ai_markdown is ai_errors.sanitize_ai_markdown
    # 公开 __all__ 不变，确保 `from ... import *` 兼容。
    assert backtest_view.__all__ == [
        "EquityCurveWidget",
        "BacktestTab",
        "MetricCard",
        "AIAnalysisDialog",
        "AIAnalysisErrorDialog",
    ]


def test_moved_classes_keep_identity_and_live_in_new_modules():
    assert backtest_view.EquityCurveWidget is EquityCurveWidget
    assert EquityCurveWidget is backtest_equity_curve.EquityCurveWidget
    assert EquityCurveWidget.__module__ == "tradingflow.native.backtest_equity_curve"

    assert backtest_view.AIAnalysisErrorDialog is AIAnalysisErrorDialog
    assert AIAnalysisErrorDialog is backtest_ai_dialogs.AIAnalysisErrorDialog
    assert AIAnalysisErrorDialog.__module__ == "tradingflow.native.backtest_ai_dialogs"

    assert backtest_view.AIAnalysisDialog is AIAnalysisDialog
    assert AIAnalysisDialog is backtest_ai_dialogs.AIAnalysisDialog
    assert AIAnalysisDialog.__module__ == "tradingflow.native.backtest_ai_dialogs"

    for cls in (BacktestTab, MetricCard, _EmptyChartArt):
        assert cls is getattr(backtest_view, cls.__name__)
        assert cls.__module__ == "tradingflow.native.backtest_view"


@pytest.mark.parametrize(
    "filename",
    ["backtest_view_helpers.py", "backtest_equity_curve.py", "backtest_ai_dialogs.py"],
)
def test_new_modules_do_not_import_backtest_view(filename):
    source = (NATIVE / filename).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").endswith("backtest_view"), (filename, node.module)
        elif isinstance(node, ast.Import):
            assert all(not alias.name.endswith("backtest_view") for alias in node.names), filename
    assert "from .backtest_view import" not in source


def test_offscreen_equity_curve_instantiation(qt_app):
    widget = EquityCurveWidget({})
    try:
        assert widget.accessibleName() == "权益曲线"
        assert widget.sizeHint() == QSize(820, 240)
        assert widget.minimumSizeHint() == QSize(360, 208)
        assert not widget.has_data()

        widget.resize(820, 240)
        assert widget.grab().width() == 820
        assert widget._paint_error == ""

        widget.set_result(_result())
        assert widget.has_data()
        assert len(widget._times) == 25
        assert len(widget._trade_events) == 1

        widget._set_hover(4)
        assert widget.grab().width() == 820
        assert widget._paint_error == ""
        assert len(widget._trade_marks) == 2

        widget.clear()
        assert not widget.has_data()
    finally:
        widget.deleteLater()


def test_offscreen_ai_error_dialog_instantiation(qt_app):
    dialog = AIAnalysisErrorDialog(kind="error", message="测试失败", code="E_SPLIT", allow_retry=True)
    try:
        assert dialog.objectName() == "aiErrorDialog"
        assert dialog.windowTitle() == "AI 回测分析失败"
        assert dialog.retry_btn is not None
        assert dialog._code == "E_SPLIT"
        assert dialog.retry_requested is False
        dialog._on_retry()
        assert dialog.retry_requested is True
    finally:
        dialog.deleteLater()

    unconfigured = AIAnalysisErrorDialog(kind="unconfigured")
    try:
        assert unconfigured.objectName() == "aiErrorDialog"
        assert unconfigured.windowTitle() == "尚未配置智能体 API"
        assert unconfigured.retry_btn is None
    finally:
        unconfigured.deleteLater()


def test_offscreen_ai_analysis_dialog_instantiation(qt_app):
    analysis = {"analysis": "## 结论\n\n拆分后报告正文。", "model": "test-model"}
    dialog = AIAnalysisDialog(analysis, result=_result())
    try:
        assert dialog.objectName() == "aiAnalysisDialog"
        assert dialog.windowTitle() == "AI 回测分析报告"
        assert dialog.analysis_markdown() == "## 结论\n\n拆分后报告正文。"
        full = dialog.full_markdown()
        assert full.startswith("# AI 回测分析报告")
        assert "拆分后报告正文。" in full
        assert dialog.default_save_path().endswith(".md")
        assert dialog.body_stack.count() == 2
        assert dialog._body_rendered or dialog._plain_mode

        dialog._toggle_plain_mode()
        assert dialog.body_stack.currentIndex() == 1
        dialog._toggle_plain_mode()
        assert dialog.body_stack.currentIndex() == 0
    finally:
        dialog.deleteLater()


def test_offscreen_metric_card_and_empty_chart_art(qt_app):
    colors = palette({})
    card = MetricCard("累计收益", colors)
    try:
        assert card.objectName() == "btMetric"
        assert card.title_label.text() == "累计收益"
        assert card.value_label.text() == "—"
        card.set_value("+3.25%", sub="近 30 天")
        assert card.value_label.text() == "+3.25%"
        assert card.sub_label.text() == "近 30 天"
    finally:
        card.deleteLater()

    art = _EmptyChartArt(colors)
    try:
        assert art.size() == QSize(88, 74)
        assert art.grab().width() == 88
    finally:
        art.deleteLater()


class _Controller:
    def list_schemes(self):
        return {}

    def list_results(self, *_args, **_kwargs):
        return {"results": []}


class _Bridge:
    """BacktestTab 构造与空刷新所需的最小 bridge 替身。"""

    def __init__(self):
        self.controller = _Controller()
        self.data_dir = "."

    def get_ui(self):
        return {}

    def bootstrap(self):
        return {"backtest": {"bars": 600, "default_timeframe": "15m"}}

    def get_backtest_source(self):
        return {
            "ok": True,
            "source": "synthetic",
            "display_name": "合成演示数据",
            "is_demo": True,
            "live_sync": False,
        }

    def scheme(self, _scheme_id=None):
        return None

    def latest_result(self, _scheme_id=None):
        return None


def test_offscreen_backtest_tab_instantiation(qt_app):
    tab = BacktestTab(_Bridge())
    try:
        assert tab.objectName() == "btRoot"
        assert isinstance(tab, BacktestTab)
        assert isinstance(tab.equity_widget, EquityCurveWidget)
        for signal_name in ("resultReady", "backtestStarted", "backtestFinished"):
            assert hasattr(tab, signal_name), signal_name

        tab._render_result(_result())
        assert tab.equity_widget.has_data()
        assert len(tab._metric_cards) == 12
        assert all(isinstance(card, MetricCard) for card in tab._metric_cards)
    finally:
        tab.deleteLater()
        _pump(qt_app, 4)
        shutdown_async(timeout_ms=1000)
