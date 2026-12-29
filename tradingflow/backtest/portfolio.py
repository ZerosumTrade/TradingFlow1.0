"""Weighted, independent multi-leg backtest orchestration.

Each leg is a normal :class:`BacktestEngine` run with its own allocated initial
balance.  The engine is shallow-copied for the run so that mutable run
configuration is isolated while the history cache (and its lock) is shared.
Portfolio equity is the sum of the independently allocated leg accounts on the
union of their timestamps; gaps are forward-filled and the allocated balance
is used before a leg's first observation.

This module deliberately does not implement shared-capital rebalancing.  A
constant-weight, independently funded portfolio cannot model cash transfers
between legs, so ``rebalance=True`` is rejected instead of being silently
ignored.
"""
from __future__ import annotations

import copy
import time
from typing import Any, Dict, List, Optional, Sequence

from . import metrics as metrics_mod
from .engine import BacktestError
from .portfolio_metrics import (
    ALLOCATION_MODE,
    DAY_MS,
    MAX_LEGS,
    aggregate_portfolio as _aggregate_portfolio,
    leg_metrics as _leg_metrics,
    non_negative_float as _non_negative_float,
    normalise_curve as _normalise_curve,
    normalise_legs as _normalise_legs,
    with_drawdown as _with_drawdown,
)

MAX_CURVE_POINTS = 1000
MAX_TRADES_PER_LEG = 1000


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000.0))


def _failure(started: float, code: str, message: str, details: Any = None) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return {
        "ok": False,
        "allocation_mode": ALLOCATION_MODE,
        "error": error,
        "elapsed_ms": _elapsed_ms(started),
    }


def _engine_for_allocation(
    engine: Any,
    allocation: float,
    fee_rate: Optional[float],
    slippage_bps: Optional[float],
) -> Any:
    """Isolate per-leg account config while sharing the engine history cache."""
    try:
        leg_engine = copy.copy(engine)
    except Exception as exc:
        raise RuntimeError("无法创建独立资金腿引擎：%s" % exc)
    if leg_engine is engine:
        raise RuntimeError("引擎不支持独立配置复制，无法安全分配资金")
    config = dict(getattr(engine, "backtest_config", None) or {})
    config["initial_balance"] = allocation
    # Keep every bar internally for correct time alignment/correlation.  Public
    # leg and portfolio curves are capped after aggregation.
    config["max_equity_points"] = 1_000_000
    if fee_rate is not None:
        config["fee_rate"] = fee_rate
    if slippage_bps is not None:
        config["slippage_bps"] = slippage_bps
    leg_engine.backtest_config = config
    if hasattr(engine, "_history_cache"):
        leg_engine._history_cache = engine._history_cache
    if hasattr(engine, "_history_cache_lock"):
        leg_engine._history_cache_lock = engine._history_cache_lock
    if isinstance(getattr(engine, "symbol_meta", None), dict):
        leg_engine.symbol_meta = dict(engine.symbol_meta)
    return leg_engine


def _public_leg_result(
    spec: Dict[str, Any],
    result: Dict[str, Any],
    curve: List[Dict[str, Any]],
    trades: List[Dict[str, Any]],
) -> Dict[str, Any]:
    allocation = float(spec["allocation"])
    leg_metrics = _leg_metrics(allocation, result, curve, trades)

    full_curve = _with_drawdown(curve, allocation)
    public_curve = metrics_mod.downsample_curve(full_curve, MAX_CURVE_POINTS)
    public_trades = trades[-MAX_TRADES_PER_LEG:]
    return {
        "name": spec["name"],
        "scheme_id": spec["scheme_id"],
        "weight": round(float(spec["weight"]), 10),
        "allocation": round(allocation, 8),
        "allocation_mode": ALLOCATION_MODE,
        "symbols": list(result.get("symbols") or spec["symbols"] or []),
        "timeframe": result.get("timeframe") or spec["timeframe"],
        "source": result.get("source"),
        "metrics": leg_metrics,
        "trades": public_trades,
        "equity_curve": public_curve,
        "trade_count": len(trades),
        "trades_truncated": len(trades) > MAX_TRADES_PER_LEG,
        "equity_curve_truncated": len(full_curve) > MAX_CURVE_POINTS,
    }


def run_portfolio_backtest(engine: Any, legs: Any, payload: Any) -> Dict[str, Any]:
    """Run 1–8 independently funded strategy legs and aggregate their results.

    ``legs`` items contain a resolved ``scheme`` object (preferred) or a
    ``scheme_id`` plus an integration-resolved ``scheme``, a positive ``weight``,
    and optional ``symbols``/``timeframe`` overrides.  ``payload`` accepts
    ``initial_balance``, ``fee_rate``, ``slippage_bps``, ``bars``, ``source`` and
    ``rebalance``.  Weights are normalised; each leg receives its own engine
    configuration and account.  Validation and leg failures are returned as
    ``{"ok": False, "error": {"code": "PORTFOLIO_*", ...}}`` for API mapping.
    """
    started = time.perf_counter()
    if not isinstance(payload, dict):
        return _failure(started, "PORTFOLIO_INVALID", "payload 必须是 JSON 对象")
    if not callable(getattr(engine, "run", None)):
        return _failure(started, "PORTFOLIO_INVALID", "engine 必须提供 run 方法")
    rebalance = payload.get("rebalance", False)
    if rebalance is None:
        rebalance = False
    if not isinstance(rebalance, bool):
        return _failure(started, "PORTFOLIO_INVALID", "rebalance 必须是布尔值")
    if rebalance:
        return _failure(
            started,
            "PORTFOLIO_REBALANCE_UNSUPPORTED",
            "weighted_independent 独立资金分配不支持跨腿资金转移式再平衡",
        )
    try:
        initial_balance, specs = _normalise_legs(engine, legs, payload, max_legs=MAX_LEGS)
    except (TypeError, ValueError, OverflowError) as exc:
        return _failure(started, "PORTFOLIO_INVALID", str(exc))

    completed: List[Dict[str, Any]] = []
    full_curves: List[List[Dict[str, Any]]] = []
    all_trades: List[Dict[str, Any]] = []
    for spec in specs:
        try:
            leg_engine = _engine_for_allocation(
                engine,
                float(spec["allocation"]),
                _non_negative_float(payload["fee_rate"], "fee_rate") if payload.get("fee_rate") is not None else None,
                _non_negative_float(payload["slippage_bps"], "slippage_bps") if payload.get("slippage_bps") is not None else None,
            )
            kwargs: Dict[str, Any] = {}
            if spec["symbols"] is not None:
                kwargs["symbols"] = list(spec["symbols"])
            if spec["timeframe"] is not None:
                kwargs["timeframe"] = spec["timeframe"]
            if payload.get("bars") is not None:
                kwargs["bars"] = int(payload["bars"])
            if payload.get("source") is not None:
                kwargs["source_id"] = str(payload["source"]).strip()
            result = leg_engine.run(copy.deepcopy(spec["scheme"]), **kwargs)
            if not isinstance(result, dict):
                raise ValueError("engine.run 返回结果必须是对象")
            curve = _normalise_curve(result.get("equity_curve"))
            raw_trades = result.get("trades")
            if raw_trades is None:
                raw_trades = []
            if not isinstance(raw_trades, list) or any(not isinstance(trade, dict) for trade in raw_trades):
                raise ValueError("engine.run 返回的 trades 必须是对象数组")
            public_leg = _public_leg_result(spec, result, curve, raw_trades)
        except BacktestError as exc:
            return _failure(
                started,
                "PORTFOLIO_LEG_FAILED",
                "策略腿 %s 回测失败：%s" % (spec["name"], getattr(exc, "message", str(exc))),
                {
                    "leg_index": spec["index"],
                    "name": spec["name"],
                    "scheme_id": spec["scheme_id"],
                    "cause_code": getattr(exc, "code", None),
                    "cause_details": getattr(exc, "details", None),
                },
            )
        except Exception as exc:
            return _failure(
                started,
                "PORTFOLIO_LEG_FAILED",
                "策略腿 %s 回测失败：%s" % (spec["name"], str(exc)),
                {"leg_index": spec["index"], "name": spec["name"], "scheme_id": spec["scheme_id"]},
            )
        completed.append(public_leg)
        full_curves.append(curve)
        all_trades.extend(raw_trades)

    try:
        portfolio = _aggregate_portfolio(
            initial_balance,
            specs,
            completed,
            full_curves,
            all_trades,
            max_curve_points=MAX_CURVE_POINTS,
        )
    except Exception as exc:
        return _failure(started, "PORTFOLIO_AGGREGATION_FAILED", "组合结果汇总失败：%s" % str(exc))
    return {
        "ok": True,
        "allocation_mode": ALLOCATION_MODE,
        "rebalance": False,
        "legs": completed,
        "portfolio": portfolio,
        "elapsed_ms": _elapsed_ms(started),
    }


__all__ = [
    "run_portfolio_backtest",
    "MAX_LEGS",
    "MAX_CURVE_POINTS",
    "MAX_TRADES_PER_LEG",
    "ALLOCATION_MODE",
]
