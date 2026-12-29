# -*- coding: utf-8 -*-
"""MarketChart 绘图 / 叠加子系统拆分回归：MRO、回导、全局解析与 offscreen 冒烟。

第三轮低风险拆分把绘图工具栏、样式/模板/叠加对话框、绘图与叠加渲染、命中测试
及鼠标手势状态机迁到 ``chart_drawing_mixin.ChartDrawingMixin``；本测试锁定：
* ``MarketChart(ChartDrawingMixin, _ChartBase)`` 的 MRO 与方法归属；
* ``chart.ChartDrawingMixin`` 回导、``chart.__all__`` 及 ``chart._clamp`` 等旧路径；
* 新模块不反向导入 ``chart``，可独立导入，且所有 ``LOAD_GLOBAL`` 均可解析；
* offscreen 下工具栏 / 手势 / 绘制 / overlay 渲染与叠加对话框添加、删除冒烟。
"""
from __future__ import annotations

import ast
import builtins
import copy
import dis
import inspect
import os
import subprocess
import sys
import time
import types
import warnings
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QLineEdit,
    QListWidget,
    QPushButton,
    QWidget,
)

from tradingflow.native import chart, chart_drawing_mixin, chart_math
from tradingflow.native.chart import MarketChart
from tradingflow.native.chart_drawing_mixin import ChartDrawingMixin
from tradingflow.native.chart_drawings import DrawingPoint, normalize_bars

ROOT = Path(__file__).resolve().parent.parent
NATIVE = ROOT / "tradingflow" / "native"
CHART_FILE = NATIVE / "chart.py"
MIXIN_FILE = NATIVE / "chart_drawing_mixin.py"

# 从 chart.py 迁入 ChartDrawingMixin 的 50 个方法（顺序与源文件一致）。
MOVED_METHODS = (
    "_on_overlay_ok",
    "_on_overlay_err",
    "_on_overlay_done",
    "_on_overlay_tick",
    "_sync_overlay_requests",
    "_build_drawing_toolbar",
    "_on_drawing_tool_clicked",
    "_sync_drawing_tool_buttons",
    "_drawing_snap_anchor_name",
    "_sync_drawing_snap_controls",
    "_save_drawing_snap_options",
    "_toggle_drawing_snap",
    "_on_drawing_snap_anchor_changed",
    "_snap_drawing_anchor",
    "_snap_drawing",
    "_toggle_drawing_toolbar",
    "_sync_drawing_toolbar_visibility",
    "_position_drawing_toolbar",
    "_open_style_dialog",
    "_open_text_editor",
    "_open_template_dialog",
    "_open_overlay_dialog",
    "_drawing_qcolor",
    "_drawing_pen",
    "_drawing_screen_points",
    "_drawing_text_size",
    "_paint_single_drawing",
    "_paint_user_drawings",
    "_paint_drawing_handles",
    "_paint_drawing_interaction_overlay",
    "_drawing_time_at_x",
    "_overlay_visible_entries",
    "_overlay_value_range",
    "_paint_symbol_overlays",
    "_paint_overlay_independent_axis",
    "_symbol_overlay_legend_row",
    "_drawing_layout_view",
    "_drawing_anchor_at",
    "_drawing_handle_at",
    "_drawing_hit_at",
    "_begin_drawing_press",
    "_cancel_drawing_press",
    "_on_drawing_long_press",
    "_begin_drawing_create",
    "_set_drawing_snap_anchor",
    "_begin_drawing_move",
    "_begin_drawing_resize",
    "_update_drawing_gesture",
    "_finish_drawing_gesture",
    "_cancel_drawing_gesture",
)

# 公开绘图 / 叠加 API 与事件入口必须留在 MarketChart（不随 mixin 迁走）。
STAYING_METHODS = (
    "get_drawings",
    "drawings",
    "drawing_tool",
    "selected_drawing_id",
    "set_drawings",
    "add_drawing",
    "select_drawing",
    "update_drawing",
    "delete_drawing",
    "delete_selected_drawing",
    "clear_drawings",
    "set_drawing_tool",
    "cancel_drawing",
    "set_drawing_style",
    "edit_drawing_text",
    "edit_selected_text",
    "list_drawing_templates",
    "save_drawing_template",
    "load_drawing_template",
    "delete_drawing_template",
    "_has_independent_overlays",
    "add_overlay",
    "remove_overlay",
    "set_overlay_enabled",
    "update_overlay",
    "overlay_snapshot",
    "set_tool",
    "save_template",
    "load_template",
    "add_symbol_overlay",
    "remove_symbol_overlay",
    "toggle_overlay",
    "get_overlays",
    "clear_overlays",
    "_request_overlay",
)

EVENT_METHODS = (
    "mousePressEvent",
    "mouseMoveEvent",
    "mouseReleaseEvent",
    "mouseDoubleClickEvent",
    "wheelEvent",
    "keyPressEvent",
    "event",
    "resizeEvent",
    "closeEvent",
)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()


class FakeBridge:
    """与 tests/test_chart_drawings.py 同形的最小 bridge 替身。"""

    def __init__(self, ui=None):
        self.ui = copy.deepcopy(ui or {"chart": {}})
        self.saved = []
        self.kline_calls = []

    def get_ui(self):
        return copy.deepcopy(self.ui)

    def update_ui(self, patch):
        self.saved.append(copy.deepcopy(patch))
        chart_cfg = dict(self.ui.get("chart") or {})
        chart_cfg.update(copy.deepcopy(patch.get("chart") or {}))
        self.ui["chart"] = chart_cfg
        return copy.deepcopy(self.ui)

    def klines(self, symbol, timeframe, limit=420):
        self.kline_calls.append((symbol, timeframe, limit))
        return {"klines": _bars(symbol), "symbol": symbol, "timeframe": timeframe}


def _bars(symbol="BTC-USDT-SWAP", count=80, start=1_700_000_000_000):
    out = []
    for i in range(count):
        base = 100.0 + i * 0.4 + (5.0 if symbol.startswith("ETH") else 0.0)
        out.append({
            "time": start + i * 900_000,
            "open": base - 0.2,
            "high": base + 1.0,
            "low": base - 1.0,
            "close": base + 0.3,
            "volume": 100.0 + i,
        })
    return out


def _chart(qt_app, ui=None):
    bridge = FakeBridge(ui)
    c = MarketChart(bridge, ui_config=bridge.get_ui())
    c.stop()
    c._stopped = False
    c._started = True
    c._symbol = "BTC-USDT-SWAP"
    c._timeframe = "15m"
    c._mode = "live"
    c.resize(940, 560)
    c._on_kline_ok(1, {"klines": _bars(), "simulated": True}, _force=True)
    return c, bridge


def _mouse(event_type, pos, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.NoButton):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return QMouseEvent(event_type, QPointF(pos), button, buttons, Qt.KeyboardModifier.NoModifier)


def _screen_point(c, bar_index, price):
    layout = c._kline_layout()
    view = c._kline_view(layout)
    return QPointF(float(view["x_of_index"](bar_index)), float(view["y_of"](price)))


def _pump_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    return False


# ---------------------------------------------------------------------------
# 模块契约：MRO / 方法归属 / 回导 / 无反向 import / 全局可解析
# ---------------------------------------------------------------------------
def test_market_chart_mro_and_moved_method_ownership():
    assert MarketChart.__bases__ == (ChartDrawingMixin, chart._ChartBase)
    mro = MarketChart.__mro__
    assert mro.index(ChartDrawingMixin) + 1 == mro.index(chart._ChartBase)
    assert issubclass(MarketChart, ChartDrawingMixin)
    assert issubclass(MarketChart, QWidget)
    assert ChartDrawingMixin.__module__ == "tradingflow.native.chart_drawing_mixin"
    assert MarketChart.__module__ == "tradingflow.native.chart"

    # mixin 只承载这 50 个方法，且 MarketChart 不再重复定义它们。
    assert [name for name in ChartDrawingMixin.__dict__ if not name.startswith("__")] == list(MOVED_METHODS)
    for name in MOVED_METHODS:
        assert name not in MarketChart.__dict__, name
        assert getattr(MarketChart, name) is getattr(ChartDrawingMixin, name), name
        assert getattr(ChartDrawingMixin, name).__qualname__ == "ChartDrawingMixin." + name, name

    # 事件入口与公开绘图 / 叠加 API 保留在 MarketChart。
    for name in EVENT_METHODS:
        assert name in MarketChart.__dict__, name
        assert name not in ChartDrawingMixin.__dict__, name
        assert getattr(MarketChart, name).__qualname__.startswith("MarketChart."), name
    for name in STAYING_METHODS:
        assert name in MarketChart.__dict__, name
        assert name not in ChartDrawingMixin.__dict__, name


def test_chart_reexports_mixin_and_keeps_legacy_globals():
    assert chart.ChartDrawingMixin is ChartDrawingMixin
    assert ChartDrawingMixin is chart_drawing_mixin.ChartDrawingMixin
    assert chart_drawing_mixin.__all__ == ["ChartDrawingMixin"]
    assert chart.__all__ == ["MarketChart"]
    assert not hasattr(chart_drawing_mixin, "MarketChart")

    # chart_math 的旧访问路径继续可用。
    for name in ("_clamp", "_fmt_num", "_decimals_for_step", "_series_at"):
        assert getattr(chart, name) is getattr(chart_math, name), name
    assert chart._clamp(5, 0, 3) == 3.0
    # 仍留在 chart.py 的模块级常量 / UI 工具不因拆分丢失。
    assert chart._DAY_MS == 86_400_000
    assert chart._HOUR_MS == 3_600_000
    assert chart._MIN_MS == 60_000
    assert chart._DEFAULT_UI and callable(chart._merge_ui)


def test_new_module_does_not_import_chart():
    source = MIXIN_FILE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            assert module.split(".")[-1] != "chart", node.module
            assert all(alias.name != "chart" for alias in node.names), node.module
        elif isinstance(node, ast.Import):
            assert all(alias.name.split(".")[-1] != "chart" for alias in node.names), node.names
    assert "from .chart import" not in source
    assert "import tradingflow.native.chart" not in source


def test_new_module_imports_independently():
    code = "\n".join((
        "import sys",
        "import tradingflow.native.chart_drawing_mixin as module",
        "assert 'tradingflow.native.chart' not in sys.modules, 'mixin imported chart'",
        "assert hasattr(module, 'ChartDrawingMixin')",
        "assert not hasattr(module, 'MarketChart')",
        "assert module.ChartDrawingMixin.__module__ == 'tradingflow.native.chart_drawing_mixin'",
    ))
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


def test_all_mixin_load_globals_resolve():
    source = MIXIN_FILE.read_text(encoding="utf-8")
    code = compile(source, str(MIXIN_FILE), "exec")
    module_names = set(vars(chart_drawing_mixin))
    builtin_names = set(dir(builtins))

    def walk(co):
        yield co
        for const in co.co_consts:
            if isinstance(const, types.CodeType):
                yield from walk(const)

    missing = {}
    for co in walk(code):
        for instruction in dis.get_instructions(co):
            if instruction.opname != "LOAD_GLOBAL":
                continue
            name = instruction.argval
            if name not in module_names and name not in builtin_names:
                missing.setdefault(name, set()).add(co.co_name)
    assert not missing, "mixin 内存在无法解析的 LOAD_GLOBAL: %r" % (missing,)


# ---------------------------------------------------------------------------
# offscreen 冒烟：工具栏 / 吸附 / 手势 / 绘制 / overlay 渲染
# ---------------------------------------------------------------------------
def test_offscreen_drawing_toolbar_gesture_and_paint_smoke(qt_app):
    c, _bridge = _chart(qt_app)
    try:
        frame = c._drawing_toolbar
        assert frame is not None and frame.objectName() == "chartDrawingToolbar"
        layout = c._kline_layout()
        c._position_drawing_toolbar(layout)
        assert frame.x() >= int(layout["price_rect"].left())
        assert frame.x() <= int(layout["price_rect"].left()) + 8
        assert c._drawing_tool_buttons["trend"].isCheckable()

        # 工具栏按钮 -> mixin 槽 -> 公开 set_drawing_tool。
        c._drawing_tool_buttons["trend"].click()
        assert c.drawing_tool == "trend"

        # 事件入口仍在 MarketChart，实际驱动 mixin 手势状态机。
        start = _screen_point(c, 25, 105.0)
        end = _screen_point(c, 55, 115.0)
        c.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start, buttons=Qt.MouseButton.LeftButton))
        assert c._drawing_gesture is not None and c._drawing_gesture["kind"] == "create"
        c.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, end, buttons=Qt.MouseButton.LeftButton))
        c.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, end))
        assert len(c.get_drawings()) == 1
        trend_id = c.get_drawings()[0]["id"]

        # 吸附 helper 仍可通过 MarketChart 实例调用。
        bar = c._klines[40]
        raw = DrawingPoint(bar["time"] + 1000, 1.0)
        assert c._snap_drawing_anchor(raw, "high").price == bar["high"]
        c._chart_cfg()["drawing_snap_enabled"] = True
        c._chart_cfg()["drawing_snap_anchor"] = "close"
        assert c._drawing_snap_anchor_name() == "close"
        snapped = c._snap_drawing(c._drawing_store.get(trend_id), "close")
        assert len(snapped.points) == 2

        # 命中 / 手柄 / 锚点 helper（此时只有趋势线，避免多图形命中歧义）。
        layout = c._kline_layout()
        view = c._kline_view(layout)
        assert c._drawing_layout_view()[0] is not None
        assert c._drawing_layout_view()[1] is not None
        selected = c._drawing_store.get(trend_id)
        c.select_drawing(trend_id)
        pts = c._drawing_screen_points(selected, layout, view)
        assert len(pts) == 2
        assert c._drawing_hit_at(QPointF(*pts[0]), layout, view) == trend_id
        handle = c._drawing_handle_at(QPointF(*pts[0]), layout, view)
        assert handle is not None and handle[0] == trend_id
        anchor = c._drawing_anchor_at(QPointF(layout["price_rect"].center()), layout, view)
        assert isinstance(anchor, DrawingPoint)

        # 补全各绘图 kind，覆盖绘制 / 文本 / Fib 渲染路径。
        c.add_drawing("rectangle", [(c._bar_times[15], 102.0), (c._bar_times[45], 118.0)])
        c.add_drawing("fib", [(c._bar_times[20], 100.0), (c._bar_times[50], 120.0)])
        c.add_drawing("text", [(c._bar_times[30], 110.0)], text="拆分冒烟")

        # 整帧渲染（含选中手柄 / 绘图交互层）不产生绘制异常。
        pixmap = QPixmap(c.width(), c.height())
        pixmap.fill(Qt.GlobalColor.white)
        painter = QPainter(pixmap)
        try:
            c._paint_frame(painter)
        finally:
            painter.end()
        assert c._paint_error == ""
        assert c._base_cache_pixmap is not None

        # 取消手势路径。
        c.set_drawing_tool("rectangle")
        c.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start, buttons=Qt.MouseButton.LeftButton))
        assert c._drawing_gesture is not None
        c._cancel_drawing_gesture()
        assert c._drawing_gesture is None
    finally:
        c.stop()


def test_offscreen_overlay_callbacks_paint_axis_and_legend_smoke(qt_app):
    c, _bridge = _chart(qt_app)
    try:
        normalized = c.add_overlay("ETH-USDT-SWAP", "15m", mode="normalized", load=False)
        independent = c.add_overlay("SOL-USDT-SWAP", "1h", mode="independent", load=False)

        # _on_overlay_ok / _on_overlay_err / _on_overlay_done 回调契约。
        state = c._overlay_data.setdefault(normalized["id"], {})
        state.update({"seq": 42, "busy": True, "error": "旧错误"})
        c._on_overlay_ok(normalized["id"], 42, {"klines": _bars("ETH-USDT-SWAP")})
        assert state["bars"] and state["normalized"] and state["independent"]
        assert state["error"] == ""
        c._on_overlay_err(normalized["id"], 999, "过期错误")
        assert state["error"] == ""
        c._on_overlay_err(normalized["id"], 42, "boom")
        assert state["error"] == "boom"
        c._on_overlay_done(normalized["id"], 42)
        assert state["busy"] is False

        # 独立轴叠加填充数据，覆盖 overlay 渲染 / 图例 / 可见区间 helper。
        bars = _bars("SOL-USDT-SWAP")
        c._overlay_data[independent["id"]] = {
            "bars": bars,
            "times": [int(bar["time"]) for bar in bars],
            "normalized": normalize_bars(bars),
            "independent": normalize_bars(bars),
            "busy": False,
            "error": "",
        }
        c._overlay_revision += 1
        layout = c._kline_layout()
        assert layout["overlay_axis_w"] > 0
        view = c._kline_view(layout)
        for spec in c._overlay_specs:
            entries = c._overlay_visible_entries(spec, layout, view)
            assert entries
            lo, hi = c._overlay_value_range(entries, spec.mode)
            assert lo < hi
        assert c._overlay_value_range([], "normalized") == (-1.0, 1.0)
        assert c._overlay_value_range([], "independent") == (0.0, 1.0)
        for index in range(len(c._overlay_specs)):
            row = c._symbol_overlay_legend_row(index, None)
            assert row and len(row) == 4
        assert c._symbol_overlay_legend_row(len(c._overlay_specs), None) == []

        pixmap = QPixmap(c.width(), c.height())
        pixmap.fill(Qt.GlobalColor.white)
        painter = QPainter(pixmap)
        try:
            c._paint_frame(painter)
        finally:
            painter.end()
        assert c._paint_error == ""
    finally:
        c.stop()


def test_offscreen_overlay_dialog_add_remove_smoke(qt_app, monkeypatch):
    """叠加对话框打开 / 添加 / 删除冒烟，同时锁定 add/remove 裸名缺陷的修复。"""
    c, _bridge = _chart(qt_app)
    seen = {}

    def fake_exec(dlg):
        seen["calls"] = seen.get("calls", 0) + 1
        seen["title"] = dlg.windowTitle()
        seen["modal"] = dlg.isModal()
        buttons = {button.text(): button for button in dlg.findChildren(QPushButton)}
        assert {"添加叠加", "删除选中叠加", "关闭"} <= set(buttons), sorted(buttons)
        symbol_edit = dlg.findChild(QLineEdit)
        list_widget = dlg.findChild(QListWidget)
        assert symbol_edit is not None and list_widget is not None
        seen["placeholder"] = symbol_edit.placeholderText()
        assert list_widget.count() == 0

        symbol_edit.setText("ETH-USDT-SWAP")
        buttons["添加叠加"].click()
        assert list_widget.count() == 1
        overlay_id = str(list_widget.item(0).data(Qt.ItemDataRole.UserRole) or "")
        assert overlay_id
        seen["added_id"] = overlay_id
        assert c.overlay_snapshot() and c.overlay_snapshot()[0]["symbol"] == "ETH-USDT-SWAP"
        assert _pump_until(lambda: c.overlay_snapshot()[0]["bars"] > 0)

        list_widget.setCurrentRow(0)
        buttons["删除选中叠加"].click()
        assert list_widget.count() == 0
        seen["removed"] = True
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    try:
        c._open_overlay_dialog()
        assert seen.get("calls") == 1
        assert seen.get("title") == "品种叠加对比"
        assert seen.get("modal") is True
        assert seen.get("placeholder") == "例如 ETH-USDT-SWAP"
        assert seen.get("removed") is True
        assert c.overlay_snapshot() == []
        assert c._drawing_dialog is not None

        # 既有缺陷：原先 connect(add) / connect(remove) 引用了不存在的全局名。
        source = inspect.getsource(ChartDrawingMixin._open_overlay_dialog)
        assert "add_button.clicked.connect(add_overlay)" in source
        assert "remove_button.clicked.connect(remove_selected)" in source
    finally:
        c.stop()
