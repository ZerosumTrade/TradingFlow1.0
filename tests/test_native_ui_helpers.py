"""Native UI 共享纯函数与跨视图依赖回归测试。"""
from __future__ import annotations

import ast
import datetime as dt
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from tradingflow.native import ai_errors, backtest_view, strategy_lab, strategy_search, studio, studio_ai
from tradingflow.contracts import strategy as strategy_contract

ROOT = Path(__file__).resolve().parent.parent


def test_views_reuse_shared_search_and_ai_helpers():
    assert studio._expand_search_space_values is strategy_search.expand_search_space_values
    assert studio._factor_search_space_map is strategy_search.factor_search_space_map
    assert strategy_lab._expand_values is strategy_search.expand_search_space_values
    assert strategy_lab._number is strategy_search.finite_number
    assert strategy_lab.extract_search_space is strategy_search.extract_search_space
    assert strategy_lab.estimate_combination_count is strategy_search.estimate_combination_count
    assert studio._ai_error_text is ai_errors.ai_error_text
    assert studio_ai._ai_elapsed_text is ai_errors.ai_elapsed_text
    assert strategy_lab._ai_is_unconfigured is ai_errors.ai_is_unconfigured
    assert backtest_view._redact_sensitive is ai_errors.redact_sensitive
    assert backtest_view._sanitize_ai_markdown is ai_errors.sanitize_ai_markdown


def test_views_do_not_import_private_helpers_from_backtest_view():
    for name in ("studio.py", "studio_ai.py", "strategy_lab.py"):
        source = (ROOT / "tradingflow" / "native" / name).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if (node.module or "").endswith("backtest_view"):
                    assert all(not alias.name.startswith("_") for alias in node.names), name
        assert "backtest_view._" not in source, name


def test_shared_helper_modules_are_qt_and_view_independent():
    for name in ("strategy_search.py", "ai_errors.py"):
        source = (ROOT / "tradingflow" / "native" / name).read_text(encoding="utf-8")
        assert "PySide6" not in source
        assert "from .studio" not in source
        assert "from .strategy_lab" not in source
        assert "from .backtest_view" not in source


def test_search_space_expansion_boundaries_and_entry_payload():
    expand = strategy_search.expand_search_space_values
    assert expand(5, 15, 5, integer=True) == [5, 10, 15]
    assert expand(0.1, 0.3, 0.1) == [0.1, 0.2, 0.3]
    assert expand(1, 100, 1, integer=True) == list(range(1, 101))
    assert strategy_search.MAX_SEARCH_VALUES == strategy_contract.MAX_SEARCH_SPACE_VALUES
    assert expand(2, 6, 2, integer=True) == strategy_contract.expand_search_space_values(2, 6, 2, integer=True)
    assert strategy_search.build_search_space_entry("period", "6", "18", "6", integer=True) == {
        "param": "period",
        "min": 6,
        "max": 18,
        "step": 6,
        "values": [6, 12, 18],
    }


@pytest.mark.parametrize(
    "args,kwargs,match",
    [
        ((None, 5, 1), {}, "最小值"),
        ((float("nan"), 5, 1), {}, "最小值"),
        ((True, 5, 1), {}, "最小值"),
        ((1, 5, None), {}, "步长"),
        ((1, 5, 0), {}, "步长"),
        ((5, 1, 1), {}, "不能大于"),
        ((1, 5, 0.5), {"integer": True}, "必须为整数"),
        ((1, 101, 1), {"integer": True}, "最多"),
    ],
)
def test_search_space_rejects_invalid_ranges(args, kwargs, match):
    with pytest.raises(ValueError, match=match):
        strategy_search.expand_search_space_values(*args, **kwargs)


def test_factor_search_space_normalization_is_shared_and_copied():
    factor = {
        "search_space": {
            "period": {"min": 5, "max": 15, "step": 5},
            "gain": [0.1, 0.2],
        }
    }
    specs = strategy_search.factor_search_space_map(factor)
    assert specs == {
        "period": {"param": "period", "min": 5, "max": 15, "step": 5},
        "gain": {"param": "gain", "values": [0.1, 0.2]},
    }
    specs["period"]["min"] = 999
    assert factor["search_space"]["period"]["min"] == 5


def test_extract_search_space_supports_dict_specs_and_filters_invalid_values():
    scheme = {
        "factors": [
            {
                "id": "ema_fast",
                "params": {"period": 9},
                "search_space": {
                    "period": {"min": 5, "max": 15, "step": 5},
                    "gain": [0.1, None, float("nan"), True, 0.2],
                },
            }
        ]
    }
    entries, warnings = strategy_search.extract_search_space(scheme)
    assert entries == [
        {"factor_id": "ema_fast", "param": "period", "values": [5, 10, 15]},
        {"factor_id": "ema_fast", "param": "gain", "values": [0.1, 0.2]},
    ]
    assert warnings == []


def test_extract_search_space_keeps_legacy_warning_and_truncation_behavior():
    scheme = {
        "factors": [
            {"id": "bad", "params": {"period": 9}, "search_space": [{"param": "period", "min": 10, "max": 1, "step": 1}]},
            {"id": "many", "search_space": [{"param": "period", "values": list(range(101))}]},
        ]
    }
    entries, warnings = strategy_search.extract_search_space(scheme)
    assert entries == [{"factor_id": "many", "param": "period", "values": list(range(100))}]
    assert warnings == [
        "bad.period：寻优空间需要有效的最小值、最大值与正步长",
        "many.period：候选超过 100 个，已截断",
    ]


def test_estimate_combination_count_matches_ui_semantics():
    assert strategy_search.estimate_combination_count([]) == 1
    assert strategy_search.estimate_combination_count([
        {"values": [1, 2, 3]},
        {"values": [0.1, 0.2, 0.3, 0.4]},
    ]) == 12
    assert strategy_search.estimate_combination_count([{"values": []}, None, {"values": [1, 2]}]) == 2


def test_ai_error_code_unconfigured_detection_and_redaction():
    assert ai_errors.ai_error_code({"details": {"code": "AI_TIMEOUT"}}) == "AI_TIMEOUT"
    assert ai_errors.ai_is_unconfigured("failed", {"code": "AI_CONFIG_MISSING"}) is True
    assert ai_errors.ai_is_unconfigured("No API key configured", {}) is True
    assert ai_errors.ai_is_unconfigured("尚未配置智能体 API", {}) is True
    assert ai_errors.ai_is_unconfigured("network failed", {"code": "AI_REQUEST_FAILED"}) is False
    assert ai_errors.redact_sensitive("sk-abcdefghijkl token=abc Bearer abcdefghij") == "sk-*** token=*** Bearer ***"


def test_ai_error_text_preserves_friendly_defaults_and_hides_secrets():
    timeout = ai_errors.AI_ERROR_DEFAULTS["AI_TIMEOUT"]
    assert ai_errors.ai_error_text("", {"code": "AI_TIMEOUT"}) == timeout
    assert ai_errors.ai_error_text("request timed out", {"code": "AI_TIMEOUT"}) == timeout + "（request timed out）"
    assert ai_errors.ai_error_text("网络连接失败", {}) == "网络连接失败"
    assert ai_errors.ai_error_text("ValueError", {}) == "AI 分析请求失败，请稍后重试。"
    text = ai_errors.ai_error_text("failed token=topsecret", {"code": "AI_REQUEST_FAILED"})
    assert "topsecret" not in text and "token=***" in text


@pytest.mark.parametrize(
    "value,expected",
    [
        (250, "250 ms"),
        (999.6, "1000 ms"),
        (1000, "1.00 s"),
        (1500, "1.50 s"),
        (-1, "—"),
        (float("nan"), "—"),
        (float("inf"), "—"),
        ("bad", "—"),
        (None, "—"),
    ],
)
def test_ai_elapsed_text(value, expected):
    assert ai_errors.ai_elapsed_text(value) == expected


def test_ai_generated_at_usage_markdown_and_filename_helpers():
    seconds = 1_700_000_000
    expected = dt.datetime.fromtimestamp(seconds).strftime("%Y-%m-%d %H:%M:%S")
    assert ai_errors.ai_generated_at_text(seconds) == expected
    assert ai_errors.ai_generated_at_text(seconds * 1000) == expected
    assert ai_errors.ai_generated_at_text("not-a-time") == "not-a-time"
    assert ai_errors.ai_generated_at_text(None) == "—"
    assert ai_errors.ai_usage_text({"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}) == "输入 3 · 输出 4 · 合计 7"
    assert ai_errors.sanitize_ai_markdown("ok<!--x--><script>alert(1)</script><img src='x'>![a](http://x)") == "ok"
    assert ai_errors.sanitize_ai_markdown("x" * 200_001).endswith("…（报告过长，已截断显示）")
    stamp = dt.datetime.fromtimestamp(seconds).strftime("%Y%m%d-%H%M%S")
    assert ai_errors.ai_report_filename({"scheme_name": "A/B:C"}, {"generated_at": seconds}) == "TradingFlow-AI-分析-A-B-C-%s.md" % stamp
