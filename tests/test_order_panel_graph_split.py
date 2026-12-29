"""Split-regression tests for order_panel.py and studio_graph.py.

Covers public/private re-exports, class identity, parent/child import
boundaries, pure-helper behavior and basic offscreen widget instantiation.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QLabel

from tradingflow.native import leverage_popup as leverage_popup_module
from tradingflow.native import order_panel as order_panel_module
from tradingflow.native import order_panel_helpers as order_panel_helpers_module
from tradingflow.native import studio_graph as studio_graph_module
from tradingflow.native import studio_graph_helpers as studio_graph_helpers_module
from tradingflow.native import studio_graph_widgets as studio_graph_widgets_module
from tradingflow.native.leverage_popup import LeveragePopup
from tradingflow.native.order_panel import (
    OrderPanel,
    _LEVERAGE_NOTE,
    _decimals_for_step,
    _lev_sanitize,
    _lev_text,
    _quick_leverages,
    _set_elided,
)
from tradingflow.native.studio_graph import (
    FactorRelationPopup,
    GraphNode,
    SignalGraphEditor,
    _GraphCanvas,
    _count_leaves,
    _count_ref,
    _fmt_number,
    _graph_formula_line,
    _graph_is_formula,
)

NATIVE_DIR = Path(__file__).resolve().parent.parent / "tradingflow" / "native"


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    # Do not quit the shared application: later test modules reuse it.


def _imported_module_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module)
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
    return names


def test_order_panel_reexports_all_moved_names():
    for name in (
        "_decimals_for_step",
        "_lev_text",
        "_set_elided",
        "_quick_leverages",
        "_lev_sanitize",
        "_LEVERAGE_NOTE",
    ):
        assert getattr(order_panel_module, name) is getattr(order_panel_helpers_module, name), name
    assert _LEVERAGE_NOTE is order_panel_helpers_module._LEVERAGE_NOTE
    assert order_panel_module.LeveragePopup is LeveragePopup
    assert order_panel_module.LeveragePopup is leverage_popup_module.LeveragePopup
    assert order_panel_module.OrderPanel is OrderPanel
    assert order_panel_module.LeveragePopup.__module__ == leverage_popup_module.__name__
    assert OrderPanel.__module__ == order_panel_module.__name__


def test_studio_graph_reexports_all_moved_names():
    for name in ("GraphNode", "_GraphCanvas", "FactorRelationPopup"):
        assert getattr(studio_graph_module, name) is getattr(studio_graph_widgets_module, name), name
    for name in (
        "_count_leaves",
        "_count_ref",
        "_fmt_number",
        "_graph_is_formula",
        "_graph_formula_line",
        "SIGNAL_KEYS",
        "SIGNAL_TITLES",
        "OP_ITEMS",
        "OP_LABELS",
        "ALL_OPS",
        "_OP_SYMBOL",
    ):
        assert getattr(studio_graph_module, name) is getattr(studio_graph_helpers_module, name), name
    assert studio_graph_module.GraphNode is GraphNode
    assert studio_graph_module._GraphCanvas is _GraphCanvas
    assert studio_graph_module.FactorRelationPopup is FactorRelationPopup
    assert studio_graph_module.SignalGraphEditor is SignalGraphEditor
    assert SignalGraphEditor.__module__ == studio_graph_module.__name__
    assert GraphNode.__module__ == studio_graph_widgets_module.__name__
    assert _GraphCanvas.__module__ == studio_graph_widgets_module.__name__
    assert FactorRelationPopup.__module__ == studio_graph_widgets_module.__name__


def test_extracted_modules_do_not_import_parents():
    forbidden = {
        "leverage_popup.py": "order_panel",
        "order_panel_helpers.py": "order_panel",
        "studio_graph_widgets.py": "studio_graph",
        "studio_graph_helpers.py": "studio_graph",
    }
    for filename, parent in forbidden.items():
        names = _imported_module_names(NATIVE_DIR / filename)
        bad = [name for name in names if name == parent or name.endswith("." + parent)]
        assert not bad, (filename, bad)


def test_order_panel_helpers_keep_behavior(qt_app):
    assert _decimals_for_step(0.01) == 2
    assert _decimals_for_step(0.5) == 1
    assert _decimals_for_step(1.0) == 0
    assert _decimals_for_step(0.0001) == 4

    assert _lev_text(3.0) == "3"
    assert _lev_text(2.5) == "2.5"
    assert _lev_text(100.0) == "100"
    assert _lev_text(0) == "—"
    assert _lev_text("bad") == "—"

    assert _quick_leverages(5) == [1, 2, 3, 5]
    assert _quick_leverages(30) == [1, 2, 3, 5, 10, 20, 25, 30]
    assert _quick_leverages("bad") == [1, 2, 3, 5]

    cleaned = _lev_sanitize(
        "failed https://api.example.com/v1?key=abc sk-abcdef1234 Authorization: Bearer abcd1234"
    )
    assert "api.example.com" not in cleaned
    assert "sk-abcdef1234" not in cleaned
    assert "Bearer abcd1234" not in cleaned
    assert "[已隐藏链接]" in cleaned

    label = QLabel()
    label.resize(80, 20)
    full = "a very long text that will certainly not fit in eighty pixels"
    _set_elided(label, full)
    assert label.property("fullText") == full
    assert label.toolTip() == full
    assert label.text() != full


def test_studio_graph_helpers_keep_behavior():
    condition = {
        "all": [
            {"left": "f1", "op": ">", "right": 2.0},
            {"not": {"left": "f2", "op": "<", "right": 3.0}},
            {"any": [{"left": "f1", "op": ">", "right": {"factor": "f1"}}]},
        ]
    }
    assert _count_leaves(condition) == 3
    assert _count_leaves({"any": []}) == 0
    assert _count_ref(condition, "f1") == 3
    assert _count_ref(condition, "f2") == 1

    assert _fmt_number(2.0) == "2"
    assert _fmt_number(2.5) == "2.5"
    assert _fmt_number("n/a") == "n/a"

    assert _graph_is_formula({"kind": "formula"}) is True
    assert _graph_is_formula({"kind": "builtin", "formula": "x"}) is True
    assert _graph_is_formula({"kind": "builtin"}) is False
    assert _graph_formula_line({"formula": "  ema(\n close, 9 )  "}) == "ema( close, 9 )"


def test_order_panel_and_leverage_popup_instantiate(qt_app):
    panel = OrderPanel(None)
    try:
        assert isinstance(panel, OrderPanel)
        assert panel.objectName() == "orderPanel"
        for signal_name in (
            "orderSucceeded",
            "toastRequested",
            "errorRequested",
            "refreshRequested",
            "resetRiskRequested",
            "riskSettingsRequested",
            "showBacktestRequested",
            "popoutRequested",
            "snapshotPatched",
        ):
            assert hasattr(panel, signal_name), signal_name
    finally:
        panel.close()

    popup = LeveragePopup({})
    try:
        assert isinstance(popup, order_panel_module.LeveragePopup)
        assert popup.objectName() == "leveragePopup"
        assert hasattr(popup, "leverageRequested")
        assert hasattr(popup, "closed")
        popup.configure(
            {
                "symbol": "BTC-USDT-SWAP",
                "display": "BTC/USDT",
                "max": 10,
                "current": 5,
                "editable": True,
                "options": [1, 2, 5, 10],
            }
        )
        assert sorted(popup.option_buttons) == [1, 2, 5, 10]
        assert popup.option_buttons[5].isChecked()
        assert popup.custom_spin.maximum() == 10

        requested: list[float] = []
        popup.leverageRequested.connect(requested.append)
        popup._choose(3)
        assert requested == [3.0]
    finally:
        popup.close()


def test_studio_graph_widgets_instantiate(qt_app):
    node = GraphNode("n1", "factor", w=120.0, h=40.0, factor_id="f1")
    assert node.rect.width() == 120.0
    assert node.rect.height() == 40.0
    assert node.factor_id == "f1"
    assert "n1" in repr(node)

    editor = SignalGraphEditor()
    try:
        assert isinstance(editor, SignalGraphEditor)
        assert isinstance(editor.canvas, _GraphCanvas)
        assert editor.canvas.objectName() == "graphCanvas"
        editor.load_data(
            {
                "id": "split_demo",
                "factors": [
                    {"id": "f1", "name": "F1", "kind": "builtin", "indicator": "ema", "params": {"period": 9}},
                    {"id": "f2", "name": "F2", "kind": "builtin", "indicator": "rsi", "params": {"period": 14}},
                ],
                "signals": {
                    "long_entry": {
                        "all": [
                            {"left": "f1", "op": ">", "right": 2.5},
                            {"left": "f2", "op": "<", "right": {"factor": "f1"}},
                        ]
                    },
                    "short_entry": {"not": {"left": "f1", "op": "<", "right": 1.0}},
                },
            },
            indicators=[{"id": "ema", "name": "EMA"}, {"id": "rsi", "name": "RSI"}],
        )
        assert editor._nodes
        assert any(item.kind == "factor" for item in editor._nodes)

        callbacks: list[tuple[str, str]] = []
        relation = FactorRelationPopup(
            editor,
            factor_ids=["f1", "f2"],
            factor_names=["F1", "F2"],
            signal_key="long_entry",
            on_compare=lambda op: callbacks.append(("compare", op)),
            on_group=lambda mode: callbacks.append(("group", mode)),
        )
        try:
            assert isinstance(relation, FactorRelationPopup)
            assert relation.objectName() == "factorRelationPopup"
            assert set(relation.relation_buttons) == {
                "cross_above",
                "cross_below",
                ">",
                ">=",
                "<",
                "<=",
            }
            assert set(relation.group_buttons) == {"all", "any"}
            assert relation.and_btn is not None
            assert relation.or_btn is not None
            assert relation.cancel_btn is not None
            relation._choose_compare(">", lambda op: callbacks.append(("compare", op)))
            relation._choose_group("all", lambda mode: callbacks.append(("group", mode)))
            assert callbacks == [("compare", ">"), ("group", "all")]
        finally:
            relation.close()
    finally:
        editor.close()
