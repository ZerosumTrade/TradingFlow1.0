"""回测报告共享纯函数与常量（从 backtest_view 拆分；不依赖任何 native 视图模块）。

包含数值/时间格式化、回测范围与数据源解析、年化收益与多空统计、颜色与缓存键等纯 helper。
"""
from __future__ import annotations

import datetime as _dt
import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtGui import QColor

try:  # v4.6 共享年化 helper（lead 提供；尚未落盘时走等价本地回退，结果一致）
    from ..backtest.metrics import (
        result_annualized_return_pct as _bt_shared_annualized,
        result_long_short_stats as _bt_shared_long_short_stats,
        result_period_days as _bt_shared_period_days,
    )
except Exception:  # pragma: no cover - 兼容尚未提供 helper 的分支
    _bt_shared_annualized = None
    _bt_shared_long_short_stats = None
    _bt_shared_period_days = None

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
_EXIT_REASON_CN: Dict[str, str] = {
    "signal_exit": "信号平仓",
    "stop_loss": "止损",
    "take_profit": "止盈",
    "reverse": "反手",
    "end_of_data": "到期平仓",
}


def _num(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


# ---------------------------------------------------------------------------
# v4.2 回测范围（时间范围预设 / 自定义 K 线数量 / 预计区间）
# ---------------------------------------------------------------------------
BT_RANGE_PRESETS: Tuple[Tuple[int, str], ...] = (
    (1, "最近 1 天"),
    (3, "最近 3 天"),
    (7, "最近 7 天"),
    (14, "最近 14 天"),
    (30, "最近 30 天"),
    (90, "最近 90 天"),
    (180, "最近 180 天"),
    (365, "最近 365 天"),
)
# v4.4：combo 特殊 data —— 「16000 根（最大）」快捷项（不是天数）
BT_RANGE_MAX_PRESET = -1
BT_RANGE_MAX_LABEL = "16000 根（最大）"
# v5.0：回测时间区间可选（combo 特殊 data；不是天数）
BT_RANGE_CUSTOM_TIME = -2
BT_RANGE_CUSTOM_TIME_LABEL = "自定义时间区间"
BT_TIME_FMT = "yyyy-MM-dd HH:mm"
BT_RANGE_MIN_BARS = 50
BT_RANGE_MAX_BARS = 16000
BT_RANGE_DEFAULT_BARS = 600
BT_RANGE_STEP = 100
BT_RANGE_TF_MINUTES: Dict[str, int] = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
}


def _bt_tf_minutes(timeframe: Any) -> int:
    tf = str(timeframe or "15m").strip().lower()
    if tf in BT_RANGE_TF_MINUTES:
        return int(BT_RANGE_TF_MINUTES[tf])
    m = re.match(r"^(\d+)\s*m$", tf)
    if m:
        try:
            return max(1, int(m.group(1)))
        except Exception:
            pass
    return 15


def _bt_clamp_bars(value: Any, default: int = BT_RANGE_DEFAULT_BARS) -> int:
    try:
        v = int(round(float(value)))
    except Exception:
        v = int(default)
    return max(BT_RANGE_MIN_BARS, min(BT_RANGE_MAX_BARS, v))


def _bt_last_closed_open_ms(tf: Any, now_ms_value: Optional[int] = None) -> int:
    """最近一根**已收盘** K 线的开盘时间（毫秒，UTC epoch）。"""
    tf_ms = _bt_tf_minutes(tf) * 60000
    now = int(now_ms_value if now_ms_value is not None else time.time() * 1000)
    return (now // tf_ms) * tf_ms - tf_ms


def _bt_range_closed_bars(start_ms: Any, end_ms: Any, tf: Any, now_ms_value: Optional[int] = None) -> int:
    """时间区间 [start,end] 内已收盘 K 线数量（回测实际可用；自动剔除未完成 bar）。"""
    try:
        start = int(start_ms)
        end = int(end_ms)
    except (TypeError, ValueError):
        return 0
    tf_ms = _bt_tf_minutes(tf) * 60000
    now = int(now_ms_value if now_ms_value is not None else time.time() * 1000)
    upper = min(end, now - tf_ms)
    if upper < start:
        return 0
    return int((upper - start) // tf_ms) + 1


def _bt_preset_bars(days: Any, timeframe: Any) -> int:
    """时间范围预设 → K 线数量：clamp(round(days*24*60 / tf_min), 50, 16000)；-1 = 最大 16000 根。"""
    try:
        d = int(days)
    except Exception:
        return BT_RANGE_DEFAULT_BARS
    if d == BT_RANGE_MAX_PRESET:
        return BT_RANGE_MAX_BARS
    if d <= 0:
        return BT_RANGE_DEFAULT_BARS
    raw = float(d) * 24.0 * 60.0 / float(_bt_tf_minutes(timeframe))
    return max(BT_RANGE_MIN_BARS, min(BT_RANGE_MAX_BARS, int(round(raw))))


def _bt_match_preset_days(bars: Any, timeframe: Any) -> int:
    """bars 匹配预设：16000 → -1（最大快捷项）；否则返回天数（优先较小预设）；不匹配 → 0（自定义）。"""
    try:
        b = int(bars)
    except Exception:
        return 0
    if b == BT_RANGE_MAX_BARS:
        return BT_RANGE_MAX_PRESET
    for days, _label in BT_RANGE_PRESETS:
        if _bt_preset_bars(days, timeframe) == b:
            return int(days)
    return 0


def _bt_fmt_duration(minutes: Any) -> str:
    """约合时长：近 6天6小时 / 近 7天 / 近 12小时30分。"""
    try:
        m = max(0, int(round(float(minutes))))
    except Exception:
        m = 0
    d, rem = divmod(m, 1440)
    h, mm = divmod(rem, 60)
    parts: List[str] = []
    if d:
        parts.append("%d天" % d)
    if h:
        parts.append("%d小时" % h)
    if mm:
        parts.append("%d分钟" % mm)
    return "近 " + ("".join(parts) if parts else "0分钟")


def _bt_align_now(tf: str, now_ts: Optional[float] = None) -> _dt.datetime:
    """按当前本地时间对齐到周期边界（1d 对齐本地 00:00；小时/分钟按周期向下取整）。"""
    ts = time.time() if now_ts is None else float(now_ts)
    dt = _dt.datetime.fromtimestamp(ts)
    tf_min = _bt_tf_minutes(tf)
    if tf_min >= 1440:
        return dt.replace(hour=0, minute=0, second=0, microsecond=0)
    total = dt.hour * 60 + dt.minute
    flo = (total // tf_min) * tf_min
    return dt.replace(hour=flo // 60, minute=flo % 60, second=0, microsecond=0)


def _bt_range_estimate(tf: str, bars: Any, now_ts: Optional[float] = None) -> Dict[str, Any]:
    """预计区间：以当前本地时间对齐周期，向前推 bars × tf_min 分钟。"""
    tf_norm = str(tf or "15m").strip().lower() or "15m"
    try:
        b = max(1, int(bars))
    except Exception:
        b = BT_RANGE_DEFAULT_BARS
    tf_min = _bt_tf_minutes(tf_norm)
    end_dt = _bt_align_now(tf_norm, now_ts)
    start_dt = end_dt - _dt.timedelta(minutes=b * tf_min)
    total_min = b * tf_min
    return {
        "timeframe": tf_norm,
        "bars": b,
        "tf_minutes": tf_min,
        "total_minutes": total_min,
        "duration_text": _bt_fmt_duration(total_min),
        "start_ts": int(start_dt.timestamp() * 1000),
        "end_ts": int(end_dt.timestamp() * 1000),
        "start_text": start_dt.strftime("%m-%d %H:%M"),
        "end_text": end_dt.strftime("%m-%d %H:%M"),
    }


# ---------------------------------------------------------------------------
# v4.3 回测数据源（OKX 实盘行情同步 / 合成演示回退）
# ---------------------------------------------------------------------------
BT_SOURCE_OKX_DISPLAY = "OKX 实盘行情（同步实盘）"
BT_SOURCE_SYNTHETIC_DISPLAY = "合成演示数据"


def _bt_source_display(source: Any, is_demo: bool = False) -> str:
    """source id → 展示名；缺失 source_display_name 时的兼容映射。"""
    s = str(source or "").strip()
    low = s.lower()
    if low == "okx":
        return BT_SOURCE_OKX_DISPLAY
    if low == "synthetic":
        return BT_SOURCE_SYNTHETIC_DISPLAY
    if not s:
        return BT_SOURCE_SYNTHETIC_DISPLAY if is_demo else "—"
    return s


def _bt_source_fallback(error: str = "fallback") -> Dict[str, Any]:
    """get_backtest_source 缺失 / 报错 / 返回异常时的优雅回退：合成演示。"""
    return {
        "ok": False,
        "source": "synthetic",
        "display_name": BT_SOURCE_SYNTHETIC_DISPLAY,
        "is_demo": True,
        "live_sync": False,
        "auto": False,
        "reason": "fallback",
        "adapter_id": "",
        "options": [],
        "error": error,
    }


def _bt_normalize_source_info(info: Any) -> Dict[str, Any]:
    """规范化 bridge.get_backtest_source() 返回值；非法/ok=False → 回退合成演示。"""
    if not isinstance(info, dict) or not info or info.get("ok") is False:
        err = str(info.get("error") or "invalid") if isinstance(info, dict) else "invalid"
        return _bt_source_fallback(err)
    src = str(info.get("source") or "").strip()
    if not src:
        return _bt_source_fallback("missing_source")
    is_demo_raw = info.get("is_demo")
    if is_demo_raw is None:
        is_demo = src.lower() == "synthetic" or bool(info.get("source_is_demo"))
    else:
        is_demo = bool(is_demo_raw)
    display = str(info.get("display_name") or "").strip()
    if is_demo and src.lower() == "synthetic":
        display = BT_SOURCE_SYNTHETIC_DISPLAY
    if not display:
        display = _bt_source_display(src, is_demo)
    live_sync = info.get("live_sync")
    live = bool(live_sync) if live_sync is not None else (src.lower() == "okx" and not is_demo)
    if is_demo:
        live = False
    out = dict(info)
    out.update({
        "ok": True,
        "source": src,
        "display_name": display,
        "is_demo": is_demo,
        "live_sync": live,
    })
    return out


def _bt_result_source_info(result: Any) -> Dict[str, Any]:
    """从回测结果解析数据源展示信息（优先 source_display_name；缺省按 source / source_is_demo 映射）。"""
    if not isinstance(result, dict) or not result:
        return _bt_source_fallback("no_result")
    src = str(result.get("source") or "").strip()
    sd_raw = result.get("source_is_demo")
    if sd_raw is None:
        is_demo = src.lower() == "synthetic"
    else:
        is_demo = bool(sd_raw)
    display = str(result.get("source_display_name") or "").strip()
    if not display:
        display = _bt_source_display(src, is_demo)
    if is_demo and src.lower() == "synthetic" and not str(result.get("source_display_name") or "").strip():
        display = BT_SOURCE_SYNTHETIC_DISPLAY
    live_raw = result.get("live_sync")
    if live_raw is None:
        live_sync = src.lower() == "okx" and not is_demo
    else:
        live_sync = bool(live_raw) and not is_demo
    return {
        "ok": True,
        "source": src or ("synthetic" if is_demo else ""),
        "display_name": display or "—",
        "is_demo": is_demo,
        "live_sync": bool(live_sync),
        "from_result": True,
        "reason": "result",
    }


def _bt_fetch_source(bridge: Any) -> Dict[str, Any]:
    """读取 bridge.get_backtest_source()；方法缺失 / 抛错 / 返回异常时回退合成演示（不抛异常）。"""
    getter = getattr(bridge, "get_backtest_source", None)
    if not callable(getter):
        return _bt_source_fallback("missing")
    try:
        raw = getter()
    except Exception:
        return _bt_source_fallback("exception")
    info = _bt_normalize_source_info(raw)
    if not info.get("ok"):
        info["error"] = "invalid"
    return info


# ---------------------------------------------------------------------------
# v4.6 年化收益 / 多仓空仓（空头）分别盈利（旧结果回退；与 tradingflow.backtest.metrics 同口径）
# ---------------------------------------------------------------------------
_BT_YEAR_MS = 365.0 * 86400000.0
_BT_MIN_ANNUALIZE_SPAN_MS = 86400000.0


def _bt_result_span_ms(result: Any) -> Optional[float]:
    """首尾 equity_curve 时间跨度（毫秒）；不足/非法返回 None。"""
    if not isinstance(result, dict):
        return None
    curve = result.get("equity_curve")
    if not isinstance(curve, list) or len(curve) < 2:
        return None
    try:
        p0, p1 = curve[0], curve[-1]
        if not isinstance(p0, dict) or not isinstance(p1, dict):
            return None
        t0 = float(p0.get("time"))
        t1 = float(p1.get("time"))
        if abs(t0) < 1e11:
            t0 *= 1000.0
        if abs(t1) < 1e11:
            t1 *= 1000.0
        if not math.isfinite(t0) or not math.isfinite(t1):
            return None
        span = t1 - t0
        return span if span >= 0 else None
    except Exception:
        return None


def _bt_period_days(result: Any, metrics: Optional[Dict[str, Any]] = None) -> Optional[float]:
    """回测区间天数（优先共享 helper / metrics.period_days；旧结果用首尾曲线时间回退）。"""
    res = result if isinstance(result, dict) else {}
    m = metrics if isinstance(metrics, dict) else (res.get("metrics") if isinstance(res.get("metrics"), dict) else {})
    fn = _bt_shared_period_days
    if callable(fn):
        try:
            v = fn(res)
            fv = _finite_or_none(v)
            if fv is not None:
                return fv
        except Exception:
            pass
    pd = _finite_or_none(m.get("period_days"))
    if pd is not None and pd > 0:
        return pd
    span = _bt_result_span_ms(res)
    if span is not None and span > 0:
        return span / 86400000.0
    return None


def _bt_annualized_return(result: Any, metrics: Optional[Dict[str, Any]] = None) -> Optional[float]:
    """年化收益（%）：新结果 metrics.annualized_return_pct；旧结果按首尾权益/时间回退；<1 天 → None。"""
    res = result if isinstance(result, dict) else {}
    m = metrics if isinstance(metrics, dict) else (res.get("metrics") if isinstance(res.get("metrics"), dict) else {})
    fn = _bt_shared_annualized
    if callable(fn):
        try:
            return _finite_or_none(fn(res))
        except Exception:
            pass
    if "annualized_return_pct" in m:
        fv = _finite_or_none(m.get("annualized_return_pct"))
        if fv is not None:
            return fv
    span = _bt_result_span_ms(res)
    if span is None:
        pd = _finite_or_none(m.get("period_days"))
        if pd is not None and pd > 0:
            span = float(pd) * 86400000.0
    if span is None or span < _BT_MIN_ANNUALIZE_SPAN_MS:
        return None
    initial = _finite_or_none(m.get("initial_balance"))
    final = _finite_or_none(m.get("final_equity"))
    if initial is None or initial <= 0 or final is None:
        return None
    if final <= 0:
        return -100.0
    try:
        val = math.expm1(math.log(final / initial) * (_BT_YEAR_MS / span)) * 100.0
        return round(val, 4) if math.isfinite(val) else None
    except Exception:
        return None


def _bt_long_short_stats(result: Any, metrics: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """多仓(long)/空仓(空头 short)已实现净盈亏与胜率；新结果读 metrics，旧结果由 helper 从 trades 回退。"""
    res = result if isinstance(result, dict) else {}
    fn = _bt_shared_long_short_stats
    if callable(fn):
        try:
            out = fn(res)
            if isinstance(out, dict):
                return dict(out)
        except Exception:
            pass
    m = metrics if isinstance(metrics, dict) else (res.get("metrics") if isinstance(res.get("metrics"), dict) else {})
    trades = res.get("trades") if isinstance(res.get("trades"), list) else []
    out = {
        "long_profit": 0.0,
        "short_profit": 0.0,
        "long_trades": 0,
        "short_trades": 0,
        "long_winning_trades": 0,
        "short_winning_trades": 0,
        "long_win_rate_pct": 0.0,
        "short_win_rate_pct": 0.0,
    }
    for side in ("long", "short"):
        subset = [t for t in trades if isinstance(t, dict) and t.get("side") == side]
        pnl_sum = sum(_num(t.get("pnl"), 0.0) for t in subset)
        wins = sum(1 for t in subset if _num(t.get("pnl"), 0.0) > 0)
        out[side + "_profit"] = round(pnl_sum, 6) if subset else 0.0
        out[side + "_trades"] = len(subset)
        out[side + "_winning_trades"] = wins
        out[side + "_win_rate_pct"] = round(wins * 100.0 / len(subset), 2) if subset else 0.0
    for k in list(out.keys()):
        raw = m.get(k)
        if raw is None:
            continue
        try:
            out[k] = int(raw or 0) if k.endswith("_trades") else round(float(raw), 6)
        except Exception:
            pass
    return out


def _bt_total_return_pct(result: Any, metrics: Optional[Dict[str, Any]] = None) -> Optional[float]:
    res = result if isinstance(result, dict) else {}
    m = metrics if isinstance(metrics, dict) else (res.get("metrics") if isinstance(res.get("metrics"), dict) else {})
    tr = _finite_or_none(m.get("total_return_pct"))
    if tr is not None:
        return tr
    initial = _finite_or_none(m.get("initial_balance"))
    final = _finite_or_none(m.get("final_equity"))
    if initial is not None and initial > 0 and final is not None:
        return (final / initial - 1.0) * 100.0
    return None


def _bt_profit_text(value: Any) -> str:
    fv = _finite_or_none(value)
    if fv is None:
        return "—"
    if abs(fv) < 0.005:
        return "0.00"
    return _fmt_money(fv, signed=True)


def _bt_period_text(pd: Any) -> str:
    """区间天数展示：近 1500 天 / 近 30 天 / 近 6.3 天 / 不足 1 天。"""
    fv = _finite_or_none(pd)
    if fv is None:
        return "区间未知"
    if fv < 1.0:
        return "区间不足 1 天"
    if fv >= 100.0 or abs(fv - round(fv)) < 0.05:
        return "近 %d 天" % int(round(fv))
    return "近 %.1f 天" % fv


def _finite_or_none(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _fmt_time(ms: Any, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """UTC 毫秒 → 本地时间文本；非法值返回 “—”。"""
    try:
        stamp = float(ms)
        if not math.isfinite(stamp):
            return "—"
        if abs(stamp) < 1e11:  # 容错：秒级时间戳
            stamp *= 1000.0
        return _dt.datetime.fromtimestamp(stamp / 1000.0).strftime(fmt)
    except Exception:
        return "—"


def _parse_time_ms(value: Any) -> Optional[float]:
    """解析 ISO 时间串 / 毫秒值，返回毫秒。"""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = float(value)
        return stamp * 1000.0 if abs(stamp) < 1e11 else stamp
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return _dt.datetime.fromisoformat(text).timestamp() * 1000.0
    except Exception:
        return None


def _fmt_money(value: Any, signed: bool = False) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    if signed:
        return f"{number:+,.2f}"
    return f"{number:,.2f}"


def _fmt_pct(value: Any, signed: bool = True) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    if signed:
        return f"{number:+.2f}%"
    return f"{number:.2f}%"


def _fmt_price(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    absolute = abs(number)
    if absolute >= 100.0:
        return f"{number:,.2f}"
    if absolute >= 1.0:
        return f"{number:,.4f}"
    return f"{number:,.6f}"


def _short_symbol(symbol: Any) -> str:
    raw = str(symbol or "—")
    parts = raw.split("-")
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return raw


def _exit_reason_label(reason: Any) -> str:
    raw = str(reason or "—")
    cn = _EXIT_REASON_CN.get(raw)
    if cn:
        return f"{cn} · {raw}"
    return raw


def _compose_error(msg: str, info: Optional[Dict[str, Any]] = None) -> str:
    text = str(msg or "操作失败")
    details = (info or {}).get("details") if isinstance(info, dict) else None
    if isinstance(details, dict):
        errors = details.get("errors")
        if isinstance(errors, (list, tuple)) and errors:
            lines = [str(item) for item in errors[:8] if str(item).strip()]
            if lines:
                text = text.rstrip("：: ") + "：\n• " + "\n• ".join(lines)
    return text


def _qcolor(value: str, alpha: Optional[int] = None) -> QColor:
    color = QColor(value)
    if alpha is not None:
        color.setAlpha(max(0, min(255, int(alpha))))
    return color


# ---------------------------------------------------------------------------
# AI 分析：错误归类 / 敏感信息脱敏 / Markdown 安全渲染 / 默认文件名
# ---------------------------------------------------------------------------
def _result_cache_key(result: Any) -> str:
    """AI 分析缓存键：优先 result_id；极端情况下用对象身份兜底。"""
    if not isinstance(result, dict):
        return ""
    rid = result.get("result_id")
    if rid:
        return str(rid)
    return "__anon__:%d" % id(result)
