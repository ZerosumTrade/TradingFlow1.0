"""因子引擎：方案校验、指标计算、条件逻辑与逐 bar 评估。

信号语义
========
* 条件组：``{"all":[...]}`` / ``{"any":[...]}`` / ``{"not":cond}`` 可任意嵌套。
* 叶子：``{"left":"factor_id","op":">",...,"right": 数字 | {"factor":"id"}}``，
  ``op ∈ {>, >=, <, <=, cross_above, cross_below}``。
* ``cross_above``：``prev_left <= prev_right and cur_left > cur_right``；
  ``cross_below`` 对称。下标 0 或任一值为 None 时交叉为 False。
* ``conflict`` = 同时触发 ``long_entry`` 与 ``short_entry``；此时 ``action`` 为 ``HOLD``。
* ``action`` 仅供展示，**执行层必须读取 ``flags``**（见 docs/contracts.md §3.2 / §5）。
* ``reasons`` 只描述已触发的信号（中文：因子名 / 操作符 / 阈值或另一因子 / 实际值），
  无触发时为空列表。
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..indicators.custom_formula import evaluate_formula_expr, validate_formula_expr
from ..indicators.errors import IndicatorError
from ..timeframes import TIMEFRAMES
from .errors import FactorEvaluationError, FactorValidationError

SCHEME_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,47}$"
FACTOR_ID_PATTERN = r"^[a-z][a-z0-9_]{1,31}$"
SCHEME_ID_RE = re.compile(SCHEME_ID_PATTERN)
FACTOR_ID_RE = re.compile(FACTOR_ID_PATTERN)

SIGNAL_KEYS: Tuple[str, ...] = ("long_entry", "short_entry", "long_exit", "short_exit")
ENTRY_KEYS: Tuple[str, ...] = ("long_entry", "short_entry")
SIGNAL_LABELS: Dict[str, str] = {
    "long_entry": "做多入场",
    "short_entry": "做空入场",
    "long_exit": "平多",
    "short_exit": "平空",
}
OPS: Tuple[str, ...] = (">", ">=", "<", "<=", "cross_above", "cross_below")
OP_SYMBOLS: Dict[str, str] = {">": ">", ">=": ">=", "<": "<", "<=": "<="}
CROSS_LABELS: Dict[str, str] = {"cross_above": "上穿", "cross_below": "下穿"}
MAX_CONDITION_DEPTH = 32


def _fmt(value: Optional[float]) -> str:
    """把数值格式化成可读文本（不过度暴露浮点尾数）。"""
    if value is None:
        return "N/A"
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(numeric):
        return "N/A"
    if numeric == 0:
        return "0"
    if abs(numeric) >= 1000:
        return f"{numeric:.2f}"
    text = f"{numeric:.4f}".rstrip("0").rstrip(".")
    return text or "0"


def _series_value(series: Any, factor_id: Any, index: int) -> Optional[float]:
    """安全读取某因子在 index 处的值；越界 / 非数字 / None 统一返回 None。"""
    if not isinstance(series, dict) or not isinstance(factor_id, str):
        return None
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        return None
    values = series.get(factor_id)
    if not isinstance(values, (list, tuple)) or index >= len(values):
        return None
    raw = values[index]
    if raw is None or isinstance(raw, bool):
        return None
    try:
        numeric = float(raw)
    except (TypeError, ValueError):
        return None
    return numeric if math.isfinite(numeric) else None


def infer_factor_kind(indicator_meta: Optional[Dict[str, Any]]) -> Optional[str]:
    """推断因子 kind（builtin / external / formula）。

    * builtin/external：按指标注册表元数据 ``kind``；
    * formula（v4.1）：元数据/因子对象带 ``kind="formula"`` 或非空 ``formula`` 表达式时识别为 ``"formula"``
      （formula 因子不依赖指标注册表，因此也接受直接传入因子 dict）。
    """
    if not indicator_meta:
        return None
    kind = indicator_meta.get("kind")
    if kind == "formula" or indicator_meta.get("formula") not in (None, ""):
        return "formula"
    return kind if kind in ("builtin", "external") else None


def is_formula_factor(factor: Any) -> bool:
    """判断 factor 是否走 v4.1 formula 分支（kind=="formula" 或带非空 formula）。"""
    if not isinstance(factor, dict):
        return False
    return factor.get("kind") == "formula" or factor.get("formula") not in (None, "")


class FactorEngine:
    """方案校验、指标序列计算与信号评估。无状态（仅持有 IndicatorService），可并发使用。"""

    def __init__(self, indicators: Any, *, community_provider: Any = None) -> None:
        if indicators is None:
            raise ValueError("FactorEngine 需要 IndicatorService 实例")
        self.indicators = indicators
        # v5.0：可选显式社区指标 provider（None → evaluate/validate_formula_expr 默认自动加载社区模块）
        self.community_provider = community_provider

    # ------------------------------------------------------------------ formula（v5.0 社区指标可选显式 provider）
    def _validate_formula(self, formula: str) -> List[str]:
        # 默认允许并校验 community(...)（trading-api v5.0 validate_formula_expr 单参即可）
        return validate_formula_expr(formula) or []

    def _evaluate_formula(self, formula: str, bars: Any) -> List[Any]:
        provider = self.community_provider
        if provider is None:
            return evaluate_formula_expr(formula, bars)
        return evaluate_formula_expr(formula, bars, community_provider=provider)

    # ------------------------------------------------------------------ 校验
    def validate_scheme(
        self, scheme: Dict[str, Any], known_symbols: Optional[List[str]] = None
    ) -> List[str]:
        """校验方案，返回中文错误列表（空列表 = 通过）。"""
        errors: List[str] = []
        if not isinstance(scheme, dict):
            return ["方案必须是 JSON 对象"]

        scheme_id = scheme.get("id")
        if not isinstance(scheme_id, str) or not SCHEME_ID_RE.match(scheme_id):
            errors.append(
                "方案 id 非法：需为 2–48 位小写字母、数字、下划线或连字符，且以字母或数字开头"
            )
        name = scheme.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append("方案 name 不能为空")
        elif len(name.strip()) > 80:
            errors.append("方案 name 不能超过 80 个字符")
        description = scheme.get("description")
        if description is not None and not isinstance(description, str):
            errors.append("方案 description 必须是字符串")

        timeframe = scheme.get("timeframe")
        if timeframe not in TIMEFRAMES:
            errors.append(
                f"timeframe 非法：{timeframe!r}（可选：{', '.join(TIMEFRAMES)}）"
            )
        known = set(known_symbols) if known_symbols is not None else None
        symbols = scheme.get("symbols")
        if not isinstance(symbols, list) or not symbols:
            errors.append("symbols 必须是非空数组")
        else:
            seen_symbols = set()
            for index, symbol in enumerate(symbols):
                if not isinstance(symbol, str) or not symbol.strip():
                    errors.append(f"symbols[{index}] 必须是非空字符串")
                    continue
                if symbol in seen_symbols:
                    errors.append(f"symbols 包含重复标的：{symbol}")
                seen_symbols.add(symbol)
                if known is not None and symbol not in known:
                    errors.append(f"symbols 包含未知标的：{symbol}")
        enabled = scheme.get("enabled")
        if enabled is not None and not isinstance(enabled, bool):
            errors.append("enabled 必须是布尔值")
        tags = scheme.get("tags")
        if tags is not None:
            if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
                errors.append("tags 必须是字符串数组")

        # ---------------- 因子
        factor_info: Dict[str, Dict[str, Any]] = {}
        factors = scheme.get("factors")
        if not isinstance(factors, list) or not factors:
            errors.append("factors 必须是非空数组")
            factors = []
        for index, factor in enumerate(factors):
            label = f"第 {index + 1} 个因子"
            if not isinstance(factor, dict):
                errors.append(f"{label}必须是对象")
                continue
            factor_id = factor.get("id")
            id_ok = isinstance(factor_id, str) and bool(FACTOR_ID_RE.match(factor_id))
            if not id_ok:
                errors.append(
                    f"{label}的 id 非法：{factor_id!r}（需为 2–32 位小写字母、数字、下划线，且以字母开头）"
                )
            elif factor_id in factor_info:
                errors.append(f"因子 id 重复：{factor_id}")
            display = factor_id if isinstance(factor_id, str) else label
            factor_name = factor.get("name")
            if not isinstance(factor_name, str) or not factor_name.strip():
                errors.append(f"因子 {display!r} 的 name 不能为空")
            elif len(factor_name.strip()) > 80:
                errors.append(f"因子 {display!r} 的 name 不能超过 80 个字符")

            indicator = factor.get("indicator")
            factor_kind = factor.get("kind")
            raw_formula = factor.get("formula")
            if is_formula_factor(factor):
                # ---- v4.1 formula 因子：真正自定义因子（custom_formula DSL），不查指标库、不需要 params
                formula_label = repr(display)
                if isinstance(factor_name, str) and factor_name.strip() and factor_name.strip() != display:
                    formula_label = "%r（%s）" % (display, factor_name.strip())
                if factor_kind is not None:
                    if not isinstance(factor_kind, str):
                        errors.append(f"因子 {formula_label} 的 kind 必须是字符串")
                    elif factor_kind != "formula":
                        errors.append(
                            f"因子 {formula_label} 提供了 formula 但 kind={factor_kind!r}；"
                            f"formula 因子的 kind 必须为 'formula'（或省略 kind）"
                        )
                if indicator is not None and indicator != "":
                    errors.append(
                        f"因子 {formula_label} 是 formula 因子，不得同时提供 indicator（自定义公式不需要指标 id）"
                    )
                raw_params = factor.get("params")
                if raw_params is not None:
                    if not isinstance(raw_params, dict):
                        errors.append(f"因子 {formula_label} 的 params 必须为空对象或省略（formula 因子不支持参数）")
                    elif raw_params:
                        errors.append(f"因子 {formula_label} 是 formula 因子，不得提供非空 params（周期等常量直接写在公式里）")
                if raw_formula is None or (isinstance(raw_formula, str) and not raw_formula.strip()):
                    errors.append(f"因子 {formula_label} 缺少 formula 表达式（kind='formula' 需要非空 formula）")
                elif not isinstance(raw_formula, str):
                    errors.append(f"因子 {formula_label} 的 formula 必须是字符串表达式")
                else:
                    for err in self._validate_formula(raw_formula):
                        errors.append(f"因子 {formula_label} 的 formula 非法：{err}")
            else:
                # ---- 旧 builtin / external 路径：保持原有校验逻辑不变
                meta: Optional[Dict[str, Any]] = None
                if not isinstance(indicator, str) or not indicator.strip():
                    errors.append(f"因子 {display!r} 缺少 indicator（指标 id）")
                else:
                    indicator = indicator.strip()
                    try:
                        meta = self.indicators.get_indicator(indicator)
                    except Exception:
                        meta = None
                    if meta is None:
                        errors.append(f"因子 {display!r} 引用了未知指标：{indicator}")

                if factor_kind is not None:
                    if not isinstance(factor_kind, str):
                        errors.append(f"因子 {display!r} 的 kind 必须是字符串")
                    elif meta is not None:
                        allowed = {meta.get("kind")}
                        if meta.get("transport"):
                            allowed.add(meta["transport"])
                        if factor_kind not in allowed:
                            errors.append(
                                f"因子 {display!r} 的 kind={factor_kind!r} 与指标 {indicator} 的注册类型"
                                f" {str(meta.get('kind'))!r} 不一致"
                            )

                params = factor.get("params")
                if params is not None and not isinstance(params, dict):
                    errors.append(f"因子 {display!r} 的 params 必须是对象")
                elif meta is not None and isinstance(indicator, str):
                    try:
                        self.indicators.validate_params(indicator, params or {})
                    except IndicatorError as exc:
                        errors.append(f"因子 {display!r} 参数非法：{exc.message}")
                    except Exception as exc:  # 防御：校验不应抛非预期异常
                        errors.append(f"因子 {display!r} 参数校验失败：{exc}")

            factor_enabled = factor.get("enabled", True)
            if not isinstance(factor_enabled, bool):
                errors.append(f"因子 {display!r} 的 enabled 必须是布尔值")
            if id_ok and factor_id not in factor_info:
                factor_info[factor_id] = {
                    "name": factor_name.strip()
                    if isinstance(factor_name, str) and factor_name.strip()
                    else factor_id,
                    "enabled": factor_enabled is not False,
                }

        # ---------------- 信号
        signals = scheme.get("signals")
        if not isinstance(signals, dict):
            errors.append("signals 必须是对象")
            signals = {}
        for key in signals:
            if key not in SIGNAL_KEYS:
                errors.append(
                    f"signals 包含未知信号：{key}（允许：{', '.join(SIGNAL_KEYS)}）"
                )
        if not any(key in signals for key in ENTRY_KEYS):
            errors.append("signals 至少需要 long_entry 或 short_entry 之一（至少一个入场信号）")
        for key in SIGNAL_KEYS:
            if key not in signals:
                continue
            condition = signals[key]
            if not isinstance(condition, dict) or not condition:
                errors.append(f"信号 {key} 的条件不能为空")
                continue
            self._validate_condition(condition, f"信号 {key}", factor_info, errors, 0)
        return errors

    def validate_or_raise(
        self, scheme: Dict[str, Any], known_symbols: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """校验失败时抛 ``FactorValidationError``（.errors 为中文错误列表）。"""
        errors = self.validate_scheme(scheme, known_symbols)
        if errors:
            raise FactorValidationError(errors)
        return scheme

    @staticmethod
    def _check_factor_ref(
        factor_id: Any,
        path: str,
        factor_info: Dict[str, Dict[str, Any]],
        errors: List[str],
    ) -> None:
        if not isinstance(factor_id, str) or not factor_id:
            errors.append(f"{path} 必须是因子 id 字符串")
            return
        info = factor_info.get(factor_id)
        if info is None:
            errors.append(f"{path} 引用了不存在的因子：{factor_id}")
        elif not info["enabled"]:
            errors.append(f"{path} 引用了已禁用的因子：{factor_id}（请先启用该因子或移除条件）")

    def _validate_condition(
        self,
        condition: Any,
        path: str,
        factor_info: Dict[str, Dict[str, Any]],
        errors: List[str],
        depth: int,
    ) -> None:
        if depth > MAX_CONDITION_DEPTH:
            errors.append(f"{path} 条件嵌套过深（最多 {MAX_CONDITION_DEPTH} 层）")
            return
        if not isinstance(condition, dict) or not condition:
            errors.append(f"{path} 的条件节点必须是非空对象")
            return
        keys = set(condition.keys())
        if "all" in keys or "any" in keys:
            operator = "all" if "all" in keys else "any"
            extra = sorted(str(key) for key in (keys - {operator}))
            if extra:
                errors.append(f"{path} 的 {operator} 节点包含多余字段：{', '.join(extra)}")
            children = condition.get(operator)
            if not isinstance(children, list) or not children:
                errors.append(f"{path}.{operator} 必须是非空数组")
                return
            for index, child in enumerate(children):
                self._validate_condition(
                    child, f"{path}.{operator}[{index}]", factor_info, errors, depth + 1
                )
            return
        if "not" in keys:
            extra = sorted(str(key) for key in (keys - {"not"}))
            if extra:
                errors.append(f"{path} 的 not 节点包含多余字段：{', '.join(extra)}")
            self._validate_condition(
                condition.get("not"), f"{path}.not", factor_info, errors, depth + 1
            )
            return
        allowed = {"left", "op", "right"}
        if not (keys & allowed):
            errors.append(
                f"{path} 条件节点非法：需包含 all / any / not，或 left / op / right"
            )
            return
        extra = sorted(str(key) for key in (keys - allowed))
        if extra:
            errors.append(f"{path} 叶子条件包含未知字段：{', '.join(extra)}")
        for key in ("left", "op", "right"):
            if key not in condition:
                errors.append(f"{path} 缺少 {key}")
        if "left" in condition:
            self._check_factor_ref(condition.get("left"), f"{path}.left", factor_info, errors)
        if "op" in condition:
            if condition.get("op") not in OPS:
                errors.append(
                    f"{path}.op 非法：{condition.get('op')!r}（可选：>, >=, <, <=, cross_above, cross_below）"
                )
        if "right" in condition:
            right = condition.get("right")
            if isinstance(right, dict):
                extra_right = sorted(str(key) for key in (set(right.keys()) - {"factor"}))
                if extra_right:
                    errors.append(
                        f"{path}.right 包含未知字段：{', '.join(extra_right)}（仅支持 factor）"
                    )
                self._check_factor_ref(right.get("factor"), f"{path}.right", factor_info, errors)
            elif isinstance(right, bool) or not isinstance(right, (int, float)):
                errors.append(
                    f'{path}.right 必须是数字或 {{"factor": "因子 id"}}'
                )
            elif not math.isfinite(float(right)):
                errors.append(f"{path}.right 必须是有限数字")

    # ------------------------------------------------------------------ 计算
    def compute_series(
        self, scheme: Dict[str, Any], klines: Sequence[Dict[str, Any]]
    ) -> Dict[str, List[Optional[float]]]:
        """计算方案中**启用**因子的指标序列；禁用因子不参与计算也不出现在结果中。"""
        if not isinstance(scheme, dict):
            raise FactorValidationError(["方案必须是 JSON 对象"])
        factors = scheme.get("factors")
        if not isinstance(factors, list):
            raise FactorValidationError(["factors 必须是数组"])
        bars = list(klines or [])
        series: Dict[str, List[Optional[float]]] = {}
        errors: List[str] = []
        for index, factor in enumerate(factors):
            if not isinstance(factor, dict):
                errors.append(f"第 {index + 1} 个因子必须是对象")
                continue
            if factor.get("enabled", True) is False:
                continue
            factor_id = factor.get("id")
            if not isinstance(factor_id, str) or not factor_id.strip():
                errors.append(f"第 {index + 1} 个因子缺少有效 id")
                continue
            # 完整 id 规则由 validate_scheme 负责；这里只要求非空字符串，便于直接对
            # 校验过的序列 / 手工构造方案调用 compute_series 与 evaluate_latest_closed。
            if factor_id in series:
                errors.append(f"因子 id 重复：{factor_id}")
                continue
            factor_kind = factor.get("kind")
            raw_formula = factor.get("formula")
            if is_formula_factor(factor):
                # ---- v4.1 formula 因子：直接用 custom_formula DSL 求值，不调用 IndicatorService ----
                formula_label = repr(factor_id)
                factor_name = factor.get("name")
                if isinstance(factor_name, str) and factor_name.strip() and factor_name.strip() != factor_id:
                    formula_label = "%r（%s）" % (factor_id, factor_name.strip())
                if factor_kind is not None and factor_kind != "formula":
                    errors.append(
                        f"因子 {formula_label} 提供了 formula 但 kind={factor_kind!r}（kind 必须为 'formula'）"
                    )
                    continue
                if factor.get("indicator") not in (None, ""):
                    errors.append(f"因子 {formula_label} 是 formula 因子，不得同时提供 indicator")
                    continue
                raw_params = factor.get("params")
                if raw_params is not None and (not isinstance(raw_params, dict) or raw_params):
                    errors.append(f"因子 {formula_label} 是 formula 因子，不得提供 params")
                    continue
                if not isinstance(raw_formula, str) or not raw_formula.strip():
                    errors.append(f"因子 {formula_label} 缺少 formula 表达式")
                    continue
                formula_text = raw_formula.strip()
                formula_errors = self._validate_formula(formula_text)
                if formula_errors:
                    errors.append(f"因子 {formula_label} 的 formula 非法：{formula_errors[0]}")
                    continue
                try:
                    values = self._evaluate_formula(formula_text, bars)
                except Exception as exc:  # 防御：evaluate 本身不抛异常
                    raise IndicatorError(
                        f"因子 {formula_label} 的 formula 计算失败：{exc}",
                        code="FACTOR_FORMULA_ERROR",
                        indicator_id="formula",
                    ) from exc
                if len(values) != len(bars):
                    raise IndicatorError(
                        f"因子 {formula_label} 的 formula 输出长度异常（{len(values)} != {len(bars)}）",
                        code="FACTOR_FORMULA_OUTPUT_INVALID",
                        indicator_id="formula",
                    )
                series[factor_id] = list(values)
                continue

            # ---- 旧 builtin / external 路径：保持原有逻辑不变 ----
            indicator = factor.get("indicator")
            if not isinstance(indicator, str) or not indicator.strip():
                errors.append(f"因子 {factor_id!r} 缺少 indicator")
                continue
            indicator = indicator.strip()
            meta = self.indicators.get_indicator(indicator)
            if meta is None:
                raise IndicatorError(
                    f"因子 {factor_id!r} 引用了未知指标：{indicator}",
                    code="INDICATOR_NOT_FOUND",
                    indicator_id=indicator,
                )
            if factor_kind is not None:
                allowed = {meta.get("kind")}
                if meta.get("transport"):
                    allowed.add(meta["transport"])
                if factor_kind not in allowed:
                    errors.append(
                        f"因子 {factor_id!r} 的 kind={factor_kind!r} 与指标 {indicator} 的注册类型"
                        f" {str(meta.get('kind'))!r} 不一致"
                    )
                    continue
            values = self.indicators.compute(
                {
                    "indicator": indicator,
                    "params": factor.get("params") or {},
                    "kind": factor_kind,
                },
                bars,
            )
            if len(values) != len(bars):
                raise IndicatorError(
                    f"因子 {factor_id!r} 的指标 {indicator} 输出长度异常",
                    code="INDICATOR_OUTPUT_INVALID",
                    indicator_id=indicator,
                )
            series[factor_id] = list(values)
        if errors:
            raise FactorValidationError(errors)
        return series

    # ------------------------------------------------------------------ 条件求值
    @staticmethod
    def _factor_info(scheme: Any) -> Dict[str, Dict[str, Any]]:
        info: Dict[str, Dict[str, Any]] = {}
        if not isinstance(scheme, dict):
            return info
        for factor in scheme.get("factors") or []:
            if not isinstance(factor, dict) or not isinstance(factor.get("id"), str):
                continue
            factor_id = factor["id"]
            name = factor.get("name")
            info[factor_id] = {
                "name": name.strip() if isinstance(name, str) and name.strip() else factor_id,
                "enabled": factor.get("enabled", True) is not False,
            }
        return info

    @staticmethod
    def _factor_name(factor_info: Dict[str, Dict[str, Any]], factor_id: str) -> str:
        info = factor_info.get(factor_id)
        if info and info.get("name"):
            return str(info["name"])
        return factor_id

    @staticmethod
    def _resolve_leaf(
        leaf: Dict[str, Any], series: Any, index: int, factor_info: Dict[str, Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """解析叶子条件的左右值（含前值）；数据不足或结构非法返回 None。"""
        op = leaf.get("op")
        left = leaf.get("left")
        right = leaf.get("right")
        if op not in OPS or not isinstance(left, str):
            return None
        left_value = _series_value(series, left, index)
        if left_value is None:
            return None
        right_is_factor = isinstance(right, dict)
        right_value: Optional[float]
        if right_is_factor:
            right_id = right.get("factor")
            if not isinstance(right_id, str):
                return None
            right_value = _series_value(series, right_id, index)
            right_text = FactorEngine._factor_name(factor_info, right_id)
        else:
            if isinstance(right, bool) or not isinstance(right, (int, float)):
                return None
            right_id = None
            right_value = float(right)
            if not math.isfinite(right_value):
                return None
            right_text = _fmt(right_value)
        if right_value is None:
            return None
        prev_left = _series_value(series, left, index - 1)
        if right_is_factor:
            prev_right = _series_value(series, right_id, index - 1)
        else:
            prev_right = right_value
        return {
            "op": op,
            "left": left,
            "left_text": FactorEngine._factor_name(factor_info, left),
            "left_value": left_value,
            "right_id": right_id,
            "right_text": right_text,
            "right_value": right_value,
            "right_is_factor": right_is_factor,
            "prev_left": prev_left,
            "prev_right": prev_right,
        }

    def _eval_condition(
        self,
        condition: Any,
        series: Any,
        index: int,
        factor_info: Dict[str, Dict[str, Any]],
        depth: int = 0,
    ) -> Tuple[bool, List[str]]:
        if depth > MAX_CONDITION_DEPTH or not isinstance(condition, dict) or not condition:
            return False, []
        if "all" in condition:
            children = condition.get("all")
            if not isinstance(children, list) or not children:
                return False, []
            reasons: List[str] = []
            for child in children:
                ok, why = self._eval_condition(child, series, index, factor_info, depth + 1)
                if not ok:
                    return False, []
                reasons.extend(why)
            return True, reasons
        if "any" in condition:
            children = condition.get("any")
            if not isinstance(children, list) or not children:
                return False, []
            reasons = []
            matched = False
            for child in children:
                ok, why = self._eval_condition(child, series, index, factor_info, depth + 1)
                if ok:
                    matched = True
                    reasons.extend(why)
            return (True, reasons) if matched else (False, [])
        if "not" in condition:
            ok, _ = self._eval_condition(condition.get("not"), series, index, factor_info, depth + 1)
            if ok:
                return False, []
            return True, [f"不满足条件：{self._describe_condition(condition.get('not'), series, index, factor_info, depth + 1)}"]

        resolved = self._resolve_leaf(condition, series, index, factor_info)
        if resolved is None:
            return False, []
        op = resolved["op"]
        left_value = resolved["left_value"]
        right_value = resolved["right_value"]
        left_text = resolved["left_text"]
        right_text = resolved["right_text"]
        if op in ("cross_above", "cross_below"):
            prev_left = resolved["prev_left"]
            prev_right = resolved["prev_right"]
            if prev_left is None or prev_right is None:
                return False, []
            if op == "cross_above":
                ok = prev_left <= prev_right and left_value > right_value
                relation = "<="
                current_relation = ">"
            else:
                ok = prev_left >= prev_right and left_value < right_value
                relation = ">="
                current_relation = "<"
            if not ok:
                return False, []
            return True, [
                f"{left_text} {CROSS_LABELS[op]} {right_text}（前值 {_fmt(prev_left)} {relation} {_fmt(prev_right)}，"
                f"当前 {_fmt(left_value)} {current_relation} {_fmt(right_value)}）"
            ]
        if op == ">":
            ok = left_value > right_value
        elif op == ">=":
            ok = left_value >= right_value
        elif op == "<":
            ok = left_value < right_value
        else:
            ok = left_value <= right_value
        if not ok:
            return False, []
        right_display = (
            f"{right_text} = {_fmt(right_value)}" if resolved["right_is_factor"] else right_text
        )
        return True, [f"{left_text} = {_fmt(left_value)} {OP_SYMBOLS[op]} {right_display}"]

    def _describe_condition(
        self,
        condition: Any,
        series: Any,
        index: int,
        factor_info: Dict[str, Dict[str, Any]],
        depth: int = 0,
    ) -> str:
        """把条件及其实际值转成可读文本（用于 ``not`` 的解释）。"""
        if depth > MAX_CONDITION_DEPTH or not isinstance(condition, dict) or not condition:
            return "条件"
        if "all" in condition:
            children = condition.get("all")
            if isinstance(children, list) and children:
                return "(" + " 且 ".join(
                    self._describe_condition(child, series, index, factor_info, depth + 1)
                    for child in children
                ) + ")"
            return "条件"
        if "any" in condition:
            children = condition.get("any")
            if isinstance(children, list) and children:
                return "(" + " 或 ".join(
                    self._describe_condition(child, series, index, factor_info, depth + 1)
                    for child in children
                ) + ")"
            return "条件"
        if "not" in condition:
            return "非(" + self._describe_condition(
                condition.get("not"), series, index, factor_info, depth + 1
            ) + ")"
        resolved = self._resolve_leaf(condition, series, index, factor_info)
        if resolved is None:
            return "条件（数据不足）"
        op = resolved["op"]
        left_text = resolved["left_text"]
        right_text = resolved["right_text"]
        if op in ("cross_above", "cross_below"):
            return (
                f"{left_text} {CROSS_LABELS[op]} {right_text}"
                f"（当前 {_fmt(resolved['left_value'])} vs {_fmt(resolved['right_value'])}）"
            )
        right_display = (
            f"{right_text} = {_fmt(resolved['right_value'])}"
            if resolved["right_is_factor"]
            else right_text
        )
        return f"{left_text} = {_fmt(resolved['left_value'])} {OP_SYMBOLS[op]} {right_display}"

    # ------------------------------------------------------------------ 逐 bar / 最新已收盘
    def evaluate_bar(
        self, scheme: Dict[str, Any], series: Dict[str, List[Optional[float]]], index: int
    ) -> Dict[str, Any]:
        """评估第 ``index`` 根 bar；返回 flags/action/reasons/conflict/values。"""
        flags: Dict[str, bool] = {key: False for key in SIGNAL_KEYS}
        reasons: List[str] = []
        values: Dict[str, Optional[float]] = {}
        valid_index = isinstance(index, int) and not isinstance(index, bool) and index >= 0
        if isinstance(series, dict):
            for factor_id in series:
                values[factor_id] = _series_value(series, factor_id, index) if valid_index else None

        def result(action: str = "HOLD", conflict: bool = False) -> Dict[str, Any]:
            return {
                "flags": flags,
                "action": action,
                "reasons": reasons,
                "conflict": conflict,
                "values": values,
            }

        if not valid_index or not isinstance(scheme, dict) or not isinstance(series, dict):
            return result()
        factor_info = self._factor_info(scheme)
        signals = scheme.get("signals")
        if not isinstance(signals, dict):
            return result()
        for key in SIGNAL_KEYS:
            condition = signals.get(key)
            if not isinstance(condition, dict) or not condition:
                continue
            try:
                ok, why = self._eval_condition(condition, series, index, factor_info)
            except Exception:
                ok, why = False, []
            if ok:
                flags[key] = True
                texts = [text for text in why if text]
                reasons.append(
                    f"{SIGNAL_LABELS[key]}：" + ("；".join(texts) if texts else "条件成立")
                )
        conflict = bool(flags["long_entry"] and flags["short_entry"])
        if conflict:
            action = "HOLD"
        elif flags["long_entry"]:
            action = "BUY"
        elif flags["short_entry"]:
            action = "SELL"
        elif flags["long_exit"]:
            action = "EXIT_LONG"
        elif flags["short_exit"]:
            action = "EXIT_SHORT"
        else:
            action = "HOLD"
        return result(action=action, conflict=conflict)

    def evaluate_latest_closed(
        self,
        scheme: Dict[str, Any],
        klines: Sequence[Dict[str, Any]],
        symbol: Optional[str] = None,
    ) -> Dict[str, Any]:
        """对倒数第二根（最后 1 根视为未收盘）评估；``len(klines) >= 2``。"""
        if klines is None or not isinstance(klines, (list, tuple)):
            raise FactorEvaluationError("K 线数据必须是数组")
        bars = list(klines)
        if len(bars) < 2:
            raise FactorEvaluationError(
                f"至少需要 2 根 K 线才能评估最近已收盘 K 线（当前 {len(bars)} 根）",
                details={"bars": len(bars)},
            )
        if not isinstance(scheme, dict):
            raise FactorValidationError(["方案必须是 JSON 对象"])
        series = self.compute_series(scheme, bars)
        index = len(bars) - 2
        result = self.evaluate_bar(scheme, series, index)
        bar = bars[index] if isinstance(bars[index], dict) else {}
        resolved_symbol = symbol
        if not resolved_symbol:
            candidate = scheme.get("symbol")
            if not candidate:
                candidate = bar.get("symbol")
            if not candidate:
                symbols = scheme.get("symbols")
                if isinstance(symbols, list) and symbols and isinstance(symbols[0], str):
                    # 无显式 symbol / scheme["symbol"] / kline.symbol 时的兜底：取方案首个标的。
                    # 实盘/回测调用方应传 symbol=（或 scheme["symbol"]）以精确标注。
                    candidate = symbols[0]
            resolved_symbol = candidate if isinstance(candidate, str) else None
        price: Optional[float] = None
        try:
            raw_price = bar.get("close")
            if raw_price is not None and not isinstance(raw_price, bool):
                numeric = float(raw_price)
                price = numeric if math.isfinite(numeric) else None
        except (TypeError, ValueError):
            price = None
        result.update(
            {
                "symbol": resolved_symbol,
                "timeframe": scheme.get("timeframe"),
                "time": bar.get("time"),
                "price": price,
                "index": index,
            }
        )
        return result


__all__ = [
    "FactorEngine",
    "SIGNAL_KEYS",
    "SIGNAL_LABELS",
    "OPS",
    "SCHEME_ID_PATTERN",
    "FACTOR_ID_PATTERN",
    "infer_factor_kind",
    "is_formula_factor",
]
