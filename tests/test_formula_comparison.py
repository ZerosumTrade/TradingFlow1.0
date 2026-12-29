"""v5.1：因子公式 DSL 比较运算符（> >= < <= == !=）→ 1.0/0.0。

让因子公式编辑页的 > / < 运算符卡可用；warmup 缺失传播 None；仅支持单个比较，不支持逻辑/链式。
"""
from __future__ import annotations

import pytest

from tradingflow.indicators import custom_formula as cf
from tradingflow.indicators import community as cm


def _bars(closes, opens=None):
    n = len(closes)
    opens = opens or list(closes)
    return [
        {"time": 1_790_000_000_000 + i * 300_000, "open": float(opens[i]), "high": float(max(opens[i], closes[i]) + 1),
         "low": float(min(opens[i], closes[i]) - 1), "close": float(closes[i]), "volume": 100.0 + i}
        for i in range(n)
    ]


def test_comparison_operators_validate_and_evaluate():
    for expr in (
        "close > open", "close >= open", "close < open", "close <= open",
        "close == open", "close != open",
        "close > ma(close, 20)", "rsi(close, 14) >= 50", "(close - open) / open * 100 < 0",
        "community(\"supertrend_atr\", \"SuperTrend\", 10, 3) < close",
    ):
        assert cf.validate_formula_expr(expr) == [], expr

    bars = _bars([10, 12, 11, 13, 9, 15], opens=[11, 11, 12, 12, 10, 14])
    out = cf.evaluate_formula_expr("close > open", bars)
    assert out == [0.0, 1.0, 0.0, 1.0, 0.0, 1.0]
    assert cf.evaluate_formula_expr("close < open", bars) == [1.0, 0.0, 1.0, 0.0, 1.0, 0.0]
    assert cf.evaluate_formula_expr("close >= open", bars) == [0.0, 1.0, 0.0, 1.0, 0.0, 1.0]
    assert cf.evaluate_formula_expr("close <= open", bars) == [1.0, 0.0, 1.0, 0.0, 1.0, 0.0]
    assert cf.evaluate_formula_expr("close == open", bars) == [0.0] * 6
    assert cf.evaluate_formula_expr("close != open", bars) == [1.0] * 6
    # 比较结果可参与算术/嵌套比较：close > open 得 1/0；再乘 10
    assert cf.evaluate_formula_expr("(close > open) * 10", bars) == [0.0, 10.0, 0.0, 10.0, 0.0, 10.0]
    # 与常数/表达式比较
    assert cf.evaluate_formula_expr("close > 11", bars) == [0.0, 1.0, 0.0, 1.0, 0.0, 1.0]
    # warmup：任一操作数 None → None（不会变成 0/1）
    ma_out = cf.evaluate_formula_expr("close > ma(close, 3)", bars)
    assert ma_out[0] is None and ma_out[1] is None
    assert all(v in (0.0, 1.0) for v in ma_out[2:])
    # 社区指标比较（SuperTrend 前 9 根 warmup None）
    st_out = cf.evaluate_formula_expr("community(\"supertrend_atr\", \"SuperTrend\", 10, 3) < close", bars)
    assert len(st_out) == 6 and all(v is None for v in st_out)
    bigger = _bars([100.0 + i for i in range(40)])
    st_out2 = cf.evaluate_formula_expr("community(\"supertrend_atr\", \"SuperTrend\", 10, 3) < close", bigger)
    assert st_out2[:9] == [None] * 9
    assert any(v in (0.0, 1.0) for v in st_out2[9:])


def test_comparison_rejects_logic_chain_and_other_ops():
    for expr, keyword in (
        ("close > open and volume > 100", "逻辑"),
        ("close > open > volume", "链式"),
        ("close is open", "比较"),
        ("close in [1, 2]", "比较"),
        ("not (close > open)", "一元"),
        ("close > open if volume > 1 else close", "三元"),
    ):
        errs = cf.validate_formula_expr(expr)
        assert errs, expr
        assert any(keyword in e for e in errs), (expr, errs)


def test_comparison_formula_library_and_client_validation(tmp_path):
    from tradingflow.factors.formula_library import FactorFormulaLibrary
    from tradingflow.native.studio_ai import formula_client_errors

    expr = "close > ma(close, 20)"
    assert formula_client_errors(expr) == []
    assert formula_client_errors("close > open and volume > 100")  # 逻辑仍被拒绝
    lib = FactorFormulaLibrary(tmp_path / "formulas.json")
    saved = lib.save_formula({"name": "站上均线", "formula": expr, "description": "收盘 > MA20 输出 1/0", "category": "趋势"})
    assert saved["created"] is True and saved["formula"]["formula"] == expr
    assert any(f["id"] == saved["formula"]["id"] for f in lib.list_formulas())
    # 错误比较公式被库校验拒绝
    with pytest.raises(Exception):
        lib.save_formula({"name": "坏比较", "formula": "close > open and volume > 1"})


def test_comparison_formula_factor_through_factor_engine(tmp_path):
    """比较公式可作为 formula 因子被 FactorEngine 校验/计算/逐 bar 求值（0/1 因子参与信号阈值）。"""
    import json
    from tradingflow.factors import FactorEngine
    from tradingflow.indicators import IndicatorService

    p = tmp_path / "indicators.json"
    p.write_text(json.dumps({"external": []}), encoding="utf-8")
    svc = IndicatorService(p)
    try:
        fe = FactorEngine(svc)
        closes = [100.0 + i * 0.8 if i < 35 else 128.0 - (i - 35) * 1.2 for i in range(60)]
        bars = _bars(closes)
        scheme = {
            "id": "cmp_factor_probe", "name": "比较公式因子", "description": "v5.1",
            "schema_version": 1, "symbols": ["BTC-USDT-SWAP"], "timeframe": "5m",
            "factors": [
                {"id": "above_ma20", "name": "站上MA20", "kind": "formula",
                 "formula": "close > ma(close, 20)", "description": "收盘 > MA20 输出 1/0", "enabled": True}
            ],
            "signals": {
                "long_entry": {"all": [{"left": "above_ma20", "op": ">", "right": 0.5}]},
                "short_entry": {"all": [{"left": "above_ma20", "op": "<", "right": 0.5}]},
            },
            "tags": ["comparison"],
        }
        assert fe.validate_scheme(scheme, ["BTC-USDT-SWAP"]) == []
        series = fe.compute_series(scheme, bars)
        expected = cf.evaluate_formula_expr("close > ma(close, 20)", bars)
        assert series["above_ma20"] == expected
        assert expected[:19] == [None] * 19
        assert any(v == 1.0 for v in expected) and any(v == 0.0 for v in expected)
        assert all(v in (None, 0.0, 1.0) for v in expected)
        ev = fe.evaluate_bar(scheme, series, 30)
        assert ev["values"]["above_ma20"] == expected[30]
    finally:
        svc.close()
