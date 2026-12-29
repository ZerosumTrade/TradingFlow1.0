# -*- coding: utf-8 -*-
"""ai_studio.py 功能拆分回归：回导身份、单向依赖、独立 import、monkeypatch 兼容。"""
from __future__ import annotations

import ast
import inspect
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tradingflow.services import (
    ai_analysis,
    ai_studio,
    ai_studio_helpers,
    ai_studio_prompts,
    strategy_ai,
)

ROOT = Path(__file__).resolve().parents[1]

PUBLIC_ENTRIES = (
    "generate_custom_indicator",
    "generate_factor",
    "optimize_scheme",
    "auto_optimize_scheme",
)

# strategy_ai.py 顶层的 ``from .ai_studio import (...)`` 名单（硬约束）。
STRATEGY_AI_IMPORTS = (
    "DEMO_MODEL",
    "DEMO_WARNING",
    "STUDIO_MAX_ATTEMPTS",
    "STUDIO_MAX_INSTRUCTION_CHARS",
    "STUDIO_MAX_WARNINGS",
    "_SCHEME_OPT_SYSTEM_PROMPT",
    "_ai_cfg_or_error",
    "_call_chat",
    "_digest_backtest",
    "_errors_feedback",
    "_indicator_meta",
    "_log",
    "_max_tokens",
    "_parse_optimized",
    "_short",
)


def _defined_top_level_names(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
    return names


def _imported_targets(path: Path) -> list:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    targets = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                targets.append(node.module)
            targets.extend(alias.name for alias in node.names)
    return targets


# ===========================================================================
# 回导身份 / 兼容常量
# ===========================================================================
def test_helper_reexports_have_identity():
    missing = [name for name in ai_studio_helpers.__all__ if not hasattr(ai_studio, name)]
    assert missing == []
    mismatched = [
        name
        for name in ai_studio_helpers.__all__
        if getattr(ai_studio, name) is not getattr(ai_studio_helpers, name)
    ]
    assert mismatched == []


def test_prompt_reexports_have_identity():
    for name in ai_studio_prompts.__all__:
        assert getattr(ai_studio, name) is getattr(ai_studio_prompts, name), name


def test_ai_analysis_transport_identity():
    assert ai_studio._post_chat is ai_analysis._post_chat
    assert ai_studio._effective is ai_analysis._effective
    assert ai_studio_helpers._post_chat is ai_analysis._post_chat
    assert ai_studio_helpers._effective is ai_analysis._effective


def test_issued_ids_shared_between_namespaces():
    assert ai_studio._ISSUED_IDS is ai_studio_helpers._ISSUED_IDS
    ai_studio._ISSUED_IDS.clear()
    try:
        ai_studio_helpers._ISSUED_IDS.add("split_probe_id")
        assert "split_probe_id" in ai_studio._ISSUED_IDS
    finally:
        ai_studio._ISSUED_IDS.clear()


def test_compat_constants_and_public_all_unchanged():
    assert ai_studio.__all__ == [
        "generate_custom_indicator",
        "generate_factor",
        "optimize_scheme",
        "auto_optimize_scheme",
        "STUDIO_MAX_ATTEMPTS",
        "STUDIO_MAX_CHANGES",
        "STUDIO_MAX_SUMMARY_CHARS",
    ]
    assert ai_studio.DEMO_MODEL == "local-demo"
    assert ai_studio.DEMO_WARNING == "本地演示生成（非真实 AI 模型）；配置 设置→智能体 API 后可获得真实 AI 结果"
    assert ai_studio.STUDIO_MAX_ATTEMPTS == 2
    assert ai_studio.STUDIO_MAX_CHANGES == 20
    assert ai_studio.STUDIO_MAX_SUMMARY_CHARS == 600
    assert ai_studio.STUDIO_MAX_WARNINGS == 12
    assert ai_studio.STUDIO_MAX_INSTRUCTION_CHARS == 500


# ===========================================================================
# 拆分边界 / 单向依赖 / 独立 import
# ===========================================================================
def test_public_entries_stay_defined_in_ai_studio():
    defined = _defined_top_level_names(Path(ai_studio.__file__))
    moved = set(ai_studio_helpers.__all__) | set(ai_studio_prompts.__all__)
    assert not (defined & moved)
    for name in PUBLIC_ENTRIES + ("__getattr__",):
        assert name in defined, name
    for name in PUBLIC_ENTRIES:
        fn = getattr(ai_studio, name)
        assert inspect.isfunction(fn)
        assert fn.__module__ == "tradingflow.services.ai_studio"
        assert not hasattr(ai_studio_helpers, name)


def test_helper_module_owns_all_exported_names():
    helper_defined = _defined_top_level_names(Path(ai_studio_helpers.__file__))
    assert set(ai_studio_helpers.__all__) <= helper_defined
    prompt_defined = _defined_top_level_names(Path(ai_studio_prompts.__file__))
    assert set(ai_studio_prompts.__all__) <= prompt_defined


def test_public_entry_signatures_preserved():
    sig = inspect.signature(ai_studio.generate_custom_indicator)
    assert list(sig.parameters) == ["config_dir", "payload", "chat_fn"]
    assert sig.parameters["chat_fn"].kind is inspect.Parameter.KEYWORD_ONLY
    for name in ("generate_factor", "optimize_scheme", "auto_optimize_scheme"):
        sig = inspect.signature(getattr(ai_studio, name))
        assert list(sig.parameters) == ["controller", "payload", "chat_fn"], name
        assert sig.parameters["chat_fn"].kind is inspect.Parameter.KEYWORD_ONLY, name


@pytest.mark.parametrize(
    "module_path",
    [Path(ai_studio_helpers.__file__), Path(ai_studio_prompts.__file__)],
)
def test_new_modules_do_not_import_ai_studio(module_path):
    targets = _imported_targets(module_path)
    bad = [target for target in targets if target.split(".")[-1] == "ai_studio"]
    assert bad == []


@pytest.mark.parametrize(
    "module_name",
    [
        "tradingflow.services.ai_studio_helpers",
        "tradingflow.services.ai_studio_prompts",
    ],
)
def test_new_modules_import_independently(module_name):
    code = (
        "import importlib, sys\n"
        "module = importlib.import_module(%r)\n"
        "assert 'tradingflow.services.ai_studio' not in sys.modules\n"
        "assert module.__name__ == %r\n" % (module_name, module_name)
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr


# ===========================================================================
# strategy_ai 兼容导入
# ===========================================================================
def test_strategy_ai_imports_resolve_to_ai_studio_identity():
    for name in STRATEGY_AI_IMPORTS:
        assert getattr(strategy_ai, name) is getattr(ai_studio, name), name
    assert strategy_ai._ai_studio is ai_studio

    tree = ast.parse(Path(strategy_ai.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "ai_studio":
            imported.update(alias.name for alias in node.names)
    assert imported == set(STRATEGY_AI_IMPORTS)


def test_auto_optimize_compat_entry_and_lazy_constants(monkeypatch):
    assert ai_studio.STUDIO_AUTO_MAX_ROUNDS == strategy_ai.STUDIO_AUTO_MAX_ROUNDS
    assert ai_studio.STUDIO_AUTO_MAX_TOP_N == strategy_ai.STUDIO_AUTO_MAX_TOP_N
    assert not hasattr(ai_studio, "_auto_candidates")
    assert not hasattr(ai_studio, "_auto_request_proposal")
    with pytest.raises(AttributeError):
        getattr(ai_studio, "_not_a_real_studio_attr")

    calls = []

    def fake(controller, payload, *, chat_fn=None):
        calls.append((controller, payload, chat_fn))
        return {"ok": True, "wrapper": True}

    with monkeypatch.context() as m:
        m.setattr(strategy_ai, "auto_optimize_scheme", fake)
        assert ai_studio.auto_optimize_scheme(
            "ctrl", {"scheme_id": "x"}, chat_fn="chat"
        ) == {"ok": True, "wrapper": True}
    assert calls == [("ctrl", {"scheme_id": "x"}, "chat")]


# ===========================================================================
# monkeypatch 兼容（ai_studio 命名空间 → helper 内部调用）
# ===========================================================================
def test_monkeypatch_post_chat_on_ai_studio_affects_default_path(tmp_path, monkeypatch):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "ai.local.json").write_text(
        json.dumps(
            {
                "base_url": "http://127.0.0.1:9/v1",
                "model": "mock-studio-model",
                "api_key": "STUDIO-FAKE-KEY",
                "timeout_sec": 7.0,
                "temperature": 0.25,
                "max_tokens": 900,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    calls = []

    def fake_post(cfg, messages, *, max_tokens, temperature, timeout_sec):
        calls.append(
            {
                "cfg": dict(cfg),
                "messages": list(messages),
                "max_tokens": max_tokens,
                "temperature": temperature,
                "timeout_sec": timeout_sec,
            }
        )
        payload = {
            "name": "拆分兼容指标",
            "kind": "oscillator",
            "description": "拆分兼容测试",
            "formulas": [{"name": "动量", "expr": "ema(close, 9) - ema(close, 21)"}],
        }
        return json.dumps(payload, ensure_ascii=False), {"total_tokens": 3}, "patched-model"

    orig_post = ai_studio._post_chat
    assert ai_studio_helpers._post_chat is orig_post
    try:
        with monkeypatch.context() as m:
            for env_name in (
                "TRADINGFLOW_AI_API_KEY",
                "TRADINGFLOW_AI_BASE_URL",
                "TRADINGFLOW_AI_MODEL",
            ):
                m.delenv(env_name, raising=False)
            m.setattr(ai_studio, "_post_chat", fake_post)
            assert ai_studio_helpers._post_chat is fake_post
            res = ai_studio.generate_custom_indicator(
                config_dir, {"description": "生成一个动量指标"}
            )
            assert res["ok"] is True
            assert res["model"] == "patched-model"
            assert res["indicator"]["name"] == "拆分兼容指标"
            assert len(calls) == 1
            assert calls[0]["cfg"]["api_key"] == "STUDIO-FAKE-KEY"
            assert calls[0]["messages"][0]["content"] is ai_studio_prompts._INDICATOR_SYSTEM_PROMPT
        assert ai_studio._post_chat is orig_post
        assert ai_studio_helpers._post_chat is orig_post
    finally:
        ai_studio._ISSUED_IDS.clear()


def test_monkeypatch_helper_name_syncs_to_helpers_and_restores(monkeypatch):
    original_short = ai_studio._short

    def fake_short(text, limit):
        return "PATCHED"

    with monkeypatch.context() as m:
        m.setattr(ai_studio, "_short", fake_short)
        assert ai_studio_helpers._short is fake_short
        assert ai_studio._errors_feedback(["boom"]) == "- PATCHED"
        assert ai_studio_helpers._errors_feedback(["boom"]) == "- PATCHED"
    assert ai_studio._short is original_short
    assert ai_studio_helpers._short is original_short


def test_monkeypatch_constant_syncs_to_helpers(monkeypatch):
    original = ai_studio.STUDIO_MAX_ATTEMPTS
    with monkeypatch.context() as m:
        m.setattr(ai_studio, "STUDIO_MAX_ATTEMPTS", 7)
        assert ai_studio_helpers.STUDIO_MAX_ATTEMPTS == 7
    assert ai_studio.STUDIO_MAX_ATTEMPTS == original
    assert ai_studio_helpers.STUDIO_MAX_ATTEMPTS == original
