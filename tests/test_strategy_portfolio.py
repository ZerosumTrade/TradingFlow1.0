"""Offline tests for weighted independent portfolio backtests."""
from __future__ import annotations

import copy
import json
import math
import threading

import pytest

from tradingflow.backtest import BacktestEngine, BacktestError
from tradingflow.backtest.portfolio import MAX_CURVE_POINTS, MAX_TRADES_PER_LEG, run_portfolio_backtest
from tradingflow.datasources import DataSourceRegistry
from tradingflow.datasources.builtin import JsonFileDataSource

DAY_MS = 24 * 60 * 60 * 1000
BASE_T = 1_700_000_100_000
STEP_MS = 5 * 60 * 1000


def scheme(scheme_id, name=None, symbols=None, timeframe="5m"):
    return {
        "id": scheme_id,
        "name": name or scheme_id,
        "symbols": list(symbols or ["AAA"]),
        "timeframe": timeframe,
        "factors": [],
        "signals": {},
    }


def make_result(points, trades=None, metrics=None):
    return {
        "scheme_id": "stub",
        "scheme_name": "stub",
        "symbols": ["AAA"],
        "timeframe": "5m",
        "source": "stub",
        "metrics": dict(metrics or {}),
        "trades": copy.deepcopy(trades or []),
        "equity_curve": [
            {"time": int(timestamp), "equity": float(equity), "drawdown_pct": 0.0}
            for timestamp, equity in points
        ],
    }


class StubEngine:
    """Records per-leg configuration while sharing call/cache containers."""

    def __init__(self, results=None, errors=None):
        self.backtest_config = {
            "initial_balance": 10000.0,
            "fee_rate": 0.001,
            "slippage_bps": 2.0,
            "bars": 10,
            "default_timeframe": "5m",
            "max_equity_points": 40,
        }
        self._history_cache = {}
        self._history_cache_lock = threading.RLock()
        self.results = results or {}
        self.errors = errors or {}
        self.calls = []

    def effective_backtest_config(self):
        return dict(self.backtest_config)

    def run(self, run_scheme, **kwargs):
        self.calls.append({
            "scheme": copy.deepcopy(run_scheme),
            "kwargs": dict(kwargs),
            "config": dict(self.backtest_config),
        })
        scheme_id = run_scheme.get("id")
        if scheme_id in self.errors:
            raise self.errors[scheme_id]
        return copy.deepcopy(self.results[scheme_id])


class ScriptedFactorEngine:
    def __init__(self, signal_map=None):
        self.signal_map = {int(key): dict(value) for key, value in (signal_map or {}).items()}

    def validate_scheme(self, run_scheme, known_symbols=None):
        return []

    def compute_series(self, run_scheme, klines):
        return {"close": [float(row["close"]) for row in klines]}

    def evaluate_bar(self, run_scheme, series, index):
        flags = {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False}
        flags.update(self.signal_map.get(int(index), {}))
        action = "HOLD"
        if flags["long_entry"]:
            action = "BUY"
        elif flags["short_entry"]:
            action = "SELL"
        elif flags["long_exit"]:
            action = "EXIT_LONG"
        elif flags["short_exit"]:
            action = "EXIT_SHORT"
        return {"flags": flags, "action": action, "reasons": [], "conflict": False, "values": {"close": series["close"][index]}}


def build_real_engine(tmp_path):
    rows = []
    for index in range(12):
        open_price = 100.0 + index
        rows.append({
            "time": BASE_T + index * STEP_MS,
            "open": open_price,
            "high": open_price + 1.0,
            "low": open_price - 1.0,
            "close": open_price + 0.5,
            "volume": 100.0,
        })
    data_dir = tmp_path / "data"
    market_dir = data_dir / "market_data"
    market_dir.mkdir(parents=True)
    (market_dir / "AAA_5m.json").write_text(json.dumps(rows), encoding="utf-8")
    symbols = [{
        "symbol": "AAA",
        "contract_size": 1.0,
        "min_lots": 0.01,
        "max_lots": 1000,
        "lot_step": 0.01,
        "price_precision": 2,
        "reference_price": 100.0,
    }]
    risk = {
        "max_order_notional": 1_000_000_000.0,
        "max_position_notional": 1_000_000_000.0,
        "max_drawdown_pct": 90.0,
        "stop_loss_enabled": False,
        "take_profit_enabled": False,
        "circuit_breaker_enabled": True,
        "max_consecutive_losses": 99,
        "max_orders_per_minute": 1000,
        "max_price_deviation_pct": 50.0,
        "min_order_notional": 5.0,
        "breaker_cooldown_seconds": 300,
    }
    backtest = {
        "initial_balance": 10000.0,
        "fee_rate": 0.0005,
        "slippage_bps": 2.0,
        "position_size_pct": 10.0,
        "leverage": 5.0,
        "bars": 12,
        "default_timeframe": "5m",
        "source": "jsonfile",
        "max_equity_points": 40,
        "risk_free_rate": 0.0,
    }
    data_config = {"active": "jsonfile", "sources": {"jsonfile": {"dir": "market_data", "is_demo": False}}}
    engine = BacktestEngine(
        DataSourceRegistry(),
        ScriptedFactorEngine({1: {"long_entry": True}, 3: {"long_exit": True}}),
        risk,
        backtest,
        data_config,
        symbols,
        data_dir=data_dir,
    )
    return engine


def test_single_leg_runs_with_normalised_weight_and_full_result(tmp_path):
    engine = build_real_engine(tmp_path)
    original_scheme = scheme("single", "单腿策略")
    original_copy = copy.deepcopy(original_scheme)
    result = run_portfolio_backtest(
        engine,
        [{"scheme": original_scheme, "weight": 2.5}],
        {"initial_balance": 20000.0, "fee_rate": 0.0, "slippage_bps": 0.0, "bars": 12, "source": "jsonfile"},
    )

    assert result["ok"] is True, result
    assert result["allocation_mode"] == "weighted_independent"
    assert result["rebalance"] is False
    assert isinstance(result["elapsed_ms"], int) and result["elapsed_ms"] >= 0
    assert len(result["legs"]) == 1
    leg = result["legs"][0]
    assert leg["name"] == "单腿策略"
    assert leg["weight"] == 1.0
    assert leg["allocation"] == 20000.0
    assert leg["metrics"]["initial_balance"] == 20000.0
    assert leg["trade_count"] == 1 and len(leg["trades"]) == 1
    assert len(leg["equity_curve"]) == 12
    assert original_scheme == original_copy
    assert engine.backtest_config["initial_balance"] == 10000.0
    assert result["portfolio"]["trade_count"] == 1
    assert result["portfolio"]["metrics"]["total_trades"] == 1
    assert result["portfolio"]["metrics"]["win_rate_pct"] == leg["metrics"]["win_rate_pct"]
    assert result["portfolio"]["metrics"]["final_equity"] == pytest.approx(leg["metrics"]["final_equity"], abs=1e-4)
    assert result["portfolio"]["equity_curve"][-1]["equity"] == pytest.approx(leg["equity_curve"][-1]["equity"], abs=1e-6)


def test_multi_leg_weights_allocate_capital_and_reuse_engine_history_cache(tmp_path, monkeypatch):
    engine = build_real_engine(tmp_path)
    fetch_calls = []
    original_get_historical = JsonFileDataSource.get_historical

    def counted_get_historical(self, symbol, timeframe, limit=300, end_time=None):
        fetch_calls.append((symbol, timeframe, limit, end_time))
        return original_get_historical(self, symbol, timeframe, limit=limit, end_time=end_time)

    monkeypatch.setattr(JsonFileDataSource, "get_historical", counted_get_historical)
    legs = [
        {"scheme": scheme("leg_a", "A"), "weight": 1.0},
        {"scheme": scheme("leg_b", "B"), "weight": 3.0},
    ]
    payload = {"initial_balance": 10000.0, "fee_rate": 0.0, "slippage_bps": 0.0, "bars": 12, "source": "jsonfile"}
    result = run_portfolio_backtest(engine, legs, payload)

    assert result["ok"] is True, result
    assert [leg["weight"] for leg in result["legs"]] == [0.25, 0.75]
    assert [leg["allocation"] for leg in result["legs"]] == [2500.0, 7500.0]
    assert [leg["metrics"]["initial_balance"] for leg in result["legs"]] == [2500.0, 7500.0]
    expected_final = sum(leg["metrics"]["final_equity"] for leg in result["legs"])
    assert result["portfolio"]["metrics"]["final_equity"] == pytest.approx(expected_final, abs=1e-4)
    assert result["portfolio"]["trade_count"] == 2
    # Different scheme ids, identical market cache key: only the first leg fetches.
    assert fetch_calls == [("AAA", "5m", 12, None)]
    assert len(engine._history_cache) == 1
    assert engine.backtest_config["initial_balance"] == 10000.0

    repeated = run_portfolio_backtest(engine, legs, payload)
    assert repeated["ok"] is True
    assert fetch_calls == [("AAA", "5m", 12, None)]
    assert len(engine._history_cache) == 1


def test_curve_alignment_forward_fills_gaps_and_uses_allocation_before_first_bar():
    timestamps = [BASE_T + index * DAY_MS for index in range(5)]
    engine = StubEngine(results={
        "a": make_result([(timestamps[0], 250.0), (timestamps[1], 275.0), (timestamps[3], 330.0)]),
        "b": make_result([(timestamps[1], 750.0), (timestamps[2], 675.0), (timestamps[4], 900.0)]),
    })
    result = run_portfolio_backtest(
        engine,
        [{"scheme": scheme("a"), "weight": 1.0}, {"scheme": scheme("b"), "weight": 3.0}],
        {"initial_balance": 1000.0},
    )

    assert result["ok"] is True
    curve = result["portfolio"]["equity_curve"]
    assert [point["time"] for point in curve] == timestamps
    assert [point["equity"] for point in curve] == pytest.approx([1000.0, 1025.0, 950.0, 1005.0, 1230.0])
    # Initial capital is the drawdown peak even when the first observed union
    # point is already below it; missing B bars are not back-filled from the future.
    assert curve[0]["drawdown_pct"] == pytest.approx(0.0)
    assert result["portfolio"]["metrics"]["max_drawdown_pct"] == pytest.approx(75.0 / 1025.0 * 100.0, abs=1e-4)
    assert result["portfolio"]["metrics"]["final_equity"] == 1230.0
    assert result["portfolio"]["metrics"]["total_return_pct"] == pytest.approx(23.0)
    correlation = result["portfolio"]["correlation"]
    assert len(correlation) == 2 and all(len(row) == 2 for row in correlation)
    assert correlation[0][0] == 1.0 and correlation[1][1] == 1.0
    assert correlation[0][1] == correlation[1][0]
    assert result["portfolio"]["correlation_observation_counts"][0][1] == 2
    assert len(result["portfolio"]["correlation_days"]) == 2


def test_daily_return_correlation_matrix_is_symmetric_and_exact():
    timestamps = [BASE_T + index * DAY_MS for index in range(3)]
    engine = StubEngine(results={
        "up": make_result(list(zip(timestamps, [100.0, 110.0, 99.0]))),
        "down": make_result(list(zip(timestamps, [100.0, 90.0, 99.0]))),
    })
    result = run_portfolio_backtest(
        engine,
        [{"scheme": scheme("up"), "weight": 1.0}, {"scheme": scheme("down"), "weight": 1.0}],
        {"initial_balance": 200.0},
    )

    assert result["ok"] is True
    assert result["portfolio"]["correlation"] == [[1.0, -1.0], [-1.0, 1.0]]
    assert result["portfolio"]["correlation_observation_counts"] == [[2, 2], [2, 2]]


def test_correlation_is_null_for_insufficient_or_zero_variance_pairs():
    timestamps = [BASE_T + index * DAY_MS for index in range(3)]
    engine = StubEngine(results={
        "flat": make_result(list(zip(timestamps, [100.0, 100.0, 100.0]))),
        "up": make_result(list(zip(timestamps, [100.0, 110.0, 121.0]))),
        "short": make_result([(timestamps[0], 100.0), (timestamps[1], 101.0)]),
    })
    result = run_portfolio_backtest(
        engine,
        [{"scheme": scheme("flat"), "weight": 1.0}, {"scheme": scheme("up"), "weight": 1.0}, {"scheme": scheme("short"), "weight": 1.0}],
        {"initial_balance": 300.0},
    )

    assert result["ok"] is True
    correlation = result["portfolio"]["correlation"]
    assert correlation[0][1] is None  # zero variance
    assert correlation[0][2] is None  # only one paired daily return
    assert result["portfolio"]["correlation_observation_counts"][0][2] == 1


def test_payload_overrides_and_leg_symbols_timeframe_are_forwarded_without_mutation():
    engine = StubEngine(results={"a": make_result([(BASE_T, 5000.0), (BASE_T + STEP_MS, 5010.0)])})
    raw_scheme = {"name": "no id", "symbols": ["AAA"], "timeframe": "5m", "factors": [], "signals": {}}
    original = copy.deepcopy(raw_scheme)
    result = run_portfolio_backtest(
        engine,
        [{"scheme": raw_scheme, "scheme_id": "a", "weight": 1.0, "symbols": ["BBB"], "timeframe": "15m"}],
        {"initial_balance": 5000.0, "fee_rate": 0.0, "slippage_bps": 3.0, "bars": 25, "source": "fake"},
    )

    assert result["ok"] is True
    assert len(engine.calls) == 1
    call = engine.calls[0]
    assert call["scheme"]["id"] == "a"
    assert call["kwargs"] == {"symbols": ["BBB"], "timeframe": "15m", "bars": 25, "source_id": "fake"}
    assert call["config"]["initial_balance"] == 5000.0
    assert call["config"]["fee_rate"] == 0.0
    assert call["config"]["slippage_bps"] == 3.0
    assert call["config"]["max_equity_points"] >= 16001
    assert raw_scheme == original
    assert engine.backtest_config == {
        "initial_balance": 10000.0,
        "fee_rate": 0.001,
        "slippage_bps": 2.0,
        "bars": 10,
        "default_timeframe": "5m",
        "max_equity_points": 40,
    }


@pytest.mark.parametrize(
    "legs,payload,expected_code",
    [
        ([], {}, "PORTFOLIO_INVALID"),
        (None, {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}] * 9, {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 0.0}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": -1.0}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": float("nan")}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": float("inf")}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": True}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": "bad"}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}, {"scheme": scheme("a", "duplicate"), "weight": 2.0}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme_id": "a", "weight": 1.0}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "scheme_id": "b", "weight": 1.0}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0, "symbols": []}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0, "timeframe": "2m"}], {}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}], {"bars": 9}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}], {"bars": 16001}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}], {"initial_balance": 0.0}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}], {"fee_rate": -0.1}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}], {"slippage_bps": -1.0}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}], {"rebalance": "yes"}, "PORTFOLIO_INVALID"),
        ([{"scheme": scheme("a"), "weight": 1.0}], {"rebalance": True}, "PORTFOLIO_REBALANCE_UNSUPPORTED"),
    ],
)
def test_invalid_inputs_fail_clearly_before_running_any_leg(legs, payload, expected_code):
    engine = StubEngine()
    result = run_portfolio_backtest(engine, legs, payload)
    assert result["ok"] is False
    assert result["error"]["code"] == expected_code
    assert result["error"]["message"]
    assert isinstance(result["elapsed_ms"], int)
    assert engine.calls == []


def test_duplicate_schemes_without_ids_are_rejected_by_content():
    raw = {"name": "same", "symbols": ["AAA"], "timeframe": "5m", "factors": [], "signals": {}}
    engine = StubEngine()
    result = run_portfolio_backtest(engine, [{"scheme": raw, "weight": 1.0}, {"scheme": copy.deepcopy(raw), "weight": 1.0}], {})
    assert result["ok"] is False
    assert result["error"]["code"] == "PORTFOLIO_INVALID"
    assert "重复" in result["error"]["message"]
    assert engine.calls == []


def test_leg_failure_returns_structured_error_with_leg_context():
    engine = StubEngine(errors={"bad": BacktestError("数据不可用", code="DATA_UNAVAILABLE", details={"symbol": "AAA"})})
    result = run_portfolio_backtest(engine, [{"scheme": scheme("bad", "坏腿"), "weight": 1.0}], {})
    assert result["ok"] is False
    assert result["error"]["code"] == "PORTFOLIO_LEG_FAILED"
    assert result["error"]["details"]["leg_index"] == 0
    assert result["error"]["details"]["name"] == "坏腿"
    assert result["error"]["details"]["cause_code"] == "DATA_UNAVAILABLE"


def test_public_trades_and_curves_are_capped_but_counts_remain_complete():
    points = [(BASE_T + index, 100.0 + index * 0.01) for index in range(MAX_CURVE_POINTS + 5)]
    trades = [{"pnl": 1.0 if index % 2 else -1.0, "fees": 0.0, "side": "long", "bars_held": 1} for index in range(MAX_TRADES_PER_LEG + 5)]
    engine = StubEngine(results={"a": make_result(points, trades=trades)})
    result = run_portfolio_backtest(engine, [{"scheme": scheme("a"), "weight": 1.0}], {"initial_balance": 1000.0})

    assert result["ok"] is True
    leg = result["legs"][0]
    assert len(leg["trades"]) == MAX_TRADES_PER_LEG
    assert len(leg["equity_curve"]) == MAX_CURVE_POINTS
    assert leg["trades_truncated"] is True and leg["equity_curve_truncated"] is True
    assert leg["trade_count"] == MAX_TRADES_PER_LEG + 5
    assert leg["metrics"]["total_trades"] == MAX_TRADES_PER_LEG + 5
    assert result["portfolio"]["trade_count"] == MAX_TRADES_PER_LEG + 5
    assert result["portfolio"]["metrics"]["total_trades"] == MAX_TRADES_PER_LEG + 5
    assert len(result["portfolio"]["equity_curve"]) == MAX_CURVE_POINTS
    assert result["portfolio"]["equity_curve_truncated"] is True


def test_maximum_eight_legs_are_supported_and_weights_sum_to_one():
    results = {}
    legs = []
    for index in range(8):
        scheme_id = "leg_%d" % index
        results[scheme_id] = make_result([(BASE_T, 100.0), (BASE_T + STEP_MS, 101.0)])
        legs.append({"scheme": scheme(scheme_id), "weight": float(index + 1)})
    engine = StubEngine(results=results)
    result = run_portfolio_backtest(engine, legs, {"initial_balance": 8000.0})

    assert result["ok"] is True
    assert len(result["legs"]) == 8
    assert len(engine.calls) == 8
    assert sum(leg["weight"] for leg in result["legs"]) == pytest.approx(1.0)
    assert sum(leg["allocation"] for leg in result["legs"]) == pytest.approx(8000.0)
    assert result["portfolio"]["metrics"]["leg_count"] == 8
