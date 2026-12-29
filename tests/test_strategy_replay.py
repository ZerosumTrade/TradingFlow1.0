"""逐笔 / 订单流事件回放后端测试（全部离线）。"""
from __future__ import annotations

import copy
import json

import pytest

from tradingflow.backtest import BacktestEngine
from tradingflow.backtest import replay as replay_mod
from tradingflow.backtest.replay import run_event_replay
from tradingflow.factors import FactorEngine
from tradingflow.indicators import IndicatorService

TF = "1m"
STEP = 60_000
BASE = 1_700_000_100_000


class ScriptedFactorEngine:
    def __init__(self, signal_map=None):
        self.signal_map = {int(k): dict(v) for k, v in (signal_map or {}).items()}
        self.eval_calls = []
        self.compute_calls = []

    def validate_scheme(self, scheme, known_symbols=None):
        return []

    def compute_series(self, scheme, klines):
        self.compute_calls.append(copy.deepcopy(klines))
        return {"close": [float(row["close"]) for row in klines]}

    def evaluate_bar(self, scheme, series, index):
        self.eval_calls.append(int(index))
        flags = {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False}
        flags.update(self.signal_map.get(int(index), {}))
        return {
            "flags": flags,
            "action": "HOLD",
            "reasons": [],
            "conflict": bool(flags["long_entry"] and flags["short_entry"]),
            "values": {"close": series["close"][index]},
        }


def scheme(symbols=("AAA",)):
    return {
        "id": "replay_test",
        "name": "事件回放测试",
        "symbols": list(symbols),
        "timeframe": TF,
        "factors": [],
        "signals": {"long_entry": {"left": "close", "op": ">", "right": 0}},
    }


def make_engine(factor_engine=None, **bt_overrides):
    bt = {
        "initial_balance": 1000.0,
        "fee_rate": 0.0,
        "slippage_bps": 0.0,
        "position_size_pct": 100.0,
        "leverage": 2.0,
        "default_timeframe": TF,
        "max_equity_points": 400,
    }
    bt.update(bt_overrides)
    return BacktestEngine(
        factor_engine=factor_engine or ScriptedFactorEngine(),
        backtest_config=bt,
        symbols=[{"symbol": "AAA", "contract_size": 1.0, "min_lots": 0.01}],
    )


def payload(**overrides):
    out = {"timeframe": TF, "source": "events"}
    out.update(overrides)
    return out


def trade(offset, price, qty=1.0, side="buy", **extra):
    row = {"time": BASE + offset, "price": price, "qty": qty, "side": side, "kind": "trade"}
    row.update(extra)
    return row


def book(offset, price, bid, ask, **extra):
    row = {
        "time": BASE + offset,
        "price": price,
        "qty": 0.0,
        "side": None,
        "kind": "orderbook",
        "bid": bid,
        "ask": ask,
    }
    row.update(extra)
    return row


def ohlcv_bar(offset, open_, high, low, close, volume=10.0):
    return {"time": BASE + offset, "open": open_, "high": high, "low": low, "close": close, "volume": volume}


def test_real_trades_are_stably_sorted_aggregated_and_counted():
    events = [
        trade(70_000, 102.0, 2.0, "sell"),
        trade(10_000, 100.0, 1.0, "buy"),
        trade(80_000, 103.0, 3.0, "buy"),
        trade(5_000, 99.0, 1.0, "sell"),
    ]
    original = copy.deepcopy(events)
    fe = ScriptedFactorEngine()
    result = run_event_replay(make_engine(fe), scheme(), events, payload())

    assert result["ok"] is True
    assert result["mode"] == "tick"
    assert result["event_count"] == 4
    assert result["bars"] == 2
    assert result["orderflow"]["buy_volume"] == 4.0
    assert result["orderflow"]["sell_volume"] == 3.0
    assert result["orderflow"]["delta"] == 1.0
    assert result["orderflow"]["spread_samples"] == 0
    assert result["trades"] == [] and result["fills"] == []
    assert result["metrics"]["final_equity"] == 1000.0
    assert result["equity_point_count"] == 4
    assert len(result["equity_curve"]) == 4
    assert fe.eval_calls == [0]
    aggregated = fe.compute_calls[0]
    assert aggregated[0]["time"] == BASE
    assert aggregated[0]["open"] == 99.0
    assert aggregated[0]["high"] == 100.0
    assert aggregated[0]["low"] == 99.0
    assert aggregated[0]["close"] == 100.0
    assert aggregated[0]["volume"] == 2.0
    assert aggregated[1]["open"] == 102.0 and aggregated[1]["close"] == 103.0
    assert any("稳定排序" in warning for warning in result["warnings"])
    assert events == original


def test_equal_timestamp_events_keep_input_order():
    events = [trade(0, 100.0), trade(0, 101.0), trade(STEP, 102.0)]
    fe = ScriptedFactorEngine()
    result = run_event_replay(make_engine(fe), scheme(), events, payload())
    assert result["ok"] is True
    assert fe.compute_calls[0][0]["open"] == 100.0
    assert fe.compute_calls[0][0]["close"] == 101.0


def test_orderbook_events_choose_orderflow_mode_and_average_spread():
    events = [
        book(0, 100.0, 99.0, 101.0),
        trade(10_000, 101.0, 2.0, "buy"),
        book(20_000, 102.0, 101.5, 102.5),
        book(70_000, 103.0, 101.0, 105.0),
        trade(80_000, 104.0, 1.0, "sell"),
    ]
    result = run_event_replay(make_engine(), scheme(), events, payload())

    assert result["ok"] is True
    assert result["mode"] == "orderflow"
    assert result["bars"] == 2
    flow = result["orderflow"]
    assert flow["buy_volume"] == 2.0
    assert flow["sell_volume"] == 1.0
    assert flow["delta"] == 1.0
    assert flow["spread_samples"] == 3
    assert flow["spread_avg"] == pytest.approx(7.0 / 3.0)
    assert flow["trade_events"] == 2
    assert flow["orderbook_events"] == 3


def test_orderbook_only_stream_warns_that_volume_is_zero():
    events = [book(0, 100.0, 99.0, 101.0), book(70_000, 101.0, 100.0, 102.0)]
    result = run_event_replay(make_engine(), scheme(), events, payload())
    assert result["ok"] is True
    assert result["orderflow"]["buy_volume"] == 0.0
    assert any("成交量为 0" in warning for warning in result["warnings"])


def test_empty_events_synthesize_four_ticks_per_ohlcv_bar():
    bars = [
        ohlcv_bar(0, 100.0, 110.0, 90.0, 105.0, 10.0),
        ohlcv_bar(STEP, 105.0, 115.0, 95.0, 108.0, 20.0),
    ]
    fe = ScriptedFactorEngine()
    result = run_event_replay(make_engine(fe), scheme(), [], payload(bars=bars, synthetic_if_empty=True))

    assert result["ok"] is True
    assert result["mode"] == "synthetic"
    assert result["source"] == "synthetic"
    assert result["event_count"] == 8
    assert result["bars"] == 2
    assert result["orderflow"]["buy_volume"] == 0.0
    assert result["orderflow"]["sell_volume"] == 0.0
    assert result["orderflow"]["delta"] == 0.0
    assert result["orderflow"]["unknown_side_volume"] == 30.0
    assert any("source='synthetic'" in warning for warning in result["warnings"])
    assert any("open/high/low/close" in warning for warning in result["warnings"])
    assert fe.compute_calls[0][0]["open"] == 100.0
    assert fe.compute_calls[0][0]["high"] == 110.0
    assert fe.compute_calls[0][0]["low"] == 90.0
    assert fe.compute_calls[0][0]["close"] == 105.0
    assert fe.compute_calls[0][0]["volume"] == pytest.approx(10.0)
    assert fe.compute_calls[0][1]["volume"] == pytest.approx(20.0)
    assert [event["price"] for event in result["events"]] == [100.0, 110.0, 90.0, 105.0, 105.0, 115.0, 95.0, 108.0]
    assert [event["time"] for event in result["events"]] == [
        BASE + offset for offset in (0, 15_000, 30_000, 45_000, STEP, STEP + 15_000, STEP + 30_000, STEP + 45_000)
    ]
    assert [event["qty"] for event in result["events"]] == pytest.approx([4.0, 2.0, 2.0, 2.0, 8.0, 4.0, 4.0, 4.0])
    assert all(event["kind"] == "trade" and event["side"] is None for event in result["events"])


def test_explicit_synthetic_source_ignores_real_events_with_warning():
    bars = [ohlcv_bar(0, 100.0, 101.0, 99.0, 100.0), ohlcv_bar(STEP, 100.0, 102.0, 98.0, 101.0)]
    result = run_event_replay(
        make_engine(), scheme(), [trade(0, 500.0)], payload(source="synthetic", bars=bars)
    )
    assert result["ok"] is True
    assert result["mode"] == "synthetic" and result["source"] == "synthetic"
    assert result["event_count"] == 8
    assert any("忽略 1 个真实事件" in warning for warning in result["warnings"])


def test_explicit_synthetic_source_does_not_claim_empty_event_fallback():
    bars = [ohlcv_bar(0, 100.0, 101.0, 99.0, 100.0), ohlcv_bar(STEP, 100.0, 102.0, 98.0, 101.0)]
    result = run_event_replay(make_engine(), scheme(), [], payload(source="synthetic", bars=bars))
    assert result["ok"] is True
    assert any("显式请求" in warning for warning in result["warnings"])
    assert not any("synthetic_if_empty=true" in warning for warning in result["warnings"])


def test_explicit_synthetic_event_source_selects_synthetic_without_source_label():
    bars = [ohlcv_bar(0, 100.0, 101.0, 99.0, 100.0), ohlcv_bar(STEP, 100.0, 102.0, 98.0, 101.0)]
    result = run_event_replay(make_engine(), scheme(), [], payload(event_source="synthetic", bars=bars))
    assert result["ok"] is True
    assert result["mode"] == "synthetic" and result["source"] == "synthetic"
    assert len(result["events"]) == 8


def test_synthetic_bars_are_anchored_to_timeframe_bucket():
    bars = [
        ohlcv_bar(1_000, 100.0, 110.0, 90.0, 105.0, 10.0),
        ohlcv_bar(STEP + 1_000, 105.0, 115.0, 95.0, 108.0, 20.0),
    ]
    fe = ScriptedFactorEngine()
    result = run_event_replay(make_engine(fe), scheme(), [], payload(bars=bars, synthetic_if_empty=True))
    assert result["ok"] is True
    assert result["bars"] == 2
    assert fe.compute_calls[0][0]["time"] == BASE
    assert fe.compute_calls[0][1]["time"] == BASE + STEP


@pytest.mark.parametrize(
    "mutate",
    [
        lambda rows: rows[0].update(time=0),
        lambda rows: rows[0].update(time="2023-11-14T22:13:20"),
        lambda rows: rows[0].update(price=0.0),
        lambda rows: rows[0].update(price=float("nan")),
        lambda rows: rows[0].update(qty=0.0),
        lambda rows: rows[0].update(qty=-1.0),
        lambda rows: rows[0].update(side="LONG"),
        lambda rows: rows[0].update(kind="snapshot"),
        lambda rows: rows[0].update(kind="orderbook", qty=0.0, side=None, bid=102.0, ask=101.0),
    ],
)
def test_invalid_events_return_structured_error(mutate):
    rows = [trade(0, 100.0), trade(STEP, 101.0)]
    mutate(rows)
    result = run_event_replay(make_engine(), scheme(), rows, payload())
    assert result["ok"] is False
    assert result["error"]["code"] == "EVENT_INVALID"
    assert result["error"]["details"]["index"] == 0
    assert result["event_count"] == 0 and result["bars"] == 0
    assert result["trades"] == [] and result["equity_curve"] == []


def test_event_limit_is_enforced_before_normalization(monkeypatch):
    monkeypatch.setattr(replay_mod, "MAX_EVENTS", 2)
    result = run_event_replay(make_engine(), scheme(), [trade(0, 100.0)] * 3, payload())
    assert result["ok"] is False
    assert result["error"]["code"] == "EVENT_LIMIT"
    assert result["error"]["details"]["limit"] == 2


def test_insufficient_real_events_require_explicit_synthetic_fallback():
    one_event = [trade(0, 100.0)]
    rejected = run_event_replay(make_engine(), scheme(), one_event, payload())
    assert rejected["ok"] is False
    assert rejected["error"]["code"] == "EVENTS_INSUFFICIENT"

    bars = [ohlcv_bar(0, 100.0, 101.0, 99.0, 100.0), ohlcv_bar(STEP, 100.0, 102.0, 98.0, 101.0)]
    fallback = run_event_replay(
        make_engine(), scheme(), one_event, payload(bars=bars, synthetic_if_empty=True)
    )
    assert fallback["ok"] is True
    assert fallback["mode"] == "synthetic"
    assert any("真实事件聚合不足" in warning for warning in fallback["warnings"])


def test_live_event_source_never_uses_synthetic_fallback():
    bars = [ohlcv_bar(0, 100.0, 101.0, 99.0, 100.0), ohlcv_bar(STEP, 100.0, 102.0, 98.0, 101.0)]
    result = run_event_replay(
        make_engine(), scheme(), [trade(0, 100.0)],
        payload(event_source="live", synthetic_if_empty=True, bars=bars),
    )
    assert result["ok"] is False
    assert result["error"]["code"] == "REPLAY_INSUFFICIENT_REAL_EVENTS"


def test_empty_events_without_synthetic_permission_fail():
    result = run_event_replay(make_engine(), scheme(), [], payload())
    assert result["ok"] is False
    assert result["error"]["code"] == "EVENTS_INSUFFICIENT"


def test_synthetic_requires_valid_ohlcv_bars():
    result = run_event_replay(
        make_engine(), scheme(), [], payload(bars=[ohlcv_bar(0, 100.0, 99.0, 98.0, 100.0)], synthetic_if_empty=True)
    )
    assert result["ok"] is False
    assert result["error"]["code"] == "BARS_INVALID"


def test_signal_fills_at_next_bar_first_event_with_fees_and_slippage():
    fe = ScriptedFactorEngine({0: {"long_entry": True}})
    engine = make_engine(fe, fee_rate=0.001, slippage_bps=10.0)
    events = [trade(0, 100.0), trade(STEP, 110.0), trade(STEP + 1_000, 120.0)]
    result = run_event_replay(engine, scheme(), events, payload())

    assert result["ok"] is True
    assert fe.eval_calls == [0]
    assert len(result["trades"]) == 1
    filled = result["trades"][0]
    entry = 110.0 * 1.001
    exit_price = 120.0 * 0.999
    qty = 1000.0 / entry
    entry_fee = entry * qty * 0.001
    exit_fee = exit_price * qty * 0.001
    expected_pnl = (exit_price - entry) * qty - entry_fee - exit_fee
    assert filled["entry_time"] == BASE + STEP
    assert filled["exit_time"] == BASE + STEP + 1_000
    assert filled["entry_price"] == pytest.approx(entry)
    assert filled["exit_price"] == pytest.approx(exit_price)
    assert filled["qty"] == pytest.approx(qty)
    assert filled["fees"] == pytest.approx(entry_fee + exit_fee)
    assert filled["pnl"] == pytest.approx(expected_pnl)
    assert filled["exit_reason"] == "end_of_data"
    assert result["metrics"]["final_equity"] == pytest.approx(1000.0 + expected_pnl)
    assert result["metrics"]["total_fees"] == pytest.approx(entry_fee + exit_fee)
    assert [row["action"] for row in result["fills"]] == ["open_long", "close_long"]
    assert result["fills"][0]["reference_price"] == 110.0
    assert result["fills"][0]["slippage_cost"] == pytest.approx((entry - 110.0) * qty)


def test_backend_position_size_pct_remains_a_percentage_contract():
    fe = ScriptedFactorEngine({0: {"long_entry": True}})
    engine = make_engine(fe, position_size_pct=10.0)
    events = [trade(0, 100.0), trade(STEP, 100.0)]
    result = run_event_replay(engine, scheme(), events, payload())
    assert result["ok"] is True
    assert result["config"]["position_size_pct"] == 10.0
    assert result["fills"][0]["qty"] == pytest.approx(1.0)


def test_exit_signal_executes_at_next_event_not_current_bar_close():
    fe = ScriptedFactorEngine({0: {"long_entry": True}, 1: {"long_exit": True}})
    events = [
        trade(0, 100.0),
        trade(STEP, 110.0),
        trade(STEP + 10_000, 120.0),
        trade(2 * STEP, 130.0),
        trade(2 * STEP + 10_000, 999.0),
    ]
    result = run_event_replay(make_engine(fe), scheme(), events, payload())
    assert result["ok"] is True
    assert fe.eval_calls == [0, 1]
    filled = result["trades"][0]
    assert filled["entry_time"] == BASE + STEP
    assert filled["exit_time"] == BASE + 2 * STEP
    assert filled["exit_price"] == 130.0
    assert filled["exit_reason"] == "signal_exit"


def test_reverse_closes_old_position_then_opens_short():
    fe = ScriptedFactorEngine({0: {"long_entry": True}, 1: {"short_entry": True}})
    events = [trade(0, 100.0), trade(STEP, 110.0), trade(2 * STEP, 120.0)]
    result = run_event_replay(make_engine(fe), scheme(), events, payload())

    assert result["ok"] is True
    assert [row["action"] for row in result["fills"]] == [
        "open_long", "close_long", "open_short", "close_short"
    ]
    assert len(result["trades"]) == 2
    assert result["trades"][0]["side"] == "long"
    assert result["trades"][0]["exit_reason"] == "reverse"
    assert result["trades"][0]["pnl"] == pytest.approx((120.0 - 110.0) * (1000.0 / 110.0))
    assert result["trades"][1]["side"] == "short"
    assert result["trades"][1]["exit_reason"] == "end_of_data"
    assert result["metrics"]["final_equity"] == pytest.approx(1000.0 + (120.0 - 110.0) * (1000.0 / 110.0))


def test_reversal_can_be_disabled():
    fe = ScriptedFactorEngine({0: {"long_entry": True}, 1: {"short_entry": True}})
    events = [trade(0, 100.0), trade(STEP, 110.0), trade(2 * STEP, 120.0)]
    result = run_event_replay(make_engine(fe), scheme(), events, payload(allow_reversal=False))
    assert result["ok"] is True
    assert len(result["trades"]) == 1
    assert result["trades"][0]["exit_reason"] == "signal_exit"
    assert [row["action"] for row in result["fills"]] == ["open_long", "close_long"]
    assert result["metrics"]["final_equity"] == pytest.approx(1000.0 + (120.0 - 110.0) * (1000.0 / 110.0))


def test_real_factor_engine_uses_only_previous_closed_bar(tmp_path):
    indicators_path = tmp_path / "indicators.json"
    indicators_path.write_text(json.dumps({"external": []}), encoding="utf-8")
    indicators = IndicatorService(indicators_path)
    try:
        factor_engine = FactorEngine(indicators)
        real_scheme = scheme()
        real_scheme["factors"] = [{"id": "px", "name": "价格", "kind": "formula", "formula": "close"}]
        real_scheme["signals"] = {"long_entry": {"left": "px", "op": ">", "right": 115}}
        engine = BacktestEngine(
            factor_engine=factor_engine,
            backtest_config={"initial_balance": 1000.0, "fee_rate": 0.0, "slippage_bps": 0.0, "position_size_pct": 100.0},
            symbols=[{"symbol": "AAA"}],
        )
        events = [
            trade(0, 100.0),
            trade(10_000, 106.0),
            trade(STEP, 110.0),
            trade(STEP + 10_000, 120.0),
            trade(2 * STEP, 130.0),
        ]
        result = run_event_replay(engine, real_scheme, events, payload())
        assert result["ok"] is True
        assert len(result["trades"]) == 1
        assert result["trades"][0]["entry_time"] == BASE + 2 * STEP
        assert result["trades"][0]["entry_price"] == 130.0
    finally:
        indicators.close()
        indicators_path.unlink(missing_ok=True)


def test_equity_curve_is_downsampled_without_losing_endpoints():
    events = [trade(i * STEP, 100.0 + i) for i in range(10)]
    result = run_event_replay(make_engine(), scheme(), events, payload(max_equity_points=4))
    assert result["ok"] is True
    assert result["equity_point_count"] == 10
    assert len(result["equity_curve"]) <= 4
    assert result["equity_curve"][0]["time"] == BASE
    assert result["equity_curve"][-1]["time"] == BASE + 9 * STEP


@pytest.mark.parametrize(
    "override",
    [
        {"fee_rate": -0.1},
        {"fee_rate": 1.0},
        {"slippage_bps": 10_000.0},
        {"position_size_pct": 0.0},
        {"position_size_pct": 101.0},
        {"leverage": 0.0},
        {"synthetic_if_empty": "true"},
    ],
)
def test_invalid_payload_config_returns_structured_error(override):
    events = [trade(0, 100.0), trade(STEP, 101.0)]
    result = run_event_replay(make_engine(), scheme(), events, payload(**override))
    assert result["ok"] is False
    assert result["error"]["code"] == "CONFIG_INVALID"


def test_iso_time_with_timezone_is_accepted():
    events = [
        {"time": "2023-11-14T22:13:20Z", "price": 100.0, "qty": 1.0, "side": "buy", "kind": "trade"},
        {"time": "2023-11-14T22:14:20Z", "price": 101.0, "qty": 1.0, "side": "sell", "kind": "trade"},
    ]
    result = run_event_replay(make_engine(), scheme(), events, payload())
    assert result["ok"] is True
    assert result["event_count"] == 2
    assert result["metrics"]["period_days"] == pytest.approx(1.0 / 1440.0, abs=1e-6)


def test_missing_trade_side_is_valid_but_excluded_from_delta():
    events = [trade(0, 100.0, 2.0, None), trade(STEP, 101.0, 1.0, "buy")]
    result = run_event_replay(make_engine(), scheme(), events, payload())
    assert result["ok"] is True
    assert result["orderflow"]["buy_volume"] == 1.0
    assert result["orderflow"]["sell_volume"] == 0.0
    assert result["orderflow"]["unknown_side_volume"] == 2.0
    assert any("缺少 side" in warning for warning in result["warnings"])


@pytest.mark.parametrize("side", ["buy", "sell", None])
def test_orderflow_cumulative_volume_overflow_is_not_silently_zeroed(side):
    events = [trade(0, 100.0, 1e308, side), trade(STEP, 101.0, 1e308, side)]
    result = run_event_replay(make_engine(), scheme(), events, payload())
    assert result["ok"] is False
    assert result["error"]["code"] == "NUMERIC_OVERFLOW"


def test_orderflow_cumulative_spread_overflow_is_reported():
    events = [
        book(0, 5.5e307, 1e307, 1e308),
        book(STEP, 5.5e307, 1e307, 1e308),
    ]
    result = run_event_replay(make_engine(), scheme(), events, payload())
    assert result["ok"] is False
    assert result["error"]["code"] == "NUMERIC_OVERFLOW"


def test_orderbook_without_full_quote_is_valid_but_excluded_from_spread():
    events = [
        {"time": BASE, "price": 100.0, "qty": 0.0, "side": None, "kind": "orderbook", "bid": 99.0},
        book(STEP, 101.0, 100.0, 102.0),
    ]
    result = run_event_replay(make_engine(), scheme(), events, payload())
    assert result["ok"] is True
    assert result["orderflow"]["spread_samples"] == 1
    assert result["orderflow"]["spread_avg"] == 2.0
    assert any("缺少 bid 或 ask" in warning for warning in result["warnings"])


def test_success_and_failure_results_are_strict_json_serializable():
    events = [trade(0, 100.0), trade(STEP, 101.0)]
    success = run_event_replay(make_engine(), scheme(), events, payload())
    failure = run_event_replay(make_engine(), scheme(), [trade(0, float("nan"))], payload())
    assert success["ok"] is True and failure["ok"] is False
    json.dumps(success, allow_nan=False)
    json.dumps(failure, allow_nan=False)
