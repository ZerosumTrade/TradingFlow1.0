"""资金脉冲 Smart Money Pulse —— TradingFlow 外部指标示例（仅标准库）。

这个脚本演示外部 Python 指标程序的约定：::

    def calculate(payload) -> {"values": list, "meta": dict}

``payload`` 由 TradingFlow 传入::

    {"indicator": "smart_money_pulse", "params": {"period": 8, "volume_window": 20},
     "symbol": "BTC-USDT-SWAP", "timeframe": "5m", "klines": [{time,open,high,low,close,volume}, ...]}

返回值 ``values`` 与 ``klines`` 等长、按时间升序；warmup 阶段为 ``None``。所有计算严格因果
（第 i 根只使用 0..i 的数据），因此可以直接用于历史回测与实盘。

思路（量价位置 + 动量 + 成交量异常，平滑后映射到 [-100, 100]）
----------------------------------------------------------------
1. **资金流方向 CMF**：每根 K 线用收盘价在当根高低区间中的位置构造资金流乘数
   ``mfm = ((close-low) - (high-close)) / (high-low)``（[-1, 1]），按成交量加权后在
   ``volume_window`` 窗口内求和，得到 Chaikin 资金流 ``cmf``。
2. **动量强度**：``period`` 根价格变动率除以同窗口的平均真实波幅（ATR 近似），避免不同
   标的、不同周期的波动尺度差异；用 ``tanh`` 压缩到 [-1, 1]。
3. **成交量异常**：当前成交量 / 最近 ``volume_window`` 根均量，偏离 1 的部分用 ``tanh``
   压缩，放大量能确认的方向。
4. **合成与平滑**：``raw = 0.58*cmf + 0.20*tanh(mom/2) + 0.10*tanh((vr-1)/0.8)``，
   再对 ``raw`` 做 ``period`` 周期 EMA 平滑，最后 ``pulse = 100 * tanh(smoothed * 2.4)``。

脉冲 > 0 表示资金流入/量价偏多，< 0 表示流出/偏空；绝对值越大脉冲越强。
该指标仅用于演示与研究，不构成投资建议。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

INDICATOR_ID = "smart_money_pulse"
DEFAULT_PERIOD = 8
DEFAULT_VOLUME_WINDOW = 20
MIN_PERIOD = 2
MAX_PERIOD = 40
MIN_VOLUME_WINDOW = 5
MAX_VOLUME_WINDOW = 80


def _number(bar: Any, key: str, index: int) -> float:
    if not isinstance(bar, dict):
        raise ValueError("klines[%d] 不是对象" % index)
    raw = bar.get(key)
    if raw is None or isinstance(raw, bool):
        raise ValueError("klines[%d] 缺少字段 %s" % (index, key))
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("klines[%d].%s 不是有限数字" % (index, key))
    return value


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, numeric))


def _ema_optional(values: Sequence[Optional[float]], period: int) -> List[Optional[float]]:
    """对带前置 None 的序列做 EMA（首个 period 个有效值的均值为种子）。"""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    first: Optional[int] = None
    for i, value in enumerate(values):
        if value is not None:
            first = i
            break
    if first is None or n < first + period:
        return out
    seed = sum(values[first : first + period]) / period  # type: ignore[arg-type]
    out[first + period - 1] = seed
    alpha = 2.0 / (period + 1.0)
    prev = seed
    for i in range(first + period, n):
        value = values[i]
        if value is None:
            out[i] = None
            continue
        prev = alpha * value + (1.0 - alpha) * prev
        out[i] = prev
    return out


def calculate(payload: Dict[str, Any]) -> Dict[str, Any]:
    """计算资金脉冲；返回 ``{"values": [...], "meta": {...}}``。"""
    if not isinstance(payload, dict):
        raise ValueError("payload 必须是对象")
    params = payload.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("params 必须是对象")
    period = _clamp_int(params.get("period"), DEFAULT_PERIOD, MIN_PERIOD, MAX_PERIOD)
    volume_window = _clamp_int(
        params.get("volume_window"), DEFAULT_VOLUME_WINDOW, MIN_VOLUME_WINDOW, MAX_VOLUME_WINDOW
    )
    raw_klines = payload.get("klines") or []
    if not isinstance(raw_klines, list):
        raise ValueError("klines 必须是数组")
    n = len(raw_klines)
    out: List[Optional[float]] = [None] * n
    meta: Dict[str, Any] = {
        "indicator": INDICATOR_ID,
        "period": period,
        "volume_window": volume_window,
        "warmup": 0,
        "formula": "100*tanh(EMA(0.58*CMF+0.20*tanh(momentum/2)+0.10*tanh((vol_ratio-1)/0.8), period)*2.4)",
    }
    if n == 0:
        return {"values": out, "meta": meta}

    closes: List[float] = []
    highs: List[float] = []
    lows: List[float] = []
    volumes: List[float] = []
    for i, bar in enumerate(raw_klines):
        highs.append(_number(bar, "high", i))
        lows.append(_number(bar, "low", i))
        closes.append(_number(bar, "close", i))
        volumes.append(_number(bar, "volume", i))

    # 真实波幅 TR（Wilder 定义，第一根用 high-low）。
    true_ranges: List[float] = [0.0] * n
    true_ranges[0] = max(highs[0] - lows[0], 0.0)
    for i in range(1, n):
        true_ranges[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )

    # 资金流乘数 × 成交量；窗口求和得到 CMF。
    money_flow: List[float] = [0.0] * n
    for i in range(n):
        span = highs[i] - lows[i]
        if span > 0:
            mfm = ((closes[i] - lows[i]) - (highs[i] - closes[i])) / span
        else:
            mfm = 0.0
        money_flow[i] = mfm * volumes[i]

    warmup = max(period, volume_window - 1)
    raw: List[Optional[float]] = [None] * n
    # 预计算成交量与资金流的前缀和，保证 O(n)。
    vol_prefix = [0.0] * (n + 1)
    flow_prefix = [0.0] * (n + 1)
    tr_prefix = [0.0] * (n + 1)
    for i in range(n):
        vol_prefix[i + 1] = vol_prefix[i] + volumes[i]
        flow_prefix[i + 1] = flow_prefix[i] + money_flow[i]
        tr_prefix[i + 1] = tr_prefix[i] + true_ranges[i]

    for i in range(warmup, n):
        start = i - volume_window + 1
        total_volume = vol_prefix[i + 1] - vol_prefix[start]
        if total_volume > 0:
            cmf = (flow_prefix[i + 1] - flow_prefix[start]) / total_volume
        else:
            cmf = 0.0
        average_volume = total_volume / volume_window
        volume_ratio = (volumes[i] / average_volume) if average_volume > 0 else 1.0
        atr = (tr_prefix[i + 1] - tr_prefix[i - period + 1]) / period
        prior_close = closes[i - period]
        momentum = (closes[i] / prior_close - 1.0) if prior_close != 0 else 0.0
        atr_pct = (atr / closes[i]) if closes[i] else 0.0
        momentum_norm = (momentum / atr_pct) if atr_pct > 1e-12 else 0.0
        raw[i] = (
            0.58 * cmf
            + 0.20 * math.tanh(momentum_norm / 2.0)
            + 0.10 * math.tanh((volume_ratio - 1.0) / 0.8)
        )

    smoothed = _ema_optional(raw, period)
    for i, value in enumerate(smoothed):
        if value is not None:
            out[i] = 100.0 * math.tanh(value * 2.4)
    meta["warmup"] = min(n, warmup + period - 1)
    return {"values": out, "meta": meta}


__all__ = ["calculate", "INDICATOR_ID", "DEFAULT_PERIOD", "DEFAULT_VOLUME_WINDOW"]


if __name__ == "__main__":  # 手动调试：echo '<JSON payload>' | python smart_money_pulse.py
    import json
    import sys

    data = json.load(sys.stdin)
    print(json.dumps(calculate(data), ensure_ascii=False))
