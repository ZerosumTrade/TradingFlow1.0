"""Pure helpers and shared signal constants extracted from studio_graph.py.

This module has no Qt widget imports and never imports studio_graph.py, so
both studio_graph.py and studio_graph_widgets.py can share it safely.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Tuple


SIGNAL_KEYS: Tuple[str, ...] = ("long_entry", "short_entry", "long_exit", "short_exit")
SIGNAL_TITLES: Dict[str, str] = {
    "long_entry": "多头入场",
    "short_entry": "空头入场",
    "long_exit": "平多",
    "short_exit": "平空",
}
OP_ITEMS: Tuple[Tuple[str, str], ...] = (
    (">", ">"),
    (">=", "≥"),
    ("<", "<"),
    ("<=", "≤"),
    ("cross_above", "上穿"),
    ("cross_below", "下穿"),
)
OP_LABELS: Dict[str, str] = {
    ">": "大于",
    ">=": "大于等于",
    "<": "小于",
    "<=": "小于等于",
    "cross_above": "上穿",
    "cross_below": "下穿",
}
ALL_OPS: Tuple[str, ...] = tuple(code for code, _symbol in OP_ITEMS)
_OP_SYMBOL: Dict[str, str] = {code: symbol for code, symbol in OP_ITEMS}


def _count_leaves(cond: Any, depth: int = 0) -> int:
    if depth > 40 or not isinstance(cond, dict):
        return 0
    if "all" in cond and isinstance(cond.get("all"), list):
        return sum(_count_leaves(c, depth + 1) for c in cond.get("all") or [])
    if "any" in cond and isinstance(cond.get("any"), list):
        return sum(_count_leaves(c, depth + 1) for c in cond.get("any") or [])
    if "not" in cond:
        return _count_leaves(cond.get("not"), depth + 1)
    if "left" in cond:
        return 1
    return 0


def _count_ref(cond: Any, fid: str, depth: int = 0) -> int:
    if depth > 40 or not isinstance(cond, dict):
        return 0
    total = 0
    if isinstance(cond.get("all"), list):
        for child in cond.get("all") or []:
            total += _count_ref(child, fid, depth + 1)
        return total
    if isinstance(cond.get("any"), list):
        for child in cond.get("any") or []:
            total += _count_ref(child, fid, depth + 1)
        return total
    if "not" in cond:
        return _count_ref(cond.get("not"), fid, depth + 1)
    if cond.get("left") == fid:
        total += 1
    right = cond.get("right")
    if isinstance(right, dict) and right.get("factor") == fid:
        total += 1
    return total


def _fmt_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(number):
        return str(value)
    if number == int(number) and abs(number) < 1e15:
        return str(int(number))
    text = ("%.6f" % number).rstrip("0").rstrip(".")
    return text or "0"


def _graph_is_formula(factor: Any) -> bool:
    if not isinstance(factor, dict):
        return False
    return str(factor.get("kind") or "") == "formula" or factor.get("formula") not in (None, "")


def _graph_formula_line(factor: Any) -> str:
    if not isinstance(factor, dict):
        return ""
    return " ".join(str(factor.get("formula") or "").split())
