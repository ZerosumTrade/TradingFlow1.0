"""OKX 双向持仓（long_short_mode）下 LiveEngine 的行为测试（离线、无真实线程）。

使用内存 FakeHedgeAdapter / FakeNetAdapter 直接构造 LiveEngine（``_started=True``、手动设置
armed/auto/account/tickers），验证：
* manual_order：按 side 选腿、多空并存、同向加仓、平多/平空只动对应腿、gross position_qty、hedge posSide；
* net 模式保持旧单仓行为（open 不传 position_side、反向开被适配器拒、gross 不适用）；
* 策略 `_execute_signal`：hedge 两腿独立、已有同侧跳过、allow_reversal 语义、conflict 跳过；
* 保护平仓：按传入 side 精确选择同侧最新行、另一腿保留、两腿止损互不阻塞；
* hedge 下单请求逻辑字段（reduce_only / position_side）与 reduce-only 不触发风控 full check 的既有语义。
"""
from __future__ import annotations

import copy
import time

import pytest

from tradingflow.adapters.base import ExchangeError
from tradingflow.live.engine import LiveEngine
from tradingflow.live.errors import LiveError

SYM = "BTC-USDT-SWAP"
NOW = 1_790_000_000_000


def _meta():
    return {
        "symbol": SYM, "display": "BTC/USDT", "base": "BTC", "quote": "USDT", "name": "BTC 永续",
        "inst_type": "SWAP", "contract_size": 1.0, "contract_ccy": "BTC", "price_precision": 2,
        "tick_size": 0.01, "lot_step": 0.01, "min_lots": 0.01, "max_lots": 1000.0,
        "reference_price": 100.0, "volatility": 0.002, "base_volume": 1000.0, "tradable": True,
        "leverage": 5.0, "color": "#F0B969", "simulated": False,
    }


def _risk_cfg(**overrides):
    cfg = {
        "max_order_notional": 1_000_000.0,
        "max_position_notional": 1_000_000.0,
        "max_drawdown_pct": 90.0,
        "stop_loss_enabled": False,
        "stop_loss_pct": 2.0,
        "take_profit_enabled": False,
        "take_profit_pct": 3.0,
        "circuit_breaker_enabled": True,
        "max_consecutive_losses": 99,
        "max_orders_per_minute": 1000,
        "max_price_deviation_pct": 50.0,
        "min_order_notional": 5.0,
        "breaker_cooldown_seconds": 300,
        "leverage": 5.0,
    }
    cfg.update(overrides)
    return cfg


def _live_cfg(allow_reversal=True):
    return {
        "paper": {"initial_balance": 100000.0, "leverage": 5.0, "taker_fee_rate": 0.0005, "maker_fee_rate": 0.0002, "time_scale": 1.0},
        "strategy": {"auto_trading_default": False, "poll_interval_ms": 500, "signal_order_lots": 1.0, "log_factors_every_bar": False, "allow_reversal": allow_reversal},
    }


# ---------------------------------------------------------------------------
# 内存模拟适配器（OKX hedge / net）：只实现 LiveEngine 用到的方法
# ---------------------------------------------------------------------------
class _BaseFakeAdapter:
    adapter_id = "okx"
    display_name = "OKX 双向持仓 Fake"
    environment = "demo"
    is_simulated = False
    is_real_money = False
    supports_websocket = False

    def __init__(self, price=100.0, pos_mode="long_short"):
        self.price = float(price)
        self.pos_mode = pos_mode
        self.account_pos_mode = "long_short_mode" if pos_mode == "long_short" else "net_mode"
        self.positions = []
        self.requests = []   # 所有到达适配器的下单请求（含被拒）
        self.orders = []     # 成功返回的订单
        self.open_orders = []
        self.recent_orders = []
        self._seq = 0
        self.balance = 100000.0
        self.equity = 100000.0
        self.available = 90000.0
        self.tickers = {SYM: {"symbol": SYM, "price": self.price, "bid": self.price, "ask": self.price, "change_pct_24h": 0.0, "high_24h": self.price, "low_24h": self.price, "volume_24h": 1000.0, "ts": NOW, "simulated": False}}

    # ---- 生命周期 / 账户
    def is_connected(self):
        return True

    def connect(self):
        return None

    def disconnect(self):
        return None

    def server_time_ms(self):
        return NOW

    def register_symbols(self, rows):
        return {"added": [], "updated": [], "count": 1}

    def get_tickers(self, symbols=None):
        return {SYM: dict(self.tickers[SYM])}

    def get_ticker(self, symbol):
        return dict(self.tickers[symbol])

    def get_klines(self, symbol, timeframe, limit=300):
        return []

    def get_orderbook(self, symbol, depth=10):
        return {"symbol": symbol, "asks": [], "bids": [], "ts": NOW, "simulated": False}

    def get_recent_trades(self, symbol, limit=50):
        return []

    def get_balance(self):
        return {
            "balance": self.balance, "equity": self.equity, "available": self.available,
            "margin_used": 0.0, "unrealized_pnl": 0.0, "currency": "USDT", "leverage": 5.0, "simulated": False,
        }

    def get_positions(self):
        return [dict(p) for p in self.positions]

    def get_open_orders(self, symbol=None):
        return []

    def get_recent_orders(self, limit=50, symbol=None):
        return []

    def get_order(self, order_id, symbol=None):
        raise ExchangeError("not found", code="ORDER_NOT_FOUND")

    def cancel_order(self, order_id, symbol=None):
        raise ExchangeError("not found", code="ORDER_NOT_FOUND")

    # ---- 内部
    def _row(self, side):
        for p in self.positions:
            if p["symbol"] == SYM and p["side"] == side:
                return p
        return None

    def _mk_row(self, side, qty, price):
        return {
            "symbol": SYM, "side": side, "qty": round(qty, 10), "lots": round(qty, 10),
            "entry_price": price, "mark_price": price, "unrealized_pnl": 0.0, "unrealized_pnl_pct": 0.0,
            "leverage": 5.0, "margin": price * qty / 5.0, "opened_at": NOW, "liquidation_price": None,
            "simulated": False, "contract_size": 1.0,
        }

    def _order(self, request, qty, price, pos_side):
        self._seq += 1
        return {
            "id": "ord_%d" % self._seq, "client_order_id": request.get("client_order_id"),
            "symbol": SYM, "side": request.get("side"), "order_type": request.get("order_type", "market"),
            "qty": round(qty, 10), "lots": round(qty, 10), "price": request.get("price"),
            "filled_qty": round(qty, 10), "avg_price": price, "fee": 0.0, "status": "filled",
            "reduce_only": bool(request.get("reduce_only")), "position_side": pos_side,
            "source": request.get("source", "manual"), "reason": request.get("reason", ""),
            "created_at": NOW, "updated_at": NOW, "simulated": False,
        }


class FakeHedgeAdapter(_BaseFakeAdapter):
    """模拟 OKX long_short_mode：同一 symbol 可同时有 long/short 两腿。"""

    def __init__(self, price=100.0):
        super().__init__(price=price, pos_mode="long_short")
        self.allow_opposite = True

    def place_order(self, request):
        req = dict(request)
        self.requests.append(req)
        symbol = str(req.get("symbol") or "")
        if symbol != SYM:
            raise ExchangeError("未知交易对: %s" % symbol, code="UNKNOWN_SYMBOL")
        side = str(req.get("side") or "").lower()
        qty = float(req.get("qty") or 0.0)
        if qty <= 0:
            raise ExchangeError("qty 必须为正", code="INVALID_QUANTITY")
        price = float(req.get("price") or self.tickers[SYM]["price"])
        reduce_only = bool(req.get("reduce_only"))
        pos_side = req.get("position_side")
        if reduce_only:
            # hedge 平仓：必须由 position_side 指明目标腿
            target = str(pos_side or "")
            row = self._row(target)
            if row is None:
                raise ExchangeError("当前没有可平持仓", code="NO_POSITION")
            qty = min(qty, float(row["qty"]))
            row["qty"] = round(float(row["qty"]) - qty, 10)
            row["lots"] = row["qty"]
            if row["qty"] <= 1e-9:
                self.positions.remove(row)
            order = self._order(req, qty, price, target)
        else:
            # hedge 开/加仓：position_side 决定多头/空头腿（缺省按 side 推断）
            target = str(pos_side or ("long" if side == "buy" else "short"))
            if target not in ("long", "short"):
                raise ExchangeError("position_side 非法", code="INVALID_ORDER")
            row = self._row(target)
            if row is None:
                self.positions.append(self._mk_row(target, qty, price))
            else:
                new_qty = round(float(row["qty"]) + qty, 10)
                row["entry_price"] = round((float(row["entry_price"]) * float(row["qty"]) + price * qty) / new_qty, 8)
                row["qty"] = new_qty
                row["lots"] = new_qty
                row["margin"] = row["entry_price"] * new_qty / 5.0
            order = self._order(req, qty, price, target)
        self.orders.append(order)
        self.recent_orders.insert(0, order)
        return dict(order)


class FakeNetAdapter(_BaseFakeAdapter):
    """模拟 OKX net_mode（或 Paper）：同一 symbol 只能一条净仓；反向开仓被拒。"""

    def __init__(self, price=100.0):
        super().__init__(price=price, pos_mode="net")

    def place_order(self, request):
        req = dict(request)
        self.requests.append(req)
        symbol = str(req.get("symbol") or "")
        if symbol != SYM:
            raise ExchangeError("未知交易对: %s" % symbol, code="UNKNOWN_SYMBOL")
        side = str(req.get("side") or "").lower()
        qty = float(req.get("qty") or 0.0)
        price = float(req.get("price") or self.tickers[SYM]["price"])
        reduce_only = bool(req.get("reduce_only"))
        row = self._row(None) if False else (self.positions[0] if self.positions else None)
        if reduce_only:
            target = str(req.get("position_side") or "")
            if row is None or (target and row["side"] != target):
                raise ExchangeError("当前没有可平持仓", code="NO_POSITION")
            qty = min(qty, float(row["qty"]))
            row["qty"] = round(float(row["qty"]) - qty, 10)
            row["lots"] = row["qty"]
            if row["qty"] <= 1e-9:
                self.positions.remove(row)
            order = self._order(req, qty, price, target or row["side"] if row is not None else target)
        else:
            want = "long" if side == "buy" else "short"
            if row is not None and row["side"] != want:
                raise ExchangeError("已有反向持仓，请先平仓", code="OPPOSITE_POSITION")
            if row is None:
                self.positions.append(self._mk_row(want, qty, price))
            else:
                new_qty = round(float(row["qty"]) + qty, 10)
                row["entry_price"] = round((float(row["entry_price"]) * float(row["qty"]) + price * qty) / new_qty, 8)
                row["qty"] = new_qty
                row["lots"] = new_qty
            order = self._order(req, qty, price, None)
        self.orders.append(order)
        self.recent_orders.insert(0, order)
        return dict(order)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def make_engine(adapter, *, risk_overrides=None, allow_reversal=True, auto=False):
    engine = LiveEngine(
        adapter=adapter,
        symbols=[_meta()],
        live_config=_live_cfg(allow_reversal=allow_reversal),
        risk_config=_risk_cfg(**(risk_overrides or {})),
        factor_engine=None,
        repository=None,
        logger=None,
        scheme_id="hedge_test",
        scheme={"id": "hedge_test", "name": "Hedge Test", "symbols": [SYM], "timeframe": "5m"},
    )
    engine._started = True
    engine._stop_event.clear()
    engine.armed = True
    engine.auto_trading = bool(auto)
    engine.account = adapter.get_balance()
    engine.tickers = {SYM: adapter.get_ticker(SYM)}
    engine.risk.start(100000.0)
    return engine


def spy_risk(engine):
    """记录每次 risk.check_order 的 request / position_qty 等参数。"""
    calls = []
    orig = engine.risk.check_order

    def wrapped(request, **kwargs):
        calls.append({
            "request": copy.deepcopy(request),
            "position_qty": kwargs.get("position_qty"),
            "mark_price": kwargs.get("mark_price"),
            "equity": kwargs.get("equity"),
            "available": kwargs.get("available"),
        })
        return orig(request, **kwargs)

    engine.risk.check_order = wrapped
    return calls


def rec(flags):
    f = {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False}
    f.update(flags)
    return {"symbol": SYM, "flags": f, "action": "HOLD", "time": NOW, "price": 100.0, "reasons": ["test"], "values": {}}


def sides(engine):
    return sorted(str(p.get("side")) for p in engine.snapshot()["positions"])


def qty_of(engine, side):
    for p in engine.snapshot()["positions"]:
        if p.get("side") == side:
            return float(p["qty"])
    return 0.0


def open_leg(engine, action, lots=1.0):
    return engine.manual_order({"symbol": SYM, "action": action, "order_type": "market", "lots": lots, "confirm": True})


# ===========================================================================
# 1. 手动交易：hedge 多空并存 / 按 side 平仓 / gross 风控 / posSide
# ===========================================================================
def test_hedge_manual_long_then_short_coexist_gross_risk_and_close_by_side():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad)
    assert eng._is_hedge_mode() is True
    calls = spy_risk(eng)

    # ---- open_long：position_side=long；首次开仓 gross=0
    r = open_leg(eng, "open_long", 1.0)
    o = r["order"]
    assert o["status"] == "filled" and o["side"] == "buy" and o["reduce_only"] is False and o["position_side"] == "long"
    assert ad.requests[-1]["position_side"] == "long" and ad.requests[-1]["reduce_only"] is False
    assert sides(eng) == ["long"] and qty_of(eng, "long") == pytest.approx(1.0)
    assert calls[-1]["position_qty"] == pytest.approx(0.0)

    # ---- open_short：已有 long 腿时仍可开空；gross position_qty=1.0；posSide=short
    r = open_leg(eng, "open_short", 1.0)
    o = r["order"]
    assert o["status"] == "filled" and o["side"] == "sell" and o["reduce_only"] is False and o["position_side"] == "short"
    assert ad.requests[-1]["position_side"] == "short"
    assert sides(eng) == ["long", "short"]
    assert qty_of(eng, "long") == pytest.approx(1.0) and qty_of(eng, "short") == pytest.approx(1.0)
    assert calls[-1]["position_qty"] == pytest.approx(1.0), "开空时风控 position_qty 必须含多腿 gross"

    # ---- 同向加仓 open_long 0.5：gross=2.0（多1+空1）；两腿数量正确
    r = open_leg(eng, "open_long", 0.5)
    assert r["order"]["position_side"] == "long" and r["order"]["reduce_only"] is False
    assert sides(eng) == ["long", "short"]
    assert qty_of(eng, "long") == pytest.approx(1.5) and qty_of(eng, "short") == pytest.approx(1.0)
    assert calls[-1]["position_qty"] == pytest.approx(2.0)

    # ---- close_long：只平多腿（全量 1.5），空腿保留
    r = open_leg(eng, "close_long", 99.0)  # close 忽略 lots
    o = r["order"]
    assert o["reduce_only"] is True and o["position_side"] == "long" and o["side"] == "sell"
    assert o["qty"] == pytest.approx(1.5) and o["filled_qty"] == pytest.approx(1.5)
    assert ad.requests[-1]["reduce_only"] is True and ad.requests[-1]["position_side"] == "long"
    assert sides(eng) == ["short"], "平多后空腿必须仍在"
    assert qty_of(eng, "short") == pytest.approx(1.0)
    assert len(ad.get_positions()) == 1 and ad.get_positions()[0]["side"] == "short"

    # ---- 再平多 → NO_POSITION（不得误平空腿）
    n_orders = len(ad.orders)
    with pytest.raises(LiveError) as ei:
        open_leg(eng, "close_long", 1.0)
    assert ei.value.code == "NO_POSITION" and ei.value.status == 400
    assert "当前没有可平的多头持仓" in ei.value.message
    assert len(ad.orders) == n_orders and sides(eng) == ["short"]

    # ---- close_short：只平空腿
    r = open_leg(eng, "close_short", 1.0)
    o = r["order"]
    assert o["reduce_only"] is True and o["position_side"] == "short" and o["side"] == "buy"
    assert o["qty"] == pytest.approx(1.0)
    assert sides(eng) == []
    assert ad.get_positions() == []
    # ---- 无空腿再平空 → NO_POSITION
    with pytest.raises(LiveError) as ei2:
        open_leg(eng, "close_short", 1.0)
    assert ei2.value.code == "NO_POSITION"


def test_hedge_manual_short_first_then_long_coexist():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad)
    calls = spy_risk(eng)
    # 先开空
    r = open_leg(eng, "open_short", 2.0)
    assert r["order"]["position_side"] == "short" and sides(eng) == ["short"]
    assert calls[-1]["position_qty"] == pytest.approx(0.0)
    # 再开多：与空腿并存，gross=2.0
    r = open_leg(eng, "open_long", 1.0)
    assert r["order"]["position_side"] == "long"
    assert sides(eng) == ["long", "short"]
    assert calls[-1]["position_qty"] == pytest.approx(2.0)
    # 先平空：多腿保留
    r = open_leg(eng, "close_short", 1.0)
    assert r["order"]["position_side"] == "short" and r["order"]["side"] == "buy"
    assert sides(eng) == ["long"] and qty_of(eng, "long") == pytest.approx(1.0)
    # 再平多
    r = open_leg(eng, "close_long", 1.0)
    assert sides(eng) == []


def test_hedge_gross_position_qty_causes_risk_rejection():
    ad = FakeHedgeAdapter()
    # 单笔 100 名义；max_position_notional=150：多腿 1 手已占 100，再开空 1 手 → 100+100=200 > 150 拒绝
    eng = make_engine(ad, risk_overrides={"max_position_notional": 150.0})
    r = open_leg(eng, "open_long", 1.0)
    assert r["order"]["status"] == "filled" and sides(eng) == ["long"]
    n_requests = len(ad.requests)
    with pytest.raises(LiveError) as ei:
        open_leg(eng, "open_short", 1.0)
    assert ei.value.code == "RISK_POSITION_NOTIONAL" and ei.value.status == 422
    assert sides(eng) == ["long"], "被风控拒绝后不得新增空腿"
    assert len(ad.requests) == n_requests, "风控拒绝不应到达适配器"
    assert len(ad.orders) == 1
    # 同向加仓 0.5 手：100 + 50 = 150 ≤ 150 → 通过（gross 规则）
    r = open_leg(eng, "open_long", 0.5)
    assert r["order"]["status"] == "filled" and qty_of(eng, "long") == pytest.approx(1.5)
    assert sides(eng) == ["long"]


# ===========================================================================
# 2. 净模式（net）：保持旧单仓行为
# ===========================================================================
def test_net_mode_behaviour_unchanged():
    ad = FakeNetAdapter()
    eng = make_engine(ad)
    assert eng._is_hedge_mode() is False
    calls = spy_risk(eng)

    # open：不传 posSide；首笔 gross/signed=0
    r = open_leg(eng, "open_long", 1.0)
    o = r["order"]
    assert o["position_side"] is None and o["reduce_only"] is False
    assert ad.requests[-1]["position_side"] is None
    assert sides(eng) == ["long"] and qty_of(eng, "long") == pytest.approx(1.0)
    assert calls[-1]["position_qty"] == pytest.approx(0.0)

    # 同向加仓：position_side 仍 None；旧逻辑 position_qty 为带符号持仓 +1
    r = open_leg(eng, "open_long", 1.0)
    assert ad.requests[-1]["position_side"] is None
    assert calls[-1]["position_qty"] == pytest.approx(1.0)
    assert sides(eng) == ["long"] and qty_of(eng, "long") == pytest.approx(2.0)

    # 反向开仓：由适配器拒绝（OPPOSITE_POSITION），引擎不自动平/AUTO 反手
    n_orders = len(ad.orders)
    with pytest.raises(LiveError) as ei:
        open_leg(eng, "open_short", 1.0)
    assert ei.value.code == "OPPOSITE_POSITION" and ei.value.status == 400
    assert len(ad.orders) == n_orders, "反向开仓不得成交"
    assert sides(eng) == ["long"] and qty_of(eng, "long") == pytest.approx(2.0)

    # close_long：旧行为（reduce_only + position_side 目标腿），单仓清空
    r = open_leg(eng, "close_long", 1.0)
    o = r["order"]
    assert o["reduce_only"] is True and o["position_side"] == "long" and o["side"] == "sell"
    assert o["qty"] == pytest.approx(2.0)
    assert sides(eng) == []
    with pytest.raises(LiveError) as ei2:
        open_leg(eng, "close_long", 1.0)
    assert ei2.value.code == "NO_POSITION"


# ===========================================================================
# 3. 策略 hedge：两腿独立、同侧跳过、allow_reversal、conflict
# ===========================================================================
def test_hedge_strategy_independent_legs_exits_and_same_side_skip():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, allow_reversal=True, auto=True)
    calls = spy_risk(eng)

    # 空仓 long_entry → 开多（position_side=long；gross=0）
    eng._execute_signal(SYM, rec({"long_entry": True}), {})
    assert sides(eng) == ["long"]
    assert ad.requests[-1]["position_side"] == "long" and ad.requests[-1]["reduce_only"] is False
    assert calls[-1]["position_qty"] == pytest.approx(0.0)

    # 持多时 short_entry（allow_reversal=true）→ 保留多腿并开空腿（对冲），不自动平多
    eng._execute_signal(SYM, rec({"short_entry": True}), {})
    assert sides(eng) == ["long", "short"]
    assert ad.requests[-1]["position_side"] == "short" and ad.requests[-1]["reduce_only"] is False
    assert calls[-1]["position_qty"] == pytest.approx(1.0), "开空时 gross 含已有多腿"
    n_orders = len(ad.orders)

    # 已有同侧 long_entry → 跳过（不重复开/加仓，不产生订单）
    eng._execute_signal(SYM, rec({"long_entry": True}), {})
    assert len(ad.orders) == n_orders
    assert qty_of(eng, "long") == pytest.approx(1.0) and qty_of(eng, "short") == pytest.approx(1.0)

    # 已有同侧 short_entry → 跳过
    eng._execute_signal(SYM, rec({"short_entry": True}), {})
    assert len(ad.orders) == n_orders

    # long_exit → 只平多腿；空腿保留
    eng._execute_signal(SYM, rec({"long_exit": True}), {})
    assert sides(eng) == ["short"]
    assert ad.requests[-1]["position_side"] == "long" and ad.requests[-1]["reduce_only"] is True
    assert ad.requests[-1]["side"] == "sell"
    assert qty_of(eng, "short") == pytest.approx(1.0)

    # long_exit 再次（多腿已无）→ 不应产生任何订单，空腿不动
    n_orders = len(ad.orders)
    eng._execute_signal(SYM, rec({"long_exit": True}), {})
    assert len(ad.orders) == n_orders and sides(eng) == ["short"]

    # short_exit → 只平空腿
    eng._execute_signal(SYM, rec({"short_exit": True}), {})
    assert sides(eng) == []
    assert ad.requests[-1]["position_side"] == "short" and ad.requests[-1]["reduce_only"] is True
    assert ad.requests[-1]["side"] == "buy"


def test_hedge_strategy_allow_reversal_false_and_conflict():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, allow_reversal=False, auto=True)
    # 空仓 long_entry → 开多
    eng._execute_signal(SYM, rec({"long_entry": True}), {})
    assert sides(eng) == ["long"]
    n_orders = len(ad.orders)

    # allow_reversal=false 且已有多腿：short_entry 只跳过，不平多、不开空
    eng._execute_signal(SYM, rec({"short_entry": True}), {})
    assert len(ad.orders) == n_orders
    assert sides(eng) == ["long"]

    # 同一信号 long_exit + short_entry：先平多 → 已无反向腿 → 开空（先平后开）
    eng._execute_signal(SYM, rec({"long_exit": True, "short_entry": True}), {})
    assert sides(eng) == ["short"]
    assert ad.requests[-1]["position_side"] == "short" and ad.requests[-1]["reduce_only"] is False

    # allow_reversal=false 且已有空腿：long_entry 跳过
    n_orders = len(ad.orders)
    eng._execute_signal(SYM, rec({"long_entry": True}), {})
    assert len(ad.orders) == n_orders and sides(eng) == ["short"]

    # conflict（long_entry 与 short_entry 同时为真）：整体跳过（即使带 exit 也不动）
    n_orders = len(ad.orders)
    eng._execute_signal(SYM, rec({"long_entry": True, "short_entry": True}), {})
    assert len(ad.orders) == n_orders and sides(eng) == ["short"]
    eng._execute_signal(SYM, rec({"long_entry": True, "short_entry": True, "long_exit": True, "short_exit": True}), {})
    assert len(ad.orders) == n_orders and sides(eng) == ["short"]


def test_hedge_strategy_both_entries_flat_is_conflict_no_open():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, allow_reversal=True, auto=True)
    eng._execute_signal(SYM, rec({"long_entry": True, "short_entry": True}), {})
    assert ad.orders == [] and sides(eng) == []


# ===========================================================================
# 4. 保护平仓：按 side 选同侧最新行；另一腿保留；两腿独立
# ===========================================================================
def _open_both(eng, price=100.0):
    open_leg(eng, "open_long", 1.0)
    open_leg(eng, "open_short", 1.0)
    assert sides(eng) == ["long", "short"]


def test_protective_close_selects_same_side_and_preserves_other_leg():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, risk_overrides={"stop_loss_enabled": True, "stop_loss_pct": 2.0})
    _open_both(eng)
    long_row = copy.deepcopy(next(p for p in eng.positions if p["side"] == "long"))
    short_row = copy.deepcopy(next(p for p in eng.positions if p["side"] == "short"))
    n_orders = len(ad.orders)

    # 传入 short 行 → 只平空腿；多腿保留
    ok = eng._protective_close(SYM, short_row, 99.0, "risk_stop")
    assert ok is True
    assert sides(eng) == ["long"], "按 side 选行：平空后多腿必须保留"
    assert len(ad.orders) == n_orders + 1
    o = ad.orders[-1]
    assert o["reduce_only"] is True and o["position_side"] == "short" and o["side"] == "buy" and o["source"] == "risk_stop"
    assert ad.requests[-1]["position_side"] == "short" and ad.requests[-1]["reduce_only"] is True

    # 传入已消失的 short 行（stale）：返回 True、不再发单、不得误平多腿
    ok2 = eng._protective_close(SYM, short_row, 99.0, "risk_stop")
    assert ok2 is True
    assert len(ad.orders) == n_orders + 1
    assert sides(eng) == ["long"]

    # 传入 long 行 → 平多
    ok3 = eng._protective_close(SYM, long_row, 99.0, "risk_take_profit")
    assert ok3 is True and sides(eng) == []
    o2 = ad.orders[-1]
    assert o2["position_side"] == "long" and o2["side"] == "sell" and o2["reduce_only"] is True
    assert o2["source"] == "risk_take_profit"


def test_protective_cycle_only_triggered_leg_closes_long_stop():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, risk_overrides={"stop_loss_enabled": True, "stop_loss_pct": 2.0, "take_profit_enabled": False})
    _open_both(eng, price=100.0)
    n_orders = len(ad.orders)
    # mark 97.5：多腿 entry 100 → 止损 98 触发；空腿止损 102 未触发
    ad.price = 97.5
    ad.tickers[SYM]["price"] = 97.5
    eng.tickers[SYM]["price"] = 97.5
    eng._protective_cycle()
    assert sides(eng) == ["short"], "只应止损多腿，空腿保留"
    new_orders = ad.orders[n_orders:]
    assert len(new_orders) == 1
    o = new_orders[0]
    assert o["source"] == "risk_stop" and o["reduce_only"] is True and o["position_side"] == "long" and o["side"] == "sell"
    assert o["avg_price"] == pytest.approx(97.5)
    assert ad.get_positions()[0]["side"] == "short"


# ===========================================================================
# 6. 异步平仓：open → partial → filled，按累计成交数量幂等结算
# ===========================================================================
class AsyncHedgeAdapter(FakeHedgeAdapter):
    """平仓单先回执 open，后续由 get_order 返回累计部分/全部成交。"""

    def __init__(self, price=100.0, initial_status="open"):
        super().__init__(price=price)
        self.close_order = None
        self.initial_status = initial_status

    def place_order(self, request):
        req = dict(request)
        if not req.get("reduce_only"):
            return super().place_order(req)
        self.requests.append(req)
        qty = float(req.get("qty") or 0.0)
        price = float(req.get("price") or self.tickers[SYM]["price"])
        order = self._order(req, qty, price, req.get("position_side"))
        order.update({"status": self.initial_status, "filled_qty": 0.0, "avg_price": 0.0, "fee": 0.0})
        self.orders.append(order)
        self.recent_orders.insert(0, order)
        self.close_order = order
        return dict(order)

    def get_open_orders(self, symbol=None):
        return [dict(o) for o in self.recent_orders if o.get("status") in ("open", "submitted", "partially_filled")]

    def get_recent_orders(self, limit=50, symbol=None):
        return [dict(o) for o in self.recent_orders[:limit]]

    def get_order(self, order_id, symbol=None):
        if self.close_order is not None and str(self.close_order.get("id")) == str(order_id):
            return dict(self.close_order)
        return super().get_order(order_id, symbol)


@pytest.mark.parametrize("initial_status", ["open", "submitted"])
def test_async_reduce_only_settles_partial_then_filled_exactly_once_per_delta(initial_status):
    ad = AsyncHedgeAdapter(initial_status=initial_status)
    eng = make_engine(ad)
    open_leg(eng, "open_long", 1.0)

    closed_pnls = []
    original = eng.risk.on_trade_closed

    def record(pnl):
        closed_pnls.append(float(pnl))
        return original(pnl)

    eng.risk.on_trade_closed = record

    # 回执 open/submitted + filled_qty=0：只保存上下文，不提前结算。
    result = open_leg(eng, "close_long", 1.0)
    order = result["order"]
    oid = str(order["id"])
    assert order["status"] == initial_status and order["filled_qty"] == 0.0
    assert oid in eng._pending_close_contexts
    assert closed_pnls == []

    # 部分成交 0.4 @ 99, fee 0.1：仅更新 pending，终态前不调用风控结算。
    ad.close_order.update({"status": "partially_filled", "filled_qty": 0.4, "avg_price": 99.0, "fee": 0.1})
    assert eng._refresh_orders(force=True) is True
    assert closed_pnls == []
    assert eng._refresh_orders(force=True) is True
    assert closed_pnls == []

    # 全部成交 1.0 @ 98，累计 fee 0.2：终态按最终累计数量结算一次，净盈亏 -2.2。
    ad.close_order.update({"status": "filled", "filled_qty": 1.0, "avg_price": 98.0, "fee": 0.2})
    assert eng._refresh_orders(force=True) is True
    assert closed_pnls == pytest.approx([-2.2])
    assert oid not in eng._pending_close_contexts
    assert eng._refresh_orders(force=True) is True
    assert closed_pnls == pytest.approx([-2.2])


def test_async_reduce_only_canceled_after_partial_settles_final_cumulative_once():
    ad = AsyncHedgeAdapter()
    eng = make_engine(ad)
    open_leg(eng, "open_long", 1.0)
    closed_pnls = []
    eng.risk.on_trade_closed = lambda pnl: closed_pnls.append(float(pnl))

    result = open_leg(eng, "close_long", 1.0)
    oid = str(result["order"]["id"])
    ad.close_order.update({"status": "partially_filled", "filled_qty": 0.4, "avg_price": 99.0, "fee": 0.1})
    eng._refresh_orders(force=True)
    assert closed_pnls == []

    # 部分成交后撤单：终态仍按最终累计 filled_qty 结算一次。
    ad.close_order.update({"status": "canceled", "filled_qty": 0.4, "avg_price": 99.0, "fee": 0.1})
    eng._refresh_orders(force=True)
    assert closed_pnls == pytest.approx([-0.5])
    assert oid not in eng._pending_close_contexts
    eng._refresh_orders(force=True)
    assert closed_pnls == pytest.approx([-0.5])


def test_protective_cycle_only_triggered_leg_closes_short_stop():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, risk_overrides={"stop_loss_enabled": True, "stop_loss_pct": 2.0, "take_profit_enabled": False})
    _open_both(eng, price=100.0)
    n_orders = len(ad.orders)
    # mark 102.5：空腿 entry 100 → 止损 102 触发；多腿止损 98 未触发
    ad.price = 102.5
    ad.tickers[SYM]["price"] = 102.5
    eng.tickers[SYM]["price"] = 102.5
    eng._protective_cycle()
    assert sides(eng) == ["long"], "只应止损空腿，多腿保留"
    new_orders = ad.orders[n_orders:]
    assert len(new_orders) == 1
    o = new_orders[0]
    assert o["source"] == "risk_stop" and o["reduce_only"] is True and o["position_side"] == "short" and o["side"] == "buy"
    assert o["avg_price"] == pytest.approx(102.5)


def test_protective_cycle_both_legs_triggered_independently():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, risk_overrides={"stop_loss_enabled": True, "stop_loss_pct": 2.0, "take_profit_enabled": False})
    _open_both(eng, price=100.0)
    n_orders = len(ad.orders)
    # 强制让两条腿的止损都命中（同一 mark 不可能同时满足多/空止损，故 mock 风控判定）
    eng.risk.check_stop_loss = lambda pos, mark: True
    eng.risk.check_take_profit = lambda pos, mark: False
    eng._protective_cycle()
    assert sides(eng) == [], "两腿都应独立止损；hedge 下退避按 (symbol, side)，不得互相阻塞"
    new_orders = ad.orders[n_orders:]
    assert len(new_orders) == 2
    assert sorted(o["position_side"] for o in new_orders) == ["long", "short"]
    assert all(o["source"] == "risk_stop" and o["reduce_only"] is True for o in new_orders)
    # 再跑一轮：无持仓、无新单
    eng._protective_cycle()
    assert len(ad.orders) == n_orders + 2 and sides(eng) == []


def test_protective_both_triggered_backoff_keys_are_per_leg():
    ad = FakeHedgeAdapter()
    eng = make_engine(ad, risk_overrides={"stop_loss_enabled": True, "stop_loss_pct": 2.0})
    _open_both(eng)
    # 设置 future backoff：多腿已退避、空腿未退避 → 只处理空腿
    future = time.time() + 60.0
    eng._stop_backoff[eng._protective_key(SYM, "long")] = future
    eng.risk.check_stop_loss = lambda pos, mark: True
    eng.risk.check_take_profit = lambda pos, mark: False
    n_orders = len(ad.orders)
    eng._protective_cycle()
    assert sides(eng) == ["long"], "多腿处于退避，空腿应独立止损"
    new_orders = ad.orders[n_orders:]
    assert len(new_orders) == 1 and new_orders[0]["position_side"] == "short"


# ===========================================================================
# 5. 保护/策略不跨模式：net 保护仍按旧逻辑（同一 mark 命中单仓）
# ===========================================================================
def test_net_protective_stop_still_works():
    ad = FakeNetAdapter()
    eng = make_engine(ad, risk_overrides={"stop_loss_enabled": True, "stop_loss_pct": 2.0, "take_profit_enabled": False})
    open_leg(eng, "open_long", 1.0)
    n_orders = len(ad.orders)
    ad.price = 97.5
    ad.tickers[SYM]["price"] = 97.5
    eng.tickers[SYM]["price"] = 97.5
    eng._protective_cycle()
    assert sides(eng) == []
    new_orders = ad.orders[n_orders:]
    assert len(new_orders) == 1
    o = new_orders[0]
    assert o["source"] == "risk_stop" and o["reduce_only"] is True and o["position_side"] == "long" and o["side"] == "sell"
