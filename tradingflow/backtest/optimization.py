"""策略参数寻优与前向验证。

优化器只在内存中运行候选方案，不写入结果仓库。行情通过
:meth:`tradingflow.backtest.engine.BacktestEngine.load_history` 预加载一次，随后每个候选
组合只重算因子序列与回测；最终 ``best.result`` 是完整回测结果，交由 controller 保存。
"""
from __future__ import annotations

import copy
import random
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..contracts.strategy import (
    MAX_OPTIMIZATION_TRIALS as MAX_TRIALS_LIMIT,
    STRATEGY_OBJECTIVES as OBJECTIVES,
    SearchSpaceError,
    is_finite_number as _is_finite_number,
    validate_position_size_pct,
    validate_search_space,
)
from .engine import BacktestError, BacktestValidationError

FORWARD_TOP_N = 5
DEFAULT_SEED = 42
ROBUSTNESS_EPSILON = 1e-12


def _invalid(message: str, errors: Optional[List[str]] = None) -> None:
    raise BacktestValidationError(message, errors or [message], code="OPTIMIZATION_INVALID")


def _validate_search_space(scheme: Dict[str, Any], raw_space: Any) -> List[Dict[str, Any]]:
    try:
        return validate_search_space(scheme, raw_space)
    except SearchSpaceError as exc:
        _invalid(str(exc), exc.errors)


def _candidate_indices(dimensions: Sequence[Dict[str, Any]], max_trials: int, sampling: str, seed: int) -> List[int]:
    total = 1
    for dimension in dimensions:
        total *= len(dimension["values"])
    use_grid = sampling == "grid" or (sampling == "auto" and total <= max_trials)
    if use_grid:
        return list(range(min(total, max_trials)))
    if total <= max_trials:
        return list(range(total))
    # Floyd 无放回采样：无需 materialize 巨大的笛卡尔积，且结果确定。
    chosen: set = set()
    rng = random.Random(seed)
    for upper in range(total - max_trials, total):
        candidate = rng.randrange(upper + 1)
        chosen.add(upper if candidate in chosen else candidate)
    return sorted(chosen)


def _params_for_index(dimensions: Sequence[Dict[str, Any]], index: int) -> Dict[str, Dict[str, Any]]:
    remainder = int(index)
    values: List[Any] = [None] * len(dimensions)
    for pos in range(len(dimensions) - 1, -1, -1):
        size = len(dimensions[pos]["values"])
        remainder, values[pos] = divmod(remainder, size)
    params: Dict[str, Dict[str, Any]] = {}
    for dimension, value_index in zip(dimensions, values):
        params.setdefault(dimension["factor_id"], {})[dimension["param"]] = dimension["values"][value_index]
    return params


def _scheme_with_params(scheme: Dict[str, Any], params: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    candidate = copy.deepcopy(scheme)
    for factor in candidate.get("factors") or []:
        if not isinstance(factor, dict):
            continue
        factor_params = params.get(factor.get("id"))
        if not factor_params:
            continue
        target = factor.setdefault("params", {})
        if not isinstance(target, dict):
            raise BacktestError("因子 params 格式非法", code="SCHEME_INVALID")
        for key, value in factor_params.items():
            target[key] = value
    return candidate


def _objective_score(objective: str, metrics: Dict[str, Any]) -> float:
    raw = metrics.get(objective)
    if not _is_finite_number(raw):
        raise BacktestError(
            "回测结果缺少有效目标指标：%s" % objective,
            code="OPTIMIZATION_RESULT_INVALID",
            details={"objective": objective, "value": raw},
        )
    value = float(raw)
    return -value if objective == "max_drawdown_pct" else value


def _history_view(loaded: Dict[str, Any], klines: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    view = dict(loaded)
    view["klines"] = klines
    view["symbols"] = list(klines.keys())
    view["bars"] = max((len(rows) for rows in klines.values()), default=0)
    return view


def _split_history(loaded: Dict[str, Any], train_ratio: float) -> Tuple[Dict[str, Any], Dict[str, Any], int]:
    klines = loaded.get("klines") if isinstance(loaded, dict) else None
    if not isinstance(klines, dict) or not klines:
        raise BacktestError("前向验证需要预加载行情", code="OPTIMIZATION_PRELOAD_REQUIRED")
    times = sorted({int(bar["time"]) for rows in klines.values() for bar in rows})
    if len(times) < 4:
        raise BacktestValidationError(
            "前向验证至少需要 4 个不同时间点的 K 线",
            ["当前时间点：%d" % len(times)],
            code="OPTIMIZATION_INVALID",
        )
    train_count = int(len(times) * train_ratio)
    if train_count < 2 or len(times) - train_count < 2:
        raise BacktestValidationError(
            "train_ratio 导致训练或样本外区间不足 2 根 K 线",
            ["请调整 train_ratio"],
            code="OPTIMIZATION_INVALID",
        )
    split_time = times[train_count]
    train_klines: Dict[str, List[Dict[str, Any]]] = {}
    forward_klines: Dict[str, List[Dict[str, Any]]] = {}
    for symbol, rows in klines.items():
        train_rows = [dict(bar) for bar in rows if int(bar["time"]) < split_time]
        forward_rows = [dict(bar) for bar in rows if int(bar["time"]) >= split_time]
        if len(train_rows) < 2 or len(forward_rows) < 2:
            raise BacktestValidationError(
                "标的 %s 在训练或样本外区间不足 2 根 K 线" % symbol,
                ["请扩大数据范围或调整 train_ratio"],
                code="OPTIMIZATION_INVALID",
            )
        train_klines[symbol] = train_rows
        forward_klines[symbol] = forward_rows
    return _history_view(loaded, train_klines), _history_view(loaded, forward_klines), split_time


def _load_once(engine: Any, scheme: Dict[str, Any], payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    loader = getattr(engine, "load_history", None)
    if not callable(loader):
        return None
    kwargs: Dict[str, Any] = {}
    values = {
        "symbols": payload.get("symbols") or scheme.get("symbols"),
        "timeframe": payload.get("timeframe") or scheme.get("timeframe"),
        "bars": payload.get("bars"),
        "source_id": payload.get("source"),
        "start_ms": payload.get("start_ms"),
        "end_ms": payload.get("end_ms"),
    }
    kwargs.update({key: value for key, value in values.items() if value is not None})
    loaded = loader(**kwargs)
    if not isinstance(loaded, dict):
        raise BacktestError("load_history 返回格式错误", code="OPTIMIZATION_PRELOAD_REQUIRED")
    return loaded


def _run_candidate(
    engine: Any,
    scheme: Dict[str, Any],
    payload: Dict[str, Any],
    loaded: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    runner = getattr(engine, "run_preloaded", None)
    if loaded is not None and callable(runner):
        kwargs = {
            key: payload[key]
            for key in ("symbols", "timeframe")
            if payload.get(key) is not None
        }
        result = runner(scheme, loaded, **kwargs)
    else:
        run = getattr(engine, "run", None)
        if not callable(run):
            raise BacktestError("回测引擎缺少 run/run_preloaded 方法", code="OPTIMIZATION_ENGINE_UNSUPPORTED")
        kwargs = {
            key: payload[key]
            for key in ("symbols", "timeframe", "bars", "start_ms", "end_ms")
            if payload.get(key) is not None
        }
        if payload.get("source") is not None:
            kwargs["source_id"] = payload["source"]
        result = run(scheme, **kwargs)
    if not isinstance(result, dict) or not isinstance(result.get("metrics"), dict):
        raise BacktestError("回测引擎返回格式错误", code="OPTIMIZATION_RESULT_INVALID")
    return result


def _trial_record(params: Dict[str, Dict[str, Any]], result: Dict[str, Any]) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "params": copy.deepcopy(params),
        "metrics": copy.deepcopy(result["metrics"]),
    }
    if result.get("result_id") is not None:
        record["result_id"] = result["result_id"]
    return record


def run_parameter_optimization(engine: Any, scheme: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """运行确定性参数寻优，并可对训练集 top 5 做时间顺序前向验证。

    ``payload.search_space`` 每项为 ``{factor_id, param, values}``；``params`` 在结果中
    按因子嵌套，例如 ``{"ema_fast": {"period": 5}}``。默认在网格总数不超过
    ``max_trials`` 时执行完整网格，否则使用固定种子的无放回随机采样。
    """
    started = time.perf_counter()
    if engine is None:
        _invalid("回测引擎不能为空")
    if not isinstance(scheme, dict):
        _invalid("方案必须是 JSON 对象")
    if not isinstance(payload, dict):
        _invalid("payload 必须是 JSON 对象")
    if payload.get("position_size_pct") is not None:
        try:
            validate_position_size_pct(payload["position_size_pct"])
        except ValueError as exc:
            _invalid(str(exc))

    objective = payload.get("objective", "total_return_pct")
    if objective not in OBJECTIVES:
        _invalid("objective 非法：%r（允许：%s）" % (objective, ", ".join(OBJECTIVES)))
    max_trials = payload.get("max_trials", 50)
    if isinstance(max_trials, bool) or not isinstance(max_trials, int) or not 1 <= max_trials <= MAX_TRIALS_LIMIT:
        _invalid("max_trials 必须是 1–%d 的整数" % MAX_TRIALS_LIMIT)
    train_ratio = payload.get("train_ratio", 0.7)
    if not _is_finite_number(train_ratio) or not 0.0 < float(train_ratio) < 1.0:
        _invalid("train_ratio 必须是 0 与 1 之间的有限数值")
    train_ratio = float(train_ratio)
    forward = payload.get("forward", False)
    if not isinstance(forward, bool):
        _invalid("forward 必须是布尔值")
    sampling = payload.get("sampling", "auto")
    if sampling not in ("auto", "grid", "random"):
        _invalid("sampling 必须是 auto/grid/random")
    seed = payload.get("seed", DEFAULT_SEED)
    if isinstance(seed, bool) or not isinstance(seed, int):
        _invalid("seed 必须是整数")

    dimensions = _validate_search_space(scheme, payload.get("search_space"))
    indices = _candidate_indices(dimensions, max_trials, sampling, seed)
    loaded = _load_once(engine, scheme, payload)

    train_history = loaded
    forward_history: Optional[Dict[str, Any]] = None
    split_time: Optional[int] = None
    if forward:
        if loaded is None:
            raise BacktestError("前向验证需要引擎支持 load_history", code="OPTIMIZATION_PRELOAD_REQUIRED")
        train_history, forward_history, split_time = _split_history(loaded, train_ratio)

    trials: List[Dict[str, Any]] = []
    # Keep full result objects for at most FORWARD_TOP_N candidates.  The
    # historical implementation retained every trial's equity curve/trades
    # until the end of the run, making peak memory grow linearly with
    # max_trials.  Lightweight params/metrics records remain available for the
    # UI, while complete results are bounded to the candidates we may need for
    # forward validation.
    ranked: List[Tuple[float, int, Dict[str, Any], Dict[str, Any]]] = []
    for index in indices:
        params = _params_for_index(dimensions, index)
        candidate = _scheme_with_params(scheme, params)
        result = _run_candidate(engine, candidate, payload, train_history)
        score = _objective_score(objective, result["metrics"])
        record = _trial_record(params, result)
        trials.append(record)
        item = (score, index, record, result)
        if len(ranked) < FORWARD_TOP_N:
            ranked.append(item)
            ranked.sort(key=lambda row: (-row[0], row[1]))
        elif (score, -index) > (ranked[-1][0], -ranked[-1][1]):
            ranked[-1] = item
            ranked.sort(key=lambda row: (-row[0], row[1]))
        del item
        # Do not keep the last non-best result alive through the rest of the
        # optimization run.
        del result
    best_score, _best_index, best_record, best_result = ranked[0]
    best = {
        "params": copy.deepcopy(best_record["params"]),
        "metrics": copy.deepcopy(best_record["metrics"]),
        "result": best_result,
    }
    top_records = [(score, index, record) for score, index, record, _result in ranked]
    # Forward validation only needs top-N params/metrics.  Release every
    # non-best complete training result before running the forward pass.
    ranked.clear()

    forward_out: Dict[str, Any] = {
        "enabled": bool(forward),
        "split_time": split_time,
        "trials": [],
        "best": None,
        "robustness": None,
    }
    if forward and forward_history is not None:
        forward_evaluated: List[Dict[str, Any]] = []
        forward_best_result: Optional[Dict[str, Any]] = None
        for train_rank, (_score, _train_index, train_record) in enumerate(top_records, start=1):
            candidate = _scheme_with_params(scheme, train_record["params"])
            result = _run_candidate(engine, candidate, payload, forward_history)
            score = _objective_score(objective, result["metrics"])
            record = _trial_record(train_record["params"], result)
            record["train_rank"] = train_rank
            record["train_metrics"] = copy.deepcopy(train_record["metrics"])
            if forward_best_result is None or score > _objective_score(objective, forward_best_result["metrics"]):
                forward_best_result = result
            forward_evaluated.append({
                "score": score,
                "train_rank": train_rank,
                "record": record,
            })
            del result
        forward_evaluated.sort(key=lambda item: item["score"], reverse=True)
        for forward_rank, item in enumerate(forward_evaluated, start=1):
            item["record"]["forward_rank"] = forward_rank
        forward_best_item = forward_evaluated[0]
        forward_best = {
            "params": copy.deepcopy(forward_best_item["record"]["params"]),
            "metrics": copy.deepcopy(forward_best_item["record"]["metrics"]),
            "result": forward_best_result,
        }
        train_best_forward = next(item for item in forward_evaluated if item["train_rank"] == 1)
        train_best_forward_rank = next(
            rank for rank, item in enumerate(forward_evaluated, start=1) if item["train_rank"] == 1
        )
        degradation_abs = best_score - train_best_forward["score"]
        degradation_pct = (
            degradation_abs / abs(best_score) * 100.0 if abs(best_score) > ROBUSTNESS_EPSILON else None
        )
        profitable = sum(
            1 for item in forward_evaluated
            if _is_finite_number(item["record"]["metrics"].get("total_return_pct"))
            and float(item["record"]["metrics"]["total_return_pct"]) > 0.0
        )
        if degradation_pct is None:
            # A zero training baseline has no meaningful relative degradation.
            # Never turn the undefined ratio into robust=True; expose the
            # absolute degradation and leave the verdict undefined instead.
            robust: Optional[bool] = None
        elif objective == "max_drawdown_pct":
            robust = bool(forward_best_item["score"] <= 0.0 and degradation_pct <= 50.0)
        else:
            robust = bool(forward_best_item["score"] > 0.0 and degradation_pct <= 50.0)
        robustness = {
            "evaluated_trials": len(forward_evaluated),
            "top_n": FORWARD_TOP_N,
            "train_best_score": best_score,
            "forward_best_score": forward_best_item["score"],
            "train_best_forward_score": train_best_forward["score"],
            "forward_rank": train_best_forward_rank,
            "train_best_forward_rank": train_best_forward_rank,
            "degradation_abs": degradation_abs,
            "degradation_pct": degradation_pct,
            "profitable_trials": profitable,
            # 透明规则：收益类目标样本外最佳为正；回撤目标按负分排序。两者均要求
            # 训练最佳目标的样本外相对退化不超过 50%。零基准时相对退化无定义，
            # robust=null，并保留绝对退化供调用方判断。
            "robust": robust,
            "robustness_defined": degradation_pct is not None,
            "max_degradation_pct": 50.0,
            "max_degradation_abs": 50.0,
        }
        forward_out["trials"] = [item["record"] for item in forward_evaluated]
        forward_out["best"] = forward_best
        forward_out["robustness"] = robustness

    return {
        "ok": True,
        "objective": objective,
        "trials": trials,
        "best": best,
        "forward": forward_out,
        "elapsed_ms": max(0, int((time.perf_counter() - started) * 1000.0)),
    }


__all__ = [
    "OBJECTIVES",
    "MAX_TRIALS_LIMIT",
    "FORWARD_TOP_N",
    "run_parameter_optimization",
]
