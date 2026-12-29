"""事件驱动回测引擎。

设计要点（与 docs/contracts.md §5.1 一一对应）
================================================
* **数据只来自 KlineDataSource**，绝不触碰交易所适配器；每个标的使用与 UI 图表相同的
  ``get_historical(symbol, timeframe, limit=bars)``。
* **无未来函数**：第 i 根 K 线开盘只使用第 i-1 根收盘后已确定的因子信号
  （``FactorEngine.evaluate_bar(scheme, series, i-1)``）。因子序列本身也只用历史数据。
* **同一根 bar 的处理顺序**：先按开盘价处理离场 / 反手 / 入场（信号），再对仍持有的
  仓位（包括刚在开盘建立的仓位）用 high/low 检查止损止盈；同 bar 同时触及止损与止盈时
  **先止损**（保守）。开盘已越过止损/止盈价时按开盘价成交。
* **资金模型与 Paper 一致**：``balance`` 为已实现后钱包余额，开/平仓手续费从 balance 扣；
  持仓保证金 = 名义/leverage；``equity = balance + unrealized``；``available = equity - margin``。
* **风控全程参与**：每个新开仓前 ``RiskManager.check_order``（当前权益/可用/标记价/同标的
  持仓），通过后 ``register_order``；权益变化时 ``update_equity``；每笔平仓（含止损、反手、
  到期）后 ``on_trade_closed(pnl)``。``halted`` 后只允许平仓 / 止损止盈，不再开新仓。
* 交易 ``pnl`` 为**净盈亏**（已扣开仓费与平仓费），``pnl_pct`` 为相对开仓名义的收益率；
  ``risk.on_trade_closed`` 接收同一净盈亏。``fees`` 为该笔交易的开仓费 + 平仓费。
* 反手拆成两笔交易：先按 ``exit_reason="reverse"`` 平旧仓，再尝试开反向仓（新仓独立风控）。
* ``allow_reversal=False`` 时，反向入场信号只平仓（``exit_reason="signal_exit"``）不开新仓。
* ``exit_reason`` 取值：``stop_loss`` / ``take_profit`` / ``reverse`` / ``signal_exit`` /
  ``end_of_data``。
* 日志策略（避免结果/日志过大）：``factors`` 在每个标的出现任意信号 flag 的 bar 以及每 50 根
  bar 记录一次完整取值；``signals`` 仅记录非 HOLD 信号；``orders`` 记录每笔成交；
  ``risk`` 记录风控拒绝与熔断；``backtest`` 记录开始/结束摘要。
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ..timeframes import TF_MS, is_valid_timeframe
from ..utils import new_id, now_ms, utc_iso
from . import metrics as metrics_mod

SIGNAL_FLAGS = ("long_entry", "short_entry", "long_exit", "short_exit")
FACTOR_LOG_EVERY = 50
MAX_WARNINGS = 200


class BacktestError(Exception):
    """回测统一异常（API 层转换为 JSON 错误，不泄漏堆栈）。"""

    def __init__(self, message: str, code: str = "BACKTEST_ERROR", details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"error": self.code, "message": self.message}
        if self.details is not None:
            out["details"] = self.details
        return out


class BacktestValidationError(BacktestError):
    def __init__(self, message: str = "回测参数校验失败", errors: Optional[List[str]] = None, code: str = "BACKTEST_INVALID") -> None:
        super().__init__(message, code=code, details={"errors": list(errors or [])})
        self.errors = list(errors or [])


def _round(value: float, digits: int = 6) -> float:
    try:
        out = round(float(value), digits)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(out) or math.isinf(out):
        return 0.0
    return out


def _clean_klines(rows: Any, limit: int) -> List[Dict[str, Any]]:
    """把数据源返回的 K 线规范为升序、去重、正价格的 dict 列表。不修改入参。"""
    by_time: Dict[int, Dict[str, Any]] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        try:
            t = int(row.get("time"))
            o = float(row.get("open"))
            h = float(row.get("high"))
            low = float(row.get("low"))
            c = float(row.get("close"))
            v = float(row.get("volume") or 0.0)
        except (TypeError, ValueError):
            continue
        if t <= 0 or o <= 0 or c <= 0 or h <= 0 or low <= 0:
            continue
        if math.isnan(o) or math.isnan(h) or math.isnan(low) or math.isnan(c):
            continue
        h = max(h, o, c)
        low = min(low, o, c)
        if low <= 0:
            low = min(o, c)
        by_time[t] = {"time": t, "open": o, "high": h, "low": low, "close": c, "volume": max(v, 0.0)}
    times = sorted(by_time)
    if limit and len(times) > limit:
        times = times[-int(limit):]
    return [by_time[t] for t in times]


class _Run:
    """一次回测运行的内部状态（每次 run 新建，天然线程安全）。"""

    def __init__(
        self,
        engine: "BacktestEngine",
        scheme: Dict[str, Any],
        run_symbols: List[str],
        timeframe: str,
        bars: int,
        source_id: str,
        klines: Dict[str, List[Dict[str, Any]]],
        series: Dict[str, Dict[str, List[Optional[float]]]],
        source_is_demo: bool,
        source_meta: Optional[Dict[str, Any]],
        RiskManager: Any,
        RiskError: Any,
        excluded_unfinished_bars: int = 0,
    ) -> None:
        self.engine = engine
        self.scheme = scheme
        self.run_symbols = run_symbols
        self.timeframe = timeframe
        self.bars_requested = bars
        self.source_id = source_id
        self.klines = klines
        self.series = series
        self.source_is_demo = source_is_demo
        self.source_meta = source_meta or {}
        self.RiskManager = RiskManager
        self.RiskError = RiskError
        self.excluded_unfinished_bars = int(excluded_unfinished_bars or 0)

        self.cfg = engine.effective_backtest_config()
        self.risk_cfg = dict(engine.risk_config or {})
        # 风控的保证金/名义金额规则需要 leverage；backtest.json 的 leverage 优先于 risk.json
        self.risk_cfg["leverage"] = max(float(self.cfg["leverage"]), 1e-9)
        self.logger = engine.logger
        self.meta = engine.symbol_meta
        self.initial_balance = float(self.cfg["initial_balance"])
        self.fee_rate = float(self.cfg["fee_rate"])
        self.slippage_bps = float(self.cfg["slippage_bps"])
        self.leverage = max(float(self.cfg["leverage"]), 1e-9)
        self.allow_reversal = bool(self.cfg["allow_reversal"])
        # 回测使用「模拟时钟」：以当前 bar 的开盘时间为准，使风控的 60s 频率限制在回测里
        # 对应模拟时间而非真实墙钟（否则几百根 bar 的快速回测会在 12 笔后被误判限频）。
        self._risk_clock_ms = 0
        try:
            self.risk = RiskManager(self.risk_cfg, logger=self.logger, clock=self._risk_clock_seconds)
        except TypeError:
            try:
                self.risk = RiskManager(self.risk_cfg, logger=self.logger, leverage=self.leverage)
            except TypeError:
                self.risk = RiskManager(self.risk_cfg, logger=self.logger)
        self.risk.start(self.initial_balance)

        self.balance = self.initial_balance
        self.positions: Dict[str, Dict[str, Any]] = {}
        self.last_close: Dict[str, float] = {}
        self.trades: List[Dict[str, Any]] = []
        self.markers: List[Dict[str, Any]] = []
        self.warnings: List[str] = []
        self.curve: List[Dict[str, Any]] = []
        self.equity_values: List[float] = []
        self.times: List[int] = []
        self.closes_by_symbol: Dict[str, Dict[int, float]] = {}
        self.index_by_symbol: Dict[str, Dict[int, int]] = {}
        self._halt_logged = False
        self._risk_reject_logged: Dict[str, int] = {}
        self._eval_error_symbols: set = set()
        self._factor_bars_logged = 0
        self._signal_count = 0
        self._order_count = 0
        # 观察到的最大回撤（包含盘中/开盘平仓时的权益）
        self._observed_peak = self.initial_balance
        self.max_drawdown_observed_pct = 0.0

        for sym in run_symbols:
            bars = klines[sym]
            self.index_by_symbol[sym] = {bar["time"]: idx for idx, bar in enumerate(bars)}
            self.closes_by_symbol[sym] = {bar["time"]: bar["close"] for bar in bars}

    # ------------------------------------------------------------------ 工具
    def _risk_clock_seconds(self) -> float:
        return float(self._risk_clock_ms) / 1000.0

    def _log(self, category: str, message: str, data: Optional[Dict[str, Any]] = None, level: str = "INFO") -> None:
        if self.logger is None:
            return
        try:
            self.logger.log(category, message, data, level)
        except Exception:
            pass

    def _warn(self, message: str, data: Optional[Dict[str, Any]] = None, *, log_category: str = "backtest", level: str = "WARNING") -> None:
        if len(self.warnings) < MAX_WARNINGS:
            self.warnings.append(message)
        elif len(self.warnings) == MAX_WARNINGS:
            self.warnings.append("警告数量过多，后续警告已省略（详见运行日志）")
        self._log(log_category, message, data, level)

    def _slip(self) -> float:
        return self.slippage_bps / 10000.0

    def _reject(self, exc: Any) -> Tuple[str, str]:
        code = str(getattr(exc, "code", "") or "RISK_REJECTED")
        message = str(getattr(exc, "message", "") or str(exc))
        return code, message

    # ------------------------------------------------------------------ 权益
    def _account(self, marks: Optional[Dict[str, float]] = None) -> Tuple[float, float, float, float]:
        """返回 (equity, available, margin_used, unrealized)。marks 缺省用 last_close。"""
        marks = marks or {}
        unrealized = 0.0
        margin_used = 0.0
        for sym, pos in self.positions.items():
            mark = marks.get(sym)
            if mark is None:
                mark = self.last_close.get(sym, pos["entry_price"])
            qty = pos["qty"]
            if pos["side"] == "long":
                unrealized += (mark - pos["entry_price"]) * qty
            else:
                unrealized += (pos["entry_price"] - mark) * qty
            margin_used += pos["margin"]
        equity = self.balance + unrealized
        available = equity - margin_used
        return equity, available, margin_used, unrealized

    def _observe_equity(self, equity: float) -> None:
        if equity > self._observed_peak:
            self._observed_peak = equity
        if self._observed_peak > 0:
            dd = (self._observed_peak - equity) / self._observed_peak * 100.0
            if dd > self.max_drawdown_observed_pct:
                self.max_drawdown_observed_pct = dd

    def _update_risk_equity(self, equity: float, marks: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        self._observe_equity(equity)
        snap: Dict[str, Any] = {}
        try:
            snap = self.risk.update_equity(equity) or {}
        except Exception as exc:  # 风控异常不应中断回测，但需记录
            self._log("risk", "更新权益时风控异常", {"error": str(exc)}, "ERROR")
        halted = bool(getattr(self.risk, "halted", False))
        if not halted:
            try:
                halted = bool((self.risk.snapshot() or {}).get("halted"))
            except Exception:
                pass
        if halted and not self._halt_logged:
            self._halt_logged = True
            info = self._risk_snapshot()
            code = info.get("halt_code") or "RISK_HALTED"
            reason = info.get("halt_reason") or "风控熔断"
            self._warn("风控熔断触发（%s）：%s；后续仅允许平仓/止损止盈" % (code, reason), {"halt_code": code, "halt_reason": reason, "equity": _round(equity, 4)}, log_category="risk")
        return snap

    def _risk_snapshot(self) -> Dict[str, Any]:
        try:
            snap = self.risk.snapshot()
            return dict(snap) if isinstance(snap, dict) else {}
        except Exception:
            return {}

    # ------------------------------------------------------------------ 日志
    def _factor_log(self, sym: str, idx: int, bar: Dict[str, Any], ev: Dict[str, Any]) -> None:
        flags = ev.get("flags") or {}
        action = str(ev.get("action") or "HOLD")
        any_flag = any(bool(flags.get(name)) for name in SIGNAL_FLAGS)
        if not any_flag and idx % FACTOR_LOG_EVERY != 0:
            return
        self._factor_bars_logged += 1
        self._log(
            "factors",
            "因子评估 %s %s" % (sym, self.timeframe),
            {
                "mode": "backtest",
                "symbol": sym,
                "timeframe": self.timeframe,
                "time": bar["time"],
                "price": bar["open"],
                "values": ev.get("values") or {},
                "flags": flags,
                "action": action,
                "reasons": ev.get("reasons") or [],
                "conflict": bool(ev.get("conflict")),
            },
            "INFO",
        )

    def _signal_log(self, sym: str, idx: int, bar: Dict[str, Any], ev: Dict[str, Any]) -> None:
        action = str(ev.get("action") or "HOLD")
        if action == "HOLD":
            return
        self._signal_count += 1
        self._log(
            "signals",
            "回测信号 %s %s %s" % (sym, self.timeframe, action),
            {
                "mode": "backtest",
                "symbol": sym,
                "timeframe": self.timeframe,
                "time": bar["time"],
                "price": bar["open"],
                "action": action,
                "flags": ev.get("flags") or {},
                "reasons": ev.get("reasons") or [],
                "conflict": bool(ev.get("conflict")),
            },
        )

    def _order_log(self, message: str, data: Dict[str, Any]) -> None:
        self._order_count += 1
        self._log("orders", message, data)

    # ------------------------------------------------------------------ 下单
    def _size_qty(self, sym: str, fill_price: float, equity: float) -> Optional[float]:
        """按 equity × position_size_pct 计算开仓数量（contract_size 向下取整）。"""
        meta = self.meta.get(sym) or {}
        cs = float(meta.get("contract_size") or 1.0)
        if cs <= 0:
            cs = 1.0
        min_lots = float(meta.get("min_lots") or 0.01)
        if min_lots <= 0:
            min_lots = 0.01
        pct = float(self.cfg.get("position_size_pct") or 0.0)
        cap = self.risk_cfg.get("max_order_notional")
        try:
            cap = float(cap) if cap is not None else float("inf")
        except (TypeError, ValueError):
            cap = float("inf")
        if cap <= 0:
            cap = float("inf")
        target = max(equity, 0.0) * pct / 100.0
        target = min(target, cap)
        if fill_price <= 0 or target <= 0:
            return None
        qty = math.floor(target / fill_price / cs + 1e-12) * cs
        min_qty = min_lots * cs
        if qty < min_qty:
            qty = min_qty
        min_notional = float(self.risk_cfg.get("min_order_notional") or 0.0)
        if min_notional > 0 and qty * fill_price < min_notional - 1e-9:
            needed = min_notional / fill_price
            qty = math.ceil(needed / cs - 1e-12) * cs
        qty = round(qty, 10)
        # 上限保护：名义（含滑点成交价）不得超过风控单笔限额；若最小手数都超过则跳过
        if qty * fill_price > cap + 1e-6:
            shrunk = math.floor(cap / fill_price / cs + 1e-12) * cs
            shrunk = round(shrunk, 10)
            if shrunk < min_qty - 1e-12 or (min_notional > 0 and shrunk * fill_price < min_notional - 1e-9):
                return None
            qty = shrunk
        if qty <= 0:
            return None
        return qty

    def _open_position(
        self,
        sym: str,
        side: str,
        idx: int,
        ev: Dict[str, Any],
        marks: Optional[Dict[str, float]],
        trigger_reason: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        bar = self.klines[sym][idx]
        ref = float(bar["open"])
        slip = self._slip()
        is_long = side == "long"
        fill_price = ref * (1.0 + slip) if is_long else ref * (1.0 - slip)
        if fill_price <= 0:
            return None
        equity, available, margin_used, unrealized = self._account(marks)
        qty = self._size_qty(sym, fill_price, equity)
        if qty is None:
            self._warn(
                "资金或名义不足，跳过开仓：%s %s（equity=%.2f，价格=%.6f）" % (sym, side, equity, fill_price),
                {"symbol": sym, "side": side, "equity": _round(equity, 4), "price": _round(fill_price, 8), "time": bar["time"]},
                log_category="risk",
            )
            return None
        req = {
            "symbol": sym,
            "side": "buy" if is_long else "sell",
            "order_type": "market",
            "qty": qty,
            "price": fill_price,
            "reduce_only": False,
            "position_side": None,
            "source": "strategy",
            "reason": trigger_reason or ("long_entry" if is_long else "short_entry"),
            "leverage": self.leverage,
        }
        try:
            self.risk.check_order(req, equity=equity, available=available, mark_price=fill_price, position_qty=0.0, open_orders=[], leverage=self.leverage)
        except self.RiskError as exc:
            code, message = self._reject(exc)
            key = sym + ":" + code
            self._risk_reject_logged[key] = self._risk_reject_logged.get(key, 0) + 1
            if self._risk_reject_logged[key] <= 3:
                self._warn(
                    "风控拒绝开仓：%s %s（%s）%s" % (sym, side, code, message),
                    {"symbol": sym, "side": side, "code": code, "message": message, "time": bar["time"], "qty": qty, "price": _round(fill_price, 8)},
                    log_category="risk",
                )
            else:
                self._log("risk", "风控拒绝开仓", {"symbol": sym, "side": side, "code": code, "message": message, "time": bar["time"]}, "WARNING")
            return None
        except Exception as exc:  # 防御：风控实现异常时不让回测崩溃
            if hasattr(exc, "code"):
                code, message = self._reject(exc)
                self._warn("风控拒绝开仓：%s %s（%s）%s" % (sym, side, code, message), {"symbol": sym, "side": side, "code": code, "time": bar["time"]}, log_category="risk")
                return None
            raise
        try:
            self.risk.register_order(req)
        except Exception as exc:
            self._log("risk", "登记开仓订单时风控异常", {"symbol": sym, "error": str(exc)}, "ERROR")
        fee = fill_price * qty * self.fee_rate
        self.balance -= fee
        meta = self.meta.get(sym) or {}
        cs = float(meta.get("contract_size") or 1.0) or 1.0
        pos = {
            "symbol": sym,
            "side": side,
            "qty": qty,
            "lots": round(qty / cs, 8),
            "entry_price": fill_price,
            "entry_index": idx,
            "entry_time": bar["time"],
            "entry_fee": fee,
            "margin": fill_price * qty / self.leverage,
            "contract_size": cs,
            "leverage": self.leverage,
            "opened_at": bar["time"],
        }
        self.positions[sym] = pos
        flags = ev.get("flags") or {}
        reasons = list(ev.get("reasons") or [])
        flag_name = "long_entry" if is_long else "short_entry"
        marker_reason = trigger_reason or ("; ".join(reasons) if reasons else flag_name)
        action = "BUY" if is_long else "SELL"
        self.markers.append({
            "time": bar["time"],
            "price": _round(fill_price, 8),
            "action": action,
            "reason": marker_reason,
            "symbol": sym,
        })
        self._order_log(
            "回测%s %s %s @ %.6f" % ("开多" if is_long else "开空", sym, "买入" if is_long else "卖出", fill_price),
            {
                "mode": "backtest",
                "symbol": sym,
                "side": "buy" if is_long else "sell",
                "position_side": side,
                "action": "open_long" if is_long else "open_short",
                "order_type": "market",
                "qty": _round(qty, 10),
                "lots": round(qty / cs, 8),
                "price": _round(fill_price, 8),
                "fee": _round(fee, 8),
                "time": bar["time"],
                "reason": flag_name,
                "flags": flags,
            },
        )
        return pos

    def _close_position(
        self,
        pos: Dict[str, Any],
        exit_index: int,
        exit_time: int,
        exit_reason: str,
        ref_price: float,
        ev: Optional[Dict[str, Any]] = None,
        marks: Optional[Dict[str, float]] = None,
        *,
        include_reasons: bool = True,
    ) -> Optional[Dict[str, Any]]:
        sym = pos["symbol"]
        is_long = pos["side"] == "long"
        slip = self._slip()
        exit_price = float(ref_price) * (1.0 - slip) if is_long else float(ref_price) * (1.0 + slip)
        qty = float(pos["qty"])
        entry_price = float(pos["entry_price"])
        gross = (exit_price - entry_price) * qty if is_long else (entry_price - exit_price) * qty
        entry_fee = float(pos.get("entry_fee") or 0.0)
        exit_fee = exit_price * qty * self.fee_rate
        net = gross - entry_fee - exit_fee
        self.balance += gross - exit_fee
        self.positions.pop(sym, None)
        entry_notional = entry_price * qty
        cs = float(pos.get("contract_size") or 1.0) or 1.0
        trade = {
            "id": new_id("tr"),
            "symbol": sym,
            "side": pos["side"],
            "entry_time": int(pos["entry_time"]),
            "exit_time": int(exit_time),
            "entry_price": _round(entry_price, 8),
            "exit_price": _round(exit_price, 8),
            "qty": _round(qty, 10),
            "lots": round(qty / cs, 8),
            "pnl": _round(net, 8),
            "pnl_pct": _round(net / entry_notional * 100.0, 4) if entry_notional > 0 else 0.0,
            "fees": _round(entry_fee + exit_fee, 8),
            "exit_reason": exit_reason,
            "bars_held": int(max(0, exit_index - int(pos["entry_index"]))),
            "gross_pnl": _round(gross, 8),
            "entry_fee": _round(entry_fee, 8),
            "exit_fee": _round(exit_fee, 8),
            "leverage": self.leverage,
        }
        self.trades.append(trade)
        # 平仓标记
        reasons = list((ev or {}).get("reasons") or [])
        marker_reason = exit_reason
        if include_reasons and reasons and exit_reason in ("signal_exit", "reverse"):
            marker_reason = exit_reason + ": " + "; ".join(reasons)
        self.markers.append({
            "time": int(exit_time),
            "price": _round(exit_price, 8),
            "action": "EXIT_LONG" if is_long else "EXIT_SHORT",
            "reason": marker_reason,
            "symbol": sym,
        })
        self._order_log(
            "回测%s %s %s @ %.6f，净盈亏 %.4f（%s）" % ("平多" if is_long else "平空", sym, "卖出" if is_long else "买入", exit_price, net, exit_reason),
            {
                "mode": "backtest",
                "symbol": sym,
                "side": "sell" if is_long else "buy",
                "position_side": pos["side"],
                "action": "close_long" if is_long else "close_short",
                "order_type": "market",
                "qty": _round(qty, 10),
                "lots": round(qty / cs, 8),
                "price": _round(exit_price, 8),
                "fee": _round(exit_fee, 8),
                "pnl": _round(net, 8),
                "time": int(exit_time),
                "reason": exit_reason,
            },
        )
        # 平仓后风控：连亏计数 / 权益回撤
        try:
            self.risk.on_trade_closed(net)
        except Exception as exc:
            self._log("risk", "风控记录平仓盈亏异常", {"symbol": sym, "error": str(exc)}, "ERROR")
        try:
            equity_after, _avail, _margin, _unrl = self._account(marks)
            self._update_risk_equity(equity_after, marks)
        except Exception:
            pass
        return trade

    # ------------------------------------------------------------------ 信号
    def _handle_signals(self, sym: str, idx: int, bar: Dict[str, Any], ev: Dict[str, Any], open_marks: Dict[str, float]) -> None:
        flags = ev.get("flags") or {}
        long_entry = bool(flags.get("long_entry"))
        short_entry = bool(flags.get("short_entry"))
        long_exit = bool(flags.get("long_exit"))
        short_exit = bool(flags.get("short_exit"))
        conflict = long_entry and short_entry
        pos = self.positions.get(sym)
        handled_entries = conflict
        t = bar["time"]
        open_px = float(bar["open"])

        if pos is not None:
            is_long = pos["side"] == "long"
            opposite = short_entry if is_long else long_entry
            same_exit = long_exit if is_long else short_exit
            same_entry = long_entry if is_long else short_entry
            if opposite and not conflict:
                # 反向入场：反手或仅平仓
                handled_entries = True
                if self.allow_reversal:
                    self._close_position(pos, idx, t, "reverse", open_px, ev, open_marks)
                    new_side = "short" if is_long else "long"
                    trigger = "short_entry" if new_side == "short" else "long_entry"
                    self._open_position(sym, new_side, idx, ev, open_marks, trigger_reason=trigger)
                else:
                    self._close_position(pos, idx, t, "signal_exit", open_px, ev, open_marks)
            elif same_exit:
                self._close_position(pos, idx, t, "signal_exit", open_px, ev, open_marks)
            # 持多时 long_entry / 持空时 short_entry 忽略（不加仓）；opposite 且 conflict 时忽略
            # Python 不需要 same_entry 变量，保留仅为可读性
            _ = same_entry
        elif conflict:
            handled_entries = True

        # 先离场、再入场：此时若已空仓且没有在本 bar 处理过入场，则按信号开仓
        if sym not in self.positions and not handled_entries:
            if long_entry and not short_entry:
                self._open_position(sym, "long", idx, ev, open_marks, trigger_reason="long_entry")
            elif short_entry and not long_entry:
                self._open_position(sym, "short", idx, ev, open_marks, trigger_reason="short_entry")

    def _check_protective(self, sym: str, idx: int, bar: Dict[str, Any]) -> None:
        pos = self.positions.get(sym)
        if pos is None:
            return
        is_long = pos["side"] == "long"
        # 用极值喂给风控的 check_stop_loss / check_take_profit（与实盘同一套百分比与开关）
        sl_probe = bar["low"] if is_long else bar["high"]
        tp_probe = bar["high"] if is_long else bar["low"]
        try:
            sl_hit = bool(self.risk.check_stop_loss(pos, sl_probe))
            tp_hit = bool(self.risk.check_take_profit(pos, tp_probe))
        except Exception as exc:
            self._log("risk", "检查止损止盈异常", {"symbol": sym, "error": str(exc)}, "ERROR")
            return
        if not sl_hit and not tp_hit:
            return
        entry = float(pos["entry_price"])
        sl_pct = float(self.risk_cfg.get("stop_loss_pct") or 0.0)
        tp_pct = float(self.risk_cfg.get("take_profit_pct") or 0.0)
        open_px = float(bar["open"])
        # 同 bar 同时满足：优先止损
        if sl_hit:
            if is_long:
                stop_level = entry * (1.0 - sl_pct / 100.0)
                ref = open_px if open_px <= stop_level else stop_level
            else:
                stop_level = entry * (1.0 + sl_pct / 100.0)
                ref = open_px if open_px >= stop_level else stop_level
            self._close_position(pos, idx, bar["time"], "stop_loss", ref, None, None, include_reasons=False)
        elif tp_hit:
            if is_long:
                tp_level = entry * (1.0 + tp_pct / 100.0)
                ref = open_px if open_px >= tp_level else tp_level
            else:
                tp_level = entry * (1.0 - tp_pct / 100.0)
                ref = open_px if open_px <= tp_level else tp_level
            self._close_position(pos, idx, bar["time"], "take_profit", ref, None, None, include_reasons=False)

    # ------------------------------------------------------------------ 主循环
    def run(self) -> Dict[str, Any]:
        t_start = now_ms()
        started_iso = utc_iso(t_start)
        times = sorted({bar["time"] for bars in self.klines.values() for bar in bars})
        self.times = times
        if times:
            self._risk_clock_ms = int(times[0])
        benchmark = metrics_mod.benchmark_curve(times, self.closes_by_symbol, self.initial_balance)
        self._log(
            "backtest",
            "回测开始：%s（%s，%s，%d 根，%d 标的，数据源 %s）" % (
                self.scheme.get("name") or self.scheme.get("id") or "方案",
                self.timeframe,
                "合成演示数据" if self.source_is_demo else "本地/外部数据",
                len(times),
                len(self.run_symbols),
                self.source_id,
            ),
            {
                "scheme_id": self.scheme.get("id"),
                "symbols": list(self.run_symbols),
                "timeframe": self.timeframe,
                "bars": len(times),
                "source": self.source_id,
                "source_is_demo": self.source_is_demo,
                "mode": "backtest",
            },
        )

        for time_idx, t in enumerate(times):
            # 风控「模拟时钟」推进到当前 bar 开盘时间（用于 60s 频率限制）
            self._risk_clock_ms = int(t)
            # 本 bar 的开盘标记价（所有在此时间有 bar 且非首根的标的）
            open_marks: Dict[str, float] = {}
            for sym in self.run_symbols:
                idx = self.index_by_symbol[sym].get(t)
                if idx is not None and idx >= 1:
                    open_marks[sym] = float(self.klines[sym][idx]["open"])

            for sym in self.run_symbols:
                idx = self.index_by_symbol[sym].get(t)
                if idx is None:
                    continue
                bar = self.klines[sym][idx]
                ev: Optional[Dict[str, Any]] = None
                if idx >= 1:
                    try:
                        ev = self.engine.factor_engine.evaluate_bar(self.scheme, self.series[sym], idx - 1) or {}
                    except Exception as exc:
                        if sym not in self._eval_error_symbols:
                            self._eval_error_symbols.add(sym)
                            self._warn("因子评估失败，标的 %s 后续按无信号处理：%s" % (sym, exc), {"symbol": sym, "error": str(exc)}, log_category="errors", level="ERROR")
                        ev = {}
                    self._factor_log(sym, idx, bar, ev)
                    self._signal_log(sym, idx, bar, ev)
                    self._handle_signals(sym, idx, bar, ev, open_marks)
                if sym in self.positions:
                    self._check_protective(sym, idx, bar)
                self.last_close[sym] = float(bar["close"])

            # 收盘权益（按 close 标记）
            equity = self._account(None)[0]
            self._observe_equity(equity)
            peak = self._curve_peak if hasattr(self, "_curve_peak") else self.initial_balance
            peak = max(peak, equity)
            self._curve_peak = peak
            dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
            self.equity_values.append(equity)
            self.curve.append({
                "time": int(t),
                "equity": _round(equity, 4),
                "drawdown_pct": _round(dd, 4),
                "benchmark": _round(benchmark[time_idx], 4),
            })
            self._update_risk_equity(equity, None)

        # 到期平仓：按各标的最新收盘价市价平掉剩余持仓
        for sym in list(self.run_symbols):
            pos = self.positions.get(sym)
            if pos is None:
                continue
            bars = self.klines[sym]
            last_bar = bars[-1]
            last_idx = self.index_by_symbol[sym][last_bar["time"]]
            self._close_position(
                pos,
                last_idx,
                last_bar["time"],
                "end_of_data",
                float(last_bar["close"]),
                None,
                None,
                include_reasons=False,
            )

        # 修正最后一个权益点（到期平仓后已无持仓，权益 = balance）
        final_equity = float(self.balance)
        if self.curve:
            self.equity_values[-1] = final_equity
            self.curve[-1]["equity"] = _round(final_equity, 4)
            prev_peak = max(self.equity_values[:-1]) if len(self.equity_values) > 1 else self.initial_balance
            peak_final = max(prev_peak, final_equity)
            dd_final = (peak_final - final_equity) / peak_final * 100.0 if peak_final > 0 else 0.0
            self.curve[-1]["drawdown_pct"] = _round(dd_final, 4)
            try:
                self.risk.update_equity(final_equity)
            except Exception:
                pass
            self._observe_equity(final_equity)

        t_end = now_ms()
        finished_iso = utc_iso(t_end)
        risk_snap = self._risk_snapshot()
        risk_halted = bool(risk_snap.get("halted")) or bool(self._halt_logged)
        halt_code = risk_snap.get("halt_code") if risk_halted else None
        if risk_halted and not halt_code:
            halt_code = "RISK_HALTED"
        halt_message = risk_snap.get("halt_reason") if risk_halted else None

        equity_values_for_metrics = list(self.equity_values)
        curve_dd, _, _ = metrics_mod.max_drawdown(equity_values_for_metrics)
        max_dd = max(curve_dd, self.max_drawdown_observed_pct)
        trade_metrics = metrics_mod.build_trade_metrics(self.trades)
        net_profit = final_equity - self.initial_balance
        total_return_pct = net_profit / self.initial_balance * 100.0 if self.initial_balance else 0.0
        span_ms = (times[-1] - times[0]) if len(times) >= 2 else 0
        period_days = (span_ms / 86400000.0) if span_ms > 0 else 0.0
        annualized_return = metrics_mod.annualized_return_pct(self.initial_balance, final_equity, span_ms)
        bench_end = float(benchmark[-1]) if benchmark else self.initial_balance
        benchmark_return_pct = (bench_end / self.initial_balance - 1.0) * 100.0 if self.initial_balance else 0.0
        sharpe = metrics_mod.compute_sharpe(equity_values_for_metrics, self.timeframe, float(self.cfg.get("risk_free_rate") or 0.0))

        metrics = {
            "initial_balance": _round(self.initial_balance, 4),
            "final_equity": _round(final_equity, 4),
            "net_profit": _round(net_profit, 4),
            "total_return_pct": _round(total_return_pct, 4),
            "annualized_return_pct": (round(float(annualized_return), 4) if annualized_return is not None else None),
            "period_days": _round(period_days, 4),
            "max_drawdown_pct": _round(max_dd, 4),
            "sharpe": _round(sharpe, 4),
            "win_rate_pct": trade_metrics["win_rate_pct"],
            "profit_factor": trade_metrics["profit_factor"],
            "total_trades": trade_metrics["total_trades"],
            "winning_trades": trade_metrics["winning_trades"],
            "losing_trades": trade_metrics["losing_trades"],
            "total_fees": trade_metrics["total_fees"],
            "avg_trade_pnl": trade_metrics["avg_trade_pnl"],
            "avg_bars_held": trade_metrics["avg_bars_held"],
            "long_trades": trade_metrics["long_trades"],
            "short_trades": trade_metrics["short_trades"],
            "long_profit": trade_metrics["long_profit"],
            "short_profit": trade_metrics["short_profit"],
            "long_winning_trades": trade_metrics["long_winning_trades"],
            "short_winning_trades": trade_metrics["short_winning_trades"],
            "long_win_rate_pct": trade_metrics["long_win_rate_pct"],
            "short_win_rate_pct": trade_metrics["short_win_rate_pct"],
            "risk_halted": bool(risk_halted),
            "halt_reason": halt_code,
            "benchmark_return_pct": _round(benchmark_return_pct, 4),
        }

        max_points = int(self.cfg.get("max_equity_points") or 400)
        curve_out = metrics_mod.downsample_curve(self.curve, max_points)
        result_id = new_id("bt")
        result = {
            "result_id": result_id,
            "scheme_id": self.scheme.get("id"),
            "scheme_name": self.scheme.get("name") or self.scheme.get("id"),
            "created_at": finished_iso,
            "created_at_ms": t_end,
            "started_at": started_iso,
            "finished_at": finished_iso,
            "duration_ms": int(t_end - t_start),
            "symbols": list(self.run_symbols),
            "timeframe": self.timeframe,
            "bars": int(self.bars_requested),
            "source": self.source_id,
            "source_display_name": str(self.source_meta.get("display_name") or self.source_id),
            "source_is_demo": bool(self.source_is_demo),
            "config": {
                "initial_balance": self.initial_balance,
                "fee_rate": self.fee_rate,
                "slippage_bps": self.slippage_bps,
                "position_size_pct": float(self.cfg.get("position_size_pct") or 0.0),
                "leverage": self.leverage,
                "stop_loss_pct": float(self.risk_cfg.get("stop_loss_pct") or 0.0),
                "take_profit_pct": float(self.risk_cfg.get("take_profit_pct") or 0.0),
                "allow_reversal": bool(self.allow_reversal),
            },
            "metrics": metrics,
            "equity_curve": curve_out,
            "trades": self.trades,
            "markers": self.markers,
            "risk": risk_snap,
            "warnings": self.warnings,
            "excluded_unfinished_bars": int(self.excluded_unfinished_bars),
        }
        self._log(
            "backtest",
            "回测完成：%s，收益 %.2f%%，年化 %s，多仓盈利 %.2f，空仓盈利 %.2f，最大回撤 %.2f%%，交易 %d 笔，耗时 %dms" % (
                self.scheme.get("name") or self.scheme.get("id") or "方案",
                metrics["total_return_pct"],
                ("%.2f%%" % metrics["annualized_return_pct"]) if metrics.get("annualized_return_pct") is not None else "—",
                metrics.get("long_profit", 0.0),
                metrics.get("short_profit", 0.0),
                metrics["max_drawdown_pct"],
                metrics["total_trades"],
                result["duration_ms"],
            ),
            {
                "mode": "backtest",
                "result_id": result_id,
                "scheme_id": self.scheme.get("id"),
                "metrics": metrics,
                "trades": len(self.trades),
                "markers": len(self.markers),
                "equity_points": len(curve_out),
                "warnings": len(self.warnings),
            },
        )
        flush = getattr(self.logger, "flush", None)
        if callable(flush):
            try:
                flush()
            except Exception:
                pass
        return result


class BacktestEngine:
    """事件驱动回测引擎（无未来函数、风控全程参与、多标的共享资金）。

    典型用法::

        engine = BacktestEngine(data_registry, factor_engine, risk_config, backtest_config,
                                data_config, symbols, logger=logger, data_dir=paths.data_dir,
                                live_config=live_config)
        result = engine.run(scheme, timeframe="5m", bars=600)
    """

    def __init__(
        self,
        data_registry: Any = None,
        factor_engine: Any = None,
        risk_config: Optional[Dict[str, Any]] = None,
        backtest_config: Optional[Dict[str, Any]] = None,
        data_config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        logger: Any = None,
        data_dir: Any = None,
        live_config: Optional[Dict[str, Any]] = None,
        allow_reversal: Optional[bool] = None,
    ) -> None:
        self.data_registry = data_registry
        self.factor_engine = factor_engine
        self.risk_config: Dict[str, Any] = dict(risk_config or {})
        self.backtest_config: Dict[str, Any] = dict(backtest_config or {})
        self.data_config: Dict[str, Any] = dict(data_config or {})
        self.symbols: List[Dict[str, Any]] = [dict(row) for row in (symbols or []) if isinstance(row, dict)]
        self.symbol_meta: Dict[str, Dict[str, Any]] = {row["symbol"]: row for row in self.symbols if row.get("symbol")}
        self.logger = logger
        self.data_dir = data_dir
        self.live_config: Dict[str, Any] = dict(live_config or {})
        self.allow_reversal_override = allow_reversal
        # v4.5：回测行情缓存（按 source/symbol/tf/bars 缓存已清洗 K 线，默认 300s），
        # 重复运行同一范围回测时跳过网络取数（OKX 全量分页/16k 拉取是主要耗时之一）。
        self._history_cache: Dict[Tuple[str, str, str, int], Tuple[float, List[Dict[str, Any]]]] = {}
        self._history_cache_lock = threading.RLock()
        self._history_cache_ttl = max(0.0, float((backtest_config or {}).get("history_cache_ttl_sec", 300.0) or 0.0)) if isinstance(backtest_config, dict) else 300.0

    # ------------------------------------------------------------------ 配置解析
    def effective_backtest_config(self, allow_reversal: Optional[bool] = None) -> Dict[str, Any]:
        bt = dict(self.backtest_config or {})
        cfg: Dict[str, Any] = {
            "initial_balance": float(bt.get("initial_balance", 100000.0) or 0.0),
            "fee_rate": float(bt.get("fee_rate", 0.0005) or 0.0),
            "slippage_bps": float(bt.get("slippage_bps", 2.0) or 0.0),
            "position_size_pct": float(bt.get("position_size_pct", 25.0) or 0.0),
            "leverage": max(float(bt.get("leverage", 5.0) or 1.0), 1e-9),
            "bars": int(bt.get("bars", 600) or 600),
            "default_timeframe": str(bt.get("default_timeframe") or "5m"),
            "source": bt.get("source"),
            "max_equity_points": int(bt.get("max_equity_points", 400) or 400),
            "risk_free_rate": float(bt.get("risk_free_rate", 0.0) or 0.0),
        }
        if allow_reversal is not None:
            allow = bool(allow_reversal)
        elif self.allow_reversal_override is not None:
            allow = bool(self.allow_reversal_override)
        elif "allow_reversal" in bt:
            allow = bool(bt.get("allow_reversal"))
        else:
            strategy = (self.live_config or {}).get("strategy") or {}
            allow = bool(strategy.get("allow_reversal", True))
        cfg["allow_reversal"] = allow
        return cfg

    # ------------------------------------------------------------------ 数据加载
    def _create_source(self, source_id: str, source_conf: Dict[str, Any]) -> Any:
        if self.data_registry is None:
            raise BacktestError("数据源注册表未初始化", code="DATA_SOURCE_UNAVAILABLE")
        create = getattr(self.data_registry, "create", None)
        if create is None:
            raise BacktestError("数据源注册表缺少 create 方法", code="DATA_SOURCE_UNAVAILABLE")
        kwargs = {"symbols": self.symbols, "data_dir": self.data_dir}
        try:
            return create(source_id, source_conf, **kwargs)
        except TypeError:
            # 兼容更早的签名：create(source_id, config[, symbols, data_dir])
            try:
                return create(source_id, source_conf, self.symbols, self.data_dir)
            except TypeError:
                return create(source_id, source_conf)

    # ------------------------------------------------------------------ 运行
    def run(
        self,
        scheme: Dict[str, Any],
        symbols: Optional[List[str]] = None,
        timeframe: Optional[str] = None,
        bars: Optional[int] = None,
        source_id: Optional[str] = None,
        allow_reversal: Optional[bool] = None,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        cache_only: bool = False,
        preloaded: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if preloaded is not None:
            # 预加载模式只复用行情，不创建数据源；保留 run 的调用便利性。
            return self.run_preloaded(
                scheme,
                preloaded,
                symbols=symbols,
                timeframe=timeframe,
                bars=bars,
                allow_reversal=allow_reversal,
            )
        if not isinstance(scheme, dict):
            raise BacktestValidationError("方案必须是 JSON 对象", ["方案格式错误"])
        if self.factor_engine is None:
            raise BacktestError("因子引擎未初始化", code="FACTOR_ENGINE_UNAVAILABLE")
        cfg = self.effective_backtest_config(allow_reversal)

        # ---- 方案校验
        known_symbols = [row["symbol"] for row in self.symbols if row.get("symbol")]
        validate = getattr(self.factor_engine, "validate_scheme", None)
        if callable(validate):
            try:
                errors = validate(scheme, known_symbols or None)
            except TypeError:
                errors = validate(scheme)
            except Exception as exc:
                raise BacktestError("方案校验异常：%s" % exc, code="SCHEME_INVALID") from exc
            if errors:
                raise BacktestValidationError("方案校验未通过", list(errors), code="SCHEME_INVALID")

        # ---- 参数
        run_symbols, skipped_unknown = self._resolve_run_symbols(scheme, symbols)
        history_args = self._resolve_history_args(scheme, timeframe, bars, start_ms, end_ms)
        tf = history_args["timeframe"]
        bars_arg = history_args["bars"]

        # ---- 数据源（load_history 与普通 run 共用同一取数/缓存实现）
        data_cfg = self.data_config or {}
        source = source_id or cfg.get("source") or data_cfg.get("active") or "synthetic"
        source = str(source)
        loaded = self._fetch_history(
            run_symbols=run_symbols,
            skipped_unknown=skipped_unknown,
            timeframe=tf,
            bars=bars_arg,
            source=source,
            cache_only=cache_only,
            range_mode=history_args["range_mode"],
            range_start=history_args["range_start"],
            range_end=history_args["range_end"],
            range_fetch_limit=history_args["range_fetch_limit"],
        )
        return self._run_with_history(
            scheme,
            run_symbols=run_symbols,
            timeframe=tf,
            source_id=source,
            klines=loaded["klines"],
            source_is_demo=loaded["source_is_demo"],
            source_meta=loaded["source_meta"],
            excluded_unfinished_bars=loaded["excluded_unfinished_bars"],
            warnings=loaded["warnings"],
            fetch_errors=loaded["fetch_errors"],
        )

    def _resolve_run_symbols(self, scheme: Dict[str, Any], symbols: Optional[List[str]]) -> Tuple[List[str], List[str]]:
        known_symbols = [row["symbol"] for row in self.symbols if row.get("symbol")]
        run_symbols: List[str] = []
        wanted = list(symbols) if symbols else list(scheme.get("symbols") or [])
        if not wanted:
            wanted = list(known_symbols)
        for sym in wanted:
            if not sym or sym in run_symbols:
                continue
            run_symbols.append(str(sym))
        if not run_symbols:
            raise BacktestValidationError("没有可回测的标的", ["请至少选择一个标的"])
        if not known_symbols:
            for sym in run_symbols:
                self.symbol_meta.setdefault(sym, {"symbol": sym, "contract_size": 1.0, "min_lots": 0.01})
        skipped_unknown = [sym for sym in run_symbols if sym not in self.symbol_meta]
        if skipped_unknown:
            run_symbols = [sym for sym in run_symbols if sym in self.symbol_meta]
            if not run_symbols:
                raise BacktestValidationError("所选标的均不存在", ["未知标的: " + ", ".join(skipped_unknown)])
        return run_symbols, skipped_unknown

    def _resolve_history_args(
        self,
        scheme: Dict[str, Any],
        timeframe: Optional[str],
        bars: Optional[int],
        start_ms: Optional[int],
        end_ms: Optional[int],
    ) -> Dict[str, Any]:
        cfg = self.effective_backtest_config()
        tf = str(timeframe or scheme.get("timeframe") or cfg.get("default_timeframe") or "5m")
        if not is_valid_timeframe(tf):
            raise BacktestValidationError("不支持的周期: %s" % tf, ["timeframe 必须为 %s 之一" % ", ".join(TF_MS.keys())])
        range_mode = start_ms is not None or end_ms is not None
        if range_mode and (start_ms is None or end_ms is None):
            raise BacktestValidationError("时间区间需要同时提供开始与结束时间", ["start_ms 与 end_ms 必须同时提供"])
        range_start = range_end = 0
        range_fetch_limit = bars
        if range_mode:
            try:
                range_start = int(start_ms)  # type: ignore[arg-type]
                range_end = int(end_ms)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                raise BacktestValidationError("时间区间格式非法", ["start_ms/end_ms 必须为毫秒时间戳"])
            if range_end <= range_start:
                raise BacktestValidationError("结束时间必须晚于开始时间", ["end_ms 必须大于 start_ms"])
            tf_ms = int(TF_MS[tf])
            closed_upper = min(range_end, now_ms() - tf_ms)
            expected_bars = int((closed_upper - range_start) // tf_ms) + 1 if closed_upper >= range_start else 0
            if expected_bars > 16000:
                raise BacktestValidationError(
                    "所选时间区间约 %d 根 K 线，超过回测上限 16000 根" % expected_bars,
                    ["请缩短时间区间或选择更大的周期（上限 16000 根）"],
                )
            if expected_bars < 10:
                raise BacktestValidationError(
                    "所选时间区间不足 10 根 K 线（约 %d 根）" % expected_bars,
                    ["请扩大时间区间或选择更小的周期"],
                )
            try:
                range_fetch_limit = min(16010, max(int(bars or 0), int(expected_bars) + 3))
            except (TypeError, ValueError):
                range_fetch_limit = min(16010, int(expected_bars) + 3)
        bars_arg = bars if bars is not None else cfg.get("bars", 600)
        try:
            bars_arg = int(bars_arg)
        except (TypeError, ValueError):
            raise BacktestValidationError("bars 必须为整数", ["bars 参数非法"])
        if range_mode:
            if bars_arg < 10 or bars_arg > 16010:
                raise BacktestValidationError("区间取数 bars 非法（10–16010）", ["区间 bars 参数非法"])
        elif bars_arg < 10 or bars_arg > 16000:
            raise BacktestValidationError("bars 必须在 10–16000 之间", ["bars 必须在 10–16000 之间"])
        return {
            "timeframe": tf,
            "bars": bars_arg,
            "range_mode": range_mode,
            "range_start": range_start,
            "range_end": range_end,
            "range_fetch_limit": range_fetch_limit,
        }

    def load_history(
        self,
        symbols: Optional[List[str]] = None,
        timeframe: Optional[str] = None,
        bars: Optional[int] = None,
        source_id: Optional[str] = None,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        cache_only: bool = False,
        scheme: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """只加载并清洗行情，供多次参数寻优复用。

        ``klines`` 是按标的索引的已收盘升序 K 线；:meth:`run_preloaded` 不会再次访问
        数据源。这里不计算因子序列，因为不同参数组合需要重新计算指标。
        """
        if scheme is not None and not isinstance(scheme, dict):
            raise BacktestValidationError("方案必须是 JSON 对象", ["方案格式错误"])
        scheme_ref = scheme or {"symbols": [], "timeframe": timeframe}
        cfg = self.effective_backtest_config()
        run_symbols, skipped_unknown = self._resolve_run_symbols(scheme_ref, symbols)
        args = self._resolve_history_args(scheme_ref, timeframe, bars, start_ms, end_ms)
        data_cfg = self.data_config or {}
        source = str(source_id or cfg.get("source") or data_cfg.get("active") or "synthetic")
        loaded = self._fetch_history(
            run_symbols=run_symbols,
            skipped_unknown=skipped_unknown,
            timeframe=args["timeframe"],
            bars=args["bars"],
            source=source,
            cache_only=cache_only,
            range_mode=args["range_mode"],
            range_start=args["range_start"],
            range_end=args["range_end"],
            range_fetch_limit=args["range_fetch_limit"],
        )
        return {
            "klines": loaded["klines"],
            "symbols": list(loaded["klines"].keys()),
            "timeframe": args["timeframe"],
            "bars": max((len(rows) for rows in loaded["klines"].values()), default=0),
            "requested_bars": args["bars"],
            "source": source,
            "source_display_name": loaded["source_meta"].get("display_name") or source,
            "source_is_demo": bool(loaded["source_is_demo"]),
            "excluded_unfinished_bars": int(loaded["excluded_unfinished_bars"]),
            "warnings": list(loaded["warnings"]),
            "fetch_errors": dict(loaded["fetch_errors"]),
            "cache_hits": int(loaded["cache_hits"]),
        }

    def run_preloaded(
        self,
        scheme: Dict[str, Any],
        preloaded: Dict[str, Any],
        symbols: Optional[List[str]] = None,
        timeframe: Optional[str] = None,
        bars: Optional[int] = None,
        allow_reversal: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """使用 :meth:`load_history` 的行情执行回测，不创建数据源。"""
        if not isinstance(scheme, dict):
            raise BacktestValidationError("方案必须是 JSON 对象", ["方案格式错误"])
        if self.factor_engine is None:
            raise BacktestError("因子引擎未初始化", code="FACTOR_ENGINE_UNAVAILABLE")
        if not isinstance(preloaded, dict) or not isinstance(preloaded.get("klines"), dict):
            raise BacktestValidationError("预加载行情格式错误", ["preloaded.klines 必须是对象"])
        known_symbols = [row["symbol"] for row in self.symbols if row.get("symbol")]
        validate = getattr(self.factor_engine, "validate_scheme", None)
        if callable(validate):
            try:
                errors = validate(scheme, known_symbols or None)
            except TypeError:
                errors = validate(scheme)
            except Exception as exc:
                raise BacktestError("方案校验异常：%s" % exc, code="SCHEME_INVALID") from exc
            if errors:
                raise BacktestValidationError("方案校验未通过", list(errors), code="SCHEME_INVALID")

        run_symbols, skipped_unknown = self._resolve_run_symbols(scheme, symbols)
        cfg = self.effective_backtest_config(allow_reversal)
        tf = str(timeframe or preloaded.get("timeframe") or scheme.get("timeframe") or cfg.get("default_timeframe") or "5m")
        if not is_valid_timeframe(tf):
            raise BacktestValidationError("不支持的周期: %s" % tf, ["timeframe 必须为 %s 之一" % ", ".join(TF_MS.keys())])
        preloaded_tf = preloaded.get("timeframe")
        if preloaded_tf and str(preloaded_tf) != tf:
            raise BacktestValidationError("预加载行情周期不匹配", ["preloaded.timeframe 与请求周期不一致"])
        klines: Dict[str, List[Dict[str, Any]]] = {}
        fetch_errors: Dict[str, str] = {}
        for sym in run_symbols:
            rows = preloaded["klines"].get(sym)
            if rows is None:
                fetch_errors[sym] = "预加载行情缺少该标的"
                continue
            cleaned = _clean_klines(rows, 0)
            if len(cleaned) < 2:
                fetch_errors[sym] = "预加载 K 线不足（%d 根）" % len(cleaned)
                continue
            klines[sym] = cleaned
        if not klines:
            detail = "; ".join("%s: %s" % item for item in fetch_errors.items())
            raise BacktestError("预加载行情不可用（%s）" % (detail or "数据源返回为空"), code="DATA_UNAVAILABLE", details={"errors": fetch_errors})

        warnings = list(preloaded.get("warnings") or [])
        if skipped_unknown:
            warnings.append("已忽略未知标的: " + ", ".join(skipped_unknown))
        for sym, err in fetch_errors.items():
            warnings.append("标的 %s 行情不可用，已跳过：%s" % (sym, err))
        source = str(preloaded.get("source") or cfg.get("source") or "synthetic")
        return self._run_with_history(
            scheme,
            run_symbols=run_symbols,
            timeframe=tf,
            source_id=source,
            klines=klines,
            source_is_demo=bool(preloaded.get("source_is_demo", False)),
            source_meta={"display_name": preloaded.get("source_display_name") or source},
            excluded_unfinished_bars=int(preloaded.get("excluded_unfinished_bars") or 0),
            warnings=warnings,
            fetch_errors=fetch_errors,
        )

    def _fetch_history(
        self,
        *,
        run_symbols: List[str],
        skipped_unknown: List[str],
        timeframe: str,
        bars: int,
        source: str,
        cache_only: bool,
        range_mode: bool,
        range_start: int,
        range_end: int,
        range_fetch_limit: Optional[int],
    ) -> Dict[str, Any]:
        data_cfg = self.data_config or {}
        sources = data_cfg.get("sources") or {}
        source_conf = dict(sources.get(source) or {}) if isinstance(sources, dict) else {}
        if cache_only:
            source_conf["cache_only"] = True
        warnings: List[str] = []
        if skipped_unknown:
            warnings.append("已忽略未知标的: " + ", ".join(skipped_unknown))
        ds = None
        try:
            ds = self._create_source(source, source_conf)
        except BacktestError:
            raise
        except Exception as exc:
            raise BacktestError("数据源 %s 不可用：%s" % (source, getattr(exc, "message", str(exc))), code="DATA_SOURCE_ERROR") from exc

        source_is_demo = bool(
            getattr(ds, "is_demo", False)
            or source_conf.get("is_demo", False)
            or source == "synthetic"
        )
        klines: Dict[str, List[Dict[str, Any]]] = {}
        fetch_errors: Dict[str, str] = {}
        cache_hits = 0
        excluded_unfinished = 0
        fetch_now_ms = now_ms()
        try:
            _ds_clock = getattr(ds, "_clock", None) or getattr(ds, "clock", None)
            if callable(_ds_clock):
                fetch_now_ms = int(_ds_clock())
        except Exception:
            fetch_now_ms = now_ms()
        tf_ms = int(TF_MS[timeframe])
        try:
            for sym in run_symbols:
                cache_key = (str(source), sym, str(timeframe), int(bars), range_start, range_end)
                cached_rows: Optional[List[Dict[str, Any]]] = None
                if self._history_cache_ttl > 0 and not range_mode and not cache_only:
                    with self._history_cache_lock:
                        entry = self._history_cache.get(cache_key)
                        if entry is not None and (time.time() - entry[0]) <= self._history_cache_ttl:
                            cached_rows = entry[1]
                if cached_rows is not None:
                    cleaned = [dict(r) for r in cached_rows]
                    cache_hits += 1
                    if len(cleaned) >= 2:
                        klines[sym] = cleaned
                    continue
                try:
                    if range_mode:
                        rows = ds.get_historical(sym, timeframe, limit=int(range_fetch_limit or bars), end_time=range_end)
                    else:
                        rows = ds.get_historical(sym, timeframe, limit=bars)
                except Exception as exc:
                    rows = None
                    if cache_only and getattr(exc, "code", "") == "LOCAL_KLINES_MISSING":
                        details = getattr(exc, "details", None)
                        have = 0
                        try:
                            have = int((details or {}).get("have") or 0)
                        except (TypeError, ValueError, AttributeError):
                            have = 0
                        if have >= 2:
                            try:
                                if range_mode:
                                    rows = ds.get_historical(sym, timeframe, limit=int(have), end_time=range_end)
                                else:
                                    rows = ds.get_historical(sym, timeframe, limit=int(have))
                            except Exception as exc2:
                                fetch_errors[sym] = str(getattr(exc2, "message", str(exc2)))
                                continue
                    if rows is None:
                        fetch_errors[sym] = str(getattr(exc, "message", str(exc)))
                        continue
                cleaned = _clean_klines(rows, int(range_fetch_limit or bars) if range_mode else bars)
                if range_mode:
                    cleaned = [b for b in cleaned if range_start <= int(b["time"]) <= range_end]
                    if len(cleaned) > 16000:
                        fetch_errors[sym] = "区间内 K 线 %d 根超过上限 16000" % len(cleaned)
                        continue
                closed_rows = [b for b in cleaned if int(b["time"]) + tf_ms <= fetch_now_ms]
                if len(closed_rows) != len(cleaned):
                    excluded_unfinished += len(cleaned) - len(closed_rows)
                cleaned = closed_rows
                if len(cleaned) < 2:
                    fetch_errors[sym] = "K 线不足（%d 根）" % len(cleaned)
                    continue
                if range_mode and (len(cleaned) < 10 or len(cleaned) > 16000):
                    fetch_errors[sym] = "区间内已收盘 K 线 %d 根（需 10–16000 根）" % len(cleaned)
                    continue
                klines[sym] = cleaned
                if self._history_cache_ttl > 0 and not range_mode and not cache_only:
                    with self._history_cache_lock:
                        if len(self._history_cache) >= 32:
                            oldest_key = min(self._history_cache, key=lambda k: self._history_cache[k][0])
                            self._history_cache.pop(oldest_key, None)
                        self._history_cache[cache_key] = (time.time(), [dict(r) for r in cleaned])
        finally:
            close = getattr(ds, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

        if not klines:
            detail = "; ".join("%s: %s" % (k, v) for k, v in fetch_errors.items())
            raise BacktestError("无法获取回测行情数据（%s）" % (detail or "数据源返回为空"), code="DATA_UNAVAILABLE", details={"errors": fetch_errors})
        if cache_hits:
            try:
                if self.logger is not None:
                    self.logger.log(
                        "backtest",
                        "回测行情缓存命中：%d/%d 个标的（TTL %ds，跳过网络取数）" % (cache_hits, len(run_symbols), int(self._history_cache_ttl)),
                        {"cache_hits": cache_hits, "symbols": len(run_symbols), "ttl_sec": int(self._history_cache_ttl), "source": source},
                    )
            except Exception:
                pass
        for sym, err in fetch_errors.items():
            warnings.append("标的 %s 行情不可用，已跳过：%s" % (sym, err))
        if excluded_unfinished > 0:
            warnings.append("已剔除最新未完成 K 线 %d 根（回测仅使用已收盘 K 线）" % excluded_unfinished)
        return {
            "klines": klines,
            "source_is_demo": source_is_demo,
            "source_meta": {"display_name": getattr(ds, "display_name", source)},
            "excluded_unfinished_bars": excluded_unfinished,
            "warnings": warnings,
            "fetch_errors": fetch_errors,
            "cache_hits": cache_hits,
        }

    def _run_with_history(
        self,
        scheme: Dict[str, Any],
        *,
        run_symbols: List[str],
        timeframe: str,
        source_id: str,
        klines: Dict[str, List[Dict[str, Any]]],
        source_is_demo: bool,
        source_meta: Dict[str, Any],
        excluded_unfinished_bars: int,
        warnings: Optional[List[str]] = None,
        fetch_errors: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        series: Dict[str, Dict[str, List[Optional[float]]]] = {}
        compute_errors: Dict[str, str] = {}
        for sym in list(klines.keys()):
            try:
                series[sym] = self.engine_compute_series(scheme, klines[sym])
            except Exception as exc:
                compute_errors[sym] = str(getattr(exc, "message", str(exc)))
                klines.pop(sym, None)
        if not klines:
            detail = "; ".join("%s: %s" % (k, v) for k, v in compute_errors.items())
            raise BacktestError("因子计算失败（%s）" % (detail or "未知错误"), code="FACTOR_COMPUTE_ERROR", details={"errors": compute_errors})

        run_symbols = [sym for sym in run_symbols if sym in klines]
        actual_bars = max((len(v) for v in klines.values()), default=0)
        try:
            from ..risk import RiskManager, RiskError
        except Exception as exc:
            raise BacktestError("风控模块不可用：%s" % exc, code="RISK_UNAVAILABLE") from exc

        run = _Run(
            engine=self,
            scheme=scheme,
            run_symbols=run_symbols,
            timeframe=timeframe,
            bars=actual_bars,
            source_id=source_id,
            klines=klines,
            series=series,
            source_is_demo=source_is_demo,
            source_meta=source_meta,
            RiskManager=RiskManager,
            RiskError=RiskError,
            excluded_unfinished_bars=excluded_unfinished_bars,
        )
        for msg in warnings or []:
            run._warn(msg, {"source": source_id}, level="INFO")
        for sym, err in compute_errors.items():
            run._warn("标的 %s 因子计算失败，已跳过：%s" % (sym, err), {"symbol": sym, "error": err}, log_category="errors")
        return run.run()

    def engine_compute_series(self, scheme: Dict[str, Any], klines: List[Dict[str, Any]]) -> Dict[str, List[Optional[float]]]:
        """调用 FactorEngine.compute_series；对 None / 长度不符做防御性校验。"""
        compute = getattr(self.factor_engine, "compute_series", None)
        if compute is None:
            raise BacktestError("因子引擎缺少 compute_series 方法", code="FACTOR_ENGINE_UNAVAILABLE")
        series = compute(scheme, klines)
        if not isinstance(series, dict):
            raise BacktestError("因子引擎返回的序列格式非法", code="FACTOR_COMPUTE_ERROR")
        out: Dict[str, List[Optional[float]]] = {}
        for key, values in series.items():
            if not isinstance(values, (list, tuple)):
                continue
            vals = list(values)
            if len(vals) < len(klines):
                vals = vals + [None] * (len(klines) - len(vals))
            out[key] = vals[: len(klines)]
        return out
