"""Pine Script v6 解释器（v5.2：兼容旧子集 + 完整扩展分派；安全、无 eval、逐 bar 解释执行）。

用途：运行自定义 Pine 指标（含 SuperTrend/ATR、Ichimoku、ADX、Keltner 等常见指标）与社区指标库；
与 ``custom_formula`` 的 JSON 公式引擎并列。v5.2 起：

* **扩展脚本**（``type`` UDT、数组、用户函数 ``=>``、``for/while/switch``、``label/box/line/table`` 绘图对象、
  ``ta.pivothigh/pivotlow``、``input.string/color`` 等）由 :mod:`tradingflow.indicators.pine_full` 解释执行；
  :func:`validate_pine` / :func:`normalize_pine_indicator` / :func:`evaluate_pine_indicator` 自动分派；
  :func:`evaluate_pine_artifacts` 额外返回 labels/boxes/lines/tables/bgcolor/plotshapes 绘图输出（原生 K 线渲染）。
* **旧子集**（下面的清单）继续由本模块的轻量运行时执行，既有脚本/社区指标/逐值测试语义不变。
* V5.5：支持基础 ``strategy()`` 离线撮合、``request.security`` 本地多标的/多周期与 ``map``；
  仍**不是 100% Pine 编译器**：``import/export/library``、``method``、``matrix``、文件/网络等不支持；
  扩展脚本受 15 秒运行预算、bars ≤ 20000、绘图/结构宽松上限约束。
  不执行任何 Python/外部代码。

旧子集兼容路径（下述清单照旧可用；扩展特性见 ``pine_full`` 与 docs/CUSTOM_INDICATORS_GUIDE.md）
================================================================================================

支持子集（guide 可照抄）
========================
* 版本/声明：``//@version=6``（缺省按 6；出现其它版本报错）；``indicator("名称", overlay=true/false, shorttitle="…")``；
  ``//`` 行注释。
* 输入：``input.int(def, "标题", minval=, maxval=, step=)``、``input.float(...)``、``input.bool(...)``、
  ``input.source(close, "标题")``；第 1 个参数为默认值；社区指标按输入声明顺序用 args 覆盖。
* 变量：``x = expr``（普通变量每 bar 重算）、``var x = expr`` / ``var float x = na``（仅首 bar 初始化，
  后续保留上一 bar 终值；历史数组仍逐 bar 记录）、``x := expr`` 重赋值；支持 ``float/int/bool`` 类型前缀。
* 元组解构（v5.1）：``[st, dir] = ta.supertrend(factor, atrPeriod)``（顶层或块内；恰好 2 个变量、
  右侧必须为 ``ta.supertrend(...)``）；解构后的 ``st``/``dir`` 是普通变量，可用于表达式、三元、plot、
  历史 ``st[1]`` 等。
* 历史引用：``close[1]``、``upperBand[1]``、任意表达式/调用后 ``[n]``（n 为非负整数；n=0 当前值；
  数据不足或越界 → ``na``/None）。
* 条件：``if cond`` + 缩进块；``else if`` / ``else``；三元 ``cond ? a : b``（可跨行）；``and / or / not``；
  比较 ``> >= < <= == !=``（任一操作数为 na → 比较为 false）。
* 运算：``+ - * / %``、一元 ``+ -``、括号、数字常量；除零/非有限 → na；na 参与算术 → na。
* 内置 series：``open high low close volume hl2 hlc3 ohlc4``。
* ``ta.*``：``sma(source,len)``、``ema(source,len)``（SMA seed）、``rma(source,len)``（Wilder）、
  ``wma(source,len)``、``atr(len)``（Wilder，首值在 index len-1）、``rsi(source,len)``（Wilder，首值在 index len）、
  ``highest(source,len)``、``lowest(source,len)``、``highestbars(source,len)`` / ``lowestbars(source,len)``
  （返回负偏移：0=当前 bar，-1=前一根，-(len-1)=窗口最旧）、``stdev(source,len,biased=true)``、
  ``change(source,len=1)``、``roc(source,len=1)``、``crossover(a,b)``、``crossunder(a,b)``、``cross(a,b)``、
  ``barssince(cond)``、``valuewhen(cond,source,occurrence=0)``、``cum(source)``、``tr()``、
  ``supertrend(factor, atrPeriod)``（v5.1：返回 ``(supertrend, direction)``；ATR Wilder×factor，首值在
  index atrPeriod-1；``direction`` 按 Pine 官方 **-1=上升趋势 / +1=下降趋势**；ATR 未就绪前 supertrend
  与 direction 均为 na；supertrend 输出与显式 ATR bands SuperTrend 逐值一致；需用 ``[st, dir] = ...`` 接收）。
* ``math.*``：``abs max min sqrt pow round floor ceil log log10 sign``；``nz(x,fallback=0)``、``na(x)``、``na`` 常量。
* 输出：``plot(series, title="…", color=…, linewidth=…)``（1–6 个；title 1–16 字且唯一；缺省 ``plot1``…；
  color 支持 ``color.green/red/orange/blue/purple/gray/yellow/white/black`` 与 ``#RRGGBB/#RGB``）。
* no-op（接受但不绘制）：``plotshape``、``plotchar``、``alertcondition``、``fill``、``bgcolor``。
* 颜色/样式常量：``color.*``（见上）、``plot.style_line`` 等。

旧子集路径不支持（这些脚本改由 ``pine_full`` 执行，不再报“子集”错）：自定义函数（``=>``）、``for/while``、
``switch``、对象/数组/map、``label/box/line/table`` 绘图对象、``plotshape/bgcolor`` 绘制、元组解构等。
V5.5 起 ``strategy()`` 与 ``request.security`` 由完整引擎/独立策略撮合器支持；仍不支持
``library``、``import/export``、``method``、``matrix`` 与外部网络/文件。完整边界见
``reports/v5.5/pine-compatibility.md``。v5.2 起代码字符数不限；另设运行时间预算（默认 15 秒）与 bars 上限（20000）。

``ta.supertrend`` 与显式 bands 的对照（测试逐 bar 验证）：``supertrend`` 序列与本文 SuperTrend 参考实现
及社区 ``supertrend_atr`` 输出逐值一致；``direction = -1`` 对应 ``trend=1``（上升），``direction = +1``
对应 ``trend=-1``（下降）；warmup（index < atrPeriod-1）时 supertrend=na、direction=na（社区显式
``supertrend_direction`` 的 trend 在 warmup 为 -1，仅此处不同）。

SuperTrend 语义（参考实现，warmup）
==================================
ATR 未就绪（index < atrLen-1）时：upperBand/lowerBand 保持 na，trend 保持 -1，SuperTrend=na。
ATR 首次就绪的 bar（同时 upperBand[1] 为 na）以 basicUpper/basicLower 初始化两条 band；之后逐 bar：
``upperBand := basicUpper < upperBand[1] or close[1] > upperBand[1] ? basicUpper : upperBand[1]``；
``lowerBand := basicLower > lowerBand[1] or close[1] < lowerBand[1] ? basicLower : lowerBand[1]``；
``trend := close > upperBand ? 1 : close < lowerBand ? -1 : trend``；
``supertrend = trend == 1 ? lowerBand : upperBand``。
``var`` 变量在当前 bar 尚未赋值时读取其上一 bar 终值；历史 ``[1]`` 不足 → na；``na`` 比较为 false。

接口
====
``PINE_VERSION="6"``；``PINE_MAX_CODE_LEN=0``（**v5.2：0 = 不限制代码字符数**）；``PINE_MAX_PLOTS=6``。
``validate_pine(code_or_spec) -> (ok, errors)``；``normalize_pine_indicator(spec) -> dict``；
``evaluate_pine_indicator(spec, bars, input_values=None) -> Dict[str, List[Optional[float]]]``；
``prepare_pine(code) -> (prepared|None, errors)``（内部/缓存）；``pine_code_of(spec_or_code) -> str``。
``normalize_pine_indicator`` 输出可直接作为自定义指标 spec：含 ``id/name/description/kind/engine="pine"/
pine_code/formulas([{name: plot_title, expr:"pine", color}])/inputs/enabled/source/created_at_ms``。
词法/语法解析与静态分析位于 :mod:`tradingflow.indicators.pine_engine_parser`；
本模块保留运行时、TA 与公开入口，并完整回导被移动的名字。
"""

from __future__ import annotations

import ast
import hashlib
import math
import re
import time
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .pine_engine_parser import (
    PINE_VERSION, PINE_MAX_CODE_LEN, PINE_MAX_PLOTS, PINE_MAX_PLOT_TITLE_LEN, PINE_MAX_NAME_LEN,
    PINE_MAX_INPUTS, PINE_MAX_VARS, PINE_MAX_NODES, PINE_MAX_STATEMENTS, PINE_MAX_DEPTH,
    PINE_MAX_BARS, PINE_MAX_HISTORY, PINE_TIME_BUDGET_SEC, PINE_MAX_LINES,
    PALETTE, COLOR_MAP, PLOT_STYLE_CONSTS, BUILTIN_SERIES, INPUT_FUNCS, NOOP_FUNCS, TA_SIMPLE,
    TA_FUNCS, MATH_FUNCS, _TYPE_WORDS, _RESERVED, _ID_RE, _SLUG_RE, _NUM_RE, _NAME_RE, _MULTI_OPS,
    _SINGLE_OPS, _CONT_END, _CONT_START,
    PineSyntaxError, _RuntimeError, _lex_physical, _depth_delta, _ends_cont, _logical_lines,
    _ExprParser, _parse_expr_tokens, _ScriptParser, _arg_positional, _arg_named, _const_value,
    _num_literal, _is_int_literal, _hex_color_from_node, _Analyzer, _prepare_cached,
)


def pine_code_of(spec_or_code: Any) -> str:
    if isinstance(spec_or_code, str):
        return spec_or_code
    if isinstance(spec_or_code, dict):
        code = spec_or_code.get("pine_code")
        return code if isinstance(code, str) else ""
    return ""


# ---------------------------------------------------------------------------
# v5.2：完整 Pine（UDT / 数组 / 用户函数 / 循环 / switch / 绘图对象）分派到 pine_full
# ---------------------------------------------------------------------------
def _full_engine() -> Any:
    try:
        from . import pine_full
        return pine_full
    except Exception:
        return None


def is_extended_pine(code: str) -> bool:
    """代码是否使用旧子集之外的完整 Pine 特性（由 pine_full.is_extended_script 判定）。"""
    if not isinstance(code, str) or not code.strip():
        return False
    mod = _full_engine()
    if mod is None:
        return False
    try:
        return bool(mod.is_extended_script(code))
    except Exception:
        return False


def _full_prepared(code: str) -> Optional[Dict[str, Any]]:
    """把完整引擎 prepared（不同内部结构）转成旧消费者可见的指标元信息（plots/indicator/inputs）。"""
    mod = _full_engine()
    if mod is None:
        return None
    try:
        prepared, errors = mod.prepare_full(code)
    except Exception:
        return None
    if not isinstance(prepared, dict) or errors:
        return None
    out = dict(prepared)
    if "indicator" not in out:
        ind = out.get("meta") if isinstance(out.get("meta"), dict) else {}
        out["indicator"] = {
            "title": ind.get("title") or out.get("title"),
            "shorttitle": ind.get("shorttitle"),
            "overlay": ind.get("overlay", True),
        }
    if "plots" not in out:
        out["plots"] = list(out.get("plots_meta") or [])
    if "inputs" not in out:
        out["inputs"] = list(out.get("input_specs") or [])
    return out


def prepare_pine(code: str) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """解析+校验 Pine 代码；返回 (prepared|None, errors)。缓存结果（最多 64 段代码）。"""
    if not isinstance(code, str):
        return None, ["Pine 代码必须为字符串"]
    if is_extended_pine(code):
        mod = _full_engine()
        if mod is None:
            return None, ["完整 Pine 引擎不可用"]
        try:
            prepared, errors = mod.prepare_full(code)
            return (prepared if isinstance(prepared, dict) else None), list(errors or [])
        except Exception as exc:
            return None, ["Pine 代码校验失败：%s" % type(exc).__name__]
    try:
        prepared, errors = _prepare_cached(code)
        return prepared, list(errors)
    except Exception as exc:
        return None, ["Pine 代码校验失败：%s" % type(exc).__name__]


def validate_pine(code_or_spec: Any) -> Tuple[bool, List[str]]:
    """校验 Pine 代码或含 ``pine_code`` 的 spec；返回 (ok, errors)（中文、带行号）。"""
    code = pine_code_of(code_or_spec)
    if not isinstance(code, str) or not code.strip():
        return False, ["缺少 pine_code（Pine 代码不能为空）"]
    if is_extended_pine(code):
        mod = _full_engine()
        if mod is None:
            return False, ["完整 Pine 引擎不可用"]
        try:
            ok, errors = mod.validate_full(code_or_spec)
            return bool(ok), list(errors or [])
        except Exception as exc:
            return False, ["Pine 代码校验失败：%s" % type(exc).__name__]
    _prepared, errors = prepare_pine(code)
    if errors:
        return False, errors
    # spec 形态下额外校验声明/名称一致性（仅 code 形态不要求 indicator 声明）
    if isinstance(code_or_spec, dict):
        spec = code_or_spec
        prepared, _ = prepare_pine(code)
        meta = (prepared or {}).get("indicator") or {}
        title = meta.get("title")
        spec_name = spec.get("name")
        name = spec_name.strip() if isinstance(spec_name, str) and spec_name.strip() else title
        if not name:
            return False, ["缺少指标名称（indicator 标题或 spec.name）"]
        if len(name) > PINE_MAX_NAME_LEN:
            return False, ["指标 name 过长（上限 %d 字符）" % PINE_MAX_NAME_LEN]
    return True, []


def _derive_id(name: str) -> str:
    text = str(name or "").strip().lower()
    slug = _SLUG_RE.sub("_", text)
    slug = re.sub(r"_+", "_", slug).strip("_")
    if slug and not slug[0].isalpha():
        slug = "x_" + slug
    digest = hashlib.sha1(str(name or "").encode("utf-8")).hexdigest()[:8]
    if 3 <= len(slug) <= 32:
        return slug
    if slug and slug[0].isalpha():
        return (slug[:23] + "_" + digest)[:32]
    return "custom_" + digest


def normalize_pine_indicator(spec: Any) -> Dict[str, Any]:
    """合法 Pine spec → 归一化 spec（合成 ``formulas``/``inputs``；幂等；非法抛 ValueError）。"""
    if isinstance(spec, str):
        spec = {"pine_code": spec}
    if not isinstance(spec, dict):
        raise ValueError("Pine 指标 spec 必须为对象")
    code = pine_code_of(spec)
    if is_extended_pine(code):
        mod = _full_engine()
        if mod is None:
            raise ValueError("非法 Pine 指标: 完整 Pine 引擎不可用")
        try:
            return mod.normalize_full(spec)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("非法 Pine 指标: %s" % exc)
    ok, errors = validate_pine(spec)
    if not ok:
        raise ValueError("非法 Pine 指标: " + "; ".join(errors))
    prepared, _ = prepare_pine(code)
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
            "color": plot["color"] or PALETTE[i % len(PALETTE)],
        })
    inputs = []
    for item in prepared["inputs"]:
        inp = {"name": item["name"], "title": item["title"], "type": item["type"], "default": item["default"]}
        for key in ("min", "max", "step"):
            if key in item:
                inp[key] = item[key]
        inputs.append(inp)
    # 允许调用方（如社区条目）提供更友好的输入元数据名称/标题；仅在数量与脚本一致且结构合法时采用
    raw_inputs = spec.get("inputs")
    if isinstance(raw_inputs, list) and raw_inputs and len(raw_inputs) == len(inputs):
        preserved: List[Dict[str, Any]] = []
        ok_inputs = True
        for idx, it in enumerate(raw_inputs):
            if not isinstance(it, dict):
                ok_inputs = False
                break
            nm = it.get("name")
            title = it.get("title")
            typ = it.get("type")
            if not isinstance(nm, str) or not _ID_RE.match(nm) or not isinstance(title, str) or typ not in ("int", "float", "bool", "source"):
                ok_inputs = False
                break
            base = dict(inputs[idx])
            base["name"] = nm
            base["title"] = title.strip() or base["title"]
            base["type"] = typ
            for key in ("default", "min", "max", "step"):
                if key in it and (it[key] is None or isinstance(it[key], (int, float, bool, str))):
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
    }
    cid = spec.get("community_id")
    if isinstance(cid, str) and cid.strip():
        out["community_id"] = cid.strip()
    return out


# ===========================================================================
# 数值辅助（所有 ta/math 函数均按“截至当前 bar 的完整序列”求最后一个值，O(n) 每次调用）
# ===========================================================================
def _valid(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _f(v: Any) -> Optional[float]:
    return float(v) if _valid(v) else None


def _clean(v: Any) -> Optional[float]:
    return float(v) if _valid(v) else None


def _int_len(v: Any, *, allow_zero: bool = False) -> Optional[int]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        n = v
    elif isinstance(v, float) and math.isfinite(v) and v.is_integer():
        n = int(v)
    else:
        return None
    if allow_zero:
        return n if n >= 0 else None
    return n if n >= 1 else None


def _ta_sma(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    if length < 1 or len(series) < length:
        return None
    win = series[-length:]
    if any(v is None for v in win):
        return None
    return sum(win) / length  # type: ignore[arg-type]


def _seed_pos(series: Sequence[Optional[float]], length: int) -> Optional[int]:
    """首个连续 length 个非 None 值的结束下标。"""
    if length < 1:
        return None
    run = 0
    for i, v in enumerate(series):
        if v is None:
            run = 0
        else:
            run += 1
            if run >= length:
                return i
    return None


def _ta_ema(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    pos = _seed_pos(series, length)
    if pos is None:
        return None
    seed = series[pos - length + 1:pos + 1]
    if any(v is None for v in seed):
        return None
    alpha = 2.0 / (length + 1.0)
    prev = sum(seed) / length  # type: ignore[arg-type]
    out: Optional[float] = prev
    for k in range(pos + 1, len(series)):
        v = series[k]
        if v is None:
            out = None
            continue
        prev = alpha * v + (1.0 - alpha) * prev
        out = prev
    return out


def _ta_rma(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    pos = _seed_pos(series, length)
    if pos is None:
        return None
    seed = series[pos - length + 1:pos + 1]
    if any(v is None for v in seed):
        return None
    prev = sum(seed) / length  # type: ignore[arg-type]
    out: Optional[float] = prev
    for k in range(pos + 1, len(series)):
        v = series[k]
        if v is None:
            out = None
            continue
        prev = (prev * (length - 1) + v) / length
        out = prev
    return out


def _ta_wma(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    if length < 1 or len(series) < length:
        return None
    win = series[-length:]
    if any(v is None for v in win):
        return None
    denom = length * (length + 1) / 2.0
    return sum((i + 1) * win[i] for i in range(length)) / denom  # type: ignore[operator]


def _ta_highestbars(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    """距最高值的偏移：0=当前 bar，-1=前一 bar，…，-(length-1)=窗口最旧（Pine highestbars 语义）。"""
    if length < 1 or len(series) < length:
        return None
    win = series[-length:]
    if any(v is None for v in win):
        return None
    best = max(float(v) for v in win if v is not None)  # type: ignore[arg-type]
    for k in range(length - 1, -1, -1):
        if win[k] is not None and float(win[k]) == best:
            return float(k - (length - 1))
    return None


def _ta_lowestbars(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    if length < 1 or len(series) < length:
        return None
    win = series[-length:]
    if any(v is None for v in win):
        return None
    best = min(float(v) for v in win if v is not None)  # type: ignore[arg-type]
    for k in range(length - 1, -1, -1):
        if win[k] is not None and float(win[k]) == best:
            return float(k - (length - 1))
    return None


def _ta_highest(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    if length < 1 or len(series) < length:
        return None
    win = series[-length:]
    if any(v is None for v in win):
        return None
    return max(win)  # type: ignore[type-var]


def _ta_lowest(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    if length < 1 or len(series) < length:
        return None
    win = series[-length:]
    if any(v is None for v in win):
        return None
    return min(win)  # type: ignore[type-var]


def _ta_stdev(series: Sequence[Optional[float]], length: int, biased: bool = True) -> Optional[float]:
    if length < 1 or len(series) < length:
        return None
    win = series[-length:]
    if any(v is None for v in win):
        return None
    vals = [float(v) for v in win if v is not None]
    mean = sum(vals) / length
    denom = length if biased else max(length - 1, 1)
    if denom <= 0:
        return None
    return math.sqrt(max(sum((v - mean) ** 2 for v in vals) / denom, 0.0))


def _ta_change(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    if length < 1 or len(series) <= length:
        return None
    cur = series[-1]
    past = series[-length - 1]
    if cur is None or past is None:
        return None
    return cur - past


def _ta_roc(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    if length < 1 or len(series) <= length:
        return None
    cur = series[-1]
    past = series[-length - 1]
    if cur is None or past is None or past == 0:
        return None
    return (cur - past) / past * 100.0


def _rsi_last(series: Sequence[Optional[float]], length: int) -> Optional[float]:
    out: Optional[float] = None
    avg_gain: Optional[float] = None
    avg_loss: Optional[float] = None
    count = 0
    prev: Optional[float] = None
    for cur in series:
        if cur is None or prev is None:
            prev = cur
            avg_gain = None
            avg_loss = None
            count = 0
            out = None
            continue
        delta = cur - prev
        prev = cur
        gain = delta if delta > 0 else 0.0
        loss = -delta if delta < 0 else 0.0
        if count < length:
            if avg_gain is None:
                avg_gain = 0.0
                avg_loss = 0.0
            avg_gain += gain
            avg_loss += loss
            count += 1
            if count == length:
                avg_gain /= length
                avg_loss /= length
                if avg_loss <= 0:
                    out = 50.0 if avg_gain <= 0 else 100.0
                elif avg_gain <= 0:
                    out = 0.0
                else:
                    out = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
            else:
                out = None
        else:
            if avg_gain is None or avg_loss is None:
                out = None
                continue
            avg_gain = (avg_gain * (length - 1) + gain) / length
            avg_loss = (avg_loss * (length - 1) + loss) / length
            if avg_loss <= 0:
                out = 50.0 if avg_gain <= 0 else 100.0
            elif avg_gain <= 0:
                out = 0.0
            else:
                out = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    return out


def _atr_last(high: Sequence[Optional[float]], low: Sequence[Optional[float]], close: Sequence[Optional[float]], length: int) -> Optional[float]:
    n = len(close)
    trs: List[Optional[float]] = []
    for i in range(n):
        h = high[i] if i < len(high) else None
        l = low[i] if i < len(low) else None
        if h is None or l is None:
            trs.append(None)
            continue
        if i == 0 or close[i - 1] is None:
            trs.append(h - l)
        else:
            pc = close[i - 1]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return _ta_rma(trs, length)


def _atr_series(high: Sequence[Optional[float]], low: Sequence[Optional[float]], close: Sequence[Optional[float]], length: int) -> List[Optional[float]]:
    """Wilder ATR 全序列（TR[0]=H-L；SMA seed 于 index length-1；之后 Wilder 平滑）；不足/None → None。"""
    n = len(close)
    out: List[Optional[float]] = [None] * n
    if length < 1 or n < length:
        return out
    trs: List[Optional[float]] = []
    for i in range(n):
        h = high[i] if i < len(high) else None
        l = low[i] if i < len(low) else None
        if h is None or l is None:
            trs.append(None)
            continue
        if i == 0 or close[i - 1] is None:
            trs.append(h - l)
        else:
            pc = close[i - 1]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    seed = trs[:length]
    if any(v is None for v in seed):
        return out
    prev = sum(seed) / length  # type: ignore[arg-type]
    out[length - 1] = prev
    for i in range(length, n):
        tr = trs[i]
        if tr is None:
            out[i] = None
            continue
        prev = (prev * (length - 1) + tr) / length
        out[i] = prev
    return out


def _supertrend_series(
    high: Sequence[Optional[float]], low: Sequence[Optional[float]], close: Sequence[Optional[float]],
    factor: float, atr_len: int,
) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    """ta.supertrend(factor, atrPeriod) 全序列 → (supertrend, direction)。

    语义与显式 ATR bands SuperTrend 完全一致（Wilder ATR；ATR 未就绪前 upper/lower=na、trend=-1）：
    * supertrend[i] 与显式 ``supertrend_atr`` 输出逐值一致；ATR 未就绪（i < atr_len-1）→ na；
    * direction（Pine 官方）：**-1=上升趋势（trend=1，价格在 SuperTrend 之上），+1=下降趋势（trend=-1）**；
      ATR 未就绪（supertrend=na）时 direction 也为 na（与显式社区 trend 条目 warmup=-1 的差异仅在此处）。
    """
    n = len(close)
    st_out: List[Optional[float]] = [None] * n
    dir_out: List[Optional[float]] = [None] * n
    atr = _atr_series(high, low, close, atr_len)
    upper: Optional[float] = None
    lower: Optional[float] = None
    trend = -1
    for i in range(n):
        h = high[i] if i < len(high) else None
        l = low[i] if i < len(low) else None
        c = close[i] if i < len(close) else None
        if h is None or l is None or c is None:
            st_out[i] = None
            dir_out[i] = None
            continue
        a = atr[i]
        mid = (h + l) / 2.0
        bu = mid + factor * a if a is not None else None
        bl = mid - factor * a if a is not None else None
        prev_u, prev_l = upper, lower
        c1 = close[i - 1] if i > 0 else None
        cond_u = (bu is not None and prev_u is not None and bu < prev_u) or (c1 is not None and prev_u is not None and c1 > prev_u)
        new_u = bu if cond_u else prev_u
        cond_l = (bl is not None and prev_l is not None and bl > prev_l) or (c1 is not None and prev_l is not None and c1 < prev_l)
        new_l = bl if cond_l else prev_l
        if a is not None and prev_u is None:
            new_u, new_l = bu, bl
        if new_u is not None and c > new_u:
            new_trend = 1
        elif new_l is not None and c < new_l:
            new_trend = -1
        else:
            new_trend = trend
        upper, lower, trend = new_u, new_l, new_trend
        st = lower if trend == 1 else upper
        st_out[i] = st
        dir_out[i] = None if st is None else (-1.0 if trend == 1 else 1.0)
    return st_out, dir_out


def _tr_last(high: Sequence[Optional[float]], low: Sequence[Optional[float]], close: Sequence[Optional[float]]) -> Optional[float]:
    n = len(close)
    if n == 0:
        return None
    i = n - 1
    h = high[i] if i < len(high) else None
    l = low[i] if i < len(low) else None
    if h is None or l is None:
        return None
    if i == 0 or close[i - 1] is None:
        return h - l
    pc = close[i - 1]
    return max(h - l, abs(h - pc), abs(l - pc))


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        return bool(v)
    return bool(v)


# ===========================================================================
# 运行时（逐 bar 解释执行）
# ===========================================================================
class _PineRuntime:
    def __init__(self, prepared: Dict[str, Any], bars: Dict[str, List[Optional[float]]], n: int, input_values: Optional[Sequence[Any]] = None) -> None:
        self.prepared = prepared
        self.n = n
        self.vals = bars
        self.variables: List[str] = list(prepared["variables"])
        self.var_set: set = set(prepared["var_set"])
        self.inputs: List[Dict[str, Any]] = list(prepared["inputs"])
        self.input_values = list(input_values or [])
        self.inputs_meta = {i: m for i, m in enumerate(self.inputs)}
        self.hist: Dict[str, List[Any]] = {name: [] for name in self.variables}
        self.cur: Dict[str, Any] = {}
        self.node_cur: Dict[int, Any] = {}
        self.node_hist: Dict[int, List[Any]] = {}
        self.node_seen: set = set()
        self.i = 0
        self.plot_out: List[List[Optional[float]]] = [[] for _ in prepared["plots"]]
        self.plot_cur: Dict[int, Any] = {}
        self._ta_cache: Dict[Any, Any] = {}
        self.start = time.perf_counter()

    # ---- helpers
    def _ev(self, node: Any) -> Any:
        if not isinstance(node, dict):
            return None
        nid = id(node)
        self.node_seen.add(nid)
        try:
            val = self._ev_inner(node)
        except _RuntimeError:
            raise
        except Exception:
            val = None
        self.node_cur[nid] = val
        return val

    def _lookup(self, name: str) -> Any:
        if name in self.cur:
            return self.cur[name]
        # 变量优先于内置 series（Pine 允许如 hl2 = (high+low)/2 的同名变量覆盖）
        if name in self.hist:
            return self.hist[name][-1] if self.hist[name] else None
        if name in self.vals:
            arr = self.vals[name]
            return arr[self.i] if 0 <= self.i < len(arr) else None
        if name in COLOR_MAP:
            return COLOR_MAP[name]
        return None

    def _series(self, node: Any) -> List[Any]:
        """截至当前 bar（含）的序列值；自动记录当前节点值以用于后续历史。"""
        i = self.i
        if isinstance(node, dict) and node.get("t") == "name":
            name = node.get("name")
            if name in self.variables or name in self.hist:
                prior = list(self.hist.get(name, []))
                if len(prior) < i:
                    prior = [None] * (i - len(prior)) + prior
                return prior[:i] + [self._lookup(name)]
            if name in self.vals:
                arr = self.vals[name]
                return list(arr[:i]) + [arr[i] if i < len(arr) else None]
        cur = self._ev(node)
        prior = self.node_hist.get(id(node), [])
        if i > 0:
            prior = list(prior[-i:]) if prior else []
            if len(prior) < i:
                prior = [None] * (i - len(prior)) + prior
        else:
            prior = []
        return prior + [cur]

    def _arg(self, args: Sequence[Dict[str, Any]], index: int, name: Optional[str] = None) -> Optional[Any]:
        pos = 0
        for a in args:
            if a.get("name") is None:
                if pos == index:
                    return a["expr"]
                pos += 1
        if name is not None:
            for a in args:
                if a.get("name") == name:
                    return a["expr"]
        return None

    def _num(self, node: Any) -> Optional[float]:
        return _clean(self._ev(node))

    def _int(self, node: Any, *, allow_zero: bool = False) -> Optional[int]:
        return _int_len(self._ev(node), allow_zero=allow_zero)

    # ---- evaluate one expression
    def _ev_inner(self, node: Dict[str, Any]) -> Any:
        t = node.get("t")
        if t == "num":
            return node.get("v")
        if t == "str":
            return node.get("v")
        if t == "bool":
            return node.get("v")
        if t == "na":
            return None
        if t == "name":
            return self._lookup(node.get("name"))
        if t == "unary":
            v = self._ev(node.get("e"))
            if not _valid(v):
                return None
            return float(v) if node.get("op") == "+" else -float(v)
        if t == "bin":
            a = self._ev(node.get("l"))
            b = self._ev(node.get("r"))
            if not (_valid(a) and _valid(b)):
                return None
            a = float(a)
            b = float(b)
            op = node.get("op")
            try:
                if op == "+":
                    r = a + b
                elif op == "-":
                    r = a - b
                elif op == "*":
                    r = a * b
                elif op == "/":
                    if b == 0:
                        return None
                    r = a / b
                elif op == "%":
                    if b == 0:
                        return None
                    r = a % b
                else:
                    return None
            except (ZeroDivisionError, OverflowError, ValueError):
                return None
            return r if math.isfinite(r) else None
        if t == "cmp":
            a = self._ev(node.get("l"))
            b = self._ev(node.get("r"))
            if a is None or b is None:
                return False
            op = node.get("op")
            try:
                if op == "==":
                    return a == b
                if op == "!=":
                    return a != b
                if not (_valid(a) and _valid(b)):
                    return False
                a, b = float(a), float(b)
                if op == ">":
                    return a > b
                if op == ">=":
                    return a >= b
                if op == "<":
                    return a < b
                if op == "<=":
                    return a <= b
            except Exception:
                return False
            return False
        if t == "and":
            a = self._ev(node.get("l"))
            if not _truthy(a):
                return False
            return _truthy(self._ev(node.get("r")))
        if t == "or":
            a = self._ev(node.get("l"))
            if _truthy(a):
                return True
            return _truthy(self._ev(node.get("r")))
        if t == "not":
            return not _truthy(self._ev(node.get("e")))
        if t == "tern":
            return self._ev(node.get("a")) if _truthy(self._ev(node.get("c"))) else self._ev(node.get("b"))
        if t == "hist":
            return self._history(node)
        if t == "call":
            return self._call(node)
        return None

    def _history(self, node: Dict[str, Any]) -> Any:
        base = node.get("base")
        n = self._ev(node.get("idx"))
        n = _int_len(n, allow_zero=True)
        if n is None or n > PINE_MAX_HISTORY:
            return None
        i = self.i
        if n == 0:
            if isinstance(base, dict) and base.get("t") == "name":
                return self._lookup(base.get("name"))
            return self._ev(base)
        if isinstance(base, dict) and base.get("t") == "name":
            name = base.get("name")
            if name in self.variables or name in self.hist:
                hist = self.hist.get(name, [])
                idx = i - n
                return hist[idx] if 0 <= idx < len(hist) else None
            if name in self.vals:
                arr = self.vals[name]
                idx = i - n
                return arr[idx] if 0 <= idx < len(arr) else None
            return None
        # 任意表达式历史：确保当前值被记录，再从节点历史取
        self._ev(base)
        hist = self.node_hist.get(id(base), [])
        idx = i - n
        return hist[idx] if 0 <= idx < len(hist) else None

    def _call(self, node: Dict[str, Any]) -> Any:
        name = node.get("name")
        args = node.get("args") or []
        if name == "plot":
            idx = node.get("plot_index")
            series_node = self._arg(args, 0, "series")
            val = self._ev(series_node) if series_node is not None else None
            if isinstance(idx, int):
                self.plot_cur[idx] = val
            return val
        if name in NOOP_FUNCS or name == "indicator":
            return None
        if name in INPUT_FUNCS:
            return self._input(node)
        if name == "nz":
            x = self._ev(self._arg(args, 0, "x"))
            if _valid(x):
                return x
            fb = self._arg(args, 1, "fallback")
            return self._ev(fb) if fb is not None else 0.0
        if name == "na":
            x = self._ev(self._arg(args, 0, "x"))
            return not _valid(x)
        if name.startswith("math."):
            return self._math(name[5:], args)
        if name.startswith("ta."):
            return self._ta(name[3:], node, args)
        raise _RuntimeError("不支持的调用: %s" % name)

    def _input(self, node: Dict[str, Any]) -> Any:
        idx = node.get("input_index")
        meta = self.inputs_meta.get(idx) if isinstance(idx, int) else None
        args = node.get("args") or []
        typ = (meta or {}).get("type") or "float"
        if isinstance(idx, int) and idx < len(self.input_values) and self.input_values[idx] is not None:
            raw = self.input_values[idx]
            try:
                if typ == "bool":
                    val: Any = bool(raw)
                elif typ == "int":
                    val = int(round(float(raw)))
                elif typ == "float":
                    val = float(raw)
                    if not math.isfinite(val):
                        val = meta.get("default") if meta else 0.0
                else:
                    val = raw
            except Exception:
                val = (meta or {}).get("default")
            if meta:
                for key in ("min", "max"):
                    bound = meta.get(key)
                    if _valid(bound) and _valid(val) and typ != "source" and typ != "bool":
                        if key == "min" and val < bound:
                            val = bound
                        if key == "max" and val > bound:
                            val = bound
            return val
        default_node = self._arg(args, 0, "defval")
        return self._ev(default_node) if default_node is not None else None

    def _math(self, fn: str, args: Sequence[Dict[str, Any]]) -> Any:
        vals = [self._ev(a["expr"]) for a in args if a.get("name") is None]
        if fn == "abs":
            return abs(float(vals[0])) if vals and _valid(vals[0]) else None
        if fn in ("max", "min"):
            nums = [float(v) for v in vals if _valid(v)]
            if len(nums) != len(vals) or not nums:
                return None
            return max(nums) if fn == "max" else min(nums)
        if fn == "sqrt":
            if not vals or not _valid(vals[0]) or vals[0] < 0:
                return None
            return math.sqrt(float(vals[0]))
        if fn == "pow":
            if len(vals) < 2 or not (_valid(vals[0]) and _valid(vals[1])):
                return None
            try:
                r = math.pow(float(vals[0]), float(vals[1]))
            except (ValueError, OverflowError):
                return None
            return r if math.isfinite(r) else None
        if fn == "round":
            if not vals or not _valid(vals[0]):
                return None
            if len(vals) >= 2 and _valid(vals[1]):
                return round(float(vals[0]), int(vals[1]))
            return int(math.floor(float(vals[0]) + 0.5)) if vals[0] >= 0 else -int(math.floor(-float(vals[0]) + 0.5))
        if fn == "floor":
            return math.floor(float(vals[0])) if vals and _valid(vals[0]) else None
        if fn == "ceil":
            return math.ceil(float(vals[0])) if vals and _valid(vals[0]) else None
        if fn in ("log", "log10"):
            if not vals or not _valid(vals[0]) or vals[0] <= 0:
                return None
            return math.log(float(vals[0])) if fn == "log" else math.log10(float(vals[0]))
        if fn == "sign":
            if not vals or not _valid(vals[0]):
                return None
            return 1 if vals[0] > 0 else (-1 if vals[0] < 0 else 0)
        return None

    def _ta(self, fn: str, node: Dict[str, Any], args: Sequence[Dict[str, Any]]) -> Any:
        def src_expr() -> Any:
            return self._arg(args, 0, "source")

        if fn == "supertrend":
            f_node = self._arg(args, 0, "factor")
            p_node = self._arg(args, 1, "atrPeriod")
            factor = self._num(f_node) if f_node is not None else None
            ln = self._int(p_node) if p_node is not None else None
            if factor is None or ln is None or ln < 1:
                return (None, None)
            key = ("supertrend", id(node), round(float(factor), 12), int(ln))
            cached = self._ta_cache.get(key)
            if cached is None:
                cached = _supertrend_series(self.vals["high"], self.vals["low"], self.vals["close"], float(factor), int(ln))
                self._ta_cache[key] = cached
            st_arr, dir_arr = cached
            return (st_arr[self.i], dir_arr[self.i])
        if fn == "tr":
            upto = self.i + 1
            return _tr_last(self.vals["high"][:upto], self.vals["low"][:upto], self.vals["close"][:upto])
        if fn == "atr":
            ln = self._int(self._arg(args, 0, "length"))
            if ln is None:
                return None
            upto = self.i + 1
            return _atr_last(self.vals["high"][:upto], self.vals["low"][:upto], self.vals["close"][:upto], ln)
        if fn == "rsi":
            src = self._arg(args, 0, "source")
            ln = self._int(self._arg(args, 1, "length"))
            if src is None or ln is None:
                return None
            return _rsi_last(self._series(src), ln)
        if fn == "cum":
            src = self._arg(args, 0, "source")
            if src is None:
                return None
            ser = self._series(src)
            total = 0.0
            for v in ser:
                if _valid(v):
                    total += float(v)
            return total
        if fn in ("crossover", "crossunder", "cross"):
            a_node = self._arg(args, 0, "source1")
            b_node = self._arg(args, 1, "source2")
            if a_node is None or b_node is None:
                return False
            a = self._series(a_node)
            b = self._series(b_node)
            if len(a) < 2 or len(b) < 2:
                return False
            a0, a1 = a[-2], a[-1]
            b0, b1 = b[-2], b[-1]
            if not all(_valid(v) for v in (a0, a1, b0, b1)):
                return False
            up = float(a0) <= float(b0) and float(a1) > float(b1)
            down = float(a0) >= float(b0) and float(a1) < float(b1)
            return up if fn == "crossover" else (down if fn == "crossunder" else (up or down))
        if fn == "barssince":
            cond_node = self._arg(args, 0, "condition")
            if cond_node is None:
                return None
            ser = self._series(cond_node)
            last = len(ser) - 1
            if last >= 0 and _truthy(ser[last]):
                return 0
            for k in range(last - 1, -1, -1):
                if _truthy(ser[k]):
                    return last - k
            return None
        if fn == "valuewhen":
            cond_node = self._arg(args, 0, "condition")
            src_node = self._arg(args, 1, "source")
            occ_node = self._arg(args, 2, "occurrence")
            occ = 0
            if occ_node is not None:
                ov = self._int(occ_node, allow_zero=True)
                if ov is None:
                    return None
                occ = ov
            if cond_node is None or src_node is None:
                return None
            cond = self._series(cond_node)
            src = self._series(src_node)
            found = 0
            for k in range(len(cond) - 1, -1, -1):
                if _truthy(cond[k]):
                    if found == occ:
                        return src[k] if k < len(src) else None
                    found += 1
            return None
        # ---- simple (source, length[, biased]) functions
        src = src_expr()
        ln_node = self._arg(args, 1, "length")
        if fn == "stdev":
            ln = self._int(ln_node)
            biased_node = self._arg(args, 2, "biased")
            biased = True
            if biased_node is not None:
                bv = self._ev(biased_node)
                biased = True if bv is None else _truthy(bv)
            if src is None or ln is None:
                return None
            return _ta_stdev(self._series(src), ln, biased)
        if fn == "change":
            ln = 1
            if ln_node is not None:
                v = self._int(ln_node)
                if v is None:
                    return None
                ln = v
            return _ta_change(self._series(src), ln) if src is not None else None
        if fn == "roc":
            ln = 1
            if ln_node is not None:
                v = self._int(ln_node)
                if v is None:
                    return None
                ln = v
            return _ta_roc(self._series(src), ln) if src is not None else None
        ln = self._int(ln_node)
        if src is None or ln is None:
            return None
        ser = self._series(src)
        if fn == "sma":
            return _ta_sma(ser, ln)
        if fn == "ema":
            return _ta_ema(ser, ln)
        if fn == "rma":
            return _ta_rma(ser, ln)
        if fn == "wma":
            return _ta_wma(ser, ln)
        if fn == "highest":
            return _ta_highest(ser, ln)
        if fn == "lowest":
            return _ta_lowest(ser, ln)
        if fn == "highestbars":
            return _ta_highestbars(ser, ln)
        if fn == "lowestbars":
            return _ta_lowestbars(ser, ln)
        return None

    # ---- statements / bars
    def _exec(self, stmt: Dict[str, Any]) -> None:
        t = stmt.get("t")
        if t == "tup_assign":
            val = self._ev(stmt.get("expr"))
            names = stmt.get("names") or []
            if isinstance(val, (tuple, list)) and len(val) >= len(names):
                for nm, v in zip(names, val):
                    self.cur[nm] = v
            else:
                for nm in names:
                    self.cur[nm] = None
            return
        if t == "assign":
            if stmt.get("is_var") and self.i > 0:
                return
            self.cur[stmt["name"]] = self._ev(stmt.get("expr"))
            return
        if t == "expr":
            self._ev(stmt.get("expr"))
            return
        if t == "if":
            if _truthy(self._ev(stmt.get("cond"))):
                for s in stmt.get("then") or []:
                    self._exec(s)
            else:
                for s in stmt.get("else") or []:
                    self._exec(s)

    def run(self) -> Dict[str, List[Optional[float]]]:
        prepared = self.prepared
        plots = prepared["plots"]
        for i in range(self.n):
            self.i = i
            self.cur = {}
            self.node_cur = {}
            self.plot_cur = {}
            if i % 16 == 0 and (time.perf_counter() - self.start) > PINE_TIME_BUDGET_SEC:
                raise _RuntimeError("Pine 执行超时")
            for stmt in prepared["stmts"]:
                self._exec(stmt)
            # 变量终值写入历史
            for name in self.variables:
                if name in self.cur:
                    val = self.cur[name]
                elif self.hist.get(name):
                    val = self.hist[name][-1]
                else:
                    val = None
                self.hist[name].append(val)
            # 节点历史（用于任意表达式 [n] / ta.* 的 source 历史）
            for nid in self.node_seen:
                self.node_hist.setdefault(nid, []).append(self.node_cur.get(nid))
            for idx in range(len(plots)):
                self.plot_out[idx].append(_clean(self.plot_cur.get(idx)))
        return {p["title"]: self.plot_out[p["index"]] for p in plots}


# ===========================================================================
# 公共 evaluate
# ===========================================================================
def _bars_arrays_for_pine(bars: Any) -> Tuple[Optional[Dict[str, List[Optional[float]]]], int]:
    """轻量 bars 归一化（dict 列表 / list,tupple 位置数组 / 列式映射）。"""
    if bars is None or isinstance(bars, (str, bytes, bytearray)):
        return None, 0

    def _num(v: Any) -> Optional[float]:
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

    rows: List[Tuple[Any, Any, Any, Any, Any]]
    n = 0
    if isinstance(bars, dict):
        close_col = bars.get("close")
        if not isinstance(close_col, (list, tuple)):
            return None, 0
        n = len(close_col)
        def col(name: str, idx: int) -> Any:
            arr = bars.get(name)
            return arr[idx] if isinstance(arr, (list, tuple)) and idx < len(arr) else None
        rows = [(col("open", j), col("high", j), col("low", j), col("close", j), col("volume", j)) for j in range(n)]
    else:
        try:
            seq = list(bars)
        except Exception:
            return None, 0
        n = len(seq)
        rows = []
        for item in seq:
            if isinstance(item, dict):
                rows.append((item.get("open"), item.get("high"), item.get("low"), item.get("close"), item.get("volume")))
            elif isinstance(item, (list, tuple)):
                vals = list(item)
                if len(vals) >= 5:
                    rows.append((vals[0], vals[1], vals[2], vals[3], vals[4]))
                elif len(vals) == 4:
                    rows.append((vals[0], vals[1], vals[2], vals[3], 0.0))
                else:
                    rows.append((None, None, None, None, None))
            else:
                rows.append((None, None, None, None, None))
    out: Dict[str, List[Optional[float]]] = {k: [] for k in BUILTIN_SERIES}
    for o, h, l, c, v in rows:
        oo, hh, ll, cc, vv = _num(o), _num(h), _num(l), _num(c), _num(v)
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
        hlc3.append((h + l + c) / 3.0 if h is not None and l is not None and c is not None else None)
        ohlc4.append((o + h + l + c) / 4.0 if None not in (o, h, l, c) else None)
    out["hl2"], out["hlc3"], out["ohlc4"] = hl2, hlc3, ohlc4
    return out, n


def evaluate_pine_indicator(spec: Any, bars: Any, input_values: Optional[Sequence[Any]] = None) -> Dict[str, List[Optional[float]]]:
    """执行 Pine 指标：返回 ``{plot_title: [与 bars 等长, float|None]}``；**绝不抛异常**。

    * ``spec``：Pine spec（含 ``pine_code``）或直接代码字符串；可传原始/归一化 spec。
    * ``input_values``：按脚本 input 声明顺序覆盖默认值（社区指标 args 用）；不足用默认、多余忽略。
    * 编译/校验失败 → ``{}``；运行期错误/超时 → 已声明 plot 名称的全 None 数组（不崩）。
    * 空 bars → 每个 plot 返回 ``[]``；bars 过多（>20000）→ 全 None 数组。
    """
    code = pine_code_of(spec)
    if is_extended_pine(code):
        arts = evaluate_pine_artifacts(spec, bars, input_values=input_values)
        series = arts.get("series") if isinstance(arts, dict) else None
        return series if isinstance(series, dict) else {}
    try:
        prepared, errors = prepare_pine(code)
        if prepared is None or errors:
            return {}
        arrays, n = _bars_arrays_for_pine(bars)
        if arrays is None:
            return {}
        titles = [p["title"] for p in prepared["plots"]]
        if n == 0:
            return {t: [] for t in titles}
        if n > PINE_MAX_BARS:
            return {t: [None] * n for t in titles}
        runtime = _PineRuntime(prepared, arrays, n, input_values)
        return runtime.run()
    except Exception:
        try:
            prepared2, _ = prepare_pine(code)
            titles2 = [p["title"] for p in (prepared2 or {}).get("plots", [])]
            if titles2:
                try:
                    arrays2, n2 = _bars_arrays_for_pine(bars)
                    if arrays2 is not None:
                        return {t: [None] * n2 for t in titles2}
                except Exception:
                    pass
        except Exception:
            pass
        return {}


def evaluate_pine_artifacts(spec: Any, bars: Any, input_values: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    """v5.2：执行 Pine 并返回 **绘图输出**（扩展脚本）或 plot 序列（旧子集）。

    返回 ``{"series": {plot_title: [...]}, "drawings": {labels,boxes,lines,tables,bgcolor,plotshapes}, "meta": {...}}``。
    **绝不抛异常**；失败/空数据返回空结构。
    """
    code = pine_code_of(spec)
    empty: Dict[str, Any] = {"series": {}, "drawings": {}, "meta": {}}
    if is_extended_pine(code):
        mod = _full_engine()
        if mod is None:
            return empty
        try:
            out = mod.evaluate_full(spec, bars, input_values=input_values)
            if isinstance(out, dict):
                return out
        except Exception:
            pass
        return empty
    series: Dict[str, Any] = {}
    try:
        series = evaluate_pine_indicator(spec, bars, input_values=input_values)
    except Exception:
        series = {}
    return {"series": series if isinstance(series, dict) else {}, "drawings": {}, "meta": {}}


def pine_plot_names(code_or_spec: Any) -> List[str]:
    """返回 plot 标题列表（解析失败返回 []）。"""
    code = pine_code_of(code_or_spec)
    if is_extended_pine(code):
        try:
            prep = _full_prepared(code)
            if not isinstance(prep, dict):
                return []
            titles: List[str] = []
            for p in prep.get("plots") or []:
                if isinstance(p, dict) and p.get("title"):
                    titles.append(str(p["title"]))
            return titles
        except Exception:
            return []
    try:
        prepared, errors = prepare_pine(code)
        if prepared is None or errors:
            return []
        return [p["title"] for p in prepared["plots"]]
    except Exception:
        return []


def evaluate_pine_strategy(spec: Any, bars: Any,
                           input_values: Optional[Sequence[Any]] = None) -> Dict[str, Any]:
    """V5.5：严格评估 Pine ``strategy()``；返回交易/订单/权益/指标，失败抛 ValueError。"""
    try:
        from .pine_strategy import PineStrategyError, evaluate_strategy
        return evaluate_strategy(spec, bars, input_values)
    except Exception as exc:
        if exc.__class__.__name__ == "PineStrategyError":
            raise ValueError(str(exc)) from exc
        raise


def pine_compatibility_report() -> str:
    """V5.5：返回标准库 full/partial/unsupported 覆盖清单 Markdown。"""
    from .pine_stdlib import render_compatibility_markdown
    return render_compatibility_markdown()


__all__ = [
    "PINE_VERSION", "PINE_MAX_CODE_LEN", "PINE_MAX_PLOTS", "PINE_MAX_PLOT_TITLE_LEN", "PINE_MAX_NAME_LEN",
    "validate_pine", "normalize_pine_indicator", "evaluate_pine_indicator", "prepare_pine", "pine_code_of",
    "pine_plot_names", "evaluate_pine_artifacts", "is_extended_pine",
    "evaluate_pine_strategy", "pine_compatibility_report",
]
