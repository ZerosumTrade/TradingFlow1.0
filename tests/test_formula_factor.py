"""v4.1 formula 因子（真正自定义因子）测试：校验、计算、与 builtin 混用、回测端到端。"""
from __future__ import annotations

import copy
import json
import math

import pytest

from tradingflow.backtest import BacktestEngine
from tradingflow.config import ConfigStore
from tradingflow.datasources import DataSourceRegistry
from tradingflow.factors import FactorEngine
from tradingflow.factors.engine import infer_factor_kind, is_formula_factor
from tradingflow.factors.errors import FactorValidationError
from tradingflow.indicators import IndicatorService
from tradingflow.indicators.custom_formula import (
    evaluate_custom_indicator,
    evaluate_formula_expr,
    validate_formula_expr,
)
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths

SYMBOL = "BTC-USDT-SWAP"
TF = "5m"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _bars(n=140, start=1_790_000_000_000, step=300_000):
    rows = []
    for i in range(n):
        close = 100.0 + 8.0 * math.sin(i / 7.0) + 0.08 * i + (i % 5 - 2) * 0.25
        open_ = close - 0.35 * math.sin(i / 4.0) - 0.05 * math.cos(i / 3.0)
        high = max(open_, close) + 0.8 + 0.3 * abs(math.sin(i / 5.0))
        low = min(open_, close) - 0.8 - 0.3 * abs(math.cos(i / 6.0))
        volume = 1000.0 + 250.0 * math.sin(i / 9.0) + (i % 7) * 35.0 + i * 0.5
        rows.append({"time": start + i * step, "open": open_, "high": high, "low": low, "close": close, "volume": volume})
    return rows


def _formula_factor(fid="ai_mom", expr="(ema(close, 9) - ema(close, 21)) / close * 100", **over):
    factor = {
        "id": fid, "name": "SMC动量", "kind": "formula", "formula": expr,
        "description": "EMA 快慢线差值标准化", "enabled": True, "source": "ai",
    }
    factor.update(over)
    return factor


def _ema_factor(fid="ema_slow", period=21):
    return {"id": fid, "name": "EMA 慢线", "kind": "builtin", "indicator": "ema", "params": {"period": period}, "enabled": True}


def _scheme(factors, signals=None, **over):
    scheme = {
        "id": "formula_probe", "name": "公式因子方案", "description": "formula factor test",
        "schema_version": 1, "symbols": [SYMBOL], "timeframe": TF,
        "factors": factors,
        "signals": signals or {
            "long_entry": {"all": [{"left": factors[0]["id"], "op": ">", "right": 0}]},
            "short_entry": {"all": [{"left": factors[0]["id"], "op": "<", "right": 0}]},
        },
        "tags": ["formula"],
    }
    scheme.update(over)
    return scheme


def _joined(errors):
    return " ".join(str(e) for e in errors)


def _has(errors, *keywords):
    text = _joined(errors)
    return all(k in text for k in keywords)


@pytest.fixture()
def indicators(tmp_path):
    path = tmp_path / "indicators.json"
    path.write_text(json.dumps({"external": []}), encoding="utf-8")
    service = IndicatorService(path)
    yield service
    service.close()


@pytest.fixture()
def engine(indicators):
    return FactorEngine(indicators)


# ---------------------------------------------------------------------------
# 1) 校验：合法形态 / infer / 旧路径
# ---------------------------------------------------------------------------
def test_formula_factor_valid_shapes_and_infer(engine, indicators):
    factors = [
        _formula_factor("ai_mom"),
        {"id": "implicit_formula", "name": "隐式公式", "formula": "rsi(close, 14)"},  # 省略 kind → 视为 formula
        {"id": "empty_stuff", "name": "空参数", "kind": "formula", "formula": "atr(14) / close * 100", "params": {}, "indicator": ""},
    ]
    scheme = _scheme(factors, signals={
        "long_entry": {"all": [{"left": "ai_mom", "op": ">", "right": 0}, {"left": "implicit_formula", "op": ">=", "right": 30}]},
        "short_entry": {"all": [{"left": "ai_mom", "op": "<", "right": 0}, {"left": "empty_stuff", "op": ">", "right": 0}]},
        "long_exit": {"left": "ai_mom", "op": "cross_below", "right": 0},
        "short_exit": {"left": "ai_mom", "op": "cross_above", "right": 0},
    })
    assert engine.validate_scheme(scheme, [SYMBOL]) == []
    assert engine.validate_or_raise(scheme, [SYMBOL]) is scheme

    # infer_factor_kind / is_formula_factor
    assert infer_factor_kind({"kind": "formula"}) == "formula"
    assert infer_factor_kind({"formula": "close"}) == "formula"
    assert infer_factor_kind({"kind": "builtin"}) == "builtin"
    assert infer_factor_kind({"kind": "external"}) == "external"
    assert infer_factor_kind(None) is None
    assert is_formula_factor(_formula_factor()) is True
    assert is_formula_factor({"kind": "formula"}) is True
    assert is_formula_factor({"kind": "builtin", "formula": "close"}) is True
    assert is_formula_factor(_ema_factor()) is False
    assert is_formula_factor(None) is False

    # 旧 builtin 路径不变：合法 ema 通过；未知指标仍报错
    builtin_scheme = _scheme([_ema_factor()], signals={"long_entry": {"left": "ema_slow", "op": ">", "right": 0}})
    assert engine.validate_scheme(builtin_scheme, [SYMBOL]) == []
    bad_builtin = _scheme([{"id": "x1", "name": "X", "kind": "builtin", "indicator": "no_such_indicator"}],
                          signals={"long_entry": {"left": "x1", "op": ">", "right": 0}})
    assert _has(engine.validate_scheme(bad_builtin), "未知指标")


# ---------------------------------------------------------------------------
# 2) 校验：formula 因子的非法形态
# ---------------------------------------------------------------------------
def test_formula_factor_validation_errors(engine):
    # 每条：factor 覆盖字段 + 期望错误关键词
    cases = [
        ({"kind": "formula", "formula": None}, ("缺少 formula", "ai_bad")),
        ({"kind": "formula", "formula": ""}, ("缺少 formula",)),
        ({"kind": "formula", "formula": "   "}, ("缺少 formula",)),
        ({"kind": "formula", "formula": "sma(close, 5)"}, ("formula 非法", "不支持的函数", "坏公式")),
        ({"kind": "formula", "formula": "ema(close, 5"}, ("formula 非法", "语法错误")),
        ({"kind": "formula", "formula": "close + unknown_var"}, ("formula 非法", "未知变量")),
        ({"kind": "formula", "formula": "close.__class__"}, ("formula 非法", "不支持的表达式语法")),
        ({"kind": "formula", "formula": "close[0]"}, ("formula 非法", "不支持的表达式语法")),
        ({"kind": "formula", "formula": "__import__('os').system('id')"}, ("formula 非法",)),
        ({"kind": "formula", "formula": "close + " + " + ".join(["close"] * 120)}, ("formula 非法", "过长")),
        ({"kind": "formula", "formula": "ma(close, 0)"}, ("formula 非法", "周期")),
        ({"kind": "formula", "formula": "ma(close, 501)"}, ("formula 非法", "周期")),
        ({"kind": "formula", "formula": "rsi(close, 1)"}, ("formula 非法", "周期")),
        ({"kind": "formula", "formula": "close", "indicator": "ema"}, ("不得同时提供 indicator",)),
        ({"kind": "formula", "formula": "close", "params": {"period": 5}}, ("不得提供非空 params",)),
        ({"kind": "formula", "formula": "close", "params": "x"}, ("params",)),
        ({"kind": "builtin", "formula": "close"}, ("kind", "formula")),
        ({"kind": "external", "formula": "close"}, ("kind", "formula")),
        ({"kind": "formula", "formula": 123}, ("必须是字符串表达式",)),
        ({"formula": "close + unknown_var"}, ("formula 非法", "未知变量")),
    ]
    for overrides, keywords in cases:
        factor = {"id": "ai_bad", "name": "坏公式", "description": "x", "enabled": True, "source": "ai"}
        factor.update(overrides)
        scheme = _scheme([factor], signals={"long_entry": {"left": "ai_bad", "op": ">", "right": 0}})
        errors = engine.validate_scheme(scheme, [SYMBOL])
        assert errors, overrides
        assert _has(errors, *keywords), (overrides, keywords, errors)

    # 同时给 indicator 与非空 formula、但缺 kind：按 formula 分支报冲突
    f = {"id": "ai_bad", "name": "坏公式", "indicator": "ema", "formula": "close"}
    errors = engine.validate_scheme(_scheme([f], signals={"long_entry": {"left": "ai_bad", "op": ">", "right": 0}}), [SYMBOL])
    assert _has(errors, "不得同时提供 indicator")

    # kind=formula + 只有 indicator、无 formula
    f2 = {"id": "ai_bad", "name": "坏公式", "kind": "formula", "indicator": "ema"}
    errors = engine.validate_scheme(_scheme([f2], signals={"long_entry": {"left": "ai_bad", "op": ">", "right": 0}}), [SYMBOL])
    assert _has(errors, "缺少 formula") and _has(errors, "不得同时提供 indicator")

    # 未知 factor 引用仍报错；禁用 formula 因子被引用仍报错
    unknown_ref = _scheme([_formula_factor("ai_mom")], signals={"long_entry": {"left": "ghost_factor", "op": ">", "right": 0}})
    errors = engine.validate_scheme(unknown_ref, [SYMBOL])
    assert _has(errors, "不存在", "ghost_factor")
    disabled = _formula_factor("ai_mom", enabled=False)
    disabled_ref = _scheme([disabled], signals={"long_entry": {"left": "ai_mom", "op": ">", "right": 0}})
    errors = engine.validate_scheme(disabled_ref, [SYMBOL])
    assert _has(errors, "禁用", "ai_mom")

    # 多个 formula 因子：重复 id / 非法 id 仍由既有规则拦截
    dup = _scheme([_formula_factor("ai_mom"), _formula_factor("ai_mom", expr="rsi(close, 14)")])
    assert _has(engine.validate_scheme(dup, [SYMBOL]), "重复")
    bad_id = _formula_factor("Bad-ID")
    assert _has(engine.validate_scheme(_scheme([bad_id], signals={"long_entry": {"left": "Bad-ID", "op": ">", "right": 0}}), [SYMBOL]), "id 非法")


# ---------------------------------------------------------------------------
# 3) evaluate_formula_expr / compute_series / 逐 bar 评估 / 不调用指标服务
# ---------------------------------------------------------------------------
def test_evaluate_formula_expr_helper_matches_custom_indicator(engine, indicators):
    bars = _bars(160)
    exprs = [
        "(ema(close, 9) - ema(close, 21)) / close * 100",
        "rsi(close, 14)",
        "atr(14) / close * 100",
        "(close - open) / close * 100 * volume / ma(volume, 20)",
        "1 + 2 * 3 - (4 / 2)",
        "-close + 2 * close",
    ]
    for expr in exprs:
        assert validate_formula_expr(expr) == []
        got = evaluate_formula_expr(expr, bars)
        spec = {"name": "x", "kind": "oscillator", "formulas": [{"name": "f", "expr": expr}]}
        expected = evaluate_custom_indicator(spec, bars)["f"]
        assert isinstance(got, list) and len(got) == len(bars)
        assert got == expected, expr
        assert any(v is not None for v in got), expr
        assert all(v is None or isinstance(v, float) for v in got)

    # 坏表达式 / 空 / 非法 bars：永不抛异常
    assert evaluate_formula_expr("sma(close, 5)", bars) == [None] * len(bars)
    assert evaluate_formula_expr("close.__class__", bars) == [None] * len(bars)
    assert evaluate_formula_expr("close", []) == []
    assert evaluate_formula_expr("close", None) == []
    assert evaluate_formula_expr("close", "not-bars") == []
    assert evaluate_formula_expr(None, bars) == [None] * len(bars)
    # 周期越界等非法表达式直接求值也是全 None（不执行代码）
    assert evaluate_formula_expr("ma(close, 0)", bars) == [None] * len(bars)
    # 列式映射 / 位置数组同样兼容
    pos = [[b["open"], b["high"], b["low"], b["close"], b["volume"]] for b in bars]
    assert evaluate_formula_expr("ma(close, 5)", pos) == evaluate_formula_expr("ma(close, 5)", bars)


def test_compute_series_formula_and_builtin_mixed(engine, indicators):
    bars = _bars(160)
    mom = "(ema(close, 9) - ema(close, 21)) / close * 100"
    rsi_expr = "rsi(close, 14)"
    scheme = _scheme(
        [
            _formula_factor("ai_mom", mom),
            _ema_factor("ema_slow", 21),
            _formula_factor("ai_rsi", rsi_expr),
            _formula_factor("disabled_formula", "close / 0", enabled=False),  # 禁用：不计算（即便表达式全是 None）
        ],
        signals={
            "long_entry": {"all": [{"left": "ai_mom", "op": "cross_above", "right": 0}, {"left": "ai_rsi", "op": ">=", "right": 30}]},
            "short_entry": {"all": [{"left": "ai_mom", "op": "cross_below", "right": 0}, {"left": "ai_rsi", "op": "<=", "right": 70}]},
        },
    )
    assert engine.validate_scheme(scheme, [SYMBOL]) == []
    series = engine.compute_series(scheme, bars)
    assert list(series.keys()) == ["ai_mom", "ema_slow", "ai_rsi"], "禁用 formula 因子不参与计算/不出现在结果"
    assert all(len(v) == len(bars) for v in series.values())
    assert series["ai_mom"] == evaluate_formula_expr(mom, bars)
    assert series["ai_rsi"] == evaluate_formula_expr(rsi_expr, bars)
    assert any(v is not None for v in series["ai_mom"]) and any(v is not None for v in series["ai_rsi"])
    # builtin 因子仍走 IndicatorService，与直接调用一致
    ema_expected = indicators.compute({"indicator": "ema", "params": {"period": 21}, "kind": "builtin"}, bars)
    assert series["ema_slow"] == list(ema_expected)

    # evaluate_bar / evaluate_latest_closed 自然工作
    idx = next(i for i in range(1, len(bars)) if series["ai_mom"][i] is not None)
    res = engine.evaluate_bar(scheme, series, idx)
    assert set(res.keys()) == {"flags", "action", "reasons", "conflict", "values"}
    assert res["values"]["ai_mom"] == series["ai_mom"][idx] and res["values"]["ema_slow"] == series["ema_slow"][idx]
    eval_latest = engine.evaluate_latest_closed(scheme, bars, symbol=SYMBOL)
    assert eval_latest["index"] == len(bars) - 2
    assert eval_latest["symbol"] == SYMBOL and eval_latest["timeframe"] == TF
    assert set(eval_latest["values"].keys()) == {"ai_mom", "ema_slow", "ai_rsi"}

    # 用 close - open 这种必然有正负的公式验证信号触发与理由（含因子 name）
    body_scheme = _scheme(
        [_formula_factor("body", "close - open", name="实体强度")],
        signals={"long_entry": {"all": [{"left": "body", "op": ">", "right": 0.2}]}, "short_entry": {"all": [{"left": "body", "op": "<", "right": -0.2}]}},
    )
    body_series = engine.compute_series(body_scheme, bars)
    hit = next(i for i in range(len(bars)) if body_series["body"][i] is not None and body_series["body"][i] > 0.2)
    r = engine.evaluate_bar(body_scheme, body_series, hit)
    assert r["flags"]["long_entry"] is True and r["action"] == "BUY"
    assert any("实体强度" in text for text in r["reasons"])
    miss = next(i for i in range(len(bars)) if 0 < i < len(bars) - 1 and body_series["body"][i] is not None and -0.2 <= body_series["body"][i] <= 0.2)
    assert engine.evaluate_bar(body_scheme, body_series, miss)["flags"] == {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False}

    # compute_series 直接调用 + 非法 formula：明确抛错（不静默返回全 None）
    bad = {"factors": [{"id": "bad_f", "name": "坏公式", "kind": "formula", "formula": "sma(close, 5)"}]}
    with pytest.raises(FactorValidationError) as ei:
        engine.compute_series(bad, bars)
    assert "formula" in str(ei.value).lower() or "formula" in _joined(ei.value.errors)
    assert "bad_f" in _joined(ei.value.errors)


def test_formula_factor_does_not_touch_indicator_service(indicators):
    class _NoIndicators:
        def get_indicator(self, *a, **k):
            raise AssertionError("formula 因子不应调用 IndicatorService.get_indicator")

        def compute(self, *a, **k):
            raise AssertionError("formula 因子不应调用 IndicatorService.compute")

        def validate_params(self, *a, **k):
            raise AssertionError("formula 因子不应调用 IndicatorService.validate_params")

    fe = FactorEngine(_NoIndicators())
    bars = _bars(80)
    scheme = _scheme([_formula_factor("ai_mom")])
    assert fe.validate_scheme(scheme, [SYMBOL]) == []
    series = fe.compute_series(scheme, bars)
    assert list(series.keys()) == ["ai_mom"] and len(series["ai_mom"]) == len(bars)
    assert series["ai_mom"] == evaluate_formula_expr("(ema(close, 9) - ema(close, 21)) / close * 100", bars)
    res = fe.evaluate_bar(scheme, series, 30)
    assert "ai_mom" in res["values"]


# ---------------------------------------------------------------------------
# 4) 回测端到端：真实 FactorEngine + 合成数据源 + formula 因子信号
# ---------------------------------------------------------------------------
@pytest.fixture()
def bt_stack(tmp_path):
    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    logger = StructuredLogger(paths.logs_dir, "INFO")
    indicators = IndicatorService(
        str(paths.config_dir / "indicators.json"),
        search_dirs=[str(paths.plugins_dir / "indicators"), str(paths.data_dir), str(paths.resource_root), str(paths.app_dir)],
        logger=logger,
    )
    fe = FactorEngine(indicators)
    dsr = DataSourceRegistry(logger=logger)
    engine = BacktestEngine(dsr, fe, config.risk(), config.backtest(), config.data_sources(), config.symbols(), logger=logger, data_dir=paths.data_dir, live_config=config.live())
    yield {"paths": paths, "config": config, "logger": logger, "indicators": indicators, "fe": fe, "engine": engine}
    try:
        indicators.close()
    except Exception:
        pass


def test_formula_factor_backtest_end_to_end(bt_stack):
    st = bt_stack
    symbols = [st["config"].symbols()[0]["symbol"]]
    known = [str(s.get("symbol")) for s in st["config"].symbols()]
    scheme = {
        "id": "formula_momentum_demo", "name": "公式动量演示", "description": "v4.1 formula factor backtest",
        "schema_version": 1, "symbols": symbols, "timeframe": TF,
        "factors": [
            _formula_factor("ai_mom", "(ema(close, 9) - ema(close, 21)) / close * 100", name="SMC动量"),
            _formula_factor("ai_rsi", "rsi(close, 14)", name="RSI 动量"),
            _ema_factor("ema_slow", 21),
        ],
        "signals": {
            "long_entry": {"all": [
                {"left": "ai_mom", "op": "cross_above", "right": 0},
                {"left": "ai_rsi", "op": ">=", "right": 30},
            ]},
            "short_entry": {"all": [
                {"left": "ai_mom", "op": "cross_below", "right": 0},
                {"left": "ai_rsi", "op": "<=", "right": 70},
            ]},
            "long_exit": {"left": "ai_mom", "op": "cross_below", "right": 0},
            "short_exit": {"left": "ai_mom", "op": "cross_above", "right": 0},
        },
        "tags": ["formula", "ai"],
    }
    assert st["fe"].validate_scheme(scheme, known) == []
    result = st["engine"].run(scheme, symbols=symbols, timeframe=TF, bars=260, source_id="synthetic")
    # 结果结构 / 一致性
    for key in ("result_id", "scheme_id", "scheme_name", "symbols", "timeframe", "bars", "source", "metrics", "trades", "equity_curve", "warnings"):
        assert key in result, key
    assert result["scheme_id"] == "formula_momentum_demo"
    # v5.0：回测仅使用已收盘 K 线，自动剔除最新未完成 bar（合成源 260 → 259）
    assert result["excluded_unfinished_bars"] == 1
    assert result["timeframe"] == TF and result["bars"] == 259 and result["symbols"] == symbols
    metrics = result["metrics"]
    trades = result["trades"]
    assert metrics["total_trades"] == len(trades) and metrics["total_trades"] > 0, "formula 因子信号应产生至少一笔交易"
    assert metrics["initial_balance"] == 100000.0
    assert metrics["final_equity"] == pytest.approx(metrics["initial_balance"] + metrics["net_profit"], abs=1e-3)
    assert sum(t["pnl"] for t in trades) == pytest.approx(metrics["net_profit"], abs=1e-3)
    for t in trades:
        assert t["symbol"] in symbols and t["side"] in ("long", "short")
        assert t["exit_reason"] in ("stop_loss", "take_profit", "reverse", "signal_exit", "end_of_data")
        assert t["pnl"] == pytest.approx(t["gross_pnl"] - t["fees"], abs=1e-4)
    assert isinstance(metrics["risk_halted"], bool) and isinstance(result["warnings"], list)
    assert result["source_is_demo"] is True

    # 方案文件/原方案不被回测改写；formula 因子文本保持原样
    assert scheme["factors"][0]["formula"] == "(ema(close, 9) - ema(close, 21)) / close * 100"
    assert scheme["factors"][0]["kind"] == "formula"
