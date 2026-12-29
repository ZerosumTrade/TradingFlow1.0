"""风控模块离线测试：每条规则、顺序、reduce_only 放行、熔断/重置、止盈止损、clock 注入。"""
from __future__ import annotations

import copy
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tradingflow.risk import RiskError, RiskManager  # noqa: E402


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = float(now)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += float(seconds)
        return self.now


def base_config(**overrides):
    cfg = {
        "max_order_notional": 30000.0,
        "max_position_notional": 60000.0,
        "max_drawdown_pct": 12.0,
        "stop_loss_enabled": True,
        "stop_loss_pct": 1.2,
        "take_profit_enabled": False,
        "take_profit_pct": 2.4,
        "circuit_breaker_enabled": True,
        "max_consecutive_losses": 3,
        "max_orders_per_minute": 12,
        "max_price_deviation_pct": 1.5,
        "min_order_notional": 5.0,
        "breaker_cooldown_seconds": 300,
        "leverage": 5.0,
    }
    cfg.update(overrides)
    return cfg


def make_rm(clock=None, **overrides):
    clock = clock or FakeClock()
    rm = RiskManager(base_config(**overrides), clock=clock)
    rm.start(10000.0)
    return rm, clock


def order(**kw):
    req = {
        "symbol": "BTC-USDT-SWAP",
        "side": "buy",
        "order_type": "market",
        "qty": 0.01,
        "price": None,
        "reduce_only": False,
        "position_side": None,
        "source": "manual",
    }
    req.update(kw)
    return req


def expect_code(rm, request, expected, **kwargs):
    kw = {
        "equity": 10000.0,
        "available": 10000.0,
        "mark_price": 100.0,
        "position_qty": 0.0,
    }
    kw.update(kwargs)
    with pytest.raises(RiskError) as excinfo:
        rm.check_order(request, **kw)
    err = excinfo.value
    assert err.code == expected, f"expected {expected}, got {err.code}: {err.message}"
    return err


# --------------------------------------------------------------------- 基础形状
def test_risk_error_to_dict():
    err = RiskError("测试错误", code="RISK_X", details={"a": 1})
    assert err.code == "RISK_X"
    assert err.message == "测试错误"
    assert err.details == {"a": 1}
    assert err.to_dict() == {"error": "RISK_X", "message": "测试错误", "details": {"a": 1}}
    assert "测试错误" in str(err)


def test_start_resets_and_snapshot_shape():
    clock = FakeClock(1000.0)
    rm = RiskManager(base_config(), clock=clock)
    snap = rm.snapshot()
    # 未 start 时的安全默认
    assert snap["halted"] is False and snap["halt_code"] is None
    rm.start(100000.0)
    snap = rm.snapshot()
    required = {
        "halted", "halt_code", "halt_reason", "drawdown_pct", "peak_equity", "current_equity",
        "consecutive_losses", "orders_last_minute", "stop_loss_enabled", "stop_loss_pct",
        "take_profit_enabled", "take_profit_pct", "limits",
    }
    assert required.issubset(set(snap.keys()))
    assert snap["halted"] is False and snap["halt_code"] is None and snap["halt_reason"] is None
    assert snap["peak_equity"] == 100000.0 and snap["current_equity"] == 100000.0
    assert snap["drawdown_pct"] == 0.0
    assert snap["consecutive_losses"] == 0 and snap["orders_last_minute"] == 0
    limits = snap["limits"]
    for key in (
        "max_order_notional", "max_position_notional", "max_drawdown_pct", "max_orders_per_minute",
        "max_price_deviation_pct", "max_consecutive_losses",
    ):
        assert key in limits
    assert limits["max_order_notional"] == 30000.0
    assert limits["max_consecutive_losses"] == 3


def test_start_clears_previous_session_state():
    rm, clock = make_rm()
    rm.update_equity(8000.0)  # -20% → halted
    assert rm.snapshot()["halted"] is True
    rm.on_trade_closed(-1.0)
    rm.register_order(order())
    rm.start(50000.0)
    snap = rm.snapshot()
    assert snap["halted"] is False and snap["halt_code"] is None
    assert snap["peak_equity"] == 50000.0 and snap["current_equity"] == 50000.0
    assert snap["consecutive_losses"] == 0 and snap["orders_last_minute"] == 0
    assert snap["drawdown_pct"] == 0.0


# --------------------------------------------------------------------- 单条规则
def test_order_notional_limit_and_ref_price():
    rm, _ = make_rm(max_order_notional=1000.0, max_price_deviation_pct=100.0, max_position_notional=1e9)
    # qty 10 * mark 100 = 1000 → 恰好等于上限，放行
    assert rm.check_order(order(qty=10), equity=1e6, available=1e6, mark_price=100.0) is None
    err = expect_code(rm, order(qty=10.001), "RISK_ORDER_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0)
    assert err.details["order_notional"] == pytest.approx(1000.1)
    assert err.details["limit"] == 1000.0
    # 限价单 ref = 限价（而不是 mark）：qty 10 * 99 = 990 放行；qty 11 * 99 = 1089 拒绝
    assert rm.check_order(order(qty=11, order_type="limit", price=90.0), equity=1e6, available=1e6, mark_price=100.0) is None
    expect_code(rm, order(qty=12, order_type="limit", price=90.0), "RISK_ORDER_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0)
    # 市价单即使带了 price 也以 mark 为 ref
    expect_code(rm, order(qty=11, order_type="market", price=90.0), "RISK_ORDER_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0)


def test_min_notional():
    rm, _ = make_rm(min_order_notional=5.0, max_order_notional=100000.0)
    expect_code(rm, order(qty=0.04), "RISK_MIN_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0)  # 4 USDT
    # 恰好等于 min 放行
    assert rm.check_order(order(qty=0.05), equity=1e6, available=1e6, mark_price=100.0) is None
    # 限价单 ref 用限价
    expect_code(rm, order(qty=0.04, order_type="limit", price=100.0), "RISK_MIN_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0)


def test_position_notional_includes_existing_position():
    rm, _ = make_rm(max_position_notional=60000.0, max_order_notional=1e9, max_price_deviation_pct=100.0)
    # 现有 500 * 100 = 50000；再开 150 * 100 = 15000 → 65000 > 60000
    err = expect_code(rm, order(qty=150), "RISK_POSITION_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0, position_qty=500.0)
    assert err.details["limit"] == 60000.0
    # 恰好 60000 放行
    assert rm.check_order(order(qty=100), equity=1e6, available=1e6, mark_price=100.0, position_qty=500.0) is None
    # 空头持仓也用 abs(position_qty)
    expect_code(rm, order(side="sell", qty=150), "RISK_POSITION_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0, position_qty=-500.0)
    # 现有持仓为 0 时只按本单
    assert rm.check_order(order(qty=599), equity=1e6, available=1e6, mark_price=100.0, position_qty=0.0) is None


def test_rate_limit_window_uses_clock():
    clock = FakeClock(1000.0)
    rm, _ = make_rm(clock, max_orders_per_minute=3, max_position_notional=1e9, max_order_notional=1e9)
    for _ in range(3):
        rm.check_order(order(qty=1), equity=1e7, available=1e7, mark_price=100.0)
        rm.register_order(order(qty=1))
    assert rm.snapshot()["orders_last_minute"] == 3
    err = expect_code(rm, order(qty=1), "RISK_RATE_LIMIT", equity=1e7, available=1e7, mark_price=100.0)
    assert err.details["limit"] == 3
    # 59 秒后仍在窗口内
    clock.advance(59.0)
    expect_code(rm, order(qty=1), "RISK_RATE_LIMIT", equity=1e7, available=1e7, mark_price=100.0)
    # 61 秒后旧记录过期
    clock.advance(2.0)
    assert rm.snapshot()["orders_last_minute"] == 0
    assert rm.check_order(order(qty=1), equity=1e7, available=1e7, mark_price=100.0) is None
    rm.register_order(order(qty=1))
    assert rm.snapshot()["orders_last_minute"] == 1


def test_reduce_only_orders_are_not_registered():
    rm, _ = make_rm(max_orders_per_minute=2)
    rm.register_order({"qty": 1, "reduce_only": True})
    rm.register_order({"qty": 1, "reduce_only": "true"})
    rm.register_order(None)  # None 视为普通开仓单
    snap = rm.snapshot()
    assert snap["orders_last_minute"] == 1
    # 再登记到上限
    rm.register_order({"qty": 1, "reduce_only": False})
    snap = rm.snapshot()
    assert snap["orders_last_minute"] == 2
    expect_code(rm, order(qty=0.1), "RISK_RATE_LIMIT", equity=1e5, available=1e5, mark_price=100.0)
    # reduce_only 绕过频率限制
    assert rm.check_order(order(qty=0.1, reduce_only=True), equity=1e5, available=1e5, mark_price=100.0) is None


def test_price_deviation_only_for_limit_orders():
    rm, _ = make_rm(max_price_deviation_pct=1.5, max_order_notional=1e9, max_position_notional=1e9)
    # mark=100；限价 102 → 2% > 1.5%
    err = expect_code(rm, order(qty=10, order_type="limit", price=102.0), "RISK_PRICE_DEVIATION", equity=1e6, available=1e6, mark_price=100.0)
    assert err.details["deviation_pct"] == pytest.approx(2.0)
    # 下偏 2% 同样拒绝
    expect_code(rm, order(qty=10, order_type="limit", price=98.0), "RISK_PRICE_DEVIATION", equity=1e6, available=1e6, mark_price=100.0)
    # 恰好 1.5% 放行
    assert rm.check_order(order(qty=10, order_type="limit", price=101.5), equity=1e6, available=1e6, mark_price=100.0) is None
    assert rm.check_order(order(qty=10, order_type="limit", price=98.5), equity=1e6, available=1e6, mark_price=100.0) is None
    # 市价单带 price 不参与偏离校验
    assert rm.check_order(order(qty=10, order_type="market", price=102.0), equity=1e6, available=1e6, mark_price=100.0) is None


def test_insufficient_margin_and_leverage_resolution():
    rm, _ = make_rm(leverage=5.0, max_order_notional=1e9, max_position_notional=1e9)
    # 名义 500 → 保证金 100；available 100 恰好放行
    assert rm.check_order(order(qty=5), equity=1e6, available=100.0, mark_price=100.0) is None
    err = expect_code(rm, order(qty=5.1), "RISK_INSUFFICIENT_MARGIN", equity=1e6, available=100.0, mark_price=100.0)
    assert err.details["margin_required"] == pytest.approx(102.0)
    assert err.details["leverage"] == 5.0
    # 显式 leverage 关键字覆盖配置
    expect_code(rm, order(qty=3), "RISK_INSUFFICIENT_MARGIN", equity=1e6, available=100.0, mark_price=100.0, leverage=2.0)
    # request["leverage"] 次之
    expect_code(rm, order(qty=3, leverage=2.0), "RISK_INSUFFICIENT_MARGIN", equity=1e6, available=100.0, mark_price=100.0)
    # 高杠杆下同一单通过
    assert rm.check_order(order(qty=3, leverage=10.0), equity=1e6, available=100.0, mark_price=100.0) is None
    # 限价单按限价计算保证金
    assert rm.check_order(order(qty=5, order_type="limit", price=100.0), equity=1e6, available=100.0, mark_price=100.0) is None


def test_reduce_only_skips_halt_notional_rate_and_deviation():
    rm, _ = make_rm(max_orders_per_minute=1, max_order_notional=100.0, max_price_deviation_pct=1.5, max_position_notional=100.0)
    rm.update_equity(50000.0)  # 10000 → 50000 是盈利，不会熔断
    assert rm.snapshot()["halted"] is False
    rm.register_order(order())
    # 用超大名义/远离限价/已触发频率的 reduce_only 平仓请求：都应放行（只校验 qty>0）
    req = order(qty=99999, order_type="limit", price=1.0, reduce_only=True, side="sell", position_side="long")
    assert rm.check_order(req, equity=0.0, available=0.0, mark_price=100.0) is None
    # 熔断状态下 reduce_only 也放行
    rm.update_equity(1000.0)  # peak 50000 → drawdown 98% → halted
    assert rm.snapshot()["halted"] is True
    assert rm.check_order(req, equity=0.0, available=0.0, mark_price=100.0) is None
    # 非 reduce_only 在这个状态下先被 halted 拦截
    expect_code(rm, order(qty=0.01, reduce_only=False), "RISK_HALTED", equity=0.0, available=0.0, mark_price=100.0)


def test_reduce_only_basic_quantity_validation():
    rm, _ = make_rm()
    for bad_qty in (0, 0.0, -1, None, "abc", float("nan"), float("inf")):
        with pytest.raises(RiskError) as excinfo:
            rm.check_order(order(qty=bad_qty, reduce_only=True), equity=100.0, available=100.0, mark_price=100.0)
        assert excinfo.value.code == "RISK_INVALID_QUANTITY"


def test_non_reduce_only_invalid_qty_hits_min_notional_or_notional_rule():
    rm, _ = make_rm(min_order_notional=5.0)
    expect_code(rm, order(qty=0), "RISK_MIN_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0)
    expect_code(rm, order(qty=-1), "RISK_MIN_NOTIONAL", equity=1e6, available=1e6, mark_price=100.0)


# --------------------------------------------------------------------- 熔断：回撤
def test_update_equity_peak_drawdown_and_max_drawdown_halt():
    rm, clock = make_rm(max_drawdown_pct=12.0)
    snap = rm.update_equity(110000.0)
    assert snap["peak_equity"] == 110000.0 and snap["current_equity"] == 110000.0
    assert snap["drawdown_pct"] == 0.0 and snap["halted"] is False
    snap = rm.update_equity(99000.0)  # (110000-99000)/110000 = 10%
    assert snap["drawdown_pct"] == pytest.approx(10.0)
    assert snap["halted"] is False and snap["halt_code"] is None
    snap = rm.update_equity(96800.0)  # 恰好 12% → 触发
    assert snap["drawdown_pct"] == pytest.approx(12.0)
    assert snap["halted"] is True
    assert snap["halt_code"] == "MAX_DRAWDOWN"
    assert "回撤" in snap["halt_reason"]
    # 熔断后即使权益反弹也不会自动解除
    snap = rm.update_equity(120000.0)
    assert snap["halted"] is True and snap["halt_code"] == "MAX_DRAWDOWN"
    assert snap["peak_equity"] == 120000.0 and snap["drawdown_pct"] == 0.0
    # 此时开仓被拒
    err = expect_code(rm, order(qty=0.1), "RISK_HALTED", equity=120000.0, available=120000.0, mark_price=100.0)
    assert err.details["halt_code"] == "MAX_DRAWDOWN"


def test_drawdown_not_halted_below_threshold_and_disabled_threshold():
    rm, _ = make_rm(max_drawdown_pct=12.0)
    snap = rm.update_equity(90000.0)  # 10%
    assert snap["halted"] is False
    # max_drawdown_pct <= 0 视为关闭该熔断
    rm2, _ = make_rm(max_drawdown_pct=0.0)
    snap2 = rm2.update_equity(1.0)  # 99.99% 回撤
    assert snap2["halted"] is False
    # 负权益也能处理（不回绕）
    rm3, _ = make_rm(max_drawdown_pct=50.0)
    snap3 = rm3.update_equity(-100.0)
    assert snap3["halted"] is True and snap3["halt_code"] == "MAX_DRAWDOWN"
    assert snap3["drawdown_pct"] > 100.0


# --------------------------------------------------------------------- 熔断：连亏
def test_consecutive_losses_halt_and_reset():
    clock = FakeClock(1000.0)
    rm = RiskManager(base_config(max_consecutive_losses=3), clock=clock)
    rm.start(10000.0)
    rm.on_trade_closed(-10.0)
    rm.on_trade_closed(-5.0)
    snap = rm.snapshot()
    assert snap["consecutive_losses"] == 2 and snap["halted"] is False
    rm.on_trade_closed(-1.0)
    snap = rm.snapshot()
    assert snap["consecutive_losses"] == 3
    assert snap["halted"] is True and snap["halt_code"] == "CONSECUTIVE_LOSSES"
    assert "连续亏损" in snap["halt_reason"]
    assert snap["halted_at"] == 1000.0
    err = expect_code(rm, order(qty=0.1), "RISK_HALTED", equity=10000.0, available=10000.0, mark_price=100.0)
    assert err.details["halt_code"] == "CONSECUTIVE_LOSSES"
    # reduce_only 放行
    assert rm.check_order(order(qty=0.1, reduce_only=True), equity=10000.0, available=10000.0, mark_price=100.0) is None
    # reset_halt(equity) 解除并重建峰值/回撤
    rm.reset_halt(equity=9000.0)
    snap = rm.snapshot()
    assert snap["halted"] is False and snap["halt_code"] is None and snap["halt_reason"] is None
    assert snap["consecutive_losses"] == 0
    assert snap["peak_equity"] == 9000.0 and snap["current_equity"] == 9000.0 and snap["drawdown_pct"] == 0.0
    assert rm.check_order(order(qty=0.1), equity=9000.0, available=9000.0, mark_price=100.0) is None


def test_win_or_breakeven_resets_loss_streak():
    rm, _ = make_rm(max_consecutive_losses=3)
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(0.5)  # 盈利打断连亏
    assert rm.snapshot()["consecutive_losses"] == 0
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(0.0)  # 盈亏平衡也不计入连续亏损
    assert rm.snapshot()["consecutive_losses"] == 0
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(-1.0)
    assert rm.snapshot()["halted"] is False
    rm.on_trade_closed(-1e-6)
    assert rm.snapshot()["consecutive_losses"] == 3
    assert rm.snapshot()["halted"] is True and rm.snapshot()["halt_code"] == "CONSECUTIVE_LOSSES"


def test_circuit_breaker_disabled_keeps_counting_but_never_halts():
    rm, _ = make_rm(circuit_breaker_enabled=False, max_consecutive_losses=2)
    for _ in range(5):
        rm.on_trade_closed(-1.0)
    snap = rm.snapshot()
    assert snap["consecutive_losses"] == 5
    assert snap["halted"] is False and snap["halt_code"] is None
    assert rm.check_order(order(qty=0.1), equity=10000.0, available=10000.0, mark_price=100.0) is None


@pytest.mark.parametrize("enabled,expected_halted", [(False, False), (True, True)])
def test_max_drawdown_halt_respects_circuit_breaker_switch(enabled, expected_halted):
    rm, _ = make_rm(circuit_breaker_enabled=enabled, max_drawdown_pct=12.0)
    snap = rm.update_equity(8800.0)
    assert snap["halted"] is expected_halted
    if expected_halted:
        assert snap["halt_code"] == "MAX_DRAWDOWN"
        expect_code(rm, order(qty=0.1), "RISK_HALTED", equity=8800.0, available=8800.0, mark_price=100.0)
    else:
        assert snap["halt_code"] is None
        assert rm.check_order(order(qty=0.1), equity=8800.0, available=8800.0, mark_price=100.0) is None


def test_max_drawdown_halt_is_not_overwritten_by_loss_halt():
    rm, _ = make_rm(max_consecutive_losses=2)
    rm.update_equity(8000.0)  # -20% → MAX_DRAWDOWN
    assert rm.snapshot()["halt_code"] == "MAX_DRAWDOWN"
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(-1.0)
    snap = rm.snapshot()
    assert snap["halted"] is True
    assert snap["halt_code"] == "MAX_DRAWDOWN"
    assert snap["consecutive_losses"] == 2


def test_reset_halt_without_equity_keeps_equity_state_and_clears_order_window():
    rm, clock = make_rm(max_consecutive_losses=2, max_orders_per_minute=1)
    rm.register_order(order())
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(-1.0)
    assert rm.snapshot()["halted"] is True
    rm.update_equity(9500.0)  # 会话内已有回撤状态（keep）
    rm.reset_halt()
    snap = rm.snapshot()
    assert snap["halted"] is False and snap["consecutive_losses"] == 0
    assert snap["orders_last_minute"] == 0
    assert snap["peak_equity"] == 10000.0 and snap["current_equity"] == 9500.0
    assert snap["drawdown_pct"] == pytest.approx(5.0)
    # 频率窗口已清空
    assert rm.check_order(order(qty=0.1), equity=9500.0, available=9500.0, mark_price=100.0) is None


def test_breaker_cooldown_auto_releases_and_resets_session_windows():
    records = []

    class Logger:
        def log(self, category, message, data=None, level="INFO"):
            records.append((category, message, data, level))

    clock = FakeClock(1000.0)
    rm = RiskManager(base_config(max_drawdown_pct=10.0, breaker_cooldown_seconds=10.0), clock=clock, logger=Logger())
    rm.start(10000.0)
    rm.register_order(order())
    rm.update_equity(8000.0)
    assert rm.snapshot()["halted"] is True

    clock.advance(9.0)
    snap = rm.snapshot()
    assert snap["halted"] is True and snap["breaker_cooldown_remaining_seconds"] == pytest.approx(1.0)

    clock.advance(1.0)
    # 冷却到期但权益尚未恢复：继续保持熔断。
    rm.update_equity(7900.0)
    assert rm.snapshot()["halted"] is True
    # 权益高于熔断触发时权益（8000）后，下一次检查自动解除。
    rm.update_equity(8100.0)
    snap = rm.snapshot()
    assert snap["halted"] is False and snap["halt_code"] is None
    assert snap["peak_equity"] == 8100.0 and snap["current_equity"] == 8100.0
    assert snap["drawdown_pct"] == 0.0 and snap["max_drawdown_seen_pct"] == 0.0
    assert snap["consecutive_losses"] == 0 and snap["orders_last_minute"] == 0
    assert any("自动解除" in message for _, message, _, _ in records)


def test_breaker_cooldown_applies_to_consecutive_loss_halt():
    rm, clock = make_rm(max_consecutive_losses=1, breaker_cooldown_seconds=5.0)
    rm.on_trade_closed(-1.0)
    assert rm.snapshot()["halt_code"] == "CONSECUTIVE_LOSSES"
    clock.advance(5.0)
    rm.update_equity(10001.0)
    # 权益恢复触发惰性冷却解除；随后新开仓放行。
    assert rm.check_order(order(qty=0.1), equity=10000.0, available=10000.0, mark_price=100.0) is None
    snap = rm.snapshot()
    assert snap["halted"] is False and snap["consecutive_losses"] == 0


def test_zero_breaker_cooldown_requires_manual_reset():
    rm, clock = make_rm(max_drawdown_pct=10.0, breaker_cooldown_seconds=0.0)
    rm.update_equity(8000.0)
    clock.advance(3600.0)
    assert rm.snapshot()["halted"] is True
    rm.reset_halt(8000.0)
    snap = rm.snapshot()
    assert snap["halted"] is False and snap["peak_equity"] == 8000.0


# --------------------------------------------------------------------- 规则顺序
def test_rule_order_halted_first_then_notional_then_rate_then_deviation_then_margin():
    clock = FakeClock(1000.0)
    # halted 优先于其它一切
    rm, _ = make_rm(clock, max_order_notional=100.0, max_orders_per_minute=1, max_price_deviation_pct=1.0)
    rm.update_equity(5000.0)  # 50% drawdown → halted
    expect_code(rm, order(qty=1e9, order_type="limit", price=999.0), "RISK_HALTED", equity=0.0, available=0.0, mark_price=100.0)

    # 单笔名义 > 频率 > 偏离 > 保证金
    rm2, _ = make_rm(clock, max_order_notional=200.0, max_price_deviation_pct=1.0, max_orders_per_minute=1)
    rm2.register_order(order())
    # qty 10 * limit 150 = 1500 > 200，同时超频、偏离 50%、保证金不足 → 名义最先
    expect_code(rm2, order(qty=10, order_type="limit", price=150.0), "RISK_ORDER_NOTIONAL", equity=1.0, available=0.0, mark_price=100.0)
    # qty 1.9 * 101.2 = 192.28 <= 200 通过名义；但已超频 → 频率先于偏离/保证金
    expect_code(rm2, order(qty=1.9, order_type="limit", price=101.2), "RISK_RATE_LIMIT", equity=1.0, available=0.0, mark_price=100.0)
    # 清空频率窗口 → 偏离先于保证金
    rm2.start(10000.0)  # start 清空订单窗口
    assert rm2.snapshot()["orders_last_minute"] == 0
    # 另一个 manager 单独验证偏离优先于保证金
    rm3, _ = make_rm(clock, max_order_notional=10000.0, max_price_deviation_pct=1.0, max_orders_per_minute=100)
    expect_code(rm3, order(qty=20, order_type="limit", price=110.0), "RISK_PRICE_DEVIATION", equity=1.0, available=0.0, mark_price=100.0)
    # 偏离通过后 → 保证金
    expect_code(rm3, order(qty=20, order_type="limit", price=100.5), "RISK_INSUFFICIENT_MARGIN", equity=1.0, available=0.0, mark_price=100.0)
    # 保证金通过但低于 min notional → min 在保证金之前（规则顺序 3 → 7）
    rm4, _ = make_rm(clock, min_order_notional=50.0, max_order_notional=10000.0, max_orders_per_minute=100)
    expect_code(rm4, order(qty=0.1), "RISK_MIN_NOTIONAL", equity=1.0, available=0.0, mark_price=100.0)


def test_position_notional_checked_before_rate_limit():
    clock = FakeClock(1000.0)
    rm, _ = make_rm(clock, max_position_notional=60000.0, max_order_notional=1e9, max_orders_per_minute=1)
    rm.register_order(order())
    expect_code(rm, order(qty=700), "RISK_POSITION_NOTIONAL", equity=1e9, available=1e9, mark_price=100.0, position_qty=0.0)
    expect_code(rm, order(qty=1), "RISK_RATE_LIMIT", equity=1e9, available=1e9, mark_price=100.0, position_qty=0.0)


# --------------------------------------------------------------------- 止盈止损
def test_stop_loss_long_and_short_boundaries():
    rm, _ = make_rm(stop_loss_enabled=True, stop_loss_pct=1.2)
    long_pos = {"side": "long", "entry_price": 100.0}
    short_pos = {"side": "short", "entry_price": 100.0}
    assert rm.check_stop_loss(long_pos, 98.81) is False
    assert rm.check_stop_loss(long_pos, 98.8) is True
    assert rm.check_stop_loss(long_pos, 98.79) is True
    assert rm.check_stop_loss(long_pos, 100.0) is False
    assert rm.check_stop_loss(short_pos, 101.19) is False
    assert rm.check_stop_loss(short_pos, 101.2) is True
    assert rm.check_stop_loss(short_pos, 101.21) is True
    assert rm.check_stop_loss(short_pos, 100.0) is False
    # 无效输入不触发
    assert rm.check_stop_loss({"side": "flat", "entry_price": 100.0}, 1.0) is False
    assert rm.check_stop_loss({"side": "long", "entry_price": 0}, 1.0) is False
    assert rm.check_stop_loss(long_pos, 0) is False
    assert rm.check_stop_loss("not-a-position", 1.0) is False


def test_stop_loss_disabled_returns_false():
    rm, _ = make_rm(stop_loss_enabled=False, stop_loss_pct=1.2)
    assert rm.check_stop_loss({"side": "long", "entry_price": 100.0}, 1.0) is False
    assert rm.check_stop_loss({"side": "short", "entry_price": 100.0}, 1e9) is False
    assert rm.snapshot()["stop_loss_enabled"] is False


def test_take_profit_disabled_by_default_and_enabled_symmetry():
    rm, _ = make_rm(take_profit_enabled=False, take_profit_pct=2.4)
    assert rm.check_take_profit({"side": "long", "entry_price": 100.0}, 1e9) is False
    assert rm.snapshot()["take_profit_enabled"] is False
    rm2, _ = make_rm(take_profit_enabled=True, take_profit_pct=2.4, stop_loss_enabled=False)
    long_pos = {"side": "long", "entry_price": 100.0}
    short_pos = {"side": "short", "entry_price": 100.0}
    assert rm2.check_take_profit(long_pos, 102.39) is False
    assert rm2.check_take_profit(long_pos, 102.4) is True
    assert rm2.check_take_profit(long_pos, 102.41) is True
    assert rm2.check_take_profit(short_pos, 97.61) is False
    assert rm2.check_take_profit(short_pos, 97.6) is True
    assert rm2.check_take_profit(short_pos, 97.59) is True
    assert rm2.check_take_profit(short_pos, 100.0) is False
    # 止损关闭时止盈仍独立工作
    assert rm2.check_stop_loss(long_pos, 1.0) is False
    assert rm2.snapshot()["take_profit_enabled"] is True


def test_stop_loss_take_profit_zero_pct_and_negative_pct():
    rm, _ = make_rm(stop_loss_enabled=True, stop_loss_pct=0.0)
    # 0% 止损：多仓 mark <= entry 触发；空仓 mark >= entry 触发
    assert rm.check_stop_loss({"side": "long", "entry_price": 100.0}, 100.0) is True
    assert rm.check_stop_loss({"side": "long", "entry_price": 100.0}, 100.01) is False
    assert rm.check_stop_loss({"side": "short", "entry_price": 100.0}, 100.0) is True
    rm2, _ = make_rm(stop_loss_enabled=True, stop_loss_pct=-1.0)
    assert rm2.check_stop_loss({"side": "long", "entry_price": 100.0}, 1.0) is False


# --------------------------------------------------------------------- 兼容 / 日志
def test_logger_receives_events_and_failures_do_not_break_risk():
    records = []

    class Logger:
        def log(self, category, message, data=None, level="INFO"):
            records.append((category, message, data, level))

    clock = FakeClock(1.0)
    rm = RiskManager(base_config(max_orders_per_minute=1, max_consecutive_losses=2), logger=Logger(), clock=clock)
    rm.start(10000.0)
    rm.register_order({"qty": 1, "reduce_only": False})
    with pytest.raises(RiskError):
        rm.check_order(order(qty=0.1), equity=10000.0, available=10000.0, mark_price=100.0)
    rm.on_trade_closed(-1.0)
    rm.on_trade_closed(-1.0)
    assert any(cat == "risk" for cat, *_ in records)
    assert all(data is not None for _, _, data, _ in records)

    # 无 log 方法 / 抛异常的 logger 都不应影响风控
    class BadLogger:
        def log(self, *a, **k):
            raise RuntimeError("logger down")

    rm2 = RiskManager(base_config(), logger=BadLogger(), clock=clock)
    rm2.start(1000.0)
    rm2.update_equity(1.0)
    assert rm2.snapshot()["halted"] is True
    rm3 = RiskManager(base_config(), logger=object(), clock=clock)
    rm3.start(1000.0)
    assert rm3.check_order(order(qty=0.1), equity=1000.0, available=1000.0, mark_price=100.0) is None


def test_request_object_attribute_access_and_open_orders_param():
    rm, _ = make_rm()

    class Req:
        symbol = "BTC-USDT-SWAP"
        side = "buy"
        order_type = "market"
        qty = 0.1
        price = None
        reduce_only = False

    assert rm.check_order(Req(), equity=10000.0, available=10000.0, mark_price=100.0, open_orders=[{"qty": 1}]) is None
    # open_orders 不影响当前规则（不冻结保证金）；不传也可以
    assert rm.check_order(order(qty=0.1), equity=10000.0, available=10000.0, mark_price=100.0, open_orders=None) is None


def test_config_wrapped_in_risk_key_and_partial_config_defaults():
    rm = RiskManager({"risk": base_config(max_consecutive_losses=1)}, clock=FakeClock())
    rm.start(1000.0)
    rm.on_trade_closed(-1.0)
    assert rm.snapshot()["halt_code"] == "CONSECUTIVE_LOSSES"
    # 部分配置使用默认值
    rm2 = RiskManager({"max_order_notional": 123.0}, clock=FakeClock())
    rm2.start(1000.0)
    snap = rm2.snapshot()
    assert snap["limits"]["max_order_notional"] == 123.0
    assert snap["limits"]["max_position_notional"] == 60000.0
    assert snap["stop_loss_enabled"] is True
    assert snap["take_profit_enabled"] is False


def test_snapshot_is_isolated_copy():
    rm, _ = make_rm()
    snap = rm.snapshot()
    snap["limits"]["max_order_notional"] = -1
    snap["halted"] = True
    fresh = rm.snapshot()
    assert fresh["limits"]["max_order_notional"] == 30000.0
    assert fresh["halted"] is False


def test_check_order_success_has_no_side_effects_and_register_then_snapshot():
    clock = FakeClock(100.0)
    rm, _ = make_rm(clock, max_orders_per_minute=100)
    rm.check_order(order(qty=1), equity=1e6, available=1e6, mark_price=100.0)
    assert rm.snapshot()["orders_last_minute"] == 0
    rm.register_order(order(qty=1, reduce_only=False))
    assert rm.snapshot()["orders_last_minute"] == 1
    # 时间前进 60.0 秒后窗口移除（边界：now - ts < 60 才算）
    clock.advance(60.0)
    assert rm.snapshot()["orders_last_minute"] == 0


# --------------------------------------------------------------------- v5.2 每秒下单限速 / OKX 极限 / 热更新 / schema
def test_per_second_rate_limit_sliding_window():
    rm, clock = make_rm(max_orders_per_second=2, max_orders_per_minute=100)
    req = order(qty=1)
    for _ in range(2):
        rm.check_order(req, equity=1e6, available=1e6, mark_price=100.0)
        rm.register_order(req)
    snap = rm.snapshot()
    assert snap["orders_last_second"] == 2
    assert snap["limits"]["max_orders_per_second"] == 2.0
    err = expect_code(rm, req, "RISK_RATE_LIMIT", equity=1e6, available=1e6)
    assert err.details["scope"] == "second"
    assert err.details["limit"] == 2 and err.details["orders_last_second"] == 2
    assert err.details["window_seconds"] == 1.0
    assert err.details["okx_single_order_limit_per_second"] == 30.0
    assert "1 秒" in err.message and "OKX" in err.message
    # 1 秒滑窗到期后恢复；但 60 秒窗口仍计数
    clock.advance(1.01)
    assert rm.snapshot()["orders_last_second"] == 0
    assert rm.snapshot()["orders_last_minute"] == 2
    rm.check_order(req, equity=1e6, available=1e6, mark_price=100.0)
    rm.register_order(req)
    assert rm.snapshot()["orders_last_second"] == 1
    assert rm.snapshot()["orders_last_minute"] == 3


def test_default_per_second_limit_from_okx_and_apply_config_preserves_state():
    from tradingflow.risk import DEFAULT_RISK_CONFIG, OKX_ORDER_LIMITS

    assert OKX_ORDER_LIMITS["single_order_per_2s"] == 60
    assert OKX_ORDER_LIMITS["single_order_per_second"] == 30.0
    assert OKX_ORDER_LIMITS["recommended_per_second"] == 24
    assert DEFAULT_RISK_CONFIG["max_orders_per_second"] == 24
    rm, clock = make_rm(max_orders_per_minute=1000)
    req = order(qty=1)
    for _ in range(24):
        rm.check_order(req, equity=1e6, available=1e6, mark_price=100.0)
        rm.register_order(req)
    err = expect_code(rm, req, "RISK_RATE_LIMIT", equity=1e6, available=1e6)
    assert err.details["scope"] == "second" and err.details["limit"] == 24 and err.details["orders_last_second"] == 24
    # 达到旧回撤阈值 → 熔断；热更新参数保留熔断状态，不清空订单窗口
    rm.update_equity(8000.0)
    assert rm.snapshot()["halted"] is True
    snap = rm.apply_config(base_config(max_orders_per_second=3, max_orders_per_minute=1000, max_drawdown_pct=25.0, stop_loss_pct=1.8))
    assert rm.max_orders_per_second == 3 and rm.max_orders_per_minute == 1000
    assert rm.max_drawdown_pct == 25.0 and rm.stop_loss_pct == 1.8
    assert snap["limits"]["max_orders_per_second"] == 3.0
    assert snap["halted"] is True and snap["halt_code"] == "MAX_DRAWDOWN"  # 会话状态保留
    assert rm.snapshot()["orders_last_minute"] == 24
    rm.reset_halt(8000.0)
    for _ in range(3):
        rm.check_order(req, equity=8000.0, available=8000.0, mark_price=100.0)
        rm.register_order(req)
    err2 = expect_code(rm, req, "RISK_RATE_LIMIT", equity=8000.0, available=8000.0)
    assert err2.details["scope"] == "second" and err2.details["limit"] == 3


def test_risk_schema_validation_and_merge():
    from tradingflow.risk import merge_risk_settings, validate_risk_params

    ok, errs = validate_risk_params({
        "max_orders_per_second": 30,
        "max_orders_per_minute": 3600,
        "max_drawdown_pct": 15.5,
        "stop_loss_enabled": False,
        "max_consecutive_losses": 5,
        "breaker_cooldown_seconds": 0,
    })
    assert not errs and ok["max_orders_per_second"] == 30 and ok["max_orders_per_minute"] == 3600
    assert ok["max_drawdown_pct"] == 15.5 and ok["stop_loss_enabled"] is False
    bad, errs2 = validate_risk_params({
        "max_orders_per_second": 31,
        "max_orders_per_minute": 0,
        "stop_loss_pct": "x",
        "stop_loss_enabled": "yes",
        "unknown_key": 1,
        "locked": True,
    })
    assert not bad and len(errs2) >= 6
    _, errs3 = validate_risk_params({"max_orders_per_minute": 1.5})
    assert any("整数" in e for e in errs3)
    _, errs4 = validate_risk_params({"max_orders_per_second": True})
    assert errs4
    merged = merge_risk_settings({"locked": True, "max_orders_per_second": 8, "max_drawdown_pct": 20})
    assert merged["locked"] is True
    assert merged["max_orders_per_second"] == 8 and merged["max_drawdown_pct"] == 20
    assert merged["max_order_notional"] == 30000.0 and "stop_loss_enabled" in merged
