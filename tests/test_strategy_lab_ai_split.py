# -*- coding: utf-8 -*-
"""策略实验室 / AI 自定义指标拆分回归：兼容回导、类身份与 offscreen 基本实例化。

拆分后 ``strategy_lab`` 继续对外暴露 ``StrategyLabPanel`` / ``StrategyLabDialog`` /
``AIAutoOptimizeDialog`` 以及被移动的纯 helper 名字；``ai_indicator_dialog`` 继续对外
暴露 ``AICustomIndicatorDialog`` 以及被移动的 helper 名字。本测试锁定这些兼容契约，
并确认新模块不会反向导入父模块形成循环。
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from tradingflow.native import (
    ai_errors,
    ai_indicator_dialog,
    ai_indicator_helpers,
    strategy_lab,
    strategy_lab_helpers,
    strategy_lab_panel,
    strategy_search,
)
from tradingflow.native.ai_indicator_dialog import AICustomIndicatorDialog
from tradingflow.native.bridge import shutdown_async
from tradingflow.native.strategy_lab import (
    AIAutoOptimizeDialog,
    StrategyLabDialog,
    StrategyLabPanel,
    apply_best_to_scheme,
)

ROOT = Path(__file__).resolve().parent.parent
NATIVE = ROOT / "tradingflow" / "native"

# 从 strategy_lab.py 移出的全部纯 helper / 常量（保持原名回导）。
STRATEGY_HELPER_EXPORTS = (
    "_MAX_REPLAY_EVENTS",
    "_METRICS",
    "_OBJECTIVES",
    "_SOURCES",
    "_TIMEFRAMES",
    "_canonical_hash",
    "_compact_json",
    "_dict",
    "_dialog_geometry",
    "_escape",
    "_expand_synthetic_ohlcv",
    "_flatten_params",
    "_fmt",
    "_fmt_time",
    "_leg_key",
    "_local_trials",
    "_metric_rows",
    "_metrics_dict",
    "_response_error",
    "_set_table",
    "apply_best_to_scheme",
)

# 从 ai_indicator_dialog.py 移出的全部纯 helper / 常量（保持原名回导）。
AI_HELPER_EXPORTS = (
    "KIND_LABELS",
    "_DRAWING_KIND_LABELS",
    "_safe_id_text",
    "basic_validate_spec",
    "community_to_custom_spec",
    "editor_drawing_summary",
    "local_pine_validate",
    "sanitize_error",
    "spec_engine",
    "unique_indicator_id",
)


def _defined_names(path: Path) -> set:
    """模块顶层定义的函数 / 类 / 常量名字（不含 import）。"""
    source = path.read_text(encoding="utf-8")
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    shutdown_async(timeout_ms=1000)
    app.processEvents()


@pytest.fixture(autouse=True)
def _clean_async():
    yield
    shutdown_async(timeout_ms=1000)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _pump(app, rounds: int = 4) -> None:
    for _ in range(rounds):
        app.processEvents()


def _scheme():
    return {
        "id": "split_demo",
        "name": "拆分回归方案",
        "timeframe": "15m",
        "symbols": ["BTC-USDT-SWAP"],
        "factors": [
            {
                "id": "ema_fast",
                "name": "EMA Fast",
                "kind": "builtin",
                "indicator": "ema",
                "params": {"period": 9},
                "enabled": True,
                "search_space": [{"param": "period", "min": 5, "max": 15, "step": 5, "values": [5, 10, 15]}],
            }
        ],
        "signals": {"long_entry": {"all": [{"left": "ema_fast", "op": ">", "right": 0}]}},
    }


class _Bridge:
    """面板 / 对话框构造所需的最小 bridge 替身。"""

    def schemes(self):
        return []

    def ai_settings(self):
        return {"configured": False}


def test_strategy_lab_reexports_moved_helpers_and_constants():
    assert set(STRATEGY_HELPER_EXPORTS) == _defined_names(NATIVE / "strategy_lab_helpers.py")
    for name in STRATEGY_HELPER_EXPORTS:
        assert hasattr(strategy_lab, name), name
        assert getattr(strategy_lab, name) is getattr(strategy_lab_helpers, name), name
    # 既有测试依赖的共享别名保持同一对象。
    assert strategy_lab._expand_values is strategy_search.expand_search_space_values
    assert strategy_lab._number is strategy_search.finite_number
    assert strategy_lab.extract_search_space is strategy_search.extract_search_space
    assert strategy_lab.estimate_combination_count is strategy_search.estimate_combination_count
    assert strategy_lab._ai_is_unconfigured is ai_errors.ai_is_unconfigured
    # 公开 __all__ 不变，确保 `from ... import *` 兼容。
    assert strategy_lab.__all__ == [
        "StrategyLabPanel",
        "StrategyLabDialog",
        "AIAutoOptimizeDialog",
        "extract_search_space",
        "apply_best_to_scheme",
    ]


def test_ai_indicator_dialog_reexports_moved_helpers_and_constants():
    assert set(AI_HELPER_EXPORTS) == _defined_names(NATIVE / "ai_indicator_helpers.py")
    for name in AI_HELPER_EXPORTS:
        assert hasattr(ai_indicator_dialog, name), name
        assert getattr(ai_indicator_dialog, name) is getattr(ai_indicator_helpers, name), name
    # 公开 __all__ 不变，确保 `from ... import *` 兼容。
    assert ai_indicator_dialog.__all__ == [
        "AICustomIndicatorDialog",
        "LOCAL_EXAMPLES",
        "DESC_EXAMPLES",
        "basic_validate_spec",
        "sanitize_error",
        "unique_indicator_id",
    ]


def test_moved_classes_keep_identity_and_module_boundaries():
    assert strategy_lab.StrategyLabPanel is StrategyLabPanel
    assert StrategyLabPanel is strategy_lab_panel.StrategyLabPanel
    assert StrategyLabPanel.__module__ == "tradingflow.native.strategy_lab_panel"

    for cls in (StrategyLabDialog, AIAutoOptimizeDialog):
        assert cls is getattr(strategy_lab, cls.__name__)
        assert cls.__module__ == "tradingflow.native.strategy_lab"

    assert AICustomIndicatorDialog is ai_indicator_dialog.AICustomIndicatorDialog
    assert AICustomIndicatorDialog.__module__ == "tradingflow.native.ai_indicator_dialog"
    assert not hasattr(ai_indicator_helpers, "AICustomIndicatorDialog")
    assert not hasattr(strategy_lab_helpers, "StrategyLabPanel")

    # 面板模块不反向导入父模块；保留在 strategy_lab 的 AI 对话框由父模块注入。
    assert strategy_lab_panel._AI_AUTO_OPTIMIZE_DIALOG is AIAutoOptimizeDialog


@pytest.mark.parametrize(
    "filename,parent",
    [
        ("strategy_lab_helpers.py", "strategy_lab"),
        ("strategy_lab_panel.py", "strategy_lab"),
        ("ai_indicator_helpers.py", "ai_indicator_dialog"),
    ],
)
def test_new_modules_do_not_import_parent_modules(filename, parent):
    source = (NATIVE / filename).read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            names = [node.module or ""] + [alias.name for alias in node.names]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        assert all(name.split(".")[-1] != parent for name in names), (filename, names)
    assert "from .%s import" % parent not in source


def test_moved_helpers_keep_behavior():
    scheme = _scheme()
    best = {"params": {"ema_fast": {"period": 10}}}
    applied = apply_best_to_scheme(scheme, best)
    assert applied is not None
    assert applied["id"] == "split_demo"
    assert applied["factors"][0]["params"]["period"] == 10
    assert scheme["factors"][0]["params"]["period"] == 9

    assert strategy_lab_helpers._dict({"a": 1}) == {"a": 1}
    assert strategy_lab_helpers._dict(None) == {}
    assert strategy_lab_helpers._canonical_hash({"b": 1, "a": 2}) == strategy_lab_helpers._canonical_hash({"a": 2, "b": 1})
    assert strategy_lab_helpers._escape("a&<b>") == "a&amp;&lt;b&gt;"

    ok, message = ai_indicator_helpers.basic_validate_spec(
        {"name": "EMA9", "kind": "overlay", "formulas": [{"name": "EMA9", "expr": "ema(close,9)"}]}
    )
    assert (ok, message) == (True, "")
    bad_ok, bad_message = ai_indicator_helpers.basic_validate_spec({"name": "", "kind": "overlay", "formulas": []})
    assert bad_ok is False and "名称" in bad_message
    assert ai_indicator_helpers.sanitize_error("https://example.com/path?token=abc") == "[已隐藏链接]"
    assert ai_indicator_helpers.unique_indicator_id("demo", ["demo", "demo_2"]) == "demo_3"


def test_offscreen_strategy_lab_panel_and_dialog_instantiation(qt_app):
    bridge = _Bridge()
    panel = StrategyLabPanel(bridge, _scheme())
    try:
        assert panel.objectName() == "strategyLabPanel"
        assert isinstance(panel, strategy_lab_panel.StrategyLabPanel)
        assert [panel.tabs.tabText(index) for index in range(panel.tabs.count())] == [
            "参数寻优",
            "前向验证",
            "组合/多腿回测",
            "逐笔/订单流回放",
        ]
        assert panel.search_space_table.rowCount() == 1
        assert "预计组合 3 个" in panel.search_estimate_label.text()
        payload = panel.build_optimize_payload()
        assert payload["search_space"] == [{"factor_id": "ema_fast", "param": "period", "values": [5, 10, 15]}]
    finally:
        panel.shutdown()
        panel.deleteLater()
        _pump(qt_app)

    dialog = StrategyLabDialog(bridge, _scheme())
    try:
        assert dialog.objectName() == "strategyLabDialog"
        assert dialog.panel.objectName() == "strategyLabPanel"
        assert isinstance(dialog.panel, strategy_lab_panel.StrategyLabPanel)
    finally:
        dialog.close()
        dialog.deleteLater()
        _pump(qt_app)


def test_offscreen_ai_indicator_dialog_instantiation(qt_app):
    dialog = AICustomIndicatorDialog(_Bridge(), ui={})
    try:
        assert dialog.windowTitle() == "自定义指标"
        assert [dialog.tabs.tabText(index) for index in range(dialog.tabs.count())] == [
            "AI 生成 / 已添加",
            "社区指标库",
            "Pine / JSON 编辑器",
        ]
        assert dialog.count_label.text().startswith("已添加 0")
    finally:
        dialog.deleteLater()
        _pump(qt_app)
