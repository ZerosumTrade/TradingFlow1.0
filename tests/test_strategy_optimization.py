"""参数寻优 / 前向验证 / 预加载行情回归测试（全部离线）。"""
from __future__ import annotations

import copy
import gc
import json
import math
from pathlib import Path
import tracemalloc
import weakref

import pytest

from tradingflow.backtest import BacktestEngine, BacktestValidationError
from tradingflow.backtest.optimization import run_parameter_optimization

STEP_MS = 5 * 60 * 1000
BASE_T = 1_700_000_100_000


def make_bars(count=20, *, start=BASE_T, base=100.0):
    rows = []
    for index in range(count):
        price = base + index * 0.35 + math.sin(index / 2.0) * 1.5
        rows.append({
            "time": start + index * STEP_MS,
            "open": price,
            "high": price + 0.8,
            "low": price - 0.8,
            "close": price + 0.2,
            "volume": 100.0 + index,
        })
    return rows


def make_scheme():
    return {
        "id": "optimize_test",
        "name": "参数寻优测试",
        "timeframe": "5m",
        "symbols": ["AAA"],
        "factors": [
            {"id": "fast", "name": "Fast", "indicator": "sma", "enabled": True, "params": {"period": 3, "source": "close"}},
            {"id": "slow", "name": "Slow", "indicator": "sma", "enabled": True, "params": {"period": 10, "source": "close"}},
        ],
        "signals": {
            "long_entry": {"left": "fast", "op": ">", "right": 0},
            "long_exit": {"left": "fast", "op": "<", "right": 0},
        },
    }


def payload_for(values=(1, 2, 3), **overrides):
    payload = {
        "search_space": [{"factor_id": "fast", "param": "period", "values": list(values)}],
        "objective": "total_return_pct",
        "max_trials": 50,
        "train_ratio": 0.7,
        "forward": False,
        "timeframe": "5m",
        "bars": 20,
        "source": "fake",
        "symbols": ["AAA"],
    }
    payload.update(overrides)
    return payload


class FakeEngine:
    """按 fast.period 返回预设指标，用于精确验证排序与采样。"""

    def __init__(self, metrics_by_period, *, count=20, forward_metrics=None):
        self.metrics_by_period = metrics_by_period
        self.forward_metrics = forward_metrics
        self.history = {
            "klines": {"AAA": make_bars(count)},
            "symbols": ["AAA"],
            "timeframe": "5m",
            "bars": count,
            "source": "fake",
            "source_display_name": "Fake",
            "source_is_demo": False,
            "excluded_unfinished_bars": 0,
            "warnings": [],
            "fetch_errors": {},
        }
        self.load_calls = 0
        self.run_calls = []

    def load_history(self, **kwargs):
        self.load_calls += 1
        return copy.deepcopy(self.history)

    def run_preloaded(self, scheme, preloaded, symbols=None, timeframe=None):
        period = int(scheme["factors"][0]["params"]["period"])
        rows = preloaded["klines"]["AAA"]
        times = [row["time"] for row in rows]
        is_forward = self.forward_metrics is not None and times and times[0] >= BASE_T + 10 * STEP_MS
        source = self.forward_metrics if is_forward else self.metrics_by_period
        metrics = dict(source[period])
        self.run_calls.append({"period": period, "times": times, "metrics": metrics})
        return {
            "result_id": "fake_%d_%d" % (period, len(self.run_calls)),
            "scheme_id": scheme["id"],
            "metrics": metrics,
            "equity_curve": [{"time": row["time"], "equity": 100.0} for row in rows],
        }


def test_single_parameter_grid_and_original_scheme_unchanged():
    engine = FakeEngine({
        1: {"total_return_pct": 1.0, "sharpe": 0.1, "profit_factor": 1.0, "max_drawdown_pct": 2.0},
        2: {"total_return_pct": 5.0, "sharpe": 0.2, "profit_factor": 2.0, "max_drawdown_pct": 1.0},
        3: {"total_return_pct": 3.0, "sharpe": 0.3, "profit_factor": 3.0, "max_drawdown_pct": 3.0},
    })
    scheme = make_scheme()
    original = copy.deepcopy(scheme)
    result = run_parameter_optimization(engine, scheme, payload_for())

    assert result["ok"] is True
    assert result["objective"] == "total_return_pct"
    assert [trial["params"]["fast"]["period"] for trial in result["trials"]] == [1, 2, 3]
    assert result["best"]["params"] == {"fast": {"period": 2}}
    assert result["best"]["metrics"]["total_return_pct"] == 5.0
    assert result["best"]["result"]["scheme_id"] == "optimize_test"
    assert result["forward"] == {"enabled": False, "split_time": None, "trials": [], "best": None, "robustness": None}
    assert scheme == original
    assert engine.load_calls == 1
    assert result["elapsed_ms"] >= 0


def test_multi_parameter_random_sampling_is_deterministic_and_unique():
    metrics = {
        (fast, slow): {"total_return_pct": float(fast * 10 + slow)}
        for fast in (3, 5, 8) for slow in (1, 2, 3, 4)
    }

    class MultiFakeEngine(FakeEngine):
        def run_preloaded(self, scheme, preloaded, symbols=None, timeframe=None):
            fast = int(scheme["factors"][0]["params"]["period"])
            slow = int(scheme["factors"][1]["params"]["period"])
            self.run_calls.append({"fast": fast, "slow": slow})
            return {"result_id": "multi_%d" % len(self.run_calls), "metrics": dict(metrics[(fast, slow)])}

    space = [
        {"factor_id": "fast", "param": "period", "values": [3, 5, 8]},
        {"factor_id": "slow", "param": "period", "values": [1, 2, 3, 4]},
    ]
    payload = payload_for(search_space=space, max_trials=7, seed=123)
    first = run_parameter_optimization(MultiFakeEngine({}), make_scheme(), payload)
    second = run_parameter_optimization(MultiFakeEngine({}), make_scheme(), payload)

    assert len(first["trials"]) == 7
    assert [t["params"] for t in first["trials"]] == [t["params"] for t in second["trials"]]
    keys = [(t["params"]["fast"]["period"], t["params"]["slow"]["period"]) for t in first["trials"]]
    assert len(set(keys)) == 7
    assert all(fast in (3, 5, 8) and slow in (1, 2, 3, 4) for fast, slow in keys)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(search_space=[]),
        lambda p: p.update(search_space=[{"factor_id": "missing", "param": "period", "values": [1]}]),
        lambda p: p.update(search_space=[{"factor_id": "fast", "param": "missing", "values": [1]}]),
        lambda p: p.update(search_space=[{"factor_id": "fast", "param": "period", "values": []}]),
        lambda p: p.update(search_space=[{"factor_id": "fast", "param": "period", "values": [float("nan")]}]),
        lambda p: p.update(search_space=[{"factor_id": "fast", "param": "period", "values": [float("inf")]}]),
        lambda p: p.update(search_space=[{"factor_id": "fast", "param": "period", "values": [True]}]),
        lambda p: p.update(search_space=[{"factor_id": "fast", "param": "period", "values": ["3"]}]),
        lambda p: p.update(search_space=p["search_space"] * 2),
        lambda p: p.update(max_trials=0),
        lambda p: p.update(max_trials=201),
        lambda p: p.update(max_trials=True),
        lambda p: p.update(objective="annualized_return_pct"),
        lambda p: p.update(train_ratio=0.0),
        lambda p: p.update(train_ratio=1.0),
        lambda p: p.update(train_ratio=float("nan")),
        lambda p: p.update(forward="yes"),
    ],
)
def test_invalid_optimization_inputs_raise_validation_error(mutate):
    engine = FakeEngine({1: {"total_return_pct": 1.0}})
    payload = payload_for()
    mutate(payload)
    with pytest.raises(BacktestValidationError) as excinfo:
        run_parameter_optimization(engine, make_scheme(), payload)
    assert excinfo.value.code == "OPTIMIZATION_INVALID"
    assert engine.load_calls == 0


def test_objective_selection_and_drawdown_uses_negative_score():
    metrics = {
        1: {"total_return_pct": 5.0, "sharpe": 1.0, "profit_factor": 2.0, "max_drawdown_pct": 10.0},
        2: {"total_return_pct": 1.0, "sharpe": 3.0, "profit_factor": 1.0, "max_drawdown_pct": 5.0},
        3: {"total_return_pct": 3.0, "sharpe": 2.0, "profit_factor": 4.0, "max_drawdown_pct": 20.0},
    }
    expected = {
        "total_return_pct": 1,
        "sharpe": 2,
        "profit_factor": 3,
        "max_drawdown_pct": 2,
    }
    for objective, period in expected.items():
        result = run_parameter_optimization(
            FakeEngine(metrics), make_scheme(), payload_for(objective=objective)
        )
        assert result["best"]["params"]["fast"]["period"] == period
        assert result["best"]["metrics"][objective] == metrics[period][objective]


def test_forward_validation_top5_split_and_robustness():
    train_metrics = {
        period: {"total_return_pct": float(period), "max_drawdown_pct": 1.0}
        for period in range(1, 9)
    }
    forward_metrics = {
        period: {"total_return_pct": float(9 - period), "max_drawdown_pct": 1.0}
        for period in range(1, 9)
    }
    engine = FakeEngine(train_metrics, forward_metrics=forward_metrics)
    result = run_parameter_optimization(
        engine,
        make_scheme(),
        payload_for(values=range(1, 9), max_trials=8, forward=True, train_ratio=0.5),
    )

    assert result["forward"]["enabled"] is True
    assert result["forward"]["split_time"] == BASE_T + 10 * STEP_MS
    assert len(result["forward"]["trials"]) == 5
    assert {t["train_rank"] for t in result["forward"]["trials"]} == {1, 2, 3, 4, 5}
    assert result["forward"]["best"]["params"]["fast"]["period"] == 4
    robustness = result["forward"]["robustness"]
    assert robustness["evaluated_trials"] == 5
    assert robustness["forward_rank"] == 5
    assert robustness["train_best_forward_rank"] == 5
    assert robustness["degradation_abs"] == 7.0
    assert robustness["degradation_pct"] == pytest.approx(7.0 / 8.0 * 100.0)
    assert robustness["profitable_trials"] == 5
    assert all(
        max(call["times"]) < result["forward"]["split_time"]
        for call in engine.run_calls if call["period"] in range(1, 9) and len(call["times"]) == 10 and call["times"][0] == BASE_T
    )
    assert all(
        min(call["times"]) >= result["forward"]["split_time"]
        for call in engine.run_calls if len(call["times"]) == 10 and call["times"][0] == result["forward"]["split_time"]
    )


def test_forward_training_results_do_not_change_when_future_bars_change():
    engine = FakeEngine({
        period: {"total_return_pct": float(period)}
        for period in (1, 2, 3)
    })

    class HistoryMetricEngine(FakeEngine):
        def run_preloaded(self, scheme, preloaded, symbols=None, timeframe=None):
            period = int(scheme["factors"][0]["params"]["period"])
            rows = preloaded["klines"]["AAA"]
            mean_close = sum(row["close"] for row in rows) / len(rows)
            metrics = {"total_return_pct": round(mean_close - 100.0 + period, 8)}
            self.run_calls.append({"period": period, "times": [row["time"] for row in rows]})
            return {"result_id": "history_%d" % len(self.run_calls), "metrics": metrics}

    first_engine = HistoryMetricEngine({})
    first = run_parameter_optimization(
        first_engine, make_scheme(), payload_for(forward=True, train_ratio=0.5)
    )
    second_engine = HistoryMetricEngine({})
    for row in second_engine.history["klines"]["AAA"][10:]:
        row["close"] += 10000.0
        row["high"] += 10000.0
        row["low"] += 10000.0
    second = run_parameter_optimization(
        second_engine, make_scheme(), payload_for(forward=True, train_ratio=0.5)
    )

    assert [t["metrics"] for t in first["trials"]] == [t["metrics"] for t in second["trials"]]
    assert [t["params"] for t in first["trials"]] == [t["params"] for t in second["trials"]]
    assert first["forward"]["best"]["metrics"] != second["forward"]["best"]["metrics"]


def test_max_trials_caps_grid_and_random_sampling():
    metrics = {(fast, slow): {"total_return_pct": 1.0} for fast in (1, 2, 3) for slow in (1, 2, 3)}

    class MultiFakeEngine(FakeEngine):
        def run_preloaded(self, scheme, preloaded, symbols=None, timeframe=None):
            fast = int(scheme["factors"][0]["params"]["period"])
            slow = int(scheme["factors"][1]["params"]["period"])
            return {"result_id": "cap_%d_%d" % (fast, slow), "metrics": dict(metrics[(fast, slow)])}

    space = [
        {"factor_id": "fast", "param": "period", "values": [1, 2, 3]},
        {"factor_id": "slow", "param": "period", "values": [1, 2, 3]},
    ]
    automatic = run_parameter_optimization(
        MultiFakeEngine({}), make_scheme(), payload_for(search_space=space, max_trials=4, seed=9)
    )
    grid = run_parameter_optimization(
        MultiFakeEngine({}), make_scheme(), payload_for(search_space=space, max_trials=4, sampling="grid")
    )
    assert len(automatic["trials"]) == 4
    assert len(grid["trials"]) == 4
    assert [t["params"] for t in grid["trials"]] == [
        {"fast": {"period": 1}, "slow": {"period": 1}},
        {"fast": {"period": 1}, "slow": {"period": 2}},
        {"fast": {"period": 1}, "slow": {"period": 3}},
        {"fast": {"period": 2}, "slow": {"period": 1}},
    ]


def test_max_trials_200_keeps_only_best_full_result_and_bounds_peak_memory():
    class MemoryResult(dict):
        pass

    class MemoryEngine(FakeEngine):
        def __init__(self):
            super().__init__({})
            self.result_refs = []

        def run_preloaded(self, scheme, preloaded, symbols=None, timeframe=None):
            period = int(scheme["factors"][0]["params"]["period"])
            result = MemoryResult({
                "result_id": "memory_%d" % period,
                "scheme_id": scheme["id"],
                "metrics": {"total_return_pct": float(period)},
                "payload": "x" * (64 * 1024),
            })
            self.result_refs.append(weakref.ref(result))
            return result

    engine = MemoryEngine()
    tracemalloc.start()
    try:
        result = run_parameter_optimization(
            engine,
            make_scheme(),
            payload_for(values=range(1, 201), max_trials=200),
        )
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    gc.collect()
    assert result["ok"] is True and len(result["trials"]) == 200
    assert result["best"]["params"] == {"fast": {"period": 200}}
    assert sum(ref() is not None for ref in engine.result_refs) == 1
    # The old implementation retained ~12.5 MiB of full trial results; the
    # bounded top-five implementation stays comfortably below this threshold.
    assert peak < 8 * 1024 * 1024


@pytest.mark.parametrize("objective", ["total_return_pct", "max_drawdown_pct"])
def test_forward_zero_baseline_has_undefined_robustness(objective):
    train = {
        period: {"total_return_pct": 0.0, "max_drawdown_pct": 0.0}
        for period in (1, 2)
    }
    forward = {
        period: {"total_return_pct": -5.0, "max_drawdown_pct": 5.0}
        for period in (1, 2)
    }
    result = run_parameter_optimization(
        FakeEngine(train, forward_metrics=forward),
        make_scheme(),
        payload_for(values=(1, 2), max_trials=2, forward=True, train_ratio=0.5, objective=objective),
    )
    robustness = result["forward"]["robustness"]
    assert robustness["degradation_pct"] is None
    assert robustness["degradation_abs"] == pytest.approx(5.0)
    assert robustness["robust"] is None
    assert robustness["robustness_defined"] is False


class CountingDataSource:
    is_demo = False
    display_name = "Counting JSON"

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def get_historical(self, symbol, timeframe, limit=100, **kwargs):
        self.calls.append((symbol, timeframe, int(limit)))
        return copy.deepcopy(self.rows[-int(limit):])

    def close(self):
        pass


class FlatFactorEngine:
    def __init__(self):
        self.compute_calls = 0

    def validate_scheme(self, scheme, known_symbols=None):
        return []

    def compute_series(self, scheme, klines):
        self.compute_calls += 1
        return {"close": [float(row["close"]) for row in klines]}

    def evaluate_bar(self, scheme, series, index):
        return {
            "flags": {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False},
            "action": "HOLD",
            "reasons": [],
            "conflict": False,
            "values": {},
        }


def build_real_engine(tmp_path: Path):
    data_dir = tmp_path / "data"
    market_dir = data_dir / "market_data"
    market_dir.mkdir(parents=True, exist_ok=True)
    rows = make_bars(20)
    (market_dir / "AAA_5m.json").write_text(json.dumps(rows), encoding="utf-8")
    source = CountingDataSource(rows)
    factor_engine = FlatFactorEngine()
    engine = BacktestEngine(
        data_registry=object(),
        factor_engine=factor_engine,
        risk_config={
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
        },
        backtest_config={
            "initial_balance": 10000.0,
            "fee_rate": 0.0,
            "slippage_bps": 0.0,
            "position_size_pct": 10.0,
            "leverage": 5.0,
            "bars": 20,
            "default_timeframe": "5m",
            "max_equity_points": 400,
        },
        data_config={"active": "jsonfile", "sources": {"jsonfile": {"dir": "market_data"}}},
        symbols=[{"symbol": "AAA", "contract_size": 1.0, "min_lots": 0.01}],
        data_dir=data_dir,
    )
    engine._create_source = lambda source_id, source_conf: source
    return engine, source, factor_engine


def test_preloaded_history_is_fetched_once_and_run_equivalence(tmp_path):
    engine, source, factor_engine = build_real_engine(tmp_path)
    scheme = make_scheme()
    result = run_parameter_optimization(engine, scheme, payload_for(source="jsonfile"))

    assert len(result["trials"]) == 3
    assert len(source.calls) == 1
    assert factor_engine.compute_calls == 3

    preloaded = engine.load_history(symbols=["AAA"], timeframe="5m", bars=20, source_id="jsonfile")
    assert preloaded["symbols"] == ["AAA"]
    assert preloaded["bars"] == 20
    assert preloaded["source"] == "jsonfile"
    calls_after_load = len(source.calls)
    direct = engine.run(scheme, bars=20, source_id="jsonfile")
    reused = engine.run(scheme, bars=20, source_id="jsonfile", preloaded=preloaded)
    assert len(source.calls) == calls_after_load
    assert reused["metrics"] == direct["metrics"]
    assert reused["result_id"] != direct["result_id"]
