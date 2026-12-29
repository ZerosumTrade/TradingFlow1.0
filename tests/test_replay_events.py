"""Unit tests for replay event preprocessing and order-flow statistics."""
from __future__ import annotations

import copy

import pytest

from tradingflow.backtest.replay_events import (
    ReplayError,
    aggregate_events,
    event_quality_stats,
    normalize_events,
    normalize_synthetic_bars,
    orderflow_stats,
    resolve_symbol,
    synthetic_events,
    validate_event_container,
)

STEP = 60_000
BASE = 1_700_000_100_000


def trade(offset, price, qty=1.0, side="buy", **extra):
    row = {"time": BASE + offset, "price": price, "qty": qty, "side": side, "kind": "trade"}
    row.update(extra)
    return row


def book(offset, price, bid=None, ask=None, **extra):
    row = {"time": BASE + offset, "price": price, "qty": 0.0, "side": None, "kind": "orderbook"}
    if bid is not None:
        row["bid"] = bid
    if ask is not None:
        row["ask"] = ask
    row.update(extra)
    return row


def bar(offset, open_, high, low, close, volume=10.0):
    return {"time": BASE + offset, "open": open_, "high": high, "low": low, "close": close, "volume": volume}


def test_event_container_limit_is_explicit_and_preserves_input():
    rows = (trade(0, 100.0),)
    assert validate_event_container(rows, max_events=1) is rows
    assert validate_event_container(None) == []
    with pytest.raises(ReplayError) as caught:
        validate_event_container(rows, max_events=0)
    assert caught.value.code == "EVENT_LIMIT"
    assert caught.value.details == {"event_count": 1, "limit": 0}
    with pytest.raises(ReplayError) as caught:
        validate_event_container({"time": BASE})
    assert caught.value.code == "EVENTS_INVALID"


def test_normalize_events_stable_sorts_without_mutating_input():
    rows = [trade(2 * STEP, 103.0), trade(0, 100.0), trade(0, 101.0, symbol=" AAA ")]
    original = copy.deepcopy(rows)
    normalized, was_sorted = normalize_events(rows)
    assert was_sorted is False
    assert [row["time"] for row in normalized] == [BASE, BASE, BASE + 2 * STEP]
    assert [row["price"] for row in normalized] == [100.0, 101.0, 103.0]
    assert normalized[1]["symbol"] == "AAA"
    assert rows == original


def test_normalize_events_accepts_timezone_iso_and_reports_bad_field_index():
    normalized, was_sorted = normalize_events([
        {"time": "2023-11-14T22:13:20Z", "price": 100, "qty": 1, "side": "buy", "kind": "trade"}
    ])
    assert was_sorted is True
    assert normalized[0]["time"] == 1_700_000_000_000
    with pytest.raises(ReplayError) as caught:
        normalize_events([trade(0, 100.0), trade(STEP, 101.0, qty=0.0)])
    assert caught.value.code == "EVENT_INVALID"
    assert caught.value.details["index"] == 1


def test_synthetic_bars_are_sorted_validated_and_expanded_into_bucket_events():
    rows = [bar(STEP + 1_000, 105.0, 115.0, 95.0, 108.0, 20.0), bar(1_000, 100.0, 110.0, 90.0, 105.0)]
    normalized = normalize_synthetic_bars(rows)
    assert [row["time"] for row in normalized] == [BASE + 1_000, BASE + STEP + 1_000]
    expanded = synthetic_events(normalized, "1m")
    assert [row["time"] for row in expanded] == [
        BASE, BASE + 15_000, BASE + 30_000, BASE + 45_000,
        BASE + STEP, BASE + STEP + 15_000, BASE + STEP + 30_000, BASE + STEP + 45_000,
    ]
    assert [row["price"] for row in expanded] == [100.0, 110.0, 90.0, 105.0, 105.0, 115.0, 95.0, 108.0]
    assert [row["qty"] for row in expanded] == pytest.approx([4.0, 2.0, 2.0, 2.0, 8.0, 4.0, 4.0, 4.0])


@pytest.mark.parametrize(
    "rows",
    [
        [bar(0, 100.0, 99.0, 98.0, 100.0)],
        [bar(0, 100.0, 101.0, 99.0, 100.0), bar(0, 100.0, 101.0, 99.0, 100.0)],
        [bar(0, 100.0, 101.0, 99.0, 100.0), bar(STEP, 100.0, 99.0, 98.0, 100.0)],
    ],
)
def test_invalid_synthetic_bars_raise_bars_invalid(rows):
    with pytest.raises(ReplayError) as caught:
        normalize_synthetic_bars(rows)
    assert caught.value.code == "BARS_INVALID"


def test_synthetic_bar_limits_can_be_injected_by_the_orchestrator():
    rows = [bar(0, 100.0, 101.0, 99.0, 100.0), bar(STEP, 100.0, 101.0, 99.0, 100.0)]
    with pytest.raises(ReplayError) as caught:
        normalize_synthetic_bars(rows, max_bars=1)
    assert caught.value.details["limit"] == 1
    with pytest.raises(ReplayError) as caught:
        normalize_synthetic_bars(rows, minimum_bars=3)
    assert caught.value.details["minimum"] == 3


def test_aggregate_events_uses_only_trade_quantity_and_reports_volume_overflow():
    normalized, _ = normalize_events([
        trade(10_000, 101.0, 2.0),
        book(20_000, 102.0, 101.0, 103.0, qty=999.0),
        trade(STEP + 10_000, 103.0, 3.0),
    ])
    bars, indices = aggregate_events(normalized, "1m")
    assert indices == [0, 0, 1]
    assert bars[0] == {"time": BASE, "open": 101.0, "high": 102.0, "low": 101.0, "close": 102.0, "volume": 2.0}
    assert bars[1]["volume"] == 3.0
    overflowing, _ = normalize_events([trade(0, 100.0, 1e308), trade(1_000, 100.0, 1e308)])
    with pytest.raises(ReplayError) as caught:
        aggregate_events(overflowing, "1m")
    assert caught.value.code == "NUMERIC_OVERFLOW"


def test_quality_and_orderflow_stats_cover_missing_sides_and_quotes():
    normalized, _ = normalize_events([
        trade(0, 100.0, 2.0, "buy"),
        trade(1_000, 100.0, 1.0, "sell"),
        trade(2_000, 100.0, 4.0, None),
        book(3_000, 100.0, 99.0, 101.0),
        book(4_000, 100.0, 99.0),
    ])
    assert event_quality_stats(normalized) == {
        "trade_events": 3,
        "orderbook_events": 2,
        "missing_side": 1,
        "missing_quotes": 1,
    }
    stats = orderflow_stats(normalized)
    assert stats["buy_volume"] == 2.0
    assert stats["sell_volume"] == 1.0
    assert stats["unknown_side_volume"] == 4.0
    assert stats["delta"] == 1.0
    assert stats["spread_avg"] == 2.0
    assert stats["spread_bps_avg"] == 200.0
    assert stats["spread_samples"] == 1


def test_orderflow_stats_preserve_numeric_overflow_error():
    normalized, _ = normalize_events([trade(0, 100.0, 1e308, "buy"), trade(STEP, 100.0, 1e308, "buy")])
    with pytest.raises(ReplayError) as caught:
        orderflow_stats(normalized)
    assert caught.value.code == "NUMERIC_OVERFLOW"


def test_resolve_symbol_checks_single_symbol_and_caps_warnings():
    warnings = []
    scheme = {"symbols": ["AAA", "BBB"]}
    assert resolve_symbol(scheme, {}, [], warnings) == "AAA"
    assert len(warnings) == 1
    with pytest.raises(ReplayError) as caught:
        resolve_symbol({"symbols": ["AAA"]}, {"symbol": "BBB"}, [trade(0, 100.0, symbol="AAA")], [])
    assert caught.value.code == "SYMBOL_INVALID"
    with pytest.raises(ReplayError) as caught:
        resolve_symbol({}, {}, [trade(0, 100.0, symbol="AAA"), trade(STEP, 100.0, symbol="BBB")], [])
    assert caught.value.code == "SYMBOL_INVALID"
