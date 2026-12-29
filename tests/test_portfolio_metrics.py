"""Unit tests for portfolio validation, curve alignment, and metrics."""
from __future__ import annotations

import copy

import pytest

from tradingflow.backtest.portfolio_metrics import (
    DAY_MS,
    align_curves,
    aggregate_portfolio,
    correlation_matrix,
    daily_returns,
    leg_metrics,
    normalise_curve,
    normalise_legs,
    portfolio_metrics,
    positive_float,
    sharpe_from_returns,
    with_drawdown,
)

BASE_DAY = 1_700_000_000_000 // DAY_MS * DAY_MS


class StubEngine:
    def __init__(self, initial_balance=1000.0):
        self.backtest_config = {"initial_balance": initial_balance}


def scheme(scheme_id):
    return {"id": scheme_id, "name": scheme_id, "symbols": ["AAA"], "timeframe": "5m", "factors": [], "signals": {}}


def curve(values, start=BASE_DAY, step=DAY_MS):
    return [{"time": start + index * step, "equity": float(value)} for index, value in enumerate(values)]


def test_numeric_validation_rejects_bool_and_non_finite_values():
    assert positive_float("2.5", "weight") == 2.5
    for value in (True, float("nan"), float("inf"), "bad", 0.0, -1.0):
        with pytest.raises(ValueError):
            positive_float(value, "weight")


def test_normalise_legs_allocates_weights_and_does_not_mutate_schemes():
    raw = scheme("a")
    original = copy.deepcopy(raw)
    initial, specs = normalise_legs(
        StubEngine(),
        [{"scheme": raw, "weight": 1.0}, {"scheme": scheme("b"), "weight": 3.0}],
        {"initial_balance": 1000.0},
    )
    assert initial == 1000.0
    assert [spec["weight"] for spec in specs] == [0.25, 0.75]
    assert [spec["allocation"] for spec in specs] == [250.0, 750.0]
    assert raw == original
    assert specs[0]["scheme"] is not raw


@pytest.mark.parametrize(
    "legs",
    [
        [{"scheme": scheme("a"), "weight": 1.0}, {"scheme": scheme("a"), "weight": 2.0}],
        [{"scheme": scheme("a"), "weight": 1.0, "symbols": []}],
        [{"scheme": scheme("a"), "weight": 1.0, "timeframe": "2m"}],
        [{"scheme_id": "a", "weight": 1.0}],
    ],
)
def test_normalise_legs_rejects_duplicate_or_incomplete_specs(legs):
    with pytest.raises(ValueError):
        normalise_legs(StubEngine(), legs, {})


def test_normalise_legs_limit_can_be_injected_by_the_orchestrator():
    legs = [{"scheme": scheme("a"), "weight": 1.0}, {"scheme": scheme("b"), "weight": 1.0}]
    with pytest.raises(ValueError, match="最多支持 1 条"):
        normalise_legs(StubEngine(), legs, {}, max_legs=1)


def test_normalise_curve_sorts_deduplicates_and_ignores_bad_benchmark():
    normalized = normalise_curve([
        {"time": BASE_DAY + DAY_MS, "equity": 110.0, "benchmark": "bad"},
        {"time": BASE_DAY, "equity": 100.0, "benchmark": 100.0},
        {"time": BASE_DAY, "equity": 101.0},
    ])
    assert normalized == [
        {"time": BASE_DAY, "equity": 101.0},
        {"time": BASE_DAY + DAY_MS, "equity": 110.0},
    ]
    with pytest.raises(ValueError):
        normalise_curve([])
    with pytest.raises(ValueError):
        normalise_curve([{"time": 0, "equity": 100.0}])


def test_with_drawdown_uses_initial_balance_as_first_peak():
    result = with_drawdown(curve([90.0, 80.0, 120.0, 60.0]), 100.0)
    assert [point["drawdown_pct"] for point in result] == [10.0, 20.0, 0.0, 50.0]


def test_daily_returns_forward_fill_missing_utc_days():
    returns = daily_returns(curve([100.0, 110.0, 99.0], step=2 * DAY_MS))
    assert returns == {
        BASE_DAY + DAY_MS: pytest.approx(0.0),
        BASE_DAY + 2 * DAY_MS: pytest.approx(0.1),
        BASE_DAY + 3 * DAY_MS: pytest.approx(0.0),
        BASE_DAY + 4 * DAY_MS: pytest.approx(-0.1),
    }


def test_daily_returns_use_observed_days_for_pathological_gaps():
    rows = curve([100.0, 90.0], step=20_001 * DAY_MS)
    assert daily_returns(rows) == {BASE_DAY + 20_001 * DAY_MS: pytest.approx(-0.1)}


def test_sharpe_and_correlation_handle_constant_and_short_series():
    assert sharpe_from_returns([]) == 0.0
    assert sharpe_from_returns([0.1]) == 0.0
    assert sharpe_from_returns([0.1, 0.1, 0.1]) == 0.0
    matrix, counts, days = correlation_matrix([
        curve([100.0, 110.0, 99.0]),
        curve([100.0, 90.0, 99.0]),
        curve([100.0, 100.0, 100.0]),
    ])
    assert matrix[0][1] == matrix[1][0] == -1.0
    assert matrix[0][2] is None
    assert counts[0][1] == 2
    assert days == [BASE_DAY + DAY_MS, BASE_DAY + 2 * DAY_MS]


def test_align_curves_forward_fills_and_uses_allocation_before_first_point():
    specs = [{"allocation": 250.0}, {"allocation": 750.0}]
    curves = [
        curve([250.0, 275.0, 330.0], step=2 * DAY_MS),
        curve([750.0, 675.0, 900.0], start=BASE_DAY + DAY_MS, step=2 * DAY_MS),
    ]
    combined = align_curves(specs, curves)
    assert [point["time"] for point in combined] == [BASE_DAY + index * DAY_MS for index in range(6)]
    assert [point["equity"] for point in combined] == pytest.approx([1000.0, 1000.0, 1025.0, 950.0, 1005.0, 1230.0])


def test_leg_metrics_preserve_provided_values_and_refresh_allocation_trade_counts():
    result = {"metrics": {"custom": 7, "final_equity": 999.0}}
    trades = [{"pnl": 10.0, "fees": 0.0, "side": "long", "bars_held": 1}]
    metrics = leg_metrics(100.0, result, curve([100.0, 110.0]), trades)
    assert metrics["custom"] == 7
    assert metrics["initial_balance"] == 100.0
    assert metrics["final_equity"] == 999.0
    assert metrics["net_profit"] == 10.0
    assert metrics["total_trades"] == metrics["trade_count"] == 1
    assert result["metrics"] == {"custom": 7, "final_equity": 999.0}


def test_portfolio_metrics_and_aggregation_keep_counts_and_cap_public_curve():
    specs = [{"allocation": 250.0}, {"allocation": 750.0}]
    curves = [curve([250.0, 275.0, 330.0]), curve([750.0, 700.0, 800.0])]
    public_legs = [{"metrics": {"risk_halted": False}}, {"metrics": {"risk_halted": True}}]
    trades = [{"pnl": 5.0, "fees": 0.0, "side": "long", "bars_held": 1}]
    metrics = portfolio_metrics(1000.0, with_drawdown(align_curves(specs, curves), 1000.0), trades, [leg["metrics"] for leg in public_legs])
    assert metrics["final_equity"] == 1130.0
    assert metrics["total_return_pct"] == 13.0
    assert metrics["risk_halted"] is True
    assert metrics["total_trades"] == 1
    aggregated = aggregate_portfolio(1000.0, specs, public_legs, curves, trades, max_curve_points=2)
    assert aggregated["equity_curve_truncated"] is True
    assert len(aggregated["equity_curve"]) == 3  # shared downsampler enforces a four-point floor
    assert aggregated["trade_count"] == 1
    assert len(aggregated["correlation"]) == 2
