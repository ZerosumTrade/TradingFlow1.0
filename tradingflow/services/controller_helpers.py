"""controller 纯顶层 helper：回测区间校验 / 数据源错误映射 / K 线清洗。

从 ``controller.py`` 拆出，不依赖 AppController 或 controller 模块；controller 会回导
这些名字，保持 ``controller._bt_range_expected`` 等既有导入路径与行为兼容。
"""
from __future__ import annotations

from typing import Any, Dict, List

from ..datasources import DataSourceError
from ..live.engine import map_error_status
from ..live.errors import LiveError


def _bt_range_expected(start_ms: int, end_ms: int, tf_ms: int, now: int) -> int:
    """区间内已收盘 K 线根数（与 BacktestEngine 的 closed_upper 口径一致）。"""
    closed_upper = min(int(end_ms), int(now) - int(tf_ms))
    if closed_upper < int(start_ms):
        return 0
    return int((closed_upper - int(start_ms)) // int(tf_ms)) + 1


def _validate_bt_range(start_ms: int, end_ms: int, tf_ms: int, now: int) -> int:
    expected = _bt_range_expected(start_ms, end_ms, tf_ms, now)
    if expected > 16000:
        raise LiveError(
            "所选时间区间内约 %d 根已收盘 K 线，超过回测上限 16000 根，请缩短区间或增大周期" % expected,
            "INVALID_ARGUMENT", 400,
        )
    if expected < 10:
        raise LiveError(
            "所选时间区间内已收盘 K 线不足 10 根（约 %d 根），请扩大区间或减小周期" % expected,
            "INVALID_ARGUMENT", 400,
        )
    return expected


def _data_source_live_error(exc: DataSourceError) -> LiveError:
    """DataSourceError → LiveError 的统一 HTTP 映射（网络 502、限频 429、缺数 404/409）。"""
    code = str(getattr(exc, "code", "") or "DATA_SOURCE_ERROR")
    details = getattr(exc, "details", None)
    upstream = details.get("upstream_code") if isinstance(details, dict) else None
    status = map_error_status(upstream or code, default=map_error_status(code, default=400))
    return LiveError(str(getattr(exc, "message", None) or exc), code=code, status=status, details=details)


def _clean_klines(rows: Any, limit: int) -> List[Dict[str, Any]]:
    by_time: Dict[int, Dict[str, Any]] = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        try:
            t = int(row.get("time"))
            o = float(row.get("open"))
            h = float(row.get("high"))
            low = float(row.get("low"))
            c = float(row.get("close"))
            v = float(row.get("volume") or 0.0)
        except (TypeError, ValueError):
            continue
        if t <= 0 or o <= 0 or c <= 0 or h <= 0 or low <= 0:
            continue
        h = max(h, o, c)
        low = min(low, o, c)
        by_time[t] = {"time": t, "open": o, "high": h, "low": low, "close": c, "volume": max(v, 0.0)}
    times = sorted(by_time)
    if limit and len(times) > int(limit):
        times = times[-int(limit):]
    return [by_time[t] for t in times]
