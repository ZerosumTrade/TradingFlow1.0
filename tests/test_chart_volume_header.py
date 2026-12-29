# -*- coding: utf-8 -*-
"""V5.5 图表成交量叠加与顶部数据层折叠测试。"""
from __future__ import annotations

import copy
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tradingflow.native.chart import MarketChart


class FakeBridge:
    def __init__(self, ui=None):
        self.ui = copy.deepcopy(ui or {"chart": {}})
        self.saved = []

    def get_ui(self):
        return copy.deepcopy(self.ui)

    def update_ui(self, patch):
        self.saved.append(copy.deepcopy(patch))
        chart = dict(self.ui.get("chart") or {})
        chart.update(copy.deepcopy(patch.get("chart") or {}))
        self.ui["chart"] = chart
        return copy.deepcopy(self.ui)

    def klines(self, symbol, timeframe, limit=420):
        return {"klines": _bars(), "symbol": symbol, "timeframe": timeframe, "simulated": True}


def _bars(count=100):
    start = 1_700_000_000_000
    out = []
    for i in range(count):
        base = 100.0 + i * 0.5
        out.append({
            "time": start + i * 900_000,
            "open": base - 0.2,
            "high": base + 1.0,
            "low": base - 1.0,
            "close": base + 0.3,
            "volume": 100.0 + i,
        })
    return out


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def chart(qt_app):
    bridge = FakeBridge()
    c = MarketChart(bridge, ui_config=bridge.get_ui())
    c.stop()
    c._stopped = False
    c._started = True
    c._symbol = "BTC-USDT-SWAP"
    c._timeframe = "15m"
    c._mode = "live"
    c.resize(940, 560)
    c._on_kline_ok(1, {"klines": _bars(), "simulated": True}, _force=True)
    yield c, bridge
    c.stop()


def test_volume_overlay_hides_separate_pane_and_enlarges_price_area(chart):
    c, _bridge = chart
    separate = c._kline_layout()
    assert separate["vol_rect"] is not None
    c._chart_cfg()["volume_overlay"] = True
    overlay = c._kline_layout()
    assert overlay["vol_rect"] is None
    assert overlay["volume_overlay"] is True
    assert overlay["price_rect"].height() > separate["price_rect"].height()


def test_volume_bars_use_50_percent_alpha(chart):
    c, _bridge = chart
    up = c._volume_color({"open": 1.0, "close": 2.0})
    down = c._volume_color({"open": 2.0, "close": 1.0})
    assert up.alpha() == 128
    assert down.alpha() == 128


def test_header_collapse_shrinks_header_and_button_matches_text_height(chart):
    c, _bridge = chart
    expanded = c._kline_layout()
    c._chart_cfg()["header_collapsed"] = True
    collapsed = c._kline_layout()
    assert collapsed["header_collapsed"] is True
    assert collapsed["header_bottom"] < expanded["header_bottom"]
    assert collapsed["price_rect"].height() > expanded["price_rect"].height()
    rect = collapsed["header_toggle_rect"]
    assert abs(rect.height() - c._fm["symbol"].height()) < 0.01
    assert abs(rect.width() - rect.height()) < 0.01
    assert rect.x() >= c._fm["symbol"].horizontalAdvance(c._display_symbol()) + collapsed["left"]


def test_header_toggle_click_persists_and_expands(chart):
    c, bridge = chart
    rect = c._kline_layout()["header_toggle_rect"]
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(int(rect.center().x()), int(rect.center().y())))
    assert c._header_collapsed() is True
    assert bridge.saved[-1]["chart"]["header_collapsed"] is True
    rect = c._kline_layout()["header_toggle_rect"]
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(int(rect.center().x()), int(rect.center().y())))
    assert c._header_collapsed() is False
    assert bridge.saved[-1]["chart"]["header_collapsed"] is False


def test_collapsed_header_and_volume_overlay_paint_without_error(chart):
    c, _bridge = chart
    c._chart_cfg()["header_collapsed"] = True
    c._chart_cfg()["volume_overlay"] = True
    c._base_cache_key = None
    c.update()
    QApplication.processEvents()
    pm = QPixmap(c.size())
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    layout = c._kline_layout()
    c._paint_kline(painter, layout)
    painter.end()
    assert not pm.isNull()


def test_drawing_toolbar_is_left_vertical_and_collapses_to_expand_key(chart):
    c, bridge = chart
    frame = c._drawing_toolbar
    layout = c._kline_layout()
    c._position_drawing_toolbar(layout)
    assert frame.x() >= int(layout["price_rect"].left())
    assert frame.x() <= int(layout["price_rect"].left()) + 8
    assert frame.height() > frame.width()
    c._drawing_collapse_button.click()
    assert c._drawing_toolbar_collapsed is True
    assert frame.isHidden()
    assert bridge.saved[-1]["chart"]["drawing_toolbar_collapsed"] is True
    expand_rect = c._kline_layout()["drawing_toolbar_expand_rect"]
    assert expand_rect.y() >= c._fm["symbol"].height()
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(int(expand_rect.center().x()), int(expand_rect.center().y())))
    assert c._drawing_toolbar_collapsed is False
    assert not frame.isHidden()


def test_drawing_snap_uses_selected_ohlc_anchor(chart):
    c, _bridge = chart
    c._chart_cfg()["drawing_snap_enabled"] = True
    c._chart_cfg()["drawing_snap_anchor"] = "high"
    bar = c._klines[40]
    raw = __import__("tradingflow.native.chart_drawings", fromlist=["DrawingPoint"]).DrawingPoint(bar["time"] + 1000, 1.0)
    snapped = c._snap_drawing_anchor(raw, "high")
    assert snapped.time == bar["time"]
    assert snapped.price == bar["high"]
    c._chart_cfg()["drawing_snap_anchor"] = "low"
    assert c._snap_drawing_anchor(raw, "low").price == bar["low"]


def test_drawing_time_snap_uses_bar_left_or_right_edge(chart):
    c, _bridge = chart
    c._chart_cfg()["drawing_snap_enabled"] = True
    c._chart_cfg()["drawing_snap_anchor"] = "close"
    layout = c._kline_layout()
    view = c._kline_view(layout)
    index = 40
    bar = c._klines[index]
    raw = __import__("tradingflow.native.chart_drawings", fromlist=["DrawingPoint"]).DrawingPoint(bar["time"] + 1000, 1.0)
    left_x = float(view["x_of_index"](index)) - 2.0
    right_x = float(view["x_of_index"](index)) + 2.0
    left = c._snap_drawing_anchor(raw, "close", pos_x=left_x, view=view)
    right = c._snap_drawing_anchor(raw, "close", pos_x=right_x, view=view)
    assert left.time == bar["time"]
    assert right.time == bar["time"] + c._tf_ms()
    assert left.price == right.price == bar["close"]


def test_snap_setting_does_not_change_chart_body_navigation(chart):
    c, _bridge = chart
    c._chart_cfg()["drawing_snap_enabled"] = True
    start = float(c._right_offset)
    assert c.shift_time_bars(1) is True
    assert abs(float(c._right_offset) - (start + 1.0)) < 1e-6


def test_drawing_snap_toolbar_and_created_drawing_persist_anchor(chart):
    c, bridge = chart
    c._drawing_snap_button.click()
    assert c._chart_cfg()["drawing_snap_enabled"] is True
    assert bridge.saved[-1]["chart"]["drawing_snap_enabled"] is True
    c._drawing_snap_anchor_combo.setCurrentIndex(c._drawing_snap_anchor_combo.findData("open"))
    layout = c._kline_layout()
    view = c._kline_view(layout)
    pos = __import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(layout["price_rect"].left() + 120, layout["price_rect"].top() + 80)
    c._begin_drawing_create("trend", pos, layout, view)
    draft = c._drawing_gesture["draft"]
    assert draft.snap_anchor == "open"
    assert all(
        any(point.price == bar["open"] and point.time in (bar["time"], bar["time"] + c._tf_ms()) for bar in c._klines)
        for point in draft.points
    )


def test_long_press_anchor_reselect_updates_drawing(chart):
    c, _bridge = chart
    drawing = c.add_drawing("trend", [(c._klines[10]["time"], c._klines[10]["close"]), (c._klines[20]["time"], c._klines[20]["close"])])
    item = c._drawing_store.get(drawing["id"])
    c._set_drawing_snap_anchor(item, "high")
    assert c._drawing_store.get(drawing["id"]).snap_anchor == "high"
