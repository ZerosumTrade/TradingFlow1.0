"""Pine Script v6 完整引擎：求值运行时 / TA 序列 / 绘图对象 / ``_FullRuntime``。

自 ``pine_full`` 拆出；仅依赖 :mod:`tradingflow.indicators.pine_parser`（共享常量、
异常、类型辅助），不导入 ``pine_full``。公开入口仍在 ``pine_full``，由该模块完整回导
本模块的全部名字（含私有名）。
"""

from __future__ import annotations

import datetime
import math
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# 共享常量 / 异常 / 类型辅助 / 颜色辅助（唯一依赖：pine_parser，避免循环导入）
from .pine_parser import (
    Any, Dict, Iterable, List, Optional, PALETTE, PINE_MAX_HISTORY, PINE_TIME_BUDGET_SEC, Sequence,
    Tuple, _BUILTIN_FUNCS, _BUILTIN_NAME_TYPES, _BreakSignal, _COLOR_NAMES, _ContinueSignal,
    _DRAW_POSITIONAL, _MAX_CALL_DEPTH, _MAX_DRAWINGS_PER_KIND, _MAX_LOOP_ITERS, _MAX_STEPS, _MISSING,
    _NAMED_COLORS, _NS_STATIC, _PLOTSHAPE_POSITIONAL, _ReturnSignal, _RuntimeError, _STRATEGY_STATE,
    _fmt_rgba, _make_color_new, _mk_name, _normalize_hex, _parse_rgba, _pure_chain, _stdlib, datetime,
    math, re, time,
)

# ===========================================================================
# bars 时间周期 / mintick 推断（_FullRuntime 初始化使用）
# ===========================================================================
def _chart_tf_seconds(times: Sequence[float]) -> float:
    if len(times) >= 2:
        ds = sorted(times[k + 1] - times[k] for k in range(len(times) - 1) if times[k + 1] > times[k])
        if ds:
            return float(ds[len(ds) // 2]) / 1000.0
    return 300.0


def _tf_period_info(sec: float) -> Tuple[int, str]:
    if sec >= 2592000 and sec % 2592000 == 0:
        return int(sec // 2592000), "%dM" % int(sec // 2592000)
    if sec >= 86400:
        return int(sec // 86400), "%dD" % max(1, int(sec // 86400))
    if sec >= 3600:
        return int(sec // 3600), "%dH" % max(1, int(sec // 3600))
    if sec >= 60:
        return int(sec // 60), "%d" % max(1, int(sec // 60))
    return max(1, int(sec)), "%dS" % max(1, int(sec))


def _infer_mintick(arrays: Dict[str, List[Optional[float]]],
                   override: Optional[float] = None) -> Tuple[float, int]:
    if override is not None and isinstance(override, (int, float)) and not isinstance(override, bool) and override > 0:
        tick = float(override)
        s = ("%.10f" % tick).rstrip("0")
        dec = len(s.split(".")[1]) if "." in s else 0
        return tick, min(8, dec)
    vals: set = set()
    for k in ("close", "high", "low"):
        for v in arrays.get(k) or []:
            if v is not None and math.isfinite(float(v)):
                vals.add(round(float(v), 10))
    sv = sorted(vals)
    if len(sv) >= 2:
        diffs = [b - a for a, b in zip(sv, sv[1:]) if b - a > 1e-9]
        if diffs:
            tick = round(min(diffs), 10)
            s = ("%.10f" % tick).rstrip("0")
            dec = len(s.split(".")[1]) if "." in s else 0
            if dec <= 8:
                return tick, dec
    m = max((abs(v) for v in sv), default=1.0)
    if m >= 1000:
        return 0.1, 1
    if m >= 1:
        return 0.01, 2
    return 0.0001, 4

# ===========================================================================
# 数值 / TA 序列辅助（整段 bars 上预计算，按调用点参数缓存）
# ===========================================================================
def _valid_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _num(v: Any) -> Optional[float]:
    return float(v) if _valid_num(v) else None


def _num_or_int(v: Any) -> Any:
    """保留 int 形态的数值（用于 plot 之外的内部 int 传播）；na → None。"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and math.isfinite(v):
        return v
    return None


def _int_cast(v: Any) -> Optional[int]:
    """Pine int(x) / 浮点→int：向零截断（不四舍五入）。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and math.isfinite(v):
        return int(v)  # 向零截断
    if isinstance(v, str):
        try:
            return int(float(v.strip()))
        except Exception:
            return None
    return None


def _round_half_away(x: float) -> float:
    return float(math.floor(x + 0.5)) if x >= 0 else float(math.ceil(x - 0.5))


def _ta_sma(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    s = 0.0
    nulls = 0
    for i, v in enumerate(src):
        if v is None:
            nulls += 1
        else:
            s += float(v)
        if i >= n:
            old = src[i - n]
            if old is None:
                nulls -= 1
            else:
                s -= float(old)
        if i >= n - 1 and nulls == 0:
            out[i] = s / n
    return out


def _ta_ema(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    alpha = 2.0 / (n + 1.0)
    run = 0
    seed = 0.0
    prev: Optional[float] = None
    for i, v in enumerate(src):
        if prev is None:
            if v is None:
                run = 0
                seed = 0.0
                continue
            run += 1
            seed += float(v)
            if run == n:
                prev = seed / n
                out[i] = prev
        else:
            if v is None:
                continue
            prev = alpha * float(v) + (1.0 - alpha) * prev
            out[i] = prev
    return out


def _ta_rma(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    run = 0
    seed = 0.0
    prev: Optional[float] = None
    for i, v in enumerate(src):
        if prev is None:
            if v is None:
                run = 0
                seed = 0.0
                continue
            run += 1
            seed += float(v)
            if run == n:
                prev = seed / n
                out[i] = prev
        else:
            if v is None:
                continue
            prev = (prev * (n - 1) + float(v)) / n
            out[i] = prev
    return out


def _ta_wma(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    denom = n * (n + 1) / 2.0
    for i in range(n - 1, len(src)):
        win = src[i - n + 1:i + 1]
        if any(v is None for v in win):
            continue
        out[i] = sum((k + 1) * float(win[k]) for k in range(n)) / denom  # type: ignore[arg-type]
    return out


def _ta_highest(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    for i in range(n - 1, len(src)):
        win = src[i - n + 1:i + 1]
        if any(v is None for v in win):
            continue
        out[i] = float(max(win))  # type: ignore[arg-type]
    return out


def _ta_lowest(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    for i in range(n - 1, len(src)):
        win = src[i - n + 1:i + 1]
        if any(v is None for v in win):
            continue
        out[i] = float(min(win))  # type: ignore[arg-type]
    return out


def _ta_highestbars(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    for i in range(n - 1, len(src)):
        win = src[i - n + 1:i + 1]
        if any(v is None for v in win):
            continue
        best = max(win)  # type: ignore[type-var]
        for k in range(n - 1, -1, -1):
            if win[k] == best:
                out[i] = float(k - (n - 1))
                break
    return out


def _ta_lowestbars(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    for i in range(n - 1, len(src)):
        win = src[i - n + 1:i + 1]
        if any(v is None for v in win):
            continue
        best = min(win)  # type: ignore[type-var]
        for k in range(n - 1, -1, -1):
            if win[k] == best:
                out[i] = float(k - (n - 1))
                break
    return out


def _ta_stdev(src: Sequence[Optional[float]], n: int, biased: bool = True) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    for i in range(n - 1, len(src)):
        win = src[i - n + 1:i + 1]
        if any(v is None for v in win):
            continue
        vals = [float(v) for v in win]  # type: ignore[arg-type]
        mean = sum(vals) / n
        denom = n if biased else max(1, n - 1)
        out[i] = math.sqrt(sum((x - mean) ** 2 for x in vals) / denom)
    return out


def _ta_change(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    for i in range(n, len(src)):
        a, b = src[i], src[i - n]
        if a is not None and b is not None:
            out[i] = float(a) - float(b)
    return out


def _ta_roc(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    for i in range(n, len(src)):
        a, b = src[i], src[i - n]
        if a is not None and b is not None and float(b) != 0:
            out[i] = (float(a) - float(b)) / float(b) * 100.0
    return out


def _ta_cum(src: Sequence[Optional[float]]) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    acc = 0.0
    for v in src:
        if v is not None:
            acc += float(v)
        out.append(acc)
    return out


def _ta_tr(high: Sequence[Optional[float]], low: Sequence[Optional[float]],
           close: Sequence[Optional[float]]) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(high)
    for i in range(len(high)):
        h, l = high[i], low[i]
        if h is None or l is None:
            continue
        if i == 0 or close[i - 1] is None:
            out[i] = float(h) - float(l)
        else:
            c = float(close[i - 1])
            out[i] = max(float(h) - float(l), abs(float(h) - c), abs(float(l) - c))
    return out


def _ta_atr(high: Sequence[Optional[float]], low: Sequence[Optional[float]],
            close: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    return _ta_rma(_ta_tr(high, low, close), n)


def _ta_rsi(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1:
        return out
    ag: Optional[float] = None
    al: Optional[float] = None
    gains = 0.0
    losses = 0.0
    count = 0
    for i in range(1, len(src)):
        a, b = src[i], src[i - 1]
        if a is None or b is None:
            continue
        d = float(a) - float(b)
        g = max(d, 0.0)
        l = max(-d, 0.0)
        if ag is None:
            gains += g
            losses += l
            count += 1
            if count == n:
                ag = gains / n
                al = losses / n
                if al == 0:
                    out[i] = 100.0 if ag > 0 else 50.0
                else:
                    out[i] = 100.0 - 100.0 / (1.0 + ag / al)
        else:
            ag = (ag * (n - 1) + g) / n
            al = (al * (n - 1) + l) / n
            if al == 0:
                out[i] = 100.0 if ag > 0 else 50.0
            else:
                out[i] = 100.0 - 100.0 / (1.0 + ag / al)
    return out


def _ta_barssince(cond: Sequence[Any]) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(cond)
    last: Optional[int] = None
    for i, c in enumerate(cond):
        if c is not None and bool(c):
            last = i
        if last is not None:
            out[i] = float(i - last)
    return out


def _ta_valuewhen(cond: Sequence[Any], src: Sequence[Any], occurrence: int = 0) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(cond)
    hits: List[Any] = []
    for i in range(len(cond)):
        c = cond[i]
        if c is not None and bool(c):
            hits.append(src[i] if i < len(src) else None)
        if occurrence >= 0 and len(hits) > occurrence:
            v = hits[len(hits) - 1 - occurrence]
            if v is not None:
                try:
                    out[i] = float(v)
                except (TypeError, ValueError):
                    out[i] = None
    return out


def _ta_pivot(src: Sequence[Optional[float]], left: int, right: int, is_high: bool) -> List[Optional[float]]:
    """Pine 语义：bar i 返回 i-right 处的局部极值（若该处相对左右各 left/right 根为严格极值）。"""
    n = len(src)
    out: List[Optional[float]] = [None] * n
    if left < 0 or right < 0:
        return out
    for c in range(left, n - right):
        cand = src[c]
        if cand is None:
            continue
        ok = True
        for k in range(c - left, c):
            v = src[k]
            if v is None or not (float(cand) > float(v) if is_high else float(cand) < float(v)):
                ok = False
                break
        if ok:
            for k in range(c + 1, c + right + 1):
                v = src[k]
                if v is None or not (float(cand) > float(v) if is_high else float(cand) < float(v)):
                    ok = False
                    break
        if ok:
            out[c + right] = float(cand)
    return out


def _ta_vwma(src: Sequence[Optional[float]], volume: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    for i in range(n - 1, len(src)):
        window = src[i - n + 1:i + 1]
        vols = volume[i - n + 1:i + 1]
        if any(v is None for v in window) or any(v is None for v in vols):
            continue
        total = sum(float(v) for v in vols)
        out[i] = sum(float(p) * float(v) for p, v in zip(window, vols)) / total if total else None
    return out


def _ta_alma(src: Sequence[Optional[float]], n: int, offset: float = 0.85, sigma: float = 6.0) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    if n < 1 or sigma <= 0 or not 0 <= offset <= 1:
        return out
    m = offset * (n - 1)
    s = n / sigma
    weights = [math.exp(-((i - m) ** 2) / (2.0 * s * s)) for i in range(n)]
    total = sum(weights)
    for i in range(n - 1, len(src)):
        window = src[i - n + 1:i + 1]
        if any(v is None for v in window):
            continue
        out[i] = sum(float(v) * w for v, w in zip(window, weights)) / total
    return out


def _ta_swma(src: Sequence[Optional[float]]) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    for i in range(3, len(src)):
        window = src[i - 3:i + 1]
        if any(v is None for v in window):
            continue
        out[i] = (3.0 * float(src[i]) + 2.0 * float(src[i - 1]) + float(src[i - 2]) + float(src[i - 3])) / 6.0
    return out


def _ta_mom(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    return [None if i < n or src[i] is None or src[i - n] is None else float(src[i]) - float(src[i - n])
            for i in range(len(src))]


def _ta_wpr(high: Sequence[Optional[float]], low: Sequence[Optional[float]],
            close: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    hh, ll = _ta_highest(high, n), _ta_lowest(low, n)
    return [None if h is None or l is None or c is None or h == l else -100.0 * (h - float(c)) / (h - l)
            for h, l, c in zip(hh, ll, close)]


def _ta_cmo(src: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    for i in range(n, len(src)):
        changes = [float(src[k]) - float(src[k - 1]) for k in range(i - n + 1, i + 1)]
        if any(src[k] is None or src[k - 1] is None for k in range(i - n + 1, i + 1)):
            continue
        up, down = sum(x for x in changes if x > 0), sum(-x for x in changes if x < 0)
        out[i] = 100.0 * (up - down) / (up + down) if up + down else 0.0
    return out


def _ta_cci(high: Sequence[Optional[float]], low: Sequence[Optional[float]],
            close: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    tp = [None if None in (h, l, c) else (float(h) + float(l) + float(c)) / 3.0
          for h, l, c in zip(high, low, close)]
    means = _ta_sma(tp, n)
    out: List[Optional[float]] = [None] * len(tp)
    for i in range(n - 1, len(tp)):
        window = tp[i - n + 1:i + 1]
        mean = means[i]
        if mean is None or any(v is None for v in window):
            continue
        deviation = sum(abs(float(v) - mean) for v in window) / n
        out[i] = (float(tp[i]) - mean) / (0.015 * deviation) if deviation else 0.0
    return out


def _ta_mfi(high: Sequence[Optional[float]], low: Sequence[Optional[float]],
            close: Sequence[Optional[float]], volume: Sequence[Optional[float]], n: int) -> List[Optional[float]]:
    tp = [None if None in (h, l, c) else (float(h) + float(l) + float(c)) / 3.0
          for h, l, c in zip(high, low, close)]
    out: List[Optional[float]] = [None] * len(tp)
    for i in range(n, len(tp)):
        positive = negative = 0.0
        valid = True
        for k in range(i - n + 1, i + 1):
            if any(v is None for v in (tp[k], tp[k - 1], volume[k])):
                valid = False
                break
            flow = float(tp[k]) * float(volume[k])
            if tp[k] > tp[k - 1]:
                positive += flow
            elif tp[k] < tp[k - 1]:
                negative += flow
        if valid:
            out[i] = 100.0 - 100.0 / (1.0 + positive / negative) if negative else (100.0 if positive else 50.0)
    return out


def _ta_volume_cum(src: Sequence[Optional[float]], volume: Sequence[Optional[float]],
                   kind: str) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    total = 0.0
    previous: Optional[float] = None
    for value, vol in zip(src, volume):
        if value is None or vol is None:
            out.append(None)
            continue
        value = float(value)
        if kind == "obv":
            total += float(vol) * (1.0 if previous is None or value > previous else -1.0 if value < previous else 0.0)
            out.append(total)
        else:
            total += value * float(vol)
            out.append(total)
        previous = value
    return out


def _ta_nvi_pvi(src: Sequence[Optional[float]], volume: Sequence[Optional[float]],
                increasing: bool) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(src)
    value = 1000.0
    for i in range(1, len(src)):
        if src[i] is None or src[i - 1] is None or volume[i] is None or volume[i - 1] is None:
            continue
        triggered = volume[i] > volume[i - 1] if increasing else volume[i] < volume[i - 1]
        if triggered and float(src[i - 1]):
            value *= 1.0 + (float(src[i]) - float(src[i - 1])) / float(src[i - 1])
        out[i] = value
    return out


def _ta_macd(src: Sequence[Optional[float]], fast: int = 12, slow: int = 26,
             signal: int = 9) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    f, s = _ta_ema(src, fast), _ta_ema(src, slow)
    line = [None if a is None or b is None else a - b for a, b in zip(f, s)]
    sig = _ta_ema(line, signal)
    hist = [None if a is None or b is None else a - b for a, b in zip(line, sig)]
    return line, sig, hist


def _ta_bb(src: Sequence[Optional[float]], n: int, mult: float) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    basis, dev = _ta_sma(src, n), _ta_stdev(src, n, True)
    upper = [None if b is None or d is None else b + mult * d for b, d in zip(basis, dev)]
    lower = [None if b is None or d is None else b - mult * d for b, d in zip(basis, dev)]
    return basis, upper, lower


def _ta_supertrend(high: Sequence[Optional[float]], low: Sequence[Optional[float]],
                   close: Sequence[Optional[float]], factor: float, atr_len: int) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    from .pine_engine import _supertrend_series
    st, trend = _supertrend_series(high, low, close, factor, atr_len)
    return st, trend


# ===========================================================================
# 运行时对象
# ===========================================================================
class _Var:
    __slots__ = ("name", "value", "hist")

    def __init__(self, name: str, value: Any = None, hist: Optional[List[Any]] = None) -> None:
        self.name = name
        self.value = value
        self.hist = hist


class _Scope:
    __slots__ = ("vars", "parent")

    def __init__(self, parent: Optional["_Scope"] = None) -> None:
        self.vars: Dict[str, _Var] = {}
        self.parent = parent

    def find(self, name: str) -> Optional[_Var]:
        s: Optional[_Scope] = self
        while s is not None:
            c = s.vars.get(name)
            if c is not None:
                return c
            s = s.parent
        return None


class _Array:
    __slots__ = ("items", "elem_type")

    def __init__(self, items: Optional[Iterable[Any]] = None, elem_type: Optional[str] = None) -> None:
        self.items: List[Any] = list(items or [])
        self.elem_type = elem_type


class _UDT:
    __slots__ = ("type_name", "values", "order")

    def __init__(self, type_name: str, values: Dict[str, Any], order: Sequence[str]) -> None:
        self.type_name = type_name
        self.values = values
        self.order = list(order)

    def get(self, name: str) -> Any:
        if name not in self.values:
            raise _RuntimeError("类型 %s 没有字段 %s" % (self.type_name, name))
        return self.values[name]

    def set(self, name: str, value: Any) -> None:
        if name not in self.values:
            raise _RuntimeError("类型 %s 没有字段 %s" % (self.type_name, name))
        self.values[name] = value


class _Map:
    __slots__ = ("items", "key_type", "value_type")

    def __init__(self, items: Optional[Dict[Any, Any]] = None,
                 key_type: Optional[str] = None, value_type: Optional[str] = None) -> None:
        self.items: Dict[Any, Any] = dict(items or {})
        self.key_type = key_type
        self.value_type = value_type


class _DrawingBase:
    __slots__ = ("deleted",)

    def __init__(self) -> None:
        self.deleted = False


class _Label(_DrawingBase):
    __slots__ = ("x", "y", "text", "color", "style", "textcolor", "size", "tooltip", "textalign")

    def __init__(self) -> None:
        super().__init__()
        self.x: Any = None
        self.y: Any = None
        self.text = ""
        self.color: Optional[str] = None
        self.style = "label_down"
        self.textcolor: Optional[str] = None
        self.size = "normal"
        self.tooltip = ""
        self.textalign = "center"


class _Box(_DrawingBase):
    __slots__ = ("left", "top", "right", "bottom", "bgcolor", "border_color", "border_width",
                 "border_style", "text", "text_size", "text_color", "text_halign", "text_valign",
                 "extend")

    def __init__(self) -> None:
        super().__init__()
        self.left: Any = None
        self.top: Any = None
        self.right: Any = None
        self.bottom: Any = None
        self.bgcolor: Optional[str] = None
        self.border_color: Optional[str] = None
        self.border_width = 1.0
        self.border_style = "solid"
        self.text = ""
        self.text_size = "auto"
        self.text_color: Optional[str] = None
        self.text_halign = "center"
        self.text_valign = "center"
        self.extend = "none"


class _Line(_DrawingBase):
    __slots__ = ("x1", "y1", "x2", "y2", "color", "style", "width", "extend")

    def __init__(self) -> None:
        super().__init__()
        self.x1: Any = None
        self.y1: Any = None
        self.x2: Any = None
        self.y2: Any = None
        self.color: Optional[str] = None
        self.style = "solid"
        self.width = 1.0
        self.extend = "none"


class _Table(_DrawingBase):
    __slots__ = ("position", "columns", "rows", "bgcolor", "border_color", "border_width",
                 "frame_color", "frame_width", "cells", "merges")

    def __init__(self) -> None:
        super().__init__()
        self.position = "top_right"
        self.columns = 0
        self.rows = 0
        self.bgcolor: Optional[str] = None
        self.border_color: Optional[str] = None
        self.border_width = 1.0
        self.frame_color: Optional[str] = None
        self.frame_width = 1.0
        self.cells: Dict[Tuple[int, int], Dict[str, Any]] = {}
        self.merges: List[Dict[str, int]] = []


_BUILTIN_NAMES_FOR_TF = ("open", "high", "low", "close", "volume", "hl2", "hlc3", "ohlc4", "time")
_DEFAULT_LABEL_COLOR = _NAMED_COLORS.get("color.blue", "#6DA9FF")


def _as_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            return "NaN"
        if float(v).is_integer():
            return str(int(v))
        return ("%.10f" % v).rstrip("0").rstrip(".")
    return str(v)


def _as_truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return len(v) > 0
    return True


def _as_color(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, str):
        if v in _NAMED_COLORS:
            return _NAMED_COLORS[v]
        return _normalize_hex(v)
    return None


def _as_x(v: Any) -> Optional[int]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and math.isfinite(v):
        return int(v)
    return None


def _as_y(v: Any) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        return float(v)
    return None


def _plot_num(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)) and math.isfinite(float(v)):
        return float(v)
    return None


# ===========================================================================
# 完整运行时（逐 bar 解释）
# ===========================================================================
class _FullRuntime:
    def __init__(self, prepared: Dict[str, Any], arrays: Dict[str, List[Optional[float]]],
                 n: int, input_values: Optional[Sequence[Any]] = None,
                 mintick_override: Optional[float] = None,
                 spec: Optional[Dict[str, Any]] = None) -> None:
        self.prepared = prepared
        self.spec = spec if isinstance(spec, dict) else ({"pine_code": spec} if isinstance(spec, str) else {})
        self.series = arrays
        self.n = n
        self.i = 0
        self.functions: Dict[str, Dict[str, Any]] = prepared["functions"]
        self.types: Dict[str, Dict[str, Any]] = prepared["types"]
        self.inputs: List[Dict[str, Any]] = prepared["inputs"]
        try:
            self.input_values = list(input_values) if input_values is not None else []
        except Exception:
            self.input_values = []
        self.started = time.perf_counter()
        self.deadline = self.started + float(PINE_TIME_BUDGET_SEC)
        self.steps = 0
        self.loop_iters = 0
        self.call_stack: List[str] = []
        self.persistent: Dict[int, _Var] = {}
        self._hist_cells: List[_Var] = []
        self.global_scope = _Scope(None)
        self.global_cells: Dict[str, _Var] = {}
        for name in prepared.get("global_names") or []:
            cell = _Var(name, None, [])
            self.global_cells[name] = cell
            self.global_scope.vars[name] = cell
            self._hist_cells.append(cell)
        # watch 节点历史
        self.watch_nodes: List[Dict[str, Any]] = list(prepared.get("watch_nodes") or [])
        self.watch_ids: set = {id(nn) for nn in self.watch_nodes}
        self.node_hist: Dict[int, List[Any]] = {id(nn): [] for nn in self.watch_nodes}
        self.node_cur: Dict[int, Any] = {}
        # 输出缓存
        self.plot_values: List[List[Optional[float]]] = [[None] * n for _ in prepared["plots"]]
        self.plotshapes: List[Dict[str, Any]] = []
        for ps in prepared["plotshapes"]:
            item = dict(ps)
            item["series"] = [False] * n
            self.plotshapes.append(item)
        self.bgcolor: List[Optional[str]] = [None] * n
        self.labels: List[_Label] = []
        self.boxes: List[_Box] = []
        self.lines: List[_Line] = []
        self.tables: List[_Table] = []
        self.ta_cache: Dict[Any, Any] = {}
        self.request_cache: Dict[Any, Any] = {}
        self.request_context: Any = None
        self.strategy_engine: Any = None
        self.request_lookahead_warning = False
        # 时间周期 / 最小变动价位
        times = [float(t) for t in (arrays.get("time") or []) if t is not None]
        self.tf_seconds = _chart_tf_seconds(times)
        self.mintick, self.mintick_decimals = _infer_mintick(arrays, mintick_override)
        im = prepared.get("indicator") or {}
        self.max_labels = max(_MAX_DRAWINGS_PER_KIND, int(im.get("max_labels_count") or 0) or 0)
        self.max_lines = max(_MAX_DRAWINGS_PER_KIND, int(im.get("max_lines_count") or 0) or 0)
        self.max_boxes = max(_MAX_DRAWINGS_PER_KIND, int(im.get("max_boxes_count") or 0) or 0)
        if prepared.get("strategy") is not None:
            from .pine_strategy import PineStrategyEngine
            self.strategy_engine = PineStrategyEngine(
                prepared["strategy"], arrays, self.mintick, risk_config=self.spec.get("risk"),
                symbol=self.spec.get("symbol") or self.spec.get("ticker"),
            )
        if prepared.get("request_calls"):
            self.request_context = _stdlib.PineRequestContext(arrays, self.spec)

    # ---- budget / accounting
    def _check_time(self) -> None:
        if time.perf_counter() > self.deadline:
            raise _RuntimeError("执行超时（超过 %.1f 秒预算）" % float(PINE_TIME_BUDGET_SEC))

    def _tick_loop(self) -> None:
        self.loop_iters += 1
        if self.loop_iters > _MAX_LOOP_ITERS:
            raise _RuntimeError("循环迭代次数过多（上限 %d）" % _MAX_LOOP_ITERS)
        if (self.loop_iters & 255) == 0:
            self._check_time()

    # ---- histories
    def _register_hist(self, cell: _Var) -> None:
        if cell.hist is None:
            cell.hist = []
        if cell not in self._hist_cells:
            self._hist_cells.append(cell)

    def _end_bar(self) -> None:
        for cell in self._hist_cells:
            h = cell.hist
            if h is None:
                h = []
                cell.hist = h
            while len(h) < self.i:
                h.append(None)
            h.append(cell.value)
        for nn in self.watch_nodes:
            nid = id(nn)
            self.node_hist[nid].append(self.node_cur.get(nid))
        self.node_cur.clear()

    def _value_at(self, node: Any, offset: int, scope: _Scope) -> Any:
        """取表达式在 offset 根 bar 之前的值（offset=0 当前）；不重复 eval 当前。"""
        if not isinstance(node, dict):
            return None
        if offset == 0:
            return self._eval(node, scope)
        if node.get("t") == "name":
            name = node.get("name")
            if isinstance(name, str):
                cell = scope.find(name)
                if cell is not None:
                    h = cell.hist
                    if h is not None:
                        idx = self.i - offset
                        if 0 <= idx < len(h):
                            return h[idx]
                    return None
                if name in self.series:
                    idx = self.i - offset
                    arr = self.series[name]
                    return arr[idx] if 0 <= idx < len(arr) else None
                if name == "bar_index":
                    idx = self.i - offset
                    return float(idx) if idx >= 0 else None
                if name == "last_bar_index":
                    return float(self.n - 1)
            return None
        nid = id(node)
        h = self.node_hist.get(nid)
        if h is not None:
            idx = self.i - offset
            if 0 <= idx < len(h):
                return h[idx]
        return None

    def _series_prefix(self, node: Any, scope: _Scope) -> Tuple[List[Any], Any, bool]:
        """返回 (截至当前 bar 的序列, cache key, 是否全长可缓存)。"""
        if isinstance(node, dict) and node.get("t") == "name":
            name = node.get("name")
            if isinstance(name, str):
                cell = scope.find(name)
                if cell is not None:
                    if cell.hist is not None:
                        h = list(cell.hist)
                        while len(h) < self.i:
                            h.append(None)
                        h.append(cell.value)
                        return h, ("var", name, id(cell)), False
                    cur = cell.value
                    return [None] * self.i + [cur], None, False
                if name in self.series:
                    return self.series[name], ("series", name), True
                if name == "bar_index":
                    return [float(k) for k in range(self.i + 1)], ("bar_index",), False
        cur = self._eval(node, scope)
        nid = id(node)
        h = self.node_hist.get(nid)
        arr: List[Any] = list(h) if h is not None else [None] * self.i
        while len(arr) < self.i:
            arr.append(None)
        arr.append(cur)
        return arr, ("node", nid), False

    # ---- eval
    def _eval(self, node: Any, scope: _Scope) -> Any:
        if not isinstance(node, dict):
            return None
        self.steps += 1
        if self.steps > _MAX_STEPS:
            raise _RuntimeError("执行步数过多（上限 %d）" % _MAX_STEPS)
        if (self.steps & 255) == 0:
            self._check_time()
        nid = id(node)
        val = self._eval_inner(node, scope)
        if nid in self.watch_ids:
            self.node_cur[nid] = val
        return val

    def _lookup(self, name: str, scope: _Scope) -> Any:
        cell = scope.find(name)
        if cell is not None:
            return cell.value
        arr = self.series.get(name)
        if arr is not None:
            return arr[self.i] if 0 <= self.i < len(arr) else None
        if name == "bar_index":
            return self.i
        if name == "last_bar_index":
            return self.n - 1
        if name == "timenow":
            t = self.series.get("time") or []
            return t[self.i] if self.i < len(t) else None
        return None

    def _eval_inner(self, node: Dict[str, Any], scope: _Scope) -> Any:
        t = node.get("t")
        if t == "num":
            return node.get("v")
        if t == "str":
            return node.get("v")
        if t == "bool":
            return node.get("v")
        if t == "na":
            return None
        if t == "color":
            return _normalize_hex(node.get("v"))
        if t == "name":
            return self._lookup(node.get("name") or "", scope)
        if t == "unary":
            v = self._eval(node.get("e"), scope)
            if not _valid_num(v):
                return None
            f = float(v)
            return f if node.get("op") == "+" else -f
        if t == "not":
            return not _as_truthy(self._eval(node.get("e"), scope))
        if t == "and":
            if not _as_truthy(self._eval(node.get("l"), scope)):
                return False
            return _as_truthy(self._eval(node.get("r"), scope))
        if t == "or":
            if _as_truthy(self._eval(node.get("l"), scope)):
                return True
            return _as_truthy(self._eval(node.get("r"), scope))
        if t == "cmp":
            a = self._eval(node.get("l"), scope)
            b = self._eval(node.get("r"), scope)
            return self._cmp(node.get("op"), a, b)
        if t == "bin":
            a = self._eval(node.get("l"), scope)
            b = self._eval(node.get("r"), scope)
            return self._bin(node.get("op"), a, b)
        if t == "tern":
            return self._eval(node.get("a"), scope) if _as_truthy(self._eval(node.get("c"), scope)) else self._eval(node.get("b"), scope)
        if t == "list":
            return [self._eval(it, scope) for it in node.get("items") or []]
        if t == "hist":
            return self._eval_hist(node, scope)
        if t == "member":
            return self._eval_member(node, scope)
        if t == "call":
            return self._eval_call(node, scope)
        if t == "switch":
            return self._eval_switch(node, scope)
        return None

    def _cmp(self, op: str, a: Any, b: Any) -> bool:
        if a is None or b is None:
            return False
        if op == "==":
            if isinstance(a, bool) or isinstance(b, bool):
                return isinstance(a, bool) and isinstance(b, bool) and a == b
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return float(a) == float(b)
            return a is b or a == b
        if op == "!=":
            if isinstance(a, bool) or isinstance(b, bool):
                return not (isinstance(a, bool) and isinstance(b, bool) and a == b)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                return float(a) != float(b)
            return not (a is b or a == b)
        if isinstance(a, bool) or isinstance(b, bool):
            return False
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            fa, fb = float(a), float(b)
            if op == ">":
                return fa > fb
            if op == ">=":
                return fa >= fb
            if op == "<":
                return fa < fb
            if op == "<=":
                return fa <= fb
        if isinstance(a, str) and isinstance(b, str):
            if op == ">":
                return a > b
            if op == ">=":
                return a >= b
            if op == "<":
                return a < b
            if op == "<=":
                return a <= b
        return False

    def _bin(self, op: str, a: Any, b: Any) -> Any:
        if op == "+" and isinstance(a, str) and isinstance(b, str):
            return a + b
        if not (_valid_num(a) and _valid_num(b)):
            return None
        ai = isinstance(a, int)
        bi = isinstance(b, int)
        fa, fb = float(a), float(b)
        try:
            if op == "+":
                return (a + b) if (ai and bi) else fa + fb
            if op == "-":
                return (a - b) if (ai and bi) else fa - fb
            if op == "*":
                return (a * b) if (ai and bi) else fa * fb
            if op == "/":
                if fb == 0:
                    return None
                r = fa / fb
            elif op == "%":
                if fb == 0:
                    return None
                r = fa % fb
            else:
                return None
        except (ZeroDivisionError, OverflowError, ValueError):
            return None
        return r if math.isfinite(r) else None

    def _eval_switch(self, node: Dict[str, Any], scope: _Scope) -> Any:
        subject = node.get("subject")
        subj_val = self._eval(subject, scope) if subject is not None else _MISSING
        for arm in node.get("arms") or []:
            pat = arm.get("pat")
            matched = False
            if pat is None:
                matched = True
            else:
                pv = self._eval(pat, scope)
                if subject is not None:
                    matched = self._cmp("==", subj_val, pv)
                else:
                    matched = _as_truthy(pv)
            if matched:
                if arm.get("expr") is not None:
                    return self._eval(arm["expr"], scope)
                if arm.get("stmts") is not None:
                    return self._exec_stmts(arm["stmts"], _Scope(scope))
                return None
        return None

    def _eval_hist(self, node: Dict[str, Any], scope: _Scope) -> Any:
        base = node.get("base")
        if isinstance(base, dict) and base.get("t") == "name":
            named_value = self._lookup(base.get("name") or "", scope)
            if isinstance(named_value, _Map):
                return named_value.items.get(self._eval(node.get("idx"), scope))
            if isinstance(named_value, _Array):
                index = _int_cast(self._eval(node.get("idx"), scope))
                if index is None or index < 0 or index >= len(named_value.items):
                    raise _RuntimeError("数组索引越界：%r" % (index,))
                return named_value.items[index]
        base_value = self._eval(base, scope) if isinstance(base, dict) and base.get("t") != "name" else None
        if isinstance(base_value, _Map):
            return base_value.items.get(self._eval(node.get("idx"), scope))
        if isinstance(base_value, _Array):
            index = _int_cast(self._eval(node.get("idx"), scope))
            if index is None or index < 0 or index >= len(base_value.items):
                raise _RuntimeError("数组索引越界：%r" % (index,))
            return base_value.items[index]
        idxv = self._eval(node.get("idx"), scope)
        if isinstance(idxv, bool) or idxv is None:
            return None
        if isinstance(idxv, float):
            if not math.isfinite(idxv) or not idxv.is_integer():
                return None
            n = int(idxv)
        elif isinstance(idxv, int):
            n = idxv
        else:
            return None
        if n < 0 or n > PINE_MAX_HISTORY:
            return None
        if isinstance(base, dict) and base.get("t") == "name":
            name = base.get("name")
            if isinstance(name, str):
                cell = scope.find(name)
                if cell is not None:
                    if n == 0:
                        return cell.value
                    h = cell.hist
                    if h is not None:
                        idx = self.i - n
                        if 0 <= idx < len(h):
                            return h[idx]
                    return None
                arr = self.series.get(name)
                if arr is not None:
                    idx = self.i - n
                    return arr[idx] if 0 <= idx < len(arr) else None
                if name == "bar_index":
                    idx = self.i - n
                    return float(idx) if idx >= 0 else None
                if name == "last_bar_index":
                    return float(self.n - 1)
                return None
        if n == 0:
            return self._eval(base, scope)
        nid = id(base)
        h = self.node_hist.get(nid)
        if h is None:
            return None
        idx = self.i - n
        if 0 <= idx < len(h):
            return h[idx]
        return None

    # ---- member / namespace
    def _eval_member(self, node: Dict[str, Any], scope: _Scope) -> Any:
        chain = _pure_chain(node)
        if chain is not None:
            root = chain[0]
            if len(chain) >= 2 and scope.find(root) is None and root not in self.types:
                return self._ns_member(root, chain[1:])
            if root in self.types and len(chain) == 1:
                raise _RuntimeError("类型 %s 的成员需通过 .new(...) 使用" % root)
            cur: Any = self._lookup(root, scope)
            for part in chain[1:]:
                cur = self._udt_get(cur, part)
            return cur
        obj = self._eval(node.get("obj"), scope)
        return self._udt_get(obj, node.get("name") or "")

    def _udt_get(self, obj: Any, name: str) -> Any:
        if isinstance(obj, _UDT):
            return obj.get(name)
        if obj is None:
            raise _RuntimeError("在 na 对象上访问字段 .%s" % name)
        raise _RuntimeError("不能访问 .%s（对象类型不支持字段访问）" % name)

    def _ns_member(self, root: str, rest: List[str]) -> Any:
        full = ".".join([root] + rest)
        unsupported = _stdlib.unsupported_error(full)
        if unsupported:
            raise _RuntimeError(unsupported)
        if (root == "strategy" and self.strategy_engine is not None
                and ((len(rest) == 1 and rest[0] in _STRATEGY_STATE)
                 or (len(rest) == 2 and rest[0] in ("opentrades", "closedtrades")))):
            return self.strategy_engine.property(full[len("strategy."):])
        if full in _NS_STATIC:
            return _NS_STATIC[full]
        if root in ("request", "strategy", "library", "import", "export"):
            raise _RuntimeError("不支持 %s.*（不在完整 Pine 引擎支持范围）" % root)
        if full in _NAMED_COLORS:
            return _NAMED_COLORS[full]
        if root == "math" and len(rest) == 1:
            mp = {"pi": math.pi, "e": math.e, "phi": (1.0 + math.sqrt(5.0)) / 2.0,
                  "rphi": (1.0 - math.sqrt(5.0)) / 2.0}
            if rest[0] in mp:
                return mp[rest[0]]
        if root == "barstate" and len(rest) == 1:
            nm = rest[0]
            if nm in ("islast", "islastbar", "islastconfirmedhistory"):
                return self.i == self.n - 1
            if nm == "isfirst":
                return self.i == 0
            if nm in ("isnew", "isconfirmed", "ishistory"):
                return True
            if nm == "isrealtime":
                return False
            if nm == "isintraday":
                return self.tf_seconds < 86400
            if nm == "isdaily":
                return abs(self.tf_seconds - 86400) < 1
            if nm == "isweekly":
                return abs(self.tf_seconds - 604800) < 1
            if nm == "ismonthly":
                return abs(self.tf_seconds - 2592000) < 1
        if root == "timeframe" and len(rest) == 1:
            nm = rest[0]
            sec = self.tf_seconds
            if nm == "isintraday":
                return sec < 86400
            if nm == "isdaily":
                return abs(sec - 86400) < 1
            if nm == "isweekly":
                return abs(sec - 604800) < 1
            if nm == "ismonthly":
                return abs(sec - 2592000) < 1
            if nm == "isseconds":
                return sec < 60
            if nm == "isminutes":
                return 60 <= sec < 3600
            if nm == "ishours":
                return 3600 <= sec < 86400
            if nm == "isdwm":
                return sec >= 86400
            if nm == "multiplier":
                return _tf_period_info(sec)[0]
            if nm == "period":
                return _tf_period_info(sec)[1]
        if root == "syminfo" and len(rest) == 1:
            nm = rest[0]
            if nm == "mintick":
                return self.mintick
            if nm in ("ticker", "tickerid"):
                return self.spec.get("symbol") or self.spec.get("ticker") or ""
            if nm in ("pointvalue", "minmove"):
                return self.mintick
            if nm in ("ticker", "tickerid", "prefix", "currency", "basecurrency", "root",
                      "description", "type", "session", "timezone", "country", "exchange", "stype"):
                return ""
        if root == "color" and len(rest) == 1 and rest[0] in _COLOR_NAMES:
            return _NAMED_COLORS.get("color." + rest[0], "#FFFFFF")
        if root == "ticker" and len(rest) == 1 and rest[0] in ("heikinashi", "renko", "linebreak", "kagi", "pointandfigure"):
            if rest[0] != "heikinashi":
                raise _RuntimeError(_stdlib.unsupported_error("ticker." + rest[0]))
            return "__heikinashi__"
        raise _RuntimeError("不支持的常量或成员：%s" % full)

    # ---- calls
    def _eval_args(self, args: Sequence[Dict[str, Any]], scope: _Scope) -> Tuple[List[Any], Dict[str, Any]]:
        pos: List[Any] = []
        named: Dict[str, Any] = {}
        for a in args:
            v = self._eval(a.get("expr"), scope)
            if a.get("name") is None:
                pos.append(v)
            else:
                named[a["name"]] = v
        return pos, named

    def _eval_call(self, node: Dict[str, Any], scope: _Scope) -> Any:
        callee = node.get("callee")
        args = node.get("args") or []
        chain = _pure_chain(callee)
        if chain is not None:
            root = chain[0]
            full = ".".join(chain)
            if len(chain) == 1:
                if root in self.functions:
                    return self._call_user(root, args, node, scope)
                if full in _BUILTIN_FUNCS:
                    return self._builtin_call(full, args, node, scope)
                raise _RuntimeError("不支持的函数或调用：%s" % full)
            cell = scope.find(root)
            if cell is not None:
                obj: Any = cell.value
                for part in chain[1:-1]:
                    obj = self._udt_get(obj, part)
                pos, named = self._eval_args(args, scope)
                return self._call_method(obj, chain[-1], pos, named)
            if root in self.types:
                if len(chain) == 2 and chain[1] == "new":
                    pos, named = self._eval_args(args, scope)
                    return self._construct(root, pos, named, scope)
                raise _RuntimeError("类型 %s 仅支持 .new(...) 构造" % root)
            if full in _BUILTIN_FUNCS:
                return self._builtin_call(full, args, node, scope)
            raise _RuntimeError("不支持的函数或调用：%s" % full)
        if isinstance(callee, dict) and callee.get("t") == "member":
            obj = self._eval(callee.get("obj"), scope)
            pos, named = self._eval_args(args, scope)
            return self._call_method(obj, callee.get("name") or "", pos, named)
        raise _RuntimeError("不支持的函数或调用")

    def _call_user(self, name: str, args: Sequence[Dict[str, Any]], node: Dict[str, Any],
                   scope: _Scope) -> Any:
        fn = self.functions[name]
        params = fn.get("params") or []
        if len(self.call_stack) >= _MAX_CALL_DEPTH:
            raise _RuntimeError("函数调用递归过深（上限 %d 层）" % _MAX_CALL_DEPTH)
        pos, named = self._eval_args(args, scope)
        if len(pos) > len(params):
            raise _RuntimeError("函数 %s 参数过多（当前 %d 个，最多 %d 个）" % (name, len(pos), len(params)))
        pnames = [p["name"] for p in params]
        for nm in named:
            if nm not in pnames:
                raise _RuntimeError("函数 %s 没有参数 %s" % (name, nm))
        call_scope = _Scope(self.global_scope)
        for i, p in enumerate(params):
            if i < len(pos):
                val = pos[i]
            elif p["name"] in named:
                val = named[p["name"]]
            elif p.get("default") is not None:
                val = self._eval(p["default"], call_scope)
            else:
                raise _RuntimeError("函数 %s 缺少参数 %s" % (name, p["name"]))
            call_scope.vars[p["name"]] = _Var(p["name"], val)
        self.call_stack.append(name)
        try:
            if fn.get("expr_body") is not None:
                return self._eval(fn["expr_body"], call_scope)
            try:
                return self._exec_stmts(fn.get("body") or [], call_scope)
            except _ReturnSignal as returned:
                return returned.value
        finally:
            self.call_stack.pop()

    def _construct(self, type_name: str, pos: List[Any], named: Dict[str, Any],
                   scope: _Scope) -> _UDT:
        tdef = self.types[type_name]
        fields = tdef["fields"]
        if len(pos) > len(fields):
            raise _RuntimeError("类型 %s 构造参数过多（最多 %d 个）" % (type_name, len(fields)))
        fnames = {f["name"] for f in fields}
        for nm in named:
            if nm not in fnames:
                raise _RuntimeError("类型 %s 没有字段 %s" % (type_name, nm))
        values: Dict[str, Any] = {}
        for i, f in enumerate(fields):
            if i < len(pos):
                v = pos[i]
            elif f["name"] in named:
                v = named[f["name"]]
            elif f.get("default") is not None:
                v = self._eval(f["default"], scope)
            else:
                v = None
            values[f["name"]] = v
        return _UDT(type_name, values, [f["name"] for f in fields])

    def _call_method(self, obj: Any, method: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        if isinstance(obj, _Map):
            return self._map_method(obj, method, pos, named)
        if isinstance(obj, _Array):
            return self._array_method(obj, method, pos, named)
        if isinstance(obj, _Label):
            return self._label_method(obj, method, pos, named)
        if isinstance(obj, _Box):
            return self._box_method(obj, method, pos, named)
        if isinstance(obj, _Line):
            return self._line_method(obj, method, pos, named)
        if obj is None:
            raise _RuntimeError("在 na 对象上调用方法 %s()" % method)
        raise _RuntimeError("对象类型不支持方法 %s()" % method)

    def _map_method(self, mp: _Map, method: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        items = mp.items
        if method == "size":
            return len(items)
        if method == "get":
            return items.get(self._arg(pos, named, 0, ("key",)))
        if method == "put":
            key = self._arg(pos, named, 0, ("key",))
            if key is None or isinstance(key, (list, dict, _Array, _Map)):
                raise _RuntimeError("map key 不能为 na/集合/对象")
            items[key] = self._arg(pos, named, 1, ("value",))
            return None
        if method == "remove":
            return items.pop(self._arg(pos, named, 0, ("key",)), None)
        if method == "contains":
            return self._arg(pos, named, 0, ("key",)) in items
        if method == "clear":
            items.clear()
            return None
        if method == "keys":
            return _Array(list(items.keys()), mp.key_type)
        if method == "values":
            return _Array(list(items.values()), mp.value_type)
        if method == "copy":
            return _Map(items, mp.key_type, mp.value_type)
        if method == "update":
            other = self._arg(pos, named, 0, ("map", "other"))
            if not isinstance(other, _Map):
                raise _RuntimeError("map.update 的第一个参数必须为 map")
            items.update(other.items)
            return None
        raise _RuntimeError("map 没有方法 %s" % method)

    def _arg(self, pos: List[Any], named: Dict[str, Any], i: int, names: Sequence[str] = (),
             default: Any = None) -> Any:
        if i < len(pos):
            return pos[i]
        for nm in names:
            if nm in named:
                return named[nm]
        return default

    def _array_method(self, arr: _Array, method: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        items = arr.items
        if method == "size":
            return len(items)
        if method == "get":
            i = _int_cast(self._arg(pos, named, 0, ("index",)))
            if i is None or i < 0 or i >= len(items):
                raise _RuntimeError("数组索引越界：%r（size=%d）" % (i, len(items)))
            return items[i]
        if method == "push":
            items.append(self._arg(pos, named, 0))
            return None
        if method == "pop":
            if not items:
                raise _RuntimeError("空数组不能 pop()")
            return items.pop()
        if method == "unshift":
            items.insert(0, self._arg(pos, named, 0))
            return None
        if method == "shift":
            if not items:
                raise _RuntimeError("空数组不能 shift()")
            return items.pop(0)
        if method == "remove":
            i = _int_cast(self._arg(pos, named, 0, ("index",)))
            if i is None or i < 0 or i >= len(items):
                raise _RuntimeError("数组索引越界：%r（size=%d）" % (i, len(items)))
            return items.pop(i)
        if method == "clear":
            items.clear()
            return None
        if method == "insert":
            i = _int_cast(self._arg(pos, named, 0, ("index",)))
            v = self._arg(pos, named, 1, ("value",))
            if i is None or i < 0 or i > len(items):
                raise _RuntimeError("数组 insert 索引越界：%r（size=%d）" % (i, len(items)))
            items.insert(i, v)
            return None
        if method == "set":
            i = _int_cast(self._arg(pos, named, 0, ("index",)))
            v = self._arg(pos, named, 1, ("value",))
            if i is None or i < 0 or i >= len(items):
                raise _RuntimeError("数组索引越界：%r（size=%d）" % (i, len(items)))
            items[i] = v
            return None
        if method == "last":
            if not items:
                raise _RuntimeError("空数组不能 last()")
            return items[-1]
        if method == "first":
            if not items:
                raise _RuntimeError("空数组不能 first()")
            return items[0]
        if method == "contains":
            v = self._arg(pos, named, 0)
            return any((x is v) or (x == v) for x in items)
        if method == "indexof":
            v = self._arg(pos, named, 0)
            for i, x in enumerate(items):
                if x is v or x == v:
                    return i
            return -1
        if method == "copy":
            return _Array(list(items), arr.elem_type)
        if method == "join":
            sep = self._arg(pos, named, 0, ("separator",), "")
            return str(sep if sep is not None else "").join(_as_text(x) for x in items)
        if method == "reverse":
            items.reverse()
            return None
        if method == "slice":
            start = _int_cast(self._arg(pos, named, 0, ("begin", "from_index")))
            end = _int_cast(self._arg(pos, named, 1, ("end", "to_index"), len(items)))
            if start is None or end is None:
                raise _RuntimeError("array.slice 索引必须为整数")
            if start < 0:
                start = max(0, len(items) + start)
            if end < 0:
                end = max(0, len(items) + end)
            if not (0 <= start <= end <= len(items)):
                raise _RuntimeError("array.slice 索引越界")
            return _Array(items[start:end], arr.elem_type)
        if method == "fill":
            value = self._arg(pos, named, 0, ("value",))
            for i in range(len(items)):
                items[i] = value
            return None
        if method == "range":
            start = _int_cast(self._arg(pos, named, 0, ("from_index", "start"), 0))
            end = _int_cast(self._arg(pos, named, 1, ("to_index", "end"), 0))
            step = _int_cast(self._arg(pos, named, 2, ("step",), 1))
            if start is None or end is None or step is None or step == 0:
                raise _RuntimeError("array.range 参数必须为整数且步长非 0")
            return _Array(range(start, end, step), "int")
        if method in ("sort", "sort_indices"):
            order = _int_cast(self._arg(pos, named, 0, ("order",), 0))
            if order not in (0, 1):
                raise _RuntimeError("array.sort order 仅支持 0(升序)/1(降序)")
            pairs = [(i, v) for i, v in enumerate(items) if _valid_num(v)]
            pairs.sort(key=lambda iv: float(iv[1]), reverse=order == 1)
            if method == "sort":
                items[:] = [v for _i, v in pairs] + [v for v in items if not _valid_num(v)]
                return None
            return _Array([i for i, _v in pairs], "int")
        if method in ("binary_search_left", "binary_search_right"):
            import bisect as _bisect
            target = _num(self._arg(pos, named, 0, ("value", "key")))
            nums = [float(v) for v in items if _valid_num(v)]
            if target is None:
                raise _RuntimeError("array.binary_search 仅支持数值数组")
            fn = _bisect.bisect_left if method.endswith("left") else _bisect.bisect_right
            return fn(nums, target)
        if method in ("avg", "sum", "min", "max", "median", "variance", "stdev",
                      "percentile_linear_interpolation", "percentile_nearest_rank", "mode"):
            nums = [float(v) for v in items if _valid_num(v)]
            if method in ("percentile_linear_interpolation", "percentile_nearest_rank"):
                pct = _num(self._arg(pos, named, 0, ("percentage", "percentile")))
                if pct is None or not nums:
                    return None
                pct = max(0.0, min(100.0, pct))
                values = sorted(nums)
                if method.endswith("nearest_rank"):
                    return values[max(0, min(len(values) - 1, int(math.ceil(pct / 100.0 * len(values))) - 1))]
                at = pct / 100.0 * (len(values) - 1)
                lo, hi = int(math.floor(at)), int(math.ceil(at))
                return values[lo] + (values[hi] - values[lo]) * (at - lo)
            biased = _as_truthy(self._arg(pos, named, 0, ("biased",), True)) if method in ("variance", "stdev") else True
            if not nums:
                return None
            if method == "avg":
                return sum(nums) / len(nums)
            if method == "sum":
                return sum(nums)
            if method == "min":
                return min(nums)
            if method == "max":
                return max(nums)
            values = sorted(nums)
            if method == "median":
                mid = len(values) // 2
                return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2.0
            if method == "mode":
                counts: Dict[float, int] = {}
                for value in values:
                    counts[value] = counts.get(value, 0) + 1
                best = max(counts.values())
                return min(k for k, count in counts.items() if count == best)
            mean = sum(nums) / len(nums)
            denom = len(nums) if biased else max(1, len(nums) - 1)
            variance = sum((x - mean) ** 2 for x in nums) / denom
            return math.sqrt(variance) if method == "stdev" else variance
        raise _RuntimeError("array 没有方法 %s" % method)

    def _label_method(self, lb: _Label, method: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        if method == "delete":
            lb.deleted = True
            return None
        if method == "get_x":
            return _as_x(lb.x)
        if method == "get_y":
            return _as_y(lb.y)
        if method == "get_text":
            return lb.text
        if method == "get_textcolor":
            return lb.textcolor
        if method == "get_color":
            return lb.color
        if method == "get_style":
            return lb.style
        if method == "get_size":
            return lb.size
        if method == "get_tooltip":
            return lb.tooltip
        if method == "set_x":
            lb.x = self._arg(pos, named, 0, ("x",))
            return lb
        if method == "set_y":
            lb.y = self._arg(pos, named, 0, ("y",))
            return lb
        if method == "set_xy":
            lb.x = self._arg(pos, named, 0, ("x",))
            lb.y = self._arg(pos, named, 1, ("y",))
            return lb
        if method == "set_text":
            lb.text = _as_text(self._arg(pos, named, 0, ("text",)))
            return lb
        if method == "set_textcolor":
            lb.textcolor = _as_color(self._arg(pos, named, 0, ("textcolor", "color")))
            return lb
        if method == "set_color":
            lb.color = _as_color(self._arg(pos, named, 0, ("color",)))
            return lb
        if method == "set_style":
            lb.style = _as_text(self._arg(pos, named, 0, ("style",)))
            return lb
        if method == "set_size":
            lb.size = _as_text(self._arg(pos, named, 0, ("size",)))
            return lb
        if method == "set_tooltip":
            lb.tooltip = _as_text(self._arg(pos, named, 0, ("tooltip",)))
            return lb
        if method == "set_textalign":
            lb.textalign = _as_text(self._arg(pos, named, 0, ("textalign", "align")))
            return lb
        if method == "copy":
            import copy as _copy
            new = _copy.copy(lb)
            new.deleted = False
            self.labels.append(new)
            return new
        raise _RuntimeError("label 没有方法 %s" % method)

    def _box_method(self, bx: _Box, method: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        if method == "delete":
            bx.deleted = True
            return None
        if method == "get_bottom":
            return _as_y(bx.bottom)
        if method == "get_top":
            return _as_y(bx.top)
        if method == "get_left":
            return _as_x(bx.left)
        if method == "get_right":
            return _as_x(bx.right)
        if method == "get_bgcolor":
            return bx.bgcolor
        if method == "get_border_color":
            return bx.border_color
        if method == "get_border_width":
            return bx.border_width
        if method == "get_text":
            return bx.text
        if method == "get_text_color":
            return bx.text_color
        if method == "get_text_size":
            return bx.text_size
        if method == "get_text_halign":
            return bx.text_halign
        if method == "set_right":
            bx.right = self._arg(pos, named, 0, ("right", "x"))
            return bx
        if method == "set_left":
            bx.left = self._arg(pos, named, 0, ("left", "x"))
            return bx
        if method == "set_top":
            bx.top = self._arg(pos, named, 0, ("top", "y"))
            return bx
        if method == "set_bottom":
            bx.bottom = self._arg(pos, named, 0, ("bottom", "y"))
            return bx
        if method == "set_bgcolor":
            bx.bgcolor = _as_color(self._arg(pos, named, 0, ("bgcolor", "color")))
            return bx
        if method == "set_border_color":
            bx.border_color = _as_color(self._arg(pos, named, 0, ("border_color", "color")))
            return bx
        if method == "set_border_width":
            w = _num(self._arg(pos, named, 0, ("border_width", "width")))
            if w is not None:
                bx.border_width = w
            return bx
        if method == "set_border_style":
            bx.border_style = _as_text(self._arg(pos, named, 0, ("border_style", "style")))
            return bx
        if method == "set_text":
            bx.text = _as_text(self._arg(pos, named, 0, ("text",)))
            return bx
        if method == "set_text_color":
            bx.text_color = _as_color(self._arg(pos, named, 0, ("text_color", "color")))
            return bx
        if method == "set_text_size":
            bx.text_size = _as_text(self._arg(pos, named, 0, ("text_size", "size")))
            return bx
        if method == "set_text_halign":
            bx.text_halign = _as_text(self._arg(pos, named, 0, ("text_halign", "halign")))
            return bx
        if method == "set_text_valign":
            bx.text_valign = _as_text(self._arg(pos, named, 0, ("text_valign", "valign")))
            return bx
        if method == "set_extend":
            bx.extend = _as_text(self._arg(pos, named, 0, ("extend",)))
            return bx
        if method == "set_xloc":
            return bx
        if method == "copy":
            import copy as _copy
            new = _copy.copy(bx)
            new.deleted = False
            self.boxes.append(new)
            return new
        raise _RuntimeError("box 没有方法 %s" % method)

    def _line_method(self, ln: _Line, method: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        if method == "delete":
            ln.deleted = True
            return None
        if method == "get_x1":
            return _as_x(ln.x1)
        if method == "get_y1":
            return _as_y(ln.y1)
        if method == "get_x2":
            return _as_x(ln.x2)
        if method == "get_y2":
            return _as_y(ln.y2)
        if method == "get_color":
            return ln.color
        if method == "get_style":
            return ln.style
        if method == "get_width":
            return ln.width
        if method == "set_x1":
            ln.x1 = self._arg(pos, named, 0, ("x", "x1"))
            return ln
        if method == "set_y1":
            ln.y1 = self._arg(pos, named, 0, ("y", "y1"))
            return ln
        if method == "set_x2":
            ln.x2 = self._arg(pos, named, 0, ("x", "x2"))
            return ln
        if method == "set_y2":
            ln.y2 = self._arg(pos, named, 0, ("y", "y2"))
            return ln
        if method == "set_xy1":
            ln.x1 = self._arg(pos, named, 0, ("x", "x1"))
            ln.y1 = self._arg(pos, named, 1, ("y", "y1"))
            return ln
        if method == "set_xy2":
            ln.x2 = self._arg(pos, named, 0, ("x", "x2"))
            ln.y2 = self._arg(pos, named, 1, ("y", "y2"))
            return ln
        if method == "set_color":
            ln.color = _as_color(self._arg(pos, named, 0, ("color",)))
            return ln
        if method == "set_style":
            ln.style = _as_text(self._arg(pos, named, 0, ("style",)))
            return ln
        if method == "set_width":
            w = _num(self._arg(pos, named, 0, ("width",)))
            if w is not None:
                ln.width = w
            return ln
        if method == "set_extend":
            ln.extend = _as_text(self._arg(pos, named, 0, ("extend",)))
            return ln
        if method == "set_xloc":
            return ln
        if method == "copy":
            import copy as _copy
            new = _copy.copy(ln)
            new.deleted = False
            self.lines.append(new)
            return new
        raise _RuntimeError("line 没有方法 %s" % method)

    # ---- builtins
    def _builtin_call(self, full: str, args: Sequence[Dict[str, Any]], node: Dict[str, Any],
                      scope: _Scope) -> Any:
        unsupported = _stdlib.unsupported_error(full)
        if unsupported:
            raise _RuntimeError(unsupported)
        if full in ("indicator", "strategy", "alertcondition", "alert", "plotchar", "plotarrow", "fill"):
            return None
        if full.startswith("input."):
            return self._input_value(node)
        if full.startswith("ta."):
            return self._ta_eval(full, node, scope)
        if full == "request.security":
            return self._request_eval(node, scope)
        if full.startswith("strategy."):
            if self.strategy_engine is None:
                raise _RuntimeError("使用 strategy.* 前必须声明 strategy(...)")
            pos, named = self._eval_args(args, scope)
            return self.strategy_engine.call(full[len("strategy."):], pos, named)
        pos, named = self._eval_args(args, scope)
        if full == "plot":
            idx = node.get("plot_index")
            if isinstance(idx, int) and 0 <= idx < len(self.plot_values):
                sv = pos[0] if pos else named.get("series")
                self.plot_values[idx][self.i] = _plot_num(sv)
            return None
        if full == "plotshape":
            idx = node.get("plotshape_index")
            if isinstance(idx, int) and 0 <= idx < len(self.plotshapes):
                ps = self.plotshapes[idx]
                v = self._bind_values(pos, named, _PLOTSHAPE_POSITIONAL)
                ps["series"][self.i] = _as_truthy(v.get("series"))
                if "title" in v and isinstance(v["title"], str) and v["title"].strip():
                    ps["title"] = v["title"].strip()
                for key in ("style", "location", "size"):
                    if key in v and v[key] is not None:
                        ps[key] = _as_text(v[key])
                if "color" in v:
                    ps["color"] = _as_color(v["color"])
                if "offset" in v and v["offset"] is not None:
                    off = _int_cast(v["offset"])
                    if off is not None:
                        ps["offset"] = off
            return None
        if full == "bgcolor":
            cv = pos[0] if pos else named.get("color")
            c = _as_color(cv)
            if c is not None:
                self.bgcolor[self.i] = c
            return None
        if full == "label.new":
            v = self._bind_values(pos, named, _DRAW_POSITIONAL["label.new"])
            lb = _Label()
            lb.x = v.get("x")
            lb.y = v.get("y")
            lb.text = _as_text(v.get("text"))
            lb.color = _as_color(v.get("color")) if "color" in v else _DEFAULT_LABEL_COLOR
            lb.style = _as_text(v.get("style")) if v.get("style") is not None else "label_down"
            lb.textcolor = _as_color(v.get("textcolor")) if "textcolor" in v else "#FFFFFF"
            lb.size = _as_text(v.get("size")) if v.get("size") is not None else "normal"
            lb.tooltip = _as_text(v.get("tooltip"))
            lb.textalign = _as_text(v.get("textalign")) if v.get("textalign") is not None else "center"
            if len(self.labels) >= self.max_labels:
                raise _RuntimeError("label 数量超过安全上限（%d）" % self.max_labels)
            self.labels.append(lb)
            return lb
        if full == "box.new":
            v = self._bind_values(pos, named, _DRAW_POSITIONAL["box.new"])
            bx = _Box()
            bx.left = v.get("left")
            bx.top = v.get("top")
            bx.right = v.get("right")
            bx.bottom = v.get("bottom")
            bx.border_color = _as_color(v.get("border_color")) if "border_color" in v else _DEFAULT_LABEL_COLOR
            bw = _num(v.get("border_width"))
            bx.border_width = bw if bw is not None else 1.0
            bx.border_style = _as_text(v.get("border_style")) if v.get("border_style") is not None else "solid"
            bx.bgcolor = _as_color(v.get("bgcolor"))
            bx.text = _as_text(v.get("text"))
            bx.text_size = _as_text(v.get("text_size")) if v.get("text_size") is not None else "auto"
            bx.text_color = _as_color(v.get("text_color")) if "text_color" in v else None
            bx.text_halign = _as_text(v.get("text_halign")) if v.get("text_halign") is not None else "center"
            bx.text_valign = _as_text(v.get("text_valign")) if v.get("text_valign") is not None else "center"
            bx.extend = _as_text(v.get("extend")) if v.get("extend") is not None else "none"
            if len(self.boxes) >= self.max_boxes:
                raise _RuntimeError("box 数量超过安全上限（%d）" % self.max_boxes)
            self.boxes.append(bx)
            return bx
        if full == "line.new":
            v = self._bind_values(pos, named, _DRAW_POSITIONAL["line.new"])
            ln = _Line()
            ln.x1 = v.get("x1")
            ln.y1 = v.get("y1")
            ln.x2 = v.get("x2")
            ln.y2 = v.get("y2")
            ln.color = _as_color(v.get("color")) if "color" in v else _DEFAULT_LABEL_COLOR
            ln.style = _as_text(v.get("style")) if v.get("style") is not None else "solid"
            w = _num(v.get("width"))
            ln.width = w if w is not None else 1.0
            ln.extend = _as_text(v.get("extend")) if v.get("extend") is not None else "none"
            if len(self.lines) >= self.max_lines:
                raise _RuntimeError("line 数量超过安全上限（%d）" % self.max_lines)
            self.lines.append(ln)
            return ln
        if full == "table.new":
            v = self._bind_values(pos, named, _DRAW_POSITIONAL["table.new"])
            tb = _Table()
            tb.position = _as_text(v.get("position")) or "top_right"
            tb.columns = _int_cast(v.get("columns")) or 0
            tb.rows = _int_cast(v.get("rows")) or 0
            if tb.columns < 1 or tb.rows < 1 or tb.columns > 1000 or tb.rows > 1000:
                raise _RuntimeError("table.new 的 columns/rows 必须为 1–1000 的整数")
            tb.bgcolor = _as_color(v.get("bgcolor"))
            tb.border_color = _as_color(v.get("border_color"))
            bw = _num(v.get("border_width"))
            tb.border_width = bw if bw is not None else 1.0
            tb.frame_color = _as_color(v.get("frame_color"))
            fw = _num(v.get("frame_width"))
            tb.frame_width = fw if fw is not None else 1.0
            self.tables.append(tb)
            return tb
        if full == "table.cell":
            return self._table_cell(pos, named)
        if full == "table.merge_cells":
            return self._table_merge(pos, named)
        if full.startswith("table.set_"):
            return self._table_set(full, pos, named)
        if full == "table.clear":
            tb = pos[0] if pos else named.get("table_id")
            if isinstance(tb, _Table):
                if len(pos) >= 5:
                    sc, sr, ec, er = (_int_cast(x) for x in pos[1:5])
                    for key in list(tb.cells.keys()):
                        if None not in (sc, sr, ec, er) and sc <= key[0] <= ec and sr <= key[1] <= er:  # type: ignore[operator]
                            tb.cells.pop(key, None)
                else:
                    tb.cells.clear()
            return None
        if full == "array.new":
            targs = node.get("type_args") or []
            et = targs[0] if targs else None
            if pos:
                size = _int_cast(pos[0])
                if size is None or size < 0:
                    raise _RuntimeError("array.new 的 size 必须为非负整数")
                init = pos[1] if len(pos) > 1 else None
                return _Array([init] * size, et)
            return _Array([], et)
        if full == "array.from":
            return _Array(list(pos), None)
        if full.startswith("array.new_"):
            elem = full.split("new_", 1)[1]
            size = _int_cast(pos[0]) if pos else 0
            if size is None or size < 0:
                raise _RuntimeError("%s 的 size 必须为非负整数" % full)
            initial = pos[1] if len(pos) > 1 else None
            if elem == "int" and initial is None:
                initial = 0
            if elem == "float" and initial is None:
                initial = 0.0
            if elem == "bool" and initial is None:
                initial = False
            if elem == "string" and initial is None:
                initial = ""
            return _Array([initial] * size, elem)
        if full.startswith("array."):
            fn = full.split(".", 1)[1]
            if fn == "range":
                return self._array_method(_Array([], "int"), "range", pos, named)
            if not pos or not isinstance(pos[0], _Array):
                raise _RuntimeError("array.%s 的第一个参数必须为数组" % fn)
            return self._array_method(pos[0], fn, pos[1:], named)
        if full == "map.new":
            targs = node.get("type_args") or []
            return _Map({}, targs[0] if targs else None, targs[1] if len(targs) > 1 else None)
        if full == "map.from":
            if not pos:
                return _Map()
            if len(pos) == 2 and all(isinstance(x, _Array) for x in pos):
                keys, values = pos[0].items, pos[1].items
                if len(keys) != len(values):
                    raise _RuntimeError("map.from keys/values 长度必须一致")
                return _Map(dict(zip(keys, values)))
            if len(pos) % 2:
                raise _RuntimeError("map.from 需要 key/value 成对参数")
            return _Map({pos[i]: pos[i + 1] for i in range(0, len(pos), 2)})
        if full.startswith("map."):
            fn = full.split(".", 1)[1]
            if not pos or not isinstance(pos[0], _Map):
                raise _RuntimeError("map.%s 的第一个参数必须为 map" % fn)
            return self._map_method(pos[0], fn, pos[1:], named)
        if full == "nz":
            x = pos[0] if pos else named.get("source", named.get("x"))
            fb = pos[1] if len(pos) > 1 else named.get("replacement", named.get("fallback", 0))
            return x if x is not None else (0 if fb is None and len(pos) < 2 and "replacement" not in named and "fallback" not in named else fb)
        if full == "na":
            return (pos[0] if pos else named.get("x")) is None
        if full == "fixnan":
            return pos[0] if pos else None
        if full == "int":
            return _int_cast(pos[0] if pos else None)
        if full == "float":
            v = pos[0] if pos else None
            if _valid_num(v):
                return float(v)
            if isinstance(v, str):
                try:
                    f = float(v.strip())
                    return f if math.isfinite(f) else None
                except Exception:
                    return None
            return None
        if full == "bool":
            return _as_truthy(pos[0] if pos else None) if not (pos and pos[0] is None) else False
        if full == "string":
            return self._str_tostring(pos[0] if pos else None, None)
        if full == "color":
            return _as_color(pos[0] if pos else None)
        if full == "color.new":
            base = pos[0] if pos else named.get("color")
            transp = pos[1] if len(pos) > 1 else named.get("transp", 0)
            return _make_color_new(base, transp)
        if full == "color.rgb":
            r = _int_cast(self._arg(pos, named, 0, ("red",)))
            g = _int_cast(self._arg(pos, named, 1, ("green",)))
            b = _int_cast(self._arg(pos, named, 2, ("blue",)))
            transp = self._arg(pos, named, 3, ("transp",), 0)
            if r is None or g is None or b is None:
                return None
            return _make_color_new(_fmt_rgba(r, g, b, 255), transp)
        if full == "color.from_gradient":
            bottom = _parse_rgba(pos[0] if pos else None)
            top = _parse_rgba(pos[1] if len(pos) > 1 else None)
            value = _num(pos[2] if len(pos) > 2 else None)
            if bottom is None or top is None or value is None:
                return None
            t = max(0.0, min(1.0, value))
            return _fmt_rgba(*(int(round(bottom[i] + (top[i] - bottom[i]) * t)) for i in range(4)))
        if full == "timeframe.in_seconds":
            tf = pos[0] if pos else named.get("timeframe")
            sec = self._tf_seconds_of(tf)
            return int(round(sec)) if sec is not None else None
        if full == "timeframe.change":
            return self._tf_change(pos[0] if pos else named.get("timeframe"))
        if full == "ticker.new":
            sym = _as_text(self._arg(pos, named, 0, ("symbol", "tickerid")))
            prefix = _as_text(self._arg(pos, named, 1, ("prefix",), ""))
            currency = _as_text(self._arg(pos, named, 2, ("currency",), ""))
            if not sym:
                return ""
            return (prefix + ":" if prefix else "") + sym + ((":" + currency) if currency else "")
        if full == "ticker.modify":
            return _as_text(self._arg(pos, named, 0, ("tickerid",)))
        if full.startswith("math.") and full == "math.sum":
            value = pos[0] if pos else named.get("source")
            if isinstance(value, _Array):
                nums = [_num(v) for v in value.items]
                return sum(v for v in nums if v is not None)
            if isinstance(value, (list, tuple)):
                return sum(_num(v) for v in value if _num(v) is not None)
            raise _RuntimeError("math.sum 当前仅支持 array（source/length 形式 unsupported）")
        if full.startswith("math."):
            return self._math_call(full[5:], pos, named)
        if full.startswith("str."):
            return self._str_call(full[4:], pos, named)
        raise _RuntimeError("不支持的函数或调用：%s" % full)

    def _bind_values(self, pos: Sequence[Any], named: Dict[str, Any], order: Sequence[str]) -> Dict[str, Any]:
        vals: Dict[str, Any] = {}
        for i, v in enumerate(pos):
            if i < len(order):
                vals[order[i]] = v
        vals.update(named)
        return vals

    # ---- offline request.security -------------------------------------------
    def _request_eval(self, node: Dict[str, Any], scope: _Scope) -> Any:
        if self.request_context is None:
            raise _RuntimeError("request.security 需要离线行情上下文（request_data/markets）")
        args = node.get("args") or []
        symbol = self._ta_arg(args, 0, ("symbol",), scope, "")
        timeframe = self._ta_arg(args, 1, ("timeframe",), scope, "")
        expr_node = self._ta_arg_node(args, 2, ("expression",))
        lookahead_value = self._ta_arg(args, 3, ("lookahead",), scope, "barmerge.lookahead_off")
        gaps_value = self._ta_arg(args, 4, ("gaps",), scope, "barmerge.gaps_off")
        if lookahead_value not in ("barmerge.lookahead_on", "barmerge.lookahead_off"):
            raise _RuntimeError("request.security lookahead 必须为 barmerge.lookahead_on/off")
        if gaps_value not in ("barmerge.gaps_on", "barmerge.gaps_off"):
            raise _RuntimeError("request.security gaps 必须为 barmerge.gaps_on/off")
        if expr_node is None:
            raise _RuntimeError("request.security 缺少 expression 参数")
        lookahead = str(lookahead_value).endswith("lookahead_on")
        gaps = str(gaps_value).endswith("gaps_on")
        if lookahead:
            self.request_lookahead_warning = True
        key = (id(expr_node), str(symbol), str(timeframe), lookahead, gaps)
        arr = self.request_cache.get(key)
        if arr is None:
            if self.request_context is None:
                raise _RuntimeError("request.security 缺少离线行情")
            _sym, _sec, source = self.request_context.resolve(symbol, timeframe)
            current_symbol = str(symbol or "").strip()
            same_chart = (not self.request_context.has_external_symbol(current_symbol)
                          and (not current_symbol or current_symbol == str(self.request_context.symbol))
                          and abs(_sec - self.request_context.chart_seconds) < 1e-9)
            aligned = source if same_chart else _stdlib.align_series(
                source, self.request_context.chart_times, _sec, lookahead=lookahead, gaps=gaps)
            arr = self._request_expression_series(expr_node, aligned, scope)
            self.request_cache[key] = arr
        return arr[self.i] if 0 <= self.i < len(arr) else None

    def _request_expression_series(self, node: Dict[str, Any], arrays: Dict[str, List[Optional[float]]],
                                   scope: _Scope) -> List[Optional[float]]:
        """在已对齐的请求序列上安全求值常用表达式；拒绝嵌套 request/用户函数/绘图。"""
        t = node.get("t")
        n = len(self.request_context.chart_times)
        if t in ("num", "bool", "str", "color"):
            value = self._eval(node, scope)
            return [value] * n
        if t == "na":
            return [None] * n
        if t == "name":
            name = node.get("name") or ""
            if name in arrays:
                return list(arrays[name])
            cell = scope.find(name)
            if cell is not None:
                return [cell.value] * n
            if name == "bar_index":
                return [float(i) for i in range(n)]
            raise _RuntimeError("request.security expression 不支持变量/序列：%s" % name)
        if t == "hist":
            base = self._request_expression_series(node.get("base"), arrays, scope)
            offset = _int_cast(self._eval(node.get("idx"), scope))
            if offset is None or offset < 0:
                raise _RuntimeError("request.security 历史偏移必须为非负整数")
            return ([None] * offset + base[:max(0, n - offset)])[:n]
        if t == "unary":
            vals = self._request_expression_series(node.get("e"), arrays, scope)
            return [None if not _valid_num(v) else (float(v) if node.get("op") == "+" else -float(v)) for v in vals]
        if t == "not":
            return [not _as_truthy(v) for v in self._request_expression_series(node.get("e"), arrays, scope)]
        if t == "bin":
            left = self._request_expression_series(node.get("l"), arrays, scope)
            right = self._request_expression_series(node.get("r"), arrays, scope)
            return [self._bin(node.get("op"), a, b) for a, b in zip(left, right)]
        if t == "cmp":
            left = self._request_expression_series(node.get("l"), arrays, scope)
            right = self._request_expression_series(node.get("r"), arrays, scope)
            return [self._cmp(node.get("op"), a, b) for a, b in zip(left, right)]
        if t in ("and", "or"):
            left = self._request_expression_series(node.get("l"), arrays, scope)
            if t == "and":
                return [_as_truthy(a) and _as_truthy(b) for a, b in zip(left, self._request_expression_series(node.get("r"), arrays, scope))]
            return [_as_truthy(a) or _as_truthy(b) for a, b in zip(left, self._request_expression_series(node.get("r"), arrays, scope))]
        if t == "tern":
            cond = self._request_expression_series(node.get("c"), arrays, scope)
            yes = self._request_expression_series(node.get("a"), arrays, scope)
            no = self._request_expression_series(node.get("b"), arrays, scope)
            return [a if _as_truthy(c) else b for c, a, b in zip(cond, yes, no)]
        if t == "member":
            chain = _pure_chain(node)
            if chain and chain[0] in ("math", "syminfo", "color", "format", "barmerge"):
                value = self._ns_member(chain[0], chain[1:])
                return [value] * n
            raise _RuntimeError("request.security expression 不支持动态对象成员")
        if t == "call":
            chain = _pure_chain(node.get("callee"))
            full = ".".join(chain) if chain else ""
            if full.startswith("request."):
                raise _RuntimeError("request.security 不支持嵌套动态 request")
            if full.startswith("ta."):
                return self._request_ta_call(full, node, arrays, scope)
            if full.startswith("math."):
                values = [self._request_expression_series(a.get("expr"), arrays, scope) for a in node.get("args") or []]
                out: List[Optional[float]] = []
                for i in range(n):
                    pos = [v[i] if i < len(v) else None for v in values]
                    if full == "math.sum":
                        out.append(sum(_num(x) for x in pos if _num(x) is not None))
                    else:
                        out.append(_plot_num(self._math_call(full[5:], pos, {})))
                return out
            raise _RuntimeError("request.security expression 不支持调用：%s" % full)
        raise _RuntimeError("request.security expression 不支持语法节点：%s" % t)

    def _request_ta_call(self, full: str, node: Dict[str, Any], arrays: Dict[str, List[Optional[float]]],
                         scope: _Scope) -> List[Optional[float]]:
        fn = full[3:]
        args = node.get("args") or []
        if fn in ("atr", "tr"):
            if fn == "tr":
                return _ta_tr(arrays["high"], arrays["low"], arrays["close"])
            length = _int_cast(self._eval(args[0]["expr"], scope)) if args else None
            return _ta_atr(arrays["high"], arrays["low"], arrays["close"], length) if length else [None] * len(arrays["time"])
        src = self._request_expression_series(args[0]["expr"], arrays, scope) if args else []
        length = _int_cast(self._eval(args[1]["expr"], scope)) if len(args) > 1 else 1
        if fn == "cum":
            return _ta_cum(src)
        if fn in ("crossover", "crossunder", "cross"):
            other = self._request_expression_series(args[1]["expr"], arrays, scope)
            out = []
            for i in range(len(src)):
                if i == 0 or not all(_valid_num(v) for v in (src[i], other[i], src[i - 1], other[i - 1])):
                    out.append(False)
                    continue
                up = float(src[i - 1]) <= float(other[i - 1]) and float(src[i]) > float(other[i])
                dn = float(src[i - 1]) >= float(other[i - 1]) and float(src[i]) < float(other[i])
                out.append(up if fn == "crossover" else dn if fn == "crossunder" else up or dn)
            return out
        if not length or length < 1:
            return [None] * len(src)
        mapping = {
            "sma": _ta_sma, "ema": _ta_ema, "rma": _ta_rma, "wma": _ta_wma,
            "highest": _ta_highest, "lowest": _ta_lowest, "stdev": _ta_stdev,
            "change": _ta_change, "roc": _ta_roc, "rsi": _ta_rsi,
            "vwma": None, "alma": None, "swma": None, "mom": None, "wpr": None,
            "cmo": None, "cci": None,
        }
        if fn == "highestbars":
            return _ta_highestbars(src, length)
        if fn == "lowestbars":
            return _ta_lowestbars(src, length)
        function = mapping.get(fn)
        if function is not None:
            return function(src, length)
        raise _RuntimeError("request.security expression 暂不支持 ta.%s" % fn)

    def _input_value(self, node: Dict[str, Any]) -> Any:
        idx = node.get("input_index")
        if not isinstance(idx, int) or idx < 0 or idx >= len(self.inputs):
            return None
        meta = self.inputs[idx]
        typ = meta.get("type")
        default = meta.get("default")
        override = self.input_values[idx] if idx < len(self.input_values) else _MISSING
        if typ == "source":
            name = default
            if override is not _MISSING and isinstance(override, str) and override in _BUILTIN_NAME_TYPES:
                name = override
            if isinstance(name, str):
                if name in self.series:
                    return self.series[name][self.i]
                if name == "bar_index":
                    return self.i
            return None
        if override is _MISSING or override is None:
            return default
        if typ == "int":
            if isinstance(override, bool) or not isinstance(override, (int, float)):
                return default
            if isinstance(override, float) and (not math.isfinite(override) or not override.is_integer()):
                return default
            v = int(override)
            if "min" in meta and v < meta["min"]:
                v = meta["min"]
            if "max" in meta and v > meta["max"]:
                v = meta["max"]
            return v
        if typ == "float":
            if isinstance(override, bool) or not isinstance(override, (int, float)) or not math.isfinite(float(override)):
                return default
            v = float(override)
            if "min" in meta and v < meta["min"]:
                v = meta["min"]
            if "max" in meta and v > meta["max"]:
                v = meta["max"]
            return v
        if typ in ("timeframe", "symbol", "text_area", "price"):
            value_kind = "string" if typ != "price" else "float"
            if override is not _MISSING and override is not None:
                if value_kind == "string" and isinstance(override, str):
                    if not meta.get("options") or override in meta["options"]:
                        return override
                if value_kind == "float" and isinstance(override, (int, float)) and not isinstance(override, bool):
                    value = float(override)
                    if math.isfinite(value):
                        return value
            return default
        if typ == "bool":
            return override if isinstance(override, bool) else default
        if typ == "string":
            if not isinstance(override, str):
                return default
            opts = meta.get("options")
            if opts and override not in opts:
                return default
            return override
        if typ == "color":
            c = _as_color(override) if isinstance(override, str) else None
            return c if c is not None else default
        return default

    # ---- table helpers
    def _table_cell(self, pos: List[Any], named: Dict[str, Any]) -> None:
        tb = pos[0] if pos else named.get("table_id")
        if not isinstance(tb, _Table):
            raise _RuntimeError("table.cell 的第一个参数必须为 table 对象")
        col = _int_cast(pos[1] if len(pos) > 1 else named.get("column"))
        row = _int_cast(pos[2] if len(pos) > 2 else named.get("row"))
        if col is None or row is None:
            raise _RuntimeError("table.cell 的 column/row 必须为整数")
        if col < 0 or col >= tb.columns or row < 0 or row >= tb.rows:
            raise _RuntimeError("table.cell 坐标越界：(%r,%r)（表 %dx%d）" % (col, row, tb.columns, tb.rows))
        key = (col, row)
        existing = tb.cells.get(key)
        if existing is None:
            cell: Dict[str, Any] = {"column": col, "row": row, "text": "", "text_color": None,
                                    "bgcolor": None, "text_size": "normal", "text_halign": "center"}
        else:
            cell = dict(existing)
        rest = _DRAW_POSITIONAL["table.cell"][4:]
        v = self._bind_values(pos[4:] if len(pos) > 4 else [], named, rest)
        if "text" in v or "text" in named or len(pos) > 3:
            cell["text"] = _as_text(pos[3] if len(pos) > 3 else named.get("text"))
        if "text_color" in v:
            cell["text_color"] = _as_color(v["text_color"])
        if "bgcolor" in v:
            cell["bgcolor"] = _as_color(v["bgcolor"])
        if "text_size" in v and v["text_size"] is not None:
            cell["text_size"] = _as_text(v["text_size"])
        if "text_halign" in v and v["text_halign"] is not None:
            cell["text_halign"] = _as_text(v["text_halign"])
        tb.cells[key] = cell

    def _table_merge(self, pos: List[Any], named: Dict[str, Any]) -> None:
        tb = pos[0] if pos else named.get("table_id")
        if not isinstance(tb, _Table):
            raise _RuntimeError("table.merge_cells 的第一个参数必须为 table 对象")
        vals = [_int_cast(v) for v in pos[1:5]]
        if len(vals) < 4:
            vals += [_int_cast(named.get(k)) for k in ("start_col", "start_row", "end_col", "end_row")][len(vals):]
        if any(v is None for v in vals) or len(vals) < 4:
            raise _RuntimeError("table.merge_cells 的列/行参数必须为整数")
        sc, sr, ec, er = vals[0], vals[1], vals[2], vals[3]
        if not (0 <= sc <= ec < tb.columns and 0 <= sr <= er < tb.rows):
            raise _RuntimeError("table.merge_cells 坐标越界")
        tb.merges.append({"start_col": sc, "start_row": sr, "end_col": ec, "end_row": er})

    def _table_set(self, full: str, pos: List[Any], named: Dict[str, Any]) -> None:
        tb = pos[0] if pos else named.get("table_id")
        if not isinstance(tb, _Table):
            raise _RuntimeError("%s 的第一个参数必须为 table 对象" % full)
        val = pos[1] if len(pos) > 1 else None
        key = full.split(".set_", 1)[1]
        if key == "bgcolor":
            tb.bgcolor = _as_color(val)
        elif key == "border_color":
            tb.border_color = _as_color(val)
        elif key == "border_width":
            n = _num(val)
            if n is not None:
                tb.border_width = n
        elif key == "frame_color":
            tb.frame_color = _as_color(val)
        elif key == "frame_width":
            n = _num(val)
            if n is not None:
                tb.frame_width = n
        elif key == "position":
            tb.position = _as_text(val)
        return None

    # ---- math / str
    def _math_call(self, fn: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        vals = [_num(v) for v in pos]
        if fn in ("max", "min"):
            if len(vals) < 2 or any(v is None for v in vals):
                return None
            return max(vals) if fn == "max" else min(vals)  # type: ignore[type-var]
        if fn == "avg":
            if not vals or any(v is None for v in vals):
                return None
            return sum(vals) / len(vals)  # type: ignore[arg-type]
        if not vals or vals[0] is None:
            return None
        x = vals[0]
        try:
            if fn == "abs":
                return abs(x)
            if fn == "ceil":
                return float(math.ceil(x))
            if fn == "floor":
                return float(math.floor(x))
            if fn == "round":
                prec = _int_cast(vals[1]) if len(vals) > 1 and vals[1] is not None else 0
                if prec is None:
                    return None
                f = 10.0 ** prec
                return _round_half_away(x * f) / f
            if fn == "sqrt":
                return math.sqrt(x) if x >= 0 else None
            if fn == "pow":
                if len(vals) < 2 or vals[1] is None:
                    return None
                r = math.pow(x, vals[1])
                return r if math.isfinite(r) else None
            if fn == "log":
                return math.log(x) if x > 0 else None
            if fn == "log10":
                return math.log10(x) if x > 0 else None
            if fn == "log2":
                return math.log2(x) if x > 0 else None
            if fn == "exp":
                r = math.exp(x)
                return r if math.isfinite(r) else None
            if fn == "sign":
                return 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)
            if fn == "todegrees":
                return math.degrees(x)
            if fn == "toradians":
                return math.radians(x)
        except (ValueError, OverflowError, ZeroDivisionError):
            return None
        return None

    def _str_tostring(self, value: Any, fmt: Any = None) -> str:
        if fmt == "__mintick__":
            if value is None:
                return "NaN"
            if isinstance(value, bool):
                return "true" if value else "false"
            if isinstance(value, (int, float)):
                if not math.isfinite(float(value)):
                    return "NaN"
                return ("%." + str(self.mintick_decimals) + "f") % float(value)
            return str(value)
        if fmt == "__percent__":
            if value is None:
                return "NaN"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return ("%.2f%%" % (float(value) * 100.0))
            return str(value)
        if isinstance(fmt, str) and fmt and any(ch in fmt for ch in "0#.+"):
            decimals = 0
            if "." in fmt:
                decimals = sum(1 for ch in fmt.split(".", 1)[1] if ch in "0#")
            if value is None:
                return "NaN"
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return ("%." + str(decimals) + "f") % float(value)
        if value is None:
            return "NaN"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            if not math.isfinite(value):
                return "NaN"
            if float(value).is_integer():
                return str(int(value))
            return ("%.10f" % value).rstrip("0").rstrip(".")
        return str(value)

    def _str_call(self, fn: str, pos: List[Any], named: Dict[str, Any]) -> Any:
        if fn == "tostring":
            v = pos[0] if pos else named.get("value")
            fmt = pos[1] if len(pos) > 1 else named.get("format")
            return self._str_tostring(v, fmt)
        if fn == "format":
            pattern = _as_text(pos[0] if pos else named.get("format"))
            args = pos[1:]
            out = pattern
            for i, a in enumerate(args):
                out = out.replace("{%d}" % i, self._str_tostring(a, None))
            return out
        s = _as_text(pos[0] if pos else None)
        if fn == "length":
            return len(s)
        if fn == "contains":
            return _as_text(pos[1] if len(pos) > 1 else None) in s
        if fn == "startswith":
            return s.startswith(_as_text(pos[1] if len(pos) > 1 else None))
        if fn == "endswith":
            return s.endswith(_as_text(pos[1] if len(pos) > 1 else None))
        if fn == "lower":
            return s.lower()
        if fn == "upper":
            return s.upper()
        if fn == "replace":
            return s.replace(_as_text(pos[1] if len(pos) > 1 else None),
                             _as_text(pos[2] if len(pos) > 2 else None))
        if fn == "replace_all":
            return s.replace(_as_text(pos[1] if len(pos) > 1 else None),
                             _as_text(pos[2] if len(pos) > 2 else None))
        if fn == "trim":
            return s.strip()
        if fn in ("substring", "substr"):
            start = _int_cast(pos[1] if len(pos) > 1 else None)
            end = _int_cast(pos[2] if len(pos) > 2 else None)
            if start is None:
                return ""
            if start < 0:
                start = max(0, len(s) + start)
            if end is None:
                return s[start:]
            if end < 0:
                end = max(0, len(s) + end)
            return s[start:end] if start <= end else ""
        if fn == "split":
            return _Array(s.split(_as_text(pos[1] if len(pos) > 1 else None)), "string")
        if fn == "repeat":
            count = _int_cast(pos[1] if len(pos) > 1 else None)
            return s * count if count is not None and 0 <= count <= 100000 else ""
        if fn == "tonumber":
            try:
                value = float(s.strip())
                return value if math.isfinite(value) else None
            except (TypeError, ValueError):
                return None
        if fn == "format_time":
            ms = _num(pos[0] if pos else None)
            pattern = _as_text(pos[1] if len(pos) > 1 else "yyyy-MM-dd")
            if ms is None:
                return "NaN"
            dt = self._utc_dt(ms)
            mapping = {
                "yyyy": "%Y", "yy": "%y", "MM": "%m", "dd": "%d",
                "HH": "%H", "mm": "%M", "ss": "%S", "SSS": "%f",
            }
            for key in sorted(mapping, key=len, reverse=True):
                pattern = pattern.replace(key, mapping[key])
            return dt.strftime(pattern[:100])
        return None

    # ---- timeframe
    def _tf_seconds_of(self, tf: Any) -> Optional[float]:
        if tf is None:
            return float(self.tf_seconds)
        if isinstance(tf, (int, float)) and not isinstance(tf, bool):
            return float(tf)
        if not isinstance(tf, str):
            return None
        s = tf.strip().upper()
        if not s:
            return float(self.tf_seconds)
        base = {"S": 1.0, "D": 86400.0, "W": 604800.0, "M": 2592000.0, "Y": 31536000.0, "H": 3600.0}
        m = re.fullmatch(r"(\d*)([SDWMYH])", s)
        if m:
            mult = int(m.group(1)) if m.group(1) else 1
            return base[m.group(2)] * mult
        try:
            return float(s) * 60.0
        except ValueError:
            return None

    def _tf_change(self, tf: Any) -> bool:
        if self.i <= 0:
            return True
        times = self.series.get("time") or []
        if self.i >= len(times) or self.i - 1 >= len(times):
            return True
        cur = times[self.i]
        prev = times[self.i - 1]
        if cur is None or prev is None:
            return True
        try:
            cf, pf = float(cur), float(prev)
        except (TypeError, ValueError):
            return True
        sec = self._tf_seconds_of(tf) or self.tf_seconds
        s = str(tf).strip().upper() if isinstance(tf, str) else ""
        try:
            if s in ("D", "1D"):
                return self._utc_date(cf) != self._utc_date(pf)
            if s in ("W", "1W"):
                return self._utc_week(cf) != self._utc_week(pf)
            if s in ("M", "1M"):
                return self._utc_month(cf) != self._utc_month(pf)
            if s in ("Y", "1Y"):
                return self._utc_year(cf) != self._utc_year(pf)
        except Exception:
            pass
        if sec <= 0:
            return True
        return int(math.floor(cf / 1000.0 / sec)) != int(math.floor(pf / 1000.0 / sec))

    @staticmethod
    def _utc_dt(ms: float) -> "datetime.datetime":
        return datetime.datetime.fromtimestamp(ms / 1000.0, tz=datetime.timezone.utc)

    def _utc_date(self, ms: float) -> Any:
        return self._utc_dt(ms).date()

    def _utc_week(self, ms: float) -> Any:
        ic = self._utc_dt(ms).isocalendar()
        return ic[0], ic[1]

    def _utc_month(self, ms: float) -> Any:
        d = self._utc_dt(ms)
        return d.year, d.month

    def _utc_year(self, ms: float) -> Any:
        return self._utc_dt(ms).year

    # ---- TA
    def _ta_arg(self, args: Sequence[Dict[str, Any]], i: int, names: Sequence[str],
                scope: _Scope, default: Any = None) -> Any:
        pi = 0
        for a in args:
            if a.get("name") is None:
                if pi == i:
                    return self._eval(a["expr"], scope)
                pi += 1
        for a in args:
            if a.get("name") in names:
                return self._eval(a["expr"], scope)
        return default

    def _ta_eval(self, full: str, node: Dict[str, Any], scope: _Scope) -> Any:
        fn = full[3:]
        args = node.get("args") or []
        if fn in ("falling", "rising"):
            src_node = self._ta_arg_node(args, 0, ("source",))
            if src_node is None:
                return False
            src, _key, _isfull = self._series_prefix(src_node, scope)
            if len(src) < 2 or not all(_valid_num(v) for v in src[-2:]):
                return False
            return src[-1] < src[-2] if fn == "falling" else src[-1] > src[-2]
        if fn in ("supertrend", "macd", "bb"):
            src, _key, _isfull = self._series_prefix(self._ta_arg_node(args, 0, ("source", "close")), scope)
            high, _hk, _hf = self._series_prefix(_mk_name("high", node.get("line") or 0), scope)
            low, _lk, _lf = self._series_prefix(_mk_name("low", node.get("line") or 0), scope)
            if fn == "supertrend":
                factor = _num(self._ta_arg(args, 0, ("factor",), scope))
                length = _int_cast(self._ta_arg(args, 1, ("atrPeriod", "atr_period", "length"), scope))
                if factor is None or factor <= 0 or length is None or length < 1:
                    return [None, None]
                result = _ta_supertrend(high, low, src, factor, length)
            elif fn == "macd":
                fast = _int_cast(self._ta_arg(args, 1, ("fastLength", "fast"), scope, 12))
                slow = _int_cast(self._ta_arg(args, 2, ("slowLength", "slow"), scope, 26))
                signal = _int_cast(self._ta_arg(args, 3, ("signalLength", "signal"), scope, 9))
                if not fast or not slow or not signal or fast >= slow:
                    return [None, None, None]
                result = _ta_macd(src, fast, slow, signal)
            else:
                length = _int_cast(self._ta_arg(args, 1, ("length",), scope, 20))
                mult = _num(self._ta_arg(args, 2, ("mult", "multiplier"), scope, 2.0))
                if not length or length < 1 or mult is None:
                    return [None, None, None]
                result = _ta_bb(src, length, mult)
            return [arr[self.i] if self.i < len(arr) else None for arr in result]
        if fn in ("obv", "accumdist", "nvi", "pvi", "pvt"):
            close, _ck, _cf = self._series_prefix(_mk_name("close", node.get("line") or 0), scope)
            volume, _vk, _vf = self._series_prefix(_mk_name("volume", node.get("line") or 0), scope)
            if fn in ("nvi", "pvi"):
                arr = _ta_nvi_pvi(close, volume, fn == "pvi")
            elif fn == "obv":
                arr = _ta_volume_cum(close, volume, "obv")
            else:
                if fn == "accumdist":
                    high, _hk, _hf = self._series_prefix(_mk_name("high", node.get("line") or 0), scope)
                    low, _lk, _lf = self._series_prefix(_mk_name("low", node.get("line") or 0), scope)
                    money = [None if None in (h, l, c) or h == l else ((2.0 * float(c) - float(h) - float(l)) / (float(h) - float(l))) * float(v)
                             for h, l, c, v in zip(high, low, close, volume)]
                    arr = _ta_volume_cum(money, [1.0] * len(money), "cum")
                else:
                    arr = [None] * len(close)
                    total = 0.0
                    for i in range(len(close)):
                        if i == 0 or close[i] is None or close[i - 1] is None or volume[i] is None:
                            arr[i] = total if i else None
                            continue
                        if close[i - 1]:
                            total += (float(close[i]) - float(close[i - 1])) / float(close[i - 1]) * float(volume[i])
                        arr[i] = total
            return arr[self.i] if self.i < len(arr) else None
        if fn in ("vwma", "wpr", "cmo", "cci", "mfi", "alma", "swma"):
            src, _key, _isfull = self._series_prefix(self._ta_arg_node(args, 0, ("source", "close")), scope)
            if fn == "vwma":
                volume, _vk, _vf = self._series_prefix(_mk_name("volume", node.get("line") or 0), scope)
                length = _int_cast(self._ta_arg(args, 1, ("length",), scope))
                arr = _ta_vwma(src, volume, length) if length and length > 0 else [None] * len(src)
            elif fn == "alma":
                length = _int_cast(self._ta_arg(args, 1, ("length",), scope))
                offset = _num(self._ta_arg(args, 2, ("offset",), scope, 0.85))
                sigma = _num(self._ta_arg(args, 3, ("sigma",), scope, 6.0))
                arr = _ta_alma(src, length, offset, sigma) if length and offset is not None and sigma is not None else [None] * len(src)
            elif fn == "swma":
                arr = _ta_swma(src)
            else:
                length = _int_cast(self._ta_arg(args, 1 if fn == "cmo" else 0, ("length",), scope, 14 if fn in ("wpr", "cmo", "mfi", "cci") else None))
                high, _hk, _hf = self._series_prefix(_mk_name("high", node.get("line") or 0), scope)
                low, _lk, _lf = self._series_prefix(_mk_name("low", node.get("line") or 0), scope)
                if not length or length < 1:
                    arr = [None] * len(src)
                elif fn == "wpr":
                    arr = _ta_wpr(high, low, src, length)
                elif fn == "cmo":
                    arr = _ta_cmo(src, length)
                elif fn == "cci":
                    arr = _ta_cci(high, low, src, length)
                else:
                    volume, _vk, _vf = self._series_prefix(_mk_name("volume", node.get("line") or 0), scope)
                    arr = _ta_mfi(high, low, src, volume, length)
            return arr[self.i] if self.i < len(arr) else None
        if fn == "mom":
            src_node = self._ta_arg_node(args, 0, ("source",))
            if src_node is None:
                return None
            src, _key, _isfull = self._series_prefix(src_node, scope)
            length = _int_cast(self._ta_arg(args, 1, ("length",), scope, 1))
            if not length or length < 1:
                return None
            arr = _ta_mom(src, length)
            return arr[self.i] if self.i < len(arr) else None
        if fn in ("crossover", "crossunder", "cross"):
            if len(args) < 2:
                return False
            an = args[0]["expr"]
            bn = args[1]["expr"]
            a0 = self._eval(an, scope)
            b0 = self._eval(bn, scope)
            a1 = self._value_at(an, 1, scope)
            b1 = self._value_at(bn, 1, scope)
            if not all(_valid_num(x) for x in (a0, b0, a1, b1)):
                return False
            fa0, fb0, fa1, fb1 = float(a0), float(b0), float(a1), float(b1)
            up = fa1 <= fb1 and fa0 > fb0
            dn = fa1 >= fb1 and fa0 < fb0
            if fn == "crossover":
                return up
            if fn == "crossunder":
                return dn
            return up or dn
        if fn == "atr":
            length = _int_cast(self._ta_arg(args, 0, ("length",), scope))
            if length is None or length < 1:
                return None
            key = ("atr", length)
            arr = self.ta_cache.get(key)
            if arr is None:
                arr = _ta_atr(self.series["high"], self.series["low"], self.series["close"], length)
                self.ta_cache[key] = arr
            return arr[self.i] if self.i < len(arr) else None
        if fn == "tr":
            key = ("tr",)
            arr = self.ta_cache.get(key)
            if arr is None:
                arr = _ta_tr(self.series["high"], self.series["low"], self.series["close"])
                self.ta_cache[key] = arr
            return arr[self.i] if self.i < len(arr) else None
        if fn in ("pivothigh", "pivotlow"):
            src_node = self._ta_arg_node(args, 0, ("source",))
            left = _int_cast(self._ta_arg(args, 1, ("leftbars", "left"), scope))
            right = _int_cast(self._ta_arg(args, 2, ("rightbars", "right"), scope))
            if src_node is None or left is None or right is None or left < 0 or right < 0:
                return None
            src, skey, is_full = self._series_prefix(src_node, scope)
            key = (fn, skey, left, right) if is_full else None
            if key is not None and key in self.ta_cache:
                arr = self.ta_cache[key]
                return arr[self.i] if self.i < len(arr) else None
            arr = _ta_pivot(src, left, right, fn == "pivothigh")
            if key is not None:
                self.ta_cache[key] = arr
                return arr[self.i] if self.i < len(arr) else None
            return arr[-1] if arr else None
        if fn in ("barssince", "valuewhen"):
            if fn == "barssince":
                cnode = self._ta_arg_node(args, 0, ("condition", "cond"))
                if cnode is None:
                    return None
                cond, ckey, cfull = self._series_prefix(cnode, scope)
                key = ("barssince", ckey) if cfull else None
                if key is not None and key in self.ta_cache:
                    arr = self.ta_cache[key]
                    return arr[self.i] if self.i < len(arr) else None
                arr = _ta_barssince(cond)
                if key is not None:
                    self.ta_cache[key] = arr
                    return arr[self.i] if self.i < len(arr) else None
                return arr[-1] if arr else None
            cnode = self._ta_arg_node(args, 0, ("condition", "cond"))
            snode = self._ta_arg_node(args, 1, ("source",))
            occ = _int_cast(self._ta_arg(args, 2, ("occurrence",), scope, 0))
            if cnode is None or snode is None or occ is None or occ < 0:
                return None
            cond, ckey, cfull = self._series_prefix(cnode, scope)
            src, skey, sfull = self._series_prefix(snode, scope)
            key = ("valuewhen", ckey, skey, occ) if (cfull and sfull) else None
            if key is not None and key in self.ta_cache:
                arr = self.ta_cache[key]
                return arr[self.i] if self.i < len(arr) else None
            arr = _ta_valuewhen(cond, src, occ)
            if key is not None:
                self.ta_cache[key] = arr
                return arr[self.i] if self.i < len(arr) else None
            return arr[-1] if arr else None
        # 单序列 TA：sma/ema/rma/wma/highest/lowest/highestbars/lowestbars/stdev/change/roc/rsi/cum
        src_node = self._ta_arg_node(args, 0, ("source",))
        if src_node is None:
            return None
        src, skey, is_full = self._series_prefix(src_node, scope)
        length: Optional[int] = None
        if fn not in ("cum",):
            default_len = 1 if fn in ("change", "roc") else None
            length = _int_cast(self._ta_arg(args, 1, ("length",), scope, default_len))
            if length is None or length < 1:
                return None
        if fn == "cum":
            key = ("cum", skey) if is_full else None
            if key is not None and key in self.ta_cache:
                arr = self.ta_cache[key]
                return arr[self.i] if self.i < len(arr) else None
            out = _ta_cum(src)
            if key is not None:
                self.ta_cache[key] = out
                return out[self.i] if self.i < len(out) else None
            return out[-1] if out else None
        biased = True
        if fn == "stdev":
            bv = self._ta_arg(args, 2, ("biased",), scope, True)
            biased = _as_truthy(bv)
        key = (fn, skey, length, biased) if is_full else None
        if key is not None and key in self.ta_cache:
            arr = self.ta_cache[key]
            return arr[self.i] if self.i < len(arr) else None
        if fn == "sma":
            out = _ta_sma(src, length)  # type: ignore[arg-type]
        elif fn == "ema":
            out = _ta_ema(src, length)  # type: ignore[arg-type]
        elif fn == "rma":
            out = _ta_rma(src, length)  # type: ignore[arg-type]
        elif fn == "wma":
            out = _ta_wma(src, length)  # type: ignore[arg-type]
        elif fn == "highest":
            out = _ta_highest(src, length)  # type: ignore[arg-type]
        elif fn == "lowest":
            out = _ta_lowest(src, length)  # type: ignore[arg-type]
        elif fn == "highestbars":
            out = _ta_highestbars(src, length)  # type: ignore[arg-type]
        elif fn == "lowestbars":
            out = _ta_lowestbars(src, length)  # type: ignore[arg-type]
        elif fn == "stdev":
            out = _ta_stdev(src, length, biased)  # type: ignore[arg-type]
        elif fn == "change":
            out = _ta_change(src, length)  # type: ignore[arg-type]
        elif fn == "roc":
            out = _ta_roc(src, length)  # type: ignore[arg-type]
        elif fn == "rsi":
            out = _ta_rsi(src, length)  # type: ignore[arg-type]
        else:
            raise _RuntimeError("不支持的 ta 函数：%s" % full)
        if key is not None:
            self.ta_cache[key] = out
            return out[self.i] if self.i < len(out) else None
        return out[-1] if out else None

    def _ta_arg_node(self, args: Sequence[Dict[str, Any]], i: int, names: Sequence[str]) -> Optional[Dict[str, Any]]:
        pi = 0
        for a in args:
            if a.get("name") is None:
                if pi == i:
                    return a["expr"]
                pi += 1
        for a in args:
            if a.get("name") in names:
                return a["expr"]
        return None

    # ---- statements
    def _exec_stmts(self, stmts: Sequence[Dict[str, Any]], scope: _Scope) -> Any:
        last: Any = None
        for st in stmts:
            last = self._exec_stmt(st, scope)
        return last

    def _decl_bind(self, name: str, value: Any, scope: _Scope) -> None:
        if scope is self.global_scope and name in self.global_cells:
            self.global_cells[name].value = value
        else:
            cell = scope.vars.get(name)
            if cell is None:
                scope.vars[name] = _Var(name, value)
            else:
                cell.value = value

    def _exec_stmt(self, st: Dict[str, Any], scope: _Scope) -> Any:
        t = st.get("t")
        if t == "expr":
            return self._eval(st.get("expr"), scope)
        if t == "return":
            raise _ReturnSignal(self._eval(st.get("expr"), scope))
        if t == "assign":
            tgt = st.get("target") or {}
            if st.get("decl"):
                name = tgt.get("name")
                expr = st.get("expr")
                if st.get("var"):
                    did = st.get("decl_id")
                    cell = self.persistent.get(did)  # type: ignore[arg-type]
                    if cell is not None:
                        scope.vars[name] = cell  # type: ignore[index]
                        return None
                    val = self._eval(expr, scope) if expr is not None else None
                    if scope is self.global_scope and name in self.global_cells:
                        cell = self.global_cells[name]  # type: ignore[index]
                        cell.value = val
                    else:
                        cell = _Var(name, val)
                        self._register_hist(cell)
                    self.persistent[did] = cell  # type: ignore[index]
                    scope.vars[name] = cell  # type: ignore[index]
                    return None
                val = self._eval(expr, scope) if expr is not None else None
                self._decl_bind(name, val, scope)  # type: ignore[arg-type]
                return None
            if tgt.get("t") == "name":
                name = tgt.get("name")
                cell = scope.find(name)
                if cell is None:
                    raise _RuntimeError("给未声明变量赋值：%s" % name)
                cell.value = self._eval(st.get("expr"), scope)
                return None
            if tgt.get("t") == "member":
                obj = self._eval(tgt.get("obj"), scope)
                val = self._eval(st.get("expr"), scope)
                if isinstance(obj, _UDT):
                    obj.set(tgt.get("name") or "", val)
                else:
                    raise _RuntimeError("不能给非 UDT 对象的字段赋值")
                return None
            raise _RuntimeError("不支持的赋值目标")
        if t == "tuple_assign":
            seq = self._eval(st.get("expr"), scope)
            if isinstance(seq, _Array):
                vals = list(seq.items)
            elif isinstance(seq, (list, tuple)):
                vals = list(seq)
            else:
                raise _RuntimeError("元组解构右侧不是数组/元组")
            names = st.get("names") or []
            if len(vals) < len(names):
                raise _RuntimeError("元组解构元素不足")
            for name, val in zip(names, vals):
                self._decl_bind(name, val, scope)
            return None
        if t == "if":
            if _as_truthy(self._eval(st.get("cond"), scope)):
                return self._exec_stmts(st.get("then") or [], _Scope(scope))
            return self._exec_stmts(st.get("else") or [], _Scope(scope))
        if t == "for":
            return self._exec_for(st, scope)
        if t == "while":
            return self._exec_while(st, scope)
        if t in ("break", "continue"):
            if t == "break":
                raise _BreakSignal()
            raise _ContinueSignal()
        if t in ("func", "type"):
            return None
        return None

    def _loop_index(self, v: Any) -> Optional[int]:
        return _int_cast(v)

    def _exec_for(self, st: Dict[str, Any], scope: _Scope) -> Any:
        loop_scope = _Scope(scope)
        cell = _Var(st.get("var") or "", None)
        loop_scope.vars[st.get("var") or ""] = cell
        if st.get("iter") is not None:
            it = self._eval(st.get("iter"), scope)
            if isinstance(it, _Array):
                items = list(it.items)
            elif isinstance(it, (list, tuple)):
                items = list(it)
            elif isinstance(it, str):
                items = list(it)
            elif it is None:
                items = []
            else:
                raise _RuntimeError("for-in 需要数组/列表")
            for item in items:
                self._tick_loop()
                cell.value = item
                try:
                    self._exec_stmts(st.get("body") or [], _Scope(loop_scope))
                except _ContinueSignal:
                    continue
                except _BreakSignal:
                    break
            return None
        start = self._loop_index(self._eval(st.get("start"), scope))
        end = self._loop_index(self._eval(st.get("end"), scope))
        if start is None or end is None:
            return None
        if st.get("step") is not None:
            step = self._loop_index(self._eval(st.get("step"), scope))
            if step is None or step == 0:
                raise _RuntimeError("for 循环步长不能为 0")
        else:
            step = 1 if start <= end else -1
        i = start
        while (step > 0 and i <= end) or (step < 0 and i >= end):
            self._tick_loop()
            cell.value = i
            try:
                self._exec_stmts(st.get("body") or [], _Scope(loop_scope))
            except _ContinueSignal:
                i += step
                continue
            except _BreakSignal:
                break
            i += step
        return None

    def _exec_while(self, st: Dict[str, Any], scope: _Scope) -> Any:
        while _as_truthy(self._eval(st.get("cond"), scope)):
            self._tick_loop()
            try:
                self._exec_stmts(st.get("body") or [], _Scope(scope))
            except _ContinueSignal:
                continue
            except _BreakSignal:
                break
        return None

    # ---- serialize
    def _label_out(self, lb: _Label) -> Dict[str, Any]:
        return {
            "x": _as_x(lb.x), "y": _as_y(lb.y), "text": lb.text,
            "color": lb.color, "textcolor": lb.textcolor, "style": lb.style,
            "size": lb.size, "tooltip": lb.tooltip,
        }

    def _box_out(self, bx: _Box) -> Dict[str, Any]:
        return {
            "x1": _as_x(bx.left), "y1": _as_y(bx.top), "x2": _as_x(bx.right), "y2": _as_y(bx.bottom),
            "bgcolor": bx.bgcolor, "border_color": bx.border_color,
            "border_width": float(bx.border_width), "text": bx.text,
            "text_color": bx.text_color, "text_size": bx.text_size, "text_halign": bx.text_halign,
        }

    def _line_out(self, ln: _Line) -> Dict[str, Any]:
        return {
            "x1": _as_x(ln.x1), "y1": _as_y(ln.y1), "x2": _as_x(ln.x2), "y2": _as_y(ln.y2),
            "color": ln.color, "style": ln.style, "width": float(ln.width),
        }

    def _table_out(self, tb: _Table) -> Dict[str, Any]:
        cells = []
        for (col, row), c in tb.cells.items():
            cells.append({
                "column": int(c.get("column", col)), "row": int(c.get("row", row)),
                "text": c.get("text") or "", "text_color": c.get("text_color"),
                "bgcolor": c.get("bgcolor"), "text_size": c.get("text_size") or "normal",
                "text_halign": c.get("text_halign") or "center",
            })
        return {
            "position": tb.position, "columns": int(tb.columns), "rows": int(tb.rows),
            "bgcolor": tb.bgcolor, "border_color": tb.border_color,
            "border_width": float(tb.border_width), "frame_color": tb.frame_color,
            "frame_width": float(tb.frame_width), "cells": cells,
            "merges": [dict(m) for m in tb.merges],
        }

    def _build_output(self) -> Dict[str, Any]:
        labels = [self._label_out(x) for x in self.labels if not x.deleted]
        boxes = [self._box_out(x) for x in self.boxes if not x.deleted]
        lines = [self._line_out(x) for x in self.lines if not x.deleted]
        tables = [self._table_out(x) for x in self.tables if not x.deleted]
        series: Dict[str, List[Optional[float]]] = {}
        for p in self.prepared["plots"]:
            series[p["title"]] = list(self.plot_values[p["index"]])
        shapes = []
        for ps in self.plotshapes:
            shapes.append({
                "title": ps.get("title") or "", "series": list(ps.get("series") or []),
                "style": ps.get("style") or "xcross", "location": ps.get("location") or "abovebar",
                "color": ps.get("color"), "offset": int(ps.get("offset") or 0),
                "size": ps.get("size") or "normal",
            })
        bg = list(self.bgcolor)
        counts = {"labels": len(labels), "boxes": len(boxes), "lines": len(lines),
                  "tables": len(tables), "bgcolor": sum(1 for c in bg if c is not None),
                  "plotshapes": len(shapes)}
        plots_meta = []
        for i, p in enumerate(self.prepared["plots"]):
            plots_meta.append({"title": p["title"], "color": p.get("color") or PALETTE[i % len(PALETTE)]})
        im = self.prepared.get("indicator") or {}
        meta = {
            "plots": plots_meta,
            "bars": self.n,
            "drawing_counts": counts,
            "elapsed_ms": round((time.perf_counter() - self.started) * 1000.0, 2),
            "inputs": len(self.inputs),
            "indicator": {"title": im.get("title"), "shorttitle": im.get("shorttitle"),
                          "overlay": im.get("overlay", True)},
            "mintick": self.mintick,
            "mintick_decimals": self.mintick_decimals,
            "timeframe_seconds": self.tf_seconds,
        }
        if self.request_lookahead_warning:
            meta["warnings"] = ["request.security lookahead_on 使用未确认高周期数据，历史信号可能重绘；不保证无未来函数。"]
        return {
            "series": series,
            "drawings": {
                "labels": labels, "boxes": boxes, "lines": lines, "tables": tables,
                "bgcolor": bg, "plotshapes": shapes,
            },
            "meta": meta,
        }

    def run(self) -> Dict[str, Any]:
        for i in range(self.n):
            self.i = i
            if self.strategy_engine is not None:
                self.strategy_engine.begin_bar(i)
            self._exec_stmts(self.prepared["stmts"], self.global_scope)
            if self.strategy_engine is not None:
                self.strategy_engine.after_bar(i)
            self._end_bar()
        out = self._build_output()
        if self.strategy_engine is not None:
            result = self.strategy_engine.finish()
            out["strategy"] = result
            out["trades"] = result["trades"]
            out["orders"] = result["orders"]
            out["equity_curve"] = result["equity_curve"]
            out["metrics"] = result["metrics"]
        return out
