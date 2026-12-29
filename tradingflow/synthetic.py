"""确定性的合成 K 线生成器（研究/演示用途，非真实市场数据）。

设计目标：
1. **可复现**：同一 UTC 周内、同一 (symbol, timeframe, seed, base_price)，生成的路径稳定；
   当结束时间推进时，历史 K 线的值保持不变，新的 K 线只是追加在末尾。
2. **跨 limit 一致**：从固定周锚点前 1000 根开始按固定 RNG 前向生成，任意 limit 都是同一路径的尾部。
3. **价格尺度合理**：对数价格均值回归到参考价附近，叠加缓慢的趋势周期与波动聚集，视觉上接近真实行情。

注意：合成数据仅用于离线演示、回测界面联动与自动化测试，**不代表真实市场，不能用于实盘决策**。
"""
from __future__ import annotations

import hashlib
import math
import random
from typing import Any, Dict, List, Optional

from .timeframes import TF_MS, WEEK_MS, align_time
from .utils import now_ms

WARMUP_BARS = 1000
MINUTE_MS = 60_000


def _seed_int(symbol: str, timeframe: str, seed: int) -> int:
    raw = f"{symbol}|{timeframe}|{int(seed)}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


def generate_klines(
    symbol: str,
    timeframe: str,
    limit: int = 300,
    *,
    base_price: float = 100.0,
    volatility: float = 0.001,
    seed: int = 20261224,
    end_time: Optional[int] = None,
    base_volume: float = 1000.0,
) -> List[Dict[str, Any]]:
    """生成按时间升序、以 ``end_time`` 所在周期为最后一根的 K 线。

    :param base_price: 价格均值回归中枢（通常取 symbols.json 的 reference_price）
    :param volatility: 以 1 分钟为基准的单根对数收益标准差
    :param end_time: 最后一根 K 线的开盘时间上界（毫秒）；默认当前时间
    """
    if timeframe not in TF_MS:
        raise ValueError(f"不支持的周期: {timeframe!r}")
    ms = TF_MS[timeframe]
    limit = max(1, min(int(limit), 1000))
    base_price = max(float(base_price), 1e-9)
    end_ms = int(end_time) if end_time is not None else now_ms()
    end_bucket = align_time(end_ms, timeframe)
    anchor = (end_bucket // WEEK_MS) * WEEK_MS
    origin = anchor - WARMUP_BARS * ms
    total = int((end_bucket - origin) // ms) + 1
    rng = random.Random(_seed_int(symbol, timeframe, seed))

    # 周期越长，单根波动越大（按 sqrt 时间缩放）；限制极端值避免演示数据失控。
    sigma = max(1e-5, float(volatility)) * math.sqrt(ms / MINUTE_MS) * 0.95
    sigma = min(sigma, 0.06)
    log_base = math.log(base_price)
    phase = rng.random() * math.tau
    slow_phase = rng.random() * math.tau
    log_prev = log_base + rng.gauss(0.0, sigma * 2.5)
    prev_close = math.exp(log_prev)
    bars: List[Dict[str, Any]] = []

    for idx in range(total):
        t = origin + idx * ms
        # 慢周期趋势 + 波动聚集 + 向参考价温和回归，避免长期漂移失真。
        regime = 0.55 * math.sin(idx / 46.0 + phase) + 0.35 * math.sin(idx / 173.0 + slow_phase)
        vol_factor = 0.70 + 0.55 * (0.5 + 0.5 * math.sin(idx / 29.0 + slow_phase))
        drift = 0.11 * sigma * regime + 0.014 * (log_base - log_prev)
        shock = rng.gauss(0.0, sigma * vol_factor)
        if rng.random() < 0.006:
            # 偶发跳空：制造更真实的插针与突破形态
            shock += rng.choice((-1.0, 1.0)) * sigma * rng.uniform(2.2, 4.0)
        ret = drift + shock
        open_px = prev_close
        close_px = max(open_px * math.exp(ret), base_price * 0.05)
        up_wick = abs(rng.gauss(0.0, sigma * 0.55)) + sigma * 0.12
        down_wick = abs(rng.gauss(0.0, sigma * 0.55)) + sigma * 0.12
        high_px = max(open_px, close_px) * (1.0 + up_wick)
        low_px = min(open_px, close_px) * (1.0 - down_wick)
        low_px = max(low_px, base_price * 0.02)

        volume_scale = math.sqrt(ms / MINUTE_MS)
        direction_boost = 1.0 + min(2.5, abs(ret) / max(sigma, 1e-6) * 0.32)
        volume = (
            max(1.0, float(base_volume))
            * volume_scale
            * direction_boost
            * math.exp(rng.gauss(0.0, 0.34))
            * (0.85 + 0.3 * (0.5 + 0.5 * math.sin(idx / 19.0 + phase)))
        )
        bars.append(
            {
                "time": t,
                "open": round(open_px, 6),
                "high": round(high_px, 6),
                "low": round(low_px, 6),
                "close": round(close_px, 6),
                "volume": round(volume, 4),
            }
        )
        prev_close = close_px
        log_prev = math.log(close_px)

    return bars[-limit:]


def generate_for_symbol(
    symbols: List[Dict[str, Any]],
    symbol: str,
    timeframe: str,
    limit: int = 300,
    *,
    seed: int = 20261224,
    end_time: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """按 symbols.json 中的展示/模拟参数生成。"""
    meta = next((s for s in symbols if s.get("symbol") == symbol), None) or {}
    return generate_klines(
        symbol,
        timeframe,
        limit,
        base_price=float(meta.get("reference_price", 100.0)),
        volatility=float(meta.get("volatility", 0.001)),
        seed=int(seed),
        end_time=end_time,
        base_volume=float(meta.get("base_volume", 1000.0)),
    )
