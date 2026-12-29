# -*- coding: utf-8 -*-
"""V5.5 chart drawings: model, templates, mouse handlers, overlays and DPR paint."""
from __future__ import annotations

import copy
import json
import math
import time
import warnings

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from tradingflow.native.chart import MarketChart
from tradingflow.native.chart_drawings import (
    FIB_LEVELS,
    Drawing,
    DrawingPoint,
    DrawingStyle,
    DrawingStore,
    create_drawing,
    drawing_hit_test,
    normalize_bars,
    normalize_drawings,
)
from tradingflow.native.drawing_templates import (
    builtin_templates,
    find_template,
    save_template,
)


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


class FakeBridge:
    def __init__(self, ui=None):
        self.ui = copy.deepcopy(ui or {"chart": {}})
        self.saved = []
        self.kline_calls = []

    def get_ui(self):
        return copy.deepcopy(self.ui)

    def update_ui(self, patch):
        self.saved.append(copy.deepcopy(patch))
        chart = dict(self.ui.get("chart") or {})
        chart.update(copy.deepcopy(patch.get("chart") or {}))
        self.ui["chart"] = chart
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
    chart = MarketChart(bridge, ui_config=bridge.get_ui())
    chart.stop()
    chart._stopped = False
    chart._started = True
    chart._symbol = "BTC-USDT-SWAP"
    chart._timeframe = "15m"
    chart._mode = "live"
    chart.resize(940, 560)
    chart._on_kline_ok(1, {"klines": _bars(), "simulated": True}, _force=True)
    return chart, bridge


def _mouse(event_type, pos, button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.NoButton):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return QMouseEvent(event_type, QPointF(pos), button, buttons, Qt.KeyboardModifier.NoModifier)


def _screen_point(chart, bar_index, price):
    layout = chart._kline_layout()
    view = chart._kline_view(layout)
    return QPointF(float(view["x_of_index"](bar_index)), float(view["y_of"](price)))


def _pump_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    return False


def test_drawing_json_roundtrip_preserves_id_style_and_text():
    drawing = create_drawing(
        "fib", [(1_700_000_000_000, 100.0), (1_700_000_900_000, 120.0)],
        style=DrawingStyle(color="#112233", width=2.5, opacity=0.65, fill_opacity=0.2),
        text="note", drawing_id="dw_stable",
    )
    raw = json.loads(json.dumps(drawing.to_dict()))
    restored = Drawing.from_dict(raw)
    assert restored.id == "dw_stable"
    assert restored.kind == "fib"
    assert restored.style.color == "#112233"
    assert restored.style.width == 2.5
    assert restored.style.opacity == 0.65
    assert restored.text == "note"
    assert [p.to_dict() for p in restored.points] == [p.to_dict() for p in drawing.points]
    assert restored.clone(new_id=True).id != restored.id
    assert restored.clone().id == restored.id


def test_store_normalization_skips_bad_rows_and_deduplicates_ids():
    good = create_drawing("horizontal", [(1000, 10)], drawing_id="same").to_dict()
    duplicate = copy.deepcopy(good)
    raw = [good, duplicate, {"kind": "unknown", "points": []}, {"kind": "trend", "points": []}]
    store = DrawingStore(raw)
    assert len(store) == 2
    assert store.selected_id == "same"
    assert store.to_list()[0]["id"] == "same"
    assert store.to_list()[1]["id"] != "same"
    assert normalize_drawings(raw)[0].id == "same"


def test_fib_levels_and_geometry_hit_testing():
    assert FIB_LEVELS == (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0)
    trend = create_drawing("trend", [(0, 0), (100, 100)])
    assert drawing_hit_test(trend, [(0, 0), (100, 100)], 50, 52) <= 3
    assert drawing_hit_test(trend, [(0, 0), (100, 100)], 50, 80) > 20
    horizontal = create_drawing("horizontal", [(50, 25)])
    assert drawing_hit_test(horizontal, [(50, 25)], 500, 25, plot_bounds=(0, 0, 600, 100)) == 0


def test_template_save_load_and_builtin_materialization():
    templates, saved = save_template([], "我的模板", [
        create_drawing("rectangle", [(1000, 10), (2000, 20)], drawing_id="dw_tpl"),
    ])
    assert saved.id and saved.name == "我的模板"
    assert find_template(templates, saved.id) is saved
    loaded = saved.instantiate(preserve_ids=False)
    assert loaded[0].kind == "rectangle" and loaded[0].id != "dw_tpl"
    builtins = builtin_templates()
    fib = find_template(builtins, "tpl_builtin_fib_pullback")
    assert fib is not None and fib.relative
    materialized = fib.instantiate(reference_time=900_000, timeframe_ms=900_000, price_low=100, price_high=200)
    assert len(materialized) == 1 and materialized[0].kind == "fib"
    assert materialized[0].points[0].time == 900_000 - 20 * 900_000
    assert math.isclose(materialized[0].points[0].price, 124.0)


def test_mouse_create_move_resize_delete_and_escape(qt_app):
    chart, _bridge = _chart(qt_app)
    try:
        chart.set_drawing_tool("trend")
        start = _screen_point(chart, 25, 105.0)
        end = _screen_point(chart, 55, 115.0)
        chart.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start, buttons=Qt.MouseButton.LeftButton))
        chart.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, end, buttons=Qt.MouseButton.LeftButton))
        chart.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, end))
        assert len(chart.get_drawings()) == 1
        drawing_id = chart.selected_drawing_id
        assert drawing_id
        before = chart.get_drawings()[0]

        chart.set_drawing_tool("select")
        midpoint = QPointF((start.x() + end.x()) / 2.0, (start.y() + end.y()) / 2.0)
        chart.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, midpoint, buttons=Qt.MouseButton.LeftButton))
        chart.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, midpoint + QPointF(24, 10), buttons=Qt.MouseButton.LeftButton))
        chart.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, midpoint + QPointF(24, 10)))
        moved = chart.get_drawings()[0]
        assert moved["id"] == drawing_id
        assert moved["points"] != before["points"]

        handle = _screen_point(chart, 55, 115.0)
        layout = chart._kline_layout()
        view = chart._kline_view(layout)
        current = chart._drawing_store.get(drawing_id)
        hx, hy = chart._drawing_screen_points(current, layout, view)[1]
        handle = QPointF(hx, hy)
        chart.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, handle, buttons=Qt.MouseButton.LeftButton))
        chart.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, handle + QPointF(12, -8), buttons=Qt.MouseButton.LeftButton))
        chart.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, handle + QPointF(12, -8)))
        assert chart.get_drawings()[0]["points"] != moved["points"]

        chart.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
        assert chart.get_drawings() == []

        chart.set_drawing_tool("rectangle")
        chart.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start, buttons=Qt.MouseButton.LeftButton))
        chart.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, end, buttons=Qt.MouseButton.LeftButton))
        chart.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        assert chart.get_drawings() == [] and chart._drawing_gesture is None and chart.drawing_tool == "select"
    finally:
        chart.stop()


def test_eraser_text_edit_and_persistence(qt_app):
    chart, bridge = _chart(qt_app)
    try:
        chart.add_drawing("text", [(chart._bar_times[20], 110.0)], text="初稿", drawing_id="dw_text")
        edited = chart.edit_drawing_text("dw_text", "第二行\n已编辑")
        assert edited["text"] == "第二行\n已编辑"
        assert bridge.ui["chart"]["drawings"][0]["id"] == "dw_text"
        chart.set_drawing_tool("eraser")
        drawing = chart._drawing_store.get("dw_text")
        layout = chart._kline_layout()
        view = chart._kline_view(layout)
        x, y = chart._drawing_screen_points(drawing, layout, view)[0]
        chart.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, QPointF(x + 8, y + 8), buttons=Qt.MouseButton.LeftButton))
        assert chart.get_drawings() == []
        assert bridge.saved
    finally:
        chart.stop()


def test_chart_template_api_persists_and_loads_builtin(qt_app):
    chart, bridge = _chart(qt_app)
    try:
        chart.add_drawing("horizontal", [(chart._bar_times[10], 105.0)], drawing_id="dw_saved")
        template = chart.save_drawing_template("测试模板")
        assert template["id"] in [item["id"] for item in bridge.ui["chart"]["drawing_templates"]]
        loaded = chart.load_drawing_template("tpl_builtin_fib_pullback")
        assert len(loaded) == 1 and loaded[0]["kind"] == "fib"
        assert loaded[0]["id"] != "tpl_fib_main"
    finally:
        chart.stop()


def test_overlay_normalization_and_chart_overlay_api(qt_app):
    values = normalize_bars(_bars(count=3))
    assert values[0].value == 0.0
    assert values[1].value == pytest.approx(0.4 / 100.3 * 100.0)
    chart, bridge = _chart(qt_app)
    try:
        overlay = chart.add_overlay("ETH-USDT-SWAP", "1h", mode="independent", load=False)
        assert overlay["mode"] == "independent"
        assert chart._kline_layout()["overlay_axis_w"] > 0
        assert bridge.ui["chart"]["symbol_overlays"][0]["id"] == overlay["id"]
        assert chart.set_overlay_enabled(overlay["id"], False)
        assert chart._kline_layout()["overlay_axis_w"] == 0
        assert chart.update_overlay(overlay["id"], mode="normalized")["mode"] == "normalized"
        assert chart.remove_overlay(overlay["id"])
        assert chart.overlay_snapshot() == []
    finally:
        chart.stop()


def test_overlay_async_load_and_persisted_restore(qt_app):
    chart, bridge = _chart(qt_app)
    try:
        overlay = chart.add_overlay("ETH-USDT-SWAP", "1h", mode="normalized", load=True)
        assert _pump_until(lambda: chart.overlay_snapshot()[0]["bars"] > 0)
        snapshot = chart.overlay_snapshot()[0]
        assert snapshot["last_value"] is not None
        assert ("ETH-USDT-SWAP", "1h", 420) in bridge.kline_calls
    finally:
        chart.stop()

    restored, _restored_bridge = _chart(qt_app, bridge.ui)
    try:
        assert restored.overlay_snapshot()[0]["id"] == overlay["id"]
        restored._sync_overlay_requests()
        assert _pump_until(lambda: restored.overlay_snapshot()[0]["bars"] > 0)
    finally:
        restored.stop()


def test_render_drawings_and_overlays_keep_dpr_cache_and_no_paint_error(qt_app):
    chart, _bridge = _chart(qt_app)
    try:
        chart.add_drawing("rectangle", [(chart._bar_times[15], 102.0), (chart._bar_times[45], 118.0)])
        chart.add_drawing("fib", [(chart._bar_times[20], 100.0), (chart._bar_times[50], 120.0)])
        overlay = chart.add_overlay("ETH-USDT-SWAP", "15m", load=False)
        bars = _bars("ETH-USDT-SWAP")
        chart._overlay_data[overlay["id"]] = {
            "bars": bars,
            "times": [int(bar["time"]) for bar in bars],
            "normalized": normalize_bars(bars),
            "independent": normalize_bars(bars),
            "busy": False,
            "error": "",
        }
        chart._overlay_revision += 1
        pixmap = QPixmap(chart.width(), chart.height())
        pixmap.fill(Qt.GlobalColor.white)
        painter = QPainter(pixmap)
        try:
            chart._paint_frame(painter)
        finally:
            painter.end()
        assert chart._paint_error == ""
        cache = chart._base_cache_pixmap
        assert cache is not None
        assert cache.width() == math.ceil(chart.width() * chart._dpr())
        assert cache.height() == math.ceil(chart.height() * chart._dpr())
    finally:
        chart.stop()


def test_hover_and_drawing_drag_do_not_rebuild_base_every_frame(qt_app):
    chart, _bridge = _chart(qt_app)
    try:
        chart.add_drawing("horizontal", [(chart._bar_times[30], 110.0)])
        pixmap = QPixmap(chart.width(), chart.height())
        painter = QPainter(pixmap)
        try:
            chart._paint_frame(painter)
        finally:
            painter.end()
        base_key = chart._base_frame_key()
        chart._hover_pos = QPointF(200.0, 200.0)
        assert chart._base_frame_key() == base_key

        chart.set_drawing_tool("trend")
        start = _screen_point(chart, 20, 105.0)
        end = _screen_point(chart, 50, 115.0)
        chart.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start, buttons=Qt.MouseButton.LeftButton))
        gesture_key = chart._base_frame_key()
        chart.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, end, buttons=Qt.MouseButton.LeftButton))
        assert chart._base_frame_key() == gesture_key
        chart.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, end))
        assert chart._base_frame_key() != gesture_key
    finally:
        chart.stop()


def test_toolbar_compact_mode_fits_narrow_grid_pane(qt_app):
    chart = MarketChart(None)
    chart.stop()
    try:
        chart.resize(190, 120)
        chart._position_drawing_toolbar()
        assert chart._drawing_toolbar_compact is True
        assert chart._drawing_toolbar.width() <= chart.width()
        assert all(button.isHidden() for button in chart._drawing_aux_buttons)
        chart.resize(940, 560)
        chart._position_drawing_toolbar()
        assert chart._drawing_toolbar_compact is False
        assert all(not button.isHidden() for button in chart._drawing_aux_buttons)
    finally:
        chart.stop()


def test_drawings_persist_through_real_native_bridge(qt_app, tmp_path):
    from tradingflow.config import ConfigStore
    from tradingflow.logging import StructuredLogger
    from tradingflow.native.bridge import NativeBridge
    from tradingflow.paths import bootstrap_runtime, resolve_paths
    from tradingflow.services.controller import AppController

    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    app_cfg = config.app()
    app_cfg["auto_run_first_backtest"] = False
    config.save("app", app_cfg)
    controller = AppController(paths, config=config, logger=StructuredLogger(paths.logs_dir, "INFO"), ui_mode=False)
    controller.start()
    bridge = NativeBridge(controller)
    chart = MarketChart(bridge)
    chart.stop()
    try:
        chart.add_drawing("horizontal", [(1_700_000_000_000, 123.45)], drawing_id="dw_persisted")
        saved = bridge.get_ui()
        assert saved["chart"]["drawings"][0]["id"] == "dw_persisted"
        assert saved["chart"]["drawings"][0]["points"][0]["price"] == 123.45
    finally:
        chart.stop()
        bridge.shutdown()
