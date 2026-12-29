"""完整 Pine v6 引擎（pine_full）测试：UDT/数组/函数/循环/switch/绘图/TA/输入/校验/安全/SMC。

策略：
* 小型确定性脚本逐值断言（构造/别名/历史/数组/删除/表格/颜色/输入）；
* 校验错误使用中文 + 行号用例；
* SMC 真实文件（若存在）验证 420/600 bars 的绘图对象与耗时；
* 与旧 ``pine_engine`` 的分派/归一化/绘图产物做集成冒烟。
"""
from __future__ import annotations

import math
import re
import time
import textwrap
from pathlib import Path

import pytest

from tradingflow.indicators import pine_engine as pe
from tradingflow.indicators import pine_full as pf

try:  # 旧测试文件里的旧子集脚本（若导入环境不允许则跳过相关断言）
    from tests.test_pine_indicators import SUPERTREND as _OLD_SUPERTREND
except Exception:  # pragma: no cover
    _OLD_SUPERTREND = None

SMC_PATH = Path(r"E:\zhibiao\SMC_Terminology_marks.pine")
SMC_COPY = Path(__file__).resolve().parent.parent / "SMC_Terminology_marks.pine"


# ===========================================================================
# 数据构造
# ===========================================================================
def _bars(n=10):
    """确定性 OHLC：i%3==0 收阴，其余收阳（i=0,3,6 跌；其余涨）。"""
    rows = []
    for i in range(n):
        o = 100.0 + i * 0.1
        c = o + (1.0 if i % 3 != 0 else -0.5)
        h = max(o, c) + 0.4
        l = min(o, c) - 0.4
        rows.append({"time": 1_790_000_000_000 + i * 300_000, "open": o, "high": h,
                     "low": l, "close": c, "volume": 1000.0 + i})
    return rows


def _smc_bars(n):
    """与 tests/test_pine_indicators.py 的 BARS 相同公式（合成趋势+震荡，5 分钟 bar）。"""
    rows = []
    for i in range(n):
        c = 100.0 + 8.0 * math.sin(i / 7.0) + 0.08 * i + (i % 5 - 2) * 0.25
        o = c - 0.35 * math.sin(i / 4.0) - 0.05 * math.cos(i / 3.0)
        h = max(o, c) + 0.8 + 0.3 * abs(math.sin(i / 5.0))
        l = min(o, c) - 0.8 - 0.3 * abs(math.cos(i / 6.0))
        v = 1000.0 + 250.0 * math.sin(i / 9.0) + (i % 7) * 35.0 + i * 0.5
        rows.append({"time": 1_790_000_000_000 + i * 300_000, "open": o, "high": h,
                     "low": l, "close": c, "volume": v})
    return rows


def _code(s):
    return textwrap.dedent(s).strip() + "\n"


def _smc_code():
    if SMC_PATH.is_file():
        return SMC_PATH.read_text(encoding="utf-8")
    if SMC_COPY.is_file():
        return SMC_COPY.read_text(encoding="utf-8")
    return None


# ===========================================================================
# 1. 分派判定
# ===========================================================================
def test_is_extended_script_flags():
    assert pf.is_extended_script("") is False
    assert pf.is_extended_script(None) is False  # type: ignore[arg-type]
    old = _code("""
        //@version=6
        indicator("Old", overlay=true)
        n = input.int(10, "n")
        a = ta.sma(close, n)
        var float upper = na
        upper := close > a ? close : upper[1]
        plot(upper, title="Upper", color=color.green)
        plotshape(close > a, title="Up", style=shape.triangleup, location=location.belowbar, color=color.red)
        bgcolor(close > a ? color.new(color.blue, 90) : na)
        fill(plot1, plot2, color=color.new(color.green, 90))
    """)
    assert pf.is_extended_script(old) is False
    if _OLD_SUPERTREND is not None:
        assert pf.is_extended_script(_OLD_SUPERTREND) is False
    feature_scripts = [
        'indicator("x")\ntype P\n    int a = 1\nplot(close)',
        'indicator("x")\nf(int x) => x * 2\nplot(f(1))',
        'indicator("x")\nfor i = 0 to 3\n    x = i\nplot(close)',
        'indicator("x")\nwhile true\n    x = 1\nplot(close)',
        'indicator("x")\nswitch close\n    1 => 1\n    => 0\nplot(close)',
        'indicator("x")\nlabel.new(0, close, "a")\nplot(close)',
        'indicator("x")\nbox.new(0, high, 1, low)\nplot(close)',
        'indicator("x")\nline.new(0, close, 1, close)\nplot(close)',
        'indicator("x")\ntable.new(position.top_right, 1, 1)\nplot(close)',
        'indicator("x")\nvar array<box> a = array.new<box>()\nplot(close)',
        'indicator("x")\nplot(timeframe.in_seconds())\n',
        'indicator("x")\nplot(barstate.islast ? 1 : 0)',
        'indicator("x")\nplot(syminfo.mintick)',
        'indicator("x")\nplot(str.tostring(close) == "" ? 1 : 0)',
        'indicator("x")\ns = input.string("A", "s")\nplot(close)',
        'indicator("x")\nc = input.color(#ff0000, "c")\nplot(close)',
        'indicator("x")\nplot(ta.pivothigh(high, 2, 2))',
        'indicator("x")\nplot(math.avg(close, open))',
        'indicator("x")\nplot(int(close))',
        'indicator("x")\nP p = P.new()\nplot(close)',
        'indicator("x")\nplot(close)\nimport os',
        'indicator("x")\nplot(close)\nstrategy("s")',
    ]
    for script in feature_scripts:
        assert pf.is_extended_script(script) is True, script
    # 注释/字符串里的关键词不触发分派
    assert pf.is_extended_script('indicator("for while type label.new")\nplot(close)\n// for while => label.new') is False


# ===========================================================================
# 2. 综合功能：UDT + 数组 + 用户函数 + for/for-in + switch + 全部绘图
# ===========================================================================
FULL_DEMO = _code("""
    //@version=6
    indicator("Full Demo", overlay=true)

    type Point
        int idx = 0
        float px = na
        bool hit = false

    f_bucket(string s) =>
        switch s
            "up" => 1
            "down" => -1
            => 0

    f_push(array<box> bs, box b, int cap) =>
        bs.push(b)
        if bs.size() > cap
            bs.pop().delete()
        0

    var Point cur = Point.new()
    var array<box> zones = array.new<box>()
    var array<label> marks = array.new<label>()
    var int acc = 0

    cur.idx := bar_index
    cur.px := close
    cur.hit := close > open
    int dir = f_bucket(close > open ? "up" : close < open ? "down" : "flat")
    acc := acc + dir

    Point q = Point.new(7, 1.5, true)
    Point q2 = Point.new(px = 2.5, hit = false, idx = 3)

    if barstate.islast
        label.new(0, 10.5, "first", color = color.new(color.red, 50), style = label.style_label_up, textcolor = color.white, size = size.small, tooltip = "tip")
        for s in array.from("keep", "drop")
            marks.push(label.new(1, 11.0, s, color = color(na), textcolor = color.green, style = label.style_label_left, size = size.tiny))
        marks.get(1).delete()
        for i = 2 to 0
            label.new(i, 12.0 + i, str.tostring(i))
        box.new(0, 20.0, bar_index, 15.0, bgcolor = #11223344, border_color = color.red, border_width = 2, text = "zone", text_color = color.white, text_size = size.small, text_halign = text.align_left)
        line.new(0, 30.0, bar_index, 31.0, color = #00ff00, style = line.style_dashed, width = 2)
        var table t = table.new(position.top_right, 2, 2, bgcolor = #01020380, border_color = #AABBCC, border_width = 1, frame_color = #DDEEFF, frame_width = 2)
        table.cell(t, 0, 0, "k", text_color = color.white, text_size = size.small)
        table.cell(t, 1, 0, str.tostring(acc), text_color = color.yellow, text_halign = text.align_right)
        table.cell(t, 0, 1, "idx", text_color = color.white)
        table.cell(t, 1, 1, str.tostring(cur.idx), text_color = color.white)
        table.merge_cells(t, 0, 0, 1, 0)
        string comment = "up=" + str.tostring(cur.hit) + ",dir=" + str.tostring(dir) + ",q=" + str.tostring(q.idx) + str.tostring(q.px) + str.tostring(q.hit) + ",q2=" + str.tostring(q2.idx) + str.tostring(q2.px) + str.tostring(q2.hit)
        label.new(bar_index, 40.0, comment, size = size.tiny)

    plot(close, title="Close")
    plotshape(barstate.islast, title="LastBarShape", style = shape.triangleup, location = location.belowbar, color = color.green, offset = 0, size = size.tiny)
    bgcolor(barstate.islast ? color.new(color.blue, 80) : na, title="BG")
    alertcondition(ta.crossover(close, open), "Cross", "cross")
""")


def test_full_demo_drawings_and_series():
    bars = _bars(10)
    ok, errs = pf.validate_full(FULL_DEMO)
    assert ok is True and errs == [], errs
    out = pf.evaluate_full(FULL_DEMO, bars)
    assert isinstance(out, dict) and out
    assert set(out) == {"series", "drawings", "meta"}
    assert list(out["series"].keys()) == ["Close"]
    assert out["series"]["Close"] == [b["close"] for b in bars]
    assert out["meta"]["bars"] == 10
    assert out["meta"]["drawing_counts"] == {"labels": 6, "boxes": 1, "lines": 1, "tables": 1,
                                             "bgcolor": 1, "plotshapes": 1}

    d = out["drawings"]
    labels = d["labels"]
    assert [x["text"] for x in labels] == ["first", "keep", "2", "1", "0",
                                           "up=false,dir=-1,q=71.5true,q2=32.5false"]
    # label 1：color.new(red, 50) → 半透明；无底色；文本色/样式/尺寸/tooltip
    l0 = labels[0]
    assert l0["x"] == 0 and l0["y"] == 10.5
    assert l0["color"] == "#F0646880"          # color.red=#F06468，50% 透明度 → alpha 0x80
    assert l0["textcolor"] == "#FFFFFF" and l0["style"] == "label_up" and l0["size"] == "small"
    assert l0["tooltip"] == "tip"
    # label 2：color(na) → None；默认 tooltip ""
    l1 = labels[1]
    assert l1["x"] == 1 and l1["y"] == 11.0
    assert l1["color"] is None and l1["textcolor"] == "#27C98C"
    assert l1["style"] == "label_left" and l1["size"] == "tiny" and l1["tooltip"] == ""
    # 降序 for 产生 "2","1","0"
    assert [(x["x"], x["y"], x["text"]) for x in labels[2:5]] == [(2, 14.0, "2"), (1, 13.0, "1"), (0, 12.0, "0")]
    for x in labels[2:5]:
        assert x["color"] == "#6DA9FF" and x["textcolor"] == "#FFFFFF"
        assert x["style"] == "label_down" and x["size"] == "normal" and x["tooltip"] == ""
    # 最后一条 label：当前 bar_index、字符串拼接、默认样式
    last = labels[5]
    assert last["x"] == 9 and last["y"] == 40.0 and last["size"] == "tiny"
    assert last["color"] == "#6DA9FF" and last["style"] == "label_down"

    # box / line
    assert len(d["boxes"]) == 1
    bx = d["boxes"][0]
    assert bx == {"x1": 0, "y1": 20.0, "x2": 9, "y2": 15.0, "bgcolor": "#11223344",
                  "border_color": "#F06468", "border_width": 2.0, "text": "zone",
                  "text_color": "#FFFFFF", "text_size": "small", "text_halign": "left"}
    assert d["lines"] == [{"x1": 0, "y1": 30.0, "x2": 9, "y2": 31.0, "color": "#00FF00",
                           "style": "dashed", "width": 2.0}]

    # table：2x2、4 个 cell（含更新前状态）、merge、颜色/边框
    assert len(d["tables"]) == 1
    tb = d["tables"][0]
    assert tb["position"] == "top_right" and tb["columns"] == 2 and tb["rows"] == 2
    assert tb["bgcolor"] == "#01020380" and tb["border_color"] == "#AABBCC"
    assert tb["border_width"] == 1.0 and tb["frame_color"] == "#DDEEFF" and tb["frame_width"] == 2.0
    assert len(tb["cells"]) == 4
    c00, c10, c01, c11 = tb["cells"]
    assert (c00["column"], c00["row"], c00["text"]) == (0, 0, "k")
    assert c00["text_color"] == "#FFFFFF" and c00["text_size"] == "small" and c00["bgcolor"] is None
    assert (c10["column"], c10["row"], c10["text"]) == (1, 0, "2")       # acc=6 涨 - 4 跌 = 2
    assert c10["text_color"] == "#E5B94E" and c10["text_halign"] == "right"
    assert c01["text"] == "idx" and c01["text_color"] == "#FFFFFF"
    assert c11["text"] == "9" and c11["text_color"] == "#FFFFFF"
    assert c11["text_size"] == "normal" and c11["text_halign"] == "center"
    assert tb["merges"] == [{"start_col": 0, "start_row": 0, "end_col": 1, "end_row": 0}]

    # plotshape
    assert len(d["plotshapes"]) == 1
    ps = d["plotshapes"][0]
    assert ps["title"] == "LastBarShape" and ps["style"] == "triangleup"
    assert ps["location"] == "belowbar" and ps["color"] == "#27C98C"
    assert ps["offset"] == 0 and ps["size"] == "tiny"
    assert ps["series"] == [False] * 9 + [True]

    # bgcolor：长度 == bars；仅最后一根有颜色；color.new(blue, 80)
    bg = d["bgcolor"]
    assert len(bg) == 10 and bg[:9] == [None] * 9 and bg[9] == "#6DA9FF33"

    # meta.plots
    assert out["meta"]["plots"] == [{"title": "Close", "color": "#F0B969"}]


def test_udt_alias_field_mutation_defaults_and_constructors():
    script = _code("""
        //@version=6
        indicator("UDT Alias", overlay=false)
        type P
            int n = 0
            float v = na
        type S
            P hi
            P lo
            int trend = 0
        var S s = S.new(P.new(), P.new())
        P h = s.hi
        h.v := 5.5
        h.n := 7
        P p = P.new(5, 7.5)
        P q = P.new(v = 9.0, n = 3)
        plot(s.hi.v + s.hi.n + p.n + p.v + q.n + q.v + s.trend, title="V")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _bars(3))
    # 5.5+7 + 5+7.5 + 3+9 + 0 = 37.0；别名 h 修改的是 s.hi 同一对象
    assert out["series"]["V"] == [37.0, 37.0, 37.0]
    assert out["drawings"] == {"labels": [], "boxes": [], "lines": [], "tables": [],
                               "bgcolor": [None] * 3, "plotshapes": []}


# ===========================================================================
# 3. TA：pivot / crossover / 历史
# ===========================================================================
def _pivot_bars():
    highs = [1, 2, 5, 2, 1, 2, 3, 2, 1, 2]
    lows = [10, 9, 5, 9, 10, 9, 7, 9, 10, 9]
    rows = []
    for i in range(10):
        rows.append({"time": 1_790_000_000_000 + i * 300_000, "open": (highs[i] + lows[i]) / 2.0,
                     "high": float(highs[i]), "low": float(lows[i]),
                     "close": (highs[i] + lows[i]) / 2.0, "volume": 1.0})
    return rows


def test_pivothigh_pivotlow_semantics():
    script = _code("""
        //@version=6
        indicator("Pivots", overlay=false)
        float ph = ta.pivothigh(high, 2, 2)
        float pl = ta.pivotlow(low, 2, 2)
        plot(ph, title="PH")
        plot(pl, title="PL")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _pivot_bars())
    exp_ph = [None] * 10
    exp_pl = [None] * 10
    exp_ph[4], exp_ph[8] = 5.0, 3.0     # bar4 确认 index2 的高点；bar8 确认 index6 的高点
    exp_pl[4], exp_pl[8] = 5.0, 7.0
    assert out["series"]["PH"] == exp_ph
    assert out["series"]["PL"] == exp_pl
    # 等式极值不算 pivot（严格局部极值）：把 index3 抬到与 index2 同高后 bar4 不应再出 pivot
    bars = _pivot_bars()
    bars[3]["high"] = 5.0
    out2 = pf.evaluate_full(script, bars)
    assert out2["series"]["PH"][4] is None and out2["series"]["PH"][8] == 3.0


def test_crossover_crossunder_with_global_var_history():
    script = _code("""
        //@version=6
        indicator("Cross", overlay=false)
        float mid = (open + close) / 2
        bool up = ta.crossover(close, mid)
        bool dn = ta.crossunder(close, mid)
        plot(up ? 1 : 0, title="Up")
        plot(dn ? 1 : 0, title="Dn")
        plot(mid, title="Mid")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    bars = _bars(10)
    out = pf.evaluate_full(script, bars)
    expected_up = [0.0] * 10
    expected_dn = [0.0] * 10
    for i in (1, 4, 7):
        expected_up[i] = 1.0
    for i in (3, 6, 9):
        expected_dn[i] = 1.0
    assert out["series"]["Up"] == expected_up
    assert out["series"]["Dn"] == expected_dn
    assert out["series"]["Mid"] == [(b["open"] + b["close"]) / 2.0 for b in bars]


def test_history_builtin_and_top_level_variable():
    script = _code("""
        //@version=6
        indicator("Hist", overlay=false)
        float x = close
        plot(x[1], title="PrevX")
        plot(high[2] - low[2], title="Range2")
        var int cnt = 0
        cnt := cnt + 1
        plot(cnt[1], title="PrevCnt")
        float dl = 0
        for i = 1 to 2
            dl := dl + nz(low[i], 0)
        plot(dl, title="DynLow")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    bars = _bars(10)
    out = pf.evaluate_full(script, bars)
    assert out["series"]["PrevX"] == [None] + [b["close"] for b in bars[:-1]]
    assert out["series"]["Range2"] == [None, None] + [bars[i - 2]["high"] - bars[i - 2]["low"] for i in range(2, 10)]
    # cnt 在 bar i 结算后 = i+1；bar i 的 cnt[1] = bar i-1 的结算值 = i
    assert out["series"]["PrevCnt"] == [None] + [float(i) for i in range(1, 10)]
    # 动态下标：for i=1..2，low[i] 随循环变量取历史（不足 → nz 补 0）
    exp_dyn = []
    for i in range(10):
        s = 0.0
        for k in (1, 2):
            if i - k >= 0:
                s += bars[i - k]["low"]
        exp_dyn.append(s)
    assert out["series"]["DynLow"] == pytest.approx(exp_dyn)


def test_math_casts_and_nz():
    script = _code("""
        //@version=6
        indicator("Math", overlay=false)
        plot(math.avg(1, 2, 6), title="Avg")
        plot(int(math.avg(1, 2)), title="IntAvg")
        plot(math.round(2.5), title="Rnd")
        plot(math.round(-2.5), title="RndN")
        plot(math.max(1, 7, 3) - math.min(1, 7, 3), title="MM")
        plot(nz(close[1], 9), title="Nz")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    bars = _bars(5)
    out = pf.evaluate_full(script, bars)
    assert out["series"]["Avg"] == [3.0] * 5
    assert out["series"]["IntAvg"] == [1.0] * 5       # Pine int(1.5) 向零截断 = 1
    assert out["series"]["Rnd"] == [3.0] * 5          # 四舍五入（half away from zero）
    assert out["series"]["RndN"] == [-3.0] * 5
    assert out["series"]["MM"] == [6.0] * 5
    assert out["series"]["Nz"] == [9.0] + [b["close"] for b in bars[:-1]]


def test_ta_atr_sma_ema_against_reference():
    script = _code("""
        //@version=6
        indicator("TA Ref", overlay=false)
        float a = ta.atr(3)
        float s = ta.sma(close, 3)
        float e = ta.ema(close, 3)
        plot(a, title="ATR")
        plot(s, title="SMA")
        plot(e, title="EMA")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    bars = _bars(8)
    closes = [b["close"] for b in bars]
    trs = []
    for i, b in enumerate(bars):
        if i == 0:
            trs.append(b["high"] - b["low"])
        else:
            pc = bars[i - 1]["close"]
            trs.append(max(b["high"] - b["low"], abs(b["high"] - pc), abs(b["low"] - pc)))
    atr = [None] * 8
    atr[2] = sum(trs[:3]) / 3.0
    for i in range(3, 8):
        atr[i] = (atr[i - 1] * 2.0 + trs[i]) / 3.0
    sma = [None, None] + [sum(closes[i - 2:i + 1]) / 3.0 for i in range(2, 8)]
    ema = [None, None]
    prev = sum(closes[:3]) / 3.0
    ema.append(prev)
    for i in range(3, 8):
        prev = 0.5 * closes[i] + 0.5 * prev
        ema.append(prev)
    out = pf.evaluate_full(script, bars)
    assert out["series"]["ATR"] == pytest.approx(atr)
    assert out["series"]["SMA"] == pytest.approx(sma)
    assert out["series"]["EMA"] == pytest.approx(ema)


# ===========================================================================
# 4. 数组 / 循环 / switch / break / continue
# ===========================================================================
def test_arrays_methods_and_namespace_functions():
    script = _code("""
        //@version=6
        indicator("Arrays", overlay=false)
        var array<int> a = array.new<int>()
        a.push(1)
        a.push(2)
        a.unshift(0)
        a.insert(2, 5)
        a.set(0, 9)
        int sz = a.size()
        int g = a.get(0) + a.first() + a.last()
        int rem = a.remove(1)
        bool has = a.contains(5)
        bool has99 = a.contains(99)
        int ns = array.size(a)
        int idx = a.indexof(5)
        plot(sz * 1000 + g * 10 + rem + (has ? 100 : 0) + (has99 ? 1000 : 0) + ns * 10000 + idx, title="A")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _bars(3))
    # 手工推导见数组操作序列；bar0=34302, bar1=67310, bar2=100310
    assert out["series"]["A"][:2] == [34302.0, 67310.0]
    assert len(out["series"]["A"]) == 3


def test_while_for_break_continue_and_switch_variants():
    script = _code("""
        //@version=6
        indicator("Loops", overlay=false)
        f(int x) =>
            switch
                x > 0 => 1
                x < 0 => -1
                => 0
        f2(int x) =>
            switch x
                1 =>
                    int y = 10
                    y + 1
                2 => 5
                => 0
        f3(int x) => x * 2
        int i = 0
        int s = 0
        while i < 6
            i := i + 1
            if i == 3
                continue
            if i == 5
                break
            s := s + i
        for j = 0 to 10
            if j == 2
                continue
            if j == 4
                break
            s := s + j * 10
        int bys = 0
        for k = 0 to 10 by 3
            bys := bys + k
        for k = 10 to 0 by -3
            bys := bys + k
        plot(f(-2) * 100 + f(0) + f(7), title="F")
        plot(f2(1) + f2(2) + f2(3), title="F2")
        plot(s, title="S")
        plot(f3(21), title="F3")
        plot(bys, title="By")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _bars(2))
    assert out["series"]["F"] == [-99.0, -99.0]
    assert out["series"]["F2"] == [16.0, 16.0]
    assert out["series"]["S"] == [47.0, 47.0]
    assert out["series"]["F3"] == [42.0, 42.0]
    assert out["series"]["By"] == [40.0, 40.0]   # 0+3+6+9 + 10+7+4+1


def test_plot_only_full_path_and_loop_accumulation():
    script = _code("""
        //@version=6
        indicator("Loop Sum", overlay=false)
        dbl(int x) => x * 2
        int acc = 0
        for i = 1 to 3
            acc := acc + dbl(i)
        plot(acc, title="Sum", color=color.green)
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    assert pf.prepare_full(script)[0]["drawing_kinds"] == []
    out = pf.evaluate_full(script, _bars(4))
    assert out["series"] == {"Sum": [12.0, 12.0, 12.0, 12.0]}
    assert out["drawings"]["labels"] == [] and out["drawings"]["bgcolor"] == [None] * 4
    assert out["meta"]["plots"] == [{"title": "Sum", "color": "#27C98C"}]


# ===========================================================================
# 5. 输入 / 颜色 / 时间周期 / mintick
# ===========================================================================
def test_inputs_metadata_and_override_clamping():
    script = _code("""
        //@version=6
        indicator("Inputs Full", overlay=false)
        s = input.string("A", "Mode", options = ["A", "B"])
        c = input.color(#11223344, "Tint")
        n = input.int(2, "N", minval = 1, maxval = 3)
        f = input.float(1.5, "F", minval = 0.0, maxval = 2.0)
        b = input.bool(true, "Flag")
        v = (s == "A" ? 10 : 20) + n + (b ? 100 : 0)
        plot(v, title="V")
        bgcolor(barstate.islast ? c : na)
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    meta_inputs = pf.prepare_full(script)[0]["inputs"]
    assert [i["title"] for i in meta_inputs] == ["Mode", "Tint", "N", "F", "Flag"]
    assert [i["type"] for i in meta_inputs] == ["string", "color", "int", "float", "bool"]
    assert meta_inputs[0]["default"] == "A" and meta_inputs[0]["options"] == ["A", "B"]
    assert meta_inputs[1]["default"] == "#11223344"
    assert meta_inputs[2]["min"] == 1 and meta_inputs[2]["max"] == 3
    assert meta_inputs[3]["default"] == 1.5 and meta_inputs[3]["min"] == 0.0 and meta_inputs[3]["max"] == 2.0
    bars = _bars(3)
    out = pf.evaluate_full(script, bars)
    assert out["series"]["V"] == [112.0, 112.0, 112.0]
    assert out["drawings"]["bgcolor"] == [None, None, "#11223344"]
    # 正常覆盖：B→20, n=5 clamp→3, flag=false → 23；color 覆盖
    out2 = pf.evaluate_full(script, bars, ["B", "#AABBCC", 5, 0.25, False])
    assert out2["series"]["V"] == [23.0, 23.0, 23.0]
    assert out2["drawings"]["bgcolor"][-1] == "#AABBCC"
    # 非法覆盖：字符串不在 options → 默认 "A"；颜色非法 → 默认；n=99 clamp→3；f=-1 clamp→0；bool 非 bool → 默认 true
    out3 = pf.evaluate_full(script, bars, ["Z", "not-a-color", 99, -1.0, "x"])
    assert out3["series"]["V"] == [113.0, 113.0, 113.0]
    assert out3["drawings"]["bgcolor"][-1] == "#11223344"


def test_color_hex_alpha_and_color_functions():
    script = _code("""
        //@version=6
        indicator("Colors", overlay=false)
        color a = color.new(#089981, 0)
        color b = color.new(#089981, 100)
        color c = color(#089981)
        color d = color(na)
        color e = #abc
        bool ok = a == #089981 and na(b) and c == #089981 and na(d) and e == #AABBCC
        bgcolor(barstate.islast ? (ok ? color.new(#089981, 92) : na) : #FF000000)
        plot(close, title="C")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _bars(3))
    bg = out["drawings"]["bgcolor"]
    assert bg == [None, None, "#08998114"]   # 92% 透明度 → alpha=round(20.4)=20=0x14
    assert out["series"]["C"] == [b["close"] for b in _bars(3)]


def test_input_source_and_float_reference():
    script = _code("""
        //@version=6
        indicator("Source", overlay=false)
        src = input.source(close, "Src")
        n = input.int(2, "N", minval = 1, maxval = 5)
        plot(ta.sma(src, n), title="SMA")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    inp = pf.prepare_full(script)[0]["inputs"]
    assert inp[0]["type"] == "source" and inp[0]["default"] == "close"
    assert inp[1]["type"] == "int" and inp[1]["default"] == 2
    bars = _bars(6)
    closes = [b["close"] for b in bars]
    out = pf.evaluate_full(script, bars)
    exp = [None] + [(closes[i - 1] + closes[i]) / 2.0 for i in range(1, 6)]
    assert out["series"]["SMA"] == pytest.approx(exp)
    out2 = pf.evaluate_full(script, bars, ["hl2", 3])
    hl2 = [(b["high"] + b["low"]) / 2.0 for b in bars]
    exp2 = [None, None] + [sum(hl2[i - 2:i + 1]) / 3.0 for i in range(2, 6)]
    assert out2["series"]["SMA"] == pytest.approx(exp2)


def _tf_bars():
    # 2025-01-01 23:30 UTC 起，5 分钟一根，共 20 根 → 第 6 根跨日（00:00）
    rows = []
    base = 1735774200000
    for i in range(20):
        c = 100.0 + (i % 5) * 0.05
        rows.append({"time": base + i * 300_000, "open": c - 0.02, "high": c + 0.1,
                     "low": c - 0.1, "close": c, "volume": 10.0})
    return rows


def test_timeframe_barstate_syminfo_and_mintick_format():
    script = _code("""
        //@version=6
        indicator("Timeframe", overlay=false)
        int secs = timeframe.in_seconds()
        int wsec = timeframe.in_seconds("W")
        int hsec = timeframe.in_seconds("H")
        bool day = timeframe.change("D")
        bool intra = timeframe.isintraday and barstate.isintraday
        bool last = barstate.islast
        float tick = syminfo.mintick
        plot(secs, title="Secs")
        plot(wsec, title="WSec")
        plot(day ? 1 : 0, title="Day")
        plot(intra ? 1 : 0, title="Intra")
        plot(last ? 1 : 0, title="Last")
        plot(tick, title="Tick")
        if barstate.islast
            label.new(0, close, str.tostring(close, format.mintick) + "|" + str.tostring(hsec))
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    bars = _tf_bars()
    out = pf.evaluate_full(script, bars)
    assert out["series"]["Secs"] == [300.0] * 20
    assert out["series"]["WSec"] == [604800.0] * 20
    exp_day = [1.0] + [0.0] * 5 + [1.0] + [0.0] * 13
    assert out["series"]["Day"] == exp_day
    assert out["series"]["Intra"] == [1.0] * 20
    assert out["series"]["Last"] == [0.0] * 19 + [1.0]
    # 数据以 0.05 为最小价位差 → mintick=0.05；最后一根 close=100.20 → 两位小数文本
    assert out["series"]["Tick"] == [0.05] * 20
    assert len(out["drawings"]["labels"]) == 1
    assert out["drawings"]["labels"][0]["text"] == "100.20|3600"
    assert out["meta"]["mintick"] == 0.05 and out["meta"]["mintick_decimals"] == 2


# ===========================================================================
# 6. 删除 / 修改器 / 表格更新
# ===========================================================================
def test_delete_removal_and_dynamic_recreate():
    script = _code("""
        //@version=6
        indicator("Deletion", overlay=true)
        var label first = na
        var array<box> zones = array.new<box>()
        var array<label> dyn = array.new<label>()
        if bar_index == 0
            first := label.new(0, 1.0, "persist")
            zones.push(box.new(0, 10.0, 5, 5.0, bgcolor = color.red, text = "old"))
        if bar_index == 2
            first.delete()
            box old = zones.remove(0)
            old.delete()
        if bar_index == 3
            zones.unshift(box.new(3, 20.0, 9, 15.0, text = "kept"))
        if bar_index >= 2
            for lb in dyn
                lb.delete()
            dyn.clear()
            dyn.push(label.new(bar_index, high, "dyn" + str.tostring(bar_index)))
        if barstate.islast
            label.new(bar_index, 2.0, "new")
        plot(close, title="C")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _bars(10))
    labels = out["drawings"]["labels"]
    # 跨 bar 重建：只保留最后一根创建的 dyn9；旧 persist 已在 bar2 删除；最终 "new" 后创建
    assert [x["text"] for x in labels] == ["dyn9", "new"]
    assert [x["x"] for x in labels] == [9, 9]
    assert [x["y"] for x in labels] == [pytest.approx(101.3), 2.0]   # bar9 high = max(open,close)+0.4
    boxes = out["drawings"]["boxes"]
    assert [b["text"] for b in boxes] == ["kept"]
    assert boxes[0]["x1"] == 3 and boxes[0]["y1"] == 20.0 and boxes[0]["x2"] == 9 and boxes[0]["y2"] == 15.0
    assert out["meta"]["drawing_counts"]["labels"] == 2 and out["meta"]["drawing_counts"]["boxes"] == 1


def test_box_label_line_setters_and_getters():
    script = _code("""
        //@version=6
        indicator("Setters", overlay=true)
        var box b = na
        if bar_index == 0
            b := box.new(0, 20.0, 1, 10.0, bgcolor = color.red)
            b.set_right(5)
            b.set_top(25.0)
            b.set_bottom(8.0)
            b.set_text("X")
            b.set_bgcolor(#123456)
            b.set_border_color(#654321)
        if barstate.islast
            float bot = b.get_bottom()
            float top = b.get_top()
            label.new(0, bot, str.tostring(bot))
            label.new(1, top, str.tostring(top))
            label.new(2, b.get_left(), str.tostring(b.get_left()))
            label.new(3, b.get_right(), str.tostring(b.get_right()))
            b.set_left(-1)
            b.set_right(bar_index)
        plot(close, title="C")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _bars(10))
    labels = out["drawings"]["labels"]
    assert [x["text"] for x in labels] == ["8", "25", "0", "5"]
    assert [x["x"] for x in labels] == [0, 1, 2, 3]
    bx = out["drawings"]["boxes"][0]
    assert bx["x1"] == -1 and bx["x2"] == 9
    assert bx["y1"] == 25.0 and bx["y2"] == 8.0
    assert bx["bgcolor"] == "#123456" and bx["border_color"] == "#654321"
    assert bx["text"] == "X"


def test_table_cell_update_merge_and_border_defaults():
    script = _code("""
        //@version=6
        indicator("TableUpd", overlay=false)
        var table t = table.new(position.bottom_left, 2, 2, bgcolor = #00000080)
        if barstate.islast
            table.cell(t, 0, 0, "old", text_color = color.white, bgcolor = color.red)
            table.cell(t, 0, 0, "new", text_color = color.yellow)
            table.cell(t, 1, 1, "x")
            table.merge_cells(t, 0, 0, 1, 0)
        plot(close, title="C")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs
    out = pf.evaluate_full(script, _bars(4))
    tb = out["drawings"]["tables"][0]
    assert tb["position"] == "bottom_left" and tb["bgcolor"] == "#00000080"
    assert tb["border_width"] == 1.0 and tb["frame_width"] == 1.0
    assert tb["border_color"] is None and tb["frame_color"] is None
    assert len(tb["cells"]) == 2
    c00 = [c for c in tb["cells"] if (c["column"], c["row"]) == (0, 0)][0]
    assert c00["text"] == "new" and c00["text_color"] == "#E5B94E"
    assert c00["bgcolor"] == "#F06468"      # 更新时保留未重设的 bgcolor
    assert c00["text_size"] == "normal" and c00["text_halign"] == "center"
    c11 = [c for c in tb["cells"] if (c["column"], c["row"]) == (1, 1)][0]
    assert c11["text"] == "x" and c11["text_color"] is None
    assert tb["merges"] == [{"start_col": 0, "start_row": 0, "end_col": 1, "end_row": 0}]


# ===========================================================================
# 7. 校验错误 / 安全 / 名称规则 / normalize
# ===========================================================================
def test_validation_errors_are_chinese_with_lines():
    def bad(code, *keywords):
        ok, errs = pf.validate_full(code)
        assert ok is False and errs, code
        blob = " ".join(errs)
        for kw in keywords:
            assert kw in blob, (kw, errs[:4])
        return errs

    bad('//@version=5\nindicator("x")\nplot(close)', "v6")
    bad('indicator("x")\nimport os\nplot(close)', "不支持", "行")
    bad('indicator("x")\nexport type P\n    int a = 1\nplot(close)', "不支持", "行")
    bad('indicator("x")\nlibrary("x")\nplot(close)', "不支持")
    bad('indicator("x")\nstrategy("x")\nplot(close)', "不支持")
    bad('indicator("x")\nmethod f(int x) => x\nplot(close)', "不支持")
    # V5.5：request.security 已支持离线本地行情；缺数据在评估期明确报错。
    ok_request, errs_request = pf.validate_full('indicator("x")\nplot(request.security(syminfo.tickerid, "D", close))')
    assert ok_request is True and errs_request == [], errs_request
    bad('indicator("x")\nplot(eval(close))', "不支持")
    bad('indicator("x")\nplot(close.__class__)', "不支持")
    bad('indicator("x")\nplot(unknownVar)', "未定义")
    bad('indicator("x")\nfoo(close)\nplot(close)', "不支持的函数")
    bad('indicator("x")\nx := 1\nplot(close)', "未定义")
    bad('indicator("x")\nplot(close, title="dup")\nplot(close, title="dup")', "重复")
    bad('indicator("x")\n' + "\n".join('plot(close + %d, title="p%d")' % (i, i) for i in range(7)), "最多")
    bad('indicator("x")\nplot(close', "行")
    bad('indicator("x")\nlen = input.int(1.5, "len")\nplot(close)', "整数")
    bad('indicator("x")\nlen = input.int(10, "len", minval = 20, maxval = 5)\nplot(close)', "minval")
    bad('indicator("x")\nlen = input.string("A", "s", options = ["A", "B"], defval = "Z")\nplot(close)', "options")
    bad('indicator("x")\ntype P\n    int a = 1\nP p = P.new()\np.b := 2\nplot(close)', "没有字段")
    bad('indicator("x")\nvar array<box> a = array.new<box>()\na.nope()\nplot(close)', "没有方法")
    bad('indicator("x")\nf(int a) => a + 1\nplot(f())\n', "缺少参数")
    bad('indicator("x")\nf(int a) => a + 1\nplot(f(1, 2))\n', "参数过多")
    bad('indicator("x")\nif true\n    x = 1\nplot(x)', "未定义")
    bad('indicator("x")\nbreak\nplot(close)', "循环")
    bad('indicator("x")\nPivot p = P.new()\nplot(close)', "未知类型")
    bad('indicator("x")\nplot(close)\ntype P\n    int a = 1\n    int a = 2\n', "字段重复")
    # 纯声明无输出 → 完整路径要求 plot 或绘图
    bad('indicator("x")\nx = 1', "至少需要")
    bad('indicator("x")\nvar int x = 0\nx := x + 1', "至少需要")
    # 空/垃圾
    assert pf.validate_full("")[0] is False
    assert pf.validate_full(None)[0] is False  # type: ignore[arg-type]
    assert pf.validate_full(123)[0] is False  # type: ignore[arg-type]
    errs = bad('indicator("x")\nplot(close)\nplot(nope)', "第 3 行", "未定义")
    assert all(isinstance(e, str) for e in errs)


def test_validate_name_rules_and_normalize_full_preserves_spec():
    script = _code("""
        //@version=6
        indicator("Full Name", overlay=false)
        int a = 1
        for i = 0 to 2
            a := a + i
        plot(a, title="Out", color=color.orange)
    """)
    assert pf.validate_full(script) == (True, [])
    no_title = _code("""
        //@version=6
        int a = 1
        for i = 0 to 2
            a := a + i
        plot(a, title="Out")
    """)
    assert pf.validate_full({"pine_code": no_title})[0] is False
    ok, errs = pf.validate_full({"pine_code": no_title})
    assert any("name" in e or "名称" in e for e in errs)
    assert pf.validate_full({"name": "x" * (pf.PINE_MAX_NAME_LEN + 1), "pine_code": script})[0] is False
    assert pf.validate_full({"name": "Full Name", "pine_code": script}) == (True, [])
    assert pf.validate_full({"pine_code": script, "name": "来自 spec"}) == (True, [])

    spec = {"pine_code": script, "id": "my_full", "description": " desc ", "enabled": False,
            "source": " community ", "created_at_ms": 123456789, "community_id": "cid1",
            "kind": "oscillator", "name": "Custom Name"}
    norm = pf.normalize_full(spec)
    assert norm["id"] == "my_full" and norm["name"] == "Custom Name"
    assert norm["description"] == "desc" and norm["enabled"] is False
    assert norm["source"] == "community" and norm["created_at_ms"] == 123456789
    assert norm["community_id"] == "cid1"
    assert norm["kind"] == "oscillator" and norm["engine"] == "pine"
    assert norm["formulas"] == [{"name": "Out", "expr": "pine", "color": "#F0B969"}]
    assert norm["has_drawings"] is False and norm["drawing_kinds"] == []
    assert pf.normalize_full(norm) == norm  # 幂等

    # name 回退 indicator 标题；缺名称报错
    n2 = pf.normalize_full({"pine_code": script})
    assert n2["name"] == "Full Name" and n2["kind"] == "oscillator"
    with pytest.raises(ValueError):
        pf.normalize_full({"pine_code": 'indicator("x")\nplot(close'})
    with pytest.raises(ValueError):
        pf.normalize_full({"pine_code": script, "kind": "badkind"})
    with pytest.raises(ValueError):
        pf.normalize_full({"pine_code": script, "id": "BAD ID"})
    with pytest.raises(ValueError):
        pf.normalize_full({"pine_code": 'int a = 1', "name": "NoOutput"})


def test_normalize_full_preserves_input_name_title_overrides():
    script = _code("""
        //@version=6
        indicator("Input Preserve", overlay=false)
        n = input.int(5, "Old Title", minval=1, maxval=50)
        for i = 0 to n
            n := n
        plot(n, title="N")
    """)
    norm = pf.normalize_full({"name": "IP", "pine_code": script,
                              "inputs": [{"name": "length", "title": "新标题", "type": "int", "default": 7}]})
    assert norm["inputs"][0]["name"] == "length" and norm["inputs"][0]["title"] == "新标题"
    assert norm["inputs"][0]["default"] == 7 and norm["inputs"][0]["min"] == 1
    # 数量不匹配时不采用
    norm_bad = pf.normalize_full({"name": "IP", "pine_code": script,
                                  "inputs": [{"name": "a", "title": "A", "type": "int", "default": 1},
                                             {"name": "b", "title": "B", "type": "int", "default": 2}]})
    assert [i["title"] for i in norm_bad["inputs"]] == ["Old Title"]


def test_evaluate_full_never_raises_on_bad_inputs():
    script = 'indicator("x")\nfor i = 0 to 1\n    x = i\nplot(close)'
    garbage = [None, 123, "", "   ", "not pine at all", "indicator(", "(" * 5000,
               "a" * 30000, {"pine_code": 123}, {"pine_code": "//@version=6\nplot(close)"},
               {"name": "x", "pine_code": script}]
    for g in garbage:
        try:
            assert pf.validate_full(g)[0] in (True, False)
            assert isinstance(pf.evaluate_full(g, _bars(5)), dict)
        except Exception as exc:  # pragma: no cover
            pytest.fail("不应抛异常: %r -> %r" % (g, exc))
    assert pf.evaluate_full("garbage", _bars(5)) == {}
    assert pf.evaluate_full(script, None) == {}
    assert pf.evaluate_full(script, []) == {}
    assert pf.evaluate_full(script, {"close": []}) == {}
    assert pf.evaluate_full(script, "not bars") == {}
    # 合法但运行期错误（数组越界）→ 安全返回 {}，不抛异常
    runtime_bad = _code("""
        //@version=6
        indicator("Bad Runtime", overlay=false)
        var array<int> a = array.new<int>()
        int x = a.get(0)
        for i = 0 to 1
            x := x + i
        plot(x, title="X")
    """)
    assert pf.validate_full(runtime_bad)[0] is True
    assert pf.evaluate_full(runtime_bad, _bars(3)) == {}
    # 递归函数：校验通过但运行时受调用深度保护，安全返回 {}（不无限递归/不崩）
    rec = _code("""
        //@version=6
        indicator("Rec", overlay=false)
        f(int x) => f(x + 1)
        plot(f(0), title="R")
    """)
    assert pf.validate_full(rec)[0] is True
    assert pf.evaluate_full(rec, _bars(2)) == {}
    # 不支持的语法/超限：安全返回
    assert pf.evaluate_full('indicator("x")\nplot(close)\nplot(close)\nplot(close)\nplot(close)\nplot(close)\nplot(close)\nplot(close)', _bars(3)) == {}


def test_bars_cap_and_limit_constants():
    assert pe.PINE_MAX_BARS == pf.PINE_MAX_BARS == 20000
    assert pe.PINE_MAX_PLOTS == pf.PINE_MAX_PLOTS == 6
    assert pe.PINE_TIME_BUDGET_SEC == pf.PINE_TIME_BUDGET_SEC == 15.0
    # 超过 20000 bars 上限：evaluate_full 安全返回 {}（不构造 2 万+ 绘图）
    assert pf.evaluate_full(FULL_DEMO, _bars(pf.PINE_MAX_BARS + 1)) == {}


def test_while_guard_terminates_instead_of_hanging():
    script = _code("""
        //@version=6
        indicator("Loop Guard", overlay=false)
        int i = 0
        while true
            i := i + 1
        plot(i, title="i")
    """)
    ok, errs = pf.validate_full(script)
    assert ok is True, errs       # while 受支持
    t0 = time.perf_counter()
    out = pf.evaluate_full(script, _bars(1))
    elapsed = time.perf_counter() - t0
    assert out == {}              # 迭代/时间守卫触发 → 安全失败，不挂死
    assert elapsed < 12.0


# ===========================================================================
# 8. 与旧 pine_engine 的分派/绘图集成
# ===========================================================================
def test_pine_engine_dispatch_and_artifacts_for_full_script():
    script = _code("""
        //@version=6
        indicator("Loop Plot", overlay=false)
        int acc = 0
        for i = 1 to 4
            acc := acc + i
        plot(acc, title="LoopSum", color=color.green)
    """)
    assert pe.is_extended_pine(script) is True
    assert pe.validate_pine(script) == (True, [])
    assert pe.pine_plot_names(script) == ["LoopSum"]
    spec = pe.normalize_pine_indicator({"name": "Loop Plot", "pine_code": script})
    assert spec["formulas"] == [{"name": "LoopSum", "expr": "pine", "color": "#27C98C"}]
    assert spec["kind"] == "oscillator"   # indicator(overlay=false) → oscillator
    assert spec["has_drawings"] is False and spec["drawing_kinds"] == []
    series = pe.evaluate_pine_indicator(spec, _bars(3))
    assert series == {"LoopSum": [10.0, 10.0, 10.0]}
    arts = pe.evaluate_pine_artifacts(spec, _bars(3))
    assert arts["series"] == {"LoopSum": [10.0, 10.0, 10.0]}
    assert arts["drawings"]["bgcolor"] == [None] * 3
    assert arts["meta"]["bars"] == 3
    # 旧子集脚本仍走旧路径（SUPERTREND 不被判为扩展）
    if _OLD_SUPERTREND is not None:
        assert pe.is_extended_pine(_OLD_SUPERTREND) is False
        assert pe.validate_pine(_OLD_SUPERTREND) == (True, [])
        old_out = pe.evaluate_pine_indicator({"pine_code": _OLD_SUPERTREND}, _bars(40))
        assert list(old_out.keys()) == ["SuperTrend"] and len(old_out["SuperTrend"]) == 40


# ===========================================================================
# 9. 真实 SMC 脚本（若存在）
# ===========================================================================
_SMC = _smc_code()
smc_required = pytest.mark.skipif(_SMC is None, reason="未提供 SMC 验证文件（E:\\zhibiao\\SMC_Terminology_marks.pine）")


@smc_required
def test_smc_prepare_validate_normalize():
    code = _SMC
    assert len(code) > 31000 and len(code.splitlines()) >= 570
    assert pf.is_extended_script(code) is True
    t0 = time.perf_counter()
    prepared, errs = pf.prepare_full(code)
    assert errs == [] and prepared is not None, errs[:5]
    assert time.perf_counter() - t0 < 15.0
    assert prepared["indicator"]["title"] == "SMC Marks"
    assert prepared["indicator"]["shorttitle"] == "SMC Marks"
    assert prepared["indicator"]["overlay"] is True
    assert prepared["indicator"].get("max_labels_count") == 500
    assert prepared["plots"] == []
    assert len(prepared["inputs"]) == 53
    assert len(prepared["plotshapes"]) == 2
    assert prepared["drawing_kinds"] == ["labels", "boxes", "lines", "tables", "bgcolor", "plotshapes"]
    assert prepared["has_drawings"] is True

    ok, verrs = pf.validate_full(code)
    assert ok is True and verrs == []
    spec = {"name": "SMC Marks", "engine": "pine", "kind": "overlay", "pine_code": code}
    assert pf.validate_full(spec) == (True, [])
    # spec 不带 name 但 indicator 有标题 → 标题可回退为名称（旧 validate 约定）
    assert pf.validate_full({"pine_code": code}) == (True, [])
    norm = pf.normalize_full(spec)
    assert norm["formulas"] == [] and norm["engine"] == "pine" and norm["kind"] == "overlay"
    assert norm["name"] == "SMC Marks" and norm["has_drawings"] is True
    assert norm["drawing_kinds"] == ["labels", "boxes", "lines", "tables", "bgcolor", "plotshapes"]
    assert len(norm["inputs"]) == 53
    types = [i["type"] for i in norm["inputs"]]
    assert types.count("color") == 22 and types.count("string") == 6
    assert set(types) == {"int", "float", "bool", "string", "color"}
    assert sum(1 for t in types if t == "int") > 0 and sum(1 for t in types if t == "bool") > 0
    _first = norm["inputs"][0]
    assert _first["name"] == "input1" and _first["title"] == "Market Structure Period"
    assert _first["type"] == "int" and _first["default"] == 10 and _first["min"] == 2
    # v5.2 设置窗口：保留 group / tooltip 元数据（用于按 Pine group 分组 + 提示）
    assert _first["group"] == "Market Structure (Swing)" and "Bars on each side" in _first["tooltip"]
    mode = [i for i in norm["inputs"] if i["title"] == "Break Confirmation"][0]
    assert mode["default"] == "Close" and mode["options"] == ["Close", "Wick"]
    assert pf.normalize_full(norm) == norm


@smc_required
def test_smc_evaluate_default_420_and_600_bars():
    code = _SMC
    for n in (420, 600):
        bars = _smc_bars(n)
        t0 = time.perf_counter()
        out = pf.evaluate_full({"name": "SMC Marks", "pine_code": code}, bars)
        elapsed = time.perf_counter() - t0
        assert elapsed < 15.0, "SMC %d bars 耗时 %.2fs 超过 15s 预算" % (n, elapsed)
        assert isinstance(out, dict) and out, "SMC evaluate 返回空"
        assert out["meta"]["bars"] == n
        assert out["series"] == {}
        d = out["drawings"]
        assert len(d["bgcolor"]) == n and all(c is None for c in d["bgcolor"])  # showTrendBg 默认 false
        assert len(d["plotshapes"]) == 2
        assert [ps["title"] for ps in d["plotshapes"]] == ["Fractal High", "Fractal Low"]
        assert all(len(ps["series"]) == n for ps in d["plotshapes"])
        assert d["plotshapes"][0]["style"] == "triangledown" and d["plotshapes"][0]["location"] == "abovebar"
        assert d["plotshapes"][1]["style"] == "triangleup" and d["plotshapes"][1]["location"] == "belowbar"
        assert d["plotshapes"][0]["color"] == "#F23645" and d["plotshapes"][1]["color"] == "#089981"
        assert d["plotshapes"][0]["offset"] == -2 and d["plotshapes"][0]["size"] == "tiny"
        assert all(not any(ps["series"]) for ps in d["plotshapes"])  # showFractals 默认 false
        labels, boxes, lines, tables = d["labels"], d["boxes"], d["lines"], d["tables"]
        assert len(labels) > 0 and len(lines) > 0 and len(boxes) > 0 and len(tables) >= 1
        # 默认：showRange/showPD/showTable/showSwingLbl/showBreaks 为 true → 区间/PD 4 个 box + 看板 1 个 table
        assert len(boxes) >= 4 and len(tables) == 1
        counts = out["meta"]["drawing_counts"]
        assert counts == {"labels": len(labels), "boxes": len(boxes), "lines": len(lines),
                          "tables": len(tables), "bgcolor": 0, "plotshapes": 2}
        # 颜色格式 & 结构字段
        assert all(isinstance(x["x"], int) and isinstance(x["y"], float) for x in labels)
        assert all(re.match(r"^#[0-9A-F]{6}([0-9A-F]{2})?$", x["textcolor"]) for x in labels if x["textcolor"])
        assert all(x["style"].startswith("label_") for x in labels)
        assert {x["style"] for x in labels} >= {"label_up", "label_down", "label_left"}
        assert all(x["tooltip"] for x in labels if x["text"] in ("HH", "HL", "LH", "LL", "BMS", "CHoCH"))
        assert any(x["size"] == "small" for x in labels)
        # 区间/PD 颜色（8 位 hex 保留 alpha）与 4 个无文字 zone
        box_colors = {b["bgcolor"] for b in boxes}
        assert {"#787B861A", "#F2364533", "#787B8633", "#08998133"}.issubset(box_colors)
        assert sum(1 for b in boxes if not b["text"]) >= 4
        assert all(b["border_color"] is None for b in boxes)  # SMC 的 border_color = color(na)
        assert all(isinstance(b["x1"], int) and isinstance(b["x2"], int) for b in boxes)
        assert all(isinstance(b["y1"], float) and isinstance(b["y2"], float) for b in boxes)
        # 颜色 alpha：bullCol 默认 #089981；rangeCol 8 位 hex 原样保留
        assert all(re.match(r"^#[0-9A-F]{6,8}$", c) for c in box_colors)
        # lines：solid（结构突破）/ dashed / dotted 都出现
        assert {ln["style"] for ln in lines} >= {"solid", "dashed", "dotted"}
        assert all(isinstance(ln["width"], float) and ln["width"] > 0 for ln in lines)
        # 看板：top_right 2x4，8 个 cell（trend + Upper/Lower/Mid），str.tostring(format.mintick) 文本
        tb = tables[0]
        assert tb["position"] == "top_right" and tb["columns"] == 2 and tb["rows"] == 4
        assert tb["bgcolor"] == "#131722" and tb["border_color"] == "#363A45"
        assert tb["border_width"] == 1.0 and tb["frame_color"] == "#363A45" and tb["frame_width"] == 1.0
        assert tb["merges"] == [] and len(tb["cells"]) == 8
        cmap = {(c["column"], c["row"]): c for c in tb["cells"]}
        assert cmap[(0, 0)]["text"] == "Trend"
        assert cmap[(1, 0)]["text"] in ("Positive", "Negative", "Neutral")
        assert cmap[(1, 0)]["text_color"] == "#FFFFFF" and cmap[(1, 0)]["bgcolor"] in ("#089981", "#F23645", "#787B86")
        assert cmap[(0, 1)]["text"] == "Upper Range:" and cmap[(0, 1)]["text_halign"] == "right"
        assert cmap[(0, 2)]["text"] == "Lower Range:" and cmap[(0, 3)]["text"] == "Mid:"
        for row in (1, 2, 3):
            txt = cmap[(1, row)]["text"]
            assert re.match(r"^\d+\.\d{2}$", txt), txt   # 合成数据最小价位差 0.01 → 2 位小数
        # 无已删除对象残留在表/盒中：区间 zone 的右端 = bar_index + rangeExt = n-1+20
        zones = [b for b in boxes if not b["text"]]
        assert all(b["x2"] == n - 1 + 20 for b in zones)


@smc_required
def test_smc_all_visuals_enabled_override():
    code = _SMC
    prepared, _ = pf.prepare_full(code)
    idx = {it["title"]: i for i, it in enumerate(prepared["inputs"])}
    ov = [None] * len(prepared["inputs"])
    for title in ("Show MBOS / iCHoCH", "Confirmed Swing Trend Background", "Show Order Blocks",
                  "Show Fair Value Gaps", "Show Equal Highs / Lows", "Show HOD / LOD",
                  "Show HOW / LOW", "Show Fractals", "Show SMC Glossary"):
        ov[idx[title]] = True
    assert sum(1 for x in ov if x) == 9
    bars = _smc_bars(420)
    out = pf.evaluate_full({"name": "SMC Marks", "pine_code": code}, bars, ov)
    assert out and out["meta"]["bars"] == 420
    d = out["drawings"]
    labels = d["labels"]
    boxes = d["boxes"]
    lines = d["lines"]
    tables = d["tables"]
    assert len(tables) == 2
    dash, gloss = tables[0], tables[1]
    assert dash["position"] == "top_right" and gloss["position"] == "bottom_left"
    assert gloss["columns"] == 4 and gloss["rows"] == 23
    assert gloss["bgcolor"] == "#131722E6"
    assert gloss["merges"] == [{"start_col": 0, "start_row": 0, "end_col": 3, "end_row": 0}]
    assert len(gloss["cells"]) == 1 + 44 * 2     # 标题 cell + 44 条术语 × 2 列
    assert gloss["cells"][0]["text"] == "SMC Glossary" and gloss["cells"][0]["bgcolor"] == "#2A2E39"
    assert any(c["text"] == "HH" for c in gloss["cells"] if c["column"] == 0)
    assert any(c["text"] == "Hedge Funds" for c in gloss["cells"] if c["column"] == 3)
    # 背景色：showTrendBg=true → 非空逐 bar 颜色（bullCol 92% 透明）
    bg = d["bgcolor"]
    assert len(bg) == 420 and sum(1 for c in bg if c) > 100
    assert set(c for c in bg if c) & {"#08998114", "#F2364514"}
    # 结构 / 均衡 / 日周 / OB / FVG / EQ 标签
    texts = [x["text"] for x in labels]
    # 合成数据整体上行：出现 HH/HL/BMS/MBOS/EQH/EQL 等；LH/LL/CHoCH 需反向趋势数据，不作硬性断言
    for kw in ("HH", "HL", "BMS", "MBOS", "EQH", "EQL",
               "Premium", "Equilibrium", "Discount", "HOD", "LOD", "HOW", "LOW",
               "Upper Range", "Lower Range"):
        assert kw in texts, kw
    box_texts = [b["text"] for b in boxes]
    assert "Demand OB" in box_texts or "Supply OB" in box_texts
    assert "FVG" in box_texts
    # OB/FVG 在数组中被移除且 delete 的旧对象不出现：数量不超过 cap
    assert box_texts.count("FVG") <= 10          # fvgCount=5（每边）
    assert len([t for t in box_texts if t.endswith("OB")]) <= 6   # obCount=3（每边）
    assert {ln["style"] for ln in lines} >= {"solid", "dashed", "dotted"}
    assert any("MBOS" in x["text"] for x in labels)
    # fractals：plotshape 系列在最后一根才 true
    for ps in d["plotshapes"]:
        assert sum(1 for v in ps["series"] if v) > 0
        assert not ps["series"][-1]  # 最后两根无 fractal 确认
    assert out["meta"]["drawing_counts"]["tables"] == 2


@smc_required
def test_smc_engine_integration_through_pine_engine():
    code = _SMC
    assert pe.is_extended_pine(code) is True
    ok, errs = pe.validate_pine(code)
    assert ok is True and errs == []
    spec = {"name": "SMC Marks", "engine": "pine", "kind": "overlay", "pine_code": code}
    ok, errs = pe.validate_pine(spec)
    assert ok is True and errs == []
    norm = pe.normalize_pine_indicator(spec)
    assert norm["engine"] == "pine" and norm["name"] == "SMC Marks" and norm["formulas"] == []
    assert norm["has_drawings"] is True
    assert "labels" in norm["drawing_kinds"] and "tables" in norm["drawing_kinds"]
    arts = pe.evaluate_pine_artifacts(norm, _smc_bars(120))
    assert isinstance(arts, dict) and isinstance(arts.get("drawings"), dict)
    dw = arts["drawings"]
    assert len(dw["labels"]) > 0 and len(dw["lines"]) > 0 and len(dw["boxes"]) > 0
    assert len(dw["tables"]) == 1 and len(dw["plotshapes"]) == 2
    assert len(dw["bgcolor"]) == 120
    # 绘图脚本经旧 API evaluate_pine_indicator 只返回 plot 序列（空）
    assert pe.evaluate_pine_indicator(norm, _smc_bars(60)) == {}
    assert pe.pine_plot_names(code) == []
