"""TradingFlow V5.5 Pine strategy 离线撮合与回测结果。

实现范围：单标的、bar 级、默认下一根开盘成交；entry/close/exit/cancel/cancel_all、
市价/限价/止损挂单、部分平仓、金字塔、default_qty、佣金、tick 滑点、权益曲线、
交易列表与绩效指标。复用现有 ``backtest.metrics`` 与 ``risk.RiskManager``。

明确边界：不是 TradingView 全量经纪商模拟；不支持多标的组合保证金、tick 级回放、
复杂 OCA/全部策略属性。期末按最后 close 强平并记录 ``end_of_data``（TradingView
本身不自动强平，因此这是本回测工具的有意偏差）。任何不支持的调用都明确报错。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..backtest import metrics as bt_metrics
from ..risk import RiskError, RiskManager
from . import pine_stdlib


class PineStrategyError(RuntimeError):
    """Pine 策略校验/撮合/回测失败；错误信息可直接展示给用户。"""


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _positive(value: Any, name: str) -> float:
    result = _number(value)
    if result is None or result <= 0:
        raise PineStrategyError("%s 必须为正数" % name)
    return result


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


@dataclass
class _Lot:
    entry_id: str
    side: str
    qty: float
    entry_price: float
    entry_fee: float
    entry_time: int
    entry_index: int


_PERMISSIVE_RISK = {
    "max_order_notional": 1e18,
    "max_position_notional": 1e18,
    "max_drawdown_pct": 100.0,
    "stop_loss_enabled": False,
    "take_profit_enabled": False,
    "circuit_breaker_enabled": True,
    "max_consecutive_losses": 1_000_000_000,
    "max_orders_per_minute": 1_000_000_000,
    "max_orders_per_second": 1_000_000_000,
    "max_price_deviation_pct": 1e9,
    "min_order_notional": 0.0,
    "breaker_cooldown_seconds": 0.0,
    "max_available_position_pct": 100.0,
}


class PineStrategyEngine:
    """由 ``pine_full._FullRuntime`` 逐 bar 驱动的策略账户/撮合器。"""

    def __init__(self, config: Dict[str, Any], arrays: Dict[str, List[Optional[float]]],
                 mintick: float, *, risk_config: Optional[Dict[str, Any]] = None,
                 symbol: Optional[str] = None) -> None:
        self.config = dict(config or {})
        self.arrays = arrays
        self.n = len(arrays.get("close") or [])
        self.times = [int(float(t)) for t in arrays.get("time") or []]
        self.mintick = _positive(mintick, "mintick")
        self.symbol = symbol or ""
        self.initial_capital = _positive(self.config.get("initial_capital", 100000.0), "initial_capital")
        self.cash = self.initial_capital
        self.lots: List[_Lot] = []
        self.open_orders: List[Dict[str, Any]] = []
        self.orders: List[Dict[str, Any]] = []
        self.trades: List[Dict[str, Any]] = []
        self.markers: List[Dict[str, Any]] = []
        self.equity_curve: List[Dict[str, Any]] = []
        self.warnings: List[str] = []
        self.i = -1
        self._clock_ms = self.times[0] if self.times else 0
        self._order_seq = 0
        self._trade_seq = 0
        self._peak_equity = self.initial_capital
        self._max_drawdown = 0.0
        self._halt_logged = False
        risk = dict(_PERMISSIVE_RISK)
        if isinstance(risk_config, dict):
            risk.update(risk_config)
        if self.config.get("max_drawdown") is not None:
            risk["max_drawdown_pct"] = float(self.config["max_drawdown"])
            risk["circuit_breaker_enabled"] = True
        self.risk = RiskManager(risk, clock=lambda: self._clock_ms / 1000.0)
        self.risk.start(self.initial_capital)
        self.warnings.append(
            "TradingFlow Pine strategy 为单标的离线 bar 撮合，不是 TradingView 全量策略回测；"
            "期末按最后收盘强平并记录 end_of_data。")
        if not self.config.get("use_bar_magnifier", False):
            self.warnings.append("use_bar_magnifier=false：同 bar 止损/止盈同时触发时优先止损。")
        else:
            self.warnings.append("use_bar_magnifier=true 在 bar 引擎中仅作元数据，不提供 tick 级 intrabar 路径。")
        if self.config.get("calc_on_every_tick"):
            self.warnings.append("calc_on_every_tick=true 在离线 bar 引擎中忽略，订单按 bar 收盘/开盘规则处理。")
        if self.config.get("backtest_fill_limits_assumption"):
            self.warnings.append("backtest_fill_limits_assumption 非 0：当前使用确定性限价穿越撮合，不保证 TradingView 假设一致。")

    # ------------------------------------------------------------------ 账户
    def _bar(self) -> Dict[str, float]:
        i = max(0, min(self.i, self.n - 1))
        return {name: float(self.arrays[name][i] or 0.0)
                for name in ("open", "high", "low", "close", "volume")}

    def _time(self) -> int:
        return self.times[self.i] if 0 <= self.i < len(self.times) else self._clock_ms

    def position_qty(self) -> float:
        return sum(lot.qty for lot in self.lots)

    def _signed_qty(self, qty: float, side: str) -> float:
        return qty if side == "long" else -qty

    def avg_entry_price(self) -> Optional[float]:
        qty = sum(lot.qty for lot in self.lots)
        if qty <= 0:
            return None
        return sum(lot.qty * lot.entry_price for lot in self.lots) / qty

    def unrealized_pnl(self, price: Optional[float] = None) -> float:
        mark = price if price is not None else self._bar()["close"]
        return sum(self._signed_qty(lot.qty, lot.side) * (mark - lot.entry_price) for lot in self.lots)

    def equity(self, price: Optional[float] = None) -> float:
        return self.cash + self.unrealized_pnl(price)

    def _observe_equity(self, price: Optional[float] = None) -> None:
        equity = self.equity(price)
        self._peak_equity = max(self._peak_equity, equity)
        drawdown = (self._peak_equity - equity) / self._peak_equity * 100.0 if self._peak_equity > 0 else 0.0
        self._max_drawdown = max(self._max_drawdown, max(0.0, drawdown))
        snapshot = self.risk.update_equity(equity)
        if snapshot.get("halted") and not self._halt_logged:
            self._halt_logged = True
            self.warnings.append("风控熔断：%s" % (snapshot.get("halt_reason") or snapshot.get("halt_code")))
            for order in self.open_orders:
                if order.get("action") in ("entry", "order"):
                    order["status"] = "canceled"
                    order["cancel_reason"] = "risk_halted"
            self.open_orders = [o for o in self.open_orders if o["status"] == "pending"]

    # ------------------------------------------------------------------ 费用/风控
    def _commission(self, price: float, qty: float) -> float:
        kind = self.config.get("commission_type", "percent")
        value = _number(self.config.get("commission_value", 0.0)) or 0.0
        if kind == "cash_per_contract":
            return value * qty
        if kind == "cash_per_order":
            return value
        return price * qty * value / 100.0

    def _slippage_price(self, price: float, side: str) -> float:
        ticks = _number(self.config.get("slippage", 0.0)) or 0.0
        return max(self.mintick, price + self._signed_qty(ticks * self.mintick, side))

    def _check_risk(self, order: Dict[str, Any], price: float, qty: float, *, reduce_only: bool = False) -> None:
        request = {
            "symbol": self.symbol or "PINE",
            "side": "buy" if order.get("side") == "long" else "sell",
            "qty": qty,
            "order_type": "limit" if order.get("limit") is not None else "market",
            "price": order.get("limit") if order.get("limit") is not None else price,
            "reduce_only": reduce_only,
        }
        self.risk.check_order(
            request, equity=self.equity(price), available=max(0.0, self.equity(price)),
            mark_price=price, position_qty=abs(self.position_qty()) if not reduce_only else 0.0,
            open_orders=self.open_orders, leverage=1.0,
        )
        if not reduce_only:
            self.risk.register_order(request)

    # ------------------------------------------------------------------ 订单 API
    def call(self, name: str, pos: Sequence[Any], named: Dict[str, Any]) -> Any:
        if name.startswith("risk."):
            if name == "risk.max_drawdown":
                return self._max_drawdown
            raise PineStrategyError("Pine 标准库 unsupported：strategy.%s" % name)
        if name in ("entry", "order", "close", "exit", "cancel", "cancel_all", "close_all", "order_cancel"):
            return self._call_order(name, pos, named)
        if name.startswith(("opentrades.", "closedtrades.")):
            return self._trade_property(name, pos)
        raise PineStrategyError("Pine 标准库 unsupported：strategy.%s" % name)

    def _call_order(self, name: str, pos: Sequence[Any], named: Dict[str, Any]) -> None:
        if name in ("cancel_all", "close_all"):
            if name == "cancel_all":
                self.cancel_all()
            else:
                self._submit("close", "", None, {}, immediately=True)
            return None
        if name in ("cancel", "order_cancel"):
            order_id = _text(pos[0] if pos else named.get("id"))
            if not order_id:
                raise PineStrategyError("strategy.%s 需要非空 id" % name)
            self.cancel(order_id)
            return None
        order_id = _text(pos[0] if pos else named.get("id"))
        if not order_id:
            raise PineStrategyError("strategy.%s 需要非空 id" % name)
        if name in ("entry", "order"):
            side_value = pos[1] if len(pos) > 1 else named.get("direction", named.get("side"))
            side = _text(side_value).rsplit(".", 1)[-1]
            if side not in ("long", "short"):
                raise PineStrategyError("strategy.%s direction 必须为 strategy.long/short" % name)
            qty = pos[2] if len(pos) > 2 else named.get("qty")
            limit = pos[3] if len(pos) > 3 else named.get("limit")
            stop = pos[4] if len(pos) > 4 else named.get("stop")
            oca = named.get("oca")
            immediately = bool(named.get("immediately", False))
            self._submit("entry" if name == "entry" else "order", order_id, side, qty,
                         {"limit": limit, "stop": stop, "oca": oca, "immediately": immediately})
            return None
        if name == "close":
            qty = pos[1] if len(pos) > 1 else named.get("qty")
            percent = named.get("percent")
            immediately = bool(pos[2] if len(pos) > 2 else named.get("immediately", False))
            self._submit("close", order_id, None, qty,
                         {"percent": percent, "immediately": immediately})
            return None
        # strategy.exit(from_entry, ...)
        from_entry = pos[1] if len(pos) > 1 else named.get("from_entry")
        qty = pos[2] if len(pos) > 2 else named.get("qty")
        percent = named.get("percent")
        limit = pos[3] if len(pos) > 3 else named.get("limit")
        stop = pos[4] if len(pos) > 4 else named.get("stop")
        profit = pos[5] if len(pos) > 5 else named.get("profit")
        loss = pos[6] if len(pos) > 6 else named.get("loss")
        oca = named.get("oca")
        immediately = bool(named.get("immediately", False))
        self._submit("exit", order_id, None, qty,
                     {"from_entry": from_entry, "limit": limit, "stop": stop, "profit": profit, "loss": loss,
                      "percent": percent, "oca": oca, "immediately": immediately})
        return None

    def _submit(self, action: str, order_id: str, side: Optional[str], qty: Any,
                options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        options = options or {}
        numeric_qty = _number(qty)
        if qty is not None and (numeric_qty is None or numeric_qty <= 0):
            raise PineStrategyError("strategy.%s qty 必须为正数" % action)
        for key in ("limit", "stop", "profit", "loss"):
            value = _number(options.get(key))
            if options.get(key) is not None and (value is None or value <= 0):
                raise PineStrategyError("strategy.%s %s 必须为正价格/tick 数" % (action, key))
        self._order_seq += 1
        order: Dict[str, Any] = {
            "id": order_id or "order%d" % self._order_seq,
            "action": action,
            "from_entry": _text(options.get("from_entry")),
            "side": side,
            "qty": numeric_qty,
            "limit": _number(options.get("limit")),
            "stop": _number(options.get("stop")),
            "profit": _number(options.get("profit")),
            "loss": _number(options.get("loss")),
            "percent": _number(options.get("percent")),
            "oca": _text(options.get("oca")),
            "submitted_bar_index": self.i,
            "submitted_time": self._time(),
            "status": "pending",
            "sequence": self._order_seq,
        }
        self.orders.append(order)
        self.open_orders.append(order)
        if options.get("immediately"):
            self._process_orders(on_close=True, only=order)
        return order

    def cancel(self, order_id: str) -> None:
        changed = False
        for order in self.open_orders:
            if order.get("id") == order_id and order.get("status") == "pending":
                order["status"] = "canceled"
                order["cancel_reason"] = "strategy.cancel"
                changed = True
        if changed:
            self.open_orders = [o for o in self.open_orders if o.get("status") == "pending"]

    def cancel_all(self) -> None:
        for order in self.open_orders:
            if order.get("status") == "pending":
                order["status"] = "canceled"
                order["cancel_reason"] = "strategy.cancel_all"
        self.open_orders = [o for o in self.open_orders if o.get("status") == "pending"]

    # ------------------------------------------------------------------ 撮合
    def begin_bar(self, index: int) -> None:
        self.i = index
        if index < len(self.times):
            self._clock_ms = self.times[index]
        self._process_orders(on_close=False)
        self._check_protective()

    def after_bar(self, index: int) -> None:
        self.i = index
        if self.config.get("process_orders_on_close") or self.config.get("calc_on_order_fills"):
            self._process_orders(on_close=True)
        bar = self._bar()
        equity = self.equity(bar["close"])
        drawdown = (self._peak_equity - equity) / self._peak_equity * 100.0 if self._peak_equity > 0 else 0.0
        self.equity_curve.append({
            "time": self._time(), "bar_index": index,
            "equity": round(equity, 8), "close": bar["close"],
            "position": self.position_qty(), "cash": round(self.cash, 8),
            "drawdown_pct": round(max(0.0, drawdown), 8),
        })
        self._observe_equity(bar["close"])

    def _process_orders(self, *, on_close: bool, only: Optional[Dict[str, Any]] = None) -> None:
        if self.i < 0:
            return
        orders = [only] if only is not None else list(self.open_orders)
        for order in orders:
            if order.get("status") != "pending":
                continue
            if order.get("submitted_bar_index") == self.i and not on_close:
                continue
            action = order.get("action")
            if action in ("close", "exit") and not self.lots:
                order["status"] = "expired"
                continue
            bar = self._bar()
            if action in ("entry", "order"):
                price = self._trigger_price(order, bar, side=order.get("side"), on_close=on_close)
            else:
                price = self._trigger_price(order, bar, side=None, on_close=on_close, exit_order=True)
            if price is None:
                continue
            if order.get("status") != "pending":
                continue
            fill_side = order.get("side")
            if action in ("close", "exit"):
                fill_side = "long" if self.position_qty() < 0 else "short"
            raw_price = price
            fill_price = self._slippage_price(raw_price, fill_side or "long")
            order.update({
                "status": "filled", "fill_bar_index": self.i, "fill_time": self._time(),
                "fill_price": fill_price, "raw_fill_price": price,
            })
            if action in ("entry", "order"):
                self._fill_entry(order, fill_price)
            else:
                self._fill_exit(order, raw_price, action)
            self._handle_oca(order)
        self.open_orders = [o for o in self.open_orders if o.get("status") == "pending"]

    def _trigger_price(self, order: Dict[str, Any], bar: Dict[str, float], *, side: Optional[str],
                       on_close: bool, exit_order: bool = False) -> Optional[float]:
        if exit_order and side is None and self.lots:
            side = "long" if self.position_qty() > 0 else "short"
        limit, stop = order.get("limit"), order.get("stop")
        if exit_order:
            avg = self.avg_entry_price()
            if order.get("loss") is not None and avg is not None:
                long = self.position_qty() > 0
                stop = avg - order["loss"] * self.mintick if long else avg + order["loss"] * self.mintick
            if order.get("profit") is not None and avg is not None:
                long = self.position_qty() > 0
                limit = avg + order["profit"] * self.mintick if long else avg - order["profit"] * self.mintick
        market = limit is None and stop is None
        if market:
            return bar["close"] if on_close else bar["open"]
        if on_close:
            px = bar["close"]
            if stop is not None and limit is not None:
                # 收盘撮合仅按是否穿越，价格取较保守的 stop。
                if side == "long":
                    return stop if px <= stop else px if px >= limit else None
                return stop if px >= stop else px if px <= limit else None
            if stop is not None:
                return px if (side == "long" and px >= stop) or (side == "short" and px <= stop) else None
            return px if (side == "long" and px <= limit) or (side == "short" and px >= limit) else None
        op, hi, lo = bar["open"], bar["high"], bar["low"]
        if exit_order and stop is not None and limit is not None:
            long = self.position_qty() > 0
            stop_hit = lo <= stop if long else hi >= stop
            limit_hit = hi >= limit if long else lo <= limit
            if stop_hit:
                return min(op, stop) if long else max(op, stop)
            if limit_hit:
                return max(op, limit) if long else min(op, limit)
            return None
        if exit_order:
            long = self.position_qty() > 0
            if stop is not None and (lo <= stop if long else hi >= stop):
                return min(op, stop) if long else max(op, stop)
            if limit is not None and (hi >= limit if long else lo <= limit):
                return max(op, limit) if long else min(op, limit)
            return None
        if stop is not None:
            if side == "long":
                return max(op, stop) if op >= stop or hi >= stop else None
            return min(op, stop) if op <= stop or lo <= stop else None
        if limit is not None:
            if side == "long":
                return min(op, limit) if op <= limit or lo <= limit else None
            return max(op, limit) if op >= limit or hi >= limit else None
        return None

    def _qty_at_fill(self, order: Dict[str, Any], price: float) -> float:
        if order.get("qty") is not None:
            return float(order["qty"])
        if self.config.get("default_qty_type") == "percent_of_equity":
            pct = _number(self.config.get("default_qty", 1.0)) or 0.0
            return max(0.0, self.equity(price) * pct / 100.0 / price)
        return _positive(self.config.get("default_qty", 1.0), "default_qty")

    def _fill_entry(self, order: Dict[str, Any], price: float) -> None:
        qty = self._qty_at_fill(order, price)
        if qty <= 0:
            order["status"] = "rejected"
            order["reject_reason"] = "non_positive_qty"
            return
        side = order["side"]
        current = self.position_qty()
        if current and ((current > 0 and side == "short") or (current < 0 and side == "long")):
            self._close_all_lots(price, "reverse", order.get("id"))
        elif self.lots and len(self.lots) >= int(self.config.get("pyramiding", 0)) + 1:
            order["status"] = "rejected"
            order["reject_reason"] = "pyramiding_limit"
            self.warnings.append("strategy.entry %s 超过 pyramiding=%s，已拒绝。" % (order.get("id"), self.config.get("pyramiding", 0)))
            return
        try:
            self._check_risk(order, price, qty)
        except RiskError as exc:
            order["status"] = "rejected"
            order["reject_reason"] = exc.code
            order["reject_message"] = str(exc)
            self.warnings.append("strategy.entry 被风控拒绝：%s" % exc)
            return
        fee = self._commission(price, qty)
        lot = _Lot(order.get("id") or "", side, qty, price, fee, self._time(), self.i)
        self.lots.append(lot)
        self.cash -= fee
        order["qty"] = qty
        order["commission"] = fee
        self.markers.append({
            "action": "BUY" if side == "long" else "SELL", "time": self._time(),
            "bar_index": self.i, "price": price, "qty": qty, "id": order.get("id"),
            "reason": "strategy.entry",
        })

    def _matching_lots(self, order: Dict[str, Any]) -> List[_Lot]:
        if order.get("action") == "close" and not order.get("id"):
            lots = list(self.lots)
        else:
            entry_id = order.get("from_entry") if order.get("action") == "exit" else None
            lots = [lot for lot in self.lots if lot.entry_id == (entry_id or order.get("id"))]
        if not lots and order.get("action") == "exit" and len(order.get("id") or "") == 0:
            lots = list(self.lots)
        rule = self.config.get("close_entries_rule", "FIFO")
        return list(reversed(lots)) if str(rule).upper() == "LIFO" else lots

    def _fill_exit(self, order: Dict[str, Any], price: float, action: str) -> None:
        lots = self._matching_lots(order)
        if not lots:
            order["status"] = "expired"
            order["expire_reason"] = "no_matching_entry"
            return
        requested = order.get("qty")
        if order.get("percent") is not None:
            requested = sum(lot.qty for lot in lots) * order["percent"] / 100.0
        remaining = requested
        reason = "strategy.exit" if action == "exit" else "strategy.close"
        if action == "exit" and lots:
            avg = sum(lot.qty * lot.entry_price for lot in lots) / sum(lot.qty for lot in lots)
            long = lots[0].side == "long"
            stop = order.get("stop")
            limit = order.get("limit")
            if order.get("loss") is not None:
                stop = avg - order["loss"] * self.mintick if long else avg + order["loss"] * self.mintick
            if order.get("profit") is not None:
                limit = avg + order["profit"] * self.mintick if long else avg - order["profit"] * self.mintick
            if stop is not None and (price <= stop + 1e-9 if long else price >= stop - 1e-9):
                reason = "stop_loss"
            elif limit is not None and (price >= limit - 1e-9 if long else price <= limit + 1e-9):
                reason = "take_profit"
        try:
            self._check_risk(order, price, requested or sum(lot.qty for lot in lots), reduce_only=True)
        except RiskError as exc:
            order["status"] = "rejected"
            order["reject_reason"] = exc.code
            return
        closed_qty = 0.0
        closed_side = lots[0].side if lots else "long"
        for lot in list(lots):
            if remaining is not None and remaining <= 1e-12:
                break
            close_qty = lot.qty if remaining is None else min(lot.qty, remaining)
            exit_side = "short" if lot.side == "long" else "long"
            exit_price = self._slippage_price(price, exit_side)
            exit_fee = self._commission(exit_price, close_qty)
            gross = self._signed_qty(close_qty, lot.side) * (exit_price - lot.entry_price)
            net = gross - lot.entry_fee - exit_fee
            self.cash += gross - exit_fee
            self._trade_seq += 1
            self.trades.append({
                "trade_id": self._trade_seq, "id": order.get("id"), "entry_id": lot.entry_id,
                "side": lot.side, "qty": close_qty, "entry_price": lot.entry_price,
                "exit_price": exit_price, "entry_time": lot.entry_time, "exit_time": self._time(),
                "entry_bar_index": lot.entry_index, "exit_bar_index": self.i,
                "bars_held": max(0, self.i - lot.entry_index),
                "entry_fee": round(lot.entry_fee, 8), "exit_fee": round(exit_fee, 8),
                "fees": round(lot.entry_fee + exit_fee, 8), "gross_pnl": round(gross, 8),
                "pnl": round(net, 8),
                "pnl_pct": round(net / (lot.entry_price * close_qty) * 100.0, 8) if lot.entry_price * close_qty else 0.0,
                "exit_reason": reason,
            })
            self.risk.on_trade_closed(net)
            closed_qty += close_qty
            if remaining is not None:
                remaining -= close_qty
            if close_qty >= lot.qty - 1e-12:
                self.lots.remove(lot)
            else:
                ratio = (lot.qty - close_qty) / lot.qty
                lot.qty -= close_qty
                lot.entry_fee *= ratio
        order["qty"] = closed_qty
        order["commission"] = sum(t["exit_fee"] for t in self.trades[-max(1, len(lots)):])
        if closed_qty:
            self.markers.append({
                "action": "EXIT_LONG" if closed_side == "long" else "EXIT_SHORT",
                "time": self._time(), "bar_index": self.i, "price": price,
                "qty": closed_qty, "id": order.get("id"), "reason": reason,
            })

    def _close_all_lots(self, price: float, reason: str, entry_id: Optional[str] = None) -> None:
        if not self.lots:
            return
        proxy = {"id": "", "action": "close", "qty": None, "stop": None,
                 "limit": None, "loss": None, "profit": None, "percent": None}
        before = len(self.trades)
        self._fill_exit(proxy, price, "close")
        for trade in self.trades[before:]:
            trade["exit_reason"] = reason
            self.markers[-1]["reason"] = reason if len(self.trades) == before + 1 else self.markers[-1]["reason"]

    def _handle_oca(self, filled: Dict[str, Any]) -> None:
        oca = filled.get("oca")
        if not oca or oca.endswith("none"):
            return
        for other in self.open_orders:
            if other is filled or other.get("status") != "pending":
                continue
            other["status"] = "canceled"
            other["cancel_reason"] = "oca_" + oca.rsplit(".", 1)[-1]
        self.open_orders = [o for o in self.open_orders if o.get("status") == "pending"]

    def _check_protective(self) -> None:
        if not self.lots:
            return
        bar = self._bar()
        avg = self.avg_entry_price()
        if avg is None:
            return
        long = self.position_qty() > 0
        stop = take = None
        if self.risk.stop_loss_enabled and self.risk.stop_loss_pct:
            stop = avg * (1.0 - self.risk.stop_loss_pct / 100.0) if long else avg * (1.0 + self.risk.stop_loss_pct / 100.0)
        if self.risk.take_profit_enabled and self.risk.take_profit_pct:
            take = avg * (1.0 + self.risk.take_profit_pct / 100.0) if long else avg * (1.0 - self.risk.take_profit_pct / 100.0)
        price = None
        reason = ""
        if stop is not None and (bar["low"] <= stop if long else bar["high"] >= stop):
            price, reason = stop, "stop_loss"
        elif take is not None and (bar["high"] >= take if long else bar["low"] <= take):
            price, reason = take, "take_profit"
        if price is None:
            return
        if long:
            price = min(bar["open"], price) if bar["open"] < stop else price
        else:
            price = max(bar["open"], price) if bar["open"] > stop else price
        proxy = {"id": "", "action": "close", "qty": None, "stop": stop, "limit": take,
                 "loss": None, "profit": None, "percent": None}
        self._fill_exit(proxy, price, "close")
        if self.trades:
            self.trades[-1]["exit_reason"] = reason
            if self.markers:
                self.markers[-1]["reason"] = reason

    # ------------------------------------------------------------------ 属性/结果
    def property(self, name: str) -> Any:
        qty = self.position_qty()
        mark = self._bar()["close"] if self.n else 0.0
        equity = self.equity(mark)
        values: Dict[str, Any] = {
            "position_size": qty,
            "position_avg_price": self.avg_entry_price(),
            "equity": equity,
            "initial_capital": self.initial_capital,
            "netprofit": equity - self.initial_capital,
            "grossprofit": sum(t["pnl"] for t in self.trades if t["pnl"] > 0),
            "grossloss": sum(t["pnl"] for t in self.trades if t["pnl"] < 0),
            "max_drawdown": self._max_drawdown,
            "openprofit": self.unrealized_pnl(mark),
            "openprofit_end": self.unrealized_pnl(mark),
            "closedtrades": len(self.trades),
            "opentrades": len(self.lots),
            "wintrades": sum(1 for t in self.trades if t["pnl"] > 0),
            "losstrades": sum(1 for t in self.trades if t["pnl"] < 0),
        }
        if name in values:
            return values[name]
        return self._trade_property(name, [])

    def _trade_index(self, value: Any, length: int) -> int:
        index = -1 if value is None else int(_number(value) or 0)
        if index < 0:
            index += length
        return index if 0 <= index < length else -1

    def _trade_property(self, name: str, pos: Sequence[Any]) -> Any:
        kind, _, field = name.partition(".")
        source: Sequence[Dict[str, Any]] = self.trades if kind == "closedtrades" else [
            {"entry_bar_index": lot.entry_index, "entry_time": lot.entry_time,
             "entry_price": lot.entry_price, "size": lot.qty} for lot in self.lots
        ]
        value = pos[0] if pos else None
        index = self._trade_index(value, len(source))
        if index < 0:
            return None
        return source[index].get(field)

    def finish(self) -> Dict[str, Any]:
        if self.i < 0:
            self.i = self.n - 1
        if self.lots:
            price = self._bar()["close"]
            self._close_all_lots(price, "end_of_data")
        self.cancel_all()
        if self.equity_curve:
            final = self.equity(price=self._bar()["close"])
            self.equity_curve[-1]["equity"] = round(final, 8)
            self.equity_curve[-1]["position"] = 0.0
            self.equity_curve[-1]["cash"] = round(self.cash, 8)
        equities = [point["equity"] for point in self.equity_curve]
        trade_metrics = bt_metrics.build_trade_metrics(self.trades)
        max_dd, _, _ = bt_metrics.max_drawdown(equities)
        final_equity = self.equity(price=self._bar()["close"])
        net_profit = final_equity - self.initial_capital
        span_ms = (self.times[-1] - self.times[0]) if len(self.times) >= 2 else 0
        timeframe_seconds = pine_stdlib.parse_timeframe_seconds(self._infer_timeframe()) or 300
        sharpe = bt_metrics.compute_sharpe(equities, self._infer_timeframe(), 0.0)
        metrics_out: Dict[str, Any] = dict(trade_metrics)
        metrics_out.update({
            "initial_balance": round(self.initial_capital, 8),
            "final_equity": round(final_equity, 8),
            "net_profit": round(net_profit, 8),
            "total_return_pct": round(net_profit / self.initial_capital * 100.0, 8),
            "annualized_return_pct": bt_metrics.annualized_return_pct(self.initial_capital, final_equity, span_ms),
            "period_days": round(span_ms / 86400000.0, 8),
            "max_drawdown_pct": round(max(max_dd, self._max_drawdown), 8),
            "sharpe": round(sharpe, 8),
            "risk_halted": bool(self.risk.snapshot().get("halted")),
            "halt_reason": self.risk.snapshot().get("halt_code"),
            "total_fees": round(sum(t["fees"] for t in self.trades), 8),
        })
        return {
            "engine": "tradingflow_pine_strategy",
            "compatibility": "partial",
            "symbol": self.symbol,
            "bars": self.n,
            "timeframe": self._infer_timeframe(),
            "timeframe_seconds": timeframe_seconds,
            "initial_capital": round(self.initial_capital, 8),
            "final_equity": round(final_equity, 8),
            "net_profit": round(net_profit, 8),
            "open_position": {
                "qty": self.position_qty(), "avg_entry_price": self.avg_entry_price(),
                "unrealized_pnl": self.unrealized_pnl(),
            },
            "equity_curve": self.equity_curve,
            "trades": self.trades,
            "orders": self.orders,
            "markers": self.markers,
            "metrics": metrics_out,
            "risk": self.risk.snapshot(),
            "config": dict(self.config),
            "warnings": self.warnings,
        }

    def _infer_timeframe(self) -> str:
        if len(self.times) < 2:
            return "5m"
        seconds = (self.times[-1] - self.times[0]) / 1000.0 / (len(self.times) - 1)
        return pine_stdlib.normalize_timeframe(max(1.0, seconds))


def evaluate_strategy(spec_or_code: Any, bars: Any, input_values: Optional[Sequence[Any]] = None,
                      *, mintick: Optional[float] = None) -> Dict[str, Any]:
    """严格评估 Pine strategy；编译/数据/撮合错误抛出 ``PineStrategyError``。"""
    from .pine_full import _FullRuntime, _full_code_of, _normalize_bars, prepare_full
    try:
        code = _full_code_of(spec_or_code)
        prepared, errors = prepare_full(code)
        if errors or prepared is None:
            raise PineStrategyError("; ".join(errors) or "Pine strategy 编译失败")
        if prepared.get("strategy") is None:
            raise PineStrategyError("脚本未声明 strategy(...)；请使用 evaluate_pine_indicator/artifacts")
        arrays, n, inferred_tick = _normalize_bars(bars)
        if arrays is None or n == 0:
            raise PineStrategyError("Pine strategy 需要非空 OHLCV+time 行情")
        tick = mintick if mintick is not None else inferred_tick
        runtime = _FullRuntime(prepared, arrays, n, input_values, tick, spec=spec_or_code)
        output = runtime.run()
        return output.get("strategy") or {}
    except PineStrategyError:
        raise
    except Exception as exc:
        raise PineStrategyError("Pine strategy 评估失败：%s" % exc) from exc


__all__ = ["PineStrategyError", "PineStrategyEngine", "evaluate_strategy"]
