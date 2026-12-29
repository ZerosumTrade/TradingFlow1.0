"""回测绩效指标与权益曲线工具（纯函数，便于单测）。"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

YEAR_MS = 365 * 24 * 60 * 60 * 1000
MIN_ANNUALIZE_SPAN_MS = 24 * 60 * 60 * 1000


def annualized_return_pct(
    initial_balance: Any, final_equity: Any, span_ms: Any
) -> Optional[float]:
    """按回测区间几何年化收益（%，365 天/年）。

    annualized = ((final / initial) ** (YEAR_MS / span_ms) - 1) * 100
    - 区间不足 1 天 / 资金/时间无效 → None（短区间年化无参考意义，不计算）；
    - final_equity <= 0 → -100.0%（本金全部亏损）；
    - 巨大数值/溢出 → None（由调用方显示 —）。
    注意：span_ms 使用回测首根到末根 K 线的时间跨度（首尾 equity_curve 时间）。
    """
    try:
        initial = float(initial_balance)
        final = float(final_equity)
        span = float(span_ms)
    except (TypeError, ValueError, OverflowError):
        return None
    if (
        not math.isfinite(initial)
        or not math.isfinite(final)
        or not math.isfinite(span)
        or initial <= 0
        or span < MIN_ANNUALIZE_SPAN_MS
    ):
        return None
    if final <= 0:
        return -100.0
    try:
        value = math.expm1(math.log(final / initial) * (YEAR_MS / span)) * 100.0
    except (OverflowError, ValueError, ZeroDivisionError):
        return None
    if not math.isfinite(value):
        return None
    return round(value, 4)


def result_period_days(result: Any) -> Optional[float]:
    """回测区间天数（优先 metrics.period_days；旧结果用首尾权益点时间回退）。"""
    if not isinstance(result, dict):
        return None
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    pd = metrics.get("period_days")
    try:
        if pd is not None and math.isfinite(float(pd)) and float(pd) > 0:
            return round(float(pd), 4)
    except (TypeError, ValueError, OverflowError):
        pass
    curve = result.get("equity_curve") if isinstance(result.get("equity_curve"), list) else []
    try:
        if len(curve) >= 2:
            span = float(curve[-1].get("time")) - float(curve[0].get("time"))
            if math.isfinite(span) and span > 0:
                return round(span / 86400000.0, 4)
    except (TypeError, ValueError, AttributeError):
        pass
    return None


def result_annualized_return_pct(result: Any) -> Optional[float]:
    """结果年化收益（%）；新结果读 metrics，旧结果按首尾权益/时间回退计算。"""
    if not isinstance(result, dict):
        return None
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    val = metrics.get("annualized_return_pct")
    try:
        if val is not None and math.isfinite(float(val)):
            return round(float(val), 4)
    except (TypeError, ValueError, OverflowError):
        pass
    initial = metrics.get("initial_balance")
    final = metrics.get("final_equity")
    curve = result.get("equity_curve") if isinstance(result.get("equity_curve"), list) else []
    if initial is None and curve:
        initial = curve[0].get("equity")
    if final is None and curve:
        final = curve[-1].get("equity")
    span_ms: Optional[float] = None
    try:
        if len(curve) >= 2:
            span_ms = float(curve[-1].get("time")) - float(curve[0].get("time"))
    except (TypeError, ValueError, AttributeError):
        span_ms = None
    if span_ms is None:
        pd = result_period_days(result)
        if pd is not None:
            span_ms = pd * 86400000.0
    return annualized_return_pct(initial, final, span_ms)


def _safe_div(a: float, b: float, default: float = 0.0) -> float:
    if not b:
        return default
    return a / b


def max_drawdown(equity_values: List[float]) -> Tuple[float, int, int]:
    """返回 (最大回撤百分比[正数], 峰值索引, 谷值索引)。"""
    if not equity_values:
        return 0.0, 0, 0
    peak = equity_values[0]
    peak_idx = 0
    worst = 0.0
    worst_peak_idx = 0
    worst_trough_idx = 0
    for idx, value in enumerate(equity_values):
        if value > peak:
            peak = value
            peak_idx = idx
        dd = (peak - value) / peak * 100.0 if peak > 0 else 0.0
        if dd > worst:
            worst = dd
            worst_peak_idx = peak_idx
            worst_trough_idx = idx
    return worst, worst_peak_idx, worst_trough_idx


def compute_sharpe(
    equity_values: List[float],
    timeframe: str,
    risk_free_rate: float = 0.0,
) -> float:
    """按 bar 收益率年化夏普（样本标准差，无风险利率为年化值）。"""
    from ..timeframes import TF_MS

    if len(equity_values) < 3:
        return 0.0
    tf_ms = TF_MS.get(timeframe)
    if not tf_ms:
        return 0.0
    returns: List[float] = []
    for prev, cur in zip(equity_values[:-1], equity_values[1:]):
        if prev and prev > 0:
            returns.append(cur / prev - 1.0)
        else:
            returns.append(0.0)
    if len(returns) < 2:
        return 0.0
    periods_per_year = YEAR_MS / float(tf_ms)
    rf_period = float(risk_free_rate or 0.0) / periods_per_year
    excess = [r - rf_period for r in returns]
    mean = sum(excess) / len(excess)
    variance = sum((r - mean) ** 2 for r in excess) / (len(excess) - 1)
    std = math.sqrt(max(variance, 0.0))
    if std <= 1e-12:
        return 0.0
    value = mean / std * math.sqrt(periods_per_year)
    if not math.isfinite(value):
        return 0.0
    return round(value, 4)


def build_trade_metrics(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(trades)
    wins = [t for t in trades if float(t.get("pnl") or 0.0) > 0]
    losses = [t for t in trades if float(t.get("pnl") or 0.0) < 0]
    gross_profit = sum(float(t.get("pnl") or 0.0) for t in wins)
    gross_loss = sum(float(t.get("pnl") or 0.0) for t in losses)
    if total == 0:
        profit_factor = 0.0
    elif gross_loss < 0:
        profit_factor = round(gross_profit / abs(gross_loss), 4)
    else:
        profit_factor = 999.0 if gross_profit > 0 else 0.0
    total_pnl = sum(float(t.get("pnl") or 0.0) for t in trades)
    total_fees = sum(float(t.get("fees") or 0.0) for t in trades)
    bars_held = [float(t.get("bars_held") or 0) for t in trades]
    long_trades_list = [t for t in trades if t.get("side") == "long"]
    short_trades_list = [t for t in trades if t.get("side") == "short"]
    long_pnl = sum(float(t.get("pnl") or 0.0) for t in long_trades_list)
    short_pnl = sum(float(t.get("pnl") or 0.0) for t in short_trades_list)
    long_wins = len([t for t in long_trades_list if float(t.get("pnl") or 0.0) > 0])
    short_wins = len([t for t in short_trades_list if float(t.get("pnl") or 0.0) > 0])
    return {
        "total_trades": total,
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": round(_safe_div(len(wins) * 100.0, total), 2) if total else 0.0,
        "profit_factor": profit_factor,
        "total_fees": round(total_fees, 6),
        "avg_trade_pnl": round(_safe_div(total_pnl, total), 6) if total else 0.0,
        "avg_bars_held": round(_safe_div(sum(bars_held), total), 2) if total else 0.0,
        "long_trades": len([t for t in trades if t.get("side") == "long"]),
        "short_trades": len([t for t in trades if t.get("side") == "short"]),
        # v4.6：多仓 / 空仓（空头持仓）分别的已实现净盈亏与胜率；pnl 为扣费后净额，
        # long_profit + short_profit == 全部已实现 pnl（无未平仓时 == net_profit）。
        "long_profit": round(long_pnl, 6),
        "short_profit": round(short_pnl, 6),
        "long_winning_trades": long_wins,
        "short_winning_trades": short_wins,
        "long_win_rate_pct": round(long_wins * 100.0 / len(long_trades_list), 2) if long_trades_list else 0.0,
        "short_win_rate_pct": round(short_wins * 100.0 / len(short_trades_list), 2) if short_trades_list else 0.0,
    }


def result_long_short_stats(result: Any) -> Dict[str, Any]:
    """多仓/空仓（空头）分别盈利与胜率；旧结果从 trades 回退计算。"""
    empty: Dict[str, Any] = {
        "long_profit": 0.0,
        "short_profit": 0.0,
        "long_trades": 0,
        "short_trades": 0,
        "long_winning_trades": 0,
        "short_winning_trades": 0,
        "long_win_rate_pct": 0.0,
        "short_win_rate_pct": 0.0,
    }
    if not isinstance(result, dict):
        return empty
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    trades = result.get("trades") if isinstance(result.get("trades"), list) else []
    computed = build_trade_metrics([t for t in trades if isinstance(t, dict)]) if trades else None
    out = dict(empty)
    for key in empty:
        raw = metrics.get(key)
        if raw is None and computed is not None:
            raw = computed.get(key)
        if key in ("long_trades", "short_trades", "long_winning_trades", "short_winning_trades"):
            try:
                out[key] = int(raw or 0)
            except (TypeError, ValueError):
                out[key] = 0
        else:
            try:
                out[key] = round(float(raw), 6) if raw is not None and math.isfinite(float(raw)) else 0.0
            except (TypeError, ValueError, OverflowError):
                out[key] = 0.0
    return out


def downsample_curve(curve: List[Dict[str, Any]], max_points: int) -> List[Dict[str, Any]]:
    """下采样权益曲线，保留首尾、最大回撤谷值/峰值与等距采样点。"""
    if max_points is None or max_points <= 0:
        max_points = 400
    max_points = int(max_points)
    n = len(curve)
    if n <= max_points:
        return list(curve)
    if max_points < 4:
        max_points = 4
    equities = [float(p.get("equity") or 0.0) for p in curve]
    _, peak_idx, trough_idx = max_drawdown(equities)
    keep = {0, n - 1, peak_idx, trough_idx}
    # 还保留最高权益点（可能不同于峰值索引）
    try:
        keep.add(max(range(n), key=lambda i: equities[i]))
    except ValueError:
        pass
    slots = max_points - len(keep)
    if slots > 0:
        step = (n - 1) / float(slots + 1)
        for k in range(1, slots + 1):
            idx = int(round(k * step))
            if 0 <= idx < n:
                keep.add(idx)
    # 若因取整重名导致不足，按等距补齐
    if len(keep) < max_points:
        step = (n - 1) / float(max_points - 1)
        for k in range(max_points):
            keep.add(int(round(k * step)))
    chosen = sorted(keep)[:max_points]
    return [curve[i] for i in chosen]


def benchmark_curve(
    times: List[int],
    close_by_symbol: Dict[str, Dict[int, float]],
    initial_balance: float,
    last_close_before: Optional[Dict[int, float]] = None,
) -> List[float]:
    """等权买入持有基准：以每个标的首个收盘价为基准，初始资金等权分配。"""
    closing: Dict[str, Dict[int, float]] = close_by_symbol
    base: Dict[str, float] = {}
    for sym, mapping in closing.items():
        if mapping:
            first_time = min(mapping)
            first_close = float(mapping[first_time] or 0.0)
            if first_close > 0:
                base[sym] = first_close
    if not base:
        return [float(initial_balance)] * len(times)
    lasts: Dict[str, float] = {sym: base[sym] for sym in base}
    out: List[float] = []
    for t in times:
        ratios = []
        for sym, base_price in base.items():
            price = closing.get(sym, {}).get(t)
            if price is not None and price > 0:
                lasts[sym] = float(price)
            ratios.append(lasts[sym] / base_price)
        out.append(float(initial_balance) * (sum(ratios) / len(ratios)))
    return out
