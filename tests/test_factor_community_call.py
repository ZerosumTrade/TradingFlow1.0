"""v5.0 因子调用社区指标测试（community(...) / hl2/hlc3/ohlc4 / FactorEngine / 公式库 / 因子库）。

依赖 trading-api 的 `tradingflow.indicators.community` 与 custom_formula 的 community 支持：
* `community("supertrend_atr", "SuperTrend", 10, 3)`（默认 output 可省略）→ FactorEngine formula 因子
  输出有效数组，并与 `community.evaluate_community_indicator` / `evaluate_formula_expr` 一致；
* `hl2/hlc3/ohlc4` 变量；显式 `community_provider` 透传；
* 非法社区 id / 输出 / 参数个数 / 非字面量 / 越界 → validate 报错（engine 校验 / 公式库保存均拦截）；
* 运行期未知社区 id → 全 None 不崩；旧 formula 回归；公式库/因子库可保存并复用社区公式。
"""
from __future__ import annotations

import math

import pytest

from tradingflow.factors import FactorEngine
from tradingflow.factors.formula_library import FORMULA_LIBRARY_INVALID, FactorFormulaLibrary
from tradingflow.factors.library import FactorLibrary
from tradingflow.indicators import community as community_mod
from tradingflow.indicators.custom_formula import evaluate_formula_expr, validate_formula_expr
from tradingflow.live.errors import LiveError

SYMBOL = "BTC-USDT-SWAP"
TF = "5m"
ST_FORMULA = 'community("supertrend_atr", "SuperTrend", 10, 3)'
ST_DEFAULT_FORMULA = 'community("supertrend_atr", 10, 3)'
ST_DIR_FORMULA = 'community("supertrend_direction", "趋势", 10, 3)'


def make_bars(n=320, start=1_790_000_000_000, step=300_000):
    rows = []
    for i in range(n):
        close = 100.0 + 8.0 * math.sin(i / 7.0) + 0.08 * i + (i % 5 - 2) * 0.25
        open_ = close - 0.35 * math.sin(i / 4.0) - 0.05 * math.cos(i / 3.0)
        high = max(open_, close) + 0.8 + 0.3 * abs(math.sin(i / 5.0))
        low = min(open_, close) - 0.8 - 0.3 * abs(math.cos(i / 6.0))
        volume = 1000.0 + 250.0 * math.sin(i / 9.0) + (i % 7) * 35.0 + i * 0.5
        rows.append({"time": start + i * step, "open": open_, "high": high, "low": low, "close": close, "volume": volume})
    return rows


def factor_scheme(formula, factor_id="comm_factor", name="社区 SuperTrend"):
    return {
        "id": "v5_community_scheme",
        "name": "社区指标因子测试",
        "symbols": [SYMBOL],
        "timeframe": TF,
        "factors": [
            {"id": factor_id, "name": name, "kind": "formula", "formula": formula, "enabled": True}
        ],
        "signals": {
            "long_entry": {"all": [{"left": factor_id, "op": ">", "right": 0}]},
            "short_entry": {"all": [{"left": factor_id, "op": "<", "right": 0}]},
        },
    }


def names_of(items):
    out = []
    for item in items or []:
        out.append(item.get("name") if isinstance(item, dict) else str(item))
    return out


def pick_output(result, output):
    """evaluate_community_indicator 可能返回 list（单输出）或 dict（多输出）→ 提取得分输出序列。"""
    if isinstance(result, dict):
        if output in result:
            return list(result[output])
        for key in ("outputs", "series", "values", "data", "plots", "result"):
            sub = result.get(key)
            if isinstance(sub, dict) and output in sub:
                return list(sub[output])
        for key in ("outputs", "series", "values", "data", "plots", "result"):
            sub = result.get(key)
            if isinstance(sub, (list, tuple)):
                return list(sub)
        list_vals = [v for v in result.values() if isinstance(v, (list, tuple))]
        if len(list_vals) == 1:
            return list(list_vals[0])
        raise AssertionError("无法从结果 keys=%r 提取输出 %r" % (list(result.keys()), output))
    return list(result)


def assert_series_close(actual, expected, *, abs_tol=1e-9):
    assert len(actual) == len(expected)
    for i, (a, b) in enumerate(zip(actual, expected)):
        if b is None:
            assert a is None, (i, a, b)
        else:
            assert a is not None and a == pytest.approx(float(b), rel=1e-9, abs=abs_tol), (i, a, b)


def direct_st(bars, args=(10, 3)):
    res = community_mod.evaluate_community_indicator("supertrend_atr", bars, args=list(args))
    return pick_output(res, "SuperTrend")


# ===========================================================================
# 1. 社区目录 / 直接求值
# ===========================================================================
def test_community_catalog_and_supertrend_direct():
    ids = list(community_mod.community_ids())
    assert len(ids) == 23 and "supertrend_atr" in ids and "supertrend_direction" in ids
    outs = names_of(community_mod.community_outputs("supertrend_atr"))
    assert "SuperTrend" in outs
    ins = community_mod.community_inputs("supertrend_atr")
    in_names = names_of(ins)
    assert in_names[:2] == ["atrLen", "mult"], in_names
    if isinstance(ins[0], dict):
        assert ins[0]["default"] == 10 and float(ins[1]["default"]) == 3.0

    bars = make_bars()
    vals = direct_st(bars)
    assert len(vals) == len(bars)
    valid = [v for v in vals if v is not None]
    assert len(valid) >= len(bars) - 20  # warmup<=20
    assert all(math.isfinite(v) for v in valid)
    # 语法校验：带 output / 省略 output 均通过
    assert validate_formula_expr(ST_FORMULA) == []
    assert validate_formula_expr(ST_DEFAULT_FORMULA) == []
    assert validate_formula_expr(ST_DIR_FORMULA) == []


# ===========================================================================
# 2. FactorEngine formula 因子调用 community（默认自动加载）
# ===========================================================================
def test_engine_formula_community_matches_direct():
    bars = make_bars()
    engine = FactorEngine(object())
    scheme = factor_scheme(ST_FORMULA)
    assert engine.validate_scheme(scheme) == []
    series = engine.compute_series(scheme, bars)
    assert "comm_factor" in series
    got = series["comm_factor"]
    assert len(got) == len(bars)
    valid = [v for v in got if v is not None]
    assert len(valid) >= len(bars) - 20 and all(math.isfinite(v) for v in valid)

    expected = direct_st(bars)
    assert_series_close(got, expected)
    # 与 evaluate_formula_expr 直接求值一致
    via_expr = evaluate_formula_expr(ST_FORMULA, bars)
    assert_series_close(got, via_expr)

    # output 名省略 → 默认第一个 plot（SuperTrend），结果应与显式 output 一致
    scheme_default = factor_scheme(ST_DEFAULT_FORMULA)
    assert engine.validate_scheme(scheme_default) == []
    got_default = engine.compute_series(scheme_default, bars)["comm_factor"]
    assert_series_close(got_default, expected)

    # 第二个社区指标（supertrend_direction / 输出“趋势”，值 -1/1）
    scheme_dir = factor_scheme(ST_DIR_FORMULA)
    assert engine.validate_scheme(scheme_dir) == []
    got_dir = engine.compute_series(scheme_dir, bars)["comm_factor"]
    dir_valid = [v for v in got_dir if v is not None]
    assert dir_valid and set(float(v) for v in dir_valid) <= {-1.0, 1.0}
    assert_series_close(got_dir, pick_output(community_mod.evaluate_community_indicator("supertrend_direction", bars, args=[10, 3]), "趋势"))


def test_engine_formula_community_explicit_provider():
    bars = make_bars()
    calls = []

    def provider(community_id, output_name, args, bars_in):
        calls.append(
            {
                "id": community_id,
                "output": output_name,
                "args": [float(x) for x in args] if isinstance(args, (list, tuple)) else args,
            }
        )
        return community_mod.evaluate_community_indicator(
            community_id, bars_in, args=list(args) if isinstance(args, (list, tuple)) else args
        )

    engine = FactorEngine(object(), community_provider=provider)
    scheme = factor_scheme(ST_FORMULA)
    assert engine.validate_scheme(scheme) == []
    got = engine.compute_series(scheme, bars)["comm_factor"]
    assert calls, "显式 community_provider 未被调用"
    assert calls[0]["id"] == "supertrend_atr"
    assert calls[0]["output"] == "SuperTrend"
    assert calls[0]["args"] == [10.0, 3.0]
    # 每个 formula 因子一次调用；结果与默认 provider 一致
    assert len(calls) == 1
    assert_series_close(got, direct_st(bars))

    # 显式 provider 抛错 → 运行期该 formula 全 None（不崩；community 运行期异常降级语义）
    def bad_provider(*args, **kwargs):
        raise RuntimeError("provider boom")

    engine_bad = FactorEngine(object(), community_provider=bad_provider)
    got_bad = engine_bad.compute_series(scheme, bars)["comm_factor"]
    assert len(got_bad) == len(bars) and all(v is None for v in got_bad)


# ===========================================================================
# 3. hl2 / hlc3 / ohlc4 变量
# ===========================================================================
def test_hl2_hlc3_ohlc4_variables_in_engine():
    bars = make_bars()
    engine = FactorEngine(object())
    expected = {
        "hl2": [(b["high"] + b["low"]) / 2.0 for b in bars],
        "hlc3": [(b["high"] + b["low"] + b["close"]) / 3.0 for b in bars],
        "ohlc4": [(b["open"] + b["high"] + b["low"] + b["close"]) / 4.0 for b in bars],
    }
    for var, exp in expected.items():
        assert validate_formula_expr(var) == [], var
        scheme = factor_scheme(var, factor_id="v_%s" % var)
        assert engine.validate_scheme(scheme) == [], var
        got = engine.compute_series(scheme, bars)["v_%s" % var]
        assert len(got) == len(bars) and all(v is not None for v in got)
        assert_series_close(got, exp, abs_tol=1e-9)
        assert_series_close(evaluate_formula_expr(var, bars), exp, abs_tol=1e-9)

    # 组合表达式 + 与社区指标混用
    combo = "(hl2 + hlc3 + ohlc4) / 3"
    scheme = factor_scheme(combo, factor_id="combo")
    assert engine.validate_scheme(scheme) == []
    got = engine.compute_series(scheme, bars)["combo"]
    exp = [(expected["hl2"][i] + expected["hlc3"][i] + expected["ohlc4"][i]) / 3.0 for i in range(len(bars))]
    assert_series_close(got, exp)

    mix = ST_FORMULA + " - hl2"
    scheme_mix = factor_scheme(mix, factor_id="mix")
    assert engine.validate_scheme(scheme_mix) == []
    got_mix = engine.compute_series(scheme_mix, bars)["mix"]
    exp_mix = [None if v is None else v - expected["hl2"][i] for i, v in enumerate(direct_st(bars))]
    assert_series_close(got_mix, exp_mix)


# ===========================================================================
# 4. 非法 community 调用：validate / engine / 公式库 / 因子库 均拦截
# ===========================================================================
BAD_CASES = [
    ('community("no_such_community_id_xyz")', "未知社区指标"),
    ('community("supertrend_atr", "NoSuchOutput", 10, 3)', "未知社区指标输出"),
    ('community("supertrend_atr", "SuperTrend", 10, 3, 99)', "最多"),
    ('community("supertrend_atr", "SuperTrend", 10.5, 3)', ""),  # int 非整数
    ('community("supertrend_atr", "SuperTrend", 10, 99.0)', ""),  # float 越界
    ('community("supertrend_atr", "SuperTrend", -1, 3)', ""),  # int 越界
    ('community("supertrend_atr", "SuperTrend", close, 3)', "只允许数值字面量"),
    ('community("supertrend_atr", "SuperTrend", "10", 3)', "只允许数值字面量"),
    ('community(123)', ""),
    ('community()', ""),
]


@pytest.mark.parametrize("formula, expected_msg", BAD_CASES)
def test_invalid_community_call_rejected_at_validate(tmp_path, formula, expected_msg):
    errs = validate_formula_expr(formula)
    assert errs, "validate_formula_expr 应拒绝：%s" % formula
    assert all(isinstance(e, str) and e for e in errs)
    if expected_msg:
        assert any(expected_msg in e for e in errs), (formula, errs)

    # FactorEngine 校验（转成因子错误）
    engine = FactorEngine(object())
    engine_errors = engine.validate_scheme(factor_scheme(formula))
    assert engine_errors and any("formula" in e for e in engine_errors), engine_errors

    # 公式库保存拦截（FORMULA_LIBRARY_INVALID）
    flib = tmp_path / "factor_library"
    lib = FactorFormulaLibrary(flib)
    with pytest.raises(LiveError) as ei:
        lib.save_formula({"name": "坏公式", "formula": formula})
    assert ei.value.code == FORMULA_LIBRARY_INVALID and ei.value.status == 400
    assert ei.value.details and ei.value.details.get("errors")
    assert lib.count() == 0

    # 因子库保存拦截（沿用 validate_formula_expr；抛 LiveError）
    lib2 = FactorLibrary(flib)
    with pytest.raises(LiveError):
        lib2.save_factor({"id": "lib_bad_comm", "name": "坏社区公式", "kind": "formula", "formula": formula})
    assert lib2.count() == 0


def test_runtime_unknown_community_returns_all_none_not_crash():
    bars = make_bars()
    for formula in ('community("no_such_community_id_xyz")', 'community("supertrend_atr", "NoSuchOutput", 10, 3)'):
        vals = evaluate_formula_expr(formula, bars)
        assert isinstance(vals, list) and len(vals) == len(bars)
        assert all(v is None for v in vals), formula


# ===========================================================================
# 5. 公式库 / 因子库保存并复用社区公式
# ===========================================================================
def test_formula_library_saves_and_reuses_community_formula(tmp_path):
    lib_dir = tmp_path / "factor_library"
    fl = FactorFormulaLibrary(lib_dir)
    saved = fl.save_formula(
        {
            "name": "社区 SuperTrend 趋势",
            "formula": ST_FORMULA,
            "description": "调用社区 supertrend_atr 的第一输出 SuperTrend",
            "category": "trend",
            "tags": ["社区", "trend"],
        }
    )
    assert saved["created"] is True and saved["count"] == 1
    entry = saved["formula"]
    assert entry["formula"] == ST_FORMULA
    assert entry["id"] == "fl_supertrend"
    assert entry["category"] == "trend" and entry["tags"] == ["社区", "trend"]
    # 持久化重载
    reloaded = FactorFormulaLibrary(lib_dir)
    assert reloaded.list_formulas() == [entry]
    assert reloaded.get_formula(entry["id"])["formula"] == ST_FORMULA

    # 保存的公式可直接作为因子公式使用
    bars = make_bars()
    engine = FactorEngine(object())
    scheme = factor_scheme(entry["formula"], factor_id="from_formula_lib")
    assert engine.validate_scheme(scheme) == []
    got = engine.compute_series(scheme, bars)["from_formula_lib"]
    assert_series_close(got, direct_st(bars))

    # 含 hl2 的社区组合公式也可保存
    mix = ST_FORMULA + " - hl2"
    saved_mix = fl.save_formula({"name": "社区趋势相对中价", "formula": mix})
    assert saved_mix["created"] is True and saved_mix["formula"]["formula"] == mix
    assert FactorFormulaLibrary(lib_dir).count() == 2

    # 更新社区公式为另一合法表达式（按 id）
    upd = fl.save_formula({"id": entry["id"], "formula": ST_DEFAULT_FORMULA})
    assert upd["created"] is False and upd["formula"]["formula"] == ST_DEFAULT_FORMULA
    assert fl.count() == 2


def test_factor_library_saves_and_reuses_community_formula(tmp_path):
    lib_dir = tmp_path / "factor_library"
    lib = FactorLibrary(lib_dir)
    res = lib.save_factor(
        {
            "id": "lib_comm_st",
            "name": "社区 SuperTrend",
            "kind": "formula",
            "formula": ST_FORMULA,
            "description": "v5.0 社区指标公式因子",
        }
    )
    assert res["ok"] is True and res["created"] is True and res["count"] == 1
    factor = res["factor"]
    assert factor["kind"] == "formula" and factor["formula"] == ST_FORMULA
    reloaded = FactorLibrary(lib_dir)
    got_factor = reloaded.get_factor("lib_comm_st")
    assert got_factor["formula"] == ST_FORMULA

    bars = make_bars()
    engine = FactorEngine(object())
    scheme = factor_scheme(ST_FORMULA, factor_id="lib_comm_st", name="社区 SuperTrend")
    assert engine.validate_scheme(scheme) == []
    got = engine.compute_series(scheme, bars)["lib_comm_st"]
    assert_series_close(got, direct_st(bars))

    # 公式库与因子库在同一目录下相互独立并存
    fl = FactorFormulaLibrary(lib_dir)
    fl.save_formula({"name": "独立公式", "formula": ST_DEFAULT_FORMULA})
    assert fl.path.name == "formulas.json" and lib.path.name == "factors.json"
    assert fl.count() == 1 and FactorLibrary(lib_dir).count() == 1
    assert FactorLibrary(lib_dir).get_factor("lib_comm_st")["formula"] == ST_FORMULA


# ===========================================================================
# 6. 旧 formula 回归（社区支持不破坏既有表达式）
# ===========================================================================
def test_old_formula_regression_with_community_available(tmp_path):
    bars = make_bars()
    old_formula = "(ema(close, 9) - ema(close, 21)) / close * 100"
    assert validate_formula_expr(old_formula) == []
    engine = FactorEngine(object())
    scheme = factor_scheme(old_formula, factor_id="old_mom")
    assert engine.validate_scheme(scheme) == []
    got = engine.compute_series(scheme, bars)["old_mom"]
    exp = evaluate_formula_expr(old_formula, bars)
    assert len(got) == len(bars) and exp == got
    assert any(v is not None for v in got)
    # 旧公式仍可保存到公式库与因子库
    fl = FactorFormulaLibrary(tmp_path / "factor_library")
    assert fl.save_formula({"name": "旧动量", "formula": old_formula})["created"] is True
    lib = FactorLibrary(tmp_path / "factor_library")
    assert lib.save_factor({"name": "旧动量因子", "kind": "formula", "formula": old_formula})["created"] is True
    # 旧非法函数仍被拒绝
    assert validate_formula_expr("notafunc(close)") != []
    assert validate_formula_expr("ema(close, 9") != []
