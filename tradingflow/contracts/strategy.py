"""Pure strategy contracts: limits, payload rules and scheme resolution.

This module intentionally does not import controllers, services or backtest
implementations.  The resolver only depends on a small controller protocol, so
HTTP/native adapters and backend modules can share exactly the same semantics.
"""
from __future__ import annotations

import copy
import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Protocol, Tuple

from ..live.errors import LiveError

STRATEGY_OBJECTIVES = ("total_return_pct", "sharpe", "profit_factor", "max_drawdown_pct")
MAX_OPTIMIZATION_TRIALS = 200
MAX_PORTFOLIO_LEGS = 8
MAX_REPLAY_EVENTS = 200_000
MAX_SEARCH_SPACE_DIMENSIONS = 32
MAX_SEARCH_SPACE_VALUES = 100

# ``position_size_pct`` is a percentage, not a fraction: 10.0 means 10% of
# equity.  It is never multiplied/divided by 100 at a contract boundary.
POSITION_SIZE_PCT_UNIT = "percent"
POSITION_SIZE_PCT_MIN = 0.0
POSITION_SIZE_PCT_MAX = 100.0
COMPARISON_RISK_KEYS = (
    "initial_balance",
    "fee_rate",
    "slippage_bps",
    "position_size_pct",
    "leverage",
    "allow_reversal",
    "risk_free_rate",
    "max_equity_points",
)

BACKTEST_LOCK_TIMEOUT_MSG = "已有回测正在运行，请稍候再试"
SCHEME_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")


class StrategyErrorCode:
    """Stable strategy error codes shared by service and backend adapters."""

    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    INVALID_SYMBOL = "INVALID_SYMBOL"
    INVALID_TIMEFRAME = "INVALID_TIMEFRAME"
    INVALID_SOURCE = "INVALID_SOURCE"
    NO_ACTIVE_SCHEME = "NO_ACTIVE_SCHEME"
    SCHEME_NOT_FOUND = "SCHEME_NOT_FOUND"
    SCHEME_INVALID = "SCHEME_INVALID"
    SCHEME_READ_FAILED = "SCHEME_READ_FAILED"
    BACKTEST_RUNNING = "BACKTEST_RUNNING"
    BACKTEST_ERROR = "BACKTEST_ERROR"
    BACKTEST_FAILED = "BACKTEST_FAILED"
    STRATEGY_BACKEND_UNAVAILABLE = "STRATEGY_BACKEND_UNAVAILABLE"
    STRATEGY_INVALID_RESPONSE = "STRATEGY_INVALID_RESPONSE"
    STRATEGY_FAILED = "STRATEGY_FAILED"
    OPTIMIZATION_INVALID = "OPTIMIZATION_INVALID"
    OPTIMIZATION_FAILED = "OPTIMIZATION_FAILED"
    OPTIMIZATION_RESULT_INVALID = "OPTIMIZATION_RESULT_INVALID"
    FORWARD_VALIDATION_FAILED = "FORWARD_VALIDATION_FAILED"
    PORTFOLIO_INVALID = "PORTFOLIO_INVALID"
    PORTFOLIO_FAILED = "PORTFOLIO_FAILED"
    PORTFOLIO_AGGREGATION_FAILED = "PORTFOLIO_AGGREGATION_FAILED"
    PORTFOLIO_LEG_FAILED = "PORTFOLIO_LEG_FAILED"
    CONFIG_INVALID = "CONFIG_INVALID"
    EVENT_INVALID = "EVENT_INVALID"
    EVENT_LIMIT = "EVENT_LIMIT"
    EVENTS_INVALID = "EVENTS_INVALID"
    EVENTS_INSUFFICIENT = "EVENTS_INSUFFICIENT"
    BARS_INVALID = "BARS_INVALID"
    NUMERIC_OVERFLOW = "NUMERIC_OVERFLOW"
    REPLAY_INVALID = "REPLAY_INVALID"
    REPLAY_FAILED = "REPLAY_FAILED"
    REPLAY_LIVE_FAILED = "REPLAY_LIVE_FAILED"
    REPLAY_ERROR = "REPLAY_ERROR"
    REPLAY_EVENTS_LIMIT = "REPLAY_EVENTS_LIMIT"
    REPLAY_INSUFFICIENT_REAL_EVENTS = "REPLAY_INSUFFICIENT_REAL_EVENTS"
    FACTOR_COMPUTE_ERROR = "FACTOR_COMPUTE_ERROR"
    COMPARISON_CONTEXT_MISMATCH = "COMPARISON_CONTEXT_MISMATCH"
    RESULT_SAVE_FAILED = "RESULT_SAVE_FAILED"


# Backend-specific failures that must not be treated as ordinary 4xx input
# errors.  All other codes continue through ``map_error_status``.
BACKEND_ERROR_STATUS = {
    StrategyErrorCode.PORTFOLIO_AGGREGATION_FAILED: 500,
    StrategyErrorCode.PORTFOLIO_LEG_FAILED: 502,
    StrategyErrorCode.REPLAY_FAILED: 502,
    StrategyErrorCode.REPLAY_LIVE_FAILED: 502,
    StrategyErrorCode.REPLAY_ERROR: 502,
    StrategyErrorCode.FACTOR_COMPUTE_ERROR: 502,
}


class SearchSpaceError(ValueError):
    """Validation failure carrying every actionable search-space error."""

    def __init__(self, errors: Any) -> None:
        self.errors = [str(error) for error in (errors or []) if str(error)]
        super().__init__("；".join(self.errors) or "搜索空间无效")


class StrategySchemeController(Protocol):
    """Minimal controller surface used by :func:`resolve_strategy_scheme`."""

    active_scheme_id: Optional[str]

    def get_scheme(self, scheme_id: Any) -> Dict[str, Any]:
        """Return a raw scheme or the API-style ``{"scheme": ...}`` wrapper."""
        ...

    def validate_scheme(self, payload: Any) -> Dict[str, Any]:
        """Return ``{"valid": bool, "errors": [...]}`` for a scheme payload."""
        ...


def is_finite_number(value: Any) -> bool:
    """Return whether *value* is a finite JSON number (booleans excluded)."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _coerce_finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def parse_int_arg(value: Any, name: str, default: int, low: int, high: int) -> int:
    """Parse a bounded integer API argument without accepting booleans."""
    if value is None or value == "":
        return int(default)
    if isinstance(value, bool):
        raise LiveError("%s 必须为整数" % name, StrategyErrorCode.INVALID_ARGUMENT, 400)
    try:
        out = int(str(value).strip())
    except (TypeError, ValueError, OverflowError):
        raise LiveError("%s 必须为整数" % name, StrategyErrorCode.INVALID_ARGUMENT, 400)
    if out < low or out > high:
        raise LiveError("%s 必须在 %d–%d 之间" % (name, low, high), StrategyErrorCode.INVALID_ARGUMENT, 400)
    return out


def validate_save_result_flag(payload: Dict[str, Any]) -> None:
    """``save_result`` is a strict opt-in flag; 0/1/strings are not booleans."""
    if "save_result" in payload and not isinstance(payload.get("save_result"), bool):
        raise LiveError("save_result 必须为布尔值", StrategyErrorCode.INVALID_ARGUMENT, 400)


def parse_time_ms(value: Any, field: str = "time") -> Optional[int]:
    """Parse a positive millisecond timestamp or ISO-8601 time into int ms."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise LiveError("%s 必须为毫秒时间戳或 ISO 时间字符串" % field, StrategyErrorCode.INVALID_ARGUMENT, 400)
    if isinstance(value, (int, float)):
        try:
            num = float(value)
            if not math.isfinite(num) or num <= 0:
                raise ValueError("non-positive")
            return int(num)
        except (TypeError, ValueError, OverflowError):
            raise LiveError("%s 必须为正的毫秒时间戳" % field, StrategyErrorCode.INVALID_ARGUMENT, 400)
    text = str(value).strip()
    if not text:
        return None
    if re.fullmatch(r"\d{10,16}", text):
        return int(text)
    iso = text
    if iso.endswith("Z") or iso.endswith("z"):
        iso = iso[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        raise LiveError(
            "%s 时间格式无效（需毫秒时间戳或 ISO8601，如 2026-12-26T00:00:00Z）" % field,
            StrategyErrorCode.INVALID_ARGUMENT,
            400,
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def payload_range_ms(payload: Dict[str, Any]) -> Tuple[Optional[int], Optional[int]]:
    """Resolve ``start_ms/end_ms`` or ``start_time/end_time`` from a payload."""
    start_raw = payload.get("start_ms") if payload.get("start_ms") is not None else payload.get("start_time")
    end_raw = payload.get("end_ms") if payload.get("end_ms") is not None else payload.get("end_time")
    if start_raw is None and end_raw is None:
        return None, None
    if start_raw is None or end_raw is None:
        raise LiveError(
            "时间区间需同时提供开始与结束时间（start_ms/end_ms 或 start_time/end_time）",
            StrategyErrorCode.INVALID_ARGUMENT,
            400,
        )
    start = parse_time_ms(start_raw, "start_time")
    end = parse_time_ms(end_raw, "end_time")
    if start is None or end is None:
        raise LiveError("时间区间缺少开始或结束时间", StrategyErrorCode.INVALID_ARGUMENT, 400)
    if end <= start:
        raise LiveError("结束时间必须晚于开始时间（start < end）", StrategyErrorCode.INVALID_ARGUMENT, 400)
    return int(start), int(end)


def validate_position_size_pct(value: Any) -> float:
    """Validate a percentage without converting it to a fractional ratio."""
    number = _coerce_finite_number(value)
    if number is None:
        raise ValueError("position_size_pct 必须为有限数字（百分比，10.0 表示 10%）")
    if not POSITION_SIZE_PCT_MIN < number <= POSITION_SIZE_PCT_MAX:
        raise ValueError("position_size_pct 必须大于 0 且不超过 100（百分比，10.0 表示 10%）")
    return number


def validate_search_space(
    scheme: Dict[str, Any],
    raw_space: Any,
    *,
    max_values: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Validate and normalize an explicit ``search_space`` array.

    The returned dimensions are fresh objects with finite numeric candidate
    values and numeric duplicates removed.  ``max_values`` lets the HTTP
    boundary retain its stricter per-dimension cap while direct backend callers
    keep their historical unbounded candidate list (``max_trials`` still caps
    actual work).
    """
    errors: List[str] = []
    if not isinstance(raw_space, list) or not raw_space:
        raise SearchSpaceError(["search_space 必须是非空数组"])
    if len(raw_space) > MAX_SEARCH_SPACE_DIMENSIONS:
        errors.append("search_space 维度过多（最多 %d 个）" % MAX_SEARCH_SPACE_DIMENSIONS)
        raw_space = raw_space[:MAX_SEARCH_SPACE_DIMENSIONS]
    if not isinstance(scheme, dict) or not isinstance(scheme.get("factors"), list):
        errors.append("方案 factors 必须是数组")
        factors: List[Any] = []
    else:
        factors = scheme["factors"]

    factor_map: Dict[str, Dict[str, Any]] = {}
    for factor in factors:
        if not isinstance(factor, dict):
            continue
        factor_id = factor.get("id")
        if isinstance(factor_id, str):
            if factor_id in factor_map:
                errors.append("方案包含重复因子 id：%s" % factor_id)
            factor_map[factor_id] = factor

    dimensions: List[Dict[str, Any]] = []
    seen_keys: set = set()
    for index, item in enumerate(raw_space):
        if not isinstance(item, dict):
            errors.append("search_space[%d] 必须是对象" % index)
            continue
        factor_id = item.get("factor_id")
        param = item.get("param")
        if not isinstance(factor_id, str) or not factor_id.strip():
            errors.append("search_space[%d].factor_id 必须是非空字符串" % index)
            continue
        if not isinstance(param, str) or not param.strip():
            errors.append("search_space[%d].param 必须是非空字符串" % index)
            continue
        factor_id = factor_id.strip()
        param = param.strip()
        factor = factor_map.get(factor_id)
        if factor is None:
            errors.append("search_space[%d] 引用不存在的因子：%s" % (index, factor_id))
            continue
        params = factor.get("params")
        if not isinstance(params, dict):
            errors.append("因子 %s 的 params 必须是对象" % factor_id)
            continue
        if param not in params:
            errors.append("search_space[%d] 引用不存在的参数：%s.%s" % (index, factor_id, param))
            continue
        key = (factor_id, param)
        if key in seen_keys:
            errors.append("search_space 包含重复维度：%s.%s" % key)
            continue
        seen_keys.add(key)
        values = item.get("values")
        if not isinstance(values, (list, tuple)) or not values:
            errors.append("search_space[%d].values 必须是非空数组" % index)
            continue
        if max_values is not None and len(values) > max_values:
            errors.append("search_space[%d].values 过多（上限 %d）" % (index, max_values))
        cleaned: List[Any] = []
        seen_values: set = set()
        for value_index, value in enumerate(values):
            if not is_finite_number(value):
                errors.append("search_space[%d].values[%d] 必须是有限数值" % (index, value_index))
                continue
            if value not in seen_values:
                seen_values.add(value)
                cleaned.append(value)
        dimensions.append({"factor_id": factor_id, "param": param, "values": cleaned})
    if errors:
        raise SearchSpaceError(errors)
    return dimensions


def expand_search_space_values(
    minimum: Any,
    maximum: Any,
    step: Any,
    *,
    integer: bool = False,
    max_values: int = MAX_SEARCH_SPACE_VALUES,
) -> List[Any]:
    """Expand a closed min/max/step range with a bounded candidate count."""
    low = _coerce_finite_number(minimum)
    high = _coerce_finite_number(maximum)
    increment = _coerce_finite_number(step)
    if low is None or high is None:
        raise SearchSpaceError(["寻优空间需要填写有效的最小值和最大值"])
    if increment is None or increment <= 0:
        raise SearchSpaceError(["寻优空间的步长必须大于 0"])
    if low > high:
        raise SearchSpaceError(["寻优空间的最小值不能大于最大值"])
    if integer and any(abs(value - round(value)) > 1e-9 for value in (low, high, increment)):
        raise SearchSpaceError(["整数参数的寻优最小值、最大值和步长必须为整数"])
    try:
        count = int(math.floor((high - low) / increment + 1e-9)) + 1
    except (OverflowError, ValueError):
        raise SearchSpaceError(["寻优空间范围过大，无法展开"])
    if count < 1:
        raise SearchSpaceError(["寻优空间没有可用候选值"])
    if count > max_values:
        raise SearchSpaceError(["单个参数的寻优候选最多 %d 个，请增大步长或缩小范围" % max_values])
    return [
        int(round(low + index * increment)) if integer else round(low + index * increment, 10)
        for index in range(count)
    ]


def extract_search_space(
    scheme: Any,
    *,
    max_values: int = MAX_SEARCH_SPACE_VALUES,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Extract backend dimensions from factor-level list/dict search specs."""
    entries: List[Dict[str, Any]] = []
    warnings: List[str] = []
    factors = scheme.get("factors") if isinstance(scheme, dict) else None
    if not isinstance(factors, list):
        return entries, warnings
    for factor in factors:
        if not isinstance(factor, dict):
            continue
        factor_id = str(factor.get("id") or "").strip()
        if not factor_id:
            continue
        raw = factor.get("search_space")
        if isinstance(raw, dict):
            items: List[Any] = []
            for name, spec in raw.items():
                if isinstance(spec, dict):
                    item = dict(spec)
                    item.setdefault("param", str(name))
                    items.append(item)
                elif isinstance(spec, (list, tuple)):
                    items.append({"param": str(name), "values": list(spec)})
        elif isinstance(raw, list):
            items = raw
        else:
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            param = str(item.get("param") or item.get("name") or "").strip()
            if not param:
                continue
            raw_values = item.get("values")
            values = [_coerce_finite_number(value) for value in raw_values] if isinstance(raw_values, (list, tuple)) else []
            values = [value for value in values if value is not None]
            if not values:
                params = factor.get("params") if isinstance(factor.get("params"), dict) else {}
                current = params.get(param)
                integer = isinstance(current, int) and not isinstance(current, bool)
                try:
                    values = expand_search_space_values(
                        item.get("min"), item.get("max"), item.get("step"),
                        integer=integer, max_values=max_values,
                    )
                except SearchSpaceError as exc:
                    warnings.append("%s.%s：%s" % (factor_id, param, exc))
                    continue
            if len(values) > max_values:
                values = values[:max_values]
                warnings.append("%s.%s：候选超过 %d 个，已截断" % (factor_id, param, max_values))
            entries.append({"factor_id": factor_id, "param": param, "values": values})
    return entries, warnings


def resolve_strategy_scheme(
    controller: StrategySchemeController,
    payload: Any,
) -> Dict[str, Any]:
    """Resolve and validate an inline scheme or persisted ``scheme_id``.

    The function never mutates the payload, inline scheme or controller.  When
    both identifiers are present they must match; an inline scheme without an
    id inherits ``scheme_id``.  Repository/error mapping stays in the
    controller protocol, while identity and validation rules live here.
    """
    if not isinstance(payload, dict):
        raise LiveError("请求体必须是 JSON 对象", StrategyErrorCode.INVALID_ARGUMENT, 400)
    raw_scheme = payload.get("scheme")
    if raw_scheme is not None:
        if not isinstance(raw_scheme, dict):
            raise LiveError("scheme 必须为方案对象", StrategyErrorCode.INVALID_ARGUMENT, 400)
        scheme = copy.deepcopy(raw_scheme)
        scheme_id = str(payload.get("scheme_id") or scheme.get("id") or "").strip()
        embedded_id = str(scheme.get("id") or "").strip()
        if scheme_id and embedded_id and scheme_id != embedded_id:
            raise LiveError("scheme_id 与 scheme.id 不一致", StrategyErrorCode.INVALID_ARGUMENT, 400)
        if not embedded_id and scheme_id:
            scheme["id"] = scheme_id
    else:
        scheme_id = str(payload.get("scheme_id") or controller.active_scheme_id or "").strip()
        if not scheme_id:
            raise LiveError("没有可运行的方案，请先选择或创建方案", StrategyErrorCode.NO_ACTIVE_SCHEME, 400)
        resolved = controller.get_scheme(scheme_id)
        if isinstance(resolved, dict) and "scheme" in resolved:
            scheme = copy.deepcopy(resolved.get("scheme"))
        else:
            scheme = copy.deepcopy(resolved)
        if not isinstance(scheme, dict):
            raise LiveError("读取方案失败：仓库返回格式异常", StrategyErrorCode.SCHEME_READ_FAILED, 500)

    scheme_id = str(scheme.get("id") or "").strip()
    if not SCHEME_ID_RE.fullmatch(scheme_id):
        raise LiveError("方案 id 非法", StrategyErrorCode.SCHEME_INVALID, 400, {"scheme_id": scheme_id})
    validation = controller.validate_scheme({"scheme": scheme})
    errors = validation.get("errors") if isinstance(validation, dict) else validation
    errors = [str(error) for error in (errors or [])]
    if errors:
        raise LiveError(
            "方案校验失败：" + "；".join(errors[:3]),
            StrategyErrorCode.SCHEME_INVALID,
            400,
            {"errors": errors},
        )
    return scheme


__all__ = [
    "BACKEND_ERROR_STATUS",
    "BACKTEST_LOCK_TIMEOUT_MSG",
    "COMPARISON_RISK_KEYS",
    "MAX_OPTIMIZATION_TRIALS",
    "MAX_PORTFOLIO_LEGS",
    "MAX_REPLAY_EVENTS",
    "MAX_SEARCH_SPACE_DIMENSIONS",
    "MAX_SEARCH_SPACE_VALUES",
    "POSITION_SIZE_PCT_MAX",
    "POSITION_SIZE_PCT_MIN",
    "POSITION_SIZE_PCT_UNIT",
    "SCHEME_ID_RE",
    "STRATEGY_OBJECTIVES",
    "StrategyErrorCode",
    "StrategySchemeController",
    "SearchSpaceError",
    "expand_search_space_values",
    "extract_search_space",
    "is_finite_number",
    "parse_int_arg",
    "parse_time_ms",
    "payload_range_ms",
    "resolve_strategy_scheme",
    "validate_position_size_pct",
    "validate_save_result_flag",
    "validate_search_space",
]
