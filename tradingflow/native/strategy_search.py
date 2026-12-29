"""策略寻优空间的共享纯函数。

因子编辑器与策略实验室共用这里的展开、校验和组合数计算，避免两套 UI
实现逐渐产生不同的候选值或限制。本模块不依赖 Qt，也不会执行后端寻优。
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple

from ..contracts.strategy import (
    MAX_SEARCH_SPACE_VALUES,
    SearchSpaceError,
    expand_search_space_values as _contract_expand_search_space_values,
    extract_search_space as _contract_extract_search_space,
    is_finite_number,
)

__all__ = [
    "MAX_SEARCH_VALUES",
    "finite_number",
    "expand_search_space_values",
    "build_search_space_entry",
    "factor_search_space_specs",
    "factor_search_space_map",
    "extract_search_space",
    "estimate_combination_count",
]

MAX_SEARCH_VALUES = MAX_SEARCH_SPACE_VALUES


def finite_number(value: Any) -> Optional[float]:
    """把 JSON/Qt 输入转为有限数值；布尔值不算数值。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if is_finite_number(number) else None


def expand_search_space_values(
    minimum: Any,
    maximum: Any,
    step: Any,
    *,
    integer: bool = False,
) -> List[Any]:
    """展开闭区间寻优空间；单参数最多 ``MAX_SEARCH_VALUES`` 个候选。"""
    try:
        return _contract_expand_search_space_values(
            minimum,
            maximum,
            step,
            integer=integer,
            max_values=MAX_SEARCH_VALUES,
        )
    except SearchSpaceError as exc:
        # 视图层继续抛出普通 ValueError；唯一实现与候选限制来自共享契约。
        raise ValueError(str(exc)) from exc


def build_search_space_entry(
    param: str,
    minimum: Any,
    maximum: Any,
    step: Any,
    *,
    integer: bool = False,
) -> Dict[str, Any]:
    """校验范围并生成编辑器保存的完整 ``search_space`` 条目。"""
    values = expand_search_space_values(minimum, maximum, step, integer=integer)
    low = finite_number(minimum)
    high = finite_number(maximum)
    increment = finite_number(step)
    # expand_search_space_values 已保证以上三个值均为有限数值。
    return {
        "param": param,
        "min": int(round(low)) if integer else round(float(low), 10),
        "max": int(round(high)) if integer else round(float(high), 10),
        "step": int(round(increment)) if integer else round(float(increment), 10),
        "values": values,
    }


def factor_search_space_specs(factor: Any) -> List[Dict[str, Any]]:
    """兼容 list / dict 两种 ``factor.search_space`` 写法，返回独立副本。"""
    if not isinstance(factor, dict):
        return []
    raw = factor.get("search_space")
    entries: List[Any]
    if isinstance(raw, dict):
        entries = []
        for name, spec in raw.items():
            if isinstance(spec, dict):
                item = dict(spec)
                item.setdefault("param", str(name))
                entries.append(item)
            elif isinstance(spec, (list, tuple)):
                entries.append({"param": str(name), "values": list(spec)})
    elif isinstance(raw, list):
        entries = raw
    else:
        return []
    return [copy.deepcopy(entry) for entry in entries if isinstance(entry, dict)]


def factor_search_space_map(factor: Any) -> Dict[str, Dict[str, Any]]:
    """返回 ``param -> spec``；重复参数与旧编辑器一致，以后出现的为准。"""
    out: Dict[str, Dict[str, Any]] = {}
    for entry in factor_search_space_specs(factor):
        name = str(entry.get("param") or entry.get("name") or "").strip()
        if name:
            out[name] = entry
    return out


def extract_search_space(scheme: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """从方案因子的 ``search_space`` 生成后端 payload 空间。"""
    entries, warnings = _contract_extract_search_space(scheme, max_values=MAX_SEARCH_VALUES)
    return entries, [_legacy_lab_warning(warning) for warning in warnings]


def _legacy_lab_warning(warning: str) -> str:
    """保留策略实验室既有提示文案，实际展开/截断规则由共享契约执行。"""
    prefix, separator, message = warning.partition("：")
    if not separator:
        return warning
    if message.startswith("单个参数的寻优候选最多"):
        message = "单个参数候选数须在 1–%d 之间" % MAX_SEARCH_VALUES
    elif message in (
        "寻优空间需要填写有效的最小值和最大值",
        "寻优空间的步长必须大于 0",
        "寻优空间的最小值不能大于最大值",
        "寻优空间范围过大，无法展开",
    ):
        message = "寻优空间需要有效的最小值、最大值与正步长"
    return prefix + "：" + message


def estimate_combination_count(entries: Any) -> int:
    """预计网格组合数；空空间沿用 UI 旧行为返回 1。"""
    combinations = 1
    if not isinstance(entries, (list, tuple)):
        return combinations
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        values = entry.get("values")
        count = len(values) if isinstance(values, (list, tuple)) else 0
        combinations *= max(1, count)
    return combinations
