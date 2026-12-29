"""内置技术指标：元数据 + 纯函数实现。

设计约定
========
* 每个指标返回与 ``klines`` 等长的 ``list[float | None]``；warmup 阶段为 ``None``。
* 计算严格因果：下标 ``i`` 的结果只依赖 ``klines[0..i]``，因此截断末尾 K 线不会
  改变此前任何一根的值（无未来函数）。
* 不使用任何第三方库；所有除法都做了零值保护。

公式备忘
========
* EMA：以首个 ``period`` 个值的 SMA 为种子，``alpha = 2 / (period + 1)``。
* RSI：Wilder 平滑（首个均值为前 ``period`` 个涨跌幅的算术平均），0–100。
* ATR：TR[0] = high - low，Wilder 平滑。
* MACD：DIF = EMA(fast) - EMA(slow)，DEA = EMA(DIF, signal)，柱 = DIF - DEA。
* 布林：中轨 = SMA(close, period)，标准差为总体标准差（ddof=0）。
* VWAP：``sum(typical * volume) / sum(volume)``，typical = (H + L + C) / 3；
  ``period=0`` 表示从第一根开始累计。
* 量比：``volume / SMA(volume, period)``（窗口含当前根）。
* ROC：``(source[i] / source[i-period] - 1) * 100``。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

from .errors import IndicatorError

SOURCE_OPTIONS: List[Dict[str, str]] = [
    {"value": "close", "label": "收盘价 close"},
    {"value": "open", "label": "开盘价 open"},
    {"value": "high", "label": "最高价 high"},
    {"value": "low", "label": "最低价 low"},
    {"value": "hl2", "label": "中价 (H+L)/2"},
    {"value": "hlc3", "label": "典型价 (H+L+C)/3"},
    {"value": "ohlc4", "label": "均价 (O+H+L+C)/4"},
    {"value": "volume", "label": "成交量 volume"},
]

SOURCE_VALUES = tuple(option["value"] for option in SOURCE_OPTIONS)


def _param(
    name: str,
    label: str,
    ptype: str,
    default: Any,
    *,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
    step: Optional[float] = None,
    options: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    spec: Dict[str, Any] = {
        "name": name,
        "label": label,
        "type": ptype,
        "default": default,
    }
    if min_value is not None:
        spec["min"] = min_value
    if max_value is not None:
        spec["max"] = max_value
    if step is not None:
        spec["step"] = step
    if options is not None:
        spec["options"] = [dict(option) for option in options]
    return spec


def _source_param() -> Dict[str, Any]:
    return _param("source", "价格来源", "select", "close", options=SOURCE_OPTIONS)


BUILTIN_SPECS: List[Dict[str, Any]] = [
    {
        "id": "sma",
        "name": "SMA 简单移动平均",
        "description": "最近 period 根价格来源的算术平均；warmup 为 None。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
            _source_param(),
        ],
    },
    {
        "id": "ema",
        "name": "EMA 指数移动平均",
        "description": "以 SMA 为种子的指数移动平均，alpha=2/(period+1)。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
            _source_param(),
        ],
    },
    {
        "id": "rsi",
        "name": "RSI 相对强弱指数",
        "description": "Wilder 平滑的相对强弱指标，取值 0–100；warmup 为 None。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=200, step=1),
            _source_param(),
        ],
    },
    {
        "id": "atr",
        "name": "ATR 平均真实波幅",
        "description": "Wilder 平滑的真实波幅；TR[0]=high-low。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "macd_hist",
        "name": "MACD 柱",
        "description": "DIF=EMA(fast)-EMA(slow)，柱=DIF-EMA(DIF, signal)；warmup 为 None。",
        "params": [
            _param("fast", "快线周期", "int", 12, min_value=1, max_value=200, step=1),
            _param("slow", "慢线周期", "int", 26, min_value=2, max_value=300, step=1),
            _param("signal", "信号周期", "int", 9, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "bb_percent_b",
        "name": "布林 %B",
        "description": "(close-lower)/(upper-lower)，上下轨=中轨±mult×总体标准差；带宽为 0 时取 0.5。",
        "params": [
            _param("period", "周期", "int", 20, min_value=2, max_value=500, step=1),
            _param("mult", "标准差倍数", "float", 2.0, min_value=0.1, max_value=10.0, step=0.1),
        ],
    },
    {
        "id": "bb_width",
        "name": "布林带宽",
        "description": "(upper-lower)/mid，中轨为 0 时取 0；用于观察波动收放。",
        "params": [
            _param("period", "周期", "int", 20, min_value=2, max_value=500, step=1),
            _param("mult", "标准差倍数", "float", 2.0, min_value=0.1, max_value=10.0, step=0.1),
        ],
    },
    {
        "id": "vwap",
        "name": "VWAP 成交量加权均价",
        "description": "滚动 VWAP：sum(典型价×成交量)/sum(成交量)；period=0 表示累计 VWAP。",
        "params": [
            _param("period", "周期（0=累计）", "int", 20, min_value=0, max_value=1000, step=1),
        ],
    },
    {
        "id": "volume_ratio",
        "name": "量比",
        "description": "当前成交量 / 最近 period 根成交量均值（含当前根）；均量为 0 时为 None。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "roc",
        "name": "ROC 变动率",
        "description": "(source[i]/source[i-period]-1)×100（百分比）；基期为 0 时为 None。",
        "params": [
            _param("period", "周期", "int", 12, min_value=1, max_value=500, step=1),
            _source_param(),
        ],
    },
    # ============================================================ v5.0 新增（33 个主流单序列指标）
    {
        "id": "wma",
        "name": "WMA 加权移动平均",
        "description": "线性加权移动平均：最近一根权重最大（权重 1..period）；warmup 为 None。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
            _source_param(),
        ],
    },
    {
        "id": "hma",
        "name": "HMA Hull 移动平均",
        "description": "Hull MA：WMA(2×WMA(source,period/2)-WMA(source,period), round(sqrt(period)))；响应更快、滞后更小。",
        "params": [
            _param("period", "周期", "int", 20, min_value=2, max_value=500, step=1),
            _source_param(),
        ],
    },
    {
        "id": "dema",
        "name": "DEMA 双指数移动平均",
        "description": "2×EMA(source,period) - EMA(EMA(source,period),period)；warmup 约 2×period-2。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
            _source_param(),
        ],
    },
    {
        "id": "tema",
        "name": "TEMA 三指数移动平均",
        "description": "3×EMA1 - 3×EMA2 + EMA3（三重 EMA 组合）；warmup 约 3×period-3。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
            _source_param(),
        ],
    },
    {
        "id": "vwma",
        "name": "VWMA 成交量加权移动平均",
        "description": "sum(close×volume, period)/sum(volume, period)；窗口成交量为 0 时为 None。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "cci",
        "name": "CCI 顺势指标",
        "description": "(TP-SMA(TP,period))/(0.015×平均绝对偏差)，TP=(H+L+C)/3；偏差为 0 时取 0。",
        "params": [
            _param("period", "周期", "int", 20, min_value=2, max_value=500, step=1),
        ],
    },
    {
        "id": "williams_r",
        "name": "Williams %R 威廉指标",
        "description": "-100×(HH-close)/(HH-LL)，区间 -100..0（越接近 -100 越超卖）；HH=LL 时取 -50。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "stoch_k",
        "name": "Stochastic %K 随机指标",
        "description": "raw %K=100×(close-LL)/(HH-LL)，再取 smooth 期 SMA；HH=LL 时 raw=50。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=500, step=1),
            _param("smooth", "K 平滑", "int", 3, min_value=1, max_value=50, step=1),
        ],
    },
    {
        "id": "stoch_d",
        "name": "Stochastic %D 随机指标",
        "description": "%K（raw %K 经 smooth_k 期 SMA）再取 smooth_d 期 SMA；范围 0..100。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=500, step=1),
            _param("smooth_k", "K 平滑", "int", 3, min_value=1, max_value=50, step=1),
            _param("smooth_d", "D 平滑", "int", 3, min_value=1, max_value=50, step=1),
        ],
    },
    {
        "id": "stoch_rsi",
        "name": "Stoch RSI 随机相对强弱",
        "description": "对 RSI 在 stoch_period 窗口内归一化后再取 smooth 期 SMA（输出 %K）；区间 0..100。",
        "params": [
            _param("rsi_period", "RSI 周期", "int", 14, min_value=2, max_value=200, step=1),
            _param("stoch_period", "随机窗口", "int", 14, min_value=2, max_value=200, step=1),
            _param("smooth", "平滑", "int", 3, min_value=1, max_value=50, step=1),
        ],
    },
    {
        "id": "mfi",
        "name": "MFI 资金流量指标",
        "description": "典型价涨跌对应的资金流入/流出比，0..100；周期内无资金流时取 50。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "obv",
        "name": "OBV 能量潮",
        "description": "收盘上涨加成交量、下跌减成交量、持平不变；smooth>1 时再取 SMA 平滑。",
        "params": [
            _param("smooth", "平滑周期（1=原始 OBV）", "int", 1, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "adx",
        "name": "ADX 平均趋向指数",
        "description": "由 +DI/-DI 得 DX，再对 DX 做 Wilder 平滑（period）；通常 >25 表示趋势较强；warmup 约 2×period。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "plus_di",
        "name": "+DI 上升方向指标",
        "description": "Wilder 平滑的 +DM / TR ×100，0..100；与 minus_di 配合判断多空方向。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "minus_di",
        "name": "-DI 下降方向指标",
        "description": "Wilder 平滑的 -DM / TR ×100，0..100；大于 +DI 时偏空。",
        "params": [
            _param("period", "周期", "int", 14, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "trix",
        "name": "TRIX 三重指数平滑变动率",
        "description": "三重 EMA(period) 的 1 期 ROC×100（百分比）；warmup 约 3×period-2。",
        "params": [
            _param("period", "周期", "int", 15, min_value=1, max_value=200, step=1),
        ],
    },
    {
        "id": "ao",
        "name": "AO 动量震荡",
        "description": "SMA(中价,fast)-SMA(中价,slow)，中价=(H+L)/2；warmup slow-1。",
        "params": [
            _param("fast", "快线周期", "int", 5, min_value=1, max_value=100, step=1),
            _param("slow", "慢线周期", "int", 34, min_value=2, max_value=500, step=1),
        ],
    },
    {
        "id": "cmf",
        "name": "CMF 蔡金资金流",
        "description": "sum(资金流乘数×volume)/sum(volume)，乘数=((C-L)-(H-C))/(H-L)；区间 -1..1，H=L 乘数 0、量 0 取 0。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "aroon_up",
        "name": "Aroon Up 阿隆上升",
        "description": "100×(period-距最高价周期数)/period（窗口 period+1）；0..100，越高表示近期高点越近。",
        "params": [
            _param("period", "周期", "int", 25, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "aroon_down",
        "name": "Aroon Down 阿隆下降",
        "description": "100×(period-距最低价周期数)/period（窗口 period+1）；0..100，越高表示近期低点越近。",
        "params": [
            _param("period", "周期", "int", 25, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "donchian_upper",
        "name": "Donchian 上轨",
        "description": "最近 period 根最高价（唐奇安通道上轨）；warmup period-1。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "donchian_mid",
        "name": "Donchian 中轨",
        "description": "(上轨+下轨)/2，上/下轨为最近 period 根最高/最低价。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "donchian_lower",
        "name": "Donchian 下轨",
        "description": "最近 period 根最低价（唐奇安通道下轨）；warmup period-1。",
        "params": [
            _param("period", "周期", "int", 20, min_value=1, max_value=500, step=1),
        ],
    },
    {
        "id": "keltner_upper",
        "name": "Keltner 上轨",
        "description": "EMA(close,period)+mult×ATR(atr_period, Wilder)；warmup max(period,atr_period)-1。",
        "params": [
            _param("period", "EMA 周期", "int", 20, min_value=1, max_value=500, step=1),
            _param("atr_period", "ATR 周期", "int", 10, min_value=1, max_value=200, step=1),
            _param("mult", "ATR 倍数", "float", 2.0, min_value=0.1, max_value=20.0, step=0.1),
        ],
    },
    {
        "id": "keltner_mid",
        "name": "Keltner 中轨",
        "description": "EMA(close,period)；与上/下轨共同组成肯特纳通道。",
        "params": [
            _param("period", "EMA 周期", "int", 20, min_value=1, max_value=500, step=1),
            _param("atr_period", "ATR 周期", "int", 10, min_value=1, max_value=200, step=1),
            _param("mult", "ATR 倍数", "float", 2.0, min_value=0.1, max_value=20.0, step=0.1),
        ],
    },
    {
        "id": "keltner_lower",
        "name": "Keltner 下轨",
        "description": "EMA(close,period)-mult×ATR(atr_period, Wilder)；warmup max(period,atr_period)-1。",
        "params": [
            _param("period", "EMA 周期", "int", 20, min_value=1, max_value=500, step=1),
            _param("atr_period", "ATR 周期", "int", 10, min_value=1, max_value=200, step=1),
            _param("mult", "ATR 倍数", "float", 2.0, min_value=0.1, max_value=20.0, step=0.1),
        ],
    },
    {
        "id": "supertrend",
        "name": "SuperTrend 趋势线",
        "description": "ATR(period, Wilder) 带宽：HL2±factor×ATR，按价格突破翻转得到趋势线（多头取下轨、空头取上轨）；warmup period-1。",
        "params": [
            _param("period", "ATR 周期", "int", 10, min_value=1, max_value=200, step=1),
            _param("factor", "ATR 倍数", "float", 3.0, min_value=0.1, max_value=20.0, step=0.1),
        ],
    },
    {
        "id": "supertrend_dir",
        "name": "SuperTrend 方向",
        "description": "SuperTrend 方向：1=多头（价格在趋势线上方），-1=空头；warmup period-1 为 None。",
        "params": [
            _param("period", "ATR 周期", "int", 10, min_value=1, max_value=200, step=1),
            _param("factor", "ATR 倍数", "float", 3.0, min_value=0.1, max_value=20.0, step=0.1),
        ],
    },
    {
        "id": "psar",
        "name": "PSAR 抛物线转向",
        "description": "抛物线转向点：AF 从 step 起、每次创新极值加 step、上限 max_step；首根为 None。",
        "params": [
            _param("step", "加速因子步长", "float", 0.02, min_value=0.001, max_value=0.2, step=0.001),
            _param("max_step", "最大加速因子", "float", 0.2, min_value=0.01, max_value=1.0, step=0.01),
        ],
    },
    {
        "id": "ichimoku_tenkan",
        "name": "一目转换线 Tenkan",
        "description": "(最近 period 根最高价+最低价)/2；未做前移位移，保持因果对齐。",
        "params": [
            _param("period", "周期", "int", 9, min_value=2, max_value=200, step=1),
        ],
    },
    {
        "id": "ichimoku_kijun",
        "name": "一目基准线 Kijun",
        "description": "(最近 period 根最高价+最低价)/2（常用 26）；未做前移位移。",
        "params": [
            _param("period", "周期", "int", 26, min_value=2, max_value=200, step=1),
        ],
    },
    {
        "id": "ichimoku_span_a",
        "name": "一目先行带 A",
        "description": "(转换线+基准线)/2，转换线周期 tenkan、基准线周期 kijun；未做前移位移。",
        "params": [
            _param("tenkan", "转换线周期", "int", 9, min_value=2, max_value=200, step=1),
            _param("kijun", "基准线周期", "int", 26, min_value=2, max_value=200, step=1),
        ],
    },
    {
        "id": "ichimoku_span_b",
        "name": "一目先行带 B",
        "description": "(最近 period 根最高价+最低价)/2（常用 52）；未做前移位移。",
        "params": [
            _param("period", "周期", "int", 52, min_value=2, max_value=500, step=1),
        ],
    },
]

BUILTIN_IDS: List[str] = [spec["id"] for spec in BUILTIN_SPECS]
BUILTIN_MAP: Dict[str, Dict[str, Any]] = {spec["id"]: spec for spec in BUILTIN_SPECS}


# --------------------------------------------------------------------------- 数据读取
def _bar_number(bar: Any, key: str, index: int) -> float:
    if not isinstance(bar, dict):
        raise IndicatorError(f"K 线数据非法：第 {index + 1} 根不是对象", code="DATA_INVALID")
    raw = bar.get(key)
    if raw is None or isinstance(raw, bool):
        raise IndicatorError(
            f"K 线数据非法：第 {index + 1} 根缺少有效字段 {key}", code="DATA_INVALID"
        )
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise IndicatorError(
            f"K 线数据非法：第 {index + 1} 根的 {key} 不是数字", code="DATA_INVALID"
        )
    if not math.isfinite(value):
        raise IndicatorError(
            f"K 线数据非法：第 {index + 1} 根的 {key} 不是有限数字", code="DATA_INVALID"
        )
    return value


def _validate_klines(klines: Any) -> List[Dict[str, Any]]:
    if not isinstance(klines, (list, tuple)):
        raise IndicatorError("K 线数据必须是数组", code="DATA_INVALID")
    for idx, bar in enumerate(klines):
        if not isinstance(bar, dict):
            raise IndicatorError(f"K 线数据非法：第 {idx + 1} 根不是对象", code="DATA_INVALID")
    return list(klines)


def extract_source(klines: Any, source: str = "close") -> List[float]:
    """按 ``source`` 提取价格序列（校验字段并转 float）。"""
    bars = _validate_klines(klines)
    if source not in SOURCE_VALUES:
        raise IndicatorError(f"不支持的价格来源: {source!r}", code="PARAM_INVALID")
    out: List[float] = []
    for idx, bar in enumerate(bars):
        if source in ("open", "high", "low", "close", "volume"):
            out.append(_bar_number(bar, source, idx))
        elif source == "hl2":
            out.append((_bar_number(bar, "high", idx) + _bar_number(bar, "low", idx)) / 2.0)
        elif source == "hlc3":
            out.append(
                (
                    _bar_number(bar, "high", idx)
                    + _bar_number(bar, "low", idx)
                    + _bar_number(bar, "close", idx)
                )
                / 3.0
            )
        elif source == "ohlc4":
            out.append(
                (
                    _bar_number(bar, "open", idx)
                    + _bar_number(bar, "high", idx)
                    + _bar_number(bar, "low", idx)
                    + _bar_number(bar, "close", idx)
                )
                / 4.0
            )
        else:  # pragma: no cover - 由上面的白名单保证
            raise IndicatorError(f"不支持的价格来源: {source!r}", code="PARAM_INVALID")
    return out


def _clean(values: Sequence[Optional[float]]) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for value in values:
        if value is None:
            out.append(None)
        elif math.isfinite(value):
            out.append(float(value))
        else:
            out.append(None)
    return out


# --------------------------------------------------------------------------- 基础算法
def _sma(values: Sequence[float], period: int) -> List[Optional[float]]:
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    running = 0.0
    for i in range(n):
        running += values[i]
        if i >= period:
            running -= values[i - period]
        if i >= period - 1:
            out[i] = running / period
    return out


def _ema_from(values: Sequence[float], period: int, first_valid: int) -> List[Optional[float]]:
    """对从 ``first_valid`` 起有效的序列做 EMA（SMA 种子）。"""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or first_valid < 0 or n < first_valid + period:
        return out
    seed = sum(values[first_valid : first_valid + period]) / period
    seed_index = first_valid + period - 1
    out[seed_index] = seed
    alpha = 2.0 / (period + 1.0)
    prev = seed
    for i in range(seed_index + 1, n):
        prev = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def _first_valid(values: Sequence[Optional[float]]) -> Optional[int]:
    for i, value in enumerate(values):
        if value is not None:
            return i
    return None


def _bb(closes: Sequence[float], period: int, mult: float) -> Dict[str, List[Optional[float]]]:
    n = len(closes)
    mid: List[Optional[float]] = [None] * n
    upper: List[Optional[float]] = [None] * n
    lower: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return {"mid": mid, "upper": upper, "lower": lower, "std": [None] * n}
    stds: List[Optional[float]] = [None] * n
    for i in range(period - 1, n):
        window = closes[i - period + 1 : i + 1]
        mean = sum(window) / period
        variance = sum((x - mean) ** 2 for x in window) / period
        std = math.sqrt(max(variance, 0.0))
        mid[i] = mean
        upper[i] = mean + mult * std
        lower[i] = mean - mult * std
        stds[i] = std
    return {"mid": mid, "upper": upper, "lower": lower, "std": stds}


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss <= 0.0:
        return 50.0 if avg_gain <= 0.0 else 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


# --------------------------------------------------------------------------- 指标实现
def _calc_sma(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    return _clean(_sma(values, int(params["period"])))


def _calc_ema(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    return _clean(_ema_from(values, int(params["period"]), 0))


def _calc_rsi(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    period = int(params["period"])
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n <= period:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        delta = values[i] - values[i - 1]
        if delta > 0:
            gains += delta
        else:
            losses -= delta
    avg_gain = gains / period
    avg_loss = losses / period
    out[period] = _rsi_value(avg_gain, avg_loss)
    for i in range(period + 1, n):
        delta = values[i] - values[i - 1]
        gain = delta if delta > 0 else 0.0
        loss = -delta if delta < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = _rsi_value(avg_gain, avg_loss)
    return _clean(out)


def _atr_values(bars: List[Dict[str, Any]], period: int) -> List[Optional[float]]:
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    highs = [_bar_number(bar, "high", i) for i, bar in enumerate(bars)]
    lows = [_bar_number(bar, "low", i) for i, bar in enumerate(bars)]
    closes = [_bar_number(bar, "close", i) for i, bar in enumerate(bars)]
    tr: List[float] = [0.0] * n
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
    atr = sum(tr[:period]) / period
    out[period - 1] = atr
    for i in range(period, n):
        atr = (atr * (period - 1) + tr[i]) / period
        out[i] = atr
    return out


def _calc_atr(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    return _clean(_atr_values(bars, int(params["period"])))


def _calc_macd_hist(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, "close")
    fast = int(params["fast"])
    slow = int(params["slow"])
    signal = int(params["signal"])
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if fast >= slow or fast <= 0 or slow <= 0 or signal <= 0:
        return out
    ema_fast = _ema_from(values, fast, 0)
    ema_slow = _ema_from(values, slow, 0)
    dif: List[Optional[float]] = [None] * n
    first_dif: Optional[int] = None
    for i in range(n):
        if ema_fast[i] is not None and ema_slow[i] is not None:
            dif[i] = ema_fast[i] - ema_slow[i]
            if first_dif is None:
                first_dif = i
    if first_dif is None:
        return out
    # DIF 从 first_dif 起连续有效；在其上做 EMA 作为 DEA。
    start = first_dif
    seed_index = start + signal - 1
    if seed_index >= n:
        return out
    seed = sum(dif[start : start + signal]) / signal  # type: ignore[arg-type]
    dea: List[Optional[float]] = [None] * n
    dea[seed_index] = seed
    alpha = 2.0 / (signal + 1.0)
    prev = seed
    for i in range(seed_index + 1, n):
        prev = alpha * dif[i] + (1.0 - alpha) * prev  # type: ignore[operator]
        dea[i] = prev
    for i in range(seed_index, n):
        if dif[i] is not None and dea[i] is not None:
            out[i] = dif[i] - dea[i]
    return _clean(out)


def _calc_bb_percent_b(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    closes = extract_source(klines, "close")
    bands = _bb(closes, int(params["period"]), float(params["mult"]))
    out: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        upper = bands["upper"][i]
        lower = bands["lower"][i]
        if upper is None or lower is None:
            continue
        span = upper - lower
        out[i] = (closes[i] - lower) / span if span > 0 else 0.5
    return _clean(out)


def _calc_bb_width(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    closes = extract_source(klines, "close")
    bands = _bb(closes, int(params["period"]), float(params["mult"]))
    out: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        upper = bands["upper"][i]
        lower = bands["lower"][i]
        mid = bands["mid"][i]
        if upper is None or lower is None or mid is None:
            continue
        out[i] = (upper - lower) / mid if mid != 0 else 0.0
    return _clean(out)


def _calc_vwap(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if period < 0:
        return out
    typical: List[float] = []
    volumes: List[float] = []
    for i, bar in enumerate(bars):
        h = _bar_number(bar, "high", i)
        lo = _bar_number(bar, "low", i)
        c = _bar_number(bar, "close", i)
        v = _bar_number(bar, "volume", i)
        typical.append((h + lo + c) / 3.0)
        volumes.append(v)
    if period == 0:
        pv = 0.0
        vv = 0.0
        for i in range(n):
            pv += typical[i] * volumes[i]
            vv += volumes[i]
            out[i] = pv / vv if vv > 0 else None
        return _clean(out)
    pv = 0.0
    vv = 0.0
    for i in range(n):
        pv += typical[i] * volumes[i]
        vv += volumes[i]
        if i >= period:
            pv -= typical[i - period] * volumes[i - period]
            vv -= volumes[i - period]
        if i >= period - 1:
            out[i] = pv / vv if vv > 0 else None
    return _clean(out)


def _calc_volume_ratio(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    volumes = extract_source(klines, "volume")
    period = int(params["period"])
    avg = _sma(volumes, period)
    out: List[Optional[float]] = [None] * len(volumes)
    for i, mean in enumerate(avg):
        if mean is None:
            continue
        out[i] = volumes[i] / mean if mean > 0 else None
    return _clean(out)


def _calc_roc(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    period = int(params["period"])
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0:
        return out
    for i in range(period, n):
        base = values[i - period]
        out[i] = (values[i] / base - 1.0) * 100.0 if base != 0 else None
    return _clean(out)


# --------------------------------------------------------------------------- v5.0 新增算法辅助
def _filled(values: Sequence[Optional[float]]) -> List[float]:
    return [float(v) if v is not None else 0.0 for v in values]


def _wma_from(values: Sequence[float], period: int, first_valid: int = 0) -> List[Optional[float]]:
    """线性加权 MA：窗口内由旧到新权重 1..period；从 first_valid 起有效。"""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or first_valid < 0 or n < first_valid + period:
        return out
    denom = period * (period + 1) / 2.0
    for i in range(first_valid + period - 1, n):
        base = i - period + 1
        acc = 0.0
        for j in range(period):
            acc += float(values[base + j]) * (j + 1)
        out[i] = acc / denom
    return out


def _wma(values: Sequence[float], period: int) -> List[Optional[float]]:
    return _wma_from(values, period, 0)


def _sma_optional(values: Sequence[Optional[float]], period: int) -> List[Optional[float]]:
    """对可能带 None warmup 的序列做 SMA（窗口内全为有效值才输出）。"""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0:
        return out
    for i in range(period - 1, n):
        window = values[i - period + 1 : i + 1]
        if any(v is None for v in window):
            continue
        out[i] = sum(float(v) for v in window if v is not None) / period  # type: ignore[arg-type]
    return out


def _rsi_series(values: Sequence[float], period: int) -> List[Optional[float]]:
    """RSI 序列（Wilder），与 ``_calc_rsi`` 完全一致，供 StochRSI 复用。"""
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n <= period:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        delta = values[i] - values[i - 1]
        if delta > 0:
            gains += delta
        else:
            losses -= delta
    avg_gain = gains / period
    avg_loss = losses / period
    out[period] = _rsi_value(avg_gain, avg_loss)
    for i in range(period + 1, n):
        delta = values[i] - values[i - 1]
        gain = delta if delta > 0 else 0.0
        loss = -delta if delta < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = _rsi_value(avg_gain, avg_loss)
    return out


def _stoch_raw(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    for i in range(period - 1, n):
        hh = max(highs[i - period + 1 : i + 1])
        ll = min(lows[i - period + 1 : i + 1])
        rng = hh - ll
        out[i] = 100.0 * (closes[i] - ll) / rng if rng > 0 else 50.0
    return out


def _dmi_values(bars: List[Dict[str, Any]], period: int) -> Dict[str, List[Optional[float]]]:
    """Wilder DMI：+DI / -DI（自 index=period 起有效）与 ADX（自 2×period-1 起有效）。"""
    n = len(bars)
    plus_di: List[Optional[float]] = [None] * n
    minus_di: List[Optional[float]] = [None] * n
    adx: List[Optional[float]] = [None] * n
    if period <= 0 or n <= period:
        return {"plus": plus_di, "minus": minus_di, "adx": adx}
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    closes = [_bar_number(b, "close", i) for i, b in enumerate(bars)]
    tr = [0.0] * n
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm[i] = up if (up > down and up > 0) else 0.0
        minus_dm[i] = down if (down > up and down > 0) else 0.0
    tr_s = sum(tr[1 : period + 1])
    plus_s = sum(plus_dm[1 : period + 1])
    minus_s = sum(minus_dm[1 : period + 1])
    dx: List[Optional[float]] = [None] * n

    def _di(smoothed_tr: float, smoothed_dm: float) -> float:
        return 100.0 * smoothed_dm / smoothed_tr if smoothed_tr > 0 else 0.0

    def _dx(p: float, m: float) -> float:
        total = p + m
        return 100.0 * abs(p - m) / total if total > 0 else 0.0

    p_di = _di(tr_s, plus_s)
    m_di = _di(tr_s, minus_s)
    plus_di[period] = p_di
    minus_di[period] = m_di
    dx[period] = _dx(p_di, m_di)
    for i in range(period + 1, n):
        tr_s = tr_s - tr_s / period + tr[i]
        plus_s = plus_s - plus_s / period + plus_dm[i]
        minus_s = minus_s - minus_s / period + minus_dm[i]
        p_di = _di(tr_s, plus_s)
        m_di = _di(tr_s, minus_s)
        plus_di[i] = p_di
        minus_di[i] = m_di
        dx[i] = _dx(p_di, m_di)
    if n >= 2 * period:
        first_idx = 2 * period - 1
        seed_vals = [v for v in dx[period : first_idx + 1] if v is not None]
        if len(seed_vals) == period:
            cur_adx = sum(seed_vals) / period
            adx[first_idx] = cur_adx
            for i in range(first_idx + 1, n):
                d = dx[i]
                if d is None:
                    continue
                cur_adx = (cur_adx * (period - 1) + d) / period
                adx[i] = cur_adx
    return {"plus": plus_di, "minus": minus_di, "adx": adx}


def _donchian_values(bars: List[Dict[str, Any]], period: int) -> Dict[str, List[Optional[float]]]:
    n = len(bars)
    upper: List[Optional[float]] = [None] * n
    lower: List[Optional[float]] = [None] * n
    mid: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return {"upper": upper, "lower": lower, "mid": mid}
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    for i in range(period - 1, n):
        hh = max(highs[i - period + 1 : i + 1])
        ll = min(lows[i - period + 1 : i + 1])
        upper[i] = hh
        lower[i] = ll
        mid[i] = (hh + ll) / 2.0
    return {"upper": upper, "lower": lower, "mid": mid}


def _ichimoku_hhll(bars: List[Dict[str, Any]], period: int) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    n = len(bars)
    hh: List[Optional[float]] = [None] * n
    ll: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return hh, ll
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    for i in range(period - 1, n):
        hh[i] = max(highs[i - period + 1 : i + 1])
        ll[i] = min(lows[i - period + 1 : i + 1])
    return hh, ll


def _supertrend_values(
    bars: List[Dict[str, Any]], period: int, factor: float
) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    """SuperTrend：Wilder ATR(period) × factor，HL2±带宽；突破翻转；返回 (趋势线, 方向 1/-1)。"""
    n = len(bars)
    line: List[Optional[float]] = [None] * n
    direction: List[Optional[float]] = [None] * n
    if period <= 0 or n < period or factor <= 0:
        return line, direction
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    closes = [_bar_number(b, "close", i) for i, b in enumerate(bars)]
    atr = _atr_values(bars, period)
    first = period - 1
    final_upper: Optional[float] = None
    final_lower: Optional[float] = None
    trend = 1
    for i in range(first, n):
        a = atr[i]
        if a is None:
            continue
        hl2 = (highs[i] + lows[i]) / 2.0
        basic_upper = hl2 + factor * a
        basic_lower = hl2 - factor * a
        if i == first:
            final_upper = basic_upper
            final_lower = basic_lower
            trend = 1 if closes[i] >= hl2 else -1
        else:
            if basic_upper < final_upper or closes[i - 1] > final_upper:  # type: ignore[operator]
                final_upper = basic_upper
            if basic_lower > final_lower or closes[i - 1] < final_lower:  # type: ignore[operator]
                final_lower = basic_lower
            if trend == 1:
                if closes[i] < final_lower:  # type: ignore[operator]
                    trend = -1
            else:
                if closes[i] > final_upper:  # type: ignore[operator]
                    trend = 1
        direction[i] = float(trend)
        line[i] = final_lower if trend == 1 else final_upper
    return line, direction


def _psar_values(bars: List[Dict[str, Any]], step: float, max_step: float) -> List[Optional[float]]:
    """Parabolic SAR；首根 None，次根起按趋势/加速因子递归。"""
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if n < 2 or step <= 0 or max_step < step:
        return out
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    closes = [_bar_number(b, "close", i) for i, b in enumerate(bars)]
    uptrend = closes[1] >= closes[0]
    af = step
    if uptrend:
        sar = lows[0]
        ep = highs[1]
    else:
        sar = highs[0]
        ep = lows[1]
    for i in range(1, n):
        sar = sar + af * (ep - sar)
        if uptrend:
            if i >= 2:
                sar = min(sar, lows[i - 1], lows[i - 2])
            if lows[i] < sar:
                uptrend = False
                sar = ep
                ep = lows[i]
                af = step
            elif highs[i] > ep:
                ep = highs[i]
                af = min(max_step, af + step)
        else:
            if i >= 2:
                sar = max(sar, highs[i - 1], highs[i - 2])
            if highs[i] > sar:
                uptrend = True
                sar = ep
                ep = highs[i]
                af = step
            elif lows[i] < ep:
                ep = lows[i]
                af = min(max_step, af + step)
        out[i] = sar
    return out


# --------------------------------------------------------------------------- v5.0 新增指标计算
def _calc_wma(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    return _clean(_wma(values, int(params["period"])))


def _calc_hma(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    period = int(params["period"])
    n = len(values)
    out: List[Optional[float]] = [None] * n
    if period < 2 or n < period:
        return out
    half = max(1, period // 2)
    root = max(1, int(math.sqrt(period)))
    w_half = _wma(values, half)
    w_full = _wma(values, period)
    raw: List[Optional[float]] = [None] * n
    for i in range(n):
        a, b = w_half[i], w_full[i]
        if a is not None and b is not None:
            raw[i] = 2.0 * a - b
    first = _first_valid(raw)
    if first is None:
        return out
    return _clean(_wma_from(_filled(raw), root, first))


def _calc_dema(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    period = int(params["period"])
    n = len(values)
    out: List[Optional[float]] = [None] * n
    e1 = _ema_from(values, period, 0)
    first = _first_valid(e1)
    if first is None:
        return out
    e2 = _ema_from(_filled(e1), period, first)
    for i in range(n):
        if e1[i] is not None and e2[i] is not None:
            out[i] = 2.0 * e1[i] - e2[i]  # type: ignore[operator]
    return _clean(out)


def _calc_tema(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    period = int(params["period"])
    n = len(values)
    out: List[Optional[float]] = [None] * n
    e1 = _ema_from(values, period, 0)
    f1 = _first_valid(e1)
    if f1 is None:
        return out
    e2 = _ema_from(_filled(e1), period, f1)
    f2 = _first_valid(e2)
    if f2 is None:
        return out
    e3 = _ema_from(_filled(e2), period, f2)
    for i in range(n):
        if e1[i] is not None and e2[i] is not None and e3[i] is not None:
            out[i] = 3.0 * e1[i] - 3.0 * e2[i] + e3[i]  # type: ignore[operator]
    return _clean(out)


def _calc_vwma(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    closes = extract_source(klines, "close")
    volumes = extract_source(klines, "volume")
    period = int(params["period"])
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    pv = 0.0
    vv = 0.0
    for i in range(n):
        pv += closes[i] * volumes[i]
        vv += volumes[i]
        if i >= period:
            pv -= closes[i - period] * volumes[i - period]
            vv -= volumes[i - period]
        if i >= period - 1:
            out[i] = pv / vv if vv > 0 else None
    return _clean(out)


def _calc_cci(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    tp = []
    for i, bar in enumerate(bars):
        h = _bar_number(bar, "high", i)
        lo = _bar_number(bar, "low", i)
        c = _bar_number(bar, "close", i)
        tp.append((h + lo + c) / 3.0)
    sma = _sma(tp, period)
    for i in range(period - 1, n):
        mean = sma[i]
        if mean is None:
            continue
        window = tp[i - period + 1 : i + 1]
        mean_dev = sum(abs(x - mean) for x in window) / period
        out[i] = (tp[i] - mean) / (0.015 * mean_dev) if mean_dev > 0 else 0.0
    return _clean(out)


def _calc_williams_r(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    closes = [_bar_number(b, "close", i) for i, b in enumerate(bars)]
    for i in range(period - 1, n):
        hh = max(highs[i - period + 1 : i + 1])
        ll = min(lows[i - period + 1 : i + 1])
        rng = hh - ll
        out[i] = -100.0 * (hh - closes[i]) / rng if rng > 0 else -50.0
    return _clean(out)


def _calc_stoch_k(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    smooth = int(params.get("smooth", 3))
    n = len(bars)
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    closes = [_bar_number(b, "close", i) for i, b in enumerate(bars)]
    raw = _stoch_raw(highs, lows, closes, period)
    if smooth <= 1:
        return _clean(raw)
    return _clean(_sma_optional(raw, smooth))


def _calc_stoch_d(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    smooth_k = int(params.get("smooth_k", 3))
    smooth_d = int(params.get("smooth_d", 3))
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    closes = [_bar_number(b, "close", i) for i, b in enumerate(bars)]
    raw = _stoch_raw(highs, lows, closes, period)
    k = raw if smooth_k <= 1 else _sma_optional(raw, smooth_k)
    if smooth_d <= 1:
        return _clean(k)
    return _clean(_sma_optional(k, smooth_d))


def _calc_stoch_rsi(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, "close")
    rsi_period = int(params["rsi_period"])
    stoch_period = int(params["stoch_period"])
    smooth = int(params.get("smooth", 3))
    n = len(values)
    rsi = _rsi_series(values, rsi_period)
    first = _first_valid(rsi)
    out: List[Optional[float]] = [None] * n
    if first is None or stoch_period <= 0:
        return out
    for i in range(first + stoch_period - 1, n):
        window = rsi[i - stoch_period + 1 : i + 1]
        if any(v is None for v in window):
            continue
        vals = [float(v) for v in window if v is not None]
        hi = max(vals)
        lo = min(vals)
        rng = hi - lo
        out[i] = 100.0 * (vals[-1] - lo) / rng if rng > 0 else 50.0
    if smooth <= 1:
        return _clean(out)
    return _clean(_sma_optional(out, smooth))


def _calc_mfi(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n <= period:
        return out
    tp = []
    vols = []
    for i, bar in enumerate(bars):
        h = _bar_number(bar, "high", i)
        lo = _bar_number(bar, "low", i)
        c = _bar_number(bar, "close", i)
        tp.append((h + lo + c) / 3.0)
        vols.append(_bar_number(bar, "volume", i))
    pos = [0.0] * n
    neg = [0.0] * n
    for i in range(1, n):
        flow = tp[i] * vols[i]
        if tp[i] > tp[i - 1]:
            pos[i] = flow
        elif tp[i] < tp[i - 1]:
            neg[i] = flow
    for i in range(period, n):
        p = sum(pos[i - period + 1 : i + 1])
        m = sum(neg[i - period + 1 : i + 1])
        total = p + m
        out[i] = 100.0 * p / total if total > 0 else 50.0
    return _clean(out)


def _calc_obv(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    n = len(bars)
    if n == 0:
        return []
    closes = [_bar_number(b, "close", i) for i, b in enumerate(bars)]
    volumes = [_bar_number(b, "volume", i) for i, b in enumerate(bars)]
    out: List[Optional[float]] = [None] * n
    acc = 0.0
    out[0] = 0.0
    for i in range(1, n):
        if closes[i] > closes[i - 1]:
            acc += volumes[i]
        elif closes[i] < closes[i - 1]:
            acc -= volumes[i]
        out[i] = acc
    smooth = int(params.get("smooth", 1))
    if smooth > 1:
        return _clean(_sma_optional(out, smooth))
    return _clean(out)


def _calc_adx(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    return _clean(_dmi_values(bars, int(params["period"]))["adx"])


def _calc_plus_di(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    return _clean(_dmi_values(bars, int(params["period"]))["plus"])


def _calc_minus_di(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    return _clean(_dmi_values(bars, int(params["period"]))["minus"])


def _calc_trix(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    values = extract_source(klines, params.get("source", "close"))
    period = int(params["period"])
    n = len(values)
    out: List[Optional[float]] = [None] * n
    e1 = _ema_from(values, period, 0)
    f1 = _first_valid(e1)
    if f1 is None:
        return out
    e2 = _ema_from(_filled(e1), period, f1)
    f2 = _first_valid(e2)
    if f2 is None:
        return out
    e3 = _ema_from(_filled(e2), period, f2)
    for i in range(1, n):
        cur, prev = e3[i], e3[i - 1]
        if cur is not None and prev is not None and prev != 0:
            out[i] = (cur / prev - 1.0) * 100.0
    return _clean(out)


def _calc_ao(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    fast = int(params["fast"])
    slow = int(params["slow"])
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if fast <= 0 or slow <= 0 or n < slow:
        return out
    mids = [(_bar_number(b, "high", i) + _bar_number(b, "low", i)) / 2.0 for i, b in enumerate(bars)]
    fast_ma = _sma(mids, fast)
    slow_ma = _sma(mids, slow)
    for i in range(n):
        if fast_ma[i] is not None and slow_ma[i] is not None:
            out[i] = fast_ma[i] - slow_ma[i]  # type: ignore[operator]
    return _clean(out)


def _calc_cmf(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n < period:
        return out
    mfv = [0.0] * n
    vols = [0.0] * n
    for i, bar in enumerate(bars):
        h = _bar_number(bar, "high", i)
        lo = _bar_number(bar, "low", i)
        c = _bar_number(bar, "close", i)
        v = _bar_number(bar, "volume", i)
        vols[i] = v
        if h > lo:
            mfv[i] = ((c - lo) - (h - c)) / (h - lo) * v
    for i in range(period - 1, n):
        vs = sum(vols[i - period + 1 : i + 1])
        out[i] = sum(mfv[i - period + 1 : i + 1]) / vs if vs > 0 else 0.0
    return _clean(out)


def _calc_aroon(klines: Any, params: Dict[str, Any], *, up: bool) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    n = len(bars)
    out: List[Optional[float]] = [None] * n
    if period <= 0 or n <= period:
        return out
    highs = [_bar_number(b, "high", i) for i, b in enumerate(bars)]
    lows = [_bar_number(b, "low", i) for i, b in enumerate(bars)]
    for i in range(period, n):
        if up:
            ext = max(highs[i - period : i + 1])
            since = 0
            for k in range(period + 1):
                if highs[i - k] >= ext:
                    since = k
                    break
        else:
            ext = min(lows[i - period : i + 1])
            since = 0
            for k in range(period + 1):
                if lows[i - k] <= ext:
                    since = k
                    break
        out[i] = 100.0 * (period - since) / period
    return _clean(out)


def _calc_aroon_up(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_aroon(klines, params, up=True)


def _calc_aroon_down(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_aroon(klines, params, up=False)


def _calc_donchian(klines: Any, params: Dict[str, Any], which: str) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    return _clean(_donchian_values(bars, int(params["period"]))[which])


def _calc_donchian_upper(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_donchian(klines, params, "upper")


def _calc_donchian_mid(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_donchian(klines, params, "mid")


def _calc_donchian_lower(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_donchian(klines, params, "lower")


def _calc_keltner(klines: Any, params: Dict[str, Any], which: str) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    period = int(params["period"])
    atr_period = int(params.get("atr_period", 10))
    mult = float(params.get("mult", 2.0))
    closes = extract_source(bars, "close")
    n = len(closes)
    ema = _ema_from(closes, period, 0)
    atr = _atr_values(bars, atr_period)
    out: List[Optional[float]] = [None] * n
    for i in range(n):
        mid = ema[i]
        a = atr[i]
        if mid is None:
            continue
        if which == "mid":
            out[i] = mid
        elif a is not None:
            out[i] = mid + mult * a if which == "upper" else mid - mult * a
    return _clean(out)


def _calc_keltner_upper(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_keltner(klines, params, "upper")


def _calc_keltner_mid(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_keltner(klines, params, "mid")


def _calc_keltner_lower(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_keltner(klines, params, "lower")


def _calc_supertrend(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    line, _direction = _supertrend_values(bars, int(params["period"]), float(params["factor"]))
    return _clean(line)


def _calc_supertrend_dir(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    _line, direction = _supertrend_values(bars, int(params["period"]), float(params["factor"]))
    return _clean(direction)


def _calc_psar(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    return _clean(_psar_values(bars, float(params["step"]), float(params["max_step"])))


def _calc_ichimoku_tenkan(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    hh, ll = _ichimoku_hhll(bars, int(params["period"]))
    return _clean([(h + lo) / 2.0 if h is not None and lo is not None else None for h, lo in zip(hh, ll)])


def _calc_ichimoku_kijun(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    return _calc_ichimoku_tenkan(klines, params)


def _calc_ichimoku_span_a(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    h_t, l_t = _ichimoku_hhll(bars, int(params["tenkan"]))
    h_k, l_k = _ichimoku_hhll(bars, int(params["kijun"]))
    out: List[Optional[float]] = [None] * len(bars)
    for i in range(len(bars)):
        if None not in (h_t[i], l_t[i], h_k[i], l_k[i]):
            tenkan = (h_t[i] + l_t[i]) / 2.0  # type: ignore[operator]
            kijun = (h_k[i] + l_k[i]) / 2.0  # type: ignore[operator]
            out[i] = (tenkan + kijun) / 2.0
    return _clean(out)


def _calc_ichimoku_span_b(klines: Any, params: Dict[str, Any]) -> List[Optional[float]]:
    bars = _validate_klines(klines)
    hh, ll = _ichimoku_hhll(bars, int(params["period"]))
    return _clean([(h + lo) / 2.0 if h is not None and lo is not None else None for h, lo in zip(hh, ll)])


_CALCULATORS = {
    "sma": _calc_sma,
    "ema": _calc_ema,
    "rsi": _calc_rsi,
    "atr": _calc_atr,
    "macd_hist": _calc_macd_hist,
    "bb_percent_b": _calc_bb_percent_b,
    "bb_width": _calc_bb_width,
    "vwap": _calc_vwap,
    "volume_ratio": _calc_volume_ratio,
    "roc": _calc_roc,
    # v5.0 新增
    "wma": _calc_wma,
    "hma": _calc_hma,
    "dema": _calc_dema,
    "tema": _calc_tema,
    "vwma": _calc_vwma,
    "cci": _calc_cci,
    "williams_r": _calc_williams_r,
    "stoch_k": _calc_stoch_k,
    "stoch_d": _calc_stoch_d,
    "stoch_rsi": _calc_stoch_rsi,
    "mfi": _calc_mfi,
    "obv": _calc_obv,
    "adx": _calc_adx,
    "plus_di": _calc_plus_di,
    "minus_di": _calc_minus_di,
    "trix": _calc_trix,
    "ao": _calc_ao,
    "cmf": _calc_cmf,
    "aroon_up": _calc_aroon_up,
    "aroon_down": _calc_aroon_down,
    "donchian_upper": _calc_donchian_upper,
    "donchian_mid": _calc_donchian_mid,
    "donchian_lower": _calc_donchian_lower,
    "keltner_upper": _calc_keltner_upper,
    "keltner_mid": _calc_keltner_mid,
    "keltner_lower": _calc_keltner_lower,
    "supertrend": _calc_supertrend,
    "supertrend_dir": _calc_supertrend_dir,
    "psar": _calc_psar,
    "ichimoku_tenkan": _calc_ichimoku_tenkan,
    "ichimoku_kijun": _calc_ichimoku_kijun,
    "ichimoku_span_a": _calc_ichimoku_span_a,
    "ichimoku_span_b": _calc_ichimoku_span_b,
}


def compute_builtin(indicator_id: str, params: Dict[str, Any], klines: Any) -> List[Optional[float]]:
    """按指标 id 计算内置指标；返回与 K 线等长的列表。"""
    calculator = _CALCULATORS.get(indicator_id)
    if calculator is None:
        raise IndicatorError(f"未知的内置指标: {indicator_id}", code="INDICATOR_NOT_FOUND")
    out = calculator(klines, params)
    if len(out) != len(klines):
        raise IndicatorError(
            f"内置指标 {indicator_id} 输出长度异常（{len(out)} != {len(klines)}）",
            code="INTERNAL_ERROR",
        )
    return out
