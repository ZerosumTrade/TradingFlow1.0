"""Offscreen regression tests for the V5.5 chart grid and detached windows."""
from __future__ import annotations

import copy
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint
from PySide6.QtWidgets import QApplication

from tradingflow.native.chart import MarketChart
from tradingflow.native.chart_grid import ChartGrid, GridChart
from tradingflow.timeframes import TF_MS


SYMBOLS = [
    {"symbol": "BTC-USDT-SWAP", "display": "BTC/USDT", "base": "BTC", "quote": "USDT"},
    {"symbol": "ETH-USDT-SWAP", "display": "ETH/USDT", "base": "ETH", "quote": "USDT"},
]


class _FakeBridge:
    def __init__(self) -> None:
        self.ui = {
            "chart": {
                "default_timeframe": "15m",
                "history_bars": 420,
                "show_volume": True,
                "show_ma": True,
                "ma_periods": [5, 10, 20],
                "sub_indicator": "macd",
            }
        }

    def get_ui(self):
        return copy.deepcopy(self.ui)

    def klines(self, symbol, timeframe, limit):
        step = int(TF_MS.get(timeframe, 60_000))
        end = int(1_700_000_000_000 // step * step)
        count = 420 if limit == "all" else max(20, min(int(limit), 420))
        bars = []
        price = 100.0 if symbol.startswith("BTC") else 50.0
        for index in range(count):
            timestamp = end - (count - 1 - index) * step
            open_price = price + index * 0.05
            bars.append({
                "time": timestamp,
                "open": open_price,
                "high": open_price + 1.0,
                "low": open_price - 1.0,
                "close": open_price + 0.2,
                "volume": 10.0 + index,
            })
        return {"symbol": symbol, "timeframe": timeframe, "klines": bars, "mode": "live", "simulated": True}

    def orderbook(self, symbol, levels=16):
        return {"symbol": symbol, "bids": [], "asks": [], "simulated": True, "mode": "live"}

    def shutdown(self):
        return None


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def _pump(app, seconds=0.05):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(0.002)


@pytest.fixture
def grid(qt_app):
    value = ChartGrid(_FakeBridge(), {}, symbols=SYMBOLS)
    value.resize(798, 311)
    value.show()
    value.initialize("BTC-USDT-SWAP", "15m", "live", SYMBOLS[0])
    _pump(qt_app)
    yield value
    value.stop()
    value.close()
    _pump(qt_app)


def _seed(chart: GridChart, symbol="BTC-USDT-SWAP", timeframe="15m"):
    bridge = _FakeBridge()
    payload = bridge.klines(symbol, timeframe, 420)
    chart._symbol = symbol
    chart._timeframe = timeframe
    chart._stopped = False
    chart._on_kline_ok(10_000, payload, _force=True)


def _visible_panes(grid):
    return [pane for pane in grid.panes if pane.isVisible()]


def _assert_no_overlap(grid):
    container = grid.grid_container
    panes = _visible_panes(grid)
    for pane in panes:
        assert pane.width() >= 190
        assert pane.height() >= 110
        assert pane.geometry().right() < container.width()
        assert pane.geometry().bottom() < container.height()
    for index, left in enumerate(panes):
        for right in panes[index + 1:]:
            assert not left.geometry().intersects(right.geometry())


def test_grid_reuses_market_chart_and_switches_one_two_four(qt_app, grid):
    assert issubclass(GridChart, MarketChart)
    assert len(grid.charts) == 4
    assert grid.layout_count == 1
    assert len(_visible_panes(grid)) == 1
    assert grid.primary_chart.symbol == "BTC-USDT-SWAP"

    grid.set_layout(2)
    _pump(qt_app)
    assert len(_visible_panes(grid)) == 2
    grid.set_pane_timeframe(1, "1h")
    assert grid.chart_at(0).timeframe == "15m"
    assert grid.chart_at(1).timeframe == "1h"

    grid.set_pane_symbol(1, "ETH-USDT-SWAP")
    assert grid.chart_at(0).symbol == "BTC-USDT-SWAP"
    assert grid.chart_at(1).symbol == "ETH-USDT-SWAP"

    grid.set_layout(4)
    _pump(qt_app)
    assert len(_visible_panes(grid)) == 4
    assert grid.chart_at(2).symbol == "BTC-USDT-SWAP"
    assert grid.chart_at(3).timeframe == "15m"

    grid.set_layout(1)
    assert len(_visible_panes(grid)) == 1
    assert grid.chart_at(1)._stopped is True
    assert grid.chart_at(2)._stopped is True
    assert grid.chart_at(3)._stopped is True


def test_global_symbol_switch_and_detached_mirror(qt_app, grid):
    grid.set_layout(2)
    grid.set_symbol("ETH-USDT-SWAP", SYMBOLS[1])
    assert grid.chart_at(0).symbol == "ETH-USDT-SWAP"
    assert grid.chart_at(1).symbol == "ETH-USDT-SWAP"
    grid.detach_chart(1)
    grid.set_pane_symbol(1, "BTC-USDT-SWAP")
    assert grid.chart_at(0).symbol == "BTC-USDT-SWAP"
    assert grid.chart_at(1).symbol == "BTC-USDT-SWAP"


def test_grid_synchronizes_time_range_and_crosshair_without_echo(qt_app, grid):
    grid.set_layout(2)
    _pump(qt_app)
    for chart in grid.charts[:2]:
        chart.stop()
        _seed(chart)
    grid._shared_view_state = None

    source, target = grid.chart_at(0), grid.chart_at(1)
    source._spacing = 17.0
    source._right_offset = 12.0
    source.update()
    source.notify_view_changed()
    _pump(qt_app)
    assert source.visible_time_range() is not None
    assert target.visible_time_range() is not None
    assert abs(source.visible_time_range()[0] - target.visible_time_range()[0]) < 2.0
    assert abs(source.visible_time_range()[1] - target.visible_time_range()[1]) < 2.0

    layout = source._kline_layout()
    view = source._kline_view(layout)
    index = int(view["i0"]) + 5
    payload = {
        "kind": "kline",
        "active": True,
        "symbol": source.symbol,
        "timeframe": source.timeframe,
        "index": index,
        "time": source._bar_times[index],
        "price": source._klines[index]["close"],
        "x": float(view["x_of_index"](index)),
        "y": float(view["y_of"](source._klines[index]["close"])),
    }
    echoed = []
    target.crosshairChanged.connect(echoed.append)
    source._emit_crosshair(payload)
    _pump(qt_app)
    assert target._hover_pos is not None
    target_layout = target._kline_layout()
    target_view = target._kline_view(target_layout)
    hovered = target._hover_from_pos(target_view, target_layout, target._hover_pos)
    assert hovered is not None and hovered["index"] == index
    assert echoed == []

    source._emit_crosshair({"kind": "kline", "active": False, "symbol": source.symbol, "timeframe": source.timeframe})
    assert target._hover_pos is None


def test_indicator_parameters_broadcast_to_all_panes(qt_app, grid):
    ui = copy.deepcopy(grid.primary_chart._ui)
    ui["chart"]["ma_periods"] = [7, 21]
    ui["chart"]["macd_fast"] = 10
    grid.apply_ui_config(ui)
    for chart in grid.charts:
        assert chart._ui["chart"]["ma_periods"] == [7, 21]
        assert chart._ui["chart"]["macd_fast"] == 10

    pine_ui = copy.deepcopy(ui)
    pine_ui["chart"]["rsi_period"] = 18
    grid.chart_at(0)._on_pine_settings_ui_changed(pine_ui)
    for chart in grid.charts:
        assert chart._ui["chart"]["rsi_period"] == 18


def test_detached_window_restores_same_pane_and_placeholder(qt_app, grid):
    grid.set_layout(2)
    _pump(qt_app)
    pane = grid.panes[1]
    chart = pane.chart
    window = grid.detach_chart(1)
    _pump(qt_app)
    assert grid.is_detached(1)
    assert pane.window() is window
    assert grid._placeholders[1].isVisible()
    assert not chart._stopped

    window.move(QPoint(40, 50))
    assert window.pos() == QPoint(40, 50)
    window.close()
    _pump(qt_app)
    assert not grid.is_detached(1)
    assert pane.parent() is grid.grid_container
    assert pane.chart is chart
    assert pane.isVisible()
    assert 1 not in grid._placeholders
    assert not chart._stopped


@pytest.mark.parametrize("width,height", [(1366, 768), (1536, 864), (1920, 1080)])
def test_offscreen_resize_matrix_never_overlaps(qt_app, grid, width, height):
    grid.resize(width - 220 - 334 - 14, height - 54 - 26 - 330 - 7 - 40)
    for count in (1, 2, 4):
        grid.set_layout(count)
        grid.show()
        _pump(qt_app)
        assert len(_visible_panes(grid)) == count
        _assert_no_overlap(grid)
        for chart in grid.charts[:count]:
            assert chart.width() >= 160
            assert chart.height() >= 80
            assert chart._dpr() == chart.devicePixelRatioF()


def test_main_window_offscreen_grid_and_detach_smoke(qt_app, tmp_path):
    from tradingflow.config import ConfigStore
    from tradingflow.logging import StructuredLogger
    from tradingflow.native.bridge import NativeBridge
    from tradingflow.native.main_window import MainWindow
    from tradingflow.paths import bootstrap_runtime, resolve_paths
    from tradingflow.services.controller import AppController

    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    app_cfg = config.app()
    app_cfg["auto_run_first_backtest"] = False
    config.save("app", app_cfg)
    logger = StructuredLogger(paths.logs_dir, "INFO")
    controller = AppController(paths, config=config, logger=logger, ui_mode=False)
    controller.start()
    bridge = NativeBridge(controller)
    window = None
    try:
        window = MainWindow(bridge)
        window.resize(1366, 768)
        window.show()
        _pump(qt_app, 0.15)
        assert window.chart_grid.layout_count == 1
        assert window.chart is window.chart_grid.primary_chart
        window.chart_grid.set_layout(4)
        _pump(qt_app)
        assert len(_visible_panes(window.chart_grid)) == 4
        _assert_no_overlap(window.chart_grid)

        detached = window.chart_grid.detach_chart(0)
        _pump(qt_app)
        assert window.chart_grid.is_detached(0)
        assert window._chart_popouts[0] is detached
        detached.close()
        _pump(qt_app)
        assert not window.chart_grid.is_detached(0)
        assert 0 not in window._chart_popouts
    finally:
        if window is not None:
            window.shutdown()
            window.close()
        else:
            bridge.shutdown()
        _pump(qt_app)
