"""逐笔 / 订单流事件回测后端。

该模块是 :class:`tradingflow.backtest.engine.BacktestEngine` 的增量补充，不修改原回测
引擎或控制器。一次调用回放**一个标的**的事件流，复用传入引擎的
``factor_engine`` 与 ``engine_compute_series``。

执行时序（无未来函数）
=====================
* 事件按时间稳定排序；同一时间保持调用方原始顺序。
* 所有有效事件按 ``timeframe`` 向下对齐聚合为 OHLCV。成交事件贡献成交量，盘口
  事件只贡献价格 / 买卖盘统计，不把盘口数量冒充成交量。
* 第 ``i`` 根 bar 的信号只评估第 ``i - 1`` 根已收盘 bar，并在第 ``i`` 根 bar 的
  **第一个事件价格**成交。不会用当前 bar 的收盘 / 最高 / 最低价决定当前 bar 的入场。
* 反手先平旧仓再开新仓；数据结束时按最后一个事件价格强制平仓。

合成模式
========
空事件流（或真实事件聚合不足两根）只在 ``synthetic_if_empty=True`` 且 payload 提供
至少两根合法 OHLCV 时回退；``source='synthetic'`` 也可显式请求合成。每根 K 线按
open/high/low/close 展开为四笔事件。合成事件没有真实买卖方向或盘口，订单流量统计
保持为零，并返回明确 warning。

边界与风险
==========
* 事件上限 200,000，合成 K 线上限 20,000；权益曲线默认保留最多 400 个事件点。
* 这是确定性的单标的模拟执行器：不读取真实订单簿深度，不模拟部分成交、排队、
  流动性、资金费、保证金强平或 RiskManager 熔断。``position_size_pct`` 是权益名义
  占比，leverage 用于记录 / 保证金约束，不把该占比额外乘以杠杆。
* 可预期输入、方案和因子错误返回 ``ok=False`` 与 ``error`` 对象，不向 API 抛异常。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..timeframes import TF_MS, is_valid_timeframe
from . import metrics as metrics_mod
from .engine import BacktestError
from .replay_events import (
    MAX_EVENTS,
    MAX_SYNTHETIC_BARS,
    MAX_WARNINGS,
    MIN_REPLAY_BARS,
    ReplayError as _ReplayError,
    aggregate_events,
    event_quality_stats,
    normalize_events,
    normalize_synthetic_bars,
    orderflow_stats,
    resolve_symbol,
    round_number as _round,
    synthetic_events,
    validate_event_container,
    warn as _warn,
)

_DEFAULT_CONFIG: Dict[str, Any] = {
    "initial_balance": 100_000.0,
    "fee_rate": 0.0005,
    "slippage_bps": 2.0,
    "position_size_pct": 25.0,
    "leverage": 5.0,
    "allow_reversal": True,
    "max_equity_points": 400,
}


def _config_value(base: Dict[str, Any], payload: Dict[str, Any], key: str) -> Any:
    if key in payload and payload[key] is not None:
        return payload[key]
    value = base.get(key)
    return value if value is not None else _DEFAULT_CONFIG[key]


def _resolve_config(engine: Any, payload: Dict[str, Any], scheme: Dict[str, Any]) -> Dict[str, Any]:
    effective = getattr(engine, "effective_backtest_config", None)
    base = effective() if callable(effective) else dict(getattr(engine, "backtest_config", {}) or {})
    if not isinstance(base, dict):
        base = {}

    timeframe = payload.get("timeframe") or scheme.get("timeframe") or base.get("default_timeframe") or "5m"
    if not isinstance(timeframe, str) or not is_valid_timeframe(timeframe):
        raise _ReplayError(
            "TIMEFRAME_INVALID",
            "不支持的周期: %r" % (timeframe,),
            {"timeframe": timeframe, "allowed": list(TF_MS)},
        )

    def number(key: str, *, minimum: float, strict: bool = False, maximum: Optional[float] = None) -> float:
        raw = _config_value(base, payload, key)
        label = "payload.%s" % key
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise _ReplayError("CONFIG_INVALID", "%s 必须是有限数字" % label, {"field": key})
        try:
            value = float(raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise _ReplayError("CONFIG_INVALID", "%s 必须是有限数字" % label, {"field": key}) from exc
        if not math.isfinite(value) or value < minimum or (strict and value <= minimum):
            raise _ReplayError("CONFIG_INVALID", "%s 数值非法" % label, {"field": key, "value": raw})
        if maximum is not None and value > maximum:
            raise _ReplayError("CONFIG_INVALID", "%s 超过上限 %s" % (label, maximum), {"field": key, "value": raw})
        return value

    initial_balance = number("initial_balance", minimum=0.0, strict=True)
    fee_rate = number("fee_rate", minimum=0.0, maximum=1.0)
    if fee_rate >= 1.0:
        raise _ReplayError("CONFIG_INVALID", "payload.fee_rate 必须小于 1", {"field": "fee_rate"})
    slippage_bps = number("slippage_bps", minimum=0.0, maximum=10_000.0)
    if slippage_bps >= 10_000.0:
        raise _ReplayError("CONFIG_INVALID", "payload.slippage_bps 必须小于 10000", {"field": "slippage_bps"})
    position_size_pct = number("position_size_pct", minimum=0.0, strict=True, maximum=100.0)
    leverage = number("leverage", minimum=1.0, maximum=125.0)

    allow_reversal = _config_value(base, payload, "allow_reversal")
    if not isinstance(allow_reversal, bool):
        raise _ReplayError("CONFIG_INVALID", "allow_reversal 必须是布尔值", {"field": "allow_reversal"})
    max_equity_points = _config_value(base, payload, "max_equity_points")
    if isinstance(max_equity_points, bool) or not isinstance(max_equity_points, int) or max_equity_points < 4:
        raise _ReplayError("CONFIG_INVALID", "max_equity_points 必须是大于等于 4 的整数", {"field": "max_equity_points"})
    max_equity_points = min(int(max_equity_points), MAX_EVENTS)

    source = payload.get("source")
    if source is None:
        source = base.get("source")
    if source is None:
        source = "events"
    if not isinstance(source, str) or not source.strip():
        raise _ReplayError("CONFIG_INVALID", "source 必须是非空字符串", {"field": "source"})
    return {
        "timeframe": timeframe,
        "initial_balance": initial_balance,
        "fee_rate": fee_rate,
        "slippage_bps": slippage_bps,
        "position_size_pct": position_size_pct,
        "leverage": leverage,
        "allow_reversal": allow_reversal,
        "max_equity_points": max_equity_points,
        "source": source.strip(),
    }


class _ReplayRun:
    def __init__(
        self,
        *,
        scheme: Dict[str, Any],
        symbol: str,
        events: Sequence[Dict[str, Any]],
        bars: Sequence[Dict[str, Any]],
        event_bar_indices: Sequence[int],
        series: Dict[str, List[Optional[float]]],
        config: Dict[str, Any],
        warnings: List[str],
    ) -> None:
        self.scheme = scheme
        self.symbol = symbol
        self.events = events
        self.bars = bars
        self.event_bar_indices = event_bar_indices
        self.series = series
        self.cfg = config
        self.warnings = warnings
        self.balance = float(config["initial_balance"])
        self.position: Optional[Dict[str, Any]] = None
        self.trades: List[Dict[str, Any]] = []
        self.fills: List[Dict[str, Any]] = []
        self.observations: List[Tuple[int, float, float]] = []
        self.bar_equities: List[float] = []
        self.total_fees = 0.0
        self.peak = self.balance
        self.max_drawdown = 0.0
        self.peak_index = 0
        self.trough_index = 0
        self._eval_error_logged = False
        self._skip_warned = False

    def _warn(self, message: str) -> None:
        _warn(self.warnings, message)

    def _equity_at(self, price: float) -> float:
        equity = self.balance
        if self.position is not None:
            qty = float(self.position["qty"])
            entry = float(self.position["entry_price"])
            if self.position["side"] == "long":
                equity += (price - entry) * qty
            else:
                equity += (entry - price) * qty
        if not math.isfinite(equity):
            raise _ReplayError("NUMERIC_OVERFLOW", "权益计算溢出", {"price": price})
        return equity

    def _observe(self, event_time: int, price: float) -> float:
        equity = self._equity_at(price)
        index = len(self.observations)
        if equity > self.peak:
            self.peak = equity
            self.peak_index = index
        drawdown = (self.peak - equity) / self.peak * 100.0 if self.peak > 0.0 else 0.0
        if not math.isfinite(drawdown):
            raise _ReplayError("NUMERIC_OVERFLOW", "回撤计算溢出")
        if drawdown > self.max_drawdown:
            self.max_drawdown = drawdown
            self.trough_index = index
        self.observations.append((int(event_time), equity, drawdown))
        return equity

    def _refresh_observations(self) -> None:
        if not self.observations:
            return
        peak = float(self.cfg["initial_balance"])
        peak_index = 0
        worst = 0.0
        trough_index = 0
        refreshed: List[Tuple[int, float, float]] = []
        for index, (event_time, equity, _old_dd) in enumerate(self.observations):
            if equity > peak:
                peak = equity
                peak_index = index
            drawdown = (peak - equity) / peak * 100.0 if peak > 0.0 else 0.0
            if not math.isfinite(drawdown):
                raise _ReplayError("NUMERIC_OVERFLOW", "回撤计算溢出")
            if drawdown > worst:
                worst = drawdown
                trough_index = index
            refreshed.append((event_time, equity, drawdown))
        self.observations = refreshed
        self.peak = peak
        self.peak_index = peak_index
        self.max_drawdown = worst
        self.trough_index = trough_index

    def _fill_price(self, reference: float, is_buy: bool) -> float:
        slip = float(self.cfg["slippage_bps"]) / 10_000.0
        price = reference * (1.0 + slip) if is_buy else reference * (1.0 - slip)
        if not math.isfinite(price) or price <= 0.0:
            raise _ReplayError("INVALID_FILL_PRICE", "滑点导致成交价非法", {"reference_price": reference, "is_buy": is_buy})
        return price

    def _append_fill(
        self,
        *,
        event: Dict[str, Any],
        event_index: int,
        bar_index: int,
        action: str,
        side: str,
        qty: float,
        reference_price: float,
        price: float,
        fee: float,
        reason: str,
        signal_index: Optional[int],
        equity_after: float,
        realized_pnl: Optional[float] = None,
    ) -> None:
        fill = {
            "id": "replay-fill-%d" % (len(self.fills) + 1),
            "time": int(event["time"]),
            "bar_time": int(self.bars[bar_index]["time"]),
            "event_index": int(event_index),
            "action": action,
            "side": side,
            "position_side": "long" if action.endswith("long") else "short",
            "qty": _round(qty, 10),
            "reference_price": _round(reference_price, 8),
            "price": _round(price, 8),
            "fee": _round(fee, 8),
            "slippage_cost": _round(abs(price - reference_price) * qty, 8),
            "reason": reason,
            "signal_index": signal_index,
            "balance_after": _round(self.balance, 8),
            "equity_after": _round(equity_after, 8),
        }
        if realized_pnl is not None:
            fill["realized_pnl"] = _round(realized_pnl, 8)
        self.fills.append(fill)

    def _open(
        self,
        side: str,
        event: Dict[str, Any],
        event_index: int,
        bar_index: int,
        reason: str,
        signal_index: Optional[int],
    ) -> None:
        reference = float(event["price"])
        is_long = side == "long"
        price = self._fill_price(reference, is_long)
        equity_before = self._equity_at(reference)
        if equity_before <= 0.0:
            if not self._skip_warned:
                self._warn("权益不为正，跳过后续开仓信号")
                self._skip_warned = True
            return
        target_notional = equity_before * (float(self.cfg["position_size_pct"]) / 100.0)
        qty = target_notional / price
        if not math.isfinite(qty) or qty <= 0.0:
            if not self._skip_warned:
                self._warn("目标仓位数量非法，跳过后续开仓信号")
                self._skip_warned = True
            return
        fee = price * qty * float(self.cfg["fee_rate"])
        if not math.isfinite(fee):
            raise _ReplayError("NUMERIC_OVERFLOW", "开仓手续费溢出", {"price": price, "qty": qty})
        self.balance -= fee
        self.total_fees += fee
        self.position = {
            "side": side,
            "qty": qty,
            "entry_price": price,
            "entry_fee": fee,
            "entry_time": int(event["time"]),
            "entry_index": int(bar_index),
            "entry_signal_index": signal_index,
        }
        self._append_fill(
            event=event,
            event_index=event_index,
            bar_index=bar_index,
            action="open_long" if is_long else "open_short",
            side="buy" if is_long else "sell",
            qty=qty,
            reference_price=reference,
            price=price,
            fee=fee,
            reason=reason,
            signal_index=signal_index,
            equity_after=self._equity_at(reference),
        )

    def _close(
        self,
        reason: str,
        event: Dict[str, Any],
        event_index: int,
        bar_index: int,
        signal_index: Optional[int],
    ) -> None:
        position = self.position
        if position is None:
            return
        reference = float(event["price"])
        is_long = position["side"] == "long"
        price = self._fill_price(reference, not is_long)
        qty = float(position["qty"])
        entry_price = float(position["entry_price"])
        gross = (price - entry_price) * qty if is_long else (entry_price - price) * qty
        exit_fee = price * qty * float(self.cfg["fee_rate"])
        if not math.isfinite(gross) or not math.isfinite(exit_fee):
            raise _ReplayError("NUMERIC_OVERFLOW", "平仓盈亏或手续费溢出", {"price": price, "qty": qty})
        entry_fee = float(position["entry_fee"])
        net = gross - entry_fee - exit_fee
        self.balance += gross - exit_fee
        self.total_fees += exit_fee
        if not math.isfinite(self.balance):
            raise _ReplayError("NUMERIC_OVERFLOW", "平仓后余额溢出")
        trade = {
            "id": "replay-trade-%d" % (len(self.trades) + 1),
            "symbol": self.symbol,
            "side": position["side"],
            "entry_time": int(position["entry_time"]),
            "exit_time": int(event["time"]),
            "entry_price": _round(entry_price, 8),
            "exit_price": _round(price, 8),
            "qty": _round(qty, 10),
            "pnl": _round(net, 8),
            "gross_pnl": _round(gross, 8),
            "fees": _round(entry_fee + exit_fee, 8),
            "entry_fee": _round(entry_fee, 8),
            "exit_fee": _round(exit_fee, 8),
            "pnl_pct": _round(net / (entry_price * qty) * 100.0, 4) if entry_price * qty > 0.0 else 0.0,
            "exit_reason": reason,
            "bars_held": int(max(0, bar_index - int(position["entry_index"]))),
            "leverage": float(self.cfg["leverage"]),
        }
        self.trades.append(trade)
        self._append_fill(
            event=event,
            event_index=event_index,
            bar_index=bar_index,
            action="close_long" if is_long else "close_short",
            side="sell" if is_long else "buy",
            qty=qty,
            reference_price=reference,
            price=price,
            fee=exit_fee,
            reason=reason,
            signal_index=signal_index,
            equity_after=self.balance,
            realized_pnl=net,
        )
        self.position = None

    def _handle_signal(
        self,
        evaluation: Dict[str, Any],
        event: Dict[str, Any],
        event_index: int,
        bar_index: int,
        signal_index: int,
    ) -> None:
        raw_flags = evaluation.get("flags")
        flags = raw_flags if isinstance(raw_flags, dict) else {}
        long_entry = bool(flags.get("long_entry"))
        short_entry = bool(flags.get("short_entry"))
        long_exit = bool(flags.get("long_exit"))
        short_exit = bool(flags.get("short_exit"))
        conflict = long_entry and short_entry
        position = self.position
        if position is not None:
            is_long = position["side"] == "long"
            opposite = short_entry if is_long else long_entry
            same_exit = long_exit if is_long else short_exit
            if opposite and not conflict:
                if self.cfg["allow_reversal"]:
                    self._close("reverse", event, event_index, bar_index, signal_index)
                    self._open("short" if is_long else "long", event, event_index, bar_index, "reverse", signal_index)
                else:
                    self._close("signal_exit", event, event_index, bar_index, signal_index)
            elif same_exit:
                self._close("signal_exit", event, event_index, bar_index, signal_index)
            return
        if conflict:
            return
        if long_entry:
            self._open("long", event, event_index, bar_index, "long_entry", signal_index)
        elif short_entry:
            self._open("short", event, event_index, bar_index, "short_entry", signal_index)

    def run(self, factor_engine: Any) -> None:
        evaluate = getattr(factor_engine, "evaluate_bar", None)
        if not callable(evaluate):
            raise _ReplayError("FACTOR_ENGINE_UNAVAILABLE", "因子引擎缺少 evaluate_bar 方法")
        previous_bar: Optional[int] = None
        last_event_index = len(self.events) - 1
        for event_index, event in enumerate(self.events):
            bar_index = int(self.event_bar_indices[event_index])
            if bar_index != previous_bar:
                if bar_index >= 1:
                    signal_index = bar_index - 1
                    try:
                        evaluation = evaluate(self.scheme, self.series, signal_index) or {}
                    except Exception as exc:
                        if not self._eval_error_logged:
                            self._warn("因子评估失败，后续按无信号处理：%s" % str(exc)[:500])
                            self._eval_error_logged = True
                        evaluation = {}
                    if not isinstance(evaluation, dict):
                        if not self._eval_error_logged:
                            self._warn("因子评估返回值不是对象，后续按无信号处理")
                            self._eval_error_logged = True
                        evaluation = {}
                    self._handle_signal(evaluation, event, event_index, bar_index, signal_index)
                previous_bar = bar_index
            equity = self._observe(int(event["time"]), float(event["price"]))
            is_bar_end = event_index == last_event_index or int(self.event_bar_indices[event_index + 1]) != bar_index
            if is_bar_end:
                self.bar_equities.append(equity)

        if self.position is not None:
            last_event = self.events[-1]
            last_bar_index = int(self.event_bar_indices[-1])
            self._close("end_of_data", last_event, last_event_index, last_bar_index, None)
            final_equity = self.balance
            if self.observations:
                event_time, _old_equity, _old_dd = self.observations[-1]
                self.observations[-1] = (event_time, final_equity, _old_dd)
            if self.bar_equities:
                self.bar_equities[-1] = final_equity
            self._refresh_observations()
        else:
            final_equity = self.balance
        if final_equity <= 0.0:
            self._warn("回测结束权益不为正；未模拟保证金强平，账户可能出现负权益")

    def curve(self) -> List[Dict[str, Any]]:
        count = len(self.observations)
        max_points = int(self.cfg["max_equity_points"])
        if count <= max_points:
            indices = list(range(count))
        else:
            keep = {0, count - 1, self.peak_index, self.trough_index}
            keep.add(max(range(count), key=lambda idx: self.observations[idx][1]))
            slots = max_points - len(keep)
            if slots > 0:
                step = (count - 1) / float(slots + 1)
                for k in range(1, slots + 1):
                    keep.add(int(round(k * step)))
            if len(keep) < max_points:
                step = (count - 1) / float(max_points - 1)
                for k in range(max_points):
                    keep.add(int(round(k * step)))
            indices = sorted(keep)[:max_points]
        return [
            {
                "time": int(self.observations[idx][0]),
                "equity": _round(self.observations[idx][1], 4),
                "drawdown_pct": _round(self.observations[idx][2], 4),
            }
            for idx in indices
        ]

    def metrics(self) -> Dict[str, Any]:
        initial = float(self.cfg["initial_balance"])
        final = float(self.balance)
        net = final - initial
        if not math.isfinite(net):
            raise _ReplayError("NUMERIC_OVERFLOW", "净盈亏计算溢出")
        total_return = net / initial * 100.0
        trade_metrics = metrics_mod.build_trade_metrics(self.trades)
        first_time = int(self.events[0]["time"])
        last_time = int(self.events[-1]["time"])
        span_ms = max(0, last_time - first_time)
        first_price = float(self.events[0]["price"])
        last_price = float(self.events[-1]["price"])
        benchmark_return = (last_price / first_price - 1.0) * 100.0
        if not math.isfinite(total_return) or not math.isfinite(benchmark_return):
            raise _ReplayError("NUMERIC_OVERFLOW", "收益率计算溢出")
        out = {
            "initial_balance": _round(initial, 8),
            "final_equity": _round(final, 8),
            "net_profit": _round(net, 8),
            "total_return_pct": _round(total_return, 4),
            "annualized_return_pct": metrics_mod.annualized_return_pct(initial, final, span_ms),
            "period_days": _round(span_ms / 86_400_000.0, 6),
            "max_drawdown_pct": _round(self.max_drawdown, 4),
            "sharpe": metrics_mod.compute_sharpe(self.bar_equities, self.cfg["timeframe"]),
            "total_fees": _round(self.total_fees, 8),
            "total_fills": len(self.fills),
            "benchmark_return_pct": _round(benchmark_return, 4),
        }
        out.update(trade_metrics)
        # total_fees 使用实际成交流水，避免圆角后的 trade 汇总产生微小差异。
        out["total_fees"] = _round(self.total_fees, 8)
        return out


def _failure(mode: str, source: str, error: _ReplayError, warnings: Sequence[str]) -> Dict[str, Any]:
    error_dict: Dict[str, Any] = {"code": error.code, "message": error.message}
    if error.details is not None:
        error_dict["details"] = error.details
    return {
        "ok": False,
        "mode": mode,
        "event_count": 0,
        "bars": 0,
        "metrics": {},
        "trades": [],
        "fills": [],
        "equity_curve": [],
        "orderflow": {
            "buy_volume": 0.0,
            "sell_volume": 0.0,
            "delta": 0.0,
            "spread_avg": 0.0,
            "spread_bps_avg": 0.0,
            "spread_samples": 0,
            "trade_events": 0,
            "orderbook_events": 0,
            "unknown_side_volume": 0.0,
        },
        "warnings": list(warnings),
        "source": source,
        "error": error_dict,
    }


def run_event_replay(engine: Any, scheme: Any, events: Any, payload: Any) -> Dict[str, Any]:
    """回放逐笔成交 / 订单流事件并返回可 JSON 序列化结果。

    参数与返回契约见模块 docstring。所有可预期错误以 ``ok=False`` 返回；调用方无需
    为非法用户输入捕获异常。函数不修改 ``engine``、``scheme``、``events`` 或 ``bars``。
    """
    mode = "tick"
    source = "events"
    warnings: List[str] = []
    try:
        if not isinstance(payload, dict):
            raise _ReplayError("PAYLOAD_INVALID", "payload 必须是对象", {"type": type(payload).__name__})
        if not isinstance(scheme, dict):
            raise _ReplayError("SCHEME_INVALID", "scheme 必须是对象", {"type": type(scheme).__name__})
        raw_events = validate_event_container(events, max_events=MAX_EVENTS)
        cfg = _resolve_config(engine, payload, scheme)
        source = str(cfg["source"])
        synthetic_if_empty = payload.get("synthetic_if_empty", False)
        if not isinstance(synthetic_if_empty, bool):
            raise _ReplayError("CONFIG_INVALID", "synthetic_if_empty 必须是布尔值", {"field": "synthetic_if_empty"})
        event_source = payload.get("event_source")
        if event_source is not None:
            if not isinstance(event_source, str) or event_source.strip().lower() not in ("provided", "live", "synthetic", "auto", "live_orderbook"):
                raise _ReplayError("CONFIG_INVALID", "event_source 非法", {"field": "event_source"})
            event_source = event_source.strip().lower()
            if event_source != "synthetic" and str(cfg["source"]) == "synthetic":
                raise _ReplayError(
                    "CONFIG_INVALID",
                    "合成回放只能显式使用 event_source=synthetic",
                    {"event_source": event_source, "source": cfg["source"]},
                )
            if event_source == "synthetic":
                source = "synthetic"
                cfg["source"] = "synthetic"
        mode = "synthetic" if source == "synthetic" else "tick"
        force_synthetic = source == "synthetic"

        factor_engine = getattr(engine, "factor_engine", None)
        compute_series = getattr(engine, "engine_compute_series", None)
        if factor_engine is None or not callable(compute_series):
            raise _ReplayError("FACTOR_ENGINE_UNAVAILABLE", "回测引擎缺少 factor_engine 或 engine_compute_series")
        validate = getattr(factor_engine, "validate_scheme", None)
        if callable(validate):
            known_symbols = list(getattr(engine, "symbol_meta", {}) or {}) or None
            try:
                errors = validate(scheme, known_symbols)
            except TypeError:
                errors = validate(scheme)
            except Exception as exc:
                raise _ReplayError("SCHEME_INVALID", "方案校验异常：%s" % str(exc)[:500]) from exc
            if errors:
                raise _ReplayError("SCHEME_INVALID", "方案校验未通过", {"errors": list(errors)})
        if not callable(getattr(factor_engine, "evaluate_bar", None)):
            raise _ReplayError("FACTOR_ENGINE_UNAVAILABLE", "因子引擎缺少 evaluate_bar 方法")

        normalized: List[Dict[str, Any]]
        was_sorted = True
        if source == "synthetic":
            if raw_events:
                _warn(warnings, "source='synthetic' 强制合成，忽略 %d 个真实事件" % len(raw_events))
            normalized = []
        else:
            normalized, was_sorted = normalize_events(raw_events)
            if any(event["kind"] == "orderbook" for event in normalized):
                mode = "orderflow"
        symbol = resolve_symbol(scheme, payload, normalized, warnings)

        used_synthetic = source == "synthetic" or not normalized
        fallback_reason = ""
        if not used_synthetic:
            probe_bars, _probe_indices = aggregate_events(normalized, cfg["timeframe"])
            if len(probe_bars) < MIN_REPLAY_BARS:
                if event_source in ("live", "auto", "live_orderbook"):
                    raise _ReplayError(
                        "REPLAY_INSUFFICIENT_REAL_EVENTS",
                        "真实事件聚合不足 %d 根 K 线，无法回放" % MIN_REPLAY_BARS,
                        {"bars": len(probe_bars), "minimum": MIN_REPLAY_BARS, "event_source": event_source},
                    )
                if not synthetic_if_empty:
                    raise _ReplayError(
                        "REPLAY_INSUFFICIENT_REAL_EVENTS" if event_source == "provided" else "EVENTS_INSUFFICIENT",
                        "真实事件聚合不足 %d 根 K 线，且未允许合成回放" % MIN_REPLAY_BARS,
                        {"bars": len(probe_bars), "minimum": MIN_REPLAY_BARS},
                    )
                used_synthetic = True
                fallback_reason = "真实事件聚合不足 %d 根 K 线" % MIN_REPLAY_BARS
            del probe_bars, _probe_indices

        if used_synthetic:
            if event_source in ("live", "auto", "live_orderbook", "provided"):
                raise _ReplayError(
                    "REPLAY_INSUFFICIENT_REAL_EVENTS",
                    "真实事件不足，禁止静默合成；请显式使用 event_source=synthetic",
                    {"event_count": len(normalized), "event_source": event_source},
                )
            if source != "synthetic" and not synthetic_if_empty:
                raise _ReplayError(
                    "REPLAY_INSUFFICIENT_REAL_EVENTS" if event_source == "provided" else "EVENTS_INSUFFICIENT",
                    "真实事件为空；请提供 events 或设置 synthetic_if_empty=true 并携带 OHLCV bars",
                    {"event_count": 0},
                )
            synthetic_bars = normalize_synthetic_bars(
                payload.get("bars"),
                max_bars=MAX_SYNTHETIC_BARS,
                minimum_bars=MIN_REPLAY_BARS,
            )
            normalized = synthetic_events(synthetic_bars, cfg["timeframe"])
            mode = "synthetic"
            source = "synthetic"
            if fallback_reason:
                _warn(warnings, "%s，已按 synthetic_if_empty=true 使用 OHLCV 合成回放" % fallback_reason)
            elif force_synthetic:
                _warn(warnings, "source='synthetic' 显式请求 OHLCV 合成回放")
            else:
                _warn(warnings, "真实事件为空，已按 synthetic_if_empty=true 使用 OHLCV 合成回放")
            _warn(warnings, "source='synthetic'：每根 K 线展开为 open/high/low/close 四笔事件；无真实买卖方向/盘口，订单流量为 0")
        elif not was_sorted:
            _warn(warnings, "输入事件未按时间排序，已稳定排序；同一时间保持原始顺序")

        bars, event_bar_indices = aggregate_events(normalized, cfg["timeframe"])
        if len(bars) < MIN_REPLAY_BARS:
            raise _ReplayError(
                "EVENTS_INSUFFICIENT",
                "回放至少需要 %d 根聚合 K 线" % MIN_REPLAY_BARS,
                {"bars": len(bars), "minimum": MIN_REPLAY_BARS},
            )

        quality = event_quality_stats(normalized)
        trade_events = quality["trade_events"]
        orderbook_events = quality["orderbook_events"]
        missing_side = quality["missing_side"]
        missing_quotes = quality["missing_quotes"]
        if mode != "synthetic":
            if missing_side:
                _warn(warnings, "%d 笔成交缺少 side，不计入主动买卖量 / delta" % missing_side)
            if missing_quotes:
                _warn(warnings, "%d 个盘口事件缺少 bid 或 ask，不计入买卖盘价差均值" % missing_quotes)
            if orderbook_events and not trade_events:
                _warn(warnings, "事件流仅含盘口快照，OHLCV 成交量为 0；策略成交按事件价格模拟")

        try:
            series = compute_series(scheme, bars)
        except BacktestError:
            raise
        except Exception as exc:
            raise _ReplayError("FACTOR_COMPUTE_ERROR", "因子序列计算失败：%s" % str(exc)[:500]) from exc
        if not isinstance(series, dict):
            raise _ReplayError("FACTOR_COMPUTE_ERROR", "因子序列必须是对象", {"type": type(series).__name__})
        normalized_series: Dict[str, List[Optional[float]]] = {}
        for key, values in series.items():
            if not isinstance(values, (list, tuple)):
                continue
            vals = list(values)
            if len(vals) < len(bars):
                vals.extend([None] * (len(bars) - len(vals)))
            normalized_series[str(key)] = vals[:len(bars)]

        run = _ReplayRun(
            scheme=scheme,
            symbol=symbol,
            events=normalized,
            bars=bars,
            event_bar_indices=event_bar_indices,
            series=normalized_series,
            config=cfg,
            warnings=warnings,
        )
        run.run(factor_engine)
        return {
            "ok": True,
            "mode": mode,
            "event_count": len(normalized),
            "bars": len(bars),
            "metrics": run.metrics(),
            "trades": run.trades,
            "equity_curve": run.curve(),
            "orderflow": orderflow_stats(normalized),
            "warnings": warnings,
            "source": source,
            "scheme_id": scheme.get("id"),
            "symbol": symbol,
            "timeframe": cfg["timeframe"],
            "config": {
                "initial_balance": cfg["initial_balance"],
                "fee_rate": cfg["fee_rate"],
                "slippage_bps": cfg["slippage_bps"],
                "position_size_pct": cfg["position_size_pct"],
                "leverage": cfg["leverage"],
                "allow_reversal": cfg["allow_reversal"],
                "max_equity_points": cfg["max_equity_points"],
            },
            "fills": run.fills,
            # The native player must consume the exact normalized stream used
            # by aggregation/factor evaluation/fills.  In synthetic mode these
            # are the deterministic open/high/low/close expansions, never a
            # separately fabricated UI price series.
            "events": normalized,
            "equity_curve_resolution": "event",
            "equity_point_count": len(normalized),
        }
    except _ReplayError as exc:
        return _failure(mode, source, exc, warnings)
    except BacktestError as exc:
        wrapped = _ReplayError(str(getattr(exc, "code", "BACKTEST_ERROR")), str(getattr(exc, "message", str(exc))), getattr(exc, "details", None))
        return _failure(mode, source, wrapped, warnings)
    except Exception as exc:
        wrapped = _ReplayError("REPLAY_ERROR", "事件回放失败：%s" % str(exc)[:500])
        return _failure(mode, source, wrapped, warnings)


__all__ = [
    "run_event_replay",
    "MAX_EVENTS",
    "MAX_SYNTHETIC_BARS",
    "MIN_REPLAY_BARS",
    "MAX_WARNINGS",
]
