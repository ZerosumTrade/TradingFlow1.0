"""Native 策略工坊/策略实验室离线 UI 测试（offscreen，不启动桌面程序）。"""
from __future__ import annotations

import os
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QLineEdit

from tradingflow.config import ConfigStore
from tradingflow.logging import StructuredLogger
from tradingflow.native.bridge import NativeBridge, shutdown_async
from tradingflow.native.strategy_lab import (
    AIAutoOptimizeDialog,
    StrategyLabDialog,
    StrategyLabPanel,
    extract_search_space,
)
from tradingflow.native.studio import FactorEditDialog, FactorStudioDialog, _expand_search_space_values
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    shutdown_async(timeout_ms=1000)
    app.processEvents()


@pytest.fixture(autouse=True)
def _clean_async():
    yield
    shutdown_async(timeout_ms=1000)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _pump_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


def _scheme():
    return {
        "id": "demo_scheme",
        "name": "Demo Strategy",
        "timeframe": "15m",
        "symbols": ["BTC-USDT-SWAP"],
        "factors": [
            {
                "id": "ema_fast",
                "name": "EMA Fast",
                "kind": "builtin",
                "indicator": "ema",
                "params": {"period": 9},
                "enabled": True,
                "search_space": [{"param": "period", "min": 5, "max": 15, "step": 5, "values": [5, 10, 15]}],
            }
        ],
        "signals": {"long_entry": {"all": [{"left": "ema_fast", "op": ">", "right": 0}]}},
    }


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.thread_ids = []

    def schemes(self):
        return []

    def ai_settings(self):
        return {"configured": False}

    def list_factor_formulas(self):
        return {"formulas": []}

    def community_indicators(self, include_code=False):
        return {"indicators": []}

    def klines(self, symbol, timeframe, limit=1200):
        return {"klines": [{"time": 1_700_000_000_000 + index * 900_000, "open": 100.0 + index, "high": 101.0 + index, "low": 99.0 + index, "close": 100.5 + index, "volume": 10.0} for index in range(30)]}

    def list_factor_library(self):
        return {"factors": []}

    def optimize_strategy(self, payload):
        self.calls.append(("optimize", payload))
        self.thread_ids.append(threading.get_ident())
        return {
            "ok": True,
            "objective": payload.get("objective"),
            "trials": [
                {"params": {"ema_fast": {"period": 5}}, "metrics": {"total_return_pct": 1.0, "max_drawdown_pct": 2.0, "sharpe": 0.5, "profit_factor": 1.1, "total_trades": 2}},
                {"params": {"ema_fast": {"period": 10}}, "metrics": {"total_return_pct": 4.0, "max_drawdown_pct": 3.0, "sharpe": 1.2, "profit_factor": 1.8, "total_trades": 4}},
            ],
            "best": {"params": {"ema_fast": {"period": 10}}, "metrics": {"total_return_pct": 4.0, "max_drawdown_pct": 3.0, "sharpe": 1.2, "profit_factor": 1.8, "total_trades": 4}, "result": {}},
            "forward": {"enabled": False, "trials": [], "best": None, "robustness": {}},
            "elapsed_ms": 12,
        }

    def forward_validate_strategy(self, payload):
        self.calls.append(("forward", payload))
        self.thread_ids.append(threading.get_ident())
        return {
            "ok": True,
            "trials": [],
            "best": None,
            "forward": {
                "enabled": True,
                "split_time": 1_700_000_000_000,
                "trials": [{"train_rank": 1, "forward_rank": 1, "params": {"ema_fast": {"period": 10}}, "metrics": {"total_return_pct": 2.5, "max_drawdown_pct": 1.5, "sharpe": 1.1, "profit_factor": 1.6, "total_trades": 3}}],
                "best": {"params": {"ema_fast": {"period": 10}}, "metrics": {"total_return_pct": 2.5, "max_drawdown_pct": 1.5, "sharpe": 1.1, "profit_factor": 1.6, "total_trades": 3}},
                "robustness": {"forward_rank": 1, "degradation_pct": 10.0, "profitable_trials": 1, "evaluated_trials": 1, "robust": True},
            },
            "elapsed_ms": 8,
        }

    def run_portfolio_backtest(self, payload):
        self.calls.append(("portfolio", payload))
        self.thread_ids.append(threading.get_ident())
        return {
            "ok": True,
            "legs": [{"name": "Demo Strategy", "weight": 1.0, "allocation": 100000, "metrics": {"total_return_pct": 4.0, "max_drawdown_pct": 3.0, "sharpe": 1.2, "total_trades": 4, "win_rate_pct": 50.0}, "trades": [], "equity_curve": []}],
            "portfolio": {"metrics": {"total_return_pct": 4.0, "max_drawdown_pct": 3.0, "sharpe": 1.2, "trade_count": 4}, "equity_curve": [], "correlation": [[1.0]], "trade_count": 4},
            "elapsed_ms": 9,
        }

    def run_event_replay(self, payload):
        self.calls.append(("replay", payload))
        self.thread_ids.append(threading.get_ident())
        return {
            "ok": True,
            "mode": "tick",
            "event_count": 3,
            "bars": 3,
            "metrics": {"total_return_pct": 1.0, "max_drawdown_pct": 0.5, "total_trades": 1},
            "events": [
                {"time": 1_700_000_000_000, "price": 100.0, "qty": 2.0, "side": "buy", "kind": "trade"},
                {"time": 1_700_000_001_000, "price": 101.0, "qty": 1.0, "side": "sell", "kind": "trade"},
                {"time": 1_700_000_002_000, "price": 102.0, "qty": 3.0, "side": "buy", "kind": "trade"},
            ],
            "fills": [{"id": 1, "event_index": 1, "time": 1_700_000_001_000, "action": "open_long", "side": "buy", "qty": 1.0, "price": 101.0, "fee": 0.1, "balance_after": 99999.9, "equity_after": 100001.0, "reason": "signal"}],
            "trades": [{"id": 1, "side": "long", "entry_time": 1_700_000_000_000, "exit_time": 1_700_000_001_000, "entry_price": 100.0, "exit_price": 101.0, "qty": 1.0, "pnl": 1.0, "pnl_pct": 1.0, "exit_reason": "signal"}],
            "equity_curve": [{"time": 1_700_000_000_000, "equity": 100000.0}, {"time": 1_700_000_001_000, "equity": 100001.0}, {"time": 1_700_000_002_000, "equity": 100002.0}],
            "orderflow": {"buy_volume": 5.0, "sell_volume": 1.0, "delta": 4.0, "spread_avg": 0.1, "spread_bps_avg": 1.0, "unknown_side_volume": 0.0},
            "warnings": [],
        }

    def ai_auto_optimize_strategy(self, payload):
        self.calls.append(("ai_auto", payload))
        self.thread_ids.append(threading.get_ident())
        return {"ok": False, "error": {"code": "AI_NOT_CONFIGURED", "message": "not configured"}}


class StudioBridge(FakeBridge):
    def __init__(self, scheme):
        super().__init__()
        self._scheme = scheme
        self.controller = SimpleNamespace(list_schemes=lambda: {"schemes": [scheme], "active_scheme_id": scheme["id"]})

    def get_ui(self):
        return {}

    def indicators(self):
        return [{"id": "ema", "name": "EMA", "kind": "builtin", "description": "EMA", "params": [{"name": "period", "type": "int", "default": 9, "min": 2, "max": 50, "step": 1}]}]

    def scheme(self, scheme_id):
        return self._scheme

    def latest_result(self, scheme_id=None):
        return None


def test_search_space_expansion_and_extract_limits():
    assert _expand_search_space_values(5, 15, 5, integer=True) == [5, 10, 15]
    assert _expand_search_space_values(0.1, 0.3, 0.1) == [0.1, 0.2, 0.3]
    with pytest.raises(ValueError, match="最多"):
        _expand_search_space_values(1, 101, 1, integer=True)
    with pytest.raises(ValueError, match="步长"):
        _expand_search_space_values(1, 5, 0)
    entries, warnings = extract_search_space(_scheme())
    assert entries == [{"factor_id": "ema_fast", "param": "period", "values": [5, 10, 15]}]
    assert warnings == []


def test_factor_editor_title_and_search_space_roundtrip(qt_app):
    bridge = FakeBridge()
    original = _scheme()["factors"][0]
    dialog = FactorEditDialog(
        [{"id": "ema", "name": "EMA", "kind": "builtin", "params": [{"name": "period", "type": "int", "default": 9, "min": 2, "max": 50, "step": 1}]}],
        [],
        factor=original,
        bridge=bridge,
    )
    assert dialog.windowTitle() == "策略工坊 · 因子编辑器"
    row = dialog._param_rows[0]
    assert row["search_cb"].isChecked()
    assert row["min_edit"].text() == "5" and row["max_edit"].text() == "15" and row["step_edit"].text() == "5"
    row["min_edit"].setText("6")
    row["max_edit"].setText("18")
    row["step_edit"].setText("6")
    dialog.save_to_library_cb.setChecked(False)
    dialog._on_accept()
    factor = dialog.factor()
    assert factor["search_space"] == [{"param": "period", "min": 6, "max": 18, "step": 6, "values": [6, 12, 18]}]
    dialog.close()


def test_factor_editor_rejects_invalid_search_space(qt_app):
    dialog = FactorEditDialog(
        [{"id": "ema", "name": "EMA", "kind": "builtin", "params": [{"name": "period", "type": "int", "default": 9, "min": 2, "max": 50, "step": 1}]}],
        [],
        factor=_scheme()["factors"][0],
        bridge=FakeBridge(),
    )
    row = dialog._param_rows[0]
    row["min_edit"].setText("20")
    row["max_edit"].setText("10")
    dialog._on_accept()
    assert dialog.factor() is None
    assert "最小值不能大于最大值" in dialog.error_label.text()
    dialog.close()


def test_strategy_lab_panel_tabs_payload_and_estimate(qt_app):
    panel = StrategyLabPanel(FakeBridge(), _scheme())
    assert [panel.tabs.tabText(index) for index in range(panel.tabs.count())] == ["参数寻优", "前向验证", "组合/多腿回测", "逐笔/订单流回放"]
    assert panel.search_space_table.rowCount() == 1
    assert "预计组合 3 个" in panel.search_estimate_label.text()
    payload = panel.build_optimize_payload()
    assert payload["search_space"] == [{"factor_id": "ema_fast", "param": "period", "values": [5, 10, 15]}]
    assert payload["scheme"]["factors"][0]["params"]["period"] == 9
    assert panel.findChild(QLineEdit, "strategyReplaySymbolEdit") is not None
    panel.shutdown()


def test_optimize_runs_async_populates_tables_and_applies_best(qt_app):
    bridge = FakeBridge()
    panel = StrategyLabPanel(bridge, _scheme())
    applied = []
    panel.schemeApplied.connect(applied.append)
    main_thread = threading.get_ident()
    panel.start_btn.click()
    assert _pump_until(lambda: not panel.is_running)
    assert bridge.calls and bridge.calls[0][0] == "optimize"
    assert bridge.thread_ids[0] != main_thread
    assert panel.trials_table.rowCount() == 2
    assert panel.best_table.rowCount() >= 2
    assert panel.apply_btn.isEnabled()
    panel.apply_btn.click()
    assert applied and applied[0]["factors"][0]["params"]["period"] == 10
    panel.shutdown()


def test_forward_and_portfolio_result_tables(qt_app):
    bridge = FakeBridge()
    panel = StrategyLabPanel(bridge, _scheme())
    panel.tabs.setCurrentIndex(1)
    panel.start_btn.click()
    assert _pump_until(lambda: not panel.is_running)
    assert panel.forward_trials_table.rowCount() == 1
    assert "样本外" in panel.forward_summary_label.text()
    assert panel._best_candidate["params"]["ema_fast"]["period"] == 10

    panel.tabs.setCurrentIndex(2)
    panel.start_btn.click()
    assert _pump_until(lambda: not panel.is_running)
    assert bridge.calls[-1][0] == "portfolio"
    assert panel.portfolio_legs_table.rowCount() == 1
    assert panel.correlation_table.rowCount() == 1
    assert panel.save_portfolio_btn.isEnabled()
    panel.shutdown()


def test_replay_loaded_events_support_cursor_steps_and_play(qt_app):
    panel = StrategyLabPanel(FakeBridge(), _scheme())
    panel.tabs.setCurrentIndex(3)
    panel.start_btn.click()
    assert _pump_until(lambda: not panel.is_running)
    assert panel.replay_cursor_label.text() == "1 / 3"
    assert panel.replay_event_labels["price"].text() == "100"
    panel.replay_next_btn.click()
    assert panel.replay_cursor_label.text() == "2 / 3"
    assert panel.replay_event_labels["equity"].text() == "100001"
    panel.replay_prev_btn.click()
    assert panel.replay_cursor_label.text() == "1 / 3"
    panel.replay_speed_combo.setCurrentIndex(panel.replay_speed_combo.findData(8.0))
    panel.replay_play_btn.click()
    assert _pump_until(lambda: panel._replay_index >= 2, timeout=2.0)
    assert panel.replay_cursor_label.text() == "3 / 3"
    panel.shutdown()


def test_replay_without_events_builds_labeled_synthetic_ohlc(qt_app):
    panel = StrategyLabPanel(FakeBridge(), _scheme())
    result = {"ok": True, "mode": "synthetic", "event_count": 0, "bars": 25, "metrics": {}, "trades": [], "fills": [], "equity_curve": [], "orderflow": {}}
    panel._handle_replay_result(result)
    assert panel._replay_synthetic is True
    assert panel._replay_events == []
    assert "禁止伪造价格曲线" in panel.replay_summary_label.text()

    bars = [
        {"time": 1_700_000_000_000, "open": 100.0, "high": 110.0, "low": 90.0, "close": 105.0, "volume": 10.0},
        {"time": 1_700_000_900_000, "open": 105.0, "high": 115.0, "low": 95.0, "close": 108.0, "volume": 20.0},
    ]
    panel._load_replay_events(result, {"timeframe": "15m", "bars": bars})
    assert [event["price"] for event in panel._replay_events] == [100.0, 110.0, 90.0, 105.0, 105.0, 115.0, 95.0, 108.0]
    assert [event["qty"] for event in panel._replay_events] == pytest.approx([4.0, 2.0, 2.0, 2.0, 8.0, 4.0, 4.0, 4.0])
    assert "合成 OHLC" in panel.replay_summary_label.text()
    panel.shutdown()


def test_replay_position_ratio_is_converted_to_backend_percentage(qt_app):
    panel = StrategyLabPanel(FakeBridge(), _scheme())
    panel.replay_position_spin.setValue(0.1)
    payload = panel.build_replay_payload()
    assert payload["position_size_pct"] == pytest.approx(10.0)
    panel.shutdown()


def test_portfolio_add_leg_deduplicates_current_and_saved_schemes(qt_app):
    bridge = FakeBridge()
    panel = StrategyLabPanel(bridge, _scheme())
    panel._add_current_leg()
    assert len(panel._portfolio_legs) == 1
    assert "重复" in panel.error_label.text()

    panel._saved_schemes = [_scheme()]
    panel.saved_scheme_combo.addItem("Demo", "demo_scheme")
    panel.saved_scheme_combo.setCurrentIndex(panel.saved_scheme_combo.count() - 1)
    panel._add_saved_leg()
    assert len(panel._portfolio_legs) == 1
    assert "重复" in panel.error_label.text()
    panel.shutdown()


def test_portfolio_save_requires_rerun_after_payload_change(qt_app, tmp_path, monkeypatch):
    bridge = FakeBridge()
    panel = StrategyLabPanel(bridge, _scheme())
    panel.tabs.setCurrentIndex(2)
    panel.start_btn.click()
    assert _pump_until(lambda: not panel.is_running)
    assert panel.save_portfolio_btn.isEnabled()

    panel.legs_table.item(0, 1).setText("2.0")
    assert not panel.save_portfolio_btn.isEnabled()
    output = tmp_path / "portfolio.json"
    monkeypatch.setattr("tradingflow.native.strategy_lab.QFileDialog.getSaveFileName", lambda *args, **kwargs: (str(output), "JSON"))
    panel._save_portfolio()
    assert "重新运行" in panel.error_label.text()
    assert not output.exists()

    panel.start_btn.click()
    assert _pump_until(lambda: not panel.is_running)
    assert panel.save_portfolio_btn.isEnabled()
    panel._save_portfolio()
    assert _pump_until(lambda: not panel._saving)
    wrapper = json.loads(output.read_text(encoding="utf-8"))
    assert wrapper["payload_sha256"] == panel._portfolio_result_binding["payload_sha256"]
    assert wrapper["result_sha256"] == panel._portfolio_result_binding["result_sha256"]
    assert wrapper["payload"]["legs"][0]["weight"] == 2.0
    panel.shutdown()


def test_ai_auto_unconfigured_then_local_only_apply(qt_app):
    bridge = FakeBridge()
    dialog = AIAutoOptimizeDialog(bridge=bridge, scheme=_scheme(), search_space=extract_search_space(_scheme())[0])
    dialog.show()
    qt_app.processEvents()
    assert dialog.unconfigured_label.isVisible()
    dialog.start_btn.click()
    assert _pump_until(lambda: not dialog._running)
    assert dialog.error_banner.isVisible()
    assert "尚未配置智能体 API" in dialog.error_label.text()
    dialog.local_only_btn.click()
    assert _pump_until(lambda: not dialog._running)
    assert dialog.local_top_table.rowCount() == 2
    assert dialog.apply_btn.isEnabled()
    dialog.apply_btn.click()
    assert dialog.applied_scheme["factors"][0]["params"]["period"] == 10
    dialog.close()


def test_strategy_lab_dialog_and_studio_entry(qt_app):
    scheme = _scheme()
    bridge = StudioBridge(scheme)
    dialog = StrategyLabDialog(bridge, scheme)
    assert dialog.windowTitle() == "策略实验室 · TradingFlow"
    assert dialog.panel.tabs.count() == 4
    dialog.close()

    studio = FactorStudioDialog(bridge, scheme_id=scheme["id"])
    assert studio.windowTitle() == "策略工坊 · TradingFlow"
    assert studio.strategy_lab_btn.text() == "策略实验室"
    assert studio.tabs.tabText(studio._strategy_lab_tab_index) == "策略实验室"
    assert studio._strategy_lab_panel is not None
    studio.tabs.setCurrentIndex(studio._strategy_lab_tab_index)
    assert studio._strategy_lab_panel.search_space_table.rowCount() == 1
    studio._allow_close = True
    studio.close()


def test_real_bridge_strategy_lab_optimize_portfolio_replay_smoke(qt_app, tmp_path):
    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    app_config = config.app()
    app_config["auto_run_first_backtest"] = False
    config.save("app", app_config)
    controller = AppController(paths, config=config, logger=StructuredLogger(paths.logs_dir, "INFO"), ui_mode=False)
    controller.start()
    bridge = NativeBridge(controller)
    panel = StrategyLabPanel(bridge, bridge.scheme(controller.active_scheme_id))
    try:
        for factor in panel._scheme.get("factors") or []:
            if not isinstance(factor, dict) or not isinstance(factor.get("params"), dict):
                continue
            for param, value in list(factor["params"].items()):
                if isinstance(value, int) and not isinstance(value, bool):
                    low = max(1, int(value) - 1)
                    high = int(value) + 1
                    factor["search_space"] = [{"param": param, "min": low, "max": high, "step": 1, "values": [low, int(value), high]}]
                    break
        panel.refresh_search_space()
        panel.max_trials_spin.setValue(2)
        panel.bars_spin.setValue(300)
        panel.source_combo.setCurrentIndex(panel.source_combo.findData("synthetic"))
        panel.start_btn.click()
        assert _pump_until(lambda: not panel.is_running, timeout=30.0)
        assert panel.error_label.text() == "", panel.error_label.text()
        assert panel.trials_table.rowCount() >= 1

        panel.tabs.setCurrentIndex(2)
        panel.portfolio_bars_spin.setValue(300)
        panel.portfolio_source_combo.setCurrentIndex(panel.portfolio_source_combo.findData("synthetic"))
        panel.start_btn.click()
        assert _pump_until(lambda: not panel.is_running, timeout=30.0)
        assert panel.error_label.text() == "", panel.error_label.text()
        assert panel.portfolio_legs_table.rowCount() >= 1

        panel.tabs.setCurrentIndex(3)
        panel.replay_bars_spin.setValue(300)
        panel.replay_source_combo.setCurrentIndex(panel.replay_source_combo.findData("synthetic"))
        panel.start_btn.click()
        assert _pump_until(lambda: not panel.is_running, timeout=30.0)
        assert panel.error_label.text() == "", panel.error_label.text()
        assert panel.replay_trades_table.rowCount() >= 0
        assert panel._replay_events, panel._results.get("replay")
    finally:
        panel.shutdown()
        bridge.shutdown()
        shutdown_async(timeout_ms=1000)


def test_user_visible_studio_rename_is_complete():
    root = Path(__file__).resolve().parent.parent / "tradingflow" / "native"
    for name in ("studio.py", "main_window.py", "backtest_view.py", "dock_tabs.py", "dialogs.py", "studio_graph.py", "studio_ai.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "因子工坊" not in text, name
