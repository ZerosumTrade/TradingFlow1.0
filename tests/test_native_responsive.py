"""Offscreen responsive-layout probes for TradingFlow native views.

The parent test process launches one isolated Qt process per DPR so that
QT_SCALE_FACTOR is applied before QApplication is created.  Each probe resizes
the same dock/sidebar/dialog instances through the supported window matrix and
checks geometry, scrolling reachability and elision without opening a desktop
window or starting the application.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget

from tradingflow.native.backtest_view import BacktestTab
from tradingflow.native.dialogs import (
    ArmDialog,
    AutoTradeDialog,
    ConfirmDialog,
    FavoritesDialog,
    HelpDialog,
    OrderConfirmDialog,
    SettingsDialog,
)
from tradingflow.native.dock_tabs import DockTabs
from tradingflow.native.order_panel import OrderPanel
from tradingflow.native.strategy_lab import StrategyLabDialog
from tradingflow.native.studio import FactorStudioDialog
from tradingflow.native.watchlist import WatchlistPanel

ROOT = Path(__file__).resolve().parent.parent
MATRIX = ((1366, 768), (1536, 864), (1920, 1080), (1180, 720))


def _scheme():
    return {
        "id": "responsive_demo",
        "name": "响应式多因子验证方案",
        "description": "用于离屏布局验证的中文长描述，确保在窄栏中正确省略而不是硬裁切。" * 3,
        "timeframe": "15m",
        "enabled": True,
        "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "DOGE-USDT-SWAP", "ADA-USDT-SWAP"],
        "tags": ["趋势", "动量", "波动率", "组合", "测试"],
        "factors": [
            {
                "id": "ema_fast",
                "name": "快速指数移动平均线 EMA Fast",
                "kind": "builtin",
                "indicator": "ema",
                "params": {"period": 9},
                "enabled": True,
                "search_space": [{"param": "period", "min": 5, "max": 15, "step": 5, "values": [5, 10, 15]}],
            },
            {
                "id": "rsi_slow",
                "name": "慢速相对强弱指标 RSI Slow",
                "kind": "builtin",
                "indicator": "rsi",
                "params": {"period": 21, "overbought": 70, "oversold": 30},
                "enabled": True,
            },
        ],
        "signals": {
            "long_entry": {"all": [{"left": "ema_fast", "op": "cross_above", "right": "rsi_slow"}]},
            "short_entry": {"any": [{"left": "rsi_slow", "op": ">", "right": 70}]},
        },
    }


def _result():
    now = 1_700_000_000_000
    return {
        "result_id": "responsive_result",
        "scheme_id": "responsive_demo",
        "scheme_name": "响应式多因子验证方案",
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
            {"time": now + index * 900_000, "equity": 100000.0 + index * 125.0, "benchmark": 100000.0 + index * 40.0}
            for index in range(25)
        ],
        "trades": [],
    }


class _Controller:
    def __init__(self, scheme):
        self._scheme = scheme

    def list_schemes(self):
        return {"schemes": [self._scheme], "active_scheme_id": self._scheme["id"]}

    def list_results(self, _scheme_id):
        return {"results": [{"result_id": "responsive_result", "created_at_ms": 1_700_000_000_000, "metrics": {"total_return_pct": 3.25}}]}

    def get_symbols(self):
        return {"symbols": [
            {"symbol": "BTC-USDT-SWAP", "display": "BTC/USDT · 永续", "name": "比特币 永续", "base": "BTC", "quote": "USDT", "kind": "linear", "price_precision": 2, "contract_size": 1, "lot_step": 0.01, "min_lots": 0.01, "max_lots": 500},
            {"symbol": "ETH-USDT-SWAP", "display": "ETH/USDT · 永续", "name": "以太坊 永续", "base": "ETH", "quote": "USDT", "kind": "linear", "price_precision": 2, "contract_size": 1, "lot_step": 0.01, "min_lots": 0.01, "max_lots": 500},
        ]}


class _Bridge:
    def __init__(self):
        self._scheme = _scheme()
        self.controller = _Controller(self._scheme)

    def get_ui(self):
        return {"layout": {"watchlist_width": 220, "order_panel_width": 316, "dock_height": 330}}

    def bootstrap(self):
        return {
            "symbols": self.controller.get_symbols()["symbols"],
            "favorites": {"groups": [{"id": "g1", "name": "主组"}], "items": {}},
            "active_scheme": self._scheme,
            "active_scheme_id": self._scheme["id"],
            "latest_result": _result(),
            "risk": {"max_drawdown_pct": 18.0, "max_order_notional": 10000.0},
            "ui": self.get_ui(),
            "paths": {"data_dir": "data", "config_dir": "config", "logs_dir": "logs"},
            "data_source": {"active": "synthetic", "is_demo": True},
        }

    def snapshot(self):
        return {"mode": "live", "live": {"armed": False}, "tickers": {}, "account": {}, "risk": {}, "positions": [], "orders": []}

    def scheme(self, _scheme_id=None):
        return self._scheme

    def schemes(self):
        return [self._scheme]

    def latest_result(self, _scheme_id=None):
        return _result()

    def indicators(self):
        return [{"id": "ema", "name": "EMA", "kind": "builtin", "description": "指数移动平均线", "params": [{"name": "period", "type": "int", "default": 9, "min": 2, "max": 50, "step": 1}]}]

    def sparklines(self):
        return {"sparklines": {}}

    def update_favorites(self, payload):
        return payload

    def orderbook(self, _symbol, depth=16):
        return {"bids": [[100.0 - i, 2.0 + i] for i in range(depth)], "asks": [[100.1 + i, 1.0 + i] for i in range(depth)], "ts": 1_700_000_000_000, "simulated": True}

    def trades(self, _symbol, limit=30):
        return [{"ts": 1_700_000_000_000 - index * 1000, "price": 100.0 + index, "size": 0.5 + index, "side": "buy" if index % 2 else "sell"} for index in range(limit)]

    def logs(self, _category="all", _limit=120):
        return {"logs": [{"ts_ms": 1_700_000_000_000, "category": "system", "level": "INFO", "message": "响应式布局离屏测试日志", "data": {"sample": index}} for index in range(20)]}

    def exchange_settings(self):
        return {"adapter": "paper", "environment": "simulated", "configured": True}

    def ai_settings(self):
        return {"configured": False, "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"}

    def get_risk_settings(self):
        return {"settings": {}, "locked": False}

    def paths_public(self):
        return {"data_dir": "data", "config_dir": "config", "logs_dir": "logs"}

    def list_factor_library(self):
        return {"factors": []}

    def list_factor_formulas(self):
        return {"formulas": []}

    def community_indicators(self, include_code=False):
        return {"indicators": []}

    def get_backtest_source(self):
        return {"ok": True, "source": "synthetic", "display_name": "合成演示数据", "is_demo": True, "live_sync": False}

    def klines(self, _symbol, _timeframe, limit=1200):
        return {"klines": [{"time": 1_700_000_000_000 + index * 900_000, "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5, "volume": 10.0} for index in range(min(limit, 30))]}


def _pump(app, rounds=4):
    for _ in range(rounds):
        app.processEvents()


def _rect_in(widget: QWidget, ancestor: QWidget) -> QRect:
    return QRect(widget.mapTo(ancestor, QPoint(0, 0)), widget.size())


def _assert_inside(widget: QWidget, ancestor: QWidget, label: str):
    rect = _rect_in(widget, ancestor)
    assert ancestor.rect().contains(rect), "%s outside %s: %s vs %s" % (label, ancestor.objectName(), rect, ancestor.rect())


def _ensure_visible(scroll: QScrollArea, widget: QWidget, label: str):
    scroll.ensureWidgetVisible(widget)
    _pump(QApplication.instance(), 3)
    _assert_inside(widget, scroll.viewport(), label)


def _assert_elided(label: QLabel, name: str):
    if not label.isVisible() or not label.text():
        return
    needed = QFontMetrics(label.font()).horizontalAdvance(label.text())
    assert needed <= label.width() + 3, "%s not elided: %d > %d (%s)" % (name, needed, label.width(), label.text())


def _make_host(app, bridge: _Bridge):
    host = QWidget()
    host.setObjectName("responsiveHost")
    root = QVBoxLayout(host)
    root.setContentsMargins(0, 0, 0, 0)
    splitter = QSplitter(Qt.Orientation.Horizontal, host)
    splitter.setChildrenCollapsible(False)
    splitter.setHandleWidth(7)
    watch = WatchlistPanel(bridge, bridge.get_ui())
    watch.apply_bootstrap(bridge.bootstrap())
    watch.apply_snapshot({"mode": "live", "tickers": {"BTC-USDT-SWAP": {"price": 123456.78, "change_pct_24h": 2.35}}, "adapter": {"connected": True}})
    center = QWidget()
    center.setObjectName("responsiveCenter")
    center_split = QSplitter(Qt.Orientation.Vertical, center)
    center_split.setChildrenCollapsible(False)
    center_split.setHandleWidth(7)
    chart = QWidget()
    chart.setObjectName("chartPlaceholder")
    chart.setMinimumHeight(230)
    chart_layout = QVBoxLayout(chart)
    chart_layout.addWidget(QLabel("chart placeholder"))
    dock = DockTabs(bridge, bridge.get_ui())
    dock.apply_bootstrap(bridge.bootstrap())
    dock.set_scheme(_scheme())
    dock.apply_snapshot({"mode": "live", "tickers": {}})
    center_split.addWidget(chart)
    center_split.addWidget(dock)
    center_split.setStretchFactor(0, 1)
    center_split.setStretchFactor(1, 0)
    center_layout = QVBoxLayout(center)
    center_layout.setContentsMargins(0, 0, 0, 0)
    center_layout.addWidget(center_split)
    order = OrderPanel(bridge, bridge.get_ui())
    order.apply_bootstrap(bridge.bootstrap())
    order.set_symbol("BTC-USDT-SWAP", bridge.controller.get_symbols()["symbols"][0])
    order.apply_snapshot({
        "mode": "live",
        "live": {"armed": False},
        "tickers": {"BTC-USDT-SWAP": {"bid": 123456.78, "ask": 123457.01, "price": 123456.9}},
        "account": {"equity": 123456789.12, "available": 98765432.1, "margin_used": 1234567.89, "unrealized_pnl": 12345.67, "balance": 122222222.22},
        "risk": {"drawdown_pct": 2.5},
        "positions": [{"symbol": "BTC-USDT-SWAP", "side": "long", "lots": 12.345, "entry_price": 120000.12, "mark_price": 123456.78, "unrealized_pnl": 12345.67, "unrealized_pnl_pct": 2.35, "leverage": 5, "margin": 24691.35, "liquidation_price": 98000.0}],
        "orders": [{"id": "responsive-order-1234567890", "symbol": "BTC-USDT-SWAP", "side": "buy", "order_type": "limit", "reduce_only": False, "lots": 1.25, "price": 120000.0, "status": "live", "created_at": 1_700_000_000_000}],
    })
    splitter.addWidget(watch)
    splitter.addWidget(center)
    splitter.addWidget(order)
    splitter.setStretchFactor(0, 0)
    splitter.setStretchFactor(1, 1)
    splitter.setStretchFactor(2, 0)
    root.addWidget(splitter)
    return host, splitter, center_split, watch, dock, order


def _check_host(app, bridge, host, splitter, center_split, watch, dock, order, size):
    host.resize(*size)
    splitter.setSizes([220, size[0] - 220 - 316 - 14, 316])
    center_split.setSizes([max(230, size[1] - 330 - 7), 330])
    _pump(app, 6)
    assert watch.width() == 220, (size, watch.width())
    assert watch.minimumSizeHint().width() <= 204
    assert watch.sizeHint().width() == 220
    _assert_inside(watch.search_edit, watch, "watch search")
    _assert_inside(watch.popout_btn, watch, "watch popout")
    assert watch.rows_scroll.horizontalScrollBar().maximum() == 0
    for row in watch._rows.values():
        _assert_inside(row.star_btn, row, "watch star")
        _assert_elided(row.sym_label, "watch symbol")
        _assert_elided(row.name_label, "watch name")
        _assert_elided(row.price_label, "watch price")
    _ensure_visible(watch.rows_scroll, watch._rows["ETH-USDT-SWAP"], "watch second row")

    assert order.ticket_scroll.horizontalScrollBar().maximum() == 0
    _ensure_visible(order.ticket_scroll, order.buy_btn, "order buy")
    _ensure_visible(order.ticket_scroll, order.sell_btn, "order sell")
    _ensure_visible(order.ticket_scroll, order.close_long_btn, "order close long")
    _assert_inside(order.risk_settings_btn, order, "order risk settings")
    _assert_elided(order.equity_label, "order equity")
    position_row = order.positions_page[1].itemAt(0).widget()
    order_row = order.orders_page[1].itemAt(0).widget()
    _ensure_visible(order.positions_page[0], position_row.findChild(QPushButton), "position close")
    order.ord_tab_btn.click()
    _pump(app, 3)
    _ensure_visible(order.orders_page[0], order_row.findChild(QPushButton), "order cancel")
    order.pos_tab_btn.click()
    _pump(app, 3)

    assert dock.width() == center_split.widget(1).width()
    for button in dock.tab_buttons.values():
        _assert_inside(button, dock.header, "dock tab")
    _assert_inside(dock.collapse_btn, dock.header, "dock collapse")
    _assert_inside(dock.popout_btn, dock.header, "dock popout")
    scheme_card = dock.strategy_page.scheme_name.parentWidget()
    factor_card = dock.strategy_page.factor_scroll.parentWidget()
    signal_card = dock.strategy_page.latest_reason.parentWidget()
    for card in (scheme_card, factor_card, signal_card):
        _assert_inside(card, dock.strategy_page, "strategy card")
    _assert_inside(dock.strategy_page.studio_btn, scheme_card, "strategy studio button")
    _assert_inside(dock.strategy_page.backtest_btn, scheme_card, "strategy backtest button")
    for item in dock.strategy_page._factor_labels:
        _assert_elided(item["name_lb"], "factor name")
        _assert_elided(item["ind_lb"], "factor indicator")
        _assert_elided(item["sub_lb"], "factor params")

    dock.select_tab("depth", refresh=False)
    _pump(app)
    _assert_inside(dock.depth_page.symbol_label, dock.depth_page, "depth symbol")
    _assert_inside(dock.depth_page.updated_label, dock.depth_page, "depth updated")
    visible_top = [widget for widget in (dock.depth_page.symbol_label, dock.depth_page.source_badge, dock.depth_page.last_label, dock.depth_page.spread_caption, dock.depth_page.spread_label, dock.depth_page.ratio_caption, dock.depth_page.ratio_label, dock.depth_page.ratio_bar, dock.depth_page.updated_label) if widget.isVisible()]
    for index, first in enumerate(visible_top):
        for second in visible_top[index + 1:]:
            assert not _rect_in(first, dock.depth_page).intersects(_rect_in(second, dock.depth_page)), (size, first.text(), second.text())
    dock.select_tab("logs", refresh=False)
    _pump(app)
    if dock.logs_page._chips:
        last = list(dock.logs_page._chips.values())[-1]
        _ensure_visible(dock.logs_page.chip_scroll, last, "log chip")
    _assert_inside(dock.logs_page.status_label, dock.logs_page, "log status")

    dock.select_tab("backtest", refresh=False)
    _pump(app, 8)
    bt = dock._bt
    assert isinstance(bt, BacktestTab)
    bt._render_result(_result())
    _pump(app, 8)
    _ensure_visible(bt.page_scroll, bt.run_btn, "backtest run")
    _ensure_visible(bt.page_scroll, bt.history_combo, "backtest history")
    _ensure_visible(bt.page_scroll, bt.range_combo, "backtest range")
    _ensure_visible(bt.page_scroll, bt.range_start_edit, "backtest start")
    _ensure_visible(bt.page_scroll, bt.range_end_edit, "backtest end")
    assert bt.trades_table.horizontalScrollBar().maximum() >= 0
    assert len(bt._metric_cards) == 12
    for card in bt._metric_cards:
        _assert_inside(card, bt.metrics_host, "metric card")
    dock.select_tab("strategy", refresh=False)

    # Drag width restoration remains possible; compact row layout must follow.
    splitter.setSizes([300, size[0] - 300 - 316 - 14, 316])
    _pump(app, 5)
    assert watch.width() == 300
    for row in watch._rows.values():
        _assert_inside(row.star_btn, row, "restored watch star")
    splitter.setSizes([220, size[0] - 220 - 316 - 14, 316])
    _pump(app, 3)


def _dialog_size(screen_size, preferred):
    return min(preferred[0], max(320, screen_size[0] - 32)), min(preferred[1], max(240, screen_size[1] - 32))


def _check_dialogs(app, bridge, screen_size):
    settings = SettingsDialog(bridge, bridge.get_ui(), bridge.bootstrap(), bridge.snapshot())
    settings.resize(*_dialog_size(screen_size, (1000, 700)))
    settings.show()
    _pump(app, 6)
    for index in range(settings.stack.count()):
        settings.stack.setCurrentIndex(index)
        _pump(app, 3)
        assert settings.stack.currentWidget().verticalScrollBar().maximum() >= 0
    settings.nav.setCurrentRow(6)
    _pump(app, 4)
    risk_scroll = settings.stack.currentWidget()
    _ensure_visible(risk_scroll, settings.risk_save_btn, "risk save")
    _ensure_visible(risk_scroll, settings.risk_lock_btn, "risk lock")
    _assert_inside(settings.save_btn, settings, "settings save")
    _assert_inside(settings.cancel_btn, settings, "settings cancel")
    settings.resize(*_dialog_size(screen_size, (860, 640)))
    _pump(app, 5)
    _assert_inside(settings.save_btn, settings, "compact settings save")
    for size in MATRIX:
        settings.resize(*_dialog_size(size, (1200, 760)))
        _pump(app, 4)
        _assert_inside(settings.save_btn, settings, "matrix settings save")
        _assert_inside(settings.cancel_btn, settings, "matrix settings cancel")
        _ensure_visible(risk_scroll, settings.risk_save_btn, "matrix risk save")
    settings.deleteLater()

    studio = FactorStudioDialog(bridge, bridge._scheme["id"])
    studio.resize(*_dialog_size(screen_size, (1260, 760)))
    studio.show()
    _pump(app, 10)
    _assert_inside(studio.header_close_btn, studio, "studio close")
    _assert_inside(studio.strategy_lab_btn, studio, "studio lab entry")
    _assert_inside(studio.ai_optimize_btn, studio, "studio AI entry")
    _assert_inside(studio.save_btn, studio, "studio save")
    _assert_inside(studio.save_backtest_btn, studio, "studio save backtest")
    _assert_inside(studio.id_edit, studio.editor_area, "studio id")
    _assert_inside(studio.tf_combo, studio.editor_area, "studio timeframe")
    _assert_inside(studio.enabled_cb, studio.editor_area, "studio enabled")
    for button in studio._symbol_buttons.values():
        _assert_inside(button, studio.symbols_host, "studio symbol chip")
    checks = {
        0: studio.add_factor_btn,
        1: studio.graph_edit_btn,
        2: studio.json_apply_btn,
        studio._formula_tab_index: studio.formula_validate_btn,
        studio._strategy_lab_tab_index: studio._strategy_lab_panel.start_btn,
    }
    for index, button in checks.items():
        studio.tabs.setCurrentIndex(index)
        _pump(app, 5)
        if index == studio._formula_tab_index:
            _ensure_visible(studio.formula_editor_scroll, button, "studio formula action")
        elif index == studio._strategy_lab_tab_index:
            _assert_inside(button, studio._strategy_lab_panel, "studio lab start")
            for action in studio._strategy_lab_panel._header_action_buttons:
                _assert_inside(action, studio._strategy_lab_panel, "embedded lab action")
        else:
            _assert_inside(button, studio.tabs.widget(index), "studio tab action")
    studio.resize(*_dialog_size(screen_size, (900, 520)))
    _pump(app, 6)
    _assert_inside(studio.save_btn, studio, "compact studio save")
    _assert_inside(studio.id_edit, studio.editor_area, "compact studio id")
    _assert_inside(studio.strategy_lab_btn, studio, "compact studio lab entry")
    _assert_inside(studio.ai_optimize_btn, studio, "compact studio AI entry")
    for size in MATRIX:
        studio.resize(*_dialog_size(size, (1260, 760)))
        _pump(app, 5)
        _assert_inside(studio.save_btn, studio, "matrix studio save")
        _assert_inside(studio.save_backtest_btn, studio, "matrix studio save backtest")
        _assert_inside(studio.id_edit, studio.editor_area, "matrix studio id")
        _assert_inside(studio.tf_combo, studio.editor_area, "matrix studio timeframe")
    studio.deleteLater()

    lab = StrategyLabDialog(bridge, _scheme(), ui=bridge.get_ui())
    lab.resize(*_dialog_size(screen_size, (1100, 700)))
    lab.show()
    _pump(app, 6)
    _assert_inside(lab.close_btn, lab, "lab close")
    for button in lab.panel._header_action_buttons:
        _assert_inside(button, lab.panel, "lab header action")
    for index in range(lab.panel.tabs.count()):
        lab.panel.tabs.setCurrentIndex(index)
        _pump(app, 3)
        scroll = lab.panel.tabs.widget(index)
        target = {
            0: lab.panel.search_space_table,
            1: lab.panel.forward_trials_table,
            2: lab.panel.legs_table,
            3: lab.panel.replay_play_btn,
        }[index]
        _ensure_visible(scroll, target, "lab page control")
    for size in MATRIX:
        lab.resize(*_dialog_size(size, (1240, 780)))
        _pump(app, 4)
        _assert_inside(lab.close_btn, lab, "matrix lab close")
        for button in lab.panel._header_action_buttons:
            _assert_inside(button, lab.panel, "matrix lab header action")
    lab.close()
    lab.deleteLater()

    arm = ArmDialog(bridge, bridge.get_ui(), bridge.bootstrap(), bridge.snapshot())
    auto = AutoTradeDialog(bridge, bridge.get_ui(), bridge.bootstrap(), bridge.snapshot())
    order = OrderConfirmDialog(bridge, {"symbol": "BTC-USDT-SWAP", "action": "open_long", "order_type": "market", "lots": 1.0, "ref_price": 100.0, "notional": 100.0, "margin": 20.0, "fee": 0.04, "leverage": 5.0, "mode": "live", "env_label": "PAPER · 模拟盘"}, bridge.get_ui())
    favorites = FavoritesDialog(bridge, bridge.bootstrap()["favorites"], bridge.controller.get_symbols()["symbols"], bridge.get_ui())
    help_dialog = HelpDialog(bridge.get_ui(), bridge.bootstrap(), bridge.snapshot())
    confirm = ConfirmDialog(parent=None, title="确认", message="离屏布局确认框测试")
    for dialog in (arm, auto, order, favorites, help_dialog, confirm):
        dialog.resize(*_dialog_size(screen_size, (900, 620)))
        dialog.show()
        _pump(app, 5)
        if isinstance(dialog, ArmDialog):
            _ensure_visible(dialog.content_scroll, dialog.phrase_edit, "arm phrase")
            _assert_inside(dialog.cancel_btn, dialog, "arm cancel")
            _assert_inside(dialog.confirm_btn, dialog, "arm confirm")
        elif isinstance(dialog, AutoTradeDialog):
            body_label = next(label for label in dialog.content_scroll.widget().findChildren(QLabel) if label.isVisible())
            _ensure_visible(dialog.content_scroll, body_label, "auto body")
            _assert_inside(dialog.cancel_btn, dialog, "auto cancel")
            _assert_inside(dialog.confirm_btn, dialog, "auto confirm")
        elif isinstance(dialog, OrderConfirmDialog):
            body_label = dialog.content_scroll.widget().findChild(QLabel)
            _ensure_visible(dialog.content_scroll, body_label, "order body")
            _assert_inside(dialog.cancel_btn, dialog, "order cancel")
            _assert_inside(dialog.confirm_btn, dialog, "order confirm")
        elif isinstance(dialog, FavoritesDialog):
            _assert_inside(dialog.save_btn, dialog, "favorites save")
            _assert_inside(dialog.cancel_btn, dialog, "favorites cancel")
        elif isinstance(dialog, HelpDialog):
            _assert_inside(dialog.close_btn, dialog, "help close")
        else:
            _assert_inside(dialog.ok_btn, dialog, "confirm ok")
            _assert_inside(dialog.cancel_btn, dialog, "confirm cancel")
        if isinstance(dialog, (ArmDialog, AutoTradeDialog, OrderConfirmDialog)):
            footer_buttons = (dialog.cancel_btn, dialog.confirm_btn)
        elif isinstance(dialog, FavoritesDialog):
            footer_buttons = (dialog.cancel_btn, dialog.save_btn)
        elif isinstance(dialog, HelpDialog):
            footer_buttons = (dialog.close_btn,)
        else:
            footer_buttons = (dialog.cancel_btn, dialog.ok_btn)
        for size in MATRIX:
            dialog.resize(*_dialog_size(size, (1000, 700)))
            _pump(app, 3)
            for button in footer_buttons:
                _assert_inside(button, dialog, "matrix dialog footer")
        dialog.deleteLater()
    _pump(app, 4)


def _probe(dpr: float) -> dict:
    app = QApplication.instance() or QApplication([])
    actual_dpr = float(app.devicePixelRatio())
    assert math.isclose(actual_dpr, dpr, abs_tol=0.01), (actual_dpr, dpr)
    screen_size = (max(320, int(1366 / dpr)), max(240, int(768 / dpr)))
    fake_screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, *screen_size))
    from unittest.mock import patch

    report = {"dpr": actual_dpr, "screen": screen_size, "sizes": [], "dialogs": True}
    with patch.object(QApplication, "primaryScreen", return_value=fake_screen):
        bridge = _Bridge()
        host, splitter, center_split, watch, dock, order = _make_host(app, bridge)
        host.show()
        _pump(app, 8)
        for size in MATRIX:
            _check_host(app, bridge, host, splitter, center_split, watch, dock, order, size)
            report["sizes"].append(size)
        _check_dialogs(app, bridge, screen_size)
        host.deleteLater()
        _pump(app, 6)
    from tradingflow.native.bridge import shutdown_async
    shutdown_async(timeout_ms=1000)
    return report


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5])
def test_native_views_resize_offscreen_across_dpr_matrix(tmp_path, dpr):
    result_path = tmp_path / ("responsive-%s.json" % dpr)
    log_path = tmp_path / ("responsive-%s.log" % dpr)
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_SCALE_FACTOR"] = str(dpr)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    with log_path.open("w", encoding="utf-8") as log:
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--probe", str(dpr), str(result_path)],
            cwd=str(ROOT),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=180,
            check=False,
        )
    if proc.returncode != 0:
        pytest.fail("responsive probe failed (dpr=%s):\n%s" % (dpr, log_path.read_text(encoding="utf-8", errors="replace")))
    report = json.loads(result_path.read_text(encoding="utf-8"))
    assert report["dpr"] == pytest.approx(dpr)
    assert report["sizes"] == [list(size) for size in MATRIX]
    assert report["dialogs"] is True


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--probe":
        raise SystemExit("internal probe only")
    try:
        result = _probe(float(sys.argv[2]))
        Path(sys.argv[3]).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        Path(sys.argv[3]).write_text(json.dumps({"error": traceback.format_exc()}, ensure_ascii=False, indent=2), encoding="utf-8")
        raise
