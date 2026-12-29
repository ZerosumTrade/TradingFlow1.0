"""Pine 完整引擎拆分回归：兼容回导、公开 API、简单求值与 request/strategy 基础。

拆分约定：
* 词法 / 语法 / 类型分析 → ``pine_parser``；
* 求值运行时 / TA / 绘图对象 / ``_FullRuntime`` → ``pine_runtime``；
* ``pine_full`` 保留公开入口并完整回导被移动的名字（含私有名）。
"""
from __future__ import annotations

import ast
import datetime
import inspect
import pathlib
import subprocess
import sys
import textwrap

import pytest

from tradingflow.indicators import pine_full as pf
from tradingflow.indicators import pine_parser as pp
from tradingflow.indicators import pine_runtime as pr

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDICATORS = ROOT / "tradingflow" / "indicators"

# pine_full 从 pine_parser / pine_runtime 回导的全部名字（含私有名）。
PARSER_REEXPORTS = """
Any COLOR_MAP Dict Iterable List Optional PALETTE PINE_MAX_BARS PINE_MAX_DEPTH PINE_MAX_HISTORY
PINE_MAX_INPUTS PINE_MAX_LINES PINE_MAX_NAME_LEN PINE_MAX_NODES PINE_MAX_PLOTS PINE_MAX_STATEMENTS
PINE_MAX_VARS PINE_TIME_BUDGET_SEC PINE_VERSION Sequence Tuple _ALERT_POSITIONAL _ALERT_VALUES
_ARRAY_METHODS _BARSTATE_VALUES _BGCOLOR_POSITIONAL _BOX_METHODS _BUILTIN_ARITY _BUILTIN_FUNCS
_BUILTIN_NAME_TYPES _BreakSignal _COLOR_NAMES _CONT_END_NAMES _CONT_END_OPS _CONT_START_NAMES
_CONT_START_OPS _ContinueSignal _DISPLAY_VALUES _DRAWING_KIND_ORDER _DRAWING_KIND_PLURAL
_DRAW_GETTER_TYPES _DRAW_KINDS _DRAW_METHODS _DRAW_POSITIONAL _EXTEND_VALUES _ExprParser _FORMAT_VALUES
_FullAnalyzer _FullSyntaxError _HEX_RE _INDICATOR_POSITIONAL _INPUT_POSITIONAL _LABEL_METHODS
_LABEL_STYLE_VALUES _LINE_METHODS _LINE_STYLE_VALUES _LOCATION_VALUES _MAP_METHODS _MATH_CONST_VALUES
_MAX_CALL_DEPTH _MAX_DRAWINGS_PER_KIND _MAX_LOOP_ITERS _MAX_STEPS _MISSING _MULTI_OPS _NAMED_COLORS
_NAMESPACES _NAMESPACE_ROOTS_EXTRA _NAME_RE _NS_CONST_TYPES _NS_STATIC _NUM_RE _PLOTSHAPE_POSITIONAL
_PLOT_POSITIONAL _POSITION_VALUES _Parser _REQUEST_CONSTANTS _ReturnSignal _RuntimeError _SCALE_VALUES
_SHAPE_VALUES _SIMPLE_NODES _SINGLE_OPS _SIZE_VALUES _STRATEGY_CONSTANTS _STRATEGY_FUNC_NAMES
_STRATEGY_POSITIONAL _STRATEGY_STATE _SYMINFO_VALUES _TEXT_ALIGN_VALUES _TIMEFRAME_VALUES _TYPE_NAMES
_TypeScope _XLOC_VALUES _build_logical_lines _depth_delta _derive_id _find_top_kw _find_top_op _fmt_rgba
_lex_physical _make_color_new _merge_types _mk_name _normalize_hex _parse_rgba _pure_chain
_read_type_spec _split_top_commas _stdlib _type_base _type_elem datetime hashlib lru_cache math re time
""".split()

RUNTIME_REEXPORTS = """
_Array _BUILTIN_NAMES_FOR_TF _Box _DEFAULT_LABEL_COLOR _DrawingBase _FullRuntime _Label _Line _Map
_Scope _Table _UDT _Var _as_color _as_text _as_truthy _as_x _as_y _chart_tf_seconds _infer_mintick
_int_cast _num _num_or_int _plot_num _round_half_away _ta_alma _ta_atr _ta_barssince _ta_bb _ta_cci
_ta_change _ta_cmo _ta_cum _ta_ema _ta_highest _ta_highestbars _ta_lowest _ta_lowestbars _ta_macd
_ta_mfi _ta_mom _ta_nvi_pvi _ta_pivot _ta_rma _ta_roc _ta_rsi _ta_sma _ta_stdev _ta_supertrend _ta_swma
_ta_tr _ta_valuewhen _ta_volume_cum _ta_vwma _ta_wma _ta_wpr _tf_period_info _valid_num
""".split()


def code(text: str) -> str:
    return textwrap.dedent(text).strip() + "\n"


def bars(closes=None):
    closes = closes if closes is not None else [100.0, 101.0, 102.0, 103.0]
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


SIMPLE_SCRIPT = code('''
    //@version=6
    indicator("Split SMA", overlay=true)
    fast = ta.sma(close, 2)
    plot(fast, title="SMA")
''')


# ---------------------------------------------------------------------------
# 回导 / 模块边界
# ---------------------------------------------------------------------------
def test_pine_full_reexports_every_parser_name():
    assert len(PARSER_REEXPORTS) == 118
    for name in PARSER_REEXPORTS:
        assert hasattr(pf, name), name
        assert getattr(pf, name) is getattr(pp, name), name


def test_pine_full_reexports_every_runtime_name():
    assert len(RUNTIME_REEXPORTS) == 58
    for name in RUNTIME_REEXPORTS:
        assert hasattr(pf, name), name
        assert getattr(pf, name) is getattr(pr, name), name


def test_key_compatibility_identities():
    # pine_strategy.py 直接依赖的四个名字
    for name in ("_FullRuntime", "_full_code_of", "_normalize_bars", "prepare_full"):
        assert hasattr(pf, name), name
    assert pf._FullRuntime is pr._FullRuntime
    assert pf._full_code_of.__module__ == "tradingflow.indicators.pine_full"
    assert pf._normalize_bars.__module__ == "tradingflow.indicators.pine_full"
    assert pf.prepare_full.__module__ == "tradingflow.indicators.pine_full"
    # 词法 / 语法 / 类型分析
    assert pf._FullAnalyzer is pp._FullAnalyzer
    assert pf._ExprParser is pp._ExprParser
    assert pf._Parser is pp._Parser
    assert pf._TypeScope is pp._TypeScope
    assert pf._lex_physical is pp._lex_physical
    assert pf._build_logical_lines is pp._build_logical_lines
    assert pf._FullAnalyzer.__module__ == "tradingflow.indicators.pine_parser"
    # 公共异常 / 信号 / 哨兵必须是同一对象，跨模块 except 才有效
    for name in ("_FullSyntaxError", "_RuntimeError", "_BreakSignal", "_ContinueSignal",
                 "_ReturnSignal", "_MISSING"):
        assert getattr(pf, name) is getattr(pp, name), name
    # 运行时 / TA / 绘图对象
    assert pf._FullRuntime.__module__ == "tradingflow.indicators.pine_runtime"
    assert pf._ta_sma is pr._ta_sma
    assert pf._ta_supertrend is pr._ta_supertrend
    assert pf._Label is pr._Label
    assert pf._infer_mintick is pr._infer_mintick
    assert pf._chart_tf_seconds is pr._chart_tf_seconds


def test_new_modules_do_not_import_pine_full():
    for path in (INDICATORS / "pine_parser.py", INDICATORS / "pine_runtime.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.module != "pine_full", path.name
                assert not (node.module or "").endswith(".pine_full"), path.name
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "pine_full", path.name
                    assert not alias.name.endswith(".pine_full"), path.name


def test_parser_and_runtime_import_cleanly_without_pine_full():
    # 独立子进程验证导入顺序：新模块不能把 pine_full 拉进来（无循环导入）。
    probes = [
        "import tradingflow.indicators.pine_parser as p; "
        "assert 'tradingflow.indicators.pine_full' not in __import__('sys').modules; "
        "assert p._FullAnalyzer is not None",
        "import tradingflow.indicators.pine_runtime as r; "
        "assert 'tradingflow.indicators.pine_full' not in __import__('sys').modules; "
        "import tradingflow.indicators.pine_full as f; "
        "assert f._FullRuntime is r._FullRuntime",
    ]
    for probe in probes:
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(ROOT), capture_output=True, text=True, timeout=120,
        )
        assert proc.returncode == 0, proc.stderr or proc.stdout


# ---------------------------------------------------------------------------
# 公开 API：清单、签名、行为
# ---------------------------------------------------------------------------
def test_public_all_and_entry_points_stay_in_pine_full():
    assert pf.__all__ == [
        "is_extended_script", "prepare_full", "validate_full", "normalize_full", "evaluate_full",
        "evaluate_strategy", "compatibility_report",
    ]
    for name in ("prepare_full", "validate_full", "normalize_full", "evaluate_full",
                 "evaluate_strategy", "compatibility_report", "is_extended_script",
                 "_normalize_bars", "_full_code_of", "_prepare_full_cached"):
        fn = getattr(pf, name)
        assert callable(fn), name
        assert fn.__module__ == "tradingflow.indicators.pine_full", name


EXPECTED_SIGNATURES = {
    "prepare_full": "(code: 'str') -> 'Tuple[Optional[Dict[str, Any]], List[str]]'",
    "validate_full": "(code_or_spec: 'Any') -> 'Tuple[bool, List[str]]'",
    "normalize_full": "(spec: 'Any') -> 'Dict[str, Any]'",
    "evaluate_full": (
        "(spec_or_code: 'Any', bars: 'Any', input_values: 'Optional[Sequence[Any]]' = None, "
        "*, strict: 'bool' = False) -> 'Dict[str, Any]'"
    ),
    "evaluate_strategy": (
        "(spec_or_code: 'Any', bars: 'Any', input_values: 'Optional[Sequence[Any]]' = None, "
        "*, mintick: 'Optional[float]' = None) -> 'Dict[str, Any]'"
    ),
    "compatibility_report": "() -> 'str'",
    "is_extended_script": "(code: 'str') -> 'bool'",
    "_normalize_bars": (
        "(bars: 'Any') -> 'Tuple[Optional[Dict[str, List[Optional[float]]]], int, "
        "Optional[float]]'"
    ),
    "_full_code_of": "(spec_or_code: 'Any') -> 'str'",
    "_prepare_full_cached": (
        "(code: 'str') -> 'Tuple[Optional[Dict[str, Any]], Tuple[str, ...]]'"
    ),
}


@pytest.mark.parametrize("name,expected", sorted(EXPECTED_SIGNATURES.items()))
def test_public_signatures_unchanged(name, expected):
    assert str(inspect.signature(getattr(pf, name))) == expected


def test_simple_script_prepare_validate_evaluate_normalize():
    data = bars()
    prepared, errors = pf.prepare_full(SIMPLE_SCRIPT)
    assert errors == [] and prepared is not None
    assert prepared["code"] == SIMPLE_SCRIPT
    assert [plot["title"] for plot in prepared["plots"]] == ["SMA"]
    # 缓存与 lru_cache 仍由 pine_full 持有
    assert pf.prepare_full(SIMPLE_SCRIPT)[0] is prepared
    assert pf._prepare_full_cached.cache_info().maxsize == 64

    ok, errs = pf.validate_full(SIMPLE_SCRIPT)
    assert ok is True and errs == []

    out = pf.evaluate_full(SIMPLE_SCRIPT, data, strict=True)
    assert out["series"]["SMA"] == [None, 100.5, 101.5, 102.5]
    assert out["meta"]["bars"] == len(data)

    spec = pf.normalize_full(SIMPLE_SCRIPT)
    assert spec["engine"] == "pine"
    assert spec["name"] == "Split SMA"
    assert spec["id"] == "split_sma"
    assert spec["pine_code"] == SIMPLE_SCRIPT.strip()
    assert [formula["name"] for formula in spec["formulas"]] == ["SMA"]
    assert spec["has_drawings"] is False
    assert spec["drawing_kinds"] == []


def test_validation_errors_and_dispatch_helpers_still_work():
    ok, errors = pf.validate_full('//@version=6\nindicator("NoPlot")\n')
    assert ok is False
    assert any("plot" in error for error in errors)

    assert pf.is_extended_script('//@version=6\nindicator("Old")\nplot(close)\n') is False
    assert pf.is_extended_script(
        '//@version=6\nindicator("New")\nfor i = 0 to 2\n    plot(close)\n'
    ) is True

    assert pf.validate_full("")[0] is False
    assert pf.evaluate_full("//@version=6\nindicator(\"Bad\")\nplot(unknown_name)\n", bars()) == {}
    with pytest.raises(ValueError):
        pf.evaluate_full("//@version=6\nindicator(\"Bad\")\nplot(unknown_name)\n", bars(), strict=True)


def test_compatibility_report_uses_pine_stdlib():
    report = pf.compatibility_report()
    assert isinstance(report, str) and report.strip()
    assert "ta.sma" in report or "sma" in report


# ---------------------------------------------------------------------------
# request.security / strategy 基础（经 pine_full 公开入口 + 拆分后的运行时）
# ---------------------------------------------------------------------------
BASE = int(datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc).timestamp() * 1000)
DAY = 86_400_000


def test_request_security_basic():
    script = code('''
        //@version=6
        indicator("Split Request")
        plot(request.security("AAA", "D", close), title="R")
    ''')
    spec = {
        "pine_code": script,
        "request_data": {
            "AAA": {
                "D": [
                    {"time": BASE, "open": 90, "high": 105, "low": 89, "close": 100, "volume": 10},
                    {"time": BASE + DAY, "open": 100, "high": 110, "low": 95, "close": 108, "volume": 12},
                    {"time": BASE + 2 * DAY, "open": 108, "high": 115, "low": 107, "close": 112, "volume": 14},
                ]
            }
        },
    }
    rows = [
        {"time": BASE + DAY - 300_000, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 10},
        {"time": BASE + DAY, "open": 101, "high": 102, "low": 100, "close": 101, "volume": 10},
        {"time": BASE + DAY + 300_000, "open": 102, "high": 103, "low": 101, "close": 102, "volume": 10},
    ]
    ok, errors = pf.validate_full(spec)
    assert ok is True, errors
    assert pf.prepare_full(script)[0]["request_calls"] == 1
    out = pf.evaluate_full(spec, rows, strict=True)
    # 23:55 尚无已收盘日线；00:00 起只能看到第一个已收盘日线。
    assert out["series"]["R"] == [None, 100.0, 100.0]


def test_strategy_basic():
    script = code('''
        //@version=6
        strategy("Split Strategy", overlay=true, initial_capital=1000, default_qty=2,
                 commission_value=0, slippage=0)
        if bar_index == 1
            strategy.entry("L", strategy.long)
        if bar_index == 3
            strategy.close("L")
        plot(strategy.equity, title="Equity")
    ''')
    rows = bars([100.0] * 6)
    result = pf.evaluate_strategy(script, rows, mintick=0.01)
    assert len(result["trades"]) == 1
    trade = result["trades"][0]
    assert trade["entry_bar_index"] == 2
    assert trade["exit_bar_index"] == 4
    assert trade["qty"] == 2.0
    assert trade["pnl"] == 0.0
    assert result["final_equity"] == 1000.0
    assert len(result["equity_curve"]) == len(rows)

    # evaluate_full 走同一 _FullRuntime，并返回策略 artifacts（兼容旧行为）
    artifacts = pf.evaluate_full(script, rows, strict=True)
    assert artifacts["strategy"]["engine"] == "tradingflow_pine_strategy"
    assert artifacts["metrics"]["total_trades"] == 1
    assert artifacts["trades"][0]["entry_bar_index"] == 2
