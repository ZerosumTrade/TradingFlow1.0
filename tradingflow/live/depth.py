"""盘口 / 逐笔的合成兜底（仅用于回测、Paper 或真实数据缺失时）。

用户已移除足迹/热力重建功能；本文件只保留：
* ``synthetic_orderbook``：回测模式下由最新价合成的盘口（明确 simulated=True）；
* ``synthetic_trades``：回测/兜底逐笔成交。

实盘模式（Paper / OKX）优先使用交易所适配器返回的真实/模拟盘口与逐笔，不走本文件。
"""
from __future__ import annotations

import hashlib
import random
from typing import Any, Dict, List, Optional

from ..utils import now_ms


def _seed(*parts: Any) -> int:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


def _rng(*parts: Any) -> random.Random:
    return random.Random(_seed(*parts))


def synthetic_orderbook(
    symbol: str,
    last_price: float,
    *,
    depth: int = 10,
    price_precision: int = 4,
    spread_bps: float = 1.6,
    time_ms: Optional[int] = None,
    seed_extra: Any = None,
) -> Dict[str, Any]:
    """由最新价合成盘口：asks 升序（最优在前），bids 降序（最优在前）。"""
    try:
        depth = int(depth)
    except (TypeError, ValueError):
        depth = 10
    depth = max(1, min(depth, 50))
    last_price = float(last_price or 0.0)
    tick = 10.0 ** (-int(price_precision)) if price_precision is not None else 0.01
    tick = tick if tick > 0 else 0.01
    ts = int(time_ms if time_ms is not None else now_ms())
    if last_price <= 0:
        return {"symbol": symbol, "asks": [], "bids": [], "ts": ts, "simulated": True, "last_price": 0.0, "spread": 0.0, "spread_pct": 0.0}
    rng = _rng("book", symbol, ts // 5000, depth, seed_extra)
    half_spread = max(tick, last_price * max(float(spread_bps or 0.0), 0.1) / 10000.0 / 2.0)
    best_ask = last_price + half_spread
    best_bid = max(last_price - half_spread, tick)
    asks: List[Dict[str, float]] = []
    bids: List[Dict[str, float]] = []
    base_size = max(last_price * 0.012, 0.0001) * (0.5 + rng.random())
    for i in range(depth):
        ask_px = round(best_ask + i * tick * 2.0, 10)
        bid_px = round(max(best_bid - i * tick * 2.0, tick), 10)
        ask_sz = base_size * (0.35 + 1.4 * rng.random()) * (1.0 + 0.12 * i)
        bid_sz = base_size * (0.35 + 1.4 * rng.random()) * (1.0 + 0.12 * i)
        asks.append({"price": float(ask_px), "size": round(float(ask_sz), 6)})
        bids.append({"price": float(bid_px), "size": round(float(bid_sz), 6)})
    spread = asks[0]["price"] - bids[0]["price"] if asks and bids else 0.0
    return {
        "symbol": symbol,
        "asks": asks,
        "bids": bids,
        "ts": ts,
        "simulated": True,
        "last_price": float(last_price),
        "spread": round(float(spread), 10),
        "spread_pct": round(float(spread) / last_price * 100.0, 6) if last_price else 0.0,
    }


def synthetic_trades(
    symbol: str,
    last_price: float,
    *,
    count: int = 30,
    time_ms: Optional[int] = None,
    seed_extra: Any = None,
) -> List[Dict[str, Any]]:
    """由最新价合成逐笔成交（side 买/卖随机，价格围绕最新价）。"""
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 30
    count = max(1, min(count, 200))
    last_price = float(last_price or 0.0)
    ts0 = int(time_ms if time_ms is not None else now_ms())
    rng = _rng("trades", symbol, ts0 // 3000, count, seed_extra)
    if last_price <= 0:
        return []
    rows: List[Dict[str, Any]] = []
    price = last_price
    base_size = max(last_price * 0.0004, 0.0001)
    for i in range(count):
        ts = ts0 - (count - 1 - i) * max(1, 350 + int(rng.random() * 900))
        side = "buy" if rng.random() < 0.52 else "sell"
        drift = last_price * rng.uniform(-0.00035, 0.00035)
        px = max(round(price + drift, 10), 1e-9)
        price = px
        size = base_size * (0.2 + 2.2 * rng.random())
        rows.append({
            "id": "simtr_%s_%s_%d" % (symbol, ts, i),
            "symbol": symbol,
            "price": float(round(px, 8)),
            "size": round(float(size), 6),
            "side": side,
            "ts": int(ts),
        })
    rows.sort(key=lambda r: r["ts"])
    return rows
