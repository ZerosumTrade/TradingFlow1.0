"""完整 Pine Script v6 解释器（v5.2）：UDT / 数组 / 用户函数 / 循环 / switch / 绘图对象。

与旧 ``pine_engine`` 子集引擎并列的独立引擎，由 ``pine_engine.validate_pine`` /
``normalize_pine_indicator`` / ``evaluate_pine_artifacts`` 在 :func:`is_extended_script`
为真时分派过来。不修改旧引擎。所有执行均为本模块内的安全解释执行：无 eval/exec、
无文件/网络访问、无任意属性访问；仅白名单内置函数 + 脚本自身声明的 UDT / 函数。

公开 API
========
* :func:`is_extended_script` — 是否使用了旧子集之外的完整 Pine 特性（分派开关）。
* :func:`prepare_full` — 解析 + 校验 + 静态元数据（缓存）。
* :func:`validate_full` — ``(ok, errors)``；错误为中文、尽量带行号。
* :func:`normalize_full` — 归一化 spec（与旧 normalize 字段约定一致 + 绘图标记）；
  额外输出 ``has_drawings: bool`` 与 ``drawing_kinds: list[str]``（复数，按固定顺序
  ``labels/boxes/lines/tables/bgcolor/plotshapes`` 过滤；SMC 为全部六项）。
* :func:`evaluate_full` — 逐 bar 解释执行，返回::

      {
        "series": {plot_title: [float|None, ...]},
        "drawings": {
          "labels": [{x,y,text,color,textcolor,style,size,tooltip}, ...],
          "boxes": [{x1,y1,x2,y2,bgcolor,border_color,border_width,text,
                     text_color,text_size,text_halign}, ...],
          "lines": [{x1,y1,x2,y2,color,style,width}, ...],
          "tables": [{position,columns,rows,bgcolor,border_color,border_width,
                      frame_color,frame_width,cells,merges}, ...],
          "bgcolor": [color|None, ...],                 # 长度 == len(bars)
          "plotshapes": [{title,series,style,location,color,offset,size}, ...],
        },
        "meta": {"plots": [...], "bars": n, "drawing_counts": {...}, ...},
      }

颜色一律大写 ``#RRGGBB`` / ``#RRGGBBAA``；na / 全透明 → ``None``。x 为 Pine
``bar_index``（0 基），y 为价格。绘图对象只输出结束时仍存活（未 delete）的对象，
按创建顺序；表对象按创建顺序。

字符串常量（风格/位置/对齐/形状/大小）在本引擎内部统一为短名，和
``tradingflow/native/pine_drawings.py`` 的渲染约定一致：
label.style_label_down → "label_down"；line.style_dashed → "dashed"；
position.top_left → "top_left"；text.align_right → "right"；shape.triangleup →
"triangleup"；location.abovebar → "abovebar"；size.tiny → "tiny"。

语义覆盖
========
* 声明：``[var] [type] name = expr``、``name := expr``、对象字段/数组元素修改；
  ``type Name`` UDT（字段默认值）与 ``Name.new(...)``（位置/命名参数）。
* 用户函数：``f(type arg, ...) =>`` 缩进函数体，返回值为最后一个表达式语句的值；
  可读全局、改全局数组/对象；递归深度受限。函数可被提前引用（hoisted）。
* 控制流：``if / else if / else``、``for i = a to b [by s]``（含降序）、
  ``for x in array``、``while``（迭代数 + 时间预算双重保护）、``break/continue``、
  ``switch`` 表达式（带 subject / 无 subject，支持 ``=>`` 后表达式或缩进块）。
* 数组：``array.new<T>()`` / ``array.from(...)`` 与全部常用方法（size/get/push/pop/
  unshift/shift/remove/clear/insert/set/last/first/contains/indexof/copy/join/reverse），
  也支持命名空间风格 ``array.size(arr)`` 等。
* 历史：内置 series ``open/high/low/close/volume/hl2/hlc3/ohlc4/time/bar_index`` 的
  ``[n]``（n 可为循环变量等动态整数）；顶层变量与全局 var 的 ``[n]``；被 watch 的
  表达式 ``[n]``（如 ``ta.sma(close, 5)[1]``）。块内局部变量不保留逐 bar 历史。
* 内置：``ta.atr/pivothigh/pivotlow/crossover/crossunder/cross`` 以及旧子集常用
  ``ta.sma/ema/rma/wma/highest/lowest/highestbars/lowestbars/stdev/change/roc/rsi/cum/tr/
  barssince/valuewhen``；``math.*``（含 avg）；``nz/na/int/float/bool/string/color``；
  ``str.tostring``（含 ``format.mintick``）；``timeframe.in_seconds/change`` 与
  ``timeframe.isintraday``；``barstate.*``；``syminfo.mintick``；颜色（8 位 hex、
  ``color.new``）；``input.int/float/bool/string/color/source``。
* 绘图：``label.new`` / ``box.new`` / ``line.new`` / ``table.new/cell/merge_cells`` /
  ``plotshape`` / ``bgcolor`` / ``plot`` / ``alertcondition``（no-op）及 SMC 用到的
  全部 getter/setter/delete。``plot`` 最多 6 个且标题唯一；允许 0 个 plot 的纯绘图脚本。

已知偏差 / 不支持
=================
* V5.5 新增：``map<K,V>``、元组/函数 ``return``、``ta.supertrend/macd/bb``、
  离线 ``request.security``（多 symbol/TF/lookahead/gaps）与单标的 ``strategy()`` 撮合。
  仍不支持：``import/export/library/method``、``matrix``、``linefill/polyline``、
  ``plotcandle/plotbar``、外部基本面 request 与低周期数组上下文 → 校验期报中文 unsupported。
* ``ta.pivothigh/pivotlow`` 采用严格局部极值（左右都严格小于/大于候选值）；TradingView
  对相等极值的细节可能略有差异。
* ``switch`` 作为语句支持表达式 arm 与缩进块 arm；不支持同行 ``=> x := ...`` 赋值 arm。
* 仅顶层（非函数）调用 ``plot/plotshape/bgcolor/input.*`` 符合正常 Pine 约定。
* ``max_labels_count`` 等仅解析并存入元信息，不做 Pine 式“超出自动删最旧”行为；
  仅保留宽松安全上限（5000/类）。
* 多个 ``bgcolor`` 调用合并为一条逐 bar 数组：后调用的非 na 颜色覆盖前者（单个数组
  无法表达多层叠加）。
* 块内声明的非 var 局部变量不保留跨 bar 历史（``x[n]`` → na）；``var`` 局部可。
* 时间相关：按 bar 时间戳 UTC 判断日/周/月边界；无时间戳时按 5 分钟 bar 推断。
"""

from __future__ import annotations

import math
import re
import time
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import pine_stdlib as _stdlib

# ===========================================================================
# 兼容回导：词法 / 语法 / 类型分析（原 85..2968 行）→ pine_parser
# 所有名字（含私有名）原样回导，保持 ``pf._xxx`` 等外部访问不变。
# ===========================================================================
from .pine_parser import (
    Any, COLOR_MAP, Dict, Iterable, List, Optional, PALETTE, PINE_MAX_BARS, PINE_MAX_DEPTH,
    PINE_MAX_HISTORY, PINE_MAX_INPUTS, PINE_MAX_LINES, PINE_MAX_NAME_LEN, PINE_MAX_NODES,
    PINE_MAX_PLOTS, PINE_MAX_STATEMENTS, PINE_MAX_VARS, PINE_TIME_BUDGET_SEC, PINE_VERSION, Sequence,
    Tuple, _ALERT_POSITIONAL, _ALERT_VALUES, _ARRAY_METHODS, _BARSTATE_VALUES, _BGCOLOR_POSITIONAL,
    _BOX_METHODS, _BUILTIN_ARITY, _BUILTIN_FUNCS, _BUILTIN_NAME_TYPES, _BreakSignal, _COLOR_NAMES,
    _CONT_END_NAMES, _CONT_END_OPS, _CONT_START_NAMES, _CONT_START_OPS, _ContinueSignal,
    _DISPLAY_VALUES, _DRAWING_KIND_ORDER, _DRAWING_KIND_PLURAL, _DRAW_GETTER_TYPES, _DRAW_KINDS,
    _DRAW_METHODS, _DRAW_POSITIONAL, _EXTEND_VALUES, _ExprParser, _FORMAT_VALUES, _FullAnalyzer,
    _FullSyntaxError, _HEX_RE, _INDICATOR_POSITIONAL, _INPUT_POSITIONAL, _LABEL_METHODS,
    _LABEL_STYLE_VALUES, _LINE_METHODS, _LINE_STYLE_VALUES, _LOCATION_VALUES, _MAP_METHODS,
    _MATH_CONST_VALUES, _MAX_CALL_DEPTH, _MAX_DRAWINGS_PER_KIND, _MAX_LOOP_ITERS, _MAX_STEPS, _MISSING,
    _MULTI_OPS, _NAMED_COLORS, _NAMESPACES, _NAMESPACE_ROOTS_EXTRA, _NAME_RE, _NS_CONST_TYPES,
    _NS_STATIC, _NUM_RE, _PLOTSHAPE_POSITIONAL, _PLOT_POSITIONAL, _POSITION_VALUES, _Parser,
    _REQUEST_CONSTANTS, _ReturnSignal, _RuntimeError, _SCALE_VALUES, _SHAPE_VALUES, _SIMPLE_NODES,
    _SINGLE_OPS, _SIZE_VALUES, _STRATEGY_CONSTANTS, _STRATEGY_FUNC_NAMES, _STRATEGY_POSITIONAL,
    _STRATEGY_STATE, _SYMINFO_VALUES, _TEXT_ALIGN_VALUES, _TIMEFRAME_VALUES, _TYPE_NAMES, _TypeScope,
    _XLOC_VALUES, _build_logical_lines, _depth_delta, _derive_id, _find_top_kw, _find_top_op, _fmt_rgba,
    _lex_physical, _make_color_new, _merge_types, _mk_name, _normalize_hex, _parse_rgba, _pure_chain,
    _read_type_spec, _split_top_commas, _stdlib, _type_base, _type_elem, datetime, hashlib, lru_cache,
    math, re, time,
)

# ===========================================================================
# 兼容回导：求值运行时 / TA / 绘图对象（原 2974..6043 行）→ pine_runtime
# ===========================================================================
from .pine_runtime import (
    _Array, _BUILTIN_NAMES_FOR_TF, _Box, _DEFAULT_LABEL_COLOR, _DrawingBase, _FullRuntime, _Label,
    _Line, _Map, _Scope, _Table, _UDT, _Var, _as_color, _as_text, _as_truthy, _as_x, _as_y,
    _chart_tf_seconds, _infer_mintick, _int_cast, _num, _num_or_int, _plot_num, _round_half_away,
    _ta_alma, _ta_atr, _ta_barssince, _ta_bb, _ta_cci, _ta_change, _ta_cmo, _ta_cum, _ta_ema,
    _ta_highest, _ta_highestbars, _ta_lowest, _ta_lowestbars, _ta_macd, _ta_mfi, _ta_mom, _ta_nvi_pvi,
    _ta_pivot, _ta_rma, _ta_roc, _ta_rsi, _ta_sma, _ta_stdev, _ta_supertrend, _ta_swma, _ta_tr,
    _ta_valuewhen, _ta_volume_cum, _ta_vwma, _ta_wma, _ta_wpr, _tf_period_info, _valid_num,
)

# ===========================================================================
# bars 归一化 / 元数据 / 公开 API
# ===========================================================================
def _normalize_bars(bars: Any) -> Tuple[Optional[Dict[str, List[Optional[float]]]], int, Optional[float]]:
    """把 bars 归一化为 OHLCV+time 数组（与旧 ``_bars_arrays_for_pine`` 兼容，并保留 time/mintick）。"""
    if bars is None or isinstance(bars, (str, bytes, bytearray)):
        return None, 0, None

    def num(v: Any) -> Optional[float]:
        if isinstance(v, bool) or v is None:
            return None
        if isinstance(v, (int, float)):
            r = float(v)
        elif isinstance(v, str):
            try:
                r = float(v.strip())
            except Exception:
                return None
        else:
            return None
        return r if math.isfinite(r) else None

    rows: List[Tuple[Any, Any, Any, Any, Any]] = []
    times_raw: List[Any] = []
    mintick_override: Optional[float] = None
    if isinstance(bars, dict):
        close_col = bars.get("close")
        if not isinstance(close_col, (list, tuple)):
            return None, 0, None
        n = len(close_col)
        for j in range(n):
            def col(name: str) -> Any:
                arr = bars.get(name)
                return arr[j] if isinstance(arr, (list, tuple)) and j < len(arr) else None
            rows.append((col("open"), col("high"), col("low"), col("close"), col("volume")))
            t = col("time")
            if t is None:
                t = col("ts") if col("ts") is not None else col("timestamp")
            times_raw.append(t)
            mt = col("mintick")
            if mt is None:
                mt = col("tick")
            if mintick_override is None and _valid_num(mt) and float(mt) > 0:
                mintick_override = float(mt)
    else:
        try:
            seq = list(bars)
        except Exception:
            return None, 0, None
        n = len(seq)
        for item in seq:
            if isinstance(item, dict):
                rows.append((item.get("open"), item.get("high"), item.get("low"), item.get("close"), item.get("volume")))
                t = item.get("time", item.get("ts", item.get("timestamp")))
                times_raw.append(t)
                mt = item.get("mintick", item.get("tick"))
                if mintick_override is None and _valid_num(mt) and float(mt) > 0:
                    mintick_override = float(mt)
            elif isinstance(item, (list, tuple)):
                vals = list(item)
                if len(vals) >= 5:
                    rows.append((vals[0], vals[1], vals[2], vals[3], vals[4]))
                    times_raw.append(vals[5] if len(vals) >= 6 else None)
                elif len(vals) == 4:
                    rows.append((vals[0], vals[1], vals[2], vals[3], 0.0))
                    times_raw.append(None)
                else:
                    rows.append((None, None, None, None, None))
                    times_raw.append(None)
            else:
                rows.append((None, None, None, None, None))
                times_raw.append(None)
    out: Dict[str, List[Optional[float]]] = {"open": [], "high": [], "low": [], "close": [], "volume": []}
    for o, h, l, c, v in rows:
        oo, hh, ll, cc, vv = num(o), num(h), num(l), num(c), num(v)
        if oo is None:
            oo = cc
        if hh is None:
            hh = max([x for x in (oo, ll, cc) if x is not None], default=None)
        if ll is None:
            ll = min([x for x in (oo, hh, cc) if x is not None], default=None)
        if vv is None:
            vv = 0.0
        out["open"].append(oo)
        out["high"].append(hh)
        out["low"].append(ll)
        out["close"].append(cc)
        out["volume"].append(vv)
    hl2: List[Optional[float]] = []
    hlc3: List[Optional[float]] = []
    ohlc4: List[Optional[float]] = []
    for j in range(n):
        o, h, l, c = out["open"][j], out["high"][j], out["low"][j], out["close"][j]
        hl2.append((h + l) / 2.0 if h is not None and l is not None else None)
        hlc3.append((h + l + c) / 3.0 if None not in (h, l, c) else None)
        ohlc4.append((o + h + l + c) / 4.0 if None not in (o, h, l, c) else None)
    out["hl2"], out["hlc3"], out["ohlc4"] = hl2, hlc3, ohlc4
    # 时间戳：ms；缺失时按 5 分钟合成（便于 timeframe.* 至少可用）
    tvals: List[Optional[float]] = []
    for t in times_raw:
        tv = num(t)
        if tv is not None:
            if tv > 1e17:
                tv = tv / 1e6
            elif tv > 1e14:
                tv = tv / 1e3
            elif tv < 1e11:
                tv = tv * 1000.0
        tvals.append(tv)
    valid_n = sum(1 for x in tvals if x is not None)
    if valid_n == 0:
        out["time"] = [float(i) * 300000.0 for i in range(n)]
    else:
        last_pos: Optional[float] = None
        filled: List[Optional[float]] = []
        for i, tv in enumerate(tvals):
            if tv is None:
                filled.append((last_pos + 300000.0) if last_pos is not None else None)
            else:
                filled.append(tv)
                last_pos = tv
        # 前导缺失用后续值回推
        first_pos = next((x for x in filled if x is not None), 0.0)
        for i in range(len(filled)):
            if filled[i] is None:
                filled[i] = first_pos - 300000.0 * (i + 1)
        out["time"] = filled
    return out, n, mintick_override


# ===========================================================================
# 元数据 / 公开 API
# ===========================================================================
def _full_code_of(spec_or_code: Any) -> str:
    if isinstance(spec_or_code, str):
        return spec_or_code
    if isinstance(spec_or_code, dict):
        code = spec_or_code.get("pine_code")
        return code if isinstance(code, str) else ""
    return ""


@lru_cache(maxsize=64)
def _prepare_full_cached(code: str) -> Tuple[Optional[Dict[str, Any]], Tuple[str, ...]]:
    errors: List[str] = []
    if not isinstance(code, str) or not code.strip():
        return None, ("Pine 代码不能为空",)
    ver = re.search(r"//@version=(\d+)", code)
    if ver and ver.group(1) != PINE_VERSION:
        errors.append("第 %d 行: 仅支持 Pine Script v6（当前 //@version=%s）"
                      % (code[: ver.start()].count("\n") + 1, ver.group(1)))
    try:
        lines = _build_logical_lines(code)
    except _FullSyntaxError as exc:
        return None, tuple(errors + [str(exc)])
    except RecursionError:
        return None, tuple(errors + ["Pine 代码嵌套过深"])
    if len(lines) > PINE_MAX_LINES:
        return None, tuple(errors + ["Pine 代码行数过多（%d 行，上限 %d）" % (len(lines), PINE_MAX_LINES)])
    try:
        parser = _Parser(lines)
        stmts = parser.parse_program()
    except _FullSyntaxError as exc:
        return None, tuple(errors + [str(exc)])
    except RecursionError:
        return None, tuple(errors + ["Pine 代码嵌套过深"])
    except Exception as exc:  # 防御
        return None, tuple(errors + ["Pine 代码解析失败：%s" % type(exc).__name__])
    try:
        analyzer = _FullAnalyzer(stmts, parser.functions, parser.type_defs, code)
        aerrs = analyzer.run()
    except RecursionError:
        aerrs = ["表达式/语句嵌套过深"]
        analyzer = None  # type: ignore[assignment]
    except Exception as exc:
        aerrs = ["Pine 代码校验失败：%s" % type(exc).__name__]
        analyzer = None  # type: ignore[assignment]
    errors.extend(aerrs)
    if errors or analyzer is None:
        return None, tuple(errors[:40])
    kinds = [_DRAWING_KIND_PLURAL[s] for s in ("label", "box", "line", "table", "bgcolor", "plotshape")
             if s in analyzer.drawing_kinds]
    indicator = dict(analyzer.indicator_meta)
    plots = list(analyzer.plots)
    inputs = list(analyzer.inputs)
    prepared: Dict[str, Any] = {
        "code": code,
        "stmts": stmts,
        "functions": parser.functions,
        "types": parser.type_defs,
        "global_names": list(analyzer.global_names),
        "plots": plots,
        "inputs": inputs,
        "indicator": indicator,
        "meta": {"title": indicator.get("title"), "shorttitle": indicator.get("shorttitle"),
                 "overlay": indicator.get("overlay", True)},
        "plotshapes": list(analyzer.plotshapes),
        "bgcolors": list(analyzer.bgcolors),
        "drawing_kinds": kinds,
        "has_drawings": bool(kinds),
        "watch_nodes": list(analyzer.watch_nodes),
        "strategy": dict(analyzer.strategy_meta) if analyzer.strategy_meta else None,
        "request_calls": int(analyzer.request_calls),
    }
    # 兼容旧消费者字段
    prepared["plots_meta"] = plots
    prepared["input_specs"] = inputs
    return prepared, ()


def prepare_full(code: str) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """解析 + 校验 + 元数据收集；返回 (prepared|None, errors)。缓存最近 64 段代码。"""
    if not isinstance(code, str):
        return None, ["Pine 代码必须为字符串"]
    try:
        prepared, errors = _prepare_full_cached(code)
        return prepared, list(errors)
    except Exception as exc:
        return None, ["Pine 代码校验失败：%s" % type(exc).__name__]


def validate_full(code_or_spec: Any) -> Tuple[bool, List[str]]:
    """校验完整 Pine 脚本或 spec；返回 (ok, errors)（中文、带行号）。"""
    try:
        code = _full_code_of(code_or_spec)
        if not isinstance(code, str) or not code.strip():
            return False, ["缺少 pine_code（Pine 代码不能为空）"]
        prepared, errors = prepare_full(code)
        if errors or prepared is None:
            return False, errors or ["Pine 代码校验失败"]
        if isinstance(code_or_spec, dict):
            meta = prepared.get("indicator") or {}
            title = meta.get("title")
            spec_name = code_or_spec.get("name")
            name = spec_name.strip() if isinstance(spec_name, str) and spec_name.strip() else title
            if not name:
                return False, ["缺少指标名称（indicator 标题或 spec.name）"]
            if len(name) > PINE_MAX_NAME_LEN:
                return False, ["指标 name 过长（上限 %d 字符）" % PINE_MAX_NAME_LEN]
        return True, []
    except Exception as exc:
        return False, ["Pine 代码校验失败：%s" % type(exc).__name__]


_VALID_INPUT_TYPES = ("int", "float", "bool", "string", "color", "source", "timeframe", "price", "symbol", "text_area")


def normalize_full(spec: Any) -> Dict[str, Any]:
    """合法完整 Pine spec → 归一化 spec（字段约定同旧 normalize + has_drawings/drawing_kinds）。"""
    if isinstance(spec, str):
        spec = {"pine_code": spec}
    if not isinstance(spec, dict):
        raise ValueError("Pine 指标 spec 必须为对象")
    code = _full_code_of(spec)
    ok, errors = validate_full(spec)
    if not ok:
        raise ValueError("非法 Pine 指标: " + "; ".join(errors))
    prepared, _ = prepare_full(code)
    if prepared is None:
        raise ValueError("非法 Pine 指标: 无法解析")
    meta = prepared.get("indicator") or {}
    title = meta.get("title")
    raw_name = spec.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else (title or "")
    if not name:
        raise ValueError("非法 Pine 指标: 缺少名称")
    name = name[:PINE_MAX_NAME_LEN]
    overlay = meta.get("overlay", True)
    raw_kind = spec.get("kind")
    if raw_kind in ("overlay", "oscillator"):
        kind = raw_kind
    elif raw_kind in (None, ""):
        kind = "overlay" if overlay is not False else "oscillator"
    else:
        raise ValueError("非法 Pine 指标: kind 必须为 overlay 或 oscillator")
    desc = spec.get("description")
    if desc is not None and not isinstance(desc, str):
        raise ValueError("非法 Pine 指标: description 必须为字符串")
    desc_text = desc.strip()[:500] if isinstance(desc, str) else ""
    raw_id = spec.get("id")
    if raw_id not in (None, ""):
        if not isinstance(raw_id, str) or not re.match(r"^[a-z][a-z0-9_]{2,31}$", raw_id.strip()):
            raise ValueError("非法 Pine 指标: id 非法")
        ident = raw_id.strip()
    else:
        ident = _derive_id(name)
    formulas = []
    for i, plot in enumerate(prepared["plots"]):
        formulas.append({
            "name": plot["title"],
            "expr": "pine",
            "color": plot.get("color") or PALETTE[i % len(PALETTE)],
        })
    inputs: List[Dict[str, Any]] = []
    for item in prepared["inputs"]:
        inp = {"name": item["name"], "title": item["title"], "type": item["type"],
               "default": item["default"]}
        for key in ("min", "max", "step", "options", "group", "tooltip"):
            if key in item:
                inp[key] = item[key]
        inputs.append(inp)
    # 调用方（如社区条目）可提供更友好的输入元数据；数量一致且结构合法时采用（同旧逻辑，扩展 string/color）
    raw_inputs = spec.get("inputs")
    if isinstance(raw_inputs, list) and raw_inputs and len(raw_inputs) == len(inputs):
        preserved: List[Dict[str, Any]] = []
        ok_inputs = True
        for idx, it in enumerate(raw_inputs):
            if not isinstance(it, dict):
                ok_inputs = False
                break
            nm = it.get("name")
            ititle = it.get("title")
            typ = it.get("type")
            if (not isinstance(nm, str) or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", nm)
                    or not isinstance(ititle, str) or typ not in _VALID_INPUT_TYPES):
                ok_inputs = False
                break
            base = dict(inputs[idx])
            base["name"] = nm
            base["title"] = ititle.strip() or base["title"]
            base["type"] = typ
            for key in ("default", "min", "max", "step"):
                if key in it and (it[key] is None or isinstance(it[key], (int, float, bool, str))):
                    base[key] = it[key]
            if isinstance(it.get("options"), list):
                base["options"] = list(it["options"])
            for key in ("group", "tooltip"):
                if isinstance(it.get(key), str) and it[key].strip():
                    base[key] = it[key]
            preserved.append(base)
        if ok_inputs and len(preserved) == len(inputs):
            inputs = preserved
    enabled = spec.get("enabled", True)
    source = spec.get("source")
    if not isinstance(source, str) or not source.strip():
        source = "user"
    created = spec.get("created_at_ms")
    if isinstance(created, bool) or not isinstance(created, int) or created < 0:
        created = int(time.time() * 1000)
    out: Dict[str, Any] = {
        "id": ident,
        "name": name,
        "description": desc_text,
        "kind": kind,
        "engine": "pine",
        "pine_code": code.strip(),
        "formulas": formulas,
        "inputs": inputs,
        "enabled": bool(enabled) if isinstance(enabled, bool) else True,
        "source": source.strip(),
        "created_at_ms": int(created),
        "has_drawings": bool(prepared.get("has_drawings")),
        "drawing_kinds": list(prepared.get("drawing_kinds") or []),
    }
    if prepared.get("strategy") is not None:
        out["script_type"] = "strategy"
        out["strategy"] = dict(prepared["strategy"])
    cid = spec.get("community_id")
    if isinstance(cid, str) and cid.strip():
        out["community_id"] = cid.strip()
    # v5.2：SMC/Pine 设置窗口的输入覆盖（按 prepared inputs 顺序）与应用级 K 线实体染色开关。
    # 只保留类型合法的覆盖；None 表示沿用默认值。配置文件里保留，引擎评估时作为 input_values 传入。
    raw_iv = spec.get("input_values")
    if isinstance(raw_iv, (list, tuple)) and len(raw_iv) == len(inputs):
        vals: List[Any] = []
        for idx, v in enumerate(raw_iv):
            typ = inputs[idx].get("type")
            if v is None:
                vals.append(None)
            elif typ == "bool":
                vals.append(v if isinstance(v, bool) else None)
            elif typ == "int":
                vals.append(int(v) if isinstance(v, int) and not isinstance(v, bool) else None)
            elif typ == "float":
                vals.append(float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) else None)
            elif typ == "color":
                vals.append(v if isinstance(v, str) and _normalize_hex(v) is not None else None)
            elif typ in ("string", "source"):
                vals.append(v if isinstance(v, str) else None)
            else:
                vals.append(None)
        out["input_values"] = vals
    cc = spec.get("color_candles")
    if isinstance(cc, bool):
        out["color_candles"] = cc
    return out


DEBUG = False


def evaluate_full(spec_or_code: Any, bars: Any, input_values: Optional[Sequence[Any]] = None,
                  *, strict: bool = False) -> Dict[str, Any]:
    """执行完整 Pine 脚本并返回 series + drawings + meta；**绝不抛异常**（失败/空数据返回 {}）。"""
    try:
        code = _full_code_of(spec_or_code)
        prepared, errors = prepare_full(code)
        if prepared is None or errors:
            if strict:
                raise ValueError("; ".join(errors) or "Pine 代码校验失败")
            return {}
        arrays, n, mintick_override = _normalize_bars(bars)
        if arrays is None or n == 0:
            return {}
        if n > PINE_MAX_BARS:
            return {}
        override = None
        if isinstance(spec_or_code, dict):
            mt = spec_or_code.get("mintick")
            if _valid_num(mt) and float(mt) > 0:
                override = float(mt)
        if override is None:
            override = mintick_override
        runtime = _FullRuntime(prepared, arrays, n, input_values, override, spec=spec_or_code)
        return runtime.run()
    except Exception:
        if DEBUG:
            raise
        if strict:
            raise
        return {}


def evaluate_strategy(spec_or_code: Any, bars: Any, input_values: Optional[Sequence[Any]] = None,
                      *, mintick: Optional[float] = None) -> Dict[str, Any]:
    """严格策略评估入口；错误抛出，不伪装成空指标。"""
    from .pine_strategy import evaluate_strategy as _evaluate
    return _evaluate(spec_or_code, bars, input_values, mintick=mintick)


def compatibility_report() -> str:
    """返回 V5.5 标准库覆盖清单 Markdown。"""
    return _stdlib.render_compatibility_markdown()


# ===========================================================================
# 分派判定：是否使用了旧子集之外的完整 Pine 特性
# ===========================================================================
def _strip_comments_and_strings(code: str) -> str:
    out: List[str] = []
    i = 0
    n = len(code)
    while i < n:
        c = code[i]
        if c == "/" and i + 1 < n and code[i + 1] == "/":
            j = code.find("\n", i)
            if j < 0:
                break
            i = j
            continue
        if c in ('"', "'"):
            q = c
            i += 1
            while i < n and code[i] != q:
                if code[i] == "\\":
                    i += 2
                else:
                    i += 1
            i += 1
            out.append(" ")
            continue
        out.append(c)
        i += 1
    return "".join(out)


_OLD_TA_NAMES = ("sma", "ema", "rma", "wma", "highest", "lowest", "highestbars", "lowestbars",
                 "stdev", "change", "roc", "rsi", "cum", "atr", "tr", "supertrend", "crossover",
                 "crossunder", "cross", "barssince", "valuewhen")
_OLD_MATH_NAMES = ("abs", "max", "min", "sqrt", "pow", "round", "floor", "ceil", "log", "log10", "sign")
_EXT_TA_RE = re.compile(r"\bta\.(?!(?:" + "|".join(_OLD_TA_NAMES) + r")\b)[A-Za-z_]\w*")
_EXT_MATH_RE = re.compile(r"\bmath\.(?!(?:" + "|".join(_OLD_MATH_NAMES) + r")\b)[A-Za-z_]\w*")
_EXT_INPUT_RE = re.compile(r"\binput\.(?!int\b|float\b|bool\b|source\b)[A-Za-z_]\w*")
_EXT_NAMESPACE_RE = re.compile(r"\b(?:array|label|box|line|table|timeframe|barstate|syminfo|str|request)\s*\.")
_EXT_CAST_RE = re.compile(r"(?<![.\w])(?:int|float|bool|string|color)\s*\(")
_EXT_FORBIDDEN_RE = re.compile(r"\b(?:import|export|library|strategy|method)\b")


def is_extended_script(code: str) -> bool:
    """是否使用旧子集之外的完整 Pine 特性（供 dispatch 用）。对 SMC 返回 True，对 SuperTrend 等旧脚本 False。"""
    if not isinstance(code, str) or not code.strip():
        return False
    try:
        text = _strip_comments_and_strings(code)
        if re.search(r"(?m)^[ \t]*type\s+[A-Za-z_]\w*\s*$", text):
            return True
        if re.search(r"\b(?:for|while|switch|break|continue|varip)\b", text):
            return True
        if "=>" in text:
            return True
        if re.search(r"(?<!color)\.new\s*(?:<[^>\n]*>)?\s*\(", text):
            return True
        if _EXT_NAMESPACE_RE.search(text):
            return True
        if _EXT_INPUT_RE.search(text):
            return True
        if _EXT_TA_RE.search(text):
            return True
        if _EXT_MATH_RE.search(text):
            return True
        if _EXT_CAST_RE.search(text):
            return True
        if re.search(r"\b(?:array|matrix|map)\s*<", text):
            return True
        if _EXT_FORBIDDEN_RE.search(text):
            return True
        if re.search(r"\bformat\.", text):
            return True
        return False
    except Exception:
        return True


__all__ = [
    "is_extended_script", "prepare_full", "validate_full", "normalize_full", "evaluate_full",
    "evaluate_strategy", "compatibility_report",
]
