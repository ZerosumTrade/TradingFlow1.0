"""v5.2 第 9 轮：每次下单仓位 / 最大可用仓位百分比 / 自动交易市价·限价 单测。"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from tradingflow.risk import RiskError, RiskManager  # noqa: E402
from tradingflow.risk import schema as rs  # noqa: E402
import test_hedge_engine as th  # noqa: E402


def _risk(**over):
    cfg = {
        "max_order_notional": 30000.0,
        "max_position_notional": 60000.0,
        "min_order_notional": 5.0,
        "max_price_deviation_pct": 50.0,
        "max_orders_per_minute": 1000,
        "max_orders_per_second": 30,
        "max_drawdown_pct": 99.0,
        "circuit_breaker_enabled": False,
        "stop_loss_enabled": False,
        "take_profit_enabled": False,
        "max_consecutive_losses": 99,
        "max_available_position_pct": 100.0,
    }
    cfg.update(over)
    return cfg


def _common(**over):
    d = dict(mark=100.0, contract_size=1.0, lot_step=0.01, min_lots=0.01, max_lots=1000.0,
             leverage=5.0, available=100000.0, equity=100000.0)
    d.update(over)
    return d


# ---------------------------------------------------------------- 1) 公式与四种仓位模式
def test_compute_auto_order_lots_four_modes_and_legacy_fallback():
    cfg = _risk(order_size_mode="lots", order_size_lots=1.0, order_size_notional=250.0,
                order_size_available_pct=10.0, order_size_equity_pct=5.0)
    assert rs.compute_auto_order_lots(cfg, **_common())["lots"] == pytest.approx(1.0)
    c = dict(cfg, order_size_mode="notional")
    assert rs.compute_auto_order_lots(c, **_common())["lots"] == pytest.approx(2.5)
    # 可用 10% × 5x = 50,000 名义 → 500 手；单笔最大名义 30,000 截到 300 手
    c = dict(cfg, order_size_mode="available_pct")
    r = rs.compute_auto_order_lots(c, **_common())
    assert r["raw_lots"] == pytest.approx(499.0) and r["lots"] == pytest.approx(300.0)
    assert r["limits"]["max_order_notional"] == pytest.approx(300.0)
    # 权益 5% × 5x = 25,000 名义 → 249.5 手（0.998 手续费缓冲）
    c = dict(cfg, order_size_mode="equity_pct")
    assert rs.compute_auto_order_lots(c, **_common())["lots"] == pytest.approx(249.5)
    # 旧配置无 order_size_lots → 回退 live.strategy.signal_order_lots
    c = _risk(order_size_mode="lots")
    r = rs.compute_auto_order_lots(c, **_common(fallback_lots=0.37))
    assert r["lots"] == pytest.approx(0.37)
    # 最小手数不足 → ok=False
    c = dict(cfg, order_size_mode="notional", order_size_notional=1.0)
    r = rs.compute_auto_order_lots(c, **_common(min_lots=1.0))
    assert r["ok"] is False and r["lots"] < 1.0


def test_compute_auto_order_lots_max_available_pct_and_max_position():
    # 最大可用仓位 5%：本单名义 ≤ 100000×5×5% = 25,000 → 250 手
    cfg = _risk(order_size_mode="lots", order_size_lots=1000.0, max_available_position_pct=5.0)
    r = rs.compute_auto_order_lots(cfg, **_common())
    assert r["lots"] == pytest.approx(250.0)
    assert r["limits"]["max_available_position_pct"] == pytest.approx(250.0)
    # 最大可用仓位百分比按「本单」计：已有 10 手不缩减本单上限
    r2 = rs.compute_auto_order_lots(cfg, **_common(existing_qty=10.0))
    assert r2["lots"] == pytest.approx(250.0)
    # 最大持仓名义（已有 + 本单）仍是总仓位上限
    cfg = _risk(order_size_mode="lots", order_size_lots=10.0, max_position_notional=1500.0, max_available_position_pct=100.0)
    r3 = rs.compute_auto_order_lots(cfg, **_common(existing_qty=10.0))
    assert r3["lots"] == pytest.approx(5.0)


def test_schema_enum_validation_defaults_and_describe():
    assert len(rs.RISK_PARAM_SPECS) == 22
    keys = [s["key"] for s in rs.RISK_PARAM_SPECS]
    for k in ("order_size_mode", "order_size_lots", "order_size_notional", "order_size_available_pct",
              "order_size_equity_pct", "max_available_position_pct", "auto_order_type", "auto_limit_offset_pct"):
        assert k in keys
    merged = rs.merge_risk_settings({})
    assert merged["order_size_mode"] == "lots" and merged["order_size_lots"] == 1.0
    assert merged["max_available_position_pct"] == 100.0 and merged["auto_order_type"] == "market"
    assert merged["auto_limit_offset_pct"] == 0.05
    norm, errs = rs.validate_risk_params({"order_size_mode": "available_pct", "auto_order_type": "limit"})
    assert not errs and norm == {"order_size_mode": "available_pct", "auto_order_type": "limit"}
    _norm, errs = rs.validate_risk_params({"order_size_mode": "bogus"})
    assert errs and "每次下单仓位模式" in errs[0]
    _norm, errs = rs.validate_risk_params({"auto_order_type": "post_only"})
    assert errs and "自动交易订单类型" in errs[0]
    _norm, errs = rs.validate_risk_params({"max_available_position_pct": 0.0})
    assert errs and "最大可用仓位百分比" in errs[0]
    text = rs.describe_order_sizing({"order_size_mode": "available_pct", "order_size_available_pct": 12.5,
                                     "auto_order_type": "limit", "auto_limit_offset_pct": 0.05,
                                     "max_available_position_pct": 50})
    assert "可用保证金 12.5%/次" in text and "限价（滑点保护 0.05%）" in text and "最大可用仓位 50%" in text


# ---------------------------------------------------------------- 2) RiskManager 强制校验
def test_risk_max_available_position_pct_rejects_with_new_code_and_allows_reduce_only():
    risk = RiskManager(_risk(max_available_position_pct=10.0, max_order_notional=100000.0, max_position_notional=100000.0), leverage=5.0)
    req = {"symbol": "BTC-USDT-SWAP", "side": "buy", "order_type": "market", "qty": 500.0, "price": None,
           "reduce_only": False, "leverage": 5.0}
    # 500×100=50,000 = 10% × 100000 × 5 → 恰好放行
    assert risk.check_order(req, equity=100000.0, available=100000.0, mark_price=100.0) is None
    bad = dict(req, qty=501.0)
    with pytest.raises(RiskError) as ei:
        risk.check_order(bad, equity=100000.0, available=100000.0, mark_price=100.0)
    e = ei.value
    assert e.code == "RISK_POSITION_PCT" and e.details["limit"] == 10.0 and e.details["cap_notional"] == pytest.approx(50000.0)
    assert "RISK_POSITION_PCT" in __import__("tradingflow.risk.manager", fromlist=["RISK_ERROR_CODES"]).RISK_ERROR_CODES
    # 限价单按限价校验（110×480=52,800 > 50,000）
    lim = {"symbol": "BTC-USDT-SWAP", "side": "buy", "order_type": "limit", "qty": 480.0, "price": 110.0,
           "reduce_only": False, "leverage": 5.0}
    with pytest.raises(RiskError) as ei2:
        risk.check_order(lim, equity=100000.0, available=100000.0, mark_price=100.0)
    assert ei2.value.code == "RISK_POSITION_PCT"
    # 市价单在偏离内仍按标记价：480×100=48,000 放行
    ok_mkt = dict(lim, order_type="market", price=None)
    assert risk.check_order(ok_mkt, equity=100000.0, available=100000.0, mark_price=100.0) is None
    # reduce_only 平仓豁免
    close = dict(bad, reduce_only=True)
    assert risk.check_order(close, equity=100000.0, available=100000.0, mark_price=100.0) is None
    # 热更新：降到 5% → 300 手(30,000) 被拒，错误为 RISK_POSITION_PCT；snapshot.limits 同步
    risk.apply_config(_risk(max_available_position_pct=5.0, max_order_notional=100000.0, max_position_notional=100000.0))
    assert risk.snapshot()["limits"]["max_available_position_pct"] == 5.0
    with pytest.raises(RiskError) as ei3:
        risk.check_order(dict(req, qty=300.0), equity=100000.0, available=100000.0, mark_price=100.0)
    assert ei3.value.code == "RISK_POSITION_PCT"


def test_risk_margin_error_keeps_priority_and_pct_default_100_is_compatible():
    # 杠杆 1x、可用 100：本单 200 → 保证金不足仍先报 RISK_INSUFFICIENT_MARGIN（旧行为/旧错误码不变）
    risk = RiskManager(_risk(max_available_position_pct=100.0, max_order_notional=100000.0, max_position_notional=100000.0), leverage=1.0)
    req = {"symbol": "BTC-USDT-SWAP", "side": "buy", "order_type": "market", "qty": 200.0, "price": None,
           "reduce_only": False, "leverage": 1.0}
    with pytest.raises(RiskError) as ei:
        risk.check_order(req, equity=100.0, available=100.0, mark_price=1.0)
    assert ei.value.code == "RISK_INSUFFICIENT_MARGIN"


# ---------------------------------------------------------------- 3) LiveEngine 自动交易：4 模式 + 限价/市价
def test_auto_engine_uses_risk_sizing_modes_and_max_pct():
    ad = th.FakeHedgeAdapter()
    eng = th.make_engine(ad, auto=True, risk_overrides={
        "order_size_mode": "lots", "order_size_lots": 0.5, "max_available_position_pct": 100.0,
    })
    eng._execute_signal(th.SYM, th.rec({"long_entry": True}), {})
    req = ad.requests[-1]
    assert req["side"] == "buy" and req["qty"] == pytest.approx(0.5) and req["order_type"] == "market" and req["price"] is None

    ad2 = th.FakeHedgeAdapter()
    eng2 = th.make_engine(ad2, auto=True, risk_overrides={"order_size_mode": "notional", "order_size_notional": 250.0})
    eng2._execute_signal(th.SYM, th.rec({"long_entry": True}), {})
    assert ad2.requests[-1]["qty"] == pytest.approx(2.5)

    # 最大可用仓位 1%：可用 90000×5×1%=4500 名义 → 45 手（即使固定手数 100）
    ad3 = th.FakeHedgeAdapter()
    eng3 = th.make_engine(ad3, auto=True, risk_overrides={
        "order_size_mode": "lots", "order_size_lots": 100.0, "max_available_position_pct": 1.0,
    })
    eng3._execute_signal(th.SYM, th.rec({"long_entry": True}), {})
    assert ad3.requests[-1]["qty"] == pytest.approx(45.0)


def test_auto_engine_market_and_limit_order_modes_with_slippage_protection():
    # 市价：price=None
    ad = th.FakeHedgeAdapter()
    eng = th.make_engine(ad, auto=True, risk_overrides={"auto_order_type": "market", "max_price_deviation_pct": 50.0})
    eng._execute_signal(th.SYM, th.rec({"long_entry": True}), {})
    assert ad.requests[-1]["order_type"] == "market" and ad.requests[-1]["price"] is None
    eng._execute_signal(th.SYM, th.rec({"long_exit": True}), {})
    assert ad.requests[-1]["order_type"] == "market" and ad.requests[-1]["reduce_only"] is True

    # 限价：开多=mark×(1+0.2%)，开空=mark×(1−0.2%)；平仓仍市价
    for side, flags, want_price, want_side in (
        ("long", {"long_entry": True}, 100.2, "buy"),
        ("short", {"short_entry": True}, 99.8, "sell"),
    ):
        a = th.FakeHedgeAdapter()
        e = th.make_engine(a, auto=True, risk_overrides={
            "auto_order_type": "limit", "auto_limit_offset_pct": 0.2, "max_price_deviation_pct": 50.0,
        })
        e._execute_signal(th.SYM, th.rec(flags), {})
        r = a.requests[-1]
        assert r["order_type"] == "limit" and r["price"] == pytest.approx(want_price) and r["side"] == want_side
        e._execute_signal(th.SYM, th.rec({"long_exit": True} if side == "long" else {"short_exit": True}), {})
        c = a.requests[-1]
        assert c["reduce_only"] is True and c["order_type"] == "market" and c["price"] is None


def test_auto_hedge_max_position_room_and_gross_risk_still_apply():
    # 最大持仓名义 150：先开多 1 手(100)；再开空只能 0.5 手(50) → 总 150
    ad = th.FakeHedgeAdapter()
    eng = th.make_engine(ad, auto=True, risk_overrides={
        "order_size_mode": "lots", "order_size_lots": 1.0, "max_position_notional": 150.0,
        "max_available_position_pct": 100.0,
    })
    eng._execute_signal(th.SYM, th.rec({"long_entry": True}), {})
    assert ad.requests[-1]["qty"] == pytest.approx(1.0)
    eng._execute_signal(th.SYM, th.rec({"short_entry": True}), {})
    assert ad.requests[-1]["side"] == "sell" and ad.requests[-1]["qty"] == pytest.approx(0.5)
    assert sorted(p["side"] for p in ad.positions) == ["long", "short"]
