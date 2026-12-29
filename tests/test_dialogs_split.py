"""Split-regression tests for dialogs.py, dialog_common.py and settings_dialog.py.

Covers public/private re-exports, class identity, the no-cycle import boundary
and basic offscreen SettingsDialog construction with a lightweight bridge stub.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QScrollArea

from tradingflow.native import dialog_common as dialog_common_module
from tradingflow.native import dialogs as dialogs_module
from tradingflow.native import settings_dialog as settings_dialog_module
from tradingflow.native.dialogs import (
    ArmDialog,
    AutoTradeDialog,
    ConfirmDialog,
    ErrorDialog,
    FavoritesDialog,
    HelpDialog,
    OrderConfirmDialog,
    SettingsDialog,
    confirm,
    show_error,
)

ROOT = Path(__file__).resolve().parent.parent
NATIVE_DIR = ROOT / "tradingflow" / "native"

COMMON_HELPER_NAMES = (
    "_soft",
    "_dialog_style",
    "_dialog_geometry",
    "_scroll_dialog_content",
    "_header",
    "_notice",
    "_info_grid",
    "_footer_row",
    "_set_error_label",
)

RETAINED_DIALOG_NAMES = (
    "ErrorDialog",
    "ArmDialog",
    "AutoTradeDialog",
    "OrderConfirmDialog",
    "FavoritesDialog",
    "HelpDialog",
)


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


def test_common_helpers_are_reexported_with_same_identity():
    for name in COMMON_HELPER_NAMES:
        assert hasattr(dialog_common_module, name), name
        assert hasattr(dialogs_module, name), name
        assert getattr(dialogs_module, name) is getattr(dialog_common_module, name), name


def test_confirm_dialog_and_confirm_are_reexported_with_same_identity():
    # ConfirmDialog is needed by both FavoritesDialog (dialogs.py) and
    # SettingsDialog (settings_dialog.py); it lives in dialog_common.py so the
    # extracted modules never have to import dialogs.py.
    assert ConfirmDialog is dialog_common_module.ConfirmDialog
    assert dialogs_module.ConfirmDialog is dialog_common_module.ConfirmDialog
    assert confirm is dialog_common_module.confirm
    assert dialogs_module.confirm is dialog_common_module.confirm
    assert dialogs_module.ConfirmDialog.__module__ == "tradingflow.native.dialog_common"


def test_settings_dialog_and_hotkey_meta_are_reexported_with_same_identity():
    assert SettingsDialog is settings_dialog_module.SettingsDialog
    assert dialogs_module.SettingsDialog is settings_dialog_module.SettingsDialog
    assert SettingsDialog.__module__ == "tradingflow.native.settings_dialog"
    assert dialogs_module.HOTKEY_META is settings_dialog_module.HOTKEY_META
    assert isinstance(settings_dialog_module.HOTKEY_META, list)


def test_retained_dialog_classes_stay_defined_in_dialogs():
    imported = {
        "ErrorDialog": ErrorDialog,
        "ArmDialog": ArmDialog,
        "AutoTradeDialog": AutoTradeDialog,
        "OrderConfirmDialog": OrderConfirmDialog,
        "FavoritesDialog": FavoritesDialog,
        "HelpDialog": HelpDialog,
    }
    for name in RETAINED_DIALOG_NAMES:
        cls = getattr(dialogs_module, name)
        assert cls is not None, name
        assert getattr(dialogs_module, name) is imported[name], name
        assert cls.__module__ == "tradingflow.native.dialogs", name
    assert callable(show_error)
    assert show_error.__module__ == "tradingflow.native.dialogs"
    for name in ("ConfirmDialog", "ErrorDialog", "ArmDialog", "AutoTradeDialog", "OrderConfirmDialog", "FavoritesDialog", "SettingsDialog", "HelpDialog", "confirm", "show_error", "HOTKEY_META"):
        assert name in dialogs_module.__all__, name


def test_extracted_modules_do_not_import_dialogs():
    for filename in ("dialog_common.py", "settings_dialog.py"):
        names = _imported_module_names(NATIVE_DIR / filename)
        bad = [name for name in names if name == "dialogs" or name.endswith(".dialogs")]
        assert not bad, (filename, bad)


def test_settings_dialog_imports_without_loading_dialogs():
    code = (
        "import sys\n"
        "import tradingflow.native.settings_dialog as module\n"
        "loaded = sorted(name for name in sys.modules if name == 'tradingflow.native.dialogs' or name.endswith('.dialogs'))\n"
        "assert not loaded, loaded\n"
        "assert module.SettingsDialog.__module__ == 'tradingflow.native.settings_dialog'\n"
    )
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


class _StubBridge:
    """Minimal synchronous bridge surface touched while building SettingsDialog."""

    def __init__(self):
        self.calls: list[str] = []

    def exchange_settings(self):
        self.calls.append("exchange_settings")
        return {"adapter": "paper", "environment": "simulated", "configured": True}

    def ai_settings(self):
        self.calls.append("ai_settings")
        return {
            "configured": False,
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
        }

    def paths_public(self):
        self.calls.append("paths_public")
        return {"data_dir": "data", "config_dir": "config", "logs_dir": "logs"}

    def get_risk_settings(self):
        self.calls.append("get_risk_settings")
        return {"settings": {}, "locked": False}


def _stub_ui():
    return {
        "chart": {
            "show_ma": True,
            "show_volume": True,
            "volume_overlay": False,
            "show_grid": True,
            "fullscreen_reminder": True,
            "ma_periods": [5, 10, 20],
            "default_timeframe": "15m",
            "history_bars": 420,
        },
        "order": {
            "default_lots": 1.0,
            "default_order_type": "market",
            "quick_lots": [0.5, 1, 2, 5],
        },
        "hotkeys": {
            "reset_view": "R",
            "refresh": "F5",
            "open_studio": "G",
            "toggle_depth": "D",
            "open_settings": "S",
            "help": "F1",
        },
    }


def _stub_bootstrap():
    return {
        "paths": {"data_dir": "data", "config_dir": "config", "logs_dir": "logs"},
        "data_source": {"active": "synthetic", "is_demo": True},
        "live": {"is_real_money": False, "env_gate_ok": True},
        "risk": {},
        "active_scheme": {"name": "split_demo"},
        "symbols": [],
    }


def _stub_snapshot():
    return {"mode": "live", "live": {"armed": False}, "account": {}, "risk": {}}


def test_settings_dialog_builds_offscreen(qt_app):
    bridge = _StubBridge()
    dlg = SettingsDialog(bridge, _stub_ui(), _stub_bootstrap(), _stub_snapshot())
    try:
        assert isinstance(dlg, SettingsDialog)
        assert dlg.windowTitle() == "设置"
        assert dlg.stack.count() == 8
        assert dlg.nav.count() == 8
        assert [dlg.nav.item(index).text() for index in range(8)] == [
            "图表",
            "交易",
            "交易所 API",
            "智能体 API",
            "数据与路径",
            "热键",
            "风险提示",
            "关于",
        ]
        assert dlg.nav.currentRow() == 0
        assert dlg.stack.currentIndex() == 0
        for index in range(dlg.stack.count()):
            dlg.nav.setCurrentRow(index)
            qt_app.processEvents()
            assert dlg.stack.currentIndex() == index
            assert isinstance(dlg.stack.currentWidget(), QScrollArea)

        dlg.nav.setCurrentRow(6)
        qt_app.processEvents()
        assert dlg.risk_save_btn.text() == "保存风控参数"
        assert dlg.risk_save_btn.objectName() == "riskSaveBtn"
        assert dlg.risk_lock_btn.text() == "锁定风控"
        assert dlg.risk_lock_btn.objectName() == "riskLockBtn"
        assert dlg.save_btn.text() == "保存并应用"
        assert dlg.cancel_btn.text() == "取消"
        assert dlg.exit_btn.text() == "退出程序"

        patch = dlg.build_patch()
        assert patch["chart"]["show_ma"] is True
        assert patch["chart"]["volume_overlay"] is False
        assert patch["order"]["confirm_orders"] is True
        assert patch["order"]["default_lots"] == 1.0
        assert patch["order"]["default_order_type"] == "market"

        for signal_name in ("saved", "exitRequested", "riskReset", "riskSaved", "exchangeSaved", "aiSaved"):
            assert hasattr(dlg, signal_name), signal_name
    finally:
        dlg.close()
        dlg.deleteLater()
        qt_app.processEvents()

    # initial_page selects the same page through the navigation list.
    dlg2 = SettingsDialog(bridge, _stub_ui(), _stub_bootstrap(), _stub_snapshot(), initial_page=6)
    try:
        assert dlg2.nav.currentRow() == 6
        assert dlg2.stack.currentIndex() == 6
    finally:
        dlg2.close()
        dlg2.deleteLater()
        qt_app.processEvents()
