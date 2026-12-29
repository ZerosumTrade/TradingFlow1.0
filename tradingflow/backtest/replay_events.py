"""Event validation, normalization, aggregation, and order-flow statistics.

This module contains the deterministic preprocessing used by
:func:`tradingflow.backtest.replay.run_event_replay`.  It does not evaluate factors,
simulate orders, or assemble execution results.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..timeframes import TF_MS, align_time

MAX_EVENTS = 200_000
MAX_SYNTHETIC_BARS = 20_000
MIN_REPLAY_BARS = 2
MAX_WARNINGS = 200
MAX_TIME_MS = 253_402_300_799_999  # 9999-12-31T23:59:59.999Z


class ReplayError(Exception):
    """Expected replay validation or numeric error with a stable API code."""

    def __init__(self, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def round_number(value: Any, digits: int = 8) -> float:
    """Round numeric output while keeping replay results strict-JSON safe."""
    try:
        out = round(float(value), digits)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return out if math.isfinite(out) else 0.0


def warn(warnings: List[str], message: str) -> None:
    """Append a warning without allowing an unbounded warning list."""
    if len(warnings) < MAX_WARNINGS:
        warnings.append(message)


def _checked_sum(total: float, value: float, label: str) -> float:
    """Accumulate an order-flow statistic without silently wrapping to zero."""
    try:
        out = total + value
    except OverflowError as exc:
        raise ReplayError("NUMERIC_OVERFLOW", "%s 累计溢出" % label) from exc
    if not math.isfinite(out):
        raise ReplayError("NUMERIC_OVERFLOW", "%s 累计溢出" % label)
    return out


def _finite_number(value: Any, label: str, *, minimum: float = 0.0, strict: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ReplayError("EVENT_INVALID", "%s 必须是有限数字" % label, {"field": label})
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReplayError("EVENT_INVALID", "%s 必须是有限数字" % label, {"field": label}) from exc
    if not math.isfinite(out):
        raise ReplayError("EVENT_INVALID", "%s 必须是有限数字" % label, {"field": label})
    if out < minimum or (strict and out <= minimum):
        op = "大于" if strict else "大于等于"
        raise ReplayError(
            "EVENT_INVALID",
            "%s 必须%s %s" % (label, op, minimum),
            {"field": label, "value": value},
        )
    return out


def _parse_time(value: Any, label: str = "time") -> int:
    """接受 UTC 毫秒时间戳或带时区的 ISO-8601 字符串；拒绝含糊的本地时间。"""
    if isinstance(value, bool):
        raise ReplayError("EVENT_INVALID", "%s 必须是 UTC 毫秒或带时区 ISO 时间" % label, {"field": label})
    if isinstance(value, (int, float)):
        try:
            numeric = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ReplayError("EVENT_INVALID", "%s 时间戳非法" % label, {"field": label}) from exc
        if not math.isfinite(numeric) or not numeric.is_integer():
            raise ReplayError("EVENT_INVALID", "%s 必须是整数毫秒时间戳" % label, {"field": label})
        out = int(numeric)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ReplayError("EVENT_INVALID", "%s 不能为空" % label, {"field": label})
        if text.lstrip("+-").replace(".", "", 1).isdigit():
            try:
                numeric = float(text)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ReplayError("EVENT_INVALID", "%s 时间戳非法" % label, {"field": label}) from exc
            if not math.isfinite(numeric) or not numeric.is_integer():
                raise ReplayError("EVENT_INVALID", "%s 必须是整数毫秒时间戳" % label, {"field": label})
            out = int(numeric)
        else:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except (TypeError, ValueError) as exc:
                raise ReplayError("EVENT_INVALID", "%s ISO 时间非法" % label, {"field": label}) from exc
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ReplayError(
                    "EVENT_INVALID",
                    "%s ISO 时间必须带时区（推荐 Z）" % label,
                    {"field": label},
                )
            try:
                out = int(parsed.astimezone(timezone.utc).timestamp() * 1000.0)
            except (OverflowError, OSError, ValueError) as exc:
                raise ReplayError("EVENT_INVALID", "%s 时间戳超出范围" % label, {"field": label}) from exc
    else:
        raise ReplayError("EVENT_INVALID", "%s 必须是 UTC 毫秒或带时区 ISO 时间" % label, {"field": label})
    if out <= 0 or out > MAX_TIME_MS:
        raise ReplayError("EVENT_INVALID", "%s 时间戳超出支持范围" % label, {"field": label})
    return out


def validate_event_container(events: Any, *, max_events: Optional[int] = None) -> Sequence[Dict[str, Any]]:
    """Validate the event container and enforce the configured event limit."""
    if events is None:
        return []
    if not isinstance(events, (list, tuple)):
        raise ReplayError("EVENTS_INVALID", "events 必须是数组", {"type": type(events).__name__})
    limit = MAX_EVENTS if max_events is None else max_events
    if len(events) > limit:
        raise ReplayError(
            "EVENT_LIMIT",
            "事件数 %d 超过上限 %d" % (len(events), limit),
            {"event_count": len(events), "limit": limit},
        )
    return events


def normalize_events(events: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    """Validate events and stable-sort them by UTC millisecond timestamp."""
    normalized: List[Dict[str, Any]] = []
    was_sorted = True
    previous_time: Optional[int] = None
    for index, raw in enumerate(events):
        if not isinstance(raw, dict):
            raise ReplayError("EVENT_INVALID", "events[%d] 必须是对象" % index, {"index": index})
        kind = raw.get("kind")
        if kind not in ("trade", "orderbook"):
            raise ReplayError(
                "EVENT_INVALID",
                "events[%d].kind 必须为 trade 或 orderbook" % index,
                {"index": index, "field": "kind"},
            )
        try:
            event_time = _parse_time(raw.get("time"), "events[%d].time" % index)
            price = _finite_number(raw.get("price"), "events[%d].price" % index, strict=True)
            qty = _finite_number(raw.get("qty"), "events[%d].qty" % index)
            if kind == "trade" and qty <= 0.0:
                raise ReplayError(
                    "EVENT_INVALID",
                    "events[%d].qty 成交数量必须大于 0" % index,
                    {"index": index, "field": "qty"},
                )
            side = raw.get("side")
            if side not in (None, "buy", "sell"):
                raise ReplayError(
                    "EVENT_INVALID",
                    "events[%d].side 必须为 buy、sell 或 null" % index,
                    {"index": index, "field": "side"},
                )
            bid = raw.get("bid")
            ask = raw.get("ask")
            if bid is not None:
                bid = _finite_number(bid, "events[%d].bid" % index, strict=True)
            if ask is not None:
                ask = _finite_number(ask, "events[%d].ask" % index, strict=True)
            if bid is not None and ask is not None and bid > ask:
                raise ReplayError(
                    "EVENT_INVALID",
                    "events[%d] 的 bid 不能大于 ask" % index,
                    {"index": index, "fields": ["bid", "ask"]},
                )
            symbol = raw.get("symbol")
            if symbol is not None and (not isinstance(symbol, str) or not symbol.strip()):
                raise ReplayError(
                    "EVENT_INVALID",
                    "events[%d].symbol 必须是非空字符串" % index,
                    {"index": index, "field": "symbol"},
                )
        except ReplayError as exc:
            if exc.details is None:
                exc.details = {"index": index}
            elif isinstance(exc.details, dict):
                exc.details.setdefault("index", index)
            raise
        event = {
            "time": event_time,
            "price": price,
            "qty": qty,
            "side": side,
            "kind": kind,
        }
        if bid is not None:
            event["bid"] = bid
        if ask is not None:
            event["ask"] = ask
        if symbol is not None:
            event["symbol"] = symbol.strip()
        normalized.append(event)
        if previous_time is not None and event_time < previous_time:
            was_sorted = False
        previous_time = event_time
    if not was_sorted:
        normalized.sort(key=lambda row: row["time"])
    return normalized, was_sorted


def normalize_synthetic_bars(
    rows: Any,
    *,
    max_bars: Optional[int] = None,
    minimum_bars: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Validate and sort OHLCV rows used to create deterministic synthetic events."""
    if not isinstance(rows, (list, tuple)):
        raise ReplayError(
            "BARS_INVALID",
            "合成回放需要 payload.bars 为 OHLCV 数组",
            {"field": "bars"},
        )
    limit = MAX_SYNTHETIC_BARS if max_bars is None else max_bars
    if len(rows) > limit:
        raise ReplayError(
            "BARS_INVALID",
            "合成 K 线数 %d 超过上限 %d" % (len(rows), limit),
            {"bars": len(rows), "limit": limit},
        )
    out: List[Dict[str, Any]] = []
    seen = set()
    for index, raw in enumerate(rows):
        if not isinstance(raw, dict):
            raise ReplayError("BARS_INVALID", "bars[%d] 必须是对象" % index, {"index": index})
        try:
            bar_time = _parse_time(raw.get("time"), "bars[%d].time" % index)
            open_price = _finite_number(raw.get("open"), "bars[%d].open" % index, strict=True)
            high = _finite_number(raw.get("high"), "bars[%d].high" % index, strict=True)
            low = _finite_number(raw.get("low"), "bars[%d].low" % index, strict=True)
            close = _finite_number(raw.get("close"), "bars[%d].close" % index, strict=True)
            volume = _finite_number(raw.get("volume", 0.0), "bars[%d].volume" % index)
            if high < max(open_price, close) or low > min(open_price, close) or high < low:
                raise ReplayError(
                    "BARS_INVALID",
                    "bars[%d] 的 OHLC 关系非法" % index,
                    {"index": index, "fields": ["open", "high", "low", "close"]},
                )
            if bar_time in seen:
                raise ReplayError("BARS_INVALID", "bars[%d].time 重复" % index, {"index": index, "time": bar_time})
        except ReplayError as exc:
            if isinstance(exc.details, dict):
                exc.details.setdefault("index", index)
            if exc.code == "EVENT_INVALID":
                exc.code = "BARS_INVALID"
            raise
        seen.add(bar_time)
        out.append({
            "time": bar_time,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })
    out.sort(key=lambda row: row["time"])
    minimum = MIN_REPLAY_BARS if minimum_bars is None else minimum_bars
    if len(out) < minimum:
        raise ReplayError(
            "BARS_INVALID",
            "合成回放至少需要 %d 根 OHLCV" % minimum,
            {"bars": len(out), "minimum": minimum},
        )
    return out


def synthetic_events(bars: Sequence[Dict[str, Any]], timeframe: str) -> List[Dict[str, Any]]:
    """Expand each OHLCV bar into open/high/low/close events in its bucket."""
    tf_ms = int(TF_MS[timeframe])
    offsets = (0, tf_ms // 4, tf_ms // 2, (tf_ms * 3) // 4)
    events: List[Dict[str, Any]] = []
    for bar in bars:
        bucket_start = align_time(int(bar["time"]), timeframe)
        prices = (bar["open"], bar["high"], bar["low"], bar["close"])
        volume = float(bar["volume"])
        if volume > 0.0:
            first = volume * 0.4
            second = volume * 0.2
            third = volume * 0.2
            quantities = (first, second, third, max(0.0, volume - first - second - third))
        else:
            quantities = (0.0, 0.0, 0.0, 0.0)
        for offset, price, qty in zip(offsets, prices, quantities):
            events.append({
                "time": bucket_start + offset,
                "price": float(price),
                "qty": float(qty),
                "side": None,
                "kind": "trade",
            })
    return events


def aggregate_events(events: Sequence[Dict[str, Any]], timeframe: str) -> Tuple[List[Dict[str, Any]], List[int]]:
    """Aggregate normalized events into OHLCV bars and map events to bar indices."""
    bars: List[Dict[str, Any]] = []
    index_by_time: Dict[int, int] = {}
    event_bar_indices: List[int] = []
    for event in events:
        bar_time = align_time(int(event["time"]), timeframe)
        index = index_by_time.get(bar_time)
        price = float(event["price"])
        if index is None:
            index = len(bars)
            index_by_time[bar_time] = index
            bars.append({
                "time": bar_time,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": 0.0,
            })
        bar = bars[index]
        bar["high"] = max(bar["high"], price)
        bar["low"] = min(bar["low"], price)
        bar["close"] = price
        if event["kind"] == "trade":
            bar["volume"] += float(event["qty"])
            if not math.isfinite(bar["volume"]):
                raise ReplayError("NUMERIC_OVERFLOW", "聚合成交量溢出", {"bar_time": bar_time})
        event_bar_indices.append(index)
    return bars, event_bar_indices


def resolve_symbol(
    scheme: Dict[str, Any],
    payload: Dict[str, Any],
    events: Sequence[Dict[str, Any]],
    warnings: List[str],
) -> str:
    """Resolve one replay symbol and validate event/scheme/payload agreement."""
    event_symbols = []
    for event in events:
        symbol = event.get("symbol")
        if symbol and symbol not in event_symbols:
            event_symbols.append(symbol)
    if len(event_symbols) > 1:
        raise ReplayError(
            "SYMBOL_INVALID",
            "单次事件回测只支持一个标的，收到: %s" % ", ".join(event_symbols),
            {"symbols": event_symbols},
        )
    scheme_symbols = scheme.get("symbols") if isinstance(scheme.get("symbols"), list) else []
    if event_symbols and scheme_symbols and event_symbols[0] not in scheme_symbols:
        raise ReplayError(
            "SYMBOL_INVALID",
            "事件标的 %s 不在方案 symbols 中" % event_symbols[0],
            {"symbol": event_symbols[0], "scheme_symbols": scheme_symbols},
        )
    explicit = payload.get("symbol") or scheme.get("symbol") or (event_symbols[0] if event_symbols else None)
    if explicit is None and scheme_symbols:
        explicit = scheme_symbols[0]
        if len(scheme_symbols) > 1:
            warn(warnings, "事件未指定标的，方案包含多个标的；本次仅回放首个标的 %s" % explicit)
    if not isinstance(explicit, str) or not explicit.strip():
        raise ReplayError("SYMBOL_INVALID", "无法确定回放标的，请提供 payload.symbol 或方案 symbols", {"field": "symbol"})
    explicit = explicit.strip()
    if event_symbols and explicit != event_symbols[0]:
        raise ReplayError(
            "SYMBOL_INVALID",
            "payload.symbol 与事件标的不一致",
            {"payload_symbol": explicit, "event_symbol": event_symbols[0]},
        )
    if scheme_symbols and explicit not in scheme_symbols:
        raise ReplayError("SYMBOL_INVALID", "回放标的不在方案 symbols 中", {"symbol": explicit})
    return explicit


def event_quality_stats(events: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """Count event coverage gaps that should surface as replay warnings."""
    trade_events = 0
    orderbook_events = 0
    missing_side = 0
    missing_quotes = 0
    for event in events:
        if event["kind"] == "trade":
            trade_events += 1
            if event["side"] is None:
                missing_side += 1
        else:
            orderbook_events += 1
            if event.get("bid") is None or event.get("ask") is None:
                missing_quotes += 1
    return {
        "trade_events": trade_events,
        "orderbook_events": orderbook_events,
        "missing_side": missing_side,
        "missing_quotes": missing_quotes,
    }


def orderflow_stats(events: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute directional volume and spread statistics for normalized events."""
    buy_volume = 0.0
    sell_volume = 0.0
    unknown_side_volume = 0.0
    spread_sum = 0.0
    spread_bps_sum = 0.0
    spread_samples = 0
    trade_events = 0
    orderbook_events = 0
    for event in events:
        if event["kind"] == "orderbook":
            orderbook_events += 1
            bid = event.get("bid")
            ask = event.get("ask")
            if bid is not None and ask is not None:
                spread = float(ask) - float(bid)
                mid = float(bid) + spread / 2.0
                spread_bps = spread / mid * 10_000.0 if mid > 0.0 else 0.0
                if not math.isfinite(spread_bps):
                    raise ReplayError("NUMERIC_OVERFLOW", "买卖盘价差统计溢出")
                spread_sum = _checked_sum(spread_sum, spread, "买卖盘价差总和")
                spread_bps_sum = _checked_sum(spread_bps_sum, spread_bps, "买卖盘价差 bps 总和")
                spread_samples += 1
            continue
        trade_events += 1
        qty = float(event["qty"])
        if event["side"] == "buy":
            buy_volume = _checked_sum(buy_volume, qty, "主动买入量")
        elif event["side"] == "sell":
            sell_volume = _checked_sum(sell_volume, qty, "主动卖出量")
        else:
            unknown_side_volume = _checked_sum(unknown_side_volume, qty, "未知方向成交量")
    delta = buy_volume - sell_volume
    if not math.isfinite(delta):
        raise ReplayError("NUMERIC_OVERFLOW", "订单流 Delta 计算溢出")
    buy_volume = round_number(buy_volume, 10)
    sell_volume = round_number(sell_volume, 10)
    return {
        "buy_volume": buy_volume,
        "sell_volume": sell_volume,
        "delta": round_number(delta, 10),
        "spread_avg": round_number(spread_sum / spread_samples, 8) if spread_samples else 0.0,
        "spread_bps_avg": round_number(spread_bps_sum / spread_samples, 4) if spread_samples else 0.0,
        "spread_samples": int(spread_samples),
        "trade_events": int(trade_events),
        "orderbook_events": int(orderbook_events),
        "unknown_side_volume": round_number(unknown_side_volume, 10),
    }


__all__ = [
    "ReplayError",
    "MAX_EVENTS",
    "MAX_SYNTHETIC_BARS",
    "MIN_REPLAY_BARS",
    "MAX_WARNINGS",
    "MAX_TIME_MS",
    "round_number",
    "warn",
    "validate_event_container",
    "normalize_events",
    "normalize_synthetic_bars",
    "synthetic_events",
    "aggregate_events",
    "resolve_symbol",
    "event_quality_stats",
    "orderflow_stats",
]
