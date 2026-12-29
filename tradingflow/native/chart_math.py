"""图表纯函数：数值格式化、刻度、时间与内置指标序列。

本模块从 :mod:`tradingflow.native.chart` 顶部原样拆出，不依赖 Qt，也不导入
``chart``；除标准库与 :mod:`tradingflow.timeframes` 外，仅可选依赖
:mod:`tradingflow.indicators.pine_engine`（供 ``_pine_is_extended_item`` 使用）。

约定
====
* 所有函数保持拆分前的输入输出语义、数值与文案；指标输入按时间升序，
  数据不足或无效时返回 ``None``，不抛异常。
* ``tradingflow.native.chart`` 通过 ``from .chart_math import ...`` 回导本模块
  的全部函数，旧的私有访问路径（如 ``chart._clamp``、``chart._data_status``）
  继续可用。
* 仅存放无状态纯函数；``_DEFAULT_UI`` 与 ``_merge_ui`` 依赖界面默认配置，仍保留在
  ``chart`` 模块（不在此处复制）。
"""
from __future__ import annotations

import math
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..timeframes import TF_MS

try:  # 与 chart.py 原逻辑一致：Pine 引擎缺失/损坏时仅禁用扩展脚本判断
    from ..indicators import pine_engine as _pine_engine
except Exception:  # pragma: no cover - 仅防御导入环境异常
    _pine_engine = None

__all__ = [
    "_add_months",
    "_adx_series",
    "_ao_series",
    "_atr_series",
    "_boll_series",
    "_cci_series",
    "_clamp",
    "_custom_value_decimals",
    "_data_status",
    "_decimals_for_step",
    "_ema_optional",
    "_ema_series",
    "_fmt_clock",
    "_fmt_full_time",
    "_fmt_num",
    "_fmt_pct",
    "_fmt_qty_value",
    "_fmt_signed_num",
    "_fmt_tick_time",
    "_fmt_volume",
    "_kdj_series",
    "_local_midnight_ms",
    "_macd_series",
    "_mfi_series",
    "_nice_ticks",
    "_obv_series",
    "_pine_hex6",
    "_pine_is_extended_item",
    "_roc_series",
    "_rsi_series",
    "_series_at",
    "_tail_n",
    "_ticks_for_step",
    "_to_float",
    "_to_int",
    "_trix_series",
    "_williams_r_series",
]


def _clamp(value: float, lo: float, hi: float) -> float:
    """把 value 夹到 [lo, hi]；无法转成有限浮点数时返回 lo；hi < lo 时自动交换。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float(lo)
    if not math.isfinite(v):
        return float(lo)
    if hi < lo:
        lo, hi = hi, lo
    return max(float(lo), min(float(hi), v))


def _to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """安全转 float：None/bool/非数值/NaN/Inf 返回 default。"""
    if value is None or isinstance(value, bool):
        return default
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return f


def _to_int(value: Any, default: Optional[int] = None) -> Optional[int]:
    """安全转 int：None/bool 返回 default；先 int，失败再尝试 int(float)。"""
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def _fmt_num(value: float, prec: int, grouping: bool = True) -> str:
    """按 prec（0–10）格式化数字；grouping 控制千分位，无效值返回 '—'。"""
    f = _to_float(value)
    if f is None:
        return "—"
    p = max(0, min(10, int(prec)))
    try:
        if grouping:
            return f"{f:,.{p}f}"
        return f"{f:.{p}f}"
    except (ValueError, OverflowError):
        return "—"


def _fmt_volume(value: float) -> str:
    """成交量紧凑展示（B/M/K/千分位）；无效值按 0 处理。"""
    f = _to_float(value, 0.0) or 0.0
    a = abs(f)
    if a >= 1e9:
        return f"{f / 1e9:.2f}B"
    if a >= 1e6:
        return f"{f / 1e6:.2f}M"
    if a >= 1e4:
        return f"{f / 1e3:.2f}K"
    if a >= 1e3:
        return f"{f:,.1f}"
    if a >= 100:
        return f"{f:.1f}"
    if a >= 1:
        return f"{f:.3f}"
    if a > 0:
        return f"{f:.4f}"
    return "0"


def _fmt_qty_value(value: float, unit: str = "") -> str:
    """盘口累计量（base）的紧凑展示；用于图例，不用于刻度。"""
    f = _to_float(value, 0.0) or 0.0
    a = abs(f)
    if a >= 1e9:
        s = f"{f / 1e9:.2f}B"
    elif a >= 1e6:
        s = f"{f / 1e6:.2f}M"
    elif a >= 1e4:
        s = f"{f / 1e3:.2f}K"
    elif a >= 1000:
        s = f"{f:,.1f}"
    elif a >= 100:
        s = f"{f:.2f}"
    elif a >= 1:
        s = f"{f:.3f}"
    elif a >= 0.01:
        s = f"{f:.4f}"
    elif a > 0:
        s = f"{f:.6f}"
    else:
        s = "0"
    return (s + " " + unit).strip() if unit else s


def _fmt_pct(value: float, signed: bool = False) -> str:
    """格式化百分数（value 已是百分数，如 1.23 → '1.23%'）；signed 时非负加 '+'。"""
    f = _to_float(value, 0.0) or 0.0
    a = abs(f)
    if a >= 100:
        s = f"{f:.2f}"
    elif a >= 1:
        s = f"{f:.2f}"
    elif a >= 0.01:
        s = f"{f:.3f}"
    else:
        s = f"{f:.5f}"
    return ("+" + s if signed and f >= 0 else s) + "%"


def _fmt_signed_num(value: Any, prec: int = 2) -> str:
    """带符号的绝对变化（如 +104.7 / -14.2），用于图例的涨跌绝对量。"""
    f = _to_float(value, 0.0) or 0.0
    p = max(0, min(10, int(prec)))
    try:
        body = f"{abs(f):,.{p}f}"
    except (ValueError, OverflowError):
        return "—"
    return ("+" if f >= 0 else "-") + body


def _decimals_for_step(step: float) -> int:
    """返回能无歧义显示该 step 的最小小数位数。"""
    if step is None:
        return 0
    s = abs(float(step))
    if s <= 0 or not math.isfinite(s):
        return 0
    for d in range(0, 11):
        scaled = s * (10.0 ** d)
        if abs(scaled - round(scaled)) <= 1e-6 * max(1.0, abs(scaled)):
            return d
    return 10


def _ticks_for_step(lo: float, hi: float, step: float) -> List[float]:
    """按固定 step 生成 [lo, hi] 内刻度（最多 400 个）；参数非法返回 []。"""
    if not step or not math.isfinite(step) or step <= 0 or not math.isfinite(hi) or hi < lo:
        return []
    eps = abs(step) * 1e-9
    k0 = int(math.ceil((lo - eps) / step))
    k1 = int(math.floor((hi + eps) / step))
    if k1 < k0 or (k1 - k0) > 400:
        return []
    out: List[float] = []
    for k in range(k0, k1 + 1):
        v = k * step
        if abs(v) < eps:
            v = 0.0
        out.append(round(v, 12))
    return out


def _nice_ticks(
    lo: float,
    hi: float,
    target: int = 6,
    min_count: int = 5,
    max_count: int = 8,
) -> Tuple[List[float], float]:
    """在 [lo, hi] 内生成 1/2/2.5/5×10^n 的 nice ticks；尽量落在 [min_count, max_count]。"""
    try:
        lo_f = float(lo)
        hi_f = float(hi)
    except (TypeError, ValueError):
        return [], 0.0
    if not (math.isfinite(lo_f) and math.isfinite(hi_f)) or hi_f <= lo_f:
        return [], 0.0
    target = max(2, int(target))
    span = hi_f - lo_f
    raw = span / float(target)
    if raw <= 0 or not math.isfinite(raw):
        return [], 0.0
    e0 = int(math.floor(math.log10(raw)))

    def _collect(mults: Sequence[float]) -> List[Tuple[int, float, float, float, List[float]]]:
        items: List[Tuple[int, float, float, float, List[float]]] = []
        for e in range(e0 - 2, e0 + 3):
            for mult in mults:
                step = mult * (10.0 ** e)
                ticks = _ticks_for_step(lo_f, hi_f, step)
                cnt = len(ticks)
                if cnt < 1:
                    continue
                in_range = 1 if min_count <= cnt <= max_count else 0
                items.append((in_range, -abs(cnt - target), -abs(math.log10(step / raw)), step, ticks))
        return items

    # 优先经典 1/2/2.5/5 步长；仅当它们无法凑出 5–8 个刻度时，才用 1.5/3/4/6/8 补位。
    classic = _collect((1.0, 2.0, 2.5, 5.0))
    options = [item for item in classic if item[0] == 1]
    if not options:
        extra = _collect((1.5, 3.0, 4.0, 6.0, 8.0))
        options = [item for item in extra if item[0] == 1] or (classic + extra)
    if not options:
        return [], 0.0
    options.sort(key=lambda item: (item[0], item[1], item[2]))
    _, _, _, step, ticks = options[-1]
    return ticks, float(step)


def _fmt_clock(ms: Any) -> str:
    """毫秒时间戳 → 本地 HH:MM:SS；无效或非正返回 '--:--:--'。"""
    f = _to_float(ms)
    if f is None or f <= 0:
        return "--:--:--"
    try:
        return datetime.fromtimestamp(f / 1000.0).strftime("%H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return "--:--:--"


def _fmt_tick_time(ms: Any, daily: bool) -> str:
    """毫秒时间戳 → 本地 'MM-DD HH:MM'；daily 时仅 'MM-DD'；无效返回 ''。"""
    f = _to_float(ms)
    if f is None:
        return ""
    try:
        dt = datetime.fromtimestamp(f / 1000.0)
    except (OverflowError, OSError, ValueError):
        return ""
    return dt.strftime("%m-%d") if daily else dt.strftime("%m-%d %H:%M")


def _fmt_full_time(ms: Any, daily: bool) -> str:
    """十字光标底部时间标签：日线显示年-月-日，其余 MM-DD HH:mm。"""
    f = _to_float(ms)
    if f is None:
        return ""
    try:
        dt = datetime.fromtimestamp(f / 1000.0)
    except (OverflowError, OSError, ValueError):
        return ""
    return dt.strftime("%Y-%m-%d") if daily else dt.strftime("%m-%d %H:%M")


def _data_status(meta: Dict[str, Any], mode: str, timeframe: str = "") -> Tuple[str, str]:
    """行情新鲜度徽标：旧 payload 缺字段时保持原有实时/模拟/回测语义。"""
    offline = meta.get("offline") is True
    stale = meta.get("stale") is True
    try:
        age_ms = float(meta.get("cache_age_ms") or 0.0)
    except (TypeError, ValueError):
        age_ms = 0.0
    try:
        last_ok_ms = float(meta.get("last_ok_ms") or 0.0)
    except (TypeError, ValueError):
        last_ok_ms = 0.0
    if last_ok_ms > 0.0:
        # last_ok_ms 是 epoch 时间戳；只有它时用本地当前时间换算缓存年龄。
        last_ok_age = max(0.0, time.time() * 1000.0 - last_ok_ms)
    else:
        last_ok_age = 0.0
    # 后端未给 stale 时，超过 3 根周期仍未更新的缓存也明确标为延迟。
    tf_ms = int(TF_MS.get(str(timeframe or ""), 0) or 0)
    stale = stale or max(age_ms, last_ok_age) > max(5000.0, 3.0 * tf_ms)
    if offline:
        return "离线缓存", "warn"
    if stale:
        return "数据延迟", "warn"
    if str(meta.get("mode") or mode) == "backtest":
        return "回测", "backtest"
    if meta.get("simulated") is True:
        return "Paper 模拟", "paper"
    return "实时", "live"


def _add_months(d: date, months: int) -> date:
    """返回 d 所在月份偏移 months 后的当月 1 日（日期截断为 1 号）。"""
    total = d.year * 12 + (d.month - 1) + int(months)
    y, m = divmod(total, 12)
    return date(max(1, y), m + 1, 1)


def _local_midnight_ms(d: date) -> int:
    """返回 d 当天本地 00:00:00 的毫秒时间戳。"""
    return int(datetime(d.year, d.month, d.day).timestamp() * 1000)


def _ema_series(values: Sequence[float], period: int) -> List[Optional[float]]:
    """指数移动平均：以首个 period 的 SMA 为种子（同 TA-Lib），不足周期为 None。"""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1 or p > n:
        return out
    if p == 1:
        return [float(v) for v in values]
    seed = sum(float(values[i]) for i in range(p)) / p
    out[p - 1] = seed
    alpha = 2.0 / (p + 1.0)
    prev = seed
    for i in range(p, n):
        prev = alpha * float(values[i]) + (1.0 - alpha) * prev
        out[i] = prev
    return out


def _boll_series(
    values: Sequence[float], period: int, mult: float
) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    """布林带：中轨 SMA + 上下轨 ±mult×总体标准差（ddof=0）。"""
    n = len(values)
    mid: List[Optional[float]] = [None] * n
    upper: List[Optional[float]] = [None] * n
    lower: List[Optional[float]] = [None] * n
    try:
        p = int(period)
        m = float(mult)
    except (TypeError, ValueError):
        return mid, upper, lower
    if p < 1 or p > n:
        return mid, upper, lower
    if not math.isfinite(m):
        m = 2.0
    # v5.2.1 性能：滚动 sum/sumsq（旧版每根切片+两次生成器求和 ~13ms/1518 根 → ~1ms）
    win = [float(x) for x in values[:p]]
    win_sum = sum(win)
    win_sq = sum(x * x for x in win)
    for i in range(p - 1, n):
        if i > p - 1:
            old_x = float(values[i - p])
            new_x = float(values[i])
            win_sum += new_x - old_x
            win_sq += new_x * new_x - old_x * old_x
            if (i - p + 1) % 512 == 0:  # 周期性重算，避免长序列浮点漂移
                seg = [float(x) for x in values[i - p + 1:i + 1]]
                win_sum = sum(seg)
                win_sq = sum(x * x for x in seg)
        mean = win_sum / p
        var = win_sq / p - mean * mean
        sd = math.sqrt(var) if var > 0.0 else 0.0
        mid[i] = mean
        upper[i] = mean + m * sd
        lower[i] = mean - m * sd
    return mid, upper, lower


def _macd_series(
    closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    """MACD：DIF=EMA(fast)-EMA(slow)；DEA=EMA(DIF, signal)；柱=DIF-DEA（不作 2 倍）。"""
    n = len(closes)
    dif: List[Optional[float]] = [None] * n
    dea: List[Optional[float]] = [None] * n
    hist: List[Optional[float]] = [None] * n
    try:
        f = int(fast)
        s = int(slow)
        g = int(signal)
    except (TypeError, ValueError):
        return dif, dea, hist
    if f < 1 or s < 1 or g < 1:
        return dif, dea, hist
    ef = _ema_series(closes, f)
    es = _ema_series(closes, s)
    for i in range(n):
        a = ef[i]
        b = es[i]
        if a is not None and b is not None:
            dif[i] = a - b
    valid = [i for i, v in enumerate(dif) if v is not None]
    if valid:
        vals = [float(dif[i]) for i in valid]  # type: ignore[arg-type]
        dea_vals = _ema_series(vals, g)
        for j, i in enumerate(valid):
            dv = dea_vals[j]
            if dv is not None:
                dea[i] = dv
                hist[i] = float(dif[i]) - dv  # type: ignore[arg-type]
    return dif, dea, hist


def _rsi_series(closes: Sequence[float], period: int = 14) -> List[Optional[float]]:
    """RSI（Wilder 平滑）；不足 period+1 根为 None；无跌→100、无涨→0、全平→50。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1 or n <= p:
        return out

    def _rsi(gain: float, loss: float) -> float:
        if loss <= 1e-15:
            return 100.0 if gain > 1e-15 else 50.0
        rs = gain / loss
        return 100.0 - 100.0 / (1.0 + rs)

    avg_g = 0.0
    avg_l = 0.0
    for i in range(1, p + 1):
        d = float(closes[i]) - float(closes[i - 1])
        avg_g += max(d, 0.0)
        avg_l += max(-d, 0.0)
    avg_g /= p
    avg_l /= p
    out[p] = _rsi(avg_g, avg_l)
    for i in range(p + 1, n):
        d = float(closes[i]) - float(closes[i - 1])
        avg_g = (avg_g * (p - 1) + max(d, 0.0)) / p
        avg_l = (avg_l * (p - 1) + max(-d, 0.0)) / p
        out[i] = _rsi(avg_g, avg_l)
    return out


def _kdj_series(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 9,
    k_period: int = 3,
    d_period: int = 3,
) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    """KDJ：RSV=(C-LLV)/(HHV-LLV)*100；K/D 以前值 50 起按 (n-1)/n 平滑；J=3K-2D。"""
    n = len(closes)
    karr: List[Optional[float]] = [None] * n
    darr: List[Optional[float]] = [None] * n
    jarr: List[Optional[float]] = [None] * n
    try:
        p = int(period)
        kp = max(1, int(k_period))
        dp = max(1, int(d_period))
    except (TypeError, ValueError):
        return karr, darr, jarr
    if p < 1 or p > n:
        return karr, darr, jarr
    prev_k = 50.0
    prev_d = 50.0
    for i in range(p - 1, n):
        hh = max(float(x) for x in highs[i - p + 1:i + 1])
        ll = min(float(x) for x in lows[i - p + 1:i + 1])
        if hh <= ll:
            rsv = 50.0
        else:
            rsv = (float(closes[i]) - ll) / (hh - ll) * 100.0
        prev_k = (kp - 1.0) / kp * prev_k + rsv / kp
        prev_d = (dp - 1.0) / dp * prev_d + prev_k / dp
        karr[i] = prev_k
        darr[i] = prev_d
        jarr[i] = 3.0 * prev_k - 2.0 * prev_d
    return karr, darr, jarr


def _atr_series(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14
) -> List[Optional[float]]:
    """ATR（Wilder）：TR=max(H-L, |H-Cprev|, |L-Cprev|)；首值取前 period 个 TR 均值。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1 or n < p:
        return out
    tr: List[float] = [0.0] * n
    tr[0] = float(highs[0]) - float(lows[0])
    for i in range(1, n):
        h = float(highs[i])
        l = float(lows[i])
        pc = float(closes[i - 1])
        tr[i] = max(h - l, abs(h - pc), abs(l - pc))
    atr = sum(tr[:p]) / p
    out[p - 1] = atr
    for i in range(p, n):
        atr = (atr * (p - 1) + tr[i]) / p
        out[i] = atr
    return out


def _series_at(series: Optional[Sequence[Optional[float]]], idx: int) -> Optional[float]:
    """安全读取指标序列 idx 处的值；越界/None/非有限值返回 None。"""
    try:
        if series is None or idx < 0 or idx >= len(series):
            return None
        v = series[idx]
        if v is None:
            return None
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _cci_series(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 20
) -> List[Optional[float]]:
    """CCI(20)：典型价 (H+L+C)/3 相对其 SMA 的偏离 / (0.015×平均绝对偏差)。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1 or n < p:
        return out
    tp = [(float(highs[i]) + float(lows[i]) + float(closes[i])) / 3.0 for i in range(n)]
    for i in range(p - 1, n):
        win = tp[i - p + 1:i + 1]
        mean = sum(win) / p
        md = sum(abs(x - mean) for x in win) / p
        out[i] = 0.0 if md <= 1e-15 else (tp[i] - mean) / (0.015 * md)
    return out


def _williams_r_series(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14
) -> List[Optional[float]]:
    """Williams %R(14)：-100 × (HHV(H,n) - C) / (HHV(H,n) - LLV(L,n))，范围 [-100, 0]。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1 or n < p:
        return out
    for i in range(p - 1, n):
        hh = max(float(x) for x in highs[i - p + 1:i + 1])
        ll = min(float(x) for x in lows[i - p + 1:i + 1])
        rng = hh - ll
        out[i] = -50.0 if rng <= 1e-15 else -100.0 * (hh - float(closes[i])) / rng
    return out


def _roc_series(closes: Sequence[float], period: int = 12) -> List[Optional[float]]:
    """ROC(12)：(C[i]/C[i-n]-1)×100（百分比）；基期<=0 为 None。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1 or n <= p:
        return out
    for i in range(p, n):
        base = float(closes[i - p])
        if base > 0:
            out[i] = (float(closes[i]) / base - 1.0) * 100.0
    return out


def _mfi_series(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
    volumes: Sequence[float], period: int = 14,
) -> List[Optional[float]]:
    """MFI(14)：资金流量指标（典型价×成交量；正/负资金流 Wilder 窗口比）。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1 or n <= p:
        return out
    tp = [(float(highs[i]) + float(lows[i]) + float(closes[i])) / 3.0 for i in range(n)]
    pos: List[float] = [0.0] * n
    neg: List[float] = [0.0] * n
    for i in range(1, n):
        flow = tp[i] * float(volumes[i])
        if tp[i] > tp[i - 1]:
            pos[i] = flow
        elif tp[i] < tp[i - 1]:
            neg[i] = flow
    for i in range(p, n):
        ps = sum(pos[i - p + 1:i + 1])
        ns = sum(neg[i - p + 1:i + 1])
        if ns <= 1e-15:
            out[i] = 100.0 if ps > 1e-15 else 50.0
        else:
            ratio = ps / ns
            out[i] = 100.0 - 100.0 / (1.0 + ratio)
    return out


def _obv_series(closes: Sequence[float], volumes: Sequence[float]) -> List[Optional[float]]:
    """OBV 能量潮：收涨累加成交量、收跌累减、平盘不变；首值=0（与 builtin.compute_builtin 对齐）。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n <= 0:
        return out
    run = 0.0
    out[0] = 0.0
    for i in range(1, n):
        try:
            v = float(volumes[i])
        except (TypeError, ValueError, IndexError):
            v = 0.0
        c = float(closes[i])
        pc = float(closes[i - 1])
        if c > pc:
            run += v
        elif c < pc:
            run -= v
        out[i] = run
    return out


def _adx_series(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14
) -> List[Optional[float]]:
    """ADX(14)（Wilder）：TR/+DM/-DM → DI± → DX → ADX；首值 index 2n-1，之前 None。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 2 or n < 2 * p:
        return out
    tr = [0.0] * n
    plus = [0.0] * n
    minus = [0.0] * n
    for i in range(1, n):
        h = float(highs[i])
        l = float(lows[i])
        ph = float(highs[i - 1])
        pl = float(lows[i - 1])
        pc = float(closes[i - 1])
        tr[i] = max(h - l, abs(h - pc), abs(l - pc))
        up = h - ph
        down = pl - l
        plus[i] = up if (up > down and up > 0.0) else 0.0
        minus[i] = down if (down > up and down > 0.0) else 0.0
    atr = sum(tr[1:p + 1]) / p
    sp = sum(plus[1:p + 1]) / p
    sm = sum(minus[1:p + 1]) / p
    dx: List[Optional[float]] = [None] * n

    def _dx(a: float, pv: float, mv: float) -> float:
        if a <= 1e-15:
            return 0.0
        pdi = 100.0 * pv / a
        mdi = 100.0 * mv / a
        den = pdi + mdi
        return 0.0 if den <= 1e-15 else 100.0 * abs(pdi - mdi) / den

    dx[p] = _dx(atr, sp, sm)
    for i in range(p + 1, n):
        atr = (atr * (p - 1) + tr[i]) / p
        sp = (sp * (p - 1) + plus[i]) / p
        sm = (sm * (p - 1) + minus[i]) / p
        dx[i] = _dx(atr, sp, sm)
    adx = sum(float(dx[i]) for i in range(p, 2 * p)) / p
    out[2 * p - 1] = adx
    for i in range(2 * p, n):
        adx = (adx * (p - 1) + float(dx[i])) / p
        out[i] = adx
    return out


def _ema_optional(values: Sequence[Optional[float]], period: int) -> List[Optional[float]]:
    """对含前导 None 的序列做 SMA 种子 EMA（用于 TRIX 二/三次平滑）。"""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    valid = [i for i, v in enumerate(values) if v is not None]
    if p < 1 or len(valid) < p:
        return out
    seed = sum(float(values[i]) for i in valid[:p]) / p  # type: ignore[arg-type]
    out[valid[p - 1]] = seed
    alpha = 2.0 / (p + 1.0)
    prev = seed
    for k in range(p, len(valid)):
        i = valid[k]
        prev = alpha * float(values[i]) + (1.0 - alpha) * prev  # type: ignore[arg-type]
        out[i] = prev
    return out


def _trix_series(closes: Sequence[float], period: int = 12) -> List[Optional[float]]:
    """TRIX(12)：三重 EMA 的 1 日（1 bar）变化率 ×100；首值 index 3n-2。"""
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    try:
        p = int(period)
    except (TypeError, ValueError):
        return out
    if p < 1:
        return out
    e1 = _ema_series(closes, p)
    e2 = _ema_optional(e1, p)
    e3 = _ema_optional(e2, p)
    for i in range(1, n):
        cur = e3[i]
        prev = e3[i - 1]
        if cur is not None and prev is not None and abs(prev) > 1e-15:
            out[i] = (cur - prev) / prev * 100.0
    return out


def _ao_series(
    highs: Sequence[float], lows: Sequence[float], fast: int = 5, slow: int = 34
) -> List[Optional[float]]:
    """AO(5,34)：中价 (H+L)/2 的 SMA5 - SMA34；首值 index slow-1。"""
    n = len(highs)
    out: List[Optional[float]] = [None] * n
    try:
        f = int(fast)
        s = int(slow)
    except (TypeError, ValueError):
        return out
    if f < 1 or s < 1 or f > s or n < s:
        return out
    med = [(float(highs[i]) + float(lows[i])) / 2.0 for i in range(n)]
    run_f = sum(med[s - f:s])
    run_s = sum(med[:s])
    for i in range(s - 1, n):
        if i > s - 1:
            run_f += med[i] - med[i - f]
            run_s += med[i] - med[i - s]
        out[i] = run_f / f - run_s / s
    return out


def _custom_value_decimals(values: Sequence[Optional[float]]) -> int:
    """自定义 oscillator 数值显示小数位：按序列绝对值量级自适应（0–4 位）。"""
    mx = 0.0
    for v in values or []:
        if v is not None:
            try:
                f = abs(float(v))
            except (TypeError, ValueError):
                continue
            if math.isfinite(f) and f > mx:
                mx = f
    if mx >= 100.0:
        return 1
    if mx >= 1.0:
        return 2
    if mx >= 0.01:
        return 3
    if mx <= 0.0:
        return 2
    return 4


def _tail_n(seq: Any, n: int) -> List[Any]:
    """取序列末尾 n 项组成新列表；n <= 0 或不可切片时返回 []。"""
    try:
        return list(seq[-n:]) if n > 0 else []
    except Exception:
        return []


def _pine_hex6(value: Any) -> str:
    """Pine 颜色字面量 → #RRGGBB（大写）；非法/na → ''。线程安全纯字符串实现。"""
    try:
        s = str(value or "").strip()
    except Exception:
        return ""
    if not s.startswith("#"):
        return ""
    h = s[1:]
    if len(h) == 4:
        h = "".join(ch * 2 for ch in h)
    if len(h) in (6, 8) and all(ch in "0123456789abcdefABCDEF" for ch in h):
        return "#" + h[:6].upper()
    return ""


def _pine_is_extended_item(item: Dict[str, Any]) -> bool:
    """是否走完整 Pine 引擎（需要异步评估；旧子集脚本仍同步、毫秒级）。"""
    fn = getattr(_pine_engine, "is_extended_pine", None) if _pine_engine is not None else None
    if not callable(fn):
        return False
    try:
        code = str(item.get("pine_code") or "")
        if not code:
            cof = getattr(_pine_engine, "pine_code_of", None)
            if callable(cof):
                code = str(cof(item) or "")
        return bool(fn(code))
    except Exception:
        return False
