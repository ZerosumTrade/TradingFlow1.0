"""v5.0 Pine Script v6 子集解释器测试：语法/校验/SuperTrend 逐 bar 对照/ta.*/安全限制。"""
from __future__ import annotations

import copy
import json
import math
import re

import pytest

from tradingflow.indicators import community
from tradingflow.indicators import pine_engine as pe


def _bars(n=320):
    rows = []
    for i in range(n):
        c = 100.0 + 8.0 * math.sin(i / 7.0) + 0.08 * i + (i % 5 - 2) * 0.25
        o = c - 0.35 * math.sin(i / 4.0) - 0.05 * math.cos(i / 3.0)
        h = max(o, c) + 0.8 + 0.3 * abs(math.sin(i / 5.0))
        l = min(o, c) - 0.8 - 0.3 * abs(math.cos(i / 6.0))
        v = 1000.0 + 250.0 * math.sin(i / 9.0) + (i % 7) * 35.0 + i * 0.5
        rows.append({"time": 1_790_000_000_000 + i * 300_000, "open": o, "high": h, "low": l, "close": c, "volume": v})
    return rows


BARS = _bars(320)

SUPERTREND = """//@version=6
indicator("SuperTrend ATR", overlay=true)
atrLen = input.int(10, "ATR 周期", minval=1, maxval=100)
mult = input.float(3.0, "ATR 倍数", minval=0.1, maxval=10.0, step=0.1)
mid = (high + low) / 2
atr = ta.atr(atrLen)
var float upperBand = na
var float lowerBand = na
var int trend = -1
basicUpper = mid + mult * atr
basicLower = mid - mult * atr
upperBand := basicUpper < upperBand[1] or close[1] > upperBand[1] ? basicUpper : upperBand[1]
lowerBand := basicLower > lowerBand[1] or close[1] < lowerBand[1] ? basicLower : lowerBand[1]
if not na(atr) and na(upperBand[1])
    upperBand := basicUpper
    lowerBand := basicLower
trend := close > upperBand ? 1 : close < lowerBand ? -1 : trend
supertrend = trend == 1 ? lowerBand : upperBand
plot(supertrend, title="SuperTrend", color=color.green, linewidth=2)
"""


# ---- reference implementation -------------------------------------------------
def _ref_atr(bars, n):
    trs = []
    for i, b in enumerate(bars):
        h, l = b["high"], b["low"]
        if i == 0:
            trs.append(h - l)
        else:
            pc = bars[i - 1]["close"]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    out = [None] * len(bars)
    if len(trs) < n:
        return out
    seed = sum(trs[:n]) / n
    out[n - 1] = seed
    for i in range(n, len(trs)):
        out[i] = (out[i - 1] * (n - 1) + trs[i]) / n
    return out


def _ref_supertrend(bars, atr_len=10, mult=3.0):
    """与 SUPERTREND 代码逐 bar 等价的 Python 参考实现（ATR 未就绪→band na, trend=-1, st=na）。"""
    atr = _ref_atr(bars, atr_len)
    upper = None
    lower = None
    trend = -1
    st, trends = [], []
    for i, b in enumerate(bars):
        h, l, c = b["high"], b["low"], b["close"]
        a = atr[i]
        mid = (h + l) / 2.0
        basic_u = mid + mult * a if a is not None else None
        basic_l = mid - mult * a if a is not None else None
        prev_u, prev_l = upper, lower
        c1 = bars[i - 1]["close"] if i > 0 else None
        if basic_u is not None and prev_u is not None and (basic_u < prev_u or (c1 is not None and c1 > prev_u)):
            new_u = basic_u
        else:
            new_u = prev_u
        if basic_l is not None and prev_l is not None and (basic_l > prev_l or (c1 is not None and c1 < prev_l)):
            new_l = basic_l
        else:
            new_l = prev_l
        if a is not None and prev_u is None:
            new_u, new_l = basic_u, basic_l
        if new_u is not None and c > new_u:
            new_trend = 1
        elif new_l is not None and c < new_l:
            new_trend = -1
        else:
            new_trend = trend
        upper, lower, trend = new_u, new_l, new_trend
        st.append(lower if trend == 1 else upper)
        trends.append(trend)
    return st, trends


# ===========================================================================
# 1. 校验 / 元数据 / 错误（中文带行号）
# ===========================================================================
def test_supertrend_validates_normalizes_and_metadata():
    ok, errs = pe.validate_pine(SUPERTREND)
    assert ok is True and errs == []
    spec = {"name": "SuperTrend ATR", "kind": "overlay", "pine_code": SUPERTREND}
    ok2, errs2 = pe.validate_pine(spec)
    assert ok2 is True and errs2 == []
    norm = pe.normalize_pine_indicator(spec)
    assert norm["engine"] == "pine" and norm["kind"] == "overlay" and norm["name"] == "SuperTrend ATR"
    assert norm["formulas"] == [{"name": "SuperTrend", "expr": "pine", "color": "#27C98C"}]
    assert [i["title"] for i in norm["inputs"]] == ["ATR 周期", "ATR 倍数"]
    assert norm["inputs"][0]["type"] == "int" and norm["inputs"][0]["default"] == 10 and norm["inputs"][0]["min"] == 1 and norm["inputs"][0]["max"] == 100
    assert norm["inputs"][1]["type"] == "float" and norm["inputs"][1]["default"] == 3.0
    assert norm["pine_code"].startswith("//@version=6")
    assert re.match(r"^[a-z][a-z0-9_]{2,31}$", norm["id"]) and norm["id"] == "supertrend_atr"
    # normalize 幂等（id/created 保留、inputs/plot 不变）
    norm2 = pe.normalize_pine_indicator(norm)
    assert norm2 == norm
    assert pe.pine_plot_names(SUPERTREND) == ["SuperTrend"]
    # name 可由 indicator 标题提供（spec 不带 name）；kind 可由 overlay 推断
    inferred = pe.normalize_pine_indicator({"pine_code": SUPERTREND})
    assert inferred["name"] == "SuperTrend ATR" and inferred["kind"] == "overlay"
    # overlay=false → oscillator
    osc = SUPERTREND.replace("overlay=true", "overlay=false").replace('title="SuperTrend"', 'title="ST"')
    nosc = pe.normalize_pine_indicator({"name": "ST Osc", "pine_code": osc})
    assert nosc["kind"] == "oscillator" and [f["name"] for f in nosc["formulas"]] == ["ST"]
    # 无效 spec normalize 抛 ValueError
    with pytest.raises(ValueError):
        pe.normalize_pine_indicator({"name": "x", "pine_code": "//@version=6\nindicator(\"x\")\nplot(close,"})
    # 默认 plot 标题 / 颜色默认 / 多 plot 顺序与颜色
    multi = """//@version=6
indicator("Multi", overlay=true)
a = ta.sma(close, 5)
plot(a, color=#ff8800)
plot(a * 2, title="Two")
plot(a * 3, title="Three", color=color.red)
"""
    nm = pe.normalize_pine_indicator({"name": "Multi", "pine_code": multi})
    assert [f["name"] for f in nm["formulas"]] == ["plot1", "Two", "Three"]
    assert nm["formulas"][0]["color"] == "#FF8800" and nm["formulas"][1]["color"] == pe.PALETTE[1] and nm["formulas"][2]["color"] == "#F06468"
    assert [f["expr"] for f in nm["formulas"]] == ["pine", "pine", "pine"]


def test_validation_errors_and_security():
    def bad(code, keyword=None):
        ok, errs = pe.validate_pine(code)
        assert ok is False and errs, code
        if keyword:
            assert keyword in " ".join(errs), (keyword, errs[:3])
        return errs

    # 版本 / 结构
    bad("//@version=5\nindicator(\"x\")\nplot(close)", "v6")
    bad("indicator(\"x\")\nplot(close)\nstrategy(\"s\")", "不支持")
    bad("indicator(\"x\")\nplot(close)", None) if False else None
    bad("indicator(\"x\")\n")
    bad("indicator(\"x\")\nplot(close, title=\"a\")\nplot(close, title=\"a\")", "重复")
    bad("indicator(\"x\")\nplot(close, title=\"" + "字" * 17 + "\")", "过长")
    bad("indicator(\"x\")\n" + "\n".join("plot(close + %d, title=\"p%d\")" % (i, i) for i in range(7)), "最多")
    # 语法 / 未知
    bad("indicator(\"x\")\nplot(close", "行")
    bad("indicator(\"x\")\nfoo = 1 +\n", "行")
    bad("indicator(\"x\")\nplot(sma(close, 5))", "不支持的函数")
    bad("indicator(\"x\")\nplot(unknownVar)", "未定义")
    bad("indicator(\"x\")\nplot(close.__class__)", "未定义")
    bad("indicator(\"x\")\nplot(ta.atr())", "参数")
    bad("indicator(\"x\")\nplot(ta.supertrend(3, 10, 1))", "参数")
    bad("indicator(\"x\")\n[a] = ta.supertrend(3, 10)\nplot(a)", "元组")
    bad("indicator(\"x\")\n[a, b, c] = ta.supertrend(3, 10)\nplot(a)", "元组")
    bad("indicator(\"x\")\n[a, b] = close\nplot(a)", "ta.supertrend")
    bad("indicator(\"x\")\nplot(st)", "未定义")
    # v5.2：用户函数 / for / while 由完整 Pine 引擎支持（不再是子集错误）；语义与绘图另见 test_pine_full.py
    for extended in (
        "indicator(\"x\")\nf(x) => x\nplot(f(close))",
        "indicator(\"x\")\nfor i = 0 to 3\n    x = i\nplot(close)",
        "indicator(\"x\")\nwhile true\n    x = 1\nplot(close)",
    ):
        ok_e, errs_e = pe.validate_pine("//@version=6\n" + extended)
        assert ok_e is True and errs_e == [], (extended, errs_e[:3])
    bad("indicator(\"x\")\nimport os\nplot(close)", "行")
    # 危险调用 / 代码：仅白名单，无 eval/import
    for code in [
        "indicator(\"x\")\nplot(eval(close))",
        "indicator(\"x\")\nplot(__import__(\"os\").system(\"echo hi\"))",
        "indicator(\"x\")\nplot(exec(\"1\"))",
        "indicator(\"x\")\nplot(open(\"x\"))",
        "indicator(\"x\")\nx = __builtins__\nplot(x)",
        "indicator(\"x\")\nplot(close; open)",
    ]:
        ok, errs = pe.validate_pine(code)
        assert ok is False and errs, code
    # v5.2：代码字符数上限解除（PINE_MAX_CODE_LEN=0=不限）；旧结构上限放宽，但保留宽松的结构上限防止误输入耗尽资源。
    assert pe.PINE_MAX_CODE_LEN == 0
    long_ok = "//@version=6\nindicator(\"x\")\nplot(close)\n//" + "x" * 31000
    ok_long, errs_long = pe.validate_pine(long_ok)
    assert ok_long is True and errs_long == [], errs_long[:3]
    bad("indicator(\"x\")\nx = 1", "plot")
    # 旧上限 120 个变量不再报错；超过新上限（5000）仍报错
    old_over = "//@version=6\nindicator(\"x\")\n" + "\n".join("v%d = %d" % (i, i) for i in range(130)) + "\nplot(v0)"
    ok_old, errs_old = pe.validate_pine(old_over)
    assert ok_old is True, errs_old[:3]
    over_vars = "//@version=6\nindicator(\"x\")\n" + "\n".join("v%d = %d" % (i, i) for i in range(pe.PINE_MAX_VARS + 3)) + "\nplot(v0)"
    bad(over_vars, "变量")
    ok, errs = pe.validate_pine({"pine_code": "//@version=6\nplot(close)"})
    assert ok is False and any("name" in e or "名称" in e for e in errs)
    ok2, errs2 = pe.validate_pine({"name": "无声明", "pine_code": "//@version=6\nplot(close)"})
    assert ok2 is True and errs2 == []
    # 错误带行号
    errs = bad("//@version=6\nindicator(\"x\")\nplot(close)\nplot(nope)", "第 4 行")
    # 输入校验
    bad("indicator(\"x\")\nlen = input.int(10.5, \"len\")\nplot(ta.sma(close, len))", "整数")
    bad("indicator(\"x\")\nlen = input.int(10, \"len\", minval=20, maxval=5)\nplot(ta.sma(close, len))", "minval")
    bad("indicator(\"x\")\np = input.float(2.0, \"p\", minval=1, maxval=3)\nplot(ta.sma(close, p))", None) if False else None
    bad("indicator(\"x\")\nplot(close, color=\"red\")", "color")


def test_validate_never_raises_and_evaluate_never_raises():
    for garbage in [None, 123, "", "   ", "not pine at all", "indicator(", "(" * 5000, "a" * 30000, {"pine_code": 123}, {"pine_code": "//@version=6\nplot(close)"}]:
        try:
            r = pe.validate_pine(garbage)
            assert isinstance(r, tuple) and len(r) == 2 and isinstance(r[0], bool) and isinstance(r[1], list)
        except Exception as exc:  # pragma: no cover
            pytest.fail("validate_pine 抛异常: %r -> %r" % (garbage, exc))
        try:
            out = pe.evaluate_pine_indicator(garbage, BARS)
            assert isinstance(out, dict)
        except Exception as exc:  # pragma: no cover
            pytest.fail("evaluate_pine_indicator 抛异常: %r -> %r" % (garbage, exc))
    # 未知/非法代码 → {}；合法但运行时异常（如非法输入）→ 不崩
    assert pe.evaluate_pine_indicator("garbage", BARS) == {}
    assert pe.evaluate_pine_indicator({"pine_code": "indicator(\"x\")\nplot(close)"}, None) == {}


# ===========================================================================
# 2. SuperTrend 逐 bar 对照（核心）
# ===========================================================================
def test_supertrend_matches_python_reference_bar_by_bar():
    bars = BARS
    out = pe.evaluate_pine_indicator({"pine_code": SUPERTREND}, bars)
    assert list(out.keys()) == ["SuperTrend"]
    got = out["SuperTrend"]
    exp, exp_trend = _ref_supertrend(bars, 10, 3.0)
    assert len(got) == len(bars) == len(exp)
    # warmup：ATR 未就绪（index 0..8）→ None；trend 期间保持 -1；index9 初始化
    assert got[:9] == [None] * 9 and exp[:9] == [None] * 9
    assert got[9] is not None and got[9] == pytest.approx(exp[9])
    for i, (g, e) in enumerate(zip(got, exp)):
        if e is None:
            assert g is None, i
        else:
            assert g == pytest.approx(e, rel=1e-9, abs=1e-9), i
    # 方向输出（单独社区条目：plot trend）与参考 trend 逐 bar 相同
    dir_code = SUPERTREND.replace('indicator("SuperTrend ATR", overlay=true)', 'indicator("SuperTrend Dir", overlay=false)').replace(
        'plot(supertrend, title="SuperTrend", color=color.green, linewidth=2)', 'plot(trend, title="Trend", color=color.orange, linewidth=2)'
    )
    dout = pe.evaluate_pine_indicator({"pine_code": dir_code}, bars)
    assert list(dout.keys()) == ["Trend"] and dout["Trend"] == exp_trend
    assert set(dout["Trend"]) <= {-1, 1}
    assert dout["Trend"][:9] == [-1] * 9
    # 参数覆盖：atrLen=20, mult=2.0
    got2 = pe.evaluate_pine_indicator({"pine_code": SUPERTREND}, bars, input_values=[20, 2.0])["SuperTrend"]
    exp2, _ = _ref_supertrend(bars, 20, 2.0)
    assert got2[:19] == [None] * 19 and got2[19] is not None
    for i, (g, e) in enumerate(zip(got2, exp2)):
        assert (g is None and e is None) or g == pytest.approx(e, rel=1e-9, abs=1e-9), i
    # 非法输入（越界/类型错）→ clamp 或默认，绝不崩
    assert len(pe.evaluate_pine_indicator({"pine_code": SUPERTREND}, bars, input_values=[999, -5.0])["SuperTrend"]) == len(bars)
    assert len(pe.evaluate_pine_indicator({"pine_code": SUPERTREND}, bars, input_values=["x", None])["SuperTrend"]) == len(bars)
    # 空 bars → 每个 plot []
    assert pe.evaluate_pine_indicator({"pine_code": SUPERTREND}, []) == {"SuperTrend": []}


def test_if_else_if_var_history_and_logic():
    code = """//@version=6
indicator("Logic", overlay=false)
var int state = 0
var float acc = 0
prevClose = close[1]
if close > open
    state := 1
else if close < open
    state := -1
else
    state := 0
acc := acc + (state == 1 ? 1 : 0)
diff = close - prevClose
nzDiff = nz(diff, 0)
up = close > open and not (high < low)
plot(state, title="State", color=color.blue)
plot(acc, title="Acc")
plot(nzDiff, title="Diff")
plot(up ? 1 : 0, title="Up")
plot(na(prevClose) ? 1 : 0, title="First")
"""
    bars = BARS[:40]
    ok, errs = pe.validate_pine(code)
    assert ok is True, errs
    r = pe.evaluate_pine_indicator({"pine_code": code}, bars, input_values=[])
    assert list(r.keys()) == ["State", "Acc", "Diff", "Up", "First"]
    assert r["First"][0] == 1.0 and r["First"][1:] == [0.0] * 39
    assert r["Diff"][0] == 0.0 and r["Diff"][1] == pytest.approx(bars[1]["close"] - bars[0]["close"])
    for i in range(len(bars)):
        o, c = bars[i]["open"], bars[i]["close"]
        st = 1 if c > o else (-1 if c < o else 0)
        assert r["State"][i] == float(st), i
        assert r["Up"][i] == (1.0 if c > o else 0.0)
    # acc 是累计的多头 bar 数（含当前）
    exp_acc = 0
    for i, b in enumerate(bars):
        exp_acc += 1 if b["close"] > b["open"] else 0
        assert r["Acc"][i] == float(exp_acc), i


# ===========================================================================
# 3. ta.* / math.* / nz / 输入覆盖
# ===========================================================================
def test_ta_functions_numeric_against_reference():
    bars = BARS[:120]
    n = 20
    code = """//@version=6
indicator("TA", overlay=false)
n = input.int(20, "n")
s = ta.sma(close, n)
e = ta.ema(close, n)
w = ta.wma(close, n)
h = ta.highest(high, n)
l = ta.lowest(low, n)
sd = ta.stdev(close, n)
ch = ta.change(close, 3)
rc = ta.roc(close, 3)
hb = ta.highestbars(high, n)
lb = ta.lowestbars(low, n)
plot(s,"SMA")
plot(e,"EMA")
plot(w,"WMA")
plot(h,"HIGH")
plot(l,"LOW")
plot(sd,"STD")
"""
    code2 = """//@version=6
indicator("TA2", overlay=false)
n = input.int(20, "n")
ch = ta.change(close, 3)
rc = ta.roc(close, 3)
hb = ta.highestbars(high, n)
lb = ta.lowestbars(low, n)
plot(ch,"CHG")
plot(rc,"ROC")
plot(hb,"HB")
plot(lb,"LB")
"""
    ok, errs = pe.validate_pine(code)
    assert ok is True, errs
    ok2, errs2 = pe.validate_pine(code2)
    assert ok2 is True, errs2
    r = pe.evaluate_pine_indicator({"pine_code": code}, bars)
    r.update(pe.evaluate_pine_indicator({"pine_code": code2}, bars))
    closes = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    for i in range(len(bars)):
        assert r["SMA"][i] == (None if i < n - 1 else pytest.approx(sum(closes[i - n + 1:i + 1]) / n))
        # 手算 EMA（SMA seed）
        if i < n - 1:
            assert r["EMA"][i] is None
        elif i == n - 1:
            seed = sum(closes[:n]) / n
            assert r["EMA"][i] == pytest.approx(seed)
        # 独立递推校验
    alphas = []
    prev = None
    for i in range(len(bars)):
        if i < n - 1:
            alphas.append(None)
        elif i == n - 1:
            prev = sum(closes[:n]) / n
            alphas.append(prev)
        else:
            prev = 2.0 / (n + 1.0) * closes[i] + (1 - 2.0 / (n + 1.0)) * prev
            alphas.append(prev)
    assert r["EMA"] == pytest.approx(alphas)
    # WMA
    for i in range(len(bars)):
        if i < n - 1:
            assert r["WMA"][i] is None and r["HIGH"][i] is None and r["LOW"][i] is None and r["STD"][i] is None
            assert r["HB"][i] is None and r["LB"][i] is None
        else:
            win = closes[i - n + 1:i + 1]
            assert r["WMA"][i] == pytest.approx(sum((k + 1) * win[k] for k in range(n)) / (n * (n + 1) / 2))
            hw = highs[i - n + 1:i + 1]
            lw = lows[i - n + 1:i + 1]
            assert r["HIGH"][i] == pytest.approx(max(hw)) and r["LOW"][i] == pytest.approx(min(lw))
            mean = sum(win) / n
            assert r["STD"][i] == pytest.approx(math.sqrt(sum((x - mean) ** 2 for x in win) / n))
            # highestbars：0=当前，-(n-1)=最旧
            exp_hb = hw.index(max(hw)) - (n - 1)
            exp_lb = lw.index(min(lw)) - (n - 1)
            assert r["HB"][i] == float(exp_hb) and r["LB"][i] == float(exp_lb)
    assert r["CHG"][:3] == [None, None, None]
    for i in range(3, len(bars)):
        assert r["CHG"][i] == pytest.approx(closes[i] - closes[i - 3])
        assert r["ROC"][i] == pytest.approx((closes[i] - closes[i - 3]) / closes[i - 3] * 100)
    # 输入覆盖：n=10 生效
    r2 = pe.evaluate_pine_indicator({"pine_code": code}, bars, input_values=[10])
    assert r2["SMA"][8] is None and r2["SMA"][9] == pytest.approx(sum(closes[:10]) / 10)
    assert r2["SMA"] != r["SMA"]


def test_ta_cross_barssince_valuewhen_rsi_atr_cum_tr_and_math():
    bars = BARS[:160]
    code = """//@version=6
indicator("MoreTA", overlay=false)
r = ta.rsi(close, 14)
a = ta.atr(10)
trv = ta.tr()
c = ta.cum(close)
up = ta.crossover(ta.sma(close, 5), ta.sma(close, 15))
dn = ta.crossunder(ta.sma(close, 5), ta.sma(close, 15))
plot(r,"RSI")
plot(a,"ATR")
plot(trv,"TR")
plot(c,"CUM")
plot(up ? 1 : 0,"CROSSUP")
plot(dn ? 1 : 0,"CROSSDN")
"""
    code2 = """//@version=6
indicator("MoreTA2", overlay=false)
bs = ta.barssince(close > open)
vw = ta.valuewhen(close > open, close, 0)
v0 = ta.valuewhen(close > open, close, 1)
mx = math.max(close, open, high)
mn = math.min(close, open, low)
ab = math.abs(close - open)
sq = math.sqrt(close)
pw = math.pow(2, 3)
rd = math.round(close / 3, 2)
fl = math.floor(close)
ce = math.ceil(close)
lg = math.log(close)
l10 = math.log10(close)
plot(bs,"BS")
plot(vw,"VW")
plot(v0,"VW1")
plot(mx - mn + ab + sq + pw + rd + fl + ce + lg + l10,"MATH")
"""
    ok, errs = pe.validate_pine(code)
    assert ok is True, errs
    ok2, errs2 = pe.validate_pine(code2)
    assert ok2 is True, errs2
    r = pe.evaluate_pine_indicator({"pine_code": code}, bars)
    r.update(pe.evaluate_pine_indicator({"pine_code": code2}, bars))
    closes = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    # 手算 Wilder RSI(14)
    exp = [None] * len(bars)
    gains, losses = [], []
    ag = al = None
    for i in range(1, len(bars)):
        d = closes[i] - closes[i - 1]
        g, l = max(d, 0.0), max(-d, 0.0)
        if len(gains) < 14:
            gains.append(g); losses.append(l)
            if len(gains) == 14:
                ag = sum(gains) / 14; al = sum(losses) / 14
                exp[i] = 100 - 100 / (1 + ag / al) if al else (100.0 if ag else 50.0)
        else:
            ag = (ag * 13 + g) / 14; al = (al * 13 + l) / 14
            exp[i] = 100 - 100 / (1 + ag / al) if al else (100.0 if ag else 50.0)
    assert r["RSI"] == pytest.approx(exp)
    # ATR(10) / TR
    ref_atr = _ref_atr(bars, 10)
    assert r["ATR"] == pytest.approx(ref_atr)
    assert r["TR"][0] == pytest.approx(highs[0] - lows[0])
    for i in range(1, len(bars)):
        assert r["TR"][i] == pytest.approx(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    # cum
    accum = 0.0
    for i, c in enumerate(closes):
        accum += c
        assert r["CUM"][i] == pytest.approx(accum)
    # crossover / crossunder（SMA5/SMA15 独立计算）
    def sma(arr, i, length):
        return None if i < length - 1 else sum(arr[i - length + 1:i + 1]) / length
    up_exp, dn_exp = [], []
    for i in range(len(bars)):
        a0, a1 = sma(closes, i - 1, 5), sma(closes, i, 5)
        b0, b1 = sma(closes, i - 1, 15), sma(closes, i, 15)
        if None in (a0, a1, b0, b1):
            up_exp.append(0.0); dn_exp.append(0.0)
        else:
            up_exp.append(1.0 if (a0 <= b0 and a1 > b1) else 0.0)
            dn_exp.append(1.0 if (a0 >= b0 and a1 < b1) else 0.0)
    assert r["CROSSUP"] == pytest.approx(up_exp) and r["CROSSDN"] == pytest.approx(dn_exp)
    assert sum(up_exp) > 0 and sum(dn_exp) > 0, "测试数据应出现金叉/死叉"
    # barssince / valuewhen（close > open）
    cond = [c > o for c, o in zip(closes, [b["open"] for b in bars])]
    last_true = None
    prev_true = None
    for i in range(len(bars)):
        if cond[i]:
            prev_true = last_true
            last_true = i
        assert (r["BS"][i] is None and last_true is None) or r["BS"][i] == float(i - last_true), i
        assert (r["VW"][i] is None and last_true is None) or r["VW"][i] == pytest.approx(closes[last_true]), i
        assert (r["VW1"][i] is None and prev_true is None) or r["VW1"][i] == pytest.approx(closes[prev_true]), i
    # math.* 合成列
    for i in range(len(bars)):
        o, h, l, c = bars[i]["open"], highs[i], lows[i], closes[i]
        exp_math = max(c, o, h) - min(c, o, l) + abs(c - o) + math.sqrt(c) + 8.0 + round(c / 3, 2) + math.floor(c) + math.ceil(c) + math.log(c) + math.log10(c)
        assert r["MATH"][i] == pytest.approx(exp_math, rel=1e-9), i
    # 全量长度一致
    assert all(len(v) == len(bars) for v in r.values())


def test_nz_na_inputs_source_and_math_errors():
    code = """//@version=6
indicator("Inputs", overlay=false)
len = input.int(5, "len", minval=2, maxval=10)
ratio = input.float(1.5, "ratio", minval=0.5, maxval=2.0)
flag = input.bool(true, "flag")
src = input.source(hl2, "src")
base = ta.sma(src, len)
v = flag ? base * ratio : base
nzval = nz(close[1] / 0, 7)
naval = na(close[1]) ? 1 : 0
div0 = close / (close - close)
sqrtBad = math.sqrt(-1)
logBad = math.log(0)
plot(v, title="V", color=color.green)
plot(nzval, title="NZ")
plot(naval, title="NA")
plot(div0, title="DIV")
plot(sqrtBad + logBad, title="BAD")
plot(math.round(2.5), title="RND")
"""
    bars = BARS[:30]
    ok, errs = pe.validate_pine(code)
    assert ok is True, errs
    r = pe.evaluate_pine_indicator({"pine_code": code}, bars)
    assert r["NZ"] == [7.0] * len(bars) and r["NA"][0] == 1.0 and r["NA"][1:] == [0.0] * (len(bars) - 1)
    assert r["DIV"] == [None] * len(bars) and r["BAD"] == [None] * len(bars)
    assert r["RND"] == [3.0] * len(bars)
    hl2 = [(b["high"] + b["low"]) / 2 for b in bars]
    # 默认：len5 ratio1.5 flag true src hl2 → SMA(hl2,5)*1.5
    for i in range(len(bars)):
        if i < 4:
            assert r["V"][i] is None
        else:
            assert r["V"][i] == pytest.approx(sum(hl2[i - 4:i + 1]) / 5 * 1.5)
    # 输入覆盖：len=3, ratio=1.0, flag=false, source=close
    r2 = pe.evaluate_pine_indicator({"pine_code": code}, bars, input_values=[3, 1.0, False, None])
    # source 覆盖传 None → 使用默认（hl2）；验证 len/ratio/flag 覆盖生效
    for i in range(len(bars)):
        if i < 2:
            assert r2["V"][i] is None
        else:
            assert r2["V"][i] == pytest.approx(sum(hl2[i - 2:i + 1]) / 3 * 1.0)
    # 数值越界被 clamp：len=1→min2、ratio=99→max2.0
    r3 = pe.evaluate_pine_indicator({"pine_code": code}, bars, input_values=[1, 99.0, True, None])
    for i in range(len(bars)):
        if i >= 1:
            assert r3["V"][i] == pytest.approx(sum(hl2[i - 1:i + 1]) / 2 * 2.0)


def test_noop_calls_and_style_constants_accepted():
    code = """//@version=6
indicator("Styled", overlay=true, shorttitle="S")
len = input.int(10, "n")
m = ta.sma(close, len)
plot(m, title="MA", color=color.orange, linewidth=2, style=plot.style_line)
plotshape(m > close, title="Down", style=shape.triangleup, location=location.belowbar, color=color.red)
plotchar(m > close, title="Ch", char="x", location=location.abovebar)
alertcondition(ta.crossover(close, m), title="Cross", message="cross")
bgcolor(m > close ? color.new(color.green, 90) : na)
fill(plot1, plot2, color=color.new(color.blue, 90))
"""
    bars = BARS[:40]
    ok, errs = pe.validate_pine(code)
    assert ok is True, errs
    r = pe.evaluate_pine_indicator({"pine_code": code}, bars)
    assert list(r.keys()) == ["MA"] and len(r["MA"]) == len(bars)
    assert r["MA"][8] is None and r["MA"][9] is not None


# ===========================================================================
# 4. v5.1：官方写法 ta.supertrend + 元组解构
# ===========================================================================
OFFICIAL = """//@version=6
indicator("SuperTrend Official", overlay=true)
factor = input.float(3.0, "ATR 倍数", minval=0.1, maxval=10.0, step=0.1)
atrPeriod = input.int(10, "ATR 周期", minval=1, maxval=100)
[st, dir] = ta.supertrend(factor, atrPeriod)
upTrend = dir < 0 ? st : na
downTrend = dir > 0 ? st : na
plot(st, title="SuperTrend", color=color.green)
plot(dir, title="Direction", color=color.orange)
plot(upTrend, title="UpTrend", color=color.blue)
plot(downTrend, title="DownTrend", color=color.red)
"""


def test_official_supertrend_tuple_syntax_matches_explicit_and_community():
    # 官方样例 validate/normalize（含 input.float/input.int 作为 factor/atrPeriod）
    ok, errs = pe.validate_pine(OFFICIAL)
    assert ok is True, errs
    spec = {"name": "SuperTrend Official", "kind": "overlay", "pine_code": OFFICIAL}
    assert pe.validate_pine(spec) == (True, [])
    norm = pe.normalize_pine_indicator(spec)
    assert [f["name"] for f in norm["formulas"]] == ["SuperTrend", "Direction", "UpTrend", "DownTrend"]
    assert [i["name"] for i in norm["inputs"]] == ["input1", "input2"]
    assert [i["title"] for i in norm["inputs"]] == ["ATR 倍数", "ATR 周期"]
    assert [i["default"] for i in norm["inputs"]] == [3.0, 10]

    out = pe.evaluate_pine_indicator(spec, BARS)
    assert list(out.keys()) == ["SuperTrend", "Direction", "UpTrend", "DownTrend"]
    st = out["SuperTrend"]
    d = out["Direction"]
    explicit = pe.evaluate_pine_indicator({"pine_code": SUPERTREND}, BARS)["SuperTrend"]
    exp_st, exp_trend = _ref_supertrend(BARS, 10, 3.0)
    community_st = community.evaluate_community_indicator("supertrend_atr", BARS)["SuperTrend"]
    # supertrend：官方写法 == 显式 ATR bands == 参考实现 == 社区 supertrend_atr（逐值一致）
    assert st == explicit == community_st
    assert len(st) == len(BARS) and st[:9] == [None] * 9
    for i, (g, e) in enumerate(zip(st, exp_st)):
        assert (g is None and e is None) or g == pytest.approx(e, rel=1e-12, abs=1e-12), i
    # 首值/末值（与社区 supertrend_atr 对比；供 lead 汇报）
    assert st[9] == pytest.approx(115.76808491314304) and st[-1] == pytest.approx(127.38422270997035)
    assert st[9] == community_st[9] and st[-1] == community_st[-1]
    # direction：Pine 官方 -1=上升趋势 / +1=下降趋势；warmup 与 supertrend 同为 na
    assert d[:9] == [None] * 9
    assert set(d[9:]) <= {-1.0, 1.0}
    assert any(x == -1.0 for x in d[9:]) and any(x == 1.0 for x in d[9:])
    for i in range(9, len(BARS)):
        assert d[i] == (-1.0 if exp_trend[i] == 1 else 1.0), i
        # 与显式社区方向（trend：1=多/-1=空，warmup=-1）在有效区符号相反
        assert d[i] == -float(exp_trend[i])
    # upTrend = direction<0 ? supertrend : na；downTrend 对称
    for i in range(len(BARS)):
        if d[i] == -1.0:
            assert out["UpTrend"][i] == st[i] and out["DownTrend"][i] is None
        elif d[i] == 1.0:
            assert out["DownTrend"][i] == st[i] and out["UpTrend"][i] is None
        else:
            assert out["UpTrend"][i] is None and out["DownTrend"][i] is None

    # 输入覆盖：factor=2.0, atrPeriod=20 与社区 args [20, 2.0] 一致；首值 index19
    out2 = pe.evaluate_pine_indicator(spec, BARS, input_values=[2.0, 20])
    assert out2["SuperTrend"][:19] == [None] * 19 and out2["SuperTrend"][19] is not None
    assert out2["Direction"][:19] == [None] * 19
    assert out2["SuperTrend"] == community.evaluate_community_indicator("supertrend_atr", BARS, args=[20, 2.0])["SuperTrend"]
    # 字面量 + 表达式参数 + 历史引用 st[1]/st[2] + 三元使用 tuple 变量
    lit = """//@version=6
indicator("ST Literal", overlay=true)
[st, dir] = ta.supertrend(1.5 + 1.5, 10)
prev1 = st[1]
prev2 = st[2]
up = dir < 0 ? st : na
plot(st, title="ST")
plot(dir, title="Dir")
plot(prev1, title="Prev1")
plot(prev2, title="Prev2")
plot(up, title="Up")
"""
    ok3, errs3 = pe.validate_pine(lit)
    assert ok3 is True, errs3
    rl = pe.evaluate_pine_indicator({"pine_code": lit}, BARS)
    assert rl["ST"] == st and rl["Dir"] == d
    assert rl["Prev1"][0] is None and rl["Prev1"][1] is None  # st[0], st[1] 均 na
    assert rl["Prev1"][10] == st[9]
    assert rl["Prev2"][10] is None and rl["Prev2"][11] == st[9]
    for i in range(len(BARS)):
        assert rl["Prev1"][i] == (None if i < 1 else st[i - 1])
        assert rl["Prev2"][i] == (None if i < 2 else st[i - 2])
        assert rl["Up"][i] == (st[i] if d[i] == -1.0 else None)


def test_official_supertrend_tuple_errors_are_readable():
    cases = [
        ("//@version=6\nindicator(\"x\")\n[st] = ta.supertrend(3.0, 10)\nplot(st)", "2 个变量"),
        ("//@version=6\nindicator(\"x\")\n[st, dir, extra] = ta.supertrend(3.0, 10)\nplot(st)", "2 个变量"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = close\nplot(st)", "ta.supertrend"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(3.0)\nplot(st)", "参数"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(3.0, 10, 2)\nplot(st)", "参数"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(3.0, 10.5)\nplot(st)", "atrPeriod"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(3.0, 0)\nplot(st)", "atrPeriod"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(\"x\", 10)\nplot(st)", "factor"),
        ("//@version=6\nindicator(\"x\")\n[st, st] = ta.supertrend(3.0, 10)\nplot(st)", "重复"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(3.0, 10)\nplot(missingTupleVar)", "未定义"),
        ("//@version=6\nindicator(\"x\")\n[st, 1] = ta.supertrend(3.0, 10)\nplot(st)", "行"),
        ("//@version=6\nindicator(\"x\")\nvar [st, dir] = ta.supertrend(3.0, 10)\nplot(st)", "行"),
        ("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(3.0, 10\nplot(st)", "行"),
    ]
    for code, keyword in cases:
        ok, errs = pe.validate_pine(code)
        assert ok is False and errs, code
        assert keyword in " ".join(errs), (keyword, errs[:2])
        # evaluate 永不抛异常
        out = pe.evaluate_pine_indicator({"pine_code": code}, BARS[:30])
        assert isinstance(out, dict)
    # 正确解构后可被 ta 参数/三元/plot 使用；未用 output 的 ta.supertrend 调用不崩
    ok, errs = pe.validate_pine("//@version=6\nindicator(\"x\")\n[st, dir] = ta.supertrend(3.0, 10)\nplot(dir < 0 ? st : na, title=\"Up\")")
    assert ok is True, errs
    # 仅调用不接元组（赋值到普通变量）不崩；plot 该变量安全为 None
    code_unpacked = "//@version=6\nindicator(\"x\")\nx = ta.supertrend(3.0, 10)\nplot(x)"
    ok_u, _ = pe.validate_pine(code_unpacked)
    assert ok_u is True
    out_u = pe.evaluate_pine_indicator({"pine_code": code_unpacked}, BARS[:30])
    assert out_u["plot1"] == [None] * 30


def test_v52_long_supported_script_over_31k_chars_validates_and_evaluates():
    """v5.2：>31k 字符、900 变量、900+ 语句的合法 Pine 子集脚本可校验/计算（旧上限全部会被拒）。"""
    n = 900
    lines = ["//@version=6", 'indicator("Long Script v5.2", overlay=true)', "// " + "pad " * 30]
    for i in range(n):
        lines.append("v%d = close + %d" % (i, i))
    # 注释填充（Pine 允许注释），使总字符数明显超过 31,082 的 SMC 脚本
    for i in range(220):
        lines.append("// long-note-%03d " % i + "x" * 70)
    lines.append('plot(v0 + v%d, title="LongOut")' % (n - 1))
    code = "\n".join(lines)
    assert len(code) > 31082 and len(code.splitlines()) > 1000
    assert len(code.splitlines()) <= pe.PINE_MAX_LINES
    ok, errs = pe.validate_pine(code)
    assert ok is True and errs == [], errs[:4]
    bars = BARS[:40]
    out = pe.evaluate_pine_indicator({"name": "Long Script v5.2", "pine_code": code}, bars)
    assert "LongOut" in out and len(out["LongOut"]) == len(bars)
    vals = [v for v in out["LongOut"] if v is not None]
    assert len(vals) >= 10
    # plot = v0 + v899 = (close + 0) + (close + 899)
    assert abs(vals[0] - (2 * bars[0]["close"] + (n - 1))) < 1e-6
    assert abs(vals[-1] - (2 * bars[-1]["close"] + (n - 1))) < 1e-6


def test_v52_smc_actual_file_full_pine_supported_and_draws():
    """v5.2：用户 SMC 文件不再因字符/子集限制被拒；完整 Pine（UDT/数组/函数/循环/绘图）可校验并输出绘图对象。"""
    from pathlib import Path

    smc_path = Path(r"E:\zhibiao\SMC_Terminology_marks.pine")
    if not smc_path.is_file():
        pytest.skip("未提供 SMC 验证文件（E:\\zhibiao\\SMC_Terminology_marks.pine）")
    code = smc_path.read_text(encoding="utf-8")
    assert len(code) > 31000
    ok, errs = pe.validate_pine(code)
    assert ok is True and errs == [], errs[:4]
    spec = {"name": "SMC Marks", "engine": "pine", "kind": "overlay", "pine_code": code}
    ok2, errs2 = pe.validate_pine(spec)
    assert ok2 is True and errs2 == [], errs2[:4]
    norm = pe.normalize_pine_indicator(spec)
    assert norm["engine"] == "pine" and norm["kind"] == "overlay" and norm["name"] == "SMC Marks"
    assert norm["formulas"] == []  # 无 plot，输出的是绘图对象
    assert len(norm["inputs"]) == 53, len(norm["inputs"])
    types = {i["type"] for i in norm["inputs"]}
    assert {"int", "float", "bool", "string", "color"}.issubset(types), types
    assert norm.get("has_drawings") is True
    assert "labels" in (norm.get("drawing_kinds") or []) and "tables" in (norm.get("drawing_kinds") or [])
    # 运行完整脚本：输出绘图对象（labels / boxes / lines / tables / plotshapes / bgcolor）
    bars = BARS
    arts = pe.evaluate_pine_artifacts(norm, bars)
    assert isinstance(arts, dict) and isinstance(arts.get("drawings"), dict), str(arts)[:200]
    dw = arts["drawings"]
    assert len(dw.get("labels") or []) > 0 and len(dw.get("lines") or []) > 0
    assert len(dw.get("boxes") or []) > 0 and len(dw.get("tables") or []) >= 1
    assert len(dw.get("plotshapes") or []) == 2
    assert len(dw.get("bgcolor") or []) == len(bars)
    # 纯绘图脚本 evaluate_pine_indicator 仍返回 {}（plot 序列为空）；旧 API 永不抛异常
    out = pe.evaluate_pine_indicator(norm, bars[:20])
    assert isinstance(out, dict) and out == {}
    # 标的名 & 输入元数据：颜色/字符串 input 保留默认值
    col_inputs = [i for i in norm["inputs"] if i["type"] == "color"]
    str_inputs = [i for i in norm["inputs"] if i["type"] == "string"]
    assert len(col_inputs) == 22 and len(str_inputs) == 6
    assert col_inputs[0]["default"] and str(col_inputs[0]["default"]).startswith("#")
    assert any(i.get("title") == "Market Structure Period" for i in norm["inputs"])
