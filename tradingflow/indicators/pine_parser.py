"""Pine Script v6 完整引擎：词法 / 语法 / 静态类型分析（自 pine_full 拆出）。

包含共享常量表、颜色辅助、词法/逻辑行、表达式/语句解析器、类型作用域与
``_FullAnalyzer``。本模块不导入 ``pine_full`` / ``pine_runtime``，可独立导入。
公开入口仍是 :mod:`tradingflow.indicators.pine_full`，由该模块完整回导这里的名字。
"""

from __future__ import annotations

import datetime
import hashlib
import math
import re
import time
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import pine_stdlib as _stdlib

# 常量 / 调色板 / id 生成从旧引擎复用（不修改旧文件；提供本地兜底以便独立导入）
try:  # pragma: no cover - 正常路径
    from .pine_engine import (
        PINE_VERSION, PINE_MAX_PLOTS, PINE_MAX_NAME_LEN, PINE_MAX_INPUTS, PINE_MAX_VARS,
        PINE_MAX_NODES, PINE_MAX_STATEMENTS, PINE_MAX_DEPTH, PINE_MAX_BARS,
        PINE_MAX_HISTORY, PINE_TIME_BUDGET_SEC, PINE_MAX_LINES, PALETTE, COLOR_MAP,
        _derive_id,
    )
except Exception:  # pragma: no cover - 独立使用兜底
    PINE_VERSION = "6"
    PINE_MAX_PLOTS = 6
    PINE_MAX_NAME_LEN = 24
    PINE_MAX_INPUTS = 200
    PINE_MAX_VARS = 5000
    PINE_MAX_NODES = 200000
    PINE_MAX_STATEMENTS = 20000
    PINE_MAX_DEPTH = 80
    PINE_MAX_BARS = 20000
    PINE_MAX_HISTORY = 10000
    PINE_TIME_BUDGET_SEC = 15.0
    PINE_MAX_LINES = 20000
    PALETTE = ("#F0B969", "#6DA9FF", "#C084FC", "#27C98C", "#F06468", "#E5B94E", "#22D3EE", "#F59E0B")
    COLOR_MAP = {
        "color.green": "#27C98C", "color.red": "#F06468", "color.orange": "#F0B969",
        "color.blue": "#6DA9FF", "color.purple": "#C084FC", "color.gray": "#8B93A7",
        "color.grey": "#8B93A7", "color.yellow": "#E5B94E", "color.white": "#FFFFFF",
        "color.black": "#000000", "color.silver": "#C0C0C0", "color.lime": "#00FF00",
        "color.aqua": "#00FFFF", "color.teal": "#008080", "color.navy": "#000080",
        "color.maroon": "#800000", "color.olive": "#808000", "color.fuchsia": "#FF00FF",
    }

    def _derive_id(name: str) -> str:  # type: ignore[misc]
        text = str(name or "").strip().lower()
        slug = re.sub(r"[^a-z0-9_]+", "_", text)
        slug = re.sub(r"_+", "_", slug).strip("_")
        if slug and not slug[0].isalpha():
            slug = "x_" + slug
        digest = hashlib.sha1(str(name or "").encode("utf-8")).hexdigest()[:8]
        if 3 <= len(slug) <= 32:
            return slug
        if slug and slug[0].isalpha():
            return (slug[:23] + "_" + digest)[:32]
        return "custom_" + digest


# ===========================================================================
# 常量表
# ===========================================================================
_SIZE_VALUES = ("tiny", "small", "normal", "large", "huge")
_POSITION_VALUES = ("top_left", "top_center", "top_right", "middle_left", "middle_center",
                    "middle_right", "bottom_left", "bottom_center", "bottom_right")
_LABEL_STYLE_VALUES = (
    "label_down", "label_up", "label_left", "label_right", "label_center",
    "label_lower_left", "label_lower_right", "label_upper_left", "label_upper_right",
    "none", "xcross", "cross", "circle", "square", "diamond", "triangleup", "triangledown",
    "arrowup", "arrowdown",
)
_LINE_STYLE_VALUES = ("solid", "dashed", "dotted", "arrow_left", "arrow_right", "arrow_both")
_TEXT_ALIGN_VALUES = ("left", "center", "right")
_SHAPE_VALUES = ("xcross", "cross", "triangleup", "triangledown", "flag", "circle", "arrowup",
                 "arrowdown", "labelup", "labeldown", "square", "diamond", "hline")
_LOCATION_VALUES = ("abovebar", "belowbar", "top", "bottom", "absolute")
_FORMAT_VALUES = ("mintick", "percent", "price", "volume", "inherit", "none")
_BARSTATE_VALUES = ("islast", "isfirst", "isnew", "isconfirmed", "isrealtime", "ishistory",
                    "isintraday", "isdaily", "isweekly", "ismonthly", "islastconfirmedhistory",
                    "islastbar")
_TIMEFRAME_VALUES = ("isintraday", "isdaily", "isweekly", "ismonthly", "isseconds", "isminutes",
                      "ishours", "isdwm", "period", "multiplier")
_STRATEGY_STATE = (
    "position_size", "position_avg_price", "equity", "initial_capital", "netprofit",
    "grossprofit", "grossloss", "max_drawdown", "openprofit", "openprofit_end",
    "closedtrades", "opentrades", "wintrades", "losstrades",
)
_REQUEST_CONSTANTS = ("barmerge.lookahead_on", "barmerge.lookahead_off", "barmerge.gaps_on", "barmerge.gaps_off")
_STRATEGY_CONSTANTS = (
    "strategy.long", "strategy.short", "strategy.both", "strategy.fixed",
    "strategy.percent_of_equity", "strategy.commission.percent",
    "strategy.commission.cash_per_contract", "strategy.commission.cash_per_order",
    "strategy.margin_long", "strategy.margin_short",
    "strategy.oca.none", "strategy.oca.reduce", "strategy.oca.cancel",
)
_SYMINFO_VALUES = ("mintick", "ticker", "tickerid", "prefix", "currency", "basecurrency", "root",
                   "description", "type", "session", "timezone", "pointvalue", "minmove",
                   "country", "exchange", "stype")
_XLOC_VALUES = ("bar_index", "bar_time")
_EXTEND_VALUES = ("none", "left", "right", "both")
_SCALE_VALUES = ("left", "right", "none")
_DISPLAY_VALUES = ("none", "all", "pane", "data_window", "price_scale", "status_line")
_ALERT_VALUES = ("freq_once_per_bar", "freq_once_per_bar_close", "freq_all")
_MATH_CONST_VALUES = ("pi", "e", "phi", "rphi", "todegrees", "toradians")

# 命名空间常量静态值（分析器校验、运行时求值共用；颜色值单独由 COLOR_MAP 提供）
_NS_STATIC: Dict[str, str] = {}
for _n in _SIZE_VALUES:
    _NS_STATIC["size." + _n] = _n
_NS_STATIC["size.auto"] = "auto"
for _n in _POSITION_VALUES:
    _NS_STATIC["position." + _n] = _n
for _n in _LABEL_STYLE_VALUES:
    _NS_STATIC["label.style_" + _n] = _n
for _n in _LINE_STYLE_VALUES:
    _NS_STATIC["line.style_" + _n] = _n
for _n in _TEXT_ALIGN_VALUES:
    _NS_STATIC["text.align_" + _n] = _n
for _n in ("wrap_auto", "wrap_none"):
    _NS_STATIC["text." + _n] = _n
for _n in _SHAPE_VALUES:
    _NS_STATIC["shape." + _n] = _n
for _n in _LOCATION_VALUES:
    _NS_STATIC["location." + _n] = _n
for _n in _FORMAT_VALUES:
    _NS_STATIC["format." + _n] = ("__mintick__" if _n == "mintick" else
                                  "__percent__" if _n == "percent" else _n)
for _n in _XLOC_VALUES:
    _NS_STATIC["xloc." + _n] = _n
for _n in _EXTEND_VALUES:
    _NS_STATIC["extend." + _n] = _n
for _n in _SCALE_VALUES:
    _NS_STATIC["scale." + _n] = _n
for _n in _DISPLAY_VALUES:
    _NS_STATIC["display." + _n] = _n
for _n in _ALERT_VALUES:
    _NS_STATIC["alert." + _n] = _n
for _n in ("freq_once_per_bar", "freq_once_per_bar_close", "freq_all"):
    _NS_STATIC["alert." + _n] = _n
for _n in _REQUEST_CONSTANTS:
    _NS_STATIC[_n] = _n
for _n in _STRATEGY_CONSTANTS:
    _NS_STATIC[_n] = _n
_NS_STATIC["ticker.heikinashi"] = "__heikinashi__"
_NS_STATIC["strategy.position_size"] = "__strategy_state__"
for _n in _STRATEGY_STATE:
    _NS_STATIC["strategy." + _n] = "__strategy_state__"
for _n in ("style_line", "style_histogram", "style_cross", "style_area", "style_columns",
           "style_stepline", "style_circles", "style_linebr", "style_areabr", "style_stepline_diamond"):
    _NS_STATIC["plot." + _n] = _n

_NS_CONST_TYPES: Dict[str, Optional[str]] = {}
for _k in _NS_STATIC:
    _ns = _k.split(".", 1)[0]
    _NS_CONST_TYPES[_k] = {
        "size": "size", "position": "position", "label": "labelstyle", "line": "linestyle",
        "text": "textalign", "shape": "shape", "location": "location", "format": "format",
    }.get(_ns)

_COLOR_NAMES = {
    "white", "black", "red", "green", "blue", "orange", "purple", "gray", "grey", "yellow",
    "silver", "lime", "aqua", "teal", "navy", "maroon", "olive", "fuchsia",
}
_NAMED_COLORS = {k: str(v).upper() for k, v in COLOR_MAP.items() if k.startswith("color.")}
for _nm in _COLOR_NAMES:
    if "color." + _nm not in _NAMED_COLORS:
        _NAMED_COLORS["color." + _nm] = "#FFFFFF"

_TYPE_NAMES = ("int", "float", "bool", "string", "color", "label", "box", "line", "table", "array", "map", "matrix")
_NAMESPACES = {
    "ta", "math", "str", "array", "color", "label", "box", "line", "table", "input", "indicator",
    "plot", "plotshape", "bgcolor", "alertcondition", "timeframe", "barstate", "syminfo", "size",
    "position", "text", "shape", "location", "format", "xloc", "extend", "scale", "display",
    "alert", "request", "strategy", "library", "import", "export", "method", "map", "ticker",
    "barmerge", "drawing", "runtime",
}

# 内置函数（扁平名）→ (最少参数, 最多参数)。参数个数按位置 + 命名参数总数计。
_BUILTIN_ARITY: Dict[str, Tuple[int, int]] = {
    "indicator": (1, 24),
    "strategy": (1, 40),
    "plot": (1, 24),
    "plotshape": (1, 24),
    "plotchar": (1, 24),
    "plotarrow": (1, 24),
    "bgcolor": (1, 24),
    "fill": (0, 24),
    "alertcondition": (2, 6),
    "alert": (1, 8),
    "nz": (1, 2),
    "na": (1, 1),
    "int": (1, 1),
    "float": (1, 1),
    "bool": (1, 1),
    "string": (1, 1),
    "color": (1, 1),
    "fixnan": (1, 1),
    # ta
    "ta.atr": (1, 1),
    "ta.pivothigh": (3, 3),
    "ta.pivotlow": (3, 3),
    "ta.supertrend": (2, 2),
    "ta.vwma": (2, 2),
    "ta.alma": (3, 4),
    "ta.swma": (1, 1),
    "ta.falling": (1, 1),
    "ta.rising": (1, 1),
    "ta.mom": (1, 2),
    "ta.macd": (1, 4),
    "ta.bb": (2, 3),
    "ta.wpr": (1, 1),
    "ta.cmo": (1, 1),
    "ta.cci": (1, 1),
    "ta.mfi": (1, 1),
    "ta.obv": (0, 0),
    "ta.accumdist": (0, 0),
    "ta.nvi": (0, 0),
    "ta.pvi": (0, 0),
    "ta.pvt": (0, 0),
    "ta.crossover": (2, 2),
    "ta.crossunder": (2, 2),
    "ta.cross": (2, 2),
    "ta.sma": (2, 2),
    "ta.ema": (2, 2),
    "ta.rma": (2, 2),
    "ta.wma": (2, 2),
    "ta.highest": (2, 2),
    "ta.lowest": (2, 2),
    "ta.highestbars": (2, 2),
    "ta.lowestbars": (2, 2),
    "ta.stdev": (2, 3),
    "ta.change": (1, 2),
    "ta.roc": (1, 2),
    "ta.rsi": (2, 2),
    "ta.cum": (1, 1),
    "ta.tr": (0, 1),
    "ta.barssince": (1, 1),
    "ta.valuewhen": (2, 3),
    # math
    "math.abs": (1, 1),
    "math.max": (2, 20),
    "math.min": (2, 20),
    "math.avg": (1, 20),
    "math.ceil": (1, 1),
    "math.floor": (1, 1),
    "math.round": (1, 2),
    "math.sqrt": (1, 1),
    "math.pow": (2, 2),
    "math.log": (1, 1),
    "math.log10": (1, 1),
    "math.log2": (1, 1),
    "math.exp": (1, 1),
    "math.sign": (1, 1),
    "math.todegrees": (1, 1),
    "math.toradians": (1, 1),
    # str
    "str.tostring": (1, 2),
    "str.format": (1, 20),
    "str.length": (1, 1),
    "str.contains": (2, 2),
    "str.startswith": (2, 2),
    "str.endswith": (2, 2),
    "str.lower": (1, 1),
    "str.upper": (1, 1),
    "str.replace": (3, 3),
    "str.replace_all": (3, 3),
    "str.trim": (1, 1),
    "str.substring": (2, 3),
    "str.substr": (2, 3),
    "str.split": (2, 2),
    "str.repeat": (2, 2),
    "str.tonumber": (1, 2),
    "str.format_time": (2, 2),
    # color
    "color.new": (1, 2),
    "color.rgb": (3, 4),
    "color.from_gradient": (3, 3),
    # timeframe
    "timeframe.in_seconds": (0, 1),
    "timeframe.change": (1, 1),
    # input
    "input.int": (1, 20),
    "input.float": (1, 20),
    "input.bool": (1, 20),
    "input.string": (1, 20),
    "input.color": (1, 20),
    "input.source": (1, 20),
    "input.timeframe": (1, 20),
    "input.price": (1, 20),
    "input.symbol": (1, 20),
    "input.text_area": (1, 20),
    # drawings
    "label.new": (3, 24),
    "box.new": (4, 24),
    "line.new": (4, 24),
    "table.new": (3, 24),
    "table.cell": (4, 24),
    "table.merge_cells": (5, 8),
    "table.set_bgcolor": (2, 2),
    "table.set_border_color": (2, 2),
    "table.set_border_width": (2, 2),
    "table.set_frame_color": (2, 2),
    "table.set_frame_width": (2, 2),
    "table.set_position": (2, 2),
    "table.clear": (1, 6),
    # array namespace style
    "array.new": (0, 2),
    "array.from": (0, 64),
    "array.size": (1, 1),
    "array.get": (2, 2),
    "array.push": (2, 2),
    "array.pop": (1, 1),
    "array.unshift": (2, 2),
    "array.shift": (1, 1),
    "array.remove": (2, 2),
    "array.clear": (1, 1),
    "array.insert": (3, 3),
    "array.set": (3, 3),
    "array.last": (1, 1),
    "array.first": (1, 1),
    "array.contains": (2, 2),
    "array.indexof": (2, 2),
    "array.copy": (1, 1),
    "array.join": (1, 2),
    "array.reverse": (1, 1),
    "array.new_float": (0, 2),
    "array.new_int": (0, 2),
    "array.new_bool": (0, 2),
    "array.new_string": (0, 2),
    "array.new_color": (0, 2),
    "array.new_line": (0, 2),
    "array.new_label": (0, 2),
    "array.new_box": (0, 2),
    "array.new_table": (0, 2),
    "array.slice": (2, 3),
    "array.fill": (2, 2),
    "array.range": (1, 3),
    "array.sort": (1, 2),
    "array.sort_indices": (1, 2),
    "array.binary_search_left": (2, 2),
    "array.binary_search_right": (2, 2),
    "array.every": (2, 2),
    "array.all": (2, 2),
    "array.some": (2, 2),
    "array.avg": (1, 1),
    "array.sum": (1, 1),
    "array.min": (1, 1),
    "array.max": (1, 1),
    "array.median": (1, 1),
    "array.variance": (1, 2),
    "array.stdev": (1, 2),
    "array.percentile_linear_interpolation": (2, 2),
    "array.percentile_nearest_rank": (2, 2),
    "array.mode": (1, 1),
    # map
    "map.new": (0, 2),
    "map.from": (0, 64),
    "map.size": (1, 1),
    "map.get": (2, 2),
    "map.put": (3, 3),
    "map.remove": (2, 2),
    "map.contains": (2, 2),
    "map.clear": (1, 1),
    "map.keys": (1, 1),
    "map.values": (1, 1),
    "map.copy": (1, 1),
    "map.update": (2, 2),
    # ticker / timeframe / request / strategy
    "ticker.new": (1, 3),
    "ticker.modify": (4, 4),
    "ticker.heikinashi": (1, 1),
    "request.security": (3, 6),
    "request.security_lower_tf": (2, 6),
    "strategy.entry": (2, 12),
    "strategy.close": (1, 8),
    "strategy.exit": (2, 14),
    "strategy.cancel": (1, 1),
    "strategy.cancel_all": (0, 0),
    "strategy.close_all": (0, 1),
    "strategy.order": (2, 12),
    "strategy.order_cancel": (1, 1),
    "strategy.risk.max_drawdown": (1, 2),
    "strategy.opentrades.entry_bar_index": (0, 1),
    "strategy.opentrades.entry_price": (0, 1),
    "strategy.opentrades.entry_time": (0, 1),
    "strategy.opentrades.size": (0, 1),
    "strategy.closedtrades.exit_bar_index": (0, 1),
    "strategy.closedtrades.exit_price": (0, 1),
    "strategy.closedtrades.exit_time": (0, 1),
    "strategy.closedtrades.pnl": (0, 1),
}
_BUILTIN_FUNCS = set(_BUILTIN_ARITY)

# 对象方法（校验/运行时分派）
_ARRAY_METHODS = {"size", "get", "push", "pop", "unshift", "shift", "remove", "clear", "insert",
                  "set", "last", "first", "contains", "indexof", "copy", "join", "reverse",
                  "slice", "fill", "range", "sort", "sort_indices", "binary_search_left",
                  "binary_search_right", "every", "all", "some", "avg", "sum", "min", "max",
                  "median", "variance", "stdev", "percentile_linear_interpolation",
                  "percentile_nearest_rank", "mode"}
_MAP_METHODS = {"size", "get", "put", "remove", "contains", "clear", "keys", "values", "copy", "update"}
_LABEL_METHODS = {
    "delete", "get_x", "get_y", "get_text", "get_textcolor", "get_color", "get_style", "get_size",
    "get_tooltip", "set_x", "set_y", "set_xy", "set_text", "set_textcolor", "set_color", "set_style",
    "set_size", "set_tooltip", "set_textalign", "copy",
}
_BOX_METHODS = {
    "delete", "get_bottom", "get_top", "get_left", "get_right", "get_bgcolor", "get_border_color",
    "get_border_width", "get_text", "get_text_color", "get_text_size", "get_text_halign",
    "set_right", "set_left", "set_top", "set_bottom", "set_bgcolor", "set_border_color",
    "set_border_width", "set_border_style", "set_text", "set_text_color", "set_text_size",
    "set_text_halign", "set_text_valign", "set_extend", "set_xloc", "copy",
}
_LINE_METHODS = {
    "delete", "set_x1", "set_y1", "set_x2", "set_y2", "set_xy1", "set_xy2", "set_color",
    "set_style", "set_width", "set_extend", "set_xloc", "get_x1", "get_y1", "get_x2", "get_y2",
    "get_color", "get_style", "get_width", "copy",
}
_DRAW_METHODS = {
    "label": _LABEL_METHODS, "box": _BOX_METHODS, "line": _LINE_METHODS,
}
_DRAW_GETTER_TYPES = {
    "label": {"get_x": "int", "get_y": "float", "get_text": "string", "get_textcolor": "color",
              "get_color": "color", "get_style": "string", "get_size": "string", "get_tooltip": "string"},
    "box": {"get_bottom": "float", "get_top": "float", "get_left": "int", "get_right": "int",
            "get_bgcolor": "color", "get_border_color": "color", "get_border_width": "float",
            "get_text": "string", "get_text_color": "color", "get_text_size": "string",
            "get_text_halign": "string"},
    "line": {"get_x1": "int", "get_y1": "float", "get_x2": "int", "get_y2": "float",
             "get_color": "color", "get_style": "string", "get_width": "float"},
}

_MAX_DRAWINGS_PER_KIND = 5000
_MAX_CALL_DEPTH = 32
_MAX_LOOP_ITERS = 500_000
_MAX_STEPS = 8_000_000


# ===========================================================================
# 颜色工具
# ===========================================================================
def _normalize_hex(raw: Any) -> Optional[str]:
    """#RGB/#RGBA/#RRGGBB/#RRGGBBAA → 大写 #RRGGBB / #RRGGBBAA；完全不透明省略 A；全透明 → None。"""
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s.startswith("#"):
        return None
    h = s[1:]
    if not re.fullmatch(r"[0-9a-fA-F]+", h or ""):
        return None
    if len(h) in (3, 4):
        h = "".join(ch * 2 for ch in h)
    if len(h) == 6:
        return "#" + h.upper()
    if len(h) == 8:
        n = int(h, 16)
        a = n & 0xFF
        if a == 0:
            return None
        rgb = h[:6].upper()
        return "#" + rgb if a == 255 else "#" + h.upper()
    return None


def _parse_rgba(color: Any) -> Optional[Tuple[int, int, int, int]]:
    if color is None:
        return None
    s = str(color).strip().upper()
    if not s.startswith("#"):
        s = _NAMED_COLORS.get("color." + s.lower(), s)
    if not s.startswith("#"):
        return None
    h = s[1:]
    try:
        if len(h) == 6:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255
        if len(h) == 8:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)
    except Exception:
        return None
    return None


def _fmt_rgba(r: int, g: int, b: int, a: int) -> Optional[str]:
    r = max(0, min(255, int(r)))
    g = max(0, min(255, int(g)))
    b = max(0, min(255, int(b)))
    a = max(0, min(255, int(a)))
    if a == 0:
        return None
    if a == 255:
        return "#%02X%02X%02X" % (r, g, b)
    return "#%02X%02X%02X%02X" % (r, g, b, a)


def _make_color_new(base: Any, transp: Any = 0) -> Optional[str]:
    rgba = _parse_rgba(base)
    if rgba is None:
        return None
    try:
        t = float(transp) if transp is not None else 0.0
    except (TypeError, ValueError):
        t = 0.0
    if not math.isfinite(t):
        t = 0.0
    t = max(0.0, min(100.0, t))
    alpha = int(round(255.0 * (100.0 - t) / 100.0))
    return _fmt_rgba(rgba[0], rgba[1], rgba[2], alpha)


# ===========================================================================
# 词法 / 逻辑行
# ===========================================================================
_NUM_RE = re.compile(r"(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?")
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_HEX_RE = re.compile(r"#[0-9a-fA-F]{8}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{3}")
_MULTI_OPS = (":=", "==", "!=", ">=", "<=", "=>", "+=", "-=", "*=", "/=", "%=")
_SINGLE_OPS = "+-*/%()[],?:><=."
_CONT_END_OPS = {"+", "-", "*", "/", "%", "==", "!=", ">=", "<=", ">", "<", "?", ":", ",",
                 "=", ":=", "+=", "-=", "*=", "/=", "%="}
_CONT_END_NAMES = {"and", "or", "not"}
_CONT_START_OPS = {"?", "+", "-", "*", "/", "%", "==", "!=", ">=", "<=", ">", "<", ":", ","}
_CONT_START_NAMES = {"and", "or"}


class _FullSyntaxError(Exception):
    pass


class _RuntimeError(Exception):
    pass


class _BreakSignal(Exception):
    pass


class _ContinueSignal(Exception):
    pass


class _ReturnSignal(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


def _lex_physical(raw: str, lineno: int) -> List[Tuple[str, Any, int]]:
    toks: List[Tuple[str, Any, int]] = []
    i = 0
    n = len(raw)
    while i < n:
        c = raw[i]
        if c in " \t":
            i += 1
            continue
        if raw.startswith("//", i):
            break
        if c in ('"', "'"):
            quote = c
            i += 1
            buf: List[str] = []
            while i < n and raw[i] != quote:
                if raw[i] == "\\" and i + 1 < n:
                    nxt = raw[i + 1]
                    if nxt == "n":
                        buf.append("\n")
                    elif nxt == "t":
                        buf.append("\t")
                    elif nxt == "r":
                        buf.append("\r")
                    elif nxt == "u" and i + 5 < n:
                        try:
                            buf.append(chr(int(raw[i + 2:i + 6], 16)))
                            i += 4
                        except Exception:
                            buf.append("u")
                    else:
                        buf.append(nxt)
                    i += 2
                else:
                    buf.append(raw[i])
                    i += 1
            if i >= n:
                raise _FullSyntaxError("第 %d 行: 字符串未闭合" % lineno)
            i += 1
            toks.append(("STR", "".join(buf), lineno))
            continue
        if c == "#":
            m = _HEX_RE.match(raw, i)
            if m:
                toks.append(("COLOR", m.group(0), lineno))
                i = m.end()
                continue
            raise _FullSyntaxError("第 %d 行: 颜色常量格式非法（应为 #RGB/#RRGGBB/#RRGGBBAA）" % lineno)
        if c.isdigit() or (c == "." and i + 1 < n and raw[i + 1].isdigit()):
            m = _NUM_RE.match(raw, i)
            if not m:
                raise _FullSyntaxError("第 %d 行: 数字格式非法" % lineno)
            txt = m.group(0)
            try:
                val: Any = int(txt) if ("." not in txt and "e" not in txt.lower()) else float(txt)
            except Exception:
                raise _FullSyntaxError("第 %d 行: 数字格式非法" % lineno)
            toks.append(("NUM", val, lineno))
            i = m.end()
            continue
        m = _NAME_RE.match(raw, i)
        if m:
            toks.append(("NAME", m.group(0), lineno))
            i = m.end()
            continue
        matched = False
        for op in _MULTI_OPS:
            if raw.startswith(op, i):
                toks.append(("OP", op, lineno))
                i += len(op)
                matched = True
                break
        if matched:
            continue
        if c in _SINGLE_OPS:
            toks.append(("OP", c, lineno))
            i += 1
            continue
        raise _FullSyntaxError("第 %d 行: 不支持的字符 %r（完整 Pine 引擎支持 UDT/数组/函数/循环/绘图对象）" % (lineno, c))
    return toks


def _depth_delta(toks: Sequence[Tuple[str, Any, int]]) -> int:
    d = 0
    for t in toks:
        if t[0] == "OP":
            if t[1] in ("(", "["):
                d += 1
            elif t[1] in (")", "]"):
                d -= 1
    return d


def _build_logical_lines(code: str) -> List[Tuple[int, List[Tuple[str, Any, int]], int]]:
    """把物理行按括号/续行规则合并为逻辑行：[(indent, tokens, first_lineno), ...]。"""
    raw_lines = code.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: List[Tuple[int, List[Tuple[str, Any, int]], int]] = []
    buf: Optional[List[Tuple[str, Any, int]]] = None
    buf_indent = 0
    buf_line = 0
    depth = 0
    prev_cont = False

    def ends_cont(toks: Sequence[Tuple[str, Any, int]], d: int) -> bool:
        if d > 0:
            return True
        if not toks:
            return False
        last = toks[-1]
        if last[0] == "OP" and last[1] in _CONT_END_OPS:
            return True
        return last[0] == "NAME" and last[1] in _CONT_END_NAMES

    for lineno, raw in enumerate(raw_lines, 1):
        if not raw.strip():
            continue
        toks = _lex_physical(raw, lineno)
        if not toks:
            continue
        leading = raw[: len(raw) - len(raw.lstrip(" \t"))]
        indent = 0
        for ch in leading:
            indent += 4 if ch == "\t" else 1
        first = toks[0]
        starts_cont = ((first[0] == "OP" and first[1] in _CONT_START_OPS)
                       or (first[0] == "NAME" and first[1] in _CONT_START_NAMES))
        if buf is not None and (depth > 0 or prev_cont or starts_cont):
            buf.extend(toks)
            depth += _depth_delta(toks)
            prev_cont = ends_cont(toks, depth)
            continue
        if buf is not None:
            if depth > 0:
                raise _FullSyntaxError("第 %d 行: 括号未闭合" % buf_line)
            out.append((buf_indent, buf, buf_line))
        buf = list(toks)
        buf_indent = indent
        buf_line = lineno
        depth = _depth_delta(toks)
        prev_cont = ends_cont(toks, depth)
    if buf is not None:
        if depth > 0:
            raise _FullSyntaxError("第 %d 行: 括号未闭合" % buf_line)
        out.append((buf_indent, buf, buf_line))
    return out


def _find_top_op(toks: Sequence[Tuple[str, Any, int]], op: str) -> int:
    """在括号深度 0 寻找指定 OP token 的下标；找不到返回 -1。"""
    depth = 0
    for idx, t in enumerate(toks):
        if t[0] == "OP":
            if t[1] in ("(", "["):
                depth += 1
            elif t[1] in (")", "]"):
                depth -= 1
            elif depth == 0 and t[1] == op:
                return idx
    return -1


def _find_top_kw(toks: Sequence[Tuple[str, Any, int]], kw: str, start: int = 0) -> int:
    depth = 0
    for idx in range(start, len(toks)):
        t = toks[idx]
        if t[0] == "OP":
            if t[1] in ("(", "["):
                depth += 1
            elif t[1] in (")", "]"):
                depth -= 1
        elif t[0] == "NAME" and depth == 0 and t[1] == kw:
            return idx
    return -1


def _split_top_commas(toks: Sequence[Tuple[str, Any, int]], *, angles: bool = False) -> List[List[Tuple[str, Any, int]]]:
    parts: List[List[Tuple[str, Any, int]]] = []
    cur: List[Tuple[str, Any, int]] = []
    depth = 0
    angle_depth = 0
    for t in toks:
        if t[0] == "OP":
            if t[1] in ("(", "["):
                depth += 1
            elif t[1] in (")", "]"):
                depth -= 1
            elif angles and t[1] == "<":
                angle_depth += 1
            elif angles and t[1] == ">":
                angle_depth -= 1
            elif t[1] == "," and depth == 0:
                if angle_depth:
                    cur.append(t)
                    continue
                parts.append(cur)
                cur = []
                continue
        cur.append(t)
    parts.append(cur)
    return parts


def _read_type_spec(toks: Sequence[Tuple[str, Any, int]], i: int) -> Optional[Tuple[str, int]]:
    """读取类型说明：NAME、NAME<T,...>，以及 series/simple/const 前缀。"""
    if i >= len(toks) or toks[i][0] != "NAME":
        return None
    base = toks[i][1]
    if base in ("series", "simple", "const") and i + 1 < len(toks) and toks[i + 1][0] == "NAME":
        return _read_type_spec(toks, i + 1)
    i += 1
    if i < len(toks) and toks[i][0] == "OP" and toks[i][1] == "<":
        i += 1
        parts: List[str] = []
        while True:
            got = _read_type_spec(toks, i)
            if got is None:
                return None
            part, i = got
            parts.append(part)
            if i < len(toks) and toks[i][0] == "OP" and toks[i][1] == ",":
                i += 1
                continue
            if i < len(toks) and toks[i][0] == "OP" and toks[i][1] == ">":
                i += 1
                break
            return None
        return base + "<" + ",".join(parts) + ">", i
    return base, i


def _type_base(t: Optional[str]) -> Optional[str]:
    if not t:
        return None
    return t.split("<", 1)[0]


def _type_elem(t: Optional[str]) -> Optional[str]:
    if not t or "<" not in t or not t.endswith(">"):
        return None
    inner = t[t.index("<") + 1:-1]
    return inner or None


def _mk_name(name: str, line: int) -> Dict[str, Any]:
    return {"t": "name", "name": name, "line": line}


# ===========================================================================
# 表达式解析（递归下降）
# ===========================================================================
class _ExprParser:
    def __init__(self, owner: "_Parser", toks: Sequence[Tuple[str, Any, int]], line: int, indent: int = 0) -> None:
        self.o = owner
        self.toks = list(toks)
        self.line = line
        self.indent = indent
        self.pos = 0

    # ---- token helpers
    def peek(self, off: int = 0) -> Optional[Tuple[str, Any, int]]:
        j = self.pos + off
        return self.toks[j] if j < len(self.toks) else None

    def at(self, kind: str, val: Any = None, off: int = 0) -> bool:
        t = self.peek(off)
        return t is not None and t[0] == kind and (val is None or t[1] == val)

    def take(self) -> Tuple[str, Any, int]:
        t = self.toks[self.pos]
        self.pos += 1
        return t

    def expect(self, val: str) -> Tuple[str, Any, int]:
        t = self.peek()
        if t is None or t[1] != val:
            got = t[1] if t is not None else "行尾"
            self.o._err(self.line, "表达式语法错误：缺少 %r（实际 %r）" % (val, got))
        self.pos += 1
        return t  # type: ignore[return-value]

    def parse(self) -> Dict[str, Any]:
        node = self.parse_ternary()
        if self.pos < len(self.toks):
            t = self.toks[self.pos]
            self.o._err(t[2], "表达式语法错误：多余的内容 %r" % (t[1],))
        return node

    def parse_ternary(self) -> Dict[str, Any]:
        c = self.parse_or()
        if self.at("OP", "?"):
            ln = self.take()[2]
            a = self.parse_ternary()
            self.expect(":")
            b = self.parse_ternary()
            return {"t": "tern", "c": c, "a": a, "b": b, "line": ln}
        return c

    def parse_or(self) -> Dict[str, Any]:
        left = self.parse_and()
        while self.at("NAME", "or"):
            ln = self.take()[2]
            right = self.parse_and()
            left = {"t": "or", "l": left, "r": right, "line": ln}
        return left

    def parse_and(self) -> Dict[str, Any]:
        left = self.parse_not()
        while self.at("NAME", "and"):
            ln = self.take()[2]
            right = self.parse_not()
            left = {"t": "and", "l": left, "r": right, "line": ln}
        return left

    def parse_not(self) -> Dict[str, Any]:
        if self.at("NAME", "not"):
            ln = self.take()[2]
            return {"t": "not", "e": self.parse_not(), "line": ln}
        return self.parse_cmp()

    def parse_cmp(self) -> Dict[str, Any]:
        left = self.parse_add()
        while True:
            t = self.peek()
            if t is None or t[0] != "OP" or t[1] not in ("==", "!=", ">", ">=", "<", "<="):
                break
            op = self.take()[1]
            right = self.parse_add()
            left = {"t": "cmp", "op": op, "l": left, "r": right, "line": t[2]}
        return left

    def parse_add(self) -> Dict[str, Any]:
        left = self.parse_mul()
        while True:
            t = self.peek()
            if t is None or t[0] != "OP" or t[1] not in ("+", "-"):
                break
            op = self.take()[1]
            right = self.parse_mul()
            left = {"t": "bin", "op": op, "l": left, "r": right, "line": t[2]}
        return left

    def parse_mul(self) -> Dict[str, Any]:
        left = self.parse_unary()
        while True:
            t = self.peek()
            if t is None or t[0] != "OP" or t[1] not in ("*", "/", "%"):
                break
            op = self.take()[1]
            right = self.parse_unary()
            left = {"t": "bin", "op": op, "l": left, "r": right, "line": t[2]}
        return left

    def parse_unary(self) -> Dict[str, Any]:
        t = self.peek()
        if t is not None and t[0] == "OP" and t[1] in ("+", "-"):
            self.take()
            return {"t": "unary", "op": t[1], "e": self.parse_unary(), "line": t[2]}
        return self.parse_postfix()

    # ---- generic type arguments for array.new<T>() etc.
    def _generic_root_ok(self, node: Dict[str, Any]) -> bool:
        while node.get("t") == "member":
            node = node["obj"]
        return node.get("t") == "name" and node.get("name") in ("array", "matrix", "map")

    def _scan_type_args(self) -> Optional[int]:
        """若当前 pos 开始是 <T,...> 且其后紧跟 '('，返回 '<' 之前... 结束下标（指向 '('）。"""
        toks = self.toks
        j = self.pos
        if j >= len(toks) or toks[j][0] != "OP" or toks[j][1] != "<":
            return None
        j += 1
        depth = 1
        need_type = True
        while j < len(toks):
            t = toks[j]
            if t[0] == "NAME":
                if t[1] in ("and", "or", "not", "true", "false", "na"):
                    return None
                j += 1
                need_type = False
            elif t[0] == "OP" and t[1] == "<":
                if need_type:
                    return None
                depth += 1
                j += 1
                need_type = True
            elif t[0] == "OP" and t[1] == ",":
                if need_type:
                    return None
                j += 1
                need_type = True
            elif t[0] == "OP" and t[1] == ">":
                if need_type:
                    return None
                depth -= 1
                j += 1
                if depth == 0:
                    return j if (j < len(toks) and toks[j][0] == "OP" and toks[j][1] == "(") else None
            else:
                return None
        return None

    def _read_type_args(self) -> List[str]:
        start = self.pos
        end = self._scan_type_args()
        if end is None:
            self.o._err(self.line, "泛型类型参数语法非法（如 array.new<box>()）")
        inner = self.toks[start + 1:end - 1]
        out: List[str] = []
        for part in _split_top_commas(inner, angles=True):
            if not part:
                self.o._err(self.line, "泛型类型参数不能为空")
            got = _read_type_spec(part, 0)
            if got is None or got[1] != len(part):
                self.o._err(self.line, "泛型类型参数非法")
            out.append(got[0])
        self.pos = end  # 指向 '('
        return out

    def parse_postfix(self) -> Dict[str, Any]:
        node = self.parse_primary()
        while True:
            t = self.peek()
            if t is None:
                break
            if t[0] == "OP" and t[1] == ".":
                self.take()
                nt = self.peek()
                if nt is None or nt[0] != "NAME":
                    self.o._err(t[2], "成员访问 '.' 后缺少名称")
                self.take()
                node = {"t": "member", "obj": node, "name": nt[1], "line": nt[2]}
                if self._generic_root_ok(node) and self._scan_type_args() is not None and self.at("OP", "<"):
                    targs = self._read_type_args()
                    node = self._parse_call(node, targs)
                continue
            if t[0] == "OP" and t[1] == "(":
                node = self._parse_call(node, [])
                continue
            if t[0] == "OP" and t[1] == "[":
                self.take()
                idx = self.parse_ternary()
                self.expect("]")
                node = {"t": "hist", "base": node, "idx": idx, "line": t[2]}
                continue
            if t[0] == "OP" and t[1] == "<" and self._generic_root_ok(node):
                end = self._scan_type_args()
                if end is not None:
                    targs = self._read_type_args()
                    node = self._parse_call(node, targs)
                    continue
            break
        return node

    def _parse_call(self, callee: Dict[str, Any], type_args: List[str]) -> Dict[str, Any]:
        ln = self.expect("(")[2]
        args: List[Dict[str, Any]] = []
        if self.at("OP", ")"):
            self.take()
            return {"t": "call", "callee": callee, "args": args, "type_args": type_args, "line": ln}
        while True:
            t = self.peek()
            if t is None:
                self.o._err(self.line, "函数调用缺少右括号 ')'")
            if t[0] == "NAME" and self.at("OP", "=", 1):
                name = self.take()[1]
                self.take()
                expr = self.parse_ternary()
                args.append({"name": name, "expr": expr})
            else:
                expr = self.parse_ternary()
                args.append({"name": None, "expr": expr})
            if self.at("OP", ","):
                self.take()
                if self.at("OP", ")"):
                    self.take()
                    break
                continue
            self.expect(")")
            break
        return {"t": "call", "callee": callee, "args": args, "type_args": type_args, "line": ln}

    def parse_primary(self) -> Dict[str, Any]:
        t = self.peek()
        if t is None:
            self.o._err(self.line, "表达式不完整（缺少操作数）")
        k, v, ln = t  # type: ignore[misc]
        if k == "NUM":
            self.take()
            return {"t": "num", "v": v, "line": ln}
        if k == "STR":
            self.take()
            return {"t": "str", "v": v, "line": ln}
        if k == "COLOR":
            self.take()
            return {"t": "color", "v": v, "line": ln}
        if k == "OP" and v == "(":
            self.take()
            node = self.parse_ternary()
            self.expect(")")
            return node
        if k == "OP" and v == "[":
            self.take()
            items: List[Dict[str, Any]] = []
            if self.at("OP", "]"):
                self.take()
                return {"t": "list", "items": items, "line": ln}
            while True:
                items.append(self.parse_ternary())
                if self.at("OP", ","):
                    self.take()
                    if self.at("OP", "]"):
                        self.take()
                        break
                    continue
                self.expect("]")
                break
            return {"t": "list", "items": items, "line": ln}
        if k == "NAME":
            if v == "true" or v == "false":
                self.take()
                return {"t": "bool", "v": v == "true", "line": ln}
            if v == "na":
                self.take()
                if self.at("OP", "("):
                    # na(x) 是内置函数；单独的 na 是常量
                    return {"t": "name", "name": "na", "line": ln}
                return {"t": "na", "line": ln}
            if v == "switch":
                self.take()
                subj: Optional[Dict[str, Any]] = None
                if self.pos < len(self.toks):
                    subj = self.parse_ternary()
                return self.o._parse_switch_arms(self.indent, self.line, subj)
            self.take()
            return {"t": "name", "name": v, "line": ln}
        self.o._err(ln, "表达式语法错误（意外的 %r）" % (v,))


# ===========================================================================
# 语句解析
# ===========================================================================
class _Parser:
    def __init__(self, lines: List[Tuple[int, List[Tuple[str, Any, int]], int]]) -> None:
        self.lines = lines
        self.i = 0
        self.functions: Dict[str, Dict[str, Any]] = {}
        self.function_names: List[str] = []
        self.type_defs: Dict[str, Dict[str, Any]] = {}
        self._decl_seq = 0

    def _err(self, line: int, msg: str) -> None:
        raise _FullSyntaxError(("第 %d 行: %s" % (line, msg)) if line else msg)

    def _next_decl_id(self) -> int:
        self._decl_seq += 1
        return self._decl_seq

    def _parse_expr_tokens(self, toks: Sequence[Tuple[str, Any, int]], line: int, indent: int) -> Dict[str, Any]:
        if not toks:
            self._err(line, "缺少表达式")
        return _ExprParser(self, toks, line, indent).parse()

    # ---- program / blocks
    def parse_program(self) -> List[Dict[str, Any]]:
        for _indent, toks, ln in self.lines:
            first = toks[0]
            if first[0] != "NAME":
                continue
            nm = first[1]
            if nm in ("import", "export"):
                self._err(ln, "不支持 %s（完整 Pine 引擎不支持模块导入/导出）" % nm)
            if nm == "library":
                self._err(ln, "不支持 library（V5.5 仅支持 indicator/strategy 与本地 request 数据）")
            if nm == "method":
                self._err(ln, "不支持 method 声明（不支持自定义对象方法）")
            if nm == "study":
                self._err(ln, "不支持 study(...)（请使用 indicator(...)）")
        if self.lines and self.lines[0][0] != 0:
            self._err(self.lines[0][2], "顶层语句不能缩进")
        stmts = self._parse_statements(0, top=True)
        return stmts

    def _parse_statements(self, indent: int, top: bool) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        while self.i < len(self.lines):
            ln_indent, toks, lineno = self.lines[self.i]
            if ln_indent < indent:
                break
            if ln_indent > indent:
                self._err(lineno, "缩进不一致（意外的额外缩进）")
            if toks[0][0] == "NAME" and toks[0][1] == "else":
                self._err(lineno, "else 缺少对应的 if")
            out.append(self._parse_statement(indent, top))
        return out

    def _parse_block(self, parent_indent: int, what: str = "语句块") -> List[Dict[str, Any]]:
        if self.i >= len(self.lines) or self.lines[self.i][0] <= parent_indent:
            prev = self.lines[self.i - 1][2] if self.i > 0 else 0
            self._err(prev, "%s 需要缩进代码块" % what)
        block_indent = self.lines[self.i][0]
        return self._parse_statements(block_indent, top=False)

    def _parse_statement(self, indent: int, top: bool) -> Dict[str, Any]:
        ln_indent, toks, lineno = self.lines[self.i]
        self.i += 1
        first = toks[0][1] if toks[0][0] == "NAME" else None
        if first == "type":
            if not top:
                self._err(lineno, "type 声明只能位于顶层")
            return self._parse_type(toks, lineno)
        if first == "if":
            return self._parse_if(toks, lineno, indent)
        if first == "for":
            return self._parse_for(toks, lineno, indent)
        if first == "while":
            return self._parse_while(toks, lineno, indent)
        if first in ("break", "continue"):
            if len(toks) != 1:
                self._err(lineno, "%s 语句不能带参数" % first)
            return {"t": first, "line": lineno}
        if first == "return":
            if len(toks) < 2:
                self._err(lineno, "return 缺少返回值表达式")
            return {"t": "return", "expr": self._parse_expr_tokens(toks[1:], lineno, indent), "line": lineno}
        if first in ("var", "varip"):
            return self._parse_var(toks, lineno, indent)
        if self._is_funcdef(toks):
            if not top:
                self._err(lineno, "函数定义只能位于顶层")
            return self._parse_funcdef(toks, lineno, indent)
        decl = self._try_typed_decl(toks, lineno, indent)
        if decl is not None:
            return decl
        assign = self._try_assign(toks, lineno, indent)
        if assign is not None:
            return assign
        expr = self._parse_expr_tokens(toks, lineno, indent)
        return {"t": "expr", "expr": expr, "line": lineno}

    # ---- type declarations
    def _parse_type(self, toks: Sequence[Tuple[str, Any, int]], lineno: int) -> Dict[str, Any]:
        if len(toks) != 2 or toks[1][0] != "NAME":
            self._err(lineno, "type 声明语法非法（应为 type Name）")
        name = toks[1][1]
        if name in self.type_defs:
            self._err(lineno, "类型重复定义：%s" % name)
        if self.i >= len(self.lines) or self.lines[self.i][0] <= 0:
            self._err(lineno, "type %s 需要缩进的字段声明" % name)
        findent = self.lines[self.i][0]
        fields: List[Dict[str, Any]] = []
        while self.i < len(self.lines):
            ind, ftoks, fln = self.lines[self.i]
            if ind < findent:
                break
            if ind > findent:
                self._err(fln, "type 字段缩进不一致")
            self.i += 1
            got = _read_type_spec(ftoks, 0)
            if got is None:
                self._err(fln, "type 字段语法非法（应为 类型 字段名 [= 默认值]）")
            ftype, j = got
            if j >= len(ftoks) or ftoks[j][0] != "NAME":
                self._err(fln, "type 字段缺少字段名（应为 类型 字段名 [= 默认值]）")
            fname = ftoks[j][1]
            j += 1
            default: Optional[Dict[str, Any]] = None
            if j < len(ftoks):
                if ftoks[j][0] == "OP" and ftoks[j][1] == "=":
                    if j + 1 >= len(ftoks):
                        self._err(fln, "type 字段默认值缺失")
                    default = self._parse_expr_tokens(ftoks[j + 1:], fln, findent)
                else:
                    self._err(fln, "type 字段声明无法解析（多余内容）")
            if any(f["name"] == fname for f in fields):
                self._err(fln, "type %s 字段重复：%s" % (name, fname))
            fields.append({"name": fname, "type": ftype, "default": default, "line": fln})
        if not fields:
            self._err(lineno, "type %s 至少需要 1 个字段" % name)
        self.type_defs[name] = {"name": name, "fields": fields, "line": lineno}
        return {"t": "type", "name": name, "fields": fields, "line": lineno}

    # ---- functions
    def _is_funcdef(self, toks: Sequence[Tuple[str, Any, int]]) -> bool:
        if len(toks) < 4 or toks[0][0] != "NAME" or not (toks[1][0] == "OP" and toks[1][1] == "("):
            return False
        depth = 0
        j = 1
        while j < len(toks):
            if toks[j][0] == "OP":
                if toks[j][1] == "(":
                    depth += 1
                elif toks[j][1] == ")":
                    depth -= 1
                    if depth == 0:
                        break
            j += 1
        if j >= len(toks):
            return False
        return j + 1 < len(toks) and toks[j + 1][0] == "OP" and toks[j + 1][1] == "=>"

    def _parse_params(self, toks: Sequence[Tuple[str, Any, int]], lineno: int) -> List[Dict[str, Any]]:
        if not toks:
            return []
        parts = _split_top_commas(toks)
        params: List[Dict[str, Any]] = []
        for part in parts:
            if not part:
                self._err(lineno, "函数参数列表语法非法（空参数）")
            got = _read_type_spec(part, 0)
            ptype: Optional[str] = None
            pname: Optional[str] = None
            k = 0
            if got is not None and got[1] < len(part) and part[got[1]][0] == "NAME":
                ptype = got[0]
                pname = part[got[1]][1]
                k = got[1] + 1
            elif part[0][0] == "NAME":
                pname = part[0][1]
                k = 1
            else:
                self._err(lineno, "函数参数语法非法")
            default: Optional[Dict[str, Any]] = None
            if k < len(part):
                if part[k][0] == "OP" and part[k][1] == "=":
                    if k + 1 >= len(part):
                        self._err(lineno, "函数参数默认值缺失")
                    default = self._parse_expr_tokens(part[k + 1:], lineno, 0)
                else:
                    self._err(lineno, "函数参数语法非法（多余内容）")
            if any(p["name"] == pname for p in params):
                self._err(lineno, "函数参数重复：%s" % pname)
            params.append({"name": pname, "type": ptype, "default": default})
        return params

    def _parse_funcdef(self, toks: Sequence[Tuple[str, Any, int]], lineno: int, indent: int) -> Dict[str, Any]:
        name = toks[0][1]
        if name in self.functions:
            self._err(lineno, "函数重复定义：%s" % name)
        depth = 0
        j = 1
        while j < len(toks):
            if toks[j][0] == "OP":
                if toks[j][1] == "(":
                    depth += 1
                elif toks[j][1] == ")":
                    depth -= 1
                    if depth == 0:
                        break
            j += 1
        params = self._parse_params(toks[2:j], lineno)
        rest = toks[j + 2:]
        body: Optional[List[Dict[str, Any]]] = None
        expr_body: Optional[Dict[str, Any]] = None
        if rest:
            expr_body = self._parse_expr_tokens(rest, lineno, indent)
        else:
            body = self._parse_block(indent, "函数定义")
        node = {"t": "func", "name": name, "params": params, "body": body,
                "expr_body": expr_body, "line": lineno}
        self.functions[name] = node
        self.function_names.append(name)
        return node

    # ---- control flow
    def _parse_if(self, toks: Sequence[Tuple[str, Any, int]], lineno: int, indent: int) -> Dict[str, Any]:
        if len(toks) < 2:
            self._err(lineno, "if 缺少条件表达式")
        cond = self._parse_expr_tokens(toks[1:], lineno, indent)
        then_body = self._parse_block(indent, "if 语句")
        else_body: List[Dict[str, Any]] = []
        if self.i < len(self.lines):
            ni, nt, nl = self.lines[self.i]
            if ni == indent and nt[0][0] == "NAME" and nt[0][1] == "else":
                self.i += 1
                if len(nt) >= 2 and nt[1][0] == "NAME" and nt[1][1] == "if":
                    else_body = [self._parse_if(nt[1:], nl, indent)]
                else:
                    if len(nt) != 1:
                        self._err(nl, "else 后只能跟 if 条件，或单独 else 后换行缩进")
                    else_body = self._parse_block(indent, "else 语句")
        return {"t": "if", "cond": cond, "then": then_body, "else": else_body, "line": lineno}

    def _parse_for(self, toks: Sequence[Tuple[str, Any, int]], lineno: int, indent: int) -> Dict[str, Any]:
        rest = toks[1:]
        if len(rest) < 2 or rest[0][0] != "NAME":
            self._err(lineno, "for 循环语法非法（应为 for i = a to b 或 for x in array）")
        var = rest[0][1]
        if rest[1][0] == "NAME" and rest[1][1] == "in":
            if len(rest) < 3:
                self._err(lineno, "for-in 循环缺少可迭代对象")
            iter_node = self._parse_expr_tokens(rest[2:], lineno, indent)
            body = self._parse_block(indent, "for 循环")
            return {"t": "for", "var": var, "iter": iter_node, "start": None, "end": None,
                    "step": None, "body": body, "line": lineno}
        if rest[1][0] == "OP" and rest[1][1] == "=":
            k_to = _find_top_kw(rest, "to", 2)
            if k_to < 0:
                self._err(lineno, "for 循环缺少 to（应为 for i = a to b [by step]）")
            k_by = _find_top_kw(rest, "by", k_to + 1)
            if k_by < 0:
                end_toks = rest[k_to + 1:]
                step_toks: Sequence[Tuple[str, Any, int]] = []
            else:
                end_toks = rest[k_to + 1:k_by]
                step_toks = rest[k_by + 1:]
            start = self._parse_expr_tokens(rest[2:k_to], lineno, indent)
            end = self._parse_expr_tokens(end_toks, lineno, indent)
            step = self._parse_expr_tokens(step_toks, lineno, indent) if step_toks else None
            body = self._parse_block(indent, "for 循环")
            return {"t": "for", "var": var, "iter": None, "start": start, "end": end,
                    "step": step, "body": body, "line": lineno}
        self._err(lineno, "for 循环语法非法（应为 for i = a to b 或 for x in array）")

    def _parse_while(self, toks: Sequence[Tuple[str, Any, int]], lineno: int, indent: int) -> Dict[str, Any]:
        if len(toks) < 2:
            self._err(lineno, "while 缺少条件表达式")
        cond = self._parse_expr_tokens(toks[1:], lineno, indent)
        body = self._parse_block(indent, "while 循环")
        return {"t": "while", "cond": cond, "body": body, "line": lineno}

    def _parse_switch_arms(self, switch_indent: int, line: int,
                           subject: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if self.i >= len(self.lines) or self.lines[self.i][0] <= switch_indent:
            self._err(line, "switch 需要缩进的分支（pattern => 结果）")
        arm_indent = self.lines[self.i][0]
        arms: List[Dict[str, Any]] = []
        while self.i < len(self.lines):
            ind, toks, ln = self.lines[self.i]
            if ind < arm_indent:
                break
            if ind > arm_indent:
                self._err(ln, "switch 分支缩进不一致")
            self.i += 1
            k = _find_top_op(toks, "=>")
            if k < 0:
                self._err(ln, "switch 分支缺少 =>")
            pat_toks = toks[:k]
            body_toks = toks[k + 1:]
            pat = self._parse_expr_tokens(pat_toks, ln, arm_indent) if pat_toks else None
            if body_toks:
                expr = self._parse_expr_tokens(body_toks, ln, arm_indent)
                arms.append({"pat": pat, "expr": expr, "stmts": None, "line": ln})
            else:
                if self.i < len(self.lines) and self.lines[self.i][0] > arm_indent:
                    stmts = self._parse_block(arm_indent, "switch 分支")
                    arms.append({"pat": pat, "expr": None, "stmts": stmts, "line": ln})
                else:
                    self._err(ln, "switch 分支 => 后缺少结果表达式或缩进块")
        if not arms:
            self._err(line, "switch 至少需要 1 个分支")
        return {"t": "switch", "subject": subject, "arms": arms, "line": line}

    # ---- declarations / assignments
    def _mk_decl(self, name: str, vtype: Optional[str], expr: Optional[Dict[str, Any]],
                 lineno: int, is_var: bool) -> Dict[str, Any]:
        node: Dict[str, Any] = {
            "t": "assign", "target": _mk_name(name, lineno), "expr": expr,
            "decl": True, "reassign": False, "var": is_var, "vtype": vtype,
            "line": lineno, "decl_id": self._next_decl_id(),
        }
        return node

    def _parse_var(self, toks: Sequence[Tuple[str, Any, int]], lineno: int, indent: int) -> Dict[str, Any]:
        rest = toks[1:]
        if not rest or rest[0][0] != "NAME":
            self._err(lineno, "var 声明语法非法（应为 var [type] name = expr）")
        # 判断是否有类型前缀：类型说明后仍紧跟 NAME
        got = _read_type_spec(rest, 0)
        vtype: Optional[str] = None
        j = 0
        if got is not None and got[1] < len(rest) and rest[got[1]][0] == "NAME":
            vtype = got[0]
            j = got[1]
        if rest[j][0] != "NAME":
            self._err(lineno, "var 声明缺少变量名")
        name = rest[j][1]
        k = j + 1
        expr: Optional[Dict[str, Any]] = None
        if k < len(rest):
            if rest[k][0] == "OP" and rest[k][1] == "=":
                if k + 1 >= len(rest):
                    self._err(lineno, "var 声明缺少初始值")
                expr = self._parse_expr_tokens(rest[k + 1:], lineno, indent)
            else:
                self._err(lineno, "var 声明语法非法（多余内容）")
        return self._mk_decl(name, vtype, expr, lineno, is_var=True)

    def _try_typed_decl(self, toks: Sequence[Tuple[str, Any, int]], lineno: int,
                        indent: int) -> Optional[Dict[str, Any]]:
        if toks[0][0] != "NAME":
            return None
        if toks[0][1] in ("if", "else", "for", "while", "switch", "type", "var", "varip",
                          "break", "continue", "return", "import", "export", "library"):
            return None
        got = _read_type_spec(toks, 0)
        if got is None:
            return None
        vtype, j = got
        if j >= len(toks) or toks[j][0] != "NAME":
            return None
        name = toks[j][1]
        k = j + 1
        if k == len(toks):
            return self._mk_decl(name, vtype, None, lineno, is_var=False)
        if toks[k][0] == "OP" and toks[k][1] == "=":
            expr = self._parse_expr_tokens(toks[k + 1:], lineno, indent)
            return self._mk_decl(name, vtype, expr, lineno, is_var=False)
        return None

    def _parse_lvalue(self, toks: Sequence[Tuple[str, Any, int]], lineno: int,
                      indent: int) -> Dict[str, Any]:
        node = self._parse_expr_tokens(toks, lineno, indent)
        if node.get("t") in ("name", "member"):
            return node
        self._err(lineno, "赋值目标非法（仅支持变量、对象字段；数组请用 array.set 或 set()）")

    def _try_assign(self, toks: Sequence[Tuple[str, Any, int]], lineno: int,
                    indent: int) -> Optional[Dict[str, Any]]:
        for op in (":=", "+=", "-=", "*=", "/=", "%="):
            k = _find_top_op(toks, op)
            if k < 0:
                continue
            if k == 0 or k + 1 >= len(toks):
                self._err(lineno, "赋值语句不完整")
            target = self._parse_lvalue(toks[:k], lineno, indent)
            rhs = self._parse_expr_tokens(toks[k + 1:], lineno, indent)
            if op == ":=":
                return {"t": "assign", "target": target, "expr": rhs, "decl": False,
                        "reassign": True, "var": False, "vtype": None, "line": lineno,
                        "decl_id": self._next_decl_id()}
            lhs_expr = target
            combined = {"t": "bin", "op": op[0], "l": lhs_expr, "r": rhs, "line": lineno}
            return {"t": "assign", "target": target, "expr": combined, "decl": False,
                    "reassign": True, "var": False, "vtype": None, "line": lineno,
                    "decl_id": self._next_decl_id()}
        k = _find_top_op(toks, "=")
        if k < 0:
            return None
        if k == 0 or k + 1 >= len(toks):
            self._err(lineno, "赋值语句不完整")
        lhs = toks[:k]
        rhs = self._parse_expr_tokens(toks[k + 1:], lineno, indent)
        if lhs[0][0] == "OP" and lhs[0][1] == "[":
            if lhs[-1][0] != "OP" or lhs[-1][1] != "]":
                self._err(lineno, "元组解构语法非法（应为 [a, b] = expr）")
            inner = lhs[1:-1]
            names: List[str] = []
            for part in _split_top_commas(inner):
                if len(part) != 1 or part[0][0] != "NAME":
                    self._err(lineno, "元组解构仅支持变量名（[a, b] = expr）")
                names.append(part[0][1])
            if len(names) < 2 or len(set(names)) != len(names):
                self._err(lineno, "元组解构变量至少 2 个且不能重复")
            return {"t": "tuple_assign", "names": names, "expr": rhs, "line": lineno}
        target = self._parse_lvalue(lhs, lineno, indent)
        if target.get("t") == "name" and len(lhs) == 1:
            return self._mk_decl(target["name"], None, rhs, lineno, is_var=False)
        return {"t": "assign", "target": target, "expr": rhs, "decl": False,
                "reassign": True, "var": False, "vtype": None, "line": lineno,
                "decl_id": self._next_decl_id()}


# ===========================================================================
# 静态分析（校验 + 类型推断 + 元数据收集）
# ===========================================================================
_MISSING = object()
_BUILTIN_NAME_TYPES: Dict[str, str] = {
    "open": "float", "high": "float", "low": "float", "close": "float", "volume": "float",
    "hl2": "float", "hlc3": "float", "ohlc4": "float", "time": "int", "bar_index": "int",
    "last_bar_index": "int", "timenow": "int",
}
_SIMPLE_NODES = ("name", "num", "str", "bool", "color", "na")
_INPUT_POSITIONAL = {
    "int": ["defval", "title", "minval", "maxval", "step", "tooltip", "inline", "group", "confirm", "display", "active"],
    "float": ["defval", "title", "minval", "maxval", "step", "tooltip", "inline", "group", "confirm", "display", "active"],
    "bool": ["defval", "title", "tooltip", "inline", "group", "confirm", "display", "active"],
    "string": ["defval", "title", "options", "tooltip", "inline", "group", "confirm", "display", "active"],
    "color": ["defval", "title", "tooltip", "inline", "group", "confirm", "display", "active"],
    "source": ["defval", "title", "tooltip", "inline", "group", "confirm", "display", "active"],
    "timeframe": ["defval", "title", "options", "tooltip", "inline", "group", "confirm", "display", "active"],
    "price": ["defval", "title", "minval", "maxval", "step", "tooltip", "inline", "group", "confirm", "display", "active"],
    "symbol": ["defval", "title", "tooltip", "inline", "group", "confirm", "display", "active"],
    "text_area": ["defval", "title", "tooltip", "inline", "group", "confirm", "display", "active"],
}
_PLOT_POSITIONAL = ["series", "title", "color", "linewidth", "style", "trackprice", "histbase",
                    "offset", "join", "editable", "show_last", "display", "format", "precision",
                    "force_overlay"]
_PLOTSHAPE_POSITIONAL = ["series", "title", "style", "location", "color", "offset", "text",
                         "textcolor", "editable", "size", "show_last", "display", "format",
                         "precision", "force_overlay"]
_INDICATOR_POSITIONAL = ["title", "shorttitle", "overlay", "format", "precision", "scale",
                         "max_bars_back", "timeframe", "timeframe_gaps", "explicit_plot_zorder",
                         "max_lines_count", "max_labels_count", "max_boxes_count",
                         "calc_bars_count", "max_polylines_count", "dynamic_requests",
                         "behind_chart"]
_BGCOLOR_POSITIONAL = ["color", "offset", "editable", "show_last", "title", "display", "force_overlay"]
_ALERT_POSITIONAL = ["condition", "title", "message"]
_STRATEGY_POSITIONAL = [
    "title", "shorttitle", "overlay", "format", "precision", "scale", "pyramiding",
    "calc_on_order_fills", "calc_on_every_tick", "use_bar_magnifier", "max_bars_back",
    "backtest_fill_limits_assumption", "default_qty_type", "default_qty", "initial_capital",
    "currency", "slippage", "commission_type", "commission_value", "process_orders_on_close",
    "close_entries_rule", "margin_long", "margin_short", "explicit_plot_zorder",
    "max_lines_count", "max_labels_count", "max_boxes_count", "calc_bars_count",
    "risk_free_rate", "max_drawdown",
]
_STRATEGY_FUNC_NAMES = {"entry", "close", "exit", "cancel", "cancel_all", "close_all",
                        "order", "order_cancel"}
_DRAW_POSITIONAL = {
    "label.new": ["x", "y", "text", "xloc", "yloc", "color", "style", "textcolor", "size",
                  "textalign", "tooltip"],
    "box.new": ["left", "top", "right", "bottom", "border_color", "border_width", "border_style",
                "bgcolor", "text", "text_size", "text_color", "text_halign", "text_valign",
                "extend", "xloc", "text_wrap"],
    "line.new": ["x1", "y1", "x2", "y2", "xloc", "extend", "color", "style", "width"],
    "table.new": ["position", "columns", "rows", "bgcolor", "border_color", "border_width",
                  "frame_color", "frame_width", "border_style", "frame_style"],
    "table.cell": ["table_id", "column", "row", "text", "width", "height", "text_color",
                   "text_halign", "text_valign", "text_size", "bgcolor", "tooltip"],
    "table.merge_cells": ["table_id", "start_col", "start_row", "end_col", "end_row"],
}
_DRAW_KINDS = {
    "label.new": "label", "box.new": "box", "line.new": "line",
    "table.new": "table", "table.cell": "table", "table.merge_cells": "table",
    "table.set_bgcolor": "table", "table.set_border_color": "table",
    "table.set_border_width": "table", "table.set_frame_color": "table",
    "table.set_frame_width": "table", "table.set_position": "table", "table.clear": "table",
}
_DRAWING_KIND_ORDER = ["labels", "boxes", "lines", "tables", "bgcolor", "plotshapes"]
_DRAWING_KIND_PLURAL = {"label": "labels", "box": "boxes", "line": "lines", "table": "tables",
                        "bgcolor": "bgcolor", "plotshape": "plotshapes"}


def _pure_chain(node: Any) -> Optional[List[str]]:
    """若是纯 Name / Member(Name,...) 链，返回 ['a','b',...]；否则 None。"""
    parts: List[str] = []
    cur = node
    while isinstance(cur, dict) and cur.get("t") == "member":
        parts.append(cur.get("name"))
        cur = cur.get("obj")
    if isinstance(cur, dict) and cur.get("t") == "name":
        parts.append(cur.get("name"))
        parts.reverse()
        return parts
    return None


class _TypeScope:
    __slots__ = ("vars", "parent")

    def __init__(self, parent: Optional["_TypeScope"] = None) -> None:
        self.vars: Dict[str, Optional[str]] = {}
        self.parent = parent

    def lookup(self, name: str) -> Any:
        cur: Optional[_TypeScope] = self
        while cur is not None:
            if name in cur.vars:
                return cur.vars[name]
            cur = cur.parent
        return _MISSING

    def declare(self, name: str, typ: Optional[str]) -> None:
        self.vars[name] = typ


def _merge_types(a: Optional[str], b: Optional[str]) -> Optional[str]:
    if a == b:
        return a
    if a is None:
        return b
    if b is None:
        return a
    if a in ("int", "float") and b in ("int", "float"):
        return "float" if "float" in (a, b) else "int"
    return None


class _FullAnalyzer:
    """静态校验 + 轻量类型推断 + 元数据/调用点索引收集。"""

    def __init__(self, stmts: List[Dict[str, Any]], functions: Dict[str, Dict[str, Any]],
                 type_defs: Dict[str, Dict[str, Any]], code: str) -> None:
        self.stmts = stmts
        self.functions = functions
        self.type_defs = dict(type_defs)
        self.code = code
        self.errors: List[str] = []
        self.nodes = 0
        self.stmt_count = 0
        self.var_sites = 0
        self.plots: List[Dict[str, Any]] = []
        self.plotshapes: List[Dict[str, Any]] = []
        self.bgcolors: List[Dict[str, Any]] = []
        self.inputs: List[Dict[str, Any]] = []
        self.drawing_kinds: set = set()
        self.indicator_meta: Dict[str, Any] = {}
        self.indicator_calls = 0
        self.strategy_meta: Dict[str, Any] = {}
        self.strategy_calls = 0
        self.request_calls = 0
        self.function_depth = 0
        self.watch_nodes: List[Dict[str, Any]] = []
        self._watch_ids: set = set()
        self.consts: Dict[str, Any] = {}
        self.loop_depth = 0
        self.global_names: List[str] = []
        self.global_scope = _TypeScope()
        self._node_limit_reported = False
        self._stmt_limit_reported = False
        self._var_limit_reported = False
        self._collect_globals()

    # ---- helpers
    def err(self, line: int, msg: str) -> None:
        if len(self.errors) < 40:
            self.errors.append(("第 %d 行: %s" % (line, msg)) if line else msg)

    def _watch(self, node: Optional[Dict[str, Any]]) -> None:
        if not isinstance(node, dict):
            return
        nid = id(node)
        if nid not in self._watch_ids:
            self._watch_ids.add(nid)
            self.watch_nodes.append(node)

    def _collect_globals(self) -> None:
        """预收集顶层声明的名字与声明类型，使函数可引用后声明的全局名（并允许历史对齐）。"""
        for st in self.stmts:
            if st.get("t") == "assign" and st.get("decl"):
                tgt = st.get("target") or {}
                if tgt.get("t") != "name":
                    continue
                name = tgt.get("name")
                if not isinstance(name, str):
                    continue
                if name in self.global_scope.vars:
                    continue
                vtype = st.get("vtype")
                self.global_names.append(name)
                self.global_scope.vars[name] = vtype
            elif st.get("t") == "tuple_assign":
                for name in st.get("names") or []:
                    if name not in self.global_scope.vars:
                        self.global_names.append(name)
                        self.global_scope.vars[name] = None

    def _validate_type(self, t: Optional[str], line: int) -> None:
        if not t:
            return
        base = _type_base(t)
        if base == "array":
            inner = _type_elem(t)
            if inner is None:
                self.err(line, "array 类型需要 1 个元素类型（如 array<box>；暂不支持 array<array<...>>）")
                return
            self._validate_type(inner, line)
            return
        if base == "map":
            inner = t[t.index("<") + 1:-1] if "<" in t and t.endswith(">") else ""
            if "," not in inner:
                self.err(line, "map 类型需要 2 个类型参数（如 map<string, float>）")
                return
            for part in inner.split(","):
                self._validate_type(part.strip(), line)
            return
        if t in self.type_defs or base in _TYPE_NAMES:
            return
        if base in ("matrix", "linefill", "polyline", "chart.point"):
            self.err(line, "不支持的 Pine 类型：%s" % t)
            return
        self.err(line, "未知类型：%s" % t)

    # ---- static expression evaluation（用于常量元数据/历史下标）
    def _static_eval(self, node: Any) -> Tuple[bool, Any]:
        if not isinstance(node, dict):
            return False, None
        t = node.get("t")
        if t in ("num", "str", "bool"):
            return True, node.get("v")
        if t == "color":
            return True, _normalize_hex(node.get("v"))
        if t == "na":
            return True, None
        if t == "list":
            vals = []
            for it in node.get("items") or []:
                ok, v = self._static_eval(it)
                if not ok:
                    return False, None
                vals.append(v)
            return True, vals
        if t == "unary":
            ok, v = self._static_eval(node.get("e"))
            if ok and isinstance(v, (int, float)) and not isinstance(v, bool):
                return True, (v if node.get("op") == "+" else -v)
            return False, None
        if t == "bin":
            ok1, a = self._static_eval(node.get("l"))
            ok2, b = self._static_eval(node.get("r"))
            if not (ok1 and ok2):
                return False, None
            if node.get("op") == "+" and isinstance(a, str) and isinstance(b, str):
                return True, a + b
            if isinstance(a, bool) or isinstance(b, bool):
                return False, None
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                op = node.get("op")
                try:
                    if op == "+":
                        return True, a + b
                    if op == "-":
                        return True, a - b
                    if op == "*":
                        return True, a * b
                    if op == "/":
                        return (True, a / b) if b != 0 else (False, None)
                    if op == "%":
                        return (True, a % b) if b != 0 else (False, None)
                except Exception:
                    return False, None
            return False, None
        if t == "name":
            name = node.get("name")
            if name in self.consts:
                return True, self.consts[name]
            return False, None
        if t == "member":
            chain = _pure_chain(node)
            if chain:
                full = ".".join(chain)
                if full in _NAMED_COLORS:
                    return True, _NAMED_COLORS[full]
                if full in _NS_STATIC:
                    return True, _NS_STATIC[full]
            return False, None
        if t == "call":
            if "_const_value" in node:
                return True, node.get("_const_value")
            chain = _pure_chain(node.get("callee"))
            full = ".".join(chain) if chain else ""
            if full in ("color", "color.new", "color.rgb"):
                vals = []
                for a in node.get("args") or []:
                    ok, v = self._static_eval(a.get("expr"))
                    if not ok:
                        return False, None
                    vals.append(v)
                if full == "color":
                    if len(vals) == 1:
                        return True, (_normalize_hex(vals[0]) if isinstance(vals[0], str) else None)
                    return False, None
                if full == "color.new":
                    if not vals:
                        return False, None
                    transp = vals[1] if len(vals) > 1 else 0
                    return True, _make_color_new(vals[0], transp)
                if full == "color.rgb":
                    if len(vals) >= 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in vals[:3]):
                        transp = vals[3] if len(vals) > 3 else 0
                        try:
                            alpha = int(round(255.0 * (100.0 - max(0.0, min(100.0, float(transp)))) / 100.0))
                        except Exception:
                            alpha = 255
                        return True, _fmt_rgba(int(vals[0]), int(vals[1]), int(vals[2]), alpha)
                return False, None
            return False, None
        return False, None

    def _static_color(self, node: Any) -> Optional[str]:
        ok, v = self._static_eval(node)
        if ok and isinstance(v, str):
            return _normalize_hex(v)
        return None

    def _static_num(self, node: Any) -> Optional[float]:
        ok, v = self._static_eval(node)
        if ok and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
            return float(v)
        return None

    def _static_int(self, node: Any) -> Optional[int]:
        v = self._static_num(node)
        if v is None or not float(v).is_integer():
            return None
        return int(v)

    def _static_str(self, node: Any) -> Optional[str]:
        ok, v = self._static_eval(node)
        return v if ok and isinstance(v, str) else None

    # ---- namespace constants
    def _namespace_member(self, root: str, rest: List[str], line: int) -> Optional[str]:
        full = ".".join([root] + rest)
        unsupported = _stdlib.unsupported_error(full)
        if unsupported:
            self.err(line, unsupported)
            return None
        if root in ("request", "strategy", "library", "import", "export", "method"):
            if full in _BUILTIN_FUNCS:
                self.err(line, "函数 %s 需要作为调用使用（%s(...)）" % (full, full))
            elif root == "strategy" and len(rest) == 1 and rest[0] in _STRATEGY_STATE:
                return "float"
            elif root == "strategy" and len(rest) == 2 and rest[0] in ("opentrades", "closedtrades"):
                return "float"
            elif full in _NS_STATIC:
                return _NS_CONST_TYPES.get(full)
            else:
                self.err(line, "不支持的 Pine 成员：%s" % full)
            return None
        if full in _NAMED_COLORS:
            return "color"
        if full in _NS_STATIC:
            return _NS_CONST_TYPES.get(full)
        if root == "math" and len(rest) == 1 and rest[0] in ("pi", "e", "phi", "rphi"):
            return "float"
        if full in _BUILTIN_FUNCS:
            self.err(line, "函数 %s 需要作为调用使用（%s(...)）" % (full, full))
            return None
        if root == "barstate" and len(rest) == 1 and rest[0] in _BARSTATE_VALUES:
            return "bool"
        if root == "timeframe" and len(rest) == 1:
            if rest[0] in _TIMEFRAME_VALUES:
                return "string" if rest[0] == "period" else ("int" if rest[0] in ("multiplier",) else "bool")
        if root == "syminfo" and len(rest) == 1 and rest[0] in _SYMINFO_VALUES:
            return "float" if rest[0] in ("mintick", "pointvalue", "minmove") else "string"
        if root == "color" and len(rest) == 1 and rest[0] in _COLOR_NAMES:
            return "color"
        self.err(line, "不支持的常量或成员：%s" % full)
        return None

    def _member_on_type(self, objtype: Optional[str], name: str, line: int) -> Optional[str]:
        if not objtype:
            return None
        base = _type_base(objtype)
        if base == "array":
            self.err(line, "数组不支持字段访问 .%s（请使用方法，如 size()/get(i)）" % name)
            return None
        if objtype in self.type_defs:
            for f in self.type_defs[objtype]["fields"]:
                if f["name"] == name:
                    return f["type"]
            self.err(line, "类型 %s 没有字段 %s" % (objtype, name))
            return None
        if base in ("box", "label", "line", "table"):
            self.err(line, "对象成员 .%s 需要作为方法调用使用（如 .%s(...)）" % (name, name))
            return None
        if base in _TYPE_NAMES:
            self.err(line, "类型 %s 不支持成员访问 .%s" % (objtype, name))
            return None
        return None

    # ---- expression analysis
    def _expr(self, node: Any, scope: _TypeScope, depth: int) -> Optional[str]:
        if not isinstance(node, dict):
            return None
        self.nodes += 1
        if self.nodes > PINE_MAX_NODES:
            if not self._node_limit_reported:
                self._node_limit_reported = True
                self.err(0, "表达式节点过多（上限 %d）" % PINE_MAX_NODES)
            return None
        if depth > PINE_MAX_DEPTH:
            self.err(int(node.get("line") or 0), "表达式嵌套过深（上限 %d 层）" % PINE_MAX_DEPTH)
            return None
        t = node.get("t")
        line = int(node.get("line") or 0)
        if t == "num":
            return "int" if isinstance(node.get("v"), int) else "float"
        if t == "str":
            return "string"
        if t == "bool":
            return "bool"
        if t == "color":
            return "color"
        if t == "na":
            return None
        if t == "name":
            name = node.get("name") or ""
            typ = scope.lookup(name)
            if typ is not _MISSING:
                return typ  # type: ignore[return-value]
            if name in _BUILTIN_NAME_TYPES:
                return _BUILTIN_NAME_TYPES[name]
            if name in self.functions:
                self.err(line, "函数 %s 不能作为值使用（需要调用 %s(...)）" % (name, name))
                return None
            if name in ("request", "strategy", "library", "import", "export"):
                self.err(line, "不支持 %s.*（不支持的 Pine 特性）" % name)
                return None
            if name in _NAMESPACES:
                self.err(line, "命名空间 %s 不能单独作为值使用" % name)
                return None
            self.err(line, "未定义变量或名称：%s" % name)
            return None
        if t == "unary":
            et = self._expr(node.get("e"), scope, depth + 1)
            if et == "int":
                return "int"
            if et == "float":
                return "float"
            return None
        if t == "not":
            self._expr(node.get("e"), scope, depth + 1)
            return "bool"
        if t == "bin":
            lt = self._expr(node.get("l"), scope, depth + 1)
            rt = self._expr(node.get("r"), scope, depth + 1)
            op = node.get("op")
            if op == "+" and lt == "string" and rt == "string":
                return "string"
            if lt in ("int", "float") and rt in ("int", "float"):
                if op == "/" or lt == "float" or rt == "float":
                    return "float"
                return "int"
            return None
        if t == "cmp":
            self._expr(node.get("l"), scope, depth + 1)
            self._expr(node.get("r"), scope, depth + 1)
            return "bool"
        if t in ("and", "or"):
            self._expr(node.get("l"), scope, depth + 1)
            self._expr(node.get("r"), scope, depth + 1)
            return "bool"
        if t == "tern":
            self._expr(node.get("c"), scope, depth + 1)
            at = self._expr(node.get("a"), scope, depth + 1)
            bt = self._expr(node.get("b"), scope, depth + 1)
            return _merge_types(at, bt)
        if t == "list":
            for it in node.get("items") or []:
                self._expr(it, scope, depth + 1)
            return None
        if t == "hist":
            base = node.get("base")
            bt = self._expr(base, scope, depth + 1)
            if _type_base(bt) == "map":
                return bt
            if _type_base(bt) == "array":
                self._expr(node.get("idx"), scope, depth + 1)
                return _type_elem(bt)
            it = self._expr(node.get("idx"), scope, depth + 1)
            idx = node.get("idx")
            ok, val = self._static_eval(idx)
            if ok:
                if (isinstance(val, bool) or not isinstance(val, (int, float))
                        or (isinstance(val, float) and not float(val).is_integer())
                        or val < 0 or val > PINE_MAX_HISTORY):
                    self.err(line, "历史引用 [n] 的 n 必须为 0–%d 的整数" % PINE_MAX_HISTORY)
            elif it is not None and it not in ("int", "float"):
                self.err(line, "历史引用 [n] 的 n 必须为整数（当前类型 %s）" % it)
            if isinstance(base, dict) and base.get("t") != "name":
                self._watch(base)
            return bt
        if t == "member":
            chain = _pure_chain(node)
            if chain is not None:
                root = chain[0]
                if len(chain) == 1:
                    return self._expr(node.get("obj"), scope, depth + 1)
                if scope.lookup(root) is not _MISSING:
                    cur_t: Optional[str] = scope.lookup(root)  # type: ignore[assignment]
                    for part in chain[1:]:
                        cur_t = self._member_on_type(cur_t, part, line)
                        if cur_t is None:
                            return None
                    return cur_t
                if root in _NAMESPACES or root in _NAMESPACE_ROOTS_EXTRA:
                    return self._namespace_member(root, chain[1:], line)
                if root in self.type_defs or root in _TYPE_NAMES:
                    self.err(line, "类型 %s 的成员只能通过 .new(...) 构造使用" % root)
                    return None
                if root in _BUILTIN_NAME_TYPES:
                    self.err(line, "不支持的成员访问：%s（内置序列不支持属性/方法；仅支持 [n] 历史引用）" % ".".join(chain))
                    return None
                self.err(line, "未定义变量或名称：%s" % root)
                return None
            objt = self._expr(node.get("obj"), scope, depth + 1)
            return self._member_on_type(objt, node.get("name") or "", line)
        if t == "call":
            return self._call_expr(node, scope, depth)
        if t == "switch":
            if node.get("subject") is not None:
                self._expr(node.get("subject"), scope, depth + 1)
            result_t: Optional[str] = None
            for arm in node.get("arms") or []:
                if arm.get("pat") is not None:
                    self._expr(arm.get("pat"), scope, depth + 1)
                if arm.get("expr") is not None:
                    at = self._expr(arm.get("expr"), scope, depth + 1)
                    result_t = _merge_types(result_t, at)
                elif arm.get("stmts") is not None:
                    child = _TypeScope(scope)
                    self._stmts(arm.get("stmts") or [], child, depth + 1)
            return result_t
        return None

    # ---- calls
    def _call_expr(self, node: Dict[str, Any], scope: _TypeScope, depth: int) -> Optional[str]:
        callee = node.get("callee")
        args = node.get("args") or []
        line = int(node.get("line") or 0)
        chain = _pure_chain(callee)
        if chain:
            root = chain[0]
            full = ".".join(chain)
            if root in _NAMESPACES or root in _NAMESPACE_ROOTS_EXTRA:
                unsupported = _stdlib.unsupported_error(full)
                if unsupported:
                    self.err(line, unsupported)
                    return None
            if len(chain) == 1:
                if root in self.functions:
                    return self._call_user(node, root, args, scope, depth, line)
                if scope.lookup(root) is not _MISSING:
                    self.err(line, "变量 %s 不是函数，不能调用" % root)
                    return None
                if full in _BUILTIN_FUNCS:
                    return self._call_builtin(node, full, scope, depth, line)
                if root in self.type_defs or root in _TYPE_NAMES:
                    self.err(line, "类型 %s 不能直接调用（请使用 %s.new(...)）" % (root, root))
                    return None
                if root in ("request", "strategy", "library", "import", "export", "method"):
                    self.err(line, "不支持 %s.*（完整 Pine 引擎不支持外部请求/策略/库）" % root)
                    return None
                if root in _NAMESPACES or root in _NAMESPACE_ROOTS_EXTRA:
                    self.err(line, "不支持的函数或调用：%s" % full)
                    return None
                self.err(line, "不支持的函数或调用：%s（未定义）" % full)
                return None
            # 多段路径
            if scope.lookup(root) is not _MISSING:
                objt: Optional[str] = scope.lookup(root)  # type: ignore[assignment]
                for part in chain[1:-1]:
                    objt = self._member_on_type(objt, part, line)
                    if objt is None:
                        return None
                pos_types, named_types, _all = self._analyze_args(args, scope, depth)
                return self._method_result(objt, chain[-1], pos_types, line)
            if full in _BUILTIN_FUNCS:
                return self._call_builtin(node, full, scope, depth, line)
            if root in self.type_defs:
                if len(chain) == 2 and chain[1] == "new":
                    return self._call_constructor(node, root, args, scope, depth, line)
                self.err(line, "类型 %s 仅支持 .new(...) 构造" % root)
                return None
            if root in _TYPE_NAMES:
                self.err(line, "不支持的构造：%s" % full)
                return None
            if root in ("request", "strategy", "library", "import", "export", "method"):
                self.err(line, "不支持 %s.*（完整 Pine 引擎不支持外部请求/策略/库）" % root)
                return None
            if root in _NAMESPACES or root in _NAMESPACE_ROOTS_EXTRA:
                self.err(line, "不支持的函数或调用：%s" % full)
                return None
            if root in _BUILTIN_NAME_TYPES:
                self.err(line, "不支持的成员访问：%s（内置序列不支持属性/方法）" % full)
                return None
            self.err(line, "未定义变量或名称：%s（无法调用 %s）" % (root, full))
            return None
        # 非纯名称链（如 zones.pop().delete()）
        if isinstance(callee, dict) and callee.get("t") == "member":
            objt = self._expr(callee.get("obj"), scope, depth + 1)
            pos_types, _named, _all = self._analyze_args(args, scope, depth)
            return self._method_result(objt, callee.get("name") or "", pos_types, line)
        self._expr(callee, scope, depth + 1)
        self.err(line, "不支持的函数或调用（仅支持函数名/命名空间函数/对象方法）")
        return None

    def _analyze_args(self, args: Sequence[Dict[str, Any]], scope: _TypeScope,
                      depth: int) -> Tuple[List[Optional[str]], Dict[str, Optional[str]], List[Optional[str]]]:
        pos_types: List[Optional[str]] = []
        named_types: Dict[str, Optional[str]] = {}
        all_types: List[Optional[str]] = []
        for a in args:
            at = self._expr(a.get("expr"), scope, depth + 1)
            all_types.append(at)
            if a.get("name") is None:
                pos_types.append(at)
            else:
                named_types[a["name"]] = at
        return pos_types, named_types, all_types

    def _bind_args(self, args: Sequence[Dict[str, Any]], order: Sequence[str]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        pi = 0
        for a in args:
            if a.get("name") is None:
                if pi < len(order):
                    out[order[pi]] = a["expr"]
                pi += 1
            else:
                out[a["name"]] = a["expr"]
        return out

    def _call_user(self, node: Dict[str, Any], name: str, args: Sequence[Dict[str, Any]],
                   scope: _TypeScope, depth: int, line: int) -> Optional[str]:
        fn = self.functions[name]
        params = fn.get("params") or []
        param_names = [p["name"] for p in params]
        pos_nodes: List[Dict[str, Any]] = []
        named_nodes: Dict[str, Dict[str, Any]] = {}
        for a in args:
            if a.get("name") is None:
                pos_nodes.append(a["expr"])
            else:
                if a["name"] in named_nodes:
                    self.err(line, "函数 %s 的命名参数重复：%s" % (name, a["name"]))
                named_nodes[a["name"]] = a["expr"]
        if len(pos_nodes) > len(params):
            self.err(line, "函数 %s 参数过多（当前 %d 个，最多 %d 个）" % (name, len(pos_nodes), len(params)))
        for nm in named_nodes:
            if nm not in param_names:
                self.err(line, "函数 %s 没有参数 %s" % (name, nm))
        for i, p in enumerate(params):
            if i < len(pos_nodes):
                self._expr(pos_nodes[i], scope, depth + 1)
            elif p["name"] in named_nodes:
                self._expr(named_nodes[p["name"]], scope, depth + 1)
            elif p["default"] is not None:
                pass
            else:
                self.err(line, "函数 %s 缺少参数 %s" % (name, p["name"]))
        for e in pos_nodes[len(params):]:
            self._expr(e, scope, depth + 1)
        for nm, e in named_nodes.items():
            if nm not in param_names:
                self._expr(e, scope, depth + 1)
        return None

    def _call_builtin(self, node: Dict[str, Any], full: str, scope: _TypeScope, depth: int,
                      line: int) -> Optional[str]:
        args = node.get("args") or []
        if full == "fill":
            return None  # no-op（兼容 fill(plot1, plot2, ...) 这类旧写法，不校验参数）
        unsupported = _stdlib.unsupported_error(full)
        if unsupported:
            self.err(line, unsupported)
            return None
        min_a, max_a = _BUILTIN_ARITY.get(full, (0, 999))
        if not (min_a <= len(args) <= max_a):
            self.err(line, "%s 参数个数非法（当前 %d 个，需要 %d–%d 个）" % (full, len(args), min_a, max_a))
        pos_types: List[Optional[str]] = []
        named_types: Dict[str, Optional[str]] = {}
        for a in args:
            at = self._expr(a["expr"], scope, depth + 1)
            if a.get("name") is None:
                pos_types.append(at)
            else:
                named_types[a["name"]] = at
        if full.startswith("ta."):
            for a in args:
                e = a["expr"]
                if isinstance(e, dict) and e.get("t") not in _SIMPLE_NODES:
                    self._watch(e)
        if full.startswith(("request.", "strategy.")) and full != "strategy":
            self._watch(node)
        # ---- declarations / outputs
        if full.startswith("input."):
            self._analyze_input(node, full, line)
            return None
        if full == "plot":
            self._analyze_plot(node, line)
            return None
        if full == "plotshape":
            self._analyze_plotshape(node, line)
            return None
        if full == "bgcolor":
            node["bgcolor_index"] = len(self.bgcolors)
            self.bgcolors.append({"line": line})
            self.drawing_kinds.add("bgcolor")
            return None
        if full == "indicator":
            self._analyze_indicator(node, line)
            return None
        if full == "strategy":
            self._analyze_strategy(node, line)
            return None
        if full.startswith("strategy."):
            self.strategy_calls += 1
            fn = full.split(".")[1]
            if fn in ("entry", "close", "exit", "cancel", "cancel_all", "close_all", "order", "order_cancel"):
                return None
            return "float"
        if full.startswith("request."):
            self.request_calls += 1
            return "float"
        if full in ("alertcondition", "alert", "plotchar", "plotarrow"):
            return None
        if full in _DRAW_KINDS:
            kind = _DRAW_KINDS[full]
            self.drawing_kinds.add(kind)
            node["drawing_kind"] = kind
            return {"label.new": "label", "box.new": "box", "line.new": "line",
                    "table.new": "table"}.get(full)
        # ---- arrays / casts / misc
        if full == "array.new":
            targs = node.get("type_args") or []
            if len(targs) > 1:
                self.err(line, "array.new 仅支持 1 个元素类型参数（如 array.new<box>()）")
            if targs:
                self._validate_type(targs[0], line)
                return "array<" + targs[0] + ">"
            return "array"
        if full.startswith("array.new_"):
            elem = full.split("new_", 1)[1]
            return "array<" + elem + ">"
        if full == "array.from":
            et = pos_types[0] if pos_types else (next(iter(named_types.values())) if named_types else None)
            return ("array<" + et + ">") if et else "array"
        if full.startswith("array."):
            fn = full.split(".", 1)[1]
            if fn == "range":
                return "array<int>"
            if pos_types and pos_types[0] is not None and _type_base(pos_types[0]) != "array":
                self.err(line, "%s 的第一个参数必须为数组（当前类型 %s）" % (full, pos_types[0]))
            if fn == "size":
                return "int"
            if fn in ("get", "last", "first", "pop", "shift"):
                return _type_elem(pos_types[0]) if pos_types else None
            if fn == "contains":
                return "bool"
            if fn == "indexof":
                return "int"
            if fn == "join":
                return "string"
            if fn == "copy":
                return pos_types[0] if pos_types else None
            if fn == "slice":
                return pos_types[0] if pos_types else None
            if fn in ("avg", "sum", "min", "max", "median", "variance", "stdev",
                      "percentile_linear_interpolation", "percentile_nearest_rank", "mode"):
                return "float"
            return None
        if full == "map.new":
            targs = node.get("type_args") or []
            if len(targs) != 2:
                self.err(line, "map.new 需要 2 个类型参数（如 map.new<string, float>()）")
                return "map"
            for t in targs:
                self._validate_type(t, line)
            return "map<" + targs[0] + "," + targs[1] + ">"
        if full == "map.from":
            return "map"
        if full.startswith("map."):
            fn = full.split(".", 1)[1]
            if fn == "size":
                return "int"
            if fn == "contains":
                return "bool"
            if fn in ("keys", "values"):
                return "array"
            if fn == "get" and pos_types and "," in str(pos_types[0]):
                return str(pos_types[0]).split("<", 1)[1].split(",", 1)[1].rstrip(">")
            if fn == "copy" and pos_types:
                return pos_types[0]
            return None
        if full in ("color.new", "color.rgb", "color.from_gradient"):
            return "color"
        if full == "timeframe.in_seconds":
            return "int"
        if full == "timeframe.change":
            return "bool"
        if full in ("int", "float", "bool", "string", "color"):
            return full
        if full == "nz":
            return pos_types[0] if pos_types else named_types.get("source")
        if full == "na":
            return "bool"
        if full == "fixnan":
            return pos_types[0] if pos_types else None
        if full.startswith("ta."):
            fn = full[3:]
            if fn in ("supertrend", "macd", "bb"):
                return "tuple"
            if fn in ("crossover", "crossunder", "cross"):
                return "bool"
            if fn in ("barssince", "highestbars", "lowestbars"):
                return "int"
            if fn == "valuewhen":
                return pos_types[1] if len(pos_types) > 1 else None
            return "float"
        if full in ("str.tostring", "str.format", "str.lower", "str.upper", "str.replace",
                    "str.replace_all", "str.trim", "str.substring", "str.substr", "str.format_time"):
            return "string"
        if full == "str.split":
            return "array<string>"
        if full == "str.repeat":
            return "string"
        if full == "str.tonumber":
            return "float"
        if full in ("str.contains", "str.startswith", "str.endswith"):
            return "bool"
        if full == "str.length":
            return "int"
        if full.startswith("math."):
            return "float"
        return None

    def _call_constructor(self, node: Dict[str, Any], name: str, args: Sequence[Dict[str, Any]],
                          scope: _TypeScope, depth: int, line: int) -> Optional[str]:
        tdef = self.type_defs[name]
        fields = tdef["fields"]
        names = {f["name"] for f in fields}
        seen_named: set = set()
        for i, a in enumerate(args):
            self._expr(a["expr"], scope, depth + 1)
            if a.get("name") is not None:
                if a["name"] not in names:
                    self.err(line, "类型 %s 没有字段 %s" % (name, a["name"]))
                elif a["name"] in seen_named:
                    self.err(line, "类型 %s 的构造参数重复：%s" % (name, a["name"]))
                seen_named.add(a["name"])
            elif i >= len(fields):
                self.err(line, "类型 %s 构造参数过多（最多 %d 个）" % (name, len(fields)))
        return name

    def _method_result(self, objtype: Optional[str], method: str, pos_types: List[Optional[str]],
                       line: int) -> Optional[str]:
        if not objtype:
            return None
        base = _type_base(objtype)
        if base == "map":
            if method not in _MAP_METHODS:
                self.err(line, "map 类型没有方法 %s（支持：%s）" % (method, ", ".join(sorted(_MAP_METHODS))))
                return None
            if method == "size":
                return "int"
            if method == "contains":
                return "bool"
            if method in ("keys", "values"):
                return "array"
            if method == "get":
                return objtype.split("<", 1)[1].split(",", 1)[1].rstrip(">") if "," in objtype else None
            if method == "copy":
                return objtype
            return None
        if base == "array":
            if method not in _ARRAY_METHODS:
                self.err(line, "array 类型没有方法 %s（支持：%s）" % (method, ", ".join(sorted(_ARRAY_METHODS))))
                return None
            if method == "size":
                return "int"
            if method in ("get", "last", "first", "pop", "shift"):
                return _type_elem(objtype)
            if method == "contains":
                return "bool"
            if method == "indexof":
                return "int"
            if method == "join":
                return "string"
            if method == "copy":
                return objtype
            return None
        if base in _DRAW_METHODS:
            if method not in _DRAW_METHODS[base]:
                self.err(line, "类型 %s 没有方法 %s" % (base, method))
                return None
            return _DRAW_GETTER_TYPES.get(base, {}).get(method)
        if objtype in self.type_defs:
            self.err(line, "自定义类型 %s 不支持方法调用（仅支持字段访问）" % objtype)
            return None
        if base in _TYPE_NAMES:
            self.err(line, "类型 %s 不支持方法 %s" % (objtype, method))
            return None
        return None

    # ---- 元数据收集：input / plot / plotshape / indicator / strategy
    def _analyze_strategy(self, node: Dict[str, Any], line: int) -> None:
        if self.strategy_meta:
            self.err(line, "只允许一个 strategy(...) 声明")
            return
        if self.indicator_calls:
            self.err(line, "不支持 indicator(...) 与 strategy(...) 同时声明")
        m = self._bind_args(node.get("args") or [], _STRATEGY_POSITIONAL)
        title_node = m.get("title")
        title = self._static_str(title_node) if title_node is not None else None
        if not title:
            self.err(line, "strategy 缺少字符串常量标题")
        shorttitle = self._static_str(m["shorttitle"]) if m.get("shorttitle") is not None else None
        overlay = self._static_eval(m.get("overlay")) if m.get("overlay") is not None else (True, True)
        if not overlay[0] or not isinstance(overlay[1], bool):
            self.err(line, "strategy overlay 必须为 true/false 常量")
        meta: Dict[str, Any] = {
            "title": title, "shorttitle": shorttitle,
            "overlay": bool(overlay[1]) if overlay[0] else True, "line": line,
            "pyramiding": 0, "default_qty_type": "fixed", "default_qty": 1.0,
            "initial_capital": 100000.0, "slippage": 0.0,
            "commission_type": "percent", "commission_value": 0.0,
            "process_orders_on_close": False, "calc_on_order_fills": False,
            "calc_on_every_tick": False, "use_bar_magnifier": False,
            "backtest_fill_limits_assumption": 0, "close_entries_rule": "FIFO",
            "margin_long": 100.0, "margin_short": 100.0, "max_drawdown": None,
        }
        for key in ("pyramiding", "backtest_fill_limits_assumption"):
            if m.get(key) is not None:
                value = self._static_int(m[key])
                if value is None or value < 0:
                    self.err(line, "strategy 的 %s 必须为非负整数常量" % key)
                else:
                    meta[key] = value
        for key in ("default_qty", "initial_capital", "slippage", "commission_value", "margin_long", "margin_short"):
            if m.get(key) is None:
                continue
            value = self._static_num(m[key])
            if value is None or value < 0:
                self.err(line, "strategy 的 %s 必须为非负数字常量" % key)
            elif key in ("initial_capital", "default_qty", "margin_long", "margin_short") and value == 0:
                self.err(line, "strategy 的 %s 必须大于 0" % key)
            else:
                meta[key] = value
        for key in ("process_orders_on_close", "calc_on_order_fills", "calc_on_every_tick", "use_bar_magnifier"):
            if m.get(key) is not None:
                ok, value = self._static_eval(m[key])
                if not ok or not isinstance(value, bool):
                    self.err(line, "strategy 的 %s 必须为 true/false 常量" % key)
                else:
                    meta[key] = value
        for key in ("default_qty_type", "commission_type"):
            if m.get(key) is not None:
                ok, value = self._static_eval(m[key])
                if not ok or not isinstance(value, str):
                    self.err(line, "strategy 的 %s 必须为策略常量" % key)
                else:
                    meta[key] = value.rsplit(".", 1)[-1]
        if meta["commission_type"] not in ("percent", "cash_per_contract", "cash_per_order"):
            self.err(line, "不支持的 strategy.commission_type：%s" % meta["commission_type"])
        if meta["default_qty_type"] not in ("fixed", "percent_of_equity"):
            self.err(line, "不支持的 strategy.default_qty_type：%s" % meta["default_qty_type"])
        if m.get("close_entries_rule") is not None:
            ok, value = self._static_eval(m["close_entries_rule"])
            if ok and isinstance(value, str):
                meta["close_entries_rule"] = value.rsplit(".", 1)[-1].upper()
                if meta["close_entries_rule"] not in ("FIFO", "LIFO"):
                    self.err(line, "strategy close_entries_rule 仅支持 FIFO/LIFO")
        if m.get("max_drawdown") is not None:
            value = self._static_num(m["max_drawdown"])
            if value is None or value < 0:
                self.err(line, "strategy 的 max_drawdown 必须为非负数字常量")
            else:
                meta["max_drawdown"] = value
        self.strategy_meta = meta

    def _analyze_input(self, node: Dict[str, Any], full: str, line: int) -> None:
        typ = full.split(".", 1)[1]
        value_kind = {"timeframe": "string", "symbol": "string", "text_area": "string",
                      "price": "float"}.get(typ, typ)
        args = node.get("args") or []
        m = self._bind_args(args, _INPUT_POSITIONAL.get(typ, []))
        idx = len(self.inputs)
        title = ""
        tnode = m.get("title")
        if tnode is not None:
            tv = self._static_str(tnode)
            if tv is None:
                self.err(line, "input 的标题必须为字符串常量")
            else:
                title = tv.strip()
        if not title:
            title = "参数%d" % (idx + 1)
        default: Any = None
        const_ok = False
        dnode = m.get("defval")
        if typ == "source":
            if dnode is None:
                self.err(line, "input.source 需要默认 series（如 close）")
            else:
                dv = dnode.get("name") if dnode.get("t") == "name" else None
                if isinstance(dv, str) and dv in _BUILTIN_NAME_TYPES:
                    default = dv
                else:
                    self.err(line, "input.source 的默认值必须为内置 series（如 close/hl2）")
        elif dnode is None:
            self.err(line, "%s 需要默认值" % full)
        else:
            ok, val = self._static_eval(dnode)
            if not ok or (val is None and typ != "color"):
                self.err(line, "%s 的默认值必须为常量" % full)
            elif value_kind == "bool":
                if not isinstance(val, bool):
                    self.err(line, "input.bool 的默认值必须为 true/false")
                else:
                    default = val
                    const_ok = True
            elif typ == "int":
                if isinstance(val, bool) or not isinstance(val, int):
                    self.err(line, "input.int 的默认值必须为整数常量")
                else:
                    default = int(val)
                    const_ok = True
            elif value_kind == "float":
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    self.err(line, "input.float 的默认值必须为有限数字常量")
                else:
                    default = float(val)
                    const_ok = True
            elif value_kind == "string":
                if not isinstance(val, str):
                    self.err(line, "input.string 的默认值必须为字符串常量")
                else:
                    default = val
                    const_ok = True
            elif value_kind == "color":
                if val is None:
                    default = None
                    const_ok = True
                elif isinstance(val, str) and _normalize_hex(val) is not None:
                    default = _normalize_hex(val)
                    const_ok = True
                else:
                    self.err(line, "input.color 的默认值必须为颜色常量（如 #RRGGBB）")
        meta: Dict[str, Any] = {"name": "input%d" % (idx + 1), "title": title, "type": typ,
                                "default": default}
        for key, argname in (("min", "minval"), ("max", "maxval"), ("step", "step")):
            nd = m.get(argname)
            if nd is None:
                continue
            nv = self._static_num(nd)
            if nv is None:
                self.err(line, "%s 的 %s 必须为有限数字常量" % (full, key))
                continue
            if value_kind == "int":
                if not float(nv).is_integer():
                    self.err(line, "input.int 的 %s 必须为整数" % key)
                    continue
                nv = int(nv)
            meta[key] = nv
        # v5.2：保留输入分组/工具提示等元数据（设置窗口按组展示，与 TradingView 设置页一致）
        for key, argname in (("group", "group"), ("tooltip", "tooltip"), ("inline", "inline")):
            nd = m.get(argname)
            if nd is None:
                continue
            sv = self._static_str(nd)
            if sv is not None and sv.strip():
                meta[key] = sv.strip() if key != "tooltip" else sv
        if "min" in meta and "max" in meta and meta["min"] > meta["max"]:
            self.err(line, "%s 的 minval 不能大于 maxval" % full)
        options: Optional[List[Any]] = None
        onode = m.get("options")
        if onode is not None and value_kind == "string":
            ok, ov = self._static_eval(onode)
            if not ok or not isinstance(ov, list) or not all(isinstance(x, str) for x in ov):
                self.err(line, "input.string 的 options 必须为字符串常量列表")
            else:
                options = list(ov)
                meta["options"] = options
                if default is not None and options and default not in options:
                    self.err(line, "input.string 的默认值必须在 options 中")
        node["input_index"] = idx
        if typ != "source" and const_ok:
            node["_const_value"] = default
        self.inputs.append(meta)

    def _analyze_plot(self, node: Dict[str, Any], line: int) -> None:
        idx = len(self.plots)
        m = self._bind_args(node.get("args") or [], _PLOT_POSITIONAL)
        if m.get("series") is None:
            self.err(line, "plot 缺少 series 参数")
        title: Optional[str] = None
        tnode = m.get("title")
        if tnode is not None:
            tv = self._static_str(tnode)
            if tv is None:
                self.err(line, "plot 的 title 必须为字符串常量")
            else:
                title = tv.strip()
                if not title:
                    self.err(line, "plot title 不能为空")
        if title is None:
            title = "plot%d" % (idx + 1)
        if any(p["title"] == title for p in self.plots):
            self.err(line, "plot title 重复：%r（每个 plot 的 title 必须唯一）" % (title,))
        color: Optional[str] = None
        cnode = m.get("color")
        if cnode is not None:
            ok, cv = self._static_eval(cnode)
            if ok:
                if cv is None:
                    color = None
                elif isinstance(cv, str) and _normalize_hex(cv) is not None:
                    color = _normalize_hex(cv)
                else:
                    self.err(line, "plot 的 color 仅支持 color.* 常量或 #RGB/#RRGGBB/#RRGGBBAA 颜色")
        lw = m.get("linewidth")
        if lw is not None:
            lwv = self._static_num(lw)
            if lwv is not None and lwv <= 0:
                self.err(line, "plot 的 linewidth 必须为正数字常量")
        node["plot_index"] = idx
        self.plots.append({"index": idx, "title": title, "color": color, "line": line})

    def _analyze_plotshape(self, node: Dict[str, Any], line: int) -> None:
        idx = len(self.plotshapes)
        self.drawing_kinds.add("plotshape")
        m = self._bind_args(node.get("args") or [], _PLOTSHAPE_POSITIONAL)
        if m.get("series") is None:
            self.err(line, "plotshape 缺少 series 参数")
        title: Optional[str] = None
        tnode = m.get("title")
        if tnode is not None:
            tv = self._static_str(tnode)
            if tv is None:
                self.err(line, "plotshape 的 title 必须为字符串常量")
            elif tv.strip():
                title = tv.strip()
        if title is None:
            title = "plotshape%d" % (idx + 1)
        style = self._static_str(m.get("style")) if m.get("style") is not None else None
        location = self._static_str(m.get("location")) if m.get("location") is not None else None
        size = self._static_str(m.get("size")) if m.get("size") is not None else None
        offset = self._static_int(m.get("offset")) if m.get("offset") is not None else 0
        color: Optional[str] = None
        cnode = m.get("color")
        if cnode is not None:
            ok, cv = self._static_eval(cnode)
            if ok and cv is not None:
                if isinstance(cv, str) and _normalize_hex(cv) is not None:
                    color = _normalize_hex(cv)
                else:
                    self.err(line, "plotshape 的 color 仅支持颜色常量或颜色表达式")
        node["plotshape_index"] = idx
        self.plotshapes.append({
            "index": idx, "title": title, "style": style or "xcross",
            "location": location or "abovebar", "color": color,
            "offset": offset if offset is not None else 0, "size": size or "normal", "line": line,
        })

    def _analyze_indicator(self, node: Dict[str, Any], line: int) -> None:
        self.indicator_calls += 1
        if self.indicator_calls > 1:
            self.err(line, "只允许一个 indicator(...) 声明")
            return
        m = self._bind_args(node.get("args") or [], _INDICATOR_POSITIONAL)
        title_node = m.get("title")
        title: Optional[str] = None
        if title_node is None:
            self.err(line, "indicator 缺少标题")
        else:
            tv = self._static_str(title_node)
            if tv is None:
                self.err(line, "indicator 的标题必须为字符串常量")
            else:
                title = tv.strip()
                if not title:
                    self.err(line, "indicator 标题不能为空")
        shorttitle: Optional[str] = None
        snode = m.get("shorttitle")
        if snode is not None:
            sv = self._static_str(snode)
            if sv is None:
                self.err(line, "indicator shorttitle 必须为字符串常量")
            else:
                shorttitle = sv
        overlay = True
        onode = m.get("overlay")
        if onode is not None:
            ok, ov = self._static_eval(onode)
            if not ok or not isinstance(ov, bool):
                self.err(line, "indicator overlay 必须为 true/false 常量")
            else:
                overlay = bool(ov)
        meta: Dict[str, Any] = {"title": title, "shorttitle": shorttitle, "overlay": overlay,
                                "line": line}
        for key in ("max_labels_count", "max_lines_count", "max_boxes_count", "max_bars_back"):
            nd = m.get(key)
            if nd is None:
                continue
            nv = self._static_int(nd)
            if nv is None or nv < 0:
                self.err(line, "indicator 的 %s 必须为非负整数常量" % key)
            else:
                meta[key] = nv
        self.indicator_meta = meta

    # ---- statements
    def _stmts(self, stmts: Sequence[Dict[str, Any]], scope: _TypeScope, depth: int) -> None:
        for st in stmts:
            self._stmt(st, scope, depth)

    def _stmt(self, st: Dict[str, Any], scope: _TypeScope, depth: int) -> None:
        self.stmt_count += 1
        if self.stmt_count > PINE_MAX_STATEMENTS and not self._stmt_limit_reported:
            self._stmt_limit_reported = True
            self.err(0, "语句过多（%d 条，最多 %d 条）" % (self.stmt_count, PINE_MAX_STATEMENTS))
        t = st.get("t")
        line = int(st.get("line") or 0)
        if depth > PINE_MAX_DEPTH:
            self.err(line, "语句嵌套过深（上限 %d 层）" % PINE_MAX_DEPTH)
            return
        if t == "assign":
            expr = st.get("expr")
            et = self._expr(expr, scope, depth + 1) if expr is not None else None
            if st.get("decl"):
                self.var_sites += 1
                if self.var_sites > PINE_MAX_VARS and not self._var_limit_reported:
                    self._var_limit_reported = True
                    self.err(0, "变量过多（%d 个，最多 %d 个）" % (self.var_sites, PINE_MAX_VARS))
                vtype = st.get("vtype")
                if vtype:
                    self._validate_type(vtype, line)
                dt = vtype or et
                tgt = st.get("target") or {}
                if tgt.get("t") == "name":
                    scope.declare(tgt["name"], dt)
                    if scope is self.global_scope and not st.get("var") and expr is not None:
                        ok, val = self._static_eval(expr)
                        if ok and isinstance(val, (int, float, bool, str)) and not isinstance(val, bool):
                            self.consts[tgt["name"]] = val
                        elif ok and isinstance(val, bool):
                            self.consts[tgt["name"]] = val
                return
            tgt = st.get("target") or {}
            if tgt.get("t") == "name":
                name = tgt.get("name")
                if scope.lookup(name) is _MISSING and name not in self.functions:
                    self.err(line, "未定义变量：%s（请先用 = 声明，再用 := 赋值）" % name)
            elif tgt.get("t") == "member":
                self._expr(tgt, scope, depth + 1)
            elif tgt.get("t") == "hist":
                self._expr(tgt, scope, depth + 1)
            return
        if t == "tuple_assign":
            names = st.get("names") or []
            et = self._expr(st.get("expr"), scope, depth + 1)
            item_types: List[Optional[str]] = []
            ex = st.get("expr") or {}
            if ex.get("t") == "list":
                for it in ex.get("items") or []:
                    item_types.append(self._expr(it, scope, depth + 1))
            for i, name in enumerate(names):
                self.var_sites += 1
                scope.declare(name, item_types[i] if i < len(item_types) else None)
            return
        if t == "expr":
            self._expr(st.get("expr"), scope, depth + 1)
            return
        if t == "if":
            self._expr(st.get("cond"), scope, depth + 1)
            self._stmts(st.get("then") or [], _TypeScope(scope), depth + 1)
            self._stmts(st.get("else") or [], _TypeScope(scope), depth + 1)
            return
        if t == "for":
            self.loop_depth += 1
            try:
                child = _TypeScope(scope)
                if st.get("iter") is not None:
                    it = self._expr(st.get("iter"), scope, depth + 1)
                    child.declare(st.get("var"), _type_elem(it) if it else None)
                else:
                    self._expr(st.get("start"), scope, depth + 1)
                    self._expr(st.get("end"), scope, depth + 1)
                    if st.get("step") is not None:
                        self._expr(st.get("step"), scope, depth + 1)
                    child.declare(st.get("var"), "int")
                self._stmts(st.get("body") or [], child, depth + 1)
            finally:
                self.loop_depth -= 1
            return
        if t == "while":
            self._expr(st.get("cond"), scope, depth + 1)
            self.loop_depth += 1
            try:
                self._stmts(st.get("body") or [], _TypeScope(scope), depth + 1)
            finally:
                self.loop_depth -= 1
            return
        if t == "func":
            self._analyze_function(st, depth)
            return
        if t == "type":
            tdef = self.type_defs.get(st.get("name"))
            if tdef is not None:
                for f in tdef["fields"]:
                    self._validate_type(f["type"], f.get("line") or line)
                    if f["default"] is not None:
                        self._expr(f["default"], self.global_scope, depth + 1)
            return
        if t in ("break", "continue"):
            if self.loop_depth <= 0:
                self.err(line, "%s 只能出现在循环体内" % t)
            return
        if t == "return":
            if self.function_depth <= 0:
                self.err(line, "return 只能出现在用户函数体内")
            else:
                self._expr(st.get("expr"), scope, depth + 1)
            return

    def _analyze_function(self, fn: Dict[str, Any], depth: int) -> None:
        line = int(fn.get("line") or 0)
        params = fn.get("params") or []
        fscope = _TypeScope(self.global_scope)
        for p in params:
            if p.get("type"):
                self._validate_type(p["type"], line)
            fscope.declare(p["name"], p.get("type"))
        for p in params:
            if p.get("default") is not None:
                self._expr(p["default"], fscope, depth + 1)
        saved_loop = self.loop_depth
        self.loop_depth = 0
        self.function_depth += 1
        try:
            if fn.get("expr_body") is not None:
                self._expr(fn.get("expr_body"), fscope, depth + 1)
            else:
                self._stmts(fn.get("body") or [], fscope, depth + 1)
        finally:
            self.loop_depth = saved_loop
            self.function_depth -= 1

    def run(self) -> List[str]:
        try:
            self._stmts(self.stmts, self.global_scope, 0)
        except RecursionError:
            self.err(0, "表达式/语句嵌套过深")
        if len(self.plots) > PINE_MAX_PLOTS:
            self.err(0, "plot 数量过多（%d 个，最多 %d 个）" % (len(self.plots), PINE_MAX_PLOTS))
        if self.var_sites > PINE_MAX_VARS and not self._var_limit_reported:
            self.err(0, "变量过多（%d 个，最多 %d 个）" % (self.var_sites, PINE_MAX_VARS))
        if self.stmt_count > PINE_MAX_STATEMENTS and not self._stmt_limit_reported:
            self.err(0, "语句过多（%d 条，最多 %d 条）" % (self.stmt_count, PINE_MAX_STATEMENTS))
        if self.nodes > PINE_MAX_NODES and not self._node_limit_reported:
            self.err(0, "表达式节点过多（%d 个，最多 %d 个）" % (self.nodes, PINE_MAX_NODES))
        if self.strategy_calls and not self.strategy_meta:
            self.err(0, "使用 strategy.* 前必须声明 strategy(...)")
        if self.strategy_meta and self.indicator_calls:
            self.err(0, "不支持 indicator(...) 与 strategy(...) 同时声明")
        if len(self.inputs) > PINE_MAX_INPUTS:
            self.err(0, "input 数量过多（%d 个，最多 %d 个）" % (len(self.inputs), PINE_MAX_INPUTS))
        if not self.errors and not self.plots and not self.drawing_kinds and not self.strategy_meta:
            self.err(0, "至少需要 1 个 plot(...) 输出或绘图输出（label/box/line/table/plotshape/bgcolor）")
        return self.errors


_NAMESPACE_ROOTS_EXTRA = {"barstate", "timeframe", "syminfo", "math", "format", "xloc", "extend",
                          "scale", "display", "alert"}
