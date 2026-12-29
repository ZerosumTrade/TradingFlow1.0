"""pine_engine 功能拆分回归：解析器独立导入、完整回导、基础求值与错误路径。

拆分约定：
* 词法 / 语法解析 / 静态分析 / prepare 缓存 → ``pine_engine_parser``；
* ``pine_engine`` 保留 runtime / TA / 公开入口，并完整回导被移动的名字（含私有名与共享常量）。
"""
from __future__ import annotations

import ast
import pathlib
import subprocess
import sys

import pytest

from tradingflow.indicators import pine_engine as pe
from tradingflow.indicators import pine_engine_parser as pep

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDICATORS = ROOT / "tradingflow" / "indicators"

# pine_engine 从 pine_engine_parser 回导的全部名字（含私有名与共享常量）。
PARSER_REEXPORTS = """
PINE_VERSION PINE_MAX_CODE_LEN PINE_MAX_PLOTS PINE_MAX_PLOT_TITLE_LEN PINE_MAX_NAME_LEN
PINE_MAX_INPUTS PINE_MAX_VARS PINE_MAX_NODES PINE_MAX_STATEMENTS PINE_MAX_DEPTH PINE_MAX_BARS
PINE_MAX_HISTORY PINE_TIME_BUDGET_SEC PINE_MAX_LINES PALETTE COLOR_MAP PLOT_STYLE_CONSTS
BUILTIN_SERIES INPUT_FUNCS NOOP_FUNCS TA_SIMPLE TA_FUNCS MATH_FUNCS _TYPE_WORDS _RESERVED
_ID_RE _SLUG_RE _NUM_RE _NAME_RE _MULTI_OPS _SINGLE_OPS _CONT_END _CONT_START PineSyntaxError
_RuntimeError _lex_physical _depth_delta _ends_cont _logical_lines _ExprParser _parse_expr_tokens
_ScriptParser _arg_positional _arg_named _const_value _num_literal _is_int_literal
_hex_color_from_node _Analyzer _prepare_cached
""".split()


SIMPLE_SCRIPT = """//@version=6
indicator("Split SMA", overlay=true)
fast = ta.sma(close, 2)
plot(fast, title="SMA")
"""


def _bars(closes):
    return [
        {
            "time": 1_700_000_000_000 + i * 300_000,
            "open": close - 0.5,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": 100.0 + i,
        }
        for i, close in enumerate(closes)
    ]


# ---------------------------------------------------------------------------
# 回导 / 模块边界
# ---------------------------------------------------------------------------
def test_pine_engine_reexports_every_parser_name():
    assert len(PARSER_REEXPORTS) == 50
    assert set(pep.__all__) == set(PARSER_REEXPORTS)
    for name in PARSER_REEXPORTS:
        assert hasattr(pe, name), name
        assert getattr(pe, name) is getattr(pep, name), name


def test_key_compatibility_identities_and_module_boundaries():
    # 被移动的解析/分析/缓存实现归属新模块；跨模块 except 依赖同一异常对象。
    for name in ("_Analyzer", "_ExprParser", "_ScriptParser", "_logical_lines",
                 "_parse_expr_tokens", "_prepare_cached"):
        assert getattr(pe, name) is getattr(pep, name), name
        assert getattr(pe, name).__module__ == "tradingflow.indicators.pine_engine_parser", name
    assert pe.PineSyntaxError is pep.PineSyntaxError
    assert pe._RuntimeError is pep._RuntimeError
    assert pe.PineSyntaxError.__module__ == "tradingflow.indicators.pine_engine_parser"
    assert pe._RuntimeError.__module__ == "tradingflow.indicators.pine_engine_parser"

    # 运行时 / TA / 公开入口仍归属 pine_engine。
    for name in ("prepare_pine", "validate_pine", "normalize_pine_indicator",
                 "evaluate_pine_indicator", "evaluate_pine_artifacts", "pine_plot_names",
                 "evaluate_pine_strategy", "pine_compatibility_report", "is_extended_pine",
                 "pine_code_of", "_PineRuntime", "_ta_sma", "_supertrend_series",
                 "_bars_arrays_for_pine", "_derive_id"):
        obj = getattr(pe, name)
        assert callable(obj), name
        assert obj.__module__ == "tradingflow.indicators.pine_engine", name

    # 常量值 / 缓存大小保持不变。
    assert pe.PINE_VERSION == "6"
    assert pe.PINE_MAX_CODE_LEN == 0
    assert pe.PINE_MAX_PLOTS == 6
    assert pe.PINE_MAX_LINES == 20000
    assert pe.PINE_MAX_VARS == 5000
    assert pe.PINE_MAX_BARS == 20000
    assert pe.PINE_TIME_BUDGET_SEC == 15.0
    assert pe._prepare_cached.cache_info().maxsize == 64


def test_public_all_stays_in_pine_engine():
    assert pe.__all__ == [
        "PINE_VERSION", "PINE_MAX_CODE_LEN", "PINE_MAX_PLOTS", "PINE_MAX_PLOT_TITLE_LEN", "PINE_MAX_NAME_LEN",
        "validate_pine", "normalize_pine_indicator", "evaluate_pine_indicator", "prepare_pine", "pine_code_of",
        "pine_plot_names", "evaluate_pine_artifacts", "is_extended_pine",
        "evaluate_pine_strategy", "pine_compatibility_report",
    ]
    for name in pe.__all__:
        assert hasattr(pe, name), name


def test_parser_has_no_reverse_import_of_pine_engine():
    path = INDICATORS / "pine_engine_parser.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "pine_engine", path.name
                assert not alias.name.endswith(".pine_engine"), path.name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            assert module != "pine_engine", path.name
            assert not module.endswith(".pine_engine"), path.name
            for alias in node.names:
                assert alias.name != "pine_engine", path.name


def test_parser_imports_independently_without_pine_engine():
    # 独立子进程验证：先导入新模块不得把 pine_engine / pine_full 拉进来（无循环导入）。
    probe = """
import sys
import tradingflow.indicators.pine_engine_parser as p

assert 'tradingflow.indicators.pine_engine' not in sys.modules
assert 'tradingflow.indicators.pine_full' not in sys.modules
assert p.PINE_VERSION == '6'
assert p._Analyzer is not None and p._ScriptParser is not None
assert p._logical_lines('plot(close)')[0][0] == 0
prepared, errors = p._prepare_cached('//@version=6\\nindicator("Probe")\\nplot(close)')
assert errors == (), errors
assert prepared['plots'][0]['title'] == 'plot1'
"""
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


# ---------------------------------------------------------------------------
# 基础指标求值与错误路径
# ---------------------------------------------------------------------------
def test_basic_indicator_prepare_validate_evaluate_normalize():
    rows = _bars([100.0, 101.0, 102.0, 103.0])
    prepared, errors = pe.prepare_pine(SIMPLE_SCRIPT)
    assert errors == [] and prepared is not None
    assert prepared["code"] == SIMPLE_SCRIPT
    assert [plot["title"] for plot in prepared["plots"]] == ["SMA"]
    # lru_cache 随 _prepare_cached 迁入新模块，prepare_pine 仍复用同一缓存对象。
    assert pe.prepare_pine(SIMPLE_SCRIPT)[0] is prepared
    assert pe.pine_plot_names(SIMPLE_SCRIPT) == ["SMA"]

    ok, errs = pe.validate_pine(SIMPLE_SCRIPT)
    assert ok is True and errs == []

    out = pe.evaluate_pine_indicator(SIMPLE_SCRIPT, rows)
    assert list(out) == ["SMA"]
    assert out["SMA"] == [None, 100.5, 101.5, 102.5]

    spec = pe.normalize_pine_indicator({"name": "Split SMA", "pine_code": SIMPLE_SCRIPT})
    assert spec["engine"] == "pine" and spec["name"] == "Split SMA"
    assert [formula["name"] for formula in spec["formulas"]] == ["SMA"]
    assert spec["formulas"][0]["color"] == pe.PALETTE[0]


def test_validation_and_evaluation_error_paths():
    # 校验错误文案（中文、带行号）保持不变。
    ok, errs = pe.validate_pine('//@version=6\nindicator("NoPlot")\n')
    assert ok is False and any("plot" in err for err in errs)
    ok, errs = pe.validate_pine('//@version=6\nindicator("Bad")\nplot(unknown_name)')
    assert ok is False and any("未定义" in err for err in errs)
    ok, errs = pe.validate_pine('//@version=6\nindicator("Bad")\nplot(close')
    assert ok is False and any("行" in err for err in errs)

    # evaluate 不抛异常：非法脚本 → {}；合法脚本空 bars → 各 plot 空数组。
    rows = _bars([1.0, 2.0])
    assert pe.evaluate_pine_indicator('//@version=6\nindicator("Bad")\nplot(unknown_name)', rows) == {}
    assert pe.evaluate_pine_indicator('//@version=6\nindicator("Bad")\nplot(close', rows) == {}
    assert pe.evaluate_pine_indicator("garbage", rows) == {}
    assert pe.evaluate_pine_indicator(SIMPLE_SCRIPT, []) == {"SMA": []}

    # normalize 仍通过 ValueError 报告非法代码。
    with pytest.raises(ValueError):
        pe.normalize_pine_indicator({"name": "Bad", "pine_code": '//@version=6\nindicator("Bad")\nplot(close'})

    # 解析器异常仍是回导的同一异常类型。
    with pytest.raises(pe.PineSyntaxError):
        pep._logical_lines('plot("unclosed)')
    prepared, parse_errors = pep._prepare_cached('//@version=6\nindicator("Bad")\nplot(unknown_name)')
    assert prepared is None and any("未定义" in err for err in parse_errors)
