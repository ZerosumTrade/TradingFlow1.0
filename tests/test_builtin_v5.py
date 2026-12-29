"""v5.0 内置指标扩充测试：10 → 43（新增 33 个主流单序列指标）。

* id 唯一、数量 ≥32、spec 完整（id/name/description/params 约定）；
* 每个指标默认参数在 300 根样例上无异常、输出等长、有效值充足、有限值；
* 精确对照：SMA/EMA/ATR/WMA/CCI/Williams %R/OBV/Aroon/Donchian/Stoch；
* SuperTrend：默认 ATR Wilder period=10/factor=3、warmup、趋势线=对应最终带、方向 1/-1、
  与独立参考实现逐根一致；上下/多空翻转；
* 无未来函数（与 test_core 的 all-builtins no-lookahead 互补，这里覆盖新指标前缀一致性）。
"""
from __future__ import annotations

import math

import pytest

from tradingflow.indicators.builtin import (
    BUILTIN_IDS,
    BUILTIN_MAP,
    BUILTIN_SPECS,
    compute_builtin,
)
from tradingflow.synthetic import generate_klines

STEP_MS = 300_000
BASE_T = 1_766_586_400_000

NEW_IDS = [
    "wma", "hma", "dema", "tema", "vwma", "cci", "williams_r", "stoch_k", "stoch_d", "stoch_rsi",
    "mfi", "obv", "adx", "plus_di", "minus_di", "trix", "ao", "cmf", "aroon_up", "aroon_down",
    "donchian_upper", "donchian_mid", "donchian_lower", "keltner_upper", "keltner_mid", "keltner_lower",
    "supertrend", "supertrend_dir", "psar", "ichimoku_tenkan", "ichimoku_kijun", "ichimoku_span_a",
    "ichimoku_span_b",
]
OLD_IDS = ["sma", "ema", "rsi", "atr", "macd_hist", "bb_percent_b", "bb_width", "vwap", "volume_ratio", "roc"]


def bars_300():
    return generate_klines(
        "BTC-USDT-SWAP", "5m", 300, base_price=100.0, volatility=0.012, seed=3, end_time=BASE_T
    )


def defaults(spec):
    return {p["name"]: p["default"] for p in spec["params"]}


def manual_bars(closes, *, highs=None, lows=None, volumes=None, opens=None):
    out = []
    for i, c in enumerate(closes):
        h = highs[i] if highs is not None else c + 1.0
        lo = lows[i] if lows is not None else c - 1.0
        o = opens[i] if opens is not None else c
        v = volumes[i] if volumes is not None else 10.0
        out.append({"time": BASE_T + i * STEP_MS, "open": float(o), "high": float(h), "low": float(lo),
                    "close": float(c), "volume": float(v)})
    return out


def valid_vals(values):
    return [v for v in values if v is not None]


# ===========================================================================
# 1. 目录 / 元数据
# ===========================================================================
def test_builtin_catalog_unique_and_at_least_32():
    ids = [s["id"] for s in BUILTIN_SPECS]
    assert len(ids) == len(set(ids)), "BUILTIN_IDS 必须唯一"
    assert len(BUILTIN_IDS) == len(ids) and len(ids) >= 32
    assert len(BUILTIN_IDS) == 43, "10 旧 + 33 新增"
    assert BUILTIN_IDS == OLD_IDS + NEW_IDS
    assert list(BUILTIN_MAP.keys()) == BUILTIN_IDS
    for nid in NEW_IDS:
        assert nid in BUILTIN_MAP and nid in BUILTIN_IDS


def test_builtin_specs_complete_and_param_conventions():
    for spec in BUILTIN_SPECS:
        iid = spec["id"]
        assert spec["name"] and isinstance(spec["name"], str)
        assert spec["description"] and isinstance(spec["description"], str) and len(spec["description"]) >= 8
        assert isinstance(spec["params"], list) and len(spec["params"]) >= 1, iid
        names = [p["name"] for p in spec["params"]]
        assert len(names) == len(set(names)), iid
        for p in spec["params"]:
            assert {"name", "label", "type", "default"} <= set(p), (iid, p)
            assert p["name"] and p["label"]
            assert p["type"] in ("int", "float", "select"), (iid, p["name"], p["type"])
            d = p["default"]
            if p["type"] == "int":
                assert isinstance(d, int) and not isinstance(d, bool), (iid, p["name"])
            elif p["type"] == "float":
                assert isinstance(d, (int, float)) and not isinstance(d, bool) and math.isfinite(float(d))
            else:
                assert isinstance(d, str) and d in {o["value"] for o in p.get("options", [])}
            if "min" in p:
                assert d >= p["min"], (iid, p["name"], d, p["min"])
            if "max" in p:
                assert d <= p["max"], (iid, p["name"], d, p["max"])
            if "step" in p:
                assert p["step"] > 0


# ===========================================================================
# 2. 全量默认参数冒烟（300 根）
# ===========================================================================
def test_all_builtins_default_params_300_bars():
    bars = bars_300()
    assert len(bars) == 300
    valid_counts = {}
    for iid in BUILTIN_IDS:
        spec = BUILTIN_MAP[iid]
        params = defaults(spec)
        out = compute_builtin(iid, params, bars)
        assert isinstance(out, list) and len(out) == len(bars), iid
        for v in out:
            if v is None:
                continue
            assert isinstance(v, float) and math.isfinite(v), (iid, v)
        valid = len(valid_vals(out))
        valid_counts[iid] = valid
        assert valid >= 30, f"{iid} 有效值仅 {valid} 个（warmup 过长或实现异常）"
    # 新指标有效值充足（warmup 均 <= 60）
    for nid in NEW_IDS:
        assert valid_counts[nid] >= 230, (nid, valid_counts[nid])


def test_all_builtins_empty_klines_return_empty():
    for iid in BUILTIN_IDS:
        assert compute_builtin(iid, defaults(BUILTIN_MAP[iid]), []) == [], iid


def test_unknown_builtin_raises():
    from tradingflow.indicators.errors import IndicatorError

    with pytest.raises(IndicatorError) as ei:
        compute_builtin("no_such_indicator", {}, [])
    assert ei.value.code == "INDICATOR_NOT_FOUND"


# ===========================================================================
# 3. 精确值对照
# ===========================================================================
def test_exact_sma_ema_atr():
    bars = manual_bars([1, 2, 3, 4, 5], highs=[1, 2, 3, 4, 5], lows=[1, 2, 3, 4, 5])
    assert compute_builtin("sma", {"period": 2, "source": "close"}, bars) == [None, 1.5, 2.5, 3.5, 4.5]
    ema = compute_builtin("ema", {"period": 3, "source": "close"}, bars)
    assert ema[:2] == [None, None] and ema[2] == pytest.approx(2.0)
    assert ema[3] == pytest.approx(3.0) and ema[4] == pytest.approx(4.0)
    atr_bars = manual_bars([9, 10, 11], highs=[10, 11, 12], lows=[8, 9, 10])
    atr = compute_builtin("atr", {"period": 2}, atr_bars)
    assert atr[0] is None and atr[1] == pytest.approx(2.0) and atr[2] == pytest.approx(2.0)


def test_exact_wma():
    bars = manual_bars([1, 2, 3, 4, 5], highs=[1, 2, 3, 4, 5], lows=[1, 2, 3, 4, 5])
    wma = compute_builtin("wma", {"period": 3, "source": "close"}, bars)
    assert wma[:2] == [None, None]
    assert wma[2] == pytest.approx((1 * 1 + 2 * 2 + 3 * 3) / 6.0)
    assert wma[3] == pytest.approx((2 * 1 + 3 * 2 + 4 * 3) / 6.0)
    assert wma[4] == pytest.approx((3 * 1 + 4 * 2 + 5 * 3) / 6.0)


def test_exact_cci_degenerate_flat_and_normal():
    # H=L=C 且 период=3：窗口 [1,2,3] mean=2, 平均绝对偏差=2/3 → CCI=(3-2)/(0.015×2/3)=100
    flat = manual_bars([1, 2, 3, 4, 5], highs=[1, 2, 3, 4, 5], lows=[1, 2, 3, 4, 5])
    cci = compute_builtin("cci", {"period": 3}, flat)
    assert cci[:2] == [None, None]
    assert cci[2:] == pytest.approx([100.0, 100.0, 100.0])
    # 无波动（常数）→ 平均绝对偏差 0 → 0.0（不除零）
    const = manual_bars([5, 5, 5, 5], highs=[5, 5, 5, 5], lows=[5, 5, 5, 5])
    assert compute_builtin("cci", {"period": 3}, const) == [None, None, 0.0, 0.0]


def test_exact_williams_r_and_stochastic():
    bars = manual_bars([9, 10, 11, 12], highs=[10, 11, 12, 13], lows=[8, 9, 10, 11])
    wr = compute_builtin("williams_r", {"period": 3}, bars)
    assert wr[:2] == [None, None]
    assert wr[2] == pytest.approx(-100.0 * (12 - 11) / (12 - 8))  # -25
    assert wr[3] == pytest.approx(-100.0 * (13 - 12) / (13 - 9))  # -25
    # Stoch %K smooth=1：窗口 3 根 HH=12 LL=8，close=11 → 75
    stoch3 = manual_bars([9, 10, 11], highs=[10, 11, 12], lows=[8, 9, 10])
    k = compute_builtin("stoch_k", {"period": 3, "smooth": 1}, stoch3)
    assert k[:2] == [None, None] and k[2] == pytest.approx(75.0)
    d = compute_builtin("stoch_d", {"period": 3, "smooth_k": 1, "smooth_d": 1}, stoch3)
    assert d[:2] == [None, None] and d[2] == pytest.approx(75.0)
    # 默认平滑：stoch_k 默认 period=14,smooth=3 → 首值在 index 13+2=15
    bars300 = bars_300()
    kk = compute_builtin("stoch_k", {"period": 14, "smooth": 3}, bars300)
    assert kk[14] is None and kk[15] is not None
    assert all(0.0 <= v <= 100.0 for v in valid_vals(kk))


def test_exact_obv():
    bars = manual_bars([10, 11, 10, 10, 12], highs=[10, 11, 10, 10, 12], lows=[10, 11, 10, 10, 12],
                       volumes=[1, 2, 3, 4, 5])
    obv = compute_builtin("obv", {"smooth": 1}, bars)
    assert obv == [0.0, 2.0, -1.0, -1.0, 4.0]
    # smooth=2 → SMA（窗口含当前根）
    obv2 = compute_builtin("obv", {"smooth": 2}, bars)
    assert obv2[:1] == [None]
    assert obv2[1:] == pytest.approx([1.0, 0.5, -1.0, 1.5])


def test_exact_aroon_and_donchian():
    bars = manual_bars([1, 2, 3, 4], highs=[1, 2, 3, 4], lows=[0, 1, 2, 3])
    up = compute_builtin("aroon_up", {"period": 2}, bars)
    down = compute_builtin("aroon_down", {"period": 2}, bars)
    assert up[:2] == [None, None] and up[2:] == pytest.approx([100.0, 100.0])
    assert down[:2] == [None, None] and down[2:] == pytest.approx([0.0, 0.0])
    don_bars = manual_bars([1, 2, 3, 4], highs=[1, 3, 2, 5], lows=[0, 1, 1, 2], opens=[1, 1, 1, 1])
    upper = compute_builtin("donchian_upper", {"period": 3}, don_bars)
    lower = compute_builtin("donchian_lower", {"period": 3}, don_bars)
    mid = compute_builtin("donchian_mid", {"period": 3}, don_bars)
    assert upper[:2] == [None, None] and upper[2:] == pytest.approx([3.0, 5.0])
    assert lower[:2] == [None, None] and lower[2:] == pytest.approx([0.0, 1.0])
    assert mid[2:] == pytest.approx([1.5, 3.0])


def test_exact_keltner_relations_and_ichimoku():
    bars = bars_300()
    closes = [b["close"] for b in bars]
    # 默认 period=20, atr_period=10, mult=2
    mid = compute_builtin("keltner_mid", {"period": 20, "atr_period": 10, "mult": 2.0}, bars)
    up = compute_builtin("keltner_upper", {"period": 20, "atr_period": 10, "mult": 2.0}, bars)
    lo = compute_builtin("keltner_lower", {"period": 20, "atr_period": 10, "mult": 2.0}, bars)
    ema20 = compute_builtin("ema", {"period": 20, "source": "close"}, bars)
    atr10 = compute_builtin("atr", {"period": 10}, bars)
    assert mid[18] is None and mid[19] is not None and up[19] is not None and lo[19] is not None
    for i in range(19, 300):
        assert mid[i] == pytest.approx(ema20[i])
        assert up[i] == pytest.approx(mid[i] + 2.0 * atr10[i])
        assert lo[i] == pytest.approx(mid[i] - 2.0 * atr10[i])
        assert up[i] >= mid[i] >= lo[i]
    # Ichimoku：默认 tenkan=9, kijun=26, span_b=52（未做前移）
    bars2 = manual_bars(list(range(1, 61)), highs=list(range(1, 61)), lows=[x - 1 for x in range(1, 61)])
    tenkan = compute_builtin("ichimoku_tenkan", {"period": 9}, bars2)
    kijun = compute_builtin("ichimoku_kijun", {"period": 26}, bars2)
    span_a = compute_builtin("ichimoku_span_a", {"tenkan": 9, "kijun": 26}, bars2)
    span_b = compute_builtin("ichimoku_span_b", {"period": 52}, bars2)
    assert tenkan[7] is None and tenkan[8] is not None
    assert kijun[24] is None and kijun[25] is not None
    assert span_a[24] is None and span_a[25] is not None
    assert span_b[50] is None and span_b[51] is not None
    assert span_a[25] == pytest.approx((tenkan[25] + kijun[25]) / 2.0)
    # 单调上涨：最近 window 的最高=当前 high(26)，最低=窗口首 low(0)；kijun=(26+0)/2=13.0
    assert kijun[25] == pytest.approx((26.0 + 0.0) / 2.0)


def test_dema_tema_hma_trix_warmups_and_identity():
    bars = bars_300()
    closes = [b["close"] for b in bars]
    ema20 = compute_builtin("ema", {"period": 20, "source": "close"}, bars)
    dema = compute_builtin("dema", {"period": 20, "source": "close"}, bars)
    tema = compute_builtin("tema", {"period": 20, "source": "close"}, bars)
    # DEMA 首个有效 index = 38；TEMA = 57
    assert dema[37] is None and dema[38] is not None
    assert tema[56] is None and tema[57] is not None
    # DEMA = 2*EMA - EMA(EMA)
    ema2 = compute_builtin("ema", {"period": 20, "source": "close"}, bars)  # 同步验证确定性
    assert ema2 == ema20
    # 手工算 EMA(EMA)（seed 取 ema20[19..38] 的均值）
    seed = sum(ema20[19:39]) / 20.0
    alpha = 2.0 / (20 + 1.0)
    e2 = [None] * 300
    e2[38] = seed
    prev = seed
    for i in range(39, 300):
        prev = alpha * ema20[i] + (1.0 - alpha) * prev
        e2[i] = prev
    for i in range(38, 300):
        assert dema[i] == pytest.approx(2.0 * ema20[i] - e2[i])
    hma = compute_builtin("hma", {"period": 20, "source": "close"}, bars)
    assert hma[21] is None and hma[22] is not None
    trix = compute_builtin("trix", {"period": 15}, bars)
    assert trix[42] is None and trix[43] is not None
    # 线性上涨序列：TRIX 应为正（三重 EMA 上升）
    up_bars = manual_bars([100.0 + i * 0.5 for i in range(120)])
    trix_up = compute_builtin("trix", {"period": 15}, up_bars)
    assert trix_up[42] is None and trix_up[43] is not None
    assert all(v > 0 for v in valid_vals(trix_up))


# ===========================================================================
# 4. SuperTrend 语义（ATR Wilder / factor / warmup / 方向 / 翻转 / 参考实现）
# ===========================================================================
def ref_supertrend(bars, period=10, factor=3.0):
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    closes = [b["close"] for b in bars]
    n = len(bars)
    line = [None] * n
    direction = [None] * n
    # 独立 Wilder ATR
    tr = [highs[0] - lows[0]]
    for i in range(1, n):
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    atr = [None] * n
    if n >= period:
        atr[period - 1] = sum(tr[:period]) / period
        for i in range(period, n):
            atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    fu = fl = None
    trend = 1
    first = period - 1
    for i in range(first, n):
        hl2 = (highs[i] + lows[i]) / 2.0
        bu = hl2 + factor * atr[i]
        bl = hl2 - factor * atr[i]
        if i == first:
            fu, fl = bu, bl
            trend = 1 if closes[i] >= hl2 else -1
        else:
            if bu < fu or closes[i - 1] > fu:
                fu = bu
            if bl > fl or closes[i - 1] < fl:
                fl = bl
            if trend == 1 and closes[i] < fl:
                trend = -1
            elif trend == -1 and closes[i] > fu:
                trend = 1
        direction[i] = float(trend)
        line[i] = fl if trend == 1 else fu
    return line, direction


def test_supertrend_defaults_and_reference_exact():
    spec = BUILTIN_MAP["supertrend"]
    d = defaults(spec)
    assert d["period"] == 10 and float(d["factor"]) == 3.0
    assert defaults(BUILTIN_MAP["supertrend_dir"]) == d
    bars = bars_300()
    line, direction = ref_supertrend(bars, 10, 3.0)
    got_line = compute_builtin("supertrend", {"period": 10, "factor": 3.0}, bars)
    got_dir = compute_builtin("supertrend_dir", {"period": 10, "factor": 3.0}, bars)
    # warmup first period-1 = 9 根 None；第 10 根起有效
    assert got_line[:9] == [None] * 9 and got_dir[:9] == [None] * 9
    assert got_line[9] is not None and got_dir[9] in (1.0, -1.0)
    for i in range(9, 300):
        assert got_dir[i] == direction[i], i
        assert got_line[i] == pytest.approx(line[i], rel=1e-9, abs=1e-9), i
        assert got_dir[i] in (1.0, -1.0)
    assert set(valid_vals(got_dir)) <= {1.0, -1.0}
    # 默认参数即 (10, 3.0)
    assert compute_builtin("supertrend", d, bars) == got_line
    assert compute_builtin("supertrend_dir", d, bars) == got_dir


def test_supertrend_direction_flips_on_trend_reversal():
    # 25 根上涨 → 8 根急跌：方向应从 1 翻到 -1，趋势线从下轨切到上轨
    closes = [100.0 + i for i in range(25)] + [124.0 - (i + 1) * 3.0 for i in range(8)]
    highs = [c + 0.6 for c in closes]
    lows = [c - 0.6 for c in closes]
    bars = manual_bars(closes, highs=highs, lows=lows)
    line = compute_builtin("supertrend", {"period": 5, "factor": 2.0}, bars)
    direction = compute_builtin("supertrend_dir", {"period": 5, "factor": 2.0}, bars)
    assert line[:4] == [None] * 4 and direction[:4] == [None] * 4
    assert direction[4] == 1.0
    assert set(valid_vals(direction)) == {1.0, -1.0}
    assert direction[-1] == -1.0
    # 转空后趋势线在上方（高于收盘价，作为压力）；转多时趋势线在下方
    assert line[-1] > closes[-1]
    up_slice = [i for i in range(4, len(bars)) if direction[i] == 1.0 and line[i] is not None]
    assert up_slice and all(line[i] <= highs[i] for i in up_slice[:3])
    # 与参考实现一致（翻转后的递归带）
    ref_line, ref_dir = ref_supertrend(bars, 5, 2.0)
    assert direction == ref_dir
    for i in range(4, len(bars)):
        assert line[i] == pytest.approx(ref_line[i])


def test_builtin_supertrend_matches_community_supertrend_semantics():
    """v5.0 交叉验证：内置 supertrend/supertrend_dir 与社区 supertrend_atr/supertrend_direction 一致
    （ATR Wilder period=10、factor=3、warmup period-1、方向 1=多/-1=空；主图图片同款语义）。"""
    community = pytest.importorskip("tradingflow.indicators.community")
    bars = bars_300()
    line = compute_builtin("supertrend", {"period": 10, "factor": 3.0}, bars)
    direction = compute_builtin("supertrend_dir", {"period": 10, "factor": 3.0}, bars)
    comm_line = community.evaluate_community_indicator("supertrend_atr", bars, args=[10, 3])["SuperTrend"]
    comm_dir = next(iter(community.evaluate_community_indicator("supertrend_direction", bars, args=[10, 3]).values()))
    assert len(line) == len(comm_line) == len(bars) and len(direction) == len(comm_dir) == len(bars)
    valid = 0
    for i in range(len(bars)):
        assert (line[i] is None) == (comm_line[i] is None), i
        if comm_line[i] is None:
            # 社区 direction 在 ATR warmup 期返回 -1（默认方向）；内置按需求 warmup 返回 None。
            assert line[i] is None and direction[i] is None, i
            continue
        valid += 1
        assert line[i] == pytest.approx(comm_line[i], rel=1e-9, abs=1e-9), i
        assert direction[i] == comm_dir[i], i
    assert valid >= len(bars) - 20


# ===========================================================================
# 5. 其他新指标：warmup / 范围 / 关系 / 无未来函数
# ===========================================================================
def test_new_indicator_ranges_and_relations():
    bars = bars_300()
    dm = defaults(BUILTIN_MAP["adx"])
    for iid in ("adx", "plus_di", "minus_di"):
        vals = valid_vals(compute_builtin(iid, defaults(BUILTIN_MAP[iid]), bars))
        assert vals and all(0.0 <= v <= 100.5 for v in vals), iid
    adx = compute_builtin("adx", dm, bars)
    assert adx[26] is None and adx[27] is not None
    plus = compute_builtin("plus_di", dm, bars)
    minus = compute_builtin("minus_di", dm, bars)
    assert plus[13] is None and plus[14] is not None
    for iid in ("mfi", "stoch_rsi", "stoch_k", "stoch_d", "aroon_up", "aroon_down"):
        vals = valid_vals(compute_builtin(iid, defaults(BUILTIN_MAP[iid]), bars))
        assert vals and all(-0.01 <= v <= 100.01 for v in vals), iid
    cci = valid_vals(compute_builtin("cci", defaults(BUILTIN_MAP["cci"]), bars))
    assert cci and all(math.isfinite(v) for v in cci)
    cmf = valid_vals(compute_builtin("cmf", defaults(BUILTIN_MAP["cmf"]), bars))
    assert cmf and all(-1.01 <= v <= 1.01 for v in cmf)
    wr = valid_vals(compute_builtin("williams_r", defaults(BUILTIN_MAP["williams_r"]), bars))
    assert wr and all(-100.01 <= v <= 0.01 for v in wr)
    psar = compute_builtin("psar", defaults(BUILTIN_MAP["psar"]), bars)
    assert psar[0] is None and psar[1] is not None
    assert all(v > 0 for v in valid_vals(psar))
    assert all(lo <= up for lo, up in zip(compute_builtin("donchian_lower", {"period": 20}, bars),
                                          compute_builtin("donchian_upper", {"period": 20}, bars)) if lo is not None)
    # 上涨序列：+DI > -DI；下跌序列：-DI > +DI
    up_bars = manual_bars([100 + i for i in range(70)], highs=[100 + i + 0.5 for i in range(70)],
                          lows=[100 + i - 0.5 for i in range(70)])
    dn_bars = manual_bars([170 - i for i in range(70)], highs=[170 - i + 0.5 for i in range(70)],
                          lows=[170 - i - 0.5 for i in range(70)])
    assert compute_builtin("plus_di", {"period": 14}, up_bars)[-1] > compute_builtin("minus_di", {"period": 14}, up_bars)[-1]
    assert compute_builtin("minus_di", {"period": 14}, dn_bars)[-1] > compute_builtin("plus_di", {"period": 14}, dn_bars)[-1]


def test_new_indicators_no_lookahead_prefix():
    bars = bars_300()
    for nid in NEW_IDS:
        params = defaults(BUILTIN_MAP[nid])
        full = compute_builtin(nid, params, bars)
        for n in (1, 4, 29, 120, 239):
            assert compute_builtin(nid, params, bars[:n]) == full[:n], f"{nid} prefix={n} 不一致（存在未来函数）"
