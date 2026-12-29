"""周期常量与时间对齐工具。

全系统统一约定：
* K 线时间戳为 **UTC 毫秒**，语义是「该根 K 线的开盘时间」；
* 周期字符串为 ``1m`` / ``5m`` / ``15m`` / ``1h`` / ``4h`` / ``1d``；
* OKX 的 bar 字符串（1H/4H/1Dutc）只在 OKX 适配器内部映射，不污染核心层。
"""
from __future__ import annotations

from typing import Dict, List

MINUTE_MS = 60_000
HOUR_MS = 60 * MINUTE_MS
DAY_MS = 24 * HOUR_MS
WEEK_MS = 7 * DAY_MS

TIMEFRAMES: List[str] = ["1m", "5m", "15m", "1h", "4h", "1d"]

TF_MS: Dict[str, int] = {
    "1m": MINUTE_MS,
    "5m": 5 * MINUTE_MS,
    "15m": 15 * MINUTE_MS,
    "1h": HOUR_MS,
    "4h": 4 * HOUR_MS,
    "1d": DAY_MS,
}

TF_LABELS: Dict[str, str] = {
    "1m": "1 分钟",
    "5m": "5 分钟",
    "15m": "15 分钟",
    "1h": "1 小时",
    "4h": "4 小时",
    "1d": "日线",
}


def is_valid_timeframe(tf: str) -> bool:
    return tf in TF_MS


def tf_to_ms(tf: str) -> int:
    if tf not in TF_MS:
        raise ValueError(f"不支持的周期: {tf!r}，可选 {', '.join(TIMEFRAMES)}")
    return TF_MS[tf]


def align_time(ts_ms: int, tf: str) -> int:
    """向下对齐到周期起点（UTC）。"""
    ms = tf_to_ms(tf)
    return (int(ts_ms) // ms) * ms


def bucket_end(ts_ms: int, tf: str) -> int:
    """该周期 K 线的收盘时间（不含）。"""
    return align_time(ts_ms, tf) + tf_to_ms(tf)
