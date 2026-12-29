"""V5.5 Pine strategy：无未来开盘成交、费用/滑点、金字塔、撤单、风控与指标。"""
from __future__ import annotations

import textwrap

import pytest

from tradingflow.indicators import pine_engine as pe
from tradingflow.indicators import pine_full as pf
from tradingflow.indicators.pine_strategy import PineStrategyError, evaluate_strategy


def code(text: str) -> str:
    return textwrap.dedent(text).strip() + "\n"


def bars(closes=None, n=8):
    closes = closes or [100.0] * n
    return [
        {"time": 1_700_000_000_000 + i * 300_000, "open": close,
         "high": close + 1.0, "low": close - 1.0, "close": close, "volume": 100.0}
        for i, close in enumerate(closes)
    ]


SIMPLE = code('''
    //@version=6
    strategy("NextOpen", overlay=true, initial_capital=1000, default_qty=2,
             commission_type=strategy.commission.percent, commission_value=0.1, slippage=1)
    if bar_index == 1
        strategy.entry("L", strategy.long)
    if bar_index == 3
        strategy.close("L")
    plot(strategy.equity, title="Equity")
''')


def test_default_orders_fill_next_open_with_fees_slippage_and_no_lookahead():
    data = bars([100, 100, 100, 100, 100, 100, 100, 100])
    result = evaluate_strategy(SIMPLE, data, mintick=0.01)
    assert len(result["trades"]) == 1
    trade = result["trades"][0]
    # signal bar1 -> bar2 open 100，买入滑点 +1 tick；bar3 signal -> bar4 open 100，卖出滑点 -1 tick。
    assert trade["entry_bar_index"] == 2 and trade["exit_bar_index"] == 4
    assert trade["entry_price"] == pytest.approx(100.01)
    assert trade["exit_price"] == pytest.approx(99.99)
    assert trade["qty"] == 2.0
    assert trade["fees"] == pytest.approx((100.01 + 99.99) * 2.0 * 0.001)
    assert trade["pnl"] == pytest.approx((99.99 - 100.01) * 2.0 - trade["fees"])
    assert result["final_equity"] == pytest.approx(1000.0 + trade["pnl"])
    assert result["metrics"]["total_trades"] == 1
    assert result["metrics"]["total_fees"] == pytest.approx(trade["fees"])
    assert len(result["equity_curve"]) == len(data)

    mutated = bars()
    mutated[2]["high"], mutated[2]["low"] = 1000.0, 1.0
    mutated[2]["close"] = 180.0
    mutated[4]["high"], mutated[4]["low"] = 1000.0, 1.0
    mutated[4]["close"] = 500.0
    changed = evaluate_strategy(SIMPLE, mutated, mintick=0.01)
    other = changed["trades"][0]
    assert (other["entry_price"], other["exit_price"], other["qty"], other["pnl"]) == pytest.approx(
        (trade["entry_price"], trade["exit_price"], trade["qty"], trade["pnl"]))


def test_process_orders_on_close_uses_current_close():
    script = SIMPLE.replace("slippage=1)", "slippage=1, process_orders_on_close=true)")
    result = evaluate_strategy(script, bars(), mintick=0.01)
    trade = result["trades"][0]
    assert trade["entry_bar_index"] == 1 and trade["exit_bar_index"] == 3


def test_short_trade_cash_per_contract_commission_and_end_of_data_close():
    script = code('''
        //@version=6
        strategy("Short", initial_capital=1000, default_qty=3, pyramiding=0,
                 commission_type=strategy.commission.cash_per_contract, commission_value=0.5, slippage=0)
        if bar_index == 1
            strategy.entry("S", strategy.short)
        plot(strategy.position_size)
    ''')
    data = bars([100, 100, 100, 90, 90, 90, 90, 90])
    result = evaluate_strategy(script, data)
    trade = result["trades"][0]
    assert trade["side"] == "short" and trade["qty"] == 3.0
    assert trade["entry_price"] == 100.0 and trade["exit_price"] == 90.0
    assert trade["fees"] == 3.0
    assert trade["pnl"] == pytest.approx(27.0)
    assert trade["exit_reason"] == "end_of_data"
    assert result["open_position"]["qty"] == 0.0


def test_pyramiding_and_default_qty_percent_of_equity():
    script = code('''
        //@version=6
        strategy("Pyramid", initial_capital=1000, default_qty_type=strategy.percent_of_equity,
                 default_qty=10, pyramiding=2, commission_value=0, slippage=0)
        if bar_index == 1 or bar_index == 2 or bar_index == 3
            strategy.entry("L", strategy.long)
        if bar_index == 4
            strategy.close("L")
        plot(strategy.position_size)
    ''')
    result = evaluate_strategy(script, bars())
    assert len(result["trades"]) == 3
    assert [t["qty"] for t in result["trades"]] == pytest.approx([1.0, 1.0, 1.0])
    assert [t["entry_bar_index"] for t in result["trades"]] == [2, 3, 4]


def test_cancel_and_cancel_all_prevent_unfilled_limit_orders():
    script = code('''
        //@version=6
        strategy("Cancel", initial_capital=1000, default_qty=1)
        if bar_index == 0
            strategy.entry("A", strategy.long, limit=50)
            strategy.entry("B", strategy.long, limit=40)
        if bar_index == 1
            strategy.cancel("A")
            strategy.cancel_all()
        plot(close)
    ''')
    result = evaluate_strategy(script, bars())
    assert result["trades"] == []
    assert [o["status"] for o in result["orders"]] == ["canceled", "canceled"]


def test_exit_bracket_stop_and_take_profit_prices():
    stop_script = code('''
        //@version=6
        strategy("Stop", initial_capital=1000, default_qty=1, slippage=0)
        if bar_index == 0
            strategy.entry("L", strategy.long)
        if bar_index == 1
            strategy.exit("L", from_entry="L", loss=100)
        plot(close)
    ''')
    data = bars([100, 100, 100, 97, 100, 100, 100, 100])
    data[2]["low"] = 97.0
    result = evaluate_strategy(stop_script, data, mintick=0.01)
    assert result["trades"][0]["exit_price"] == pytest.approx(99.0)
    assert result["trades"][0]["exit_reason"] == "stop_loss"


def test_positional_exit_from_entry_and_limit_entry_fill():
    script = code('''
        //@version=6
        strategy("Limits", initial_capital=1000, default_qty=1, slippage=0)
        if bar_index == 0
            strategy.entry("L", strategy.long, limit=99)
        if bar_index == 1
            strategy.exit("X", "L", 1, 105, 95)
        plot(close)
    ''')
    data = bars([100, 99, 100, 106, 106, 106, 106, 106])
    data[0]["low"] = 98.0
    result = evaluate_strategy(script, data)
    trade = result["trades"][0]
    assert trade["entry_price"] == pytest.approx(99.0)
    assert trade["exit_price"] == pytest.approx(106.0)  # 开盘越过限价，按更优 open 成交
    assert trade["exit_reason"] == "take_profit"
    assert result["orders"][1]["from_entry"] == "L"


def test_user_function_can_submit_strategy_orders():
    script = code('''
        //@version=6
        strategy("Function", initial_capital=1000, default_qty=1)
        enter(string id, bool cond) =>
            if cond
                strategy.entry(id, strategy.long)
                return true
            return false
        x = enter("L", bar_index == 1)
        if bar_index == 3
            strategy.close("L")
        plot(x ? 1 : 0)
    ''')
    result = evaluate_strategy(script, bars())
    assert len(result["trades"]) == 1
    assert result["trades"][0]["entry_bar_index"] == 2


def test_optional_existing_risk_manager_can_halt_new_entries():
    script = code('''
        //@version=6
        strategy("Risk", initial_capital=1000, default_qty=10)
        strategy.entry("L", strategy.long)
        plot(strategy.equity)
    ''')
    data = bars([100, 100, 80, 80, 80, 80, 80, 80])
    result = evaluate_strategy(
        {"pine_code": script, "risk": {"max_drawdown_pct": 5.0, "max_consecutive_losses": 99,
                                        "stop_loss_enabled": False, "take_profit_enabled": False}},
        data,
    )
    assert result["metrics"]["risk_halted"] is True
    assert result["metrics"]["halt_reason"] == "MAX_DRAWDOWN"
    assert any("风控" in warning for warning in result["warnings"])


def test_strategy_artifacts_and_strict_public_api():
    artifacts = pf.evaluate_full(SIMPLE, bars())
    assert artifacts["strategy"]["engine"] == "tradingflow_pine_strategy"
    assert artifacts["metrics"]["total_trades"] == 1
    wrapped = pe.evaluate_pine_strategy({"pine_code": SIMPLE}, bars())
    assert wrapped["metrics"]["total_trades"] == 1
    with pytest.raises(ValueError):
        pe.evaluate_pine_strategy('//@version=6\nindicator("I")\nplot(close)', bars())
    with pytest.raises(PineStrategyError):
        evaluate_strategy('//@version=6\nstrategy("X")\nstrategy.risk.max_position_size(10)', bars())
