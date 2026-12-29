"""策略工坊共享纯函数、常量与基础控件。

从 ``studio.py`` 拆分而来；本模块不得导入 ``studio.py``，供
``factor_edit_dialog.py``、``studio_cards.py`` 与 ``studio.py`` 共用。
"""
from __future__ import annotations

import copy
import json
import math
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPlainTextEdit, QSizePolicy, QWidget

from . import theme
from .ai_errors import (
    UNCONFIGURED_TEXT as FACTOR_AI_UNCONFIGURED_TEXT,
    ai_error_code as _ai_error_code,
    ai_error_text as _ai_error_text,
    ai_is_unconfigured as _ai_is_unconfigured,
)
from .studio_ai import formula_client_errors


def _dialog_geometry(preferred_width: int, preferred_height: int, minimum_width: int, minimum_height: int) -> Tuple[int, int, int, int]:
    width, height = preferred_width, preferred_height
    min_w, min_h = minimum_width, minimum_height
    try:
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            min_w = min(minimum_width, max(320, avail.width() - 32))
            min_h = min(minimum_height, max(240, avail.height() - 32))
            width = min(preferred_width, max(min_w, avail.width() - 48))
            height = min(preferred_height, max(min_h, avail.height() - 48))
    except Exception:
        pass
    return width, height, min_w, min_h


TIMEFRAMES: Tuple[str, ...] = ("1m", "5m", "15m", "1h", "4h", "1d")
SCHEME_ID_RE = r"^[a-z0-9][a-z0-9_-]{1,47}$"
FACTOR_ID_RE = r"^[a-z][a-z0-9_]{1,31}$"
SIGNAL_KEYS: Tuple[str, ...] = ("long_entry", "short_entry", "long_exit", "short_exit")
SIGNAL_GROUPS: Tuple[Tuple[str, str, str, str], ...] = (
    ("long_entry", "多头入场", "满足条件时开多 / 反手做多", "long"),
    ("short_entry", "空头入场", "满足条件时开空 / 反手做空", "short"),
    ("long_exit", "平多", "满足条件时平掉多头持仓", "long"),
    ("short_exit", "平空", "满足条件时平掉空头持仓", "short"),
)
OP_ITEMS: Tuple[Tuple[str, str], ...] = (
    (">", "大于"),
    (">=", "大于等于"),
    ("<", "小于"),
    ("<=", "小于等于"),
    ("cross_above", "上穿"),
    ("cross_below", "下穿"),
)
OP_LABELS: Dict[str, str] = {code: label for code, label in OP_ITEMS}
ALL_OPS: Tuple[str, ...] = tuple(code for code, _label in OP_ITEMS)
SIGNAL_LABELS: Dict[str, str] = {key: title for key, title, _desc, _side in SIGNAL_GROUPS}
ALL_SIGNAL_KEYS: Tuple[str, ...] = tuple(key for key, _title, _desc, _side in SIGNAL_GROUPS)
_DEFAULT_SYMBOLS: Tuple[str, ...] = (
    "BTC-USDT-SWAP",
    "ETH-USDT-SWAP",
    "SOL-USDT-SWAP",
    "XRP-USDT-SWAP",
    "DOGE-USDT-SWAP",
    "ADA-USDT-SWAP",
)
_DRAFT_KEY = "__draft__"
_MAX_ERRORS = 10


def _pretty(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def _fmt_param(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return str(int(value))
        return f"{value:g}"
    if isinstance(value, (int, str)):
        return str(value)
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _params_summary(meta: Optional[Dict[str, Any]], params: Any) -> str:
    """按 schema 顺序输出参数摘要，例如 ``period=9, source=close``。"""
    if not isinstance(params, dict) or not params:
        return "无参数"
    order: List[str] = []
    if isinstance(meta, dict):
        for spec in meta.get("params") or []:
            if isinstance(spec, dict) and spec.get("name"):
                order.append(str(spec["name"]))
    keys = [name for name in order if name in params]
    keys.extend(name for name in params if name not in keys)
    return ", ".join(f"{name}={_fmt_param(params[name])}" for name in keys) or "无参数"


FORMULA_KIND = "formula"
FORMULA_AI_EXAMPLES: Tuple[Tuple[str, str], ...] = (
    ("动能差值", "9/21 EMA 差值占收盘价的百分比，用于捕捉动能"),
    ("RSI 动量", "14日 RSI 与 5日均线差值的动量因子"),
    ("波动率占比", "ATR(14) 占收盘价的百分比，衡量波动率"),
)

FORMULA_GUIDE_REL = "docs/CUSTOM_INDICATORS_GUIDE.md"
FORMULA_RAW_TOKENS: Tuple[Tuple[str, str, str], ...] = (
    ("open", "开盘", "开盘价（每根 K 线的 open）"),
    ("high", "最高", "最高价（high）"),
    ("low", "最低", "最低价（low）"),
    ("close", "收盘", "收盘价（close）"),
    ("volume", "成交量", "成交量（volume）"),
    ("hl2", "均线价", "(high + low) / 2"),
    ("hlc3", "典型价", "(high + low + close) / 3"),
    ("ohlc4", "均价", "(open + high + low + close) / 4"),
)
FORMULA_OPERATORS: Tuple[Tuple[str, str], ...] = (
    ("+", "加"),
    ("-", "减"),
    ("*", "乘"),
    ("/", "除"),
    ("(", "左括号"),
    (")", "右括号"),
    (">", "大于"),
    ("<", "小于"),
    (">=", "大于等于"),
    ("<=", "小于等于"),
    ("==", "等于"),
    ("!=", "不等于"),
)
FORMULA_FUNCTION_TEMPLATES: Tuple[Tuple[str, str, str], ...] = (
    ("ma", "ma(close, 20)", "简单移动平均：ma(x, n)"),
    ("ema", "ema(close, 9)", "指数移动平均：ema(x, n)"),
    ("rsi", "rsi(close, 14)", "相对强弱 RSI：rsi(x, n) 或 rsi(n)"),
    ("atr", "atr(14)", "平均真实波幅：atr(n)"),
    ("std", "std(close, 20)", "总体标准差：std(x, n)"),
    ("highest", "highest(high, 20)", "最近 n 根最大值：highest(x, n)"),
    ("lowest", "lowest(low, 20)", "最近 n 根最小值：lowest(x, n)"),
    ("ref", "ref(close, 1)", "向前 n 根引用：ref(x, n)"),
    ("abs", "abs(close)", "绝对值：abs(x)"),
    ("max", "max(close, open)", "逐元素较大值：max(a, b)"),
    ("min", "min(close, open)", "逐元素较小值：min(a, b)"),
)


def _is_formula_factor(factor: Any) -> bool:
    """formula 因子判定（与 FactorEngine.is_formula_factor 对齐：kind=formula 或非空 formula）。"""
    if not isinstance(factor, dict):
        return False
    if str(factor.get("kind") or "") == FORMULA_KIND:
        return True
    return factor.get("formula") not in (None, "")


def _formula_text(factor: Any) -> str:
    if not isinstance(factor, dict):
        return ""
    return str(factor.get("formula") or "").strip()


def _formula_one_line(factor: Any) -> str:
    return " ".join(_formula_text(factor).split())


def _factor_source(factor: Any) -> str:
    return str(factor.get("source") or "").strip().lower() if isinstance(factor, dict) else ""


def _friendly_factor_ai_error(message: Any, info: Any) -> str:
    code = _ai_error_code(info).upper()
    if _ai_is_unconfigured(message, info) or code == "AI_NOT_CONFIGURED":
        return FACTOR_AI_UNCONFIGURED_TEXT
    text = _ai_error_text(message, info)
    text = re.sub(r"(?i)\bAuthorization\s*[:：]\s*(?:Bearer\s+)?[^\s，。;；]+", "认证信息已隐藏", text)
    text = re.sub(r"(?i)\bBearer\s+[^\s，。;；]+", "Bearer ***", text)
    if code == "AI_INVALID_FACTOR" and ("AI 分析请求失败" in text or not str(message or "").strip()):
        return "AI 生成的公式未通过校验，请调整描述或重试。"
    if code in ("AI_INVALID_RESPONSE", "AI_INVALID_FACTOR") and "AI 分析请求失败" in text:
        return "AI 返回的因子格式异常，请重试。"
    return text


_LIBRARY_FACTOR_KEYS: Tuple[str, ...] = (
    "id", "name", "kind", "indicator", "params", "search_space", "formula", "description", "source", "enabled",
)


def _library_entry_factor(entry: Any) -> Dict[str, Any]:
    """库条目 → 可加入方案的因子定义（剥离 created_at_ms/updated_at_ms 等库专属元数据；enabled 强制 True）。"""
    if not isinstance(entry, dict):
        return {}
    out: Dict[str, Any] = {}
    for key in _LIBRARY_FACTOR_KEYS:
        if key in entry and entry.get(key) is not None:
            out[key] = copy.deepcopy(entry[key])
    out["enabled"] = True
    return out


def _factor_definition_errors(factor: Any) -> List[str]:
    """单个因子定义的本地校验（用于因子库条目加入方案前的兜底；与 _client_errors 的因子部分一致）。"""
    errors: List[str] = []
    if not isinstance(factor, dict):
        return ["因子必须是对象"]
    fid = str(factor.get("id") or "")
    label = fid or "(空)"
    if not re.match(FACTOR_ID_RE, fid):
        errors.append("因子 %s 输出 ID 非法" % label)
    if not str(factor.get("name") or "").strip():
        errors.append("因子 %s 显示名不能为空" % label)
    if _is_formula_factor(factor):
        fkind = factor.get("kind")
        if fkind not in (None, "", FORMULA_KIND):
            errors.append("因子 %s 的 formula kind 非 formula" % label)
        if factor.get("indicator") not in (None, ""):
            errors.append("因子 %s 是 formula 因子，不能同时包含 indicator" % label)
        raw_params = factor.get("params")
        if isinstance(raw_params, dict) and raw_params:
            errors.append("因子 %s 是 formula 因子，params 必须为空或省略" % label)
        elif raw_params is not None and not isinstance(raw_params, dict):
            errors.append("因子 %s 的 params 必须为空对象或省略（formula 因子）" % label)
        raw_formula = factor.get("formula")
        if not isinstance(raw_formula, str) or not raw_formula.strip():
            errors.append("因子 %s 缺少非空 formula 表达式" % label)
        else:
            for ferr in formula_client_errors(raw_formula):
                errors.append("因子 %s 的 formula 非法：%s" % (label, ferr))
    elif not str(factor.get("indicator") or "").strip():
        errors.append("因子 %s 未选择指标" % label)
    return errors


def _factor_core_signature(factor: Any) -> str:
    """因子内容签名（用于判断'已在当前方案'；忽略 enabled/source 与展示性字段）。"""
    if not isinstance(factor, dict):
        return ""
    core = {key: factor.get(key) for key in ("name", "kind", "indicator", "params", "search_space", "formula", "description")}
    try:
        return json.dumps(core, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return str(core)


def _unique_draft_factor_id(base: str, taken: Iterable[str]) -> str:
    taken_set = {str(x) for x in (taken or [])}
    raw = str(base or "")
    candidate = raw
    i = 2
    while candidate in taken_set:
        suffix = "_%d" % i
        candidate = (raw[: max(2, 32 - len(suffix))] + suffix)[:32]
        i += 1
    return candidate


def _format_library_time(ms: Any) -> str:
    try:
        value = float(ms)
        if value <= 0:
            return "—"
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(value / 1000.0))
    except Exception:
        return "—"


def _factor_source_display(factor: Any) -> str:
    src = _factor_source(factor)
    if src == "ai":
        return "AI 生成"
    if src in ("local-demo", "demo"):
        return "本地演示（非 AI）"
    if src == "user":
        return "用户自定义"
    return "手动保存"


def _factor_display(factor: Dict[str, Any]) -> str:
    name = str(factor.get("name") or factor.get("id") or "未命名因子").strip()
    fid = str(factor.get("id") or "")
    return f"{name} · {fid}" if fid else name


def _is_leaf(node: Any) -> bool:
    """是否为标准叶子：键仅 left / op / right，且三者齐全。"""
    if not isinstance(node, dict):
        return False
    if not set(node.keys()) <= {"left", "op", "right"}:
        return False
    return all(key in node for key in ("left", "op", "right"))


def _simple_parts(condition: Any) -> Tuple[Optional[str], Optional[List[Any]]]:
    """简单条件 → (all/any, leaves)；嵌套 / 非标准结构返回 (None, None)。"""
    if not isinstance(condition, dict) or len(condition) != 1:
        return None, None
    if "all" in condition:
        mode = "all"
    elif "any" in condition:
        mode = "any"
    else:
        return None, None
    children = condition.get(mode)
    if not isinstance(children, list):
        return None, None
    for child in children:
        if not _is_leaf(child):
            return None, None
    return mode, list(children)


def _condition_is_simple(condition: Any) -> bool:
    return _simple_parts(condition)[0] is not None


def _count_refs(condition: Any, factor_id: str) -> int:
    """统计条件树（all/any/not 任意嵌套）中引用某因子的次数。"""
    if not isinstance(condition, dict):
        return 0
    total = 0
    if "all" in condition or "any" in condition:
        children = condition.get("all") if "all" in condition else condition.get("any")
        if isinstance(children, list):
            for child in children:
                total += _count_refs(child, factor_id)
        return total
    if "not" in condition:
        return _count_refs(condition.get("not"), factor_id)
    if condition.get("left") == factor_id:
        total += 1
    right = condition.get("right")
    if isinstance(right, dict) and right.get("factor") == factor_id:
        total += 1
    return total


def _count_all_refs(signals: Any, factor_id: str) -> int:
    if not isinstance(signals, dict):
        return 0
    return sum(_count_refs(cond, factor_id) for cond in signals.values())


def _clean_factor_refs(condition: Any, factor_id: str) -> Any:
    """删除条件树中引用 factor_id 的叶子；空节点返回 None。保留未知结构。"""
    if not isinstance(condition, dict):
        return condition
    if "all" in condition or "any" in condition:
        key = "all" if "all" in condition else "any"
        children = condition.get(key)
        if not isinstance(children, list):
            return condition
        kept: List[Any] = []
        for child in children:
            cleaned = _clean_factor_refs(child, factor_id)
            if cleaned is not None:
                kept.append(cleaned)
        if not kept:
            return None
        new_cond = dict(condition)
        new_cond[key] = kept
        return new_cond
    if "not" in condition:
        child = _clean_factor_refs(condition.get("not"), factor_id)
        if child is None:
            return None
        new_cond = dict(condition)
        new_cond["not"] = child
        return new_cond
    if condition.get("left") == factor_id:
        return None
    right = condition.get("right")
    if isinstance(right, dict) and right.get("factor") == factor_id:
        return None
    return condition


def _remap_factor_refs(condition: Any, old_id: str, new_id: str) -> int:
    """原地把条件树中对 old_id 的引用改为 new_id；返回修改数量。"""
    if not isinstance(condition, dict) or old_id == new_id:
        return 0
    changed = 0
    if "all" in condition or "any" in condition:
        key = "all" if "all" in condition else "any"
        children = condition.get(key)
        if isinstance(children, list):
            for child in children:
                changed += _remap_factor_refs(child, old_id, new_id)
        return changed
    if "not" in condition:
        return _remap_factor_refs(condition.get("not"), old_id, new_id)
    if condition.get("left") == old_id:
        condition["left"] = new_id
        changed += 1
    right = condition.get("right")
    if isinstance(right, dict) and right.get("factor") == old_id:
        right["factor"] = new_id
        changed += 1
    return changed


def _extract_errors(payload: Any) -> List[str]:
    """从 bridge.validate_scheme 返回值 / error info 中提取错误列表。"""
    if not isinstance(payload, dict):
        return []
    errors = payload.get("errors")
    if isinstance(errors, (list, tuple)):
        return [str(item) for item in errors if str(item).strip()]
    details = payload.get("details")
    if isinstance(details, dict) and isinstance(details.get("errors"), (list, tuple)):
        return [str(item) for item in details["errors"] if str(item).strip()]
    message = payload.get("message")
    return [str(message)] if message else []


def _errors_from_info(info: Any) -> List[str]:
    if not isinstance(info, dict):
        return []
    return _extract_errors(info) or _extract_errors(info.get("details") or {})


def _normalized(obj: Any) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return repr(obj)


def _repolish(widget: QWidget) -> None:
    try:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()
    except Exception:
        pass


class ElidedLabel(QLabel):
    """按可用宽度自动省略的 QLabel（保留 fullText 供 tooltip / 测试读取）。"""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._full_text = str(text or "")
        self._mode = Qt.TextElideMode.ElideRight
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self.setToolTip(self._full_text or None)
        self._apply()

    def setFullText(self, text: str) -> None:  # noqa: N802 - 项目内命名
        self._full_text = str(text or "")
        self.setToolTip(self._full_text or None)
        self._apply()

    def fullText(self) -> str:  # noqa: N802 - 项目内命名
        return self._full_text

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._apply()

    def _apply(self) -> None:
        width = max(0, self.width() - 2)
        if width > 14 and self._full_text:
            text = self.fontMetrics().elidedText(self._full_text, self._mode, width)
        else:
            text = self._full_text
        super().setText(text)


class _LineNumberArea(QWidget):
    def __init__(self, editor: "JsonCodeEdit") -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.editor.line_number_area_paint_event(event)


class JsonCodeEdit(QPlainTextEdit):
    """带行号的等宽 JSON 编辑器（QPlainTextEdit + 侧栏行号）。"""

    def __init__(self, palette: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._c = palette
        self._line_area = _LineNumberArea(self)
        self.setFont(theme.font(12, mono=True))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(QFontMetrics(self.font()).horizontalAdvance(" ") * 2.0)
        self.setPlaceholderText("在此编辑完整方案 JSON…")
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_area)
        self._update_margin()

    def line_number_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 14 + QFontMetrics(self.font()).horizontalAdvance("9") * digits

    def _update_margin(self, _count: int = 0) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_margin()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_area.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def line_number_area_paint_event(self, event) -> None:
        painter = QPainter(self._line_area)
        painter.fillRect(event.rect(), QColor(self._c.get("panel_alt", "#F8FAFC")))
        painter.setPen(QPen(QColor(self._c.get("border_light", "#E1E6EC")), 1))
        painter.drawLine(self._line_area.width() - 1, event.rect().top(), self._line_area.width() - 1, event.rect().bottom())
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + int(self.blockBoundingRect(block).height())
        painter.setFont(theme.font(10, mono=True))
        painter.setPen(QColor(self._c.get("muted", "#7B8797")))
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(
                    QRect(0, top, self._line_area.width() - 8, self.fontMetrics().height()),
                    int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                    str(number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + int(self.blockBoundingRect(block).height())
            number += 1
        painter.end()


def _fill_factor_combo(combo: QComboBox, factors: Sequence[Dict[str, Any]], current_id: str) -> None:
    combo.blockSignals(True)
    try:
        combo.clear()
        for factor in factors:
            fid = str(factor.get("id") or "")
            if not fid:
                continue
            name = str(factor.get("name") or fid)
            enabled = factor.get("enabled", True) is not False
            label = f"{name} · {fid}" + ("" if enabled else "（已禁用）")
            combo.addItem(label, fid)
            combo.setItemData(combo.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        if not current_id:
            combo.insertItem(0, "（未选择因子）", "")
            combo.setCurrentIndex(0)
        else:
            idx = combo.findData(current_id)
            if idx < 0:
                combo.addItem(f"未知因子 · {current_id}（不存在）", current_id)
                idx = combo.count() - 1
            combo.setCurrentIndex(idx)
    finally:
        combo.blockSignals(False)
