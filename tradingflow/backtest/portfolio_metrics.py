"""Validation, curve alignment, and metrics for independent portfolio legs.

The helpers in this module are deterministic and side-effect free apart from
copying caller-owned scheme data during validation.  They do not run strategy
legs or mutate engine configuration.
"""
from __future__ import annotations

import copy
import json
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..timeframes import is_valid_timeframe
from . import metrics as metrics_mod

MAX_LEGS = 8
DAY_MS = 24 * 60 * 60 * 1000
ALLOCATION_MODE = "weighted_independent"


def finite_float(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError("%s 必须是有限数字" % label)
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("%s 必须是有限数字" % label)
    if not math.isfinite(number):
        raise ValueError("%s 必须是有限数字" % label)
    return number


def positive_float(value: Any, label: str) -> float:
    number = finite_float(value, label)
    if number <= 0:
        raise ValueError("%s 必须大于 0" % label)
    return number


def non_negative_float(value: Any, label: str) -> float:
    number = finite_float(value, label)
    if number < 0:
        raise ValueError("%s 不能小于 0" % label)
    return number


def default_initial_balance(engine: Any) -> float:
    """Read the engine default without changing its configuration."""
    effective = getattr(engine, "effective_backtest_config", None)
    if callable(effective):
        try:
            cfg = effective()
            if isinstance(cfg, dict) and cfg.get("initial_balance") is not None:
                return positive_float(cfg["initial_balance"], "initial_balance")
        except Exception:
            pass
    cfg = getattr(engine, "backtest_config", None)
    if isinstance(cfg, dict) and cfg.get("initial_balance") is not None:
        return positive_float(cfg["initial_balance"], "initial_balance")
    return 100000.0


def scheme_key(scheme: Dict[str, Any]) -> str:
    scheme_id = str(scheme.get("id") or "").strip()
    if scheme_id:
        return "id:%s" % scheme_id
    try:
        canonical = json.dumps(scheme, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        canonical = repr(scheme)
    return "scheme:%s" % canonical


def validate_symbols(value: Any) -> Optional[List[str]]:
    if value is None:
        return None
    if not isinstance(value, list) or not value:
        raise ValueError("symbols 必须为非空数组")
    symbols: List[str] = []
    for raw in value:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("symbols 元素必须为非空字符串")
        symbol = raw.strip()
        if symbol not in symbols:
            symbols.append(symbol)
    return symbols


def normalise_legs(
    engine: Any,
    legs: Any,
    payload: Dict[str, Any],
    *,
    max_legs: Optional[int] = None,
) -> Tuple[float, List[Dict[str, Any]]]:
    """Validate leg specifications and normalize weights into allocations."""
    if not isinstance(legs, list):
        raise ValueError("legs 必须是数组")
    if not legs:
        raise ValueError("legs 至少需要 1 条策略腿")
    limit = MAX_LEGS if max_legs is None else max_legs
    if len(legs) > limit:
        raise ValueError("legs 最多支持 %d 条策略腿" % limit)

    initial_balance = (
        positive_float(payload["initial_balance"], "initial_balance")
        if payload.get("initial_balance") is not None
        else default_initial_balance(engine)
    )
    fee_rate = (
        non_negative_float(payload["fee_rate"], "fee_rate")
        if payload.get("fee_rate") is not None
        else None
    )
    slippage_bps = (
        non_negative_float(payload["slippage_bps"], "slippage_bps")
        if payload.get("slippage_bps") is not None
        else None
    )

    bars: Optional[int] = None
    if payload.get("bars") is not None:
        if isinstance(payload["bars"], bool):
            raise ValueError("bars 必须是 10–16000 的整数")
        try:
            bars = int(payload["bars"])
        except (TypeError, ValueError, OverflowError):
            raise ValueError("bars 必须是 10–16000 的整数")
        if isinstance(payload["bars"], float) and not payload["bars"].is_integer():
            raise ValueError("bars 必须是 10–16000 的整数")
        if bars < 10 or bars > 16000:
            raise ValueError("bars 必须是 10–16000 的整数")

    if payload.get("source") is not None:
        if not isinstance(payload["source"], str) or not payload["source"].strip():
            raise ValueError("source 必须为非空字符串")

    specs: List[Dict[str, Any]] = []
    seen: set = set()
    weights: List[float] = []
    for index, raw_leg in enumerate(legs):
        label = "legs[%d]" % index
        if not isinstance(raw_leg, dict):
            raise ValueError("%s 必须是对象" % label)
        weight = positive_float(raw_leg.get("weight"), "%s.weight" % label)
        weights.append(weight)

        scheme = raw_leg.get("scheme")
        scheme_id = raw_leg.get("scheme_id")
        if scheme is None:
            if not isinstance(scheme_id, str) or not scheme_id.strip():
                raise ValueError("%s 需要 scheme 对象或非空 scheme_id" % label)
            raise ValueError("%s.scheme_id 必须先解析为 scheme 对象" % label)
        if not isinstance(scheme, dict) or not scheme:
            raise ValueError("%s.scheme 必须为非空对象" % label)
        scheme = copy.deepcopy(scheme)
        if scheme.get("id") is not None:
            if not isinstance(scheme["id"], str) or not scheme["id"].strip():
                raise ValueError("%s.scheme.id 必须为非空字符串" % label)
            scheme["id"] = scheme["id"].strip()
        if scheme_id is not None:
            if not isinstance(scheme_id, str) or not scheme_id.strip():
                raise ValueError("%s.scheme_id 必须为非空字符串" % label)
            scheme_id = scheme_id.strip()
            existing_id = str(scheme.get("id") or "").strip()
            if existing_id and existing_id != scheme_id:
                raise ValueError("%s.scheme.id 与 scheme_id 不一致" % label)
            scheme["id"] = scheme_id
        scheme_id = str(scheme.get("id") or "").strip() or None
        key = scheme_key(scheme)
        if key in seen:
            raise ValueError("%s 重复的方案：%s" % (label, scheme_id or "无 id 的相同方案"))
        seen.add(key)

        symbols = validate_symbols(raw_leg.get("symbols"))
        timeframe = raw_leg.get("timeframe")
        if timeframe is not None:
            if not isinstance(timeframe, str) or not is_valid_timeframe(timeframe.strip()):
                raise ValueError("%s.timeframe 非法" % label)
            timeframe = timeframe.strip()

        name = str(scheme.get("name") or scheme_id or ("Leg %d" % (index + 1))).strip()
        specs.append({
            "index": index,
            "name": name,
            "scheme": scheme,
            "scheme_id": scheme_id,
            "weight": weight,
            "symbols": symbols,
            "timeframe": timeframe,
        })

    total_weight = math.fsum(weights)
    if not math.isfinite(total_weight) or total_weight <= 0:
        raise ValueError("权重总和必须是有限正数")
    for spec in specs:
        normalised = spec["weight"] / total_weight
        spec["weight"] = normalised
        spec["allocation"] = initial_balance * normalised
        if not math.isfinite(spec["allocation"]) or spec["allocation"] <= 0:
            raise ValueError("权重分配后每条腿的资金必须为有限正数")
    return initial_balance, specs


def normalise_curve(raw_curve: Any) -> List[Dict[str, Any]]:
    """Validate, de-duplicate, and chronologically order an equity curve."""
    if not isinstance(raw_curve, list) or not raw_curve:
        raise ValueError("权益曲线不能为空")
    by_time: Dict[int, Dict[str, Any]] = {}
    for raw in raw_curve:
        if not isinstance(raw, dict):
            raise ValueError("权益曲线点必须是对象")
        try:
            timestamp = int(raw["time"])
            equity = finite_float(raw["equity"], "equity")
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("权益曲线包含非法时间或权益：%s" % exc)
        if timestamp <= 0:
            raise ValueError("权益曲线时间必须为正向毫秒时间戳")
        point: Dict[str, Any] = {"time": timestamp, "equity": equity}
        if raw.get("benchmark") is not None:
            try:
                point["benchmark"] = finite_float(raw["benchmark"], "benchmark")
            except ValueError:
                pass
        by_time[timestamp] = point
    if not by_time:
        raise ValueError("权益曲线不能为空")
    return [by_time[timestamp] for timestamp in sorted(by_time)]


def with_drawdown(curve: List[Dict[str, Any]], initial_balance: float) -> List[Dict[str, Any]]:
    peak = max(initial_balance, curve[0]["equity"]) if curve else initial_balance
    out: List[Dict[str, Any]] = []
    for point in curve:
        equity = float(point["equity"])
        peak = max(peak, equity)
        drawdown = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
        item = {
            "time": int(point["time"]),
            "equity": round(equity, 6),
            "drawdown_pct": round(drawdown, 6),
        }
        if "benchmark" in point:
            item["benchmark"] = round(float(point["benchmark"]), 6)
        out.append(item)
    return out


def daily_last_equity(curve: Sequence[Dict[str, Any]]) -> Dict[int, float]:
    daily: Dict[int, float] = {}
    for point in curve:
        day = (int(point["time"]) // DAY_MS) * DAY_MS
        daily[day] = float(point["equity"])
    return daily


def daily_returns(curve: Sequence[Dict[str, Any]]) -> Dict[int, float]:
    """UTC daily close-to-close returns, forward-filling missing days in-range."""
    daily = daily_last_equity(curve)
    if len(daily) < 2:
        return {}
    first_day, last_day = min(daily), max(daily)
    returns: Dict[int, float] = {}
    previous: Optional[float] = None
    day = first_day
    # Real market histories are far below this guard.  For pathological input,
    # fall back to observed days rather than looping over an unbounded range.
    observed_days = sorted(daily)
    use_calendar_days = (last_day - first_day) // DAY_MS <= 20000
    candidates: Iterable[int] = range(first_day, last_day + DAY_MS, DAY_MS) if use_calendar_days else observed_days
    for day in candidates:
        value = daily.get(day, previous)
        if value is None:
            continue
        if previous is not None and previous > 0 and value >= 0:
            returns[day] = value / previous - 1.0
        previous = value
    return returns


def sharpe_from_returns(returns: Sequence[float]) -> float:
    if len(returns) < 2:
        return 0.0
    mean = math.fsum(returns) / len(returns)
    variance = math.fsum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    std = math.sqrt(max(variance, 0.0))
    if std <= 1e-12:
        return 0.0
    value = mean / std * math.sqrt(365.0)
    return round(value, 4) if math.isfinite(value) else 0.0


def correlation_matrix(curves: Sequence[List[Dict[str, Any]]]) -> Tuple[List[List[Optional[float]]], List[List[int]], List[int]]:
    count = len(curves)
    returns = [daily_returns(curve) for curve in curves]
    matrix: List[List[Optional[float]]] = [[None for _ in range(count)] for _ in range(count)]
    observations: List[List[int]] = [[0 for _ in range(count)] for _ in range(count)]
    for i in range(count):
        observations[i][i] = len(returns[i])
        matrix[i][i] = 1.0 if len(returns[i]) >= 2 else None
        for j in range(i + 1, count):
            common = sorted(set(returns[i]).intersection(returns[j]))
            observations[i][j] = observations[j][i] = len(common)
            if len(common) < 2:
                continue
            left = [returns[i][day] for day in common]
            right = [returns[j][day] for day in common]
            left_mean = math.fsum(left) / len(left)
            right_mean = math.fsum(right) / len(right)
            left_var = math.fsum((value - left_mean) ** 2 for value in left)
            right_var = math.fsum((value - right_mean) ** 2 for value in right)
            # A constant return series has undefined correlation.  Compare
            # ranges first so floating-point noise around a constant mean is
            # not mistaken for a tiny but investable variance.
            if max(left) - min(left) <= 1e-12 or max(right) - min(right) <= 1e-12:
                continue
            covariance = math.fsum((a - left_mean) * (b - right_mean) for a, b in zip(left, right))
            value = covariance / math.sqrt(left_var * right_var)
            if math.isfinite(value):
                rounded = round(max(-1.0, min(1.0, value)), 6)
                matrix[i][j] = matrix[j][i] = rounded
    all_days = set()
    for series in returns:
        all_days.update(series)
    correlation_days = sorted(day for day in all_days if sum(day in series for series in returns) >= 2)
    return matrix, observations, correlation_days


def leg_metrics(
    allocation: float,
    result: Dict[str, Any],
    curve: List[Dict[str, Any]],
    trades: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Fill missing per-leg metrics and refresh allocation-dependent values."""
    raw_metrics = result.get("metrics")
    metrics: Dict[str, Any] = dict(raw_metrics) if isinstance(raw_metrics, dict) else {}
    metrics["initial_balance"] = round(allocation, 4)
    final_equity = float(curve[-1]["equity"])
    span_ms = int(curve[-1]["time"]) - int(curve[0]["time"]) if len(curve) >= 2 else 0
    defaults = {
        "final_equity": round(final_equity, 4),
        "net_profit": round(final_equity - allocation, 4),
        "total_return_pct": round((final_equity / allocation - 1.0) * 100.0, 4) if allocation > 0 else 0.0,
        "annualized_return_pct": metrics_mod.annualized_return_pct(allocation, final_equity, span_ms),
        "period_days": round(span_ms / 86400000.0, 4) if span_ms > 0 else 0.0,
        "max_drawdown_pct": round(metrics_mod.max_drawdown([allocation] + [float(p["equity"]) for p in curve])[0], 4),
        "sharpe": sharpe_from_returns(list(daily_returns(curve).values())),
    }
    for key, value in defaults.items():
        metrics.setdefault(key, value)
    metrics.update(metrics_mod.build_trade_metrics(trades))
    metrics["total_trades"] = len(trades)
    metrics["trade_count"] = len(trades)
    return metrics


def portfolio_metrics(
    initial_balance: float,
    curve: List[Dict[str, Any]],
    trades: List[Dict[str, Any]],
    leg_metrics: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    final_equity = float(curve[-1]["equity"]) if curve else initial_balance
    net_profit = final_equity - initial_balance
    total_return = net_profit / initial_balance * 100.0 if initial_balance > 0 else 0.0
    values = [float(point["equity"]) for point in curve]
    max_drawdown = metrics_mod.max_drawdown([initial_balance] + values)[0] if values else 0.0
    span_ms = int(curve[-1]["time"]) - int(curve[0]["time"]) if len(curve) >= 2 else 0
    trade_metrics = metrics_mod.build_trade_metrics(trades)
    metrics: Dict[str, Any] = {
        "initial_balance": round(initial_balance, 4),
        "final_equity": round(final_equity, 4),
        "net_profit": round(net_profit, 4),
        "total_return_pct": round(total_return, 4),
        "annualized_return_pct": metrics_mod.annualized_return_pct(initial_balance, final_equity, span_ms),
        "period_days": round(span_ms / 86400000.0, 4) if span_ms > 0 else 0.0,
        "max_drawdown_pct": round(max_drawdown, 4),
        "sharpe": sharpe_from_returns(list(daily_returns(curve).values())),
        "sharpe_frequency": "daily",
        "trade_count": len(trades),
        "leg_count": len(leg_metrics),
        "risk_halted": any(bool(item.get("risk_halted")) for item in leg_metrics),
    }
    metrics.update(trade_metrics)
    metrics["total_trades"] = len(trades)
    metrics["trade_count"] = len(trades)
    return metrics


def align_curves(
    specs: Sequence[Dict[str, Any]],
    curves: Sequence[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Sum leg accounts on their timestamp union with forward-filled gaps."""
    timestamps = sorted({int(point["time"]) for curve in curves for point in curve})
    positions = [0] * len(curves)
    last_equity = [float(spec["allocation"]) for spec in specs]
    combined: List[Dict[str, Any]] = []
    for timestamp in timestamps:
        equity = 0.0
        for index, curve in enumerate(curves):
            position = positions[index]
            while position < len(curve) and int(curve[position]["time"]) <= timestamp:
                last_equity[index] = float(curve[position]["equity"])
                position += 1
            positions[index] = position
            # Leg equity is already denominated in its independently allocated
            # capital.  Multiplying by weight again would double-count the
            # allocation; the portfolio is the sum of the sub-accounts.
            equity += last_equity[index]
        combined.append({"time": timestamp, "equity": equity})
    return combined


def aggregate_portfolio(
    initial_balance: float,
    specs: Sequence[Dict[str, Any]],
    public_legs: Sequence[Dict[str, Any]],
    curves: Sequence[List[Dict[str, Any]]],
    all_trades: List[Dict[str, Any]],
    *,
    max_curve_points: int,
) -> Dict[str, Any]:
    """Build aligned portfolio equity, aggregate metrics, and correlations."""
    combined = with_drawdown(align_curves(specs, curves), initial_balance)
    leg_metric_values = [leg["metrics"] for leg in public_legs]
    metrics = portfolio_metrics(initial_balance, combined, all_trades, leg_metric_values)
    correlation, observation_counts, correlation_days = correlation_matrix(curves)
    public_curve = metrics_mod.downsample_curve(combined, max_curve_points)
    return {
        "allocation_mode": ALLOCATION_MODE,
        "metrics": metrics,
        "equity_curve": public_curve,
        "equity_curve_truncated": len(combined) > max_curve_points,
        "correlation": correlation,
        "correlation_observation_counts": observation_counts,
        "correlation_days": correlation_days,
        "trade_count": len(all_trades),
    }


__all__ = [
    "MAX_LEGS",
    "DAY_MS",
    "ALLOCATION_MODE",
    "finite_float",
    "positive_float",
    "non_negative_float",
    "default_initial_balance",
    "scheme_key",
    "validate_symbols",
    "normalise_legs",
    "normalise_curve",
    "with_drawdown",
    "daily_last_equity",
    "daily_returns",
    "sharpe_from_returns",
    "correlation_matrix",
    "leg_metrics",
    "portfolio_metrics",
    "align_curves",
    "aggregate_portfolio",
]
