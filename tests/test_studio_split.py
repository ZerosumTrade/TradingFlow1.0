"""策略工坊拆分回归测试：回导兼容、类身份与离屏基础实例化。"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QComboBox

from tradingflow.native import ai_errors, factor_edit_dialog, strategy_search, studio, studio_cards, studio_helpers, theme
from tradingflow.native.studio import (
    ConditionRow,
    ElidedLabel,
    FactorCard,
    FactorEditDialog,
    FactorFormulaLibraryCard,
    FactorLibraryCard,
    FactorStudioDialog,
    FormulaSparkline,
    JsonCodeEdit,
    SchemeCard,
    SignalGroupCard,
    _fill_factor_combo,
)

ROOT = Path(__file__).resolve().parent.parent

HELPER_EXPORTS = (
    "_dialog_geometry",
    "TIMEFRAMES",
    "SCHEME_ID_RE",
    "FACTOR_ID_RE",
    "SIGNAL_KEYS",
    "SIGNAL_GROUPS",
    "OP_ITEMS",
    "OP_LABELS",
    "ALL_OPS",
    "SIGNAL_LABELS",
    "ALL_SIGNAL_KEYS",
    "_DEFAULT_SYMBOLS",
    "_DRAFT_KEY",
    "_MAX_ERRORS",
    "_pretty",
    "_fmt_param",
    "_params_summary",
    "FORMULA_KIND",
    "FORMULA_AI_EXAMPLES",
    "FORMULA_GUIDE_REL",
    "FORMULA_RAW_TOKENS",
    "FORMULA_OPERATORS",
    "FORMULA_FUNCTION_TEMPLATES",
    "_is_formula_factor",
    "_formula_text",
    "_formula_one_line",
    "_factor_source",
    "_friendly_factor_ai_error",
    "_LIBRARY_FACTOR_KEYS",
    "_library_entry_factor",
    "_factor_definition_errors",
    "_factor_core_signature",
    "_unique_draft_factor_id",
    "_format_library_time",
    "_factor_source_display",
    "_factor_display",
    "_is_leaf",
    "_simple_parts",
    "_condition_is_simple",
    "_count_refs",
    "_count_all_refs",
    "_clean_factor_refs",
    "_remap_factor_refs",
    "_extract_errors",
    "_errors_from_info",
    "_normalized",
    "_repolish",
    "ElidedLabel",
    "_LineNumberArea",
    "JsonCodeEdit",
    "_fill_factor_combo",
)

CARD_EXPORTS = (
    "SchemeCard",
    "FactorCard",
    "ConditionRow",
    "SignalGroupCard",
    "FactorLibraryCard",
    "FormulaSparkline",
    "FactorFormulaLibraryCard",
)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()


def _factor():
    return {
        "id": "ema_fast",
        "name": "EMA Fast",
        "kind": "builtin",
        "indicator": "ema",
        "params": {"period": 9},
        "enabled": True,
    }


def _scheme():
    return {
        "schema_version": 1,
        "id": "split_demo",
        "name": "拆分验证方案",
        "description": "拆分回归测试",
        "enabled": True,
        "timeframe": "15m",
        "symbols": ["BTC-USDT-SWAP"],
        "tags": [],
        "factors": [_factor()],
        "signals": {"long_entry": {"all": [{"left": "ema_fast", "op": ">", "right": 0}]}},
    }


class _Controller:
    def __init__(self, scheme):
        self._scheme = scheme

    def list_schemes(self):
        return {"schemes": [self._scheme], "active_scheme_id": self._scheme["id"]}

    def get_symbols(self):
        return {"symbols": [{"symbol": "BTC-USDT-SWAP"}]}


class _Bridge:
    def __init__(self, scheme):
        self._scheme = scheme
        self.controller = _Controller(scheme)

    def get_ui(self):
        return {}

    def indicators(self):
        return [
            {
                "id": "ema",
                "name": "EMA",
                "kind": "builtin",
                "params": [{"name": "period", "type": "int", "default": 9, "min": 2, "max": 50, "step": 1}],
            }
        ]

    def scheme(self, scheme_id=None):
        return self._scheme

    def ai_settings(self):
        return {"configured": False}

    def list_factor_library(self):
        return {"factors": []}

    def list_factor_formulas(self):
        return {"formulas": []}

    def community_indicators(self, include_code=False):
        return {"indicators": []}


def test_studio_reexports_moved_helper_names():
    for name in HELPER_EXPORTS:
        assert hasattr(studio, name), f"studio 缺少回导名字: {name}"
        assert getattr(studio, name) is getattr(studio_helpers, name), name


def test_studio_reexports_moved_cards_and_dialog_identity():
    assert studio.FactorEditDialog is factor_edit_dialog.FactorEditDialog
    assert FactorEditDialog is factor_edit_dialog.FactorEditDialog
    assert FactorEditDialog.__module__ == "tradingflow.native.factor_edit_dialog"
    for name in CARD_EXPORTS:
        assert hasattr(studio, name), f"studio 缺少回导名字: {name}"
        assert getattr(studio, name) is getattr(studio_cards, name), name
        assert getattr(studio_cards, name).__module__ == "tradingflow.native.studio_cards"
    assert studio.ElidedLabel is studio_helpers.ElidedLabel
    assert studio.JsonCodeEdit is studio_helpers.JsonCodeEdit
    assert studio._fill_factor_combo is studio_helpers._fill_factor_combo
    assert FactorStudioDialog.__module__ == "tradingflow.native.studio"


def test_split_modules_do_not_import_studio():
    for filename in ("studio_helpers.py", "factor_edit_dialog.py", "studio_cards.py"):
        source = (ROOT / "tradingflow" / "native" / filename).read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                assert module not in ("studio", "tradingflow.native.studio"), filename
                assert not module.endswith(".studio"), filename
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in ("studio", "tradingflow.native.studio"), filename


def test_original_studio_imports_still_resolve():
    assert studio._expand_search_space_values is strategy_search.expand_search_space_values
    assert studio._factor_search_space_map is strategy_search.factor_search_space_map
    assert studio._ai_error_text is ai_errors.ai_error_text
    assert callable(studio._expand_search_space_values)


def test_factor_edit_dialog_instantiates_offscreen(qt_app):
    bridge = _Bridge(_scheme())
    dialog = FactorEditDialog(
        bridge.indicators(),
        [],
        factor=_factor(),
        bridge=bridge,
    )
    assert dialog.objectName() == "factorEditDialog"
    assert dialog.windowTitle() == "策略工坊 · 因子编辑器"
    assert dialog._param_rows
    dialog.close()


def test_cards_and_widgets_instantiate_offscreen(qt_app):
    palette = theme.palette({})
    factor = _factor()
    factors = [factor]

    scheme_card = SchemeCard({"id": "split_demo", "name": "拆分验证方案"}, is_active=True, palette=palette)
    assert scheme_card.objectName() == "schemeCard"
    assert scheme_card.name_lbl.fullText() == "拆分验证方案"

    factor_card = FactorCard(0, factor, None, 1, palette)
    assert factor_card.objectName() == "factorCard"
    assert factor_card.name_lbl.fullText() == "EMA Fast"
    assert factor_card.enabled_cb.isChecked()

    condition_row = ConditionRow(0, {"left": "ema_fast", "op": ">", "right": 0}, factors, palette)
    assert condition_row.left_combo.currentData() == "ema_fast"
    assert condition_row.value_spin.value() == 0.0

    signal_card = SignalGroupCard(
        "long_entry",
        "多头入场",
        "满足条件时开多 / 反手做多",
        "long",
        {"all": [{"left": "ema_fast", "op": ">", "right": 0}]},
        factors,
        palette,
    )
    assert signal_card.objectName() == "signalCard"
    assert len(signal_card.rows) == 1

    library_card = FactorLibraryCard(factor, palette=palette)
    assert library_card.objectName() == "factorLibraryCard"
    assert library_card.factor_id == "ema_fast"

    sparkline = FormulaSparkline(palette=palette)
    sparkline.set_values([1, 2, None, float("nan")])
    assert sparkline.objectName() == "formulaSparkline"
    assert sparkline.values == [1.0, 2.0, None, None]

    formula_card = FactorFormulaLibraryCard(
        {"id": "momentum", "name": "动能", "formula": "close - open", "category": "动量", "source": "user"},
        palette=palette,
    )
    assert formula_card.objectName() == "factorFormulaCard"
    assert formula_card.formula_id == "momentum"

    label = ElidedLabel("完整文本")
    assert label.fullText() == "完整文本"
    editor = JsonCodeEdit(palette)
    editor.setPlainText("{\n  \"ok\": true\n}")
    assert editor.blockCount() == 3
    assert editor.line_number_area_width() > 0

    combo = QComboBox()
    _fill_factor_combo(combo, factors, "ema_fast")
    assert combo.count() == 1
    assert combo.currentData() == "ema_fast"


def test_factor_studio_dialog_still_instantiates_offscreen(qt_app):
    bridge = _Bridge(_scheme())
    dialog = FactorStudioDialog(bridge, scheme_id="split_demo")
    assert dialog.objectName() == "factorStudio"
    assert dialog.windowTitle() == "策略工坊 · TradingFlow"
    assert dialog._editing_id == "split_demo"
    assert dialog._draft.get("id") == "split_demo"
    dialog._allow_close = True
    dialog.close()
