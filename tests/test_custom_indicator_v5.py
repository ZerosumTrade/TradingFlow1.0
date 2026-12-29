"""v5.0 自定义指标扩展测试：Pine spec / JSON formula / hl2-hlc3-ohlc4 / community() 因子调用。"""
from __future__ import annotations

import copy
import json
import math
import re

import pytest

from tradingflow.factors.engine import FactorEngine
from tradingflow.indicators import community, custom_formula as cf, pine_engine as pe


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
PINE = community.get_community_indicator("supertrend_atr")["pine_code"]


def _formula_spec():
    return {"name": "双线", "kind": "overlay", "description": "x", "formulas": [{"name": "MA5", "expr": "ma(close, 5)"}, {"name": "MA20", "expr": "ma(close, 20)"}]}


# ===========================================================================
# 1. Pine 自定义指标 spec：validate / normalize / evaluate
# ===========================================================================
def test_pine_spec_validate_normalize_and_evaluate_matches_engine():
    raw = {"name": "SuperTrend ATR", "description": "我的 SuperTrend", "kind": "overlay", "engine": "pine", "pine_code": PINE, "source": "user", "enabled": True}
    assert cf.is_pine_indicator(raw) is True
    ok, errs = cf.validate_custom_indicator(raw)
    assert ok is True and errs == []
    norm = cf.normalize_custom_indicator(raw)
    assert norm["engine"] == "pine" and norm["pine_code"].strip() == PINE.strip()
    assert norm["name"] == "SuperTrend ATR" and norm["kind"] == "overlay" and norm["description"] == "我的 SuperTrend"
    assert norm["source"] == "user" and norm["enabled"] is True and isinstance(norm["created_at_ms"], int)
    assert norm["formulas"] == [{"name": "SuperTrend", "expr": "pine", "color": "#27C98C"}]
    assert [i["title"] for i in norm["inputs"]] == ["ATR 周期", "ATR 倍数"]
    assert re.match(r"^[a-z][a-z0-9_]{2,31}$", norm["id"])
    # 幂等
    assert cf.validate_custom_indicator(norm) == (True, [])
    assert cf.normalize_custom_indicator(norm) == norm
    out = cf.evaluate_custom_indicator(raw, BARS)
    assert list(out.keys()) == ["SuperTrend"] and out["SuperTrend"] == pe.evaluate_pine_indicator(raw, BARS)["SuperTrend"]
    assert out["SuperTrend"][:9] == [None] * 9 and out["SuperTrend"][9] is not None
    # 规范化 spec 同值；直接传 pine_code（无 name）→ 由 indicator 标题取名、overlay 推断 kind
    assert cf.evaluate_custom_indicator(norm, BARS) == out
    inferred = cf.normalize_custom_indicator({"pine_code": PINE})
    assert inferred["name"] == "SuperTrend ATR" and inferred["kind"] == "overlay" and inferred["engine"] == "pine"
    # 仅含 pine_code、无 engine → 仍走 Pine 分支
    assert cf.is_pine_indicator({"pine_code": PINE}) is True
    assert cf.evaluate_custom_indicator({"pine_code": PINE}, BARS)["SuperTrend"] == out["SuperTrend"]
    # oscillator overlay=false
    osc_code = PINE.replace("overlay=true", "overlay=false").replace('title="SuperTrend"', 'title="ST"')
    osc = cf.normalize_custom_indicator({"name": "ST 副图", "pine_code": osc_code})
    assert osc["kind"] == "oscillator" and [f["name"] for f in osc["formulas"]] == ["ST"]
    # 非法 Pine spec：错误中文、validate False、normalize 抛 ValueError、evaluate 不崩
    bad_cases = [
        {"name": "x", "pine_code": "//@version=6\nindicator(\"x\")\nplot(sma(close, 5))"},
        {"name": "x", "pine_code": "//@version=6\nindicator(\"x\")\nplot(__import__(\"os\").system(\"id\"))"},
        {"name": "x", "pine_code": "//@version=6\nindicator(\"x\")\n"},
        {"name": "x", "pine_code": "//@version=5\nindicator(\"x\")\nplot(close)"},
        {"name": "x", "engine": "pine", "pine_code": ""},
        {"name": "x", "engine": "formula", "pine_code": PINE},
        {"name": "名" * 25, "pine_code": PINE},
        {"name": "x", "kind": "line", "pine_code": PINE},
        {"name": "x", "engine": "weird", "pine_code": PINE},
    ]
    for raw_bad in bad_cases:
        ok, errs = cf.validate_custom_indicator(raw_bad)
        assert ok is False and errs, raw_bad
        with pytest.raises(ValueError):
            cf.normalize_custom_indicator(raw_bad)
        try:
            ev = cf.evaluate_custom_indicator(raw_bad, BARS)
            assert isinstance(ev, dict)
        except Exception as exc:  # pragma: no cover
            pytest.fail("evaluate_custom_indicator 抛异常: %r" % (exc,))
    # 长度/plot 限制沿用 Pine 引擎（title>16、7 plots）
    long_title = "//@version=6\nindicator(\"x\")\nplot(close, title=\"" + "字" * 17 + "\")"
    assert cf.validate_custom_indicator({"name": "x", "pine_code": long_title})[0] is False
    seven = "//@version=6\nindicator(\"x\")\n" + "\n".join("plot(close, title=\"p%d\")" % i for i in range(7))
    assert cf.validate_custom_indicator({"name": "x", "pine_code": seven})[0] is False


# ===========================================================================
# 2. 旧 JSON formula 行为不回归 + engine 键约束
# ===========================================================================
def test_old_formula_spec_unchanged_and_engine_formula_rules():
    old = cf.normalize_custom_indicator({"name": "旧", "kind": "overlay", "formulas": [{"name": "a", "expr": "close"}]})
    assert list(old.keys()) == ["id", "name", "description", "kind", "formulas", "enabled", "source", "created_at_ms"]
    assert "engine" not in old
    assert cf.normalize_custom_indicator(old) == old
    # 显式 engine="formula" 也不新增 engine 键（旧 9 键/顺序保持）
    with_engine = dict(_formula_spec(), engine="formula")
    norm = cf.normalize_custom_indicator(with_engine)
    assert list(norm.keys()) == ["id", "name", "description", "kind", "formulas", "enabled", "source", "created_at_ms"]
    # 未知 engine 拒绝
    assert cf.validate_custom_indicator(dict(_formula_spec(), engine="wasm"))[0] is False
    # source 允许 community/local-demo 等（v5）；未知仍拒绝
    for src in ("ai", "user", "community", "local-demo", "demo"):
        sp = dict(_formula_spec(), source=src)
        assert cf.validate_custom_indicator(sp)[0] is True, src
        assert cf.normalize_custom_indicator(sp)["source"] == src
    assert cf.validate_custom_indicator(dict(_formula_spec(), source="robot"))[0] is False
    # community_id 可选：带则追加在最后（旧不带 spec 仍精确 9 键）
    sp = dict(_formula_spec(), source="community", community_id="rsi_momentum")
    n2 = cf.normalize_custom_indicator(sp)
    assert list(n2.keys()) == ["id", "name", "description", "kind", "formulas", "enabled", "source", "created_at_ms", "community_id"]
    assert n2["community_id"] == "rsi_momentum" and cf.normalize_custom_indicator(n2) == n2
    assert cf.validate_custom_indicator(dict(_formula_spec(), community_id=""))[0] is False
    # 旧公式仍可 evaluate；hl2 等新变量不影响旧公式
    out = cf.evaluate_custom_indicator({"name": "f", "kind": "oscillator", "formulas": [{"name": "x", "expr": "close / (close - close)"}, {"name": "y", "expr": "ma(close, 2)"}, {"name": "z", "expr": "sma(close, 5)"}]}, BARS[:5])
    assert out["x"] == [None] * 5 and out["y"][0] is None and out["y"][1] is not None and out["z"] == [None] * 5


# ===========================================================================
# 3. hl2 / hlc3 / ohlc4
# ===========================================================================
def test_derived_series_hl2_hlc3_ohlc4():
    assert set(("hl2", "hlc3", "ohlc4")) <= set(cf.CUSTOM_FORMULA_VARIABLES)
    for expr in ("hl2", "hlc3", "ohlc4", "hl2 - hlc3 + ohlc4", "ma(hl2, 5)", "ema(hlc3, 9) - ema(ohlc4, 9)", "rsi(hlc3, 14)", "atr(14) / hl2 * 100", "abs(hl2 - ohlc4)", "max(hl2, close)", "community(\"supertrend_atr\", \"SuperTrend\", 10, 3) - hl2"):
        assert cf.validate_formula_expr(expr) == [], (expr, cf.validate_formula_expr(expr))
    r = cf.evaluate_formula_expr("hl2", BARS)
    r2 = cf.evaluate_formula_expr("hlc3", BARS)
    r3 = cf.evaluate_formula_expr("ohlc4", BARS)
    for i, b in enumerate(BARS):
        assert r[i] == pytest.approx((b["high"] + b["low"]) / 2)
        assert r2[i] == pytest.approx((b["high"] + b["low"] + b["close"]) / 3)
        assert r3[i] == pytest.approx((b["open"] + b["high"] + b["low"] + b["close"]) / 4)
    # 与 evaluate_custom_indicator 一致
    spec = {"name": "d", "kind": "overlay", "formulas": [{"name": "a", "expr": "hl2"}, {"name": "b", "expr": "hlc3"}, {"name": "c", "expr": "ohlc4"}]}
    out = cf.evaluate_custom_indicator(spec, BARS)
    assert out["a"] == r and out["b"] == r2 and out["c"] == r3
    # ma(hl2,5) 与手工一致
    m = cf.evaluate_formula_expr("ma(hl2, 5)", BARS)
    for i in range(4, 20):
        assert m[i] == pytest.approx(sum(r[i - 4:i + 1]) / 5)
    # 仍有未知变量
    assert cf.validate_formula_expr("hl9") != [] and cf.validate_formula_expr("hl2.__class__") != []


# ===========================================================================
# 4. community() 因子表达式：校验 / 求值 / provider / 缓存 / 禁用
# ===========================================================================
def test_community_call_validation_and_evaluation():
    # 合法形式：显式 output / 省略 output（默认第一个 plot）/ 与 hl2、多个 community 运算
    exprs = [
        ('community("supertrend_atr", "SuperTrend", 10, 3)', "SuperTrend", [10, 3]),
        ('community("supertrend_atr", 10, 3)', "SuperTrend", [10, 3]),
        ('community("supertrend_atr")', "SuperTrend", []),
        ('community("rsi_momentum", "RSI动量")', "RSI动量", []),
        ('community("adx_dmi", "ADX", 14)', "ADX", [14]),
        ('community("supertrend_atr", "SuperTrend", 10, 3) - close', None, None),
        ('community("supertrend_atr", "SuperTrend", 10, 3) + hl2 * 0', None, None),
        ('community("supertrend_atr", "SuperTrend", 10, 3) / community("supertrend_atr", "SuperTrend", 10, 3)', None, None),
    ]
    st = community.evaluate_community_indicator("supertrend_atr", BARS)["SuperTrend"]
    for expr, out_name, args in exprs:
        assert cf.validate_formula_expr(expr) == [], (expr, cf.validate_formula_expr(expr))
        vals = cf.evaluate_formula_expr(expr, BARS)
        assert isinstance(vals, list) and len(vals) == len(BARS)
        if out_name is not None:
            cid = re.match(r'community\("([^"]+)"', expr).group(1)
            expected = community.evaluate_community_indicator(cid, BARS, args=args)[out_name]
            assert vals == expected, expr
            assert any(v is not None for v in vals)
        elif expr.endswith("- close"):
            for i in range(len(BARS)):
                if st[i] is None:
                    assert vals[i] is None
                else:
                    assert vals[i] == pytest.approx(st[i] - BARS[i]["close"])
        elif "hl2 * 0" in expr:
            for i in range(len(BARS)):
                assert (vals[i] is None and st[i] is None) or vals[i] == pytest.approx(st[i])
    # 省略 output 与显式第一个 plot 一致
    assert cf.evaluate_formula_expr('community("supertrend_atr", 10, 3)', BARS) == cf.evaluate_formula_expr('community("supertrend_atr", "SuperTrend", 10, 3)', BARS)
    # 与 evaluate_custom_indicator / formula spec 一致
    spec = {"name": "st_factor", "kind": "oscillator", "formulas": [{"name": "STdev", "expr": "community(\"supertrend_atr\", \"SuperTrend\", 10, 3) - close"}]}
    ok, errs = cf.validate_custom_indicator(spec)
    assert ok is True, errs
    out = cf.evaluate_custom_indicator(spec, BARS)
    assert out["STdev"] == cf.evaluate_formula_expr(spec["formulas"][0]["expr"], BARS)

    # 校验错误（中文、validate 阶段捕获）
    bad_cases = [
        ('community()', "至少需要"),
        ('community(123)', "社区指标 id"),
        ('community("nope")', "未知社区指标"),
        ('community("supertrend_atr", "BadOut")', "未知社区指标输出"),
        ('community("supertrend_atr", "SuperTrend", 10, 999)', "高于最大值"),
        ('community("supertrend_atr", "SuperTrend", 999, 3)', "高于最大值"),
        ('community("supertrend_atr", "SuperTrend", 10.5, 3)', "整数"),
        ('community("supertrend_atr", "SuperTrend", 10, 3, 1)', "最多接受"),
        ('community("rsi_momentum", 1)', "最多接受"),
        ('community("supertrend_atr", "SuperTrend", close)', "数值字面量"),
        ('community("supertrend_atr", "SuperTrend", 10, 3, x=1)', "关键字"),
        ('community("supertrend_atr", "SuperTrend", 0, 3)', "低于最小值"),
    ]
    for expr, keyword in bad_cases:
        errs = cf.validate_formula_expr(expr)
        assert errs and keyword in " ".join(errs), (expr, keyword, errs)
        assert cf.evaluate_formula_expr(expr, BARS) == [None] * len(BARS), expr
    # community_enabled=False 禁用（仍单参兼容）
    assert cf.validate_formula_expr('community("supertrend_atr", "SuperTrend", 10, 3)', community_enabled=False) != []
    assert cf.validate_formula_expr("ma(close, 5)", community_enabled=False) == []
    assert cf.validate_formula_expr("ma(close, 5)") == []

    # provider 注入：callable(cid, output, args, bars) → list / dict；错误 → 全 None
    seen = []
    def provider(cid, output, args, bars):
        seen.append((cid, output, list(args), len(bars)))
        return [float(len(args))] * len(bars)
    got = cf.evaluate_formula_expr('community("supertrend_atr", "SuperTrend", 4, 5) + 1', BARS, community_provider=provider)
    assert got == [3.0] * len(BARS)
    assert seen == [("supertrend_atr", "SuperTrend", [4.0, 5.0], len(BARS))]
    # dict 返回 + 省略 output 时传解析后的首 plot 名
    seen2 = []
    def provider2(cid, output, args, bars):
        seen2.append(output)
        return {output: [7.0] * len(bars)}
    assert cf.evaluate_formula_expr('community("rsi_momentum")', BARS, community_provider=provider2) == [7.0] * len(BARS)
    assert seen2 == ["RSI动量"]
    def bad_provider(cid, output, args, bars):
        raise RuntimeError("boom")
    assert cf.evaluate_formula_expr('community("rsi_momentum")', BARS, community_provider=bad_provider) == [None] * len(BARS)
    assert cf.evaluate_formula_expr('community("rsi_momentum")', BARS, community_provider=lambda *a: "bad") == [None] * len(BARS)
    # 默认 provider：同一表达式多次求值一致（带缓存）；截断/错长度结果安全
    a = cf.evaluate_formula_expr('community("supertrend_atr", "SuperTrend", 10, 3)', BARS)
    b = cf.evaluate_formula_expr('community("supertrend_atr", "SuperTrend", 10, 3)', BARS)
    assert a == b and a == st
    assert cf.evaluate_formula_expr('community("supertrend_atr", "SuperTrend", 10, 3)', []) == []


# ===========================================================================
# 5. 因子侧：formula 因子直接 evaluate_formula_expr（默认 provider）/ FactorEngine
# ===========================================================================
def test_community_call_in_formula_factor_and_factor_engine():
    expr = 'community("supertrend_atr", "SuperTrend", 10, 3) - close'
    assert cf.validate_formula_expr(expr) == []
    bars = BARS[:160]
    vals = cf.evaluate_formula_expr(expr, bars)
    st = community.evaluate_community_indicator("supertrend_atr", bars)["SuperTrend"]
    for i in range(len(bars)):
        assert (vals[i] is None and st[i] is None) or vals[i] == pytest.approx(st[i] - bars[i]["close"])

    class _NoIndicators:
        def get_indicator(self, *a, **k):
            raise AssertionError("formula+community 因子不应调用 IndicatorService")

        def compute(self, *a, **k):
            raise AssertionError("formula+community 因子不应调用 IndicatorService")

        def validate_params(self, *a, **k):
            raise AssertionError("formula+community 因子不应调用 IndicatorService")

    fe = FactorEngine(_NoIndicators())
    scheme = {
        "id": "community_factor_test", "name": "社区因子测试", "symbols": ["BTC-USDT-SWAP"], "timeframe": "5m",
        "factors": [
            {"id": "ai_st", "name": "ST 偏离", "kind": "formula", "formula": expr, "description": "SuperTrend 相对收盘偏离", "enabled": True, "source": "ai"},
            {"id": "st_raw", "name": "ST", "kind": "formula", "formula": 'community("supertrend_atr", 10, 3)', "enabled": True},
        ],
        "signals": {
            "long_entry": {"all": [{"left": "ai_st", "op": ">", "right": 0}]},
            "short_entry": {"all": [{"left": "ai_st", "op": "<", "right": 0}]},
        },
    }
    errs = fe.validate_scheme(scheme, ["BTC-USDT-SWAP"])
    assert errs == [], errs
    series = fe.compute_series(scheme, bars)
    assert list(series.keys()) == ["ai_st", "st_raw"]
    assert series["ai_st"] == vals and series["st_raw"] == st
    # 未知社区引用/参数越界会变成因子校验错误（validate 阶段拦截）
    bad_scheme = copy.deepcopy(scheme)
    bad_scheme["factors"][0]["formula"] = 'community("no_such_community")'
    errs_bad = fe.validate_scheme(bad_scheme)
    assert errs_bad and any("未知社区指标" in e for e in errs_bad), errs_bad
    bad2 = copy.deepcopy(scheme)
    bad2["factors"][0]["formula"] = 'community("supertrend_atr", "SuperTrend", 10, 999)'
    errs_bad2 = fe.validate_scheme(bad2)
    assert errs_bad2 and any("高于最大值" in e for e in errs_bad2), errs_bad2
    # evaluate_bar 正常
    res = fe.evaluate_bar(scheme, series, 20)
    assert set(res["values"].keys()) == {"ai_st", "st_raw"} and res["values"]["st_raw"] == st[20]
