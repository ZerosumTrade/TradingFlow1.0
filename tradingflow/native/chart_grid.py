"""1/2/4 chart grid and synchronized detached panes for TradingFlow.

``GridChart`` only extends ``MarketChart`` interaction hooks; all candle,
depth, indicator and painting logic remains in :mod:`tradingflow.native.chart`.
This module owns layout, per-pane context, viewport/crosshair synchronization
and the placeholder/detach lifecycle.
"""
from __future__ import annotations

import bisect
import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QPointF, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .chart import MarketChart, _clamp
from .widgets import Segmented, display_symbol, make_button, make_label, palette

CHART_TIMEFRAMES: Tuple[str, ...] = ("1m", "5m", "15m", "1h", "4h", "1d")
_LAYOUTS = (1, 2, 4)


def _finite(value: Any) -> Optional[float]:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _ranges_close(left: Any, right: Any) -> bool:
    if not isinstance(left, (list, tuple)) or not isinstance(right, (list, tuple)):
        return False
    if len(left) != 2 or len(right) != 2:
        return False
    for a, b in zip(left, right):
        fa, fb = _finite(a), _finite(b)
        if fa is None or fb is None:
            return False
        if abs(fa - fb) > max(1.0, abs(fa), abs(fb)) * 1e-7:
            return False
    return True


class GridChart(MarketChart):
    """MarketChart with non-painting hooks used by the grid synchronizer."""

    viewChanged = Signal(object)
    uiConfigChanged = Signal(dict)

    def __init__(self, bridge: Any, ui_config: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        self._grid_syncing = False
        super().__init__(bridge, ui_config=ui_config, parent=parent)
        # MarketChart's standalone minimum (400x240) is too large for two
        # columns at 1366x768.  Its painter already has compact/small-pane
        # branches, so the grid can safely use a smaller logical minimum.
        self.setMinimumSize(160, 80)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(160, 80)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(480, 300)

    def _emit_crosshair(self, payload: Dict[str, Any]) -> None:
        if not self._grid_syncing and isinstance(payload, dict) and payload.get("active") and payload.get("kind") == "kline":
            try:
                payload = dict(payload)
                layout = self._kline_layout()
                rect = layout["price_rect"]
                top = float(rect.top())
                height = max(1.0, float(rect.height()))
                y = _finite(payload.get("y"))
                payload["plot_top"] = top
                payload["plot_height"] = height
                if y is not None:
                    payload["y_fraction"] = _clamp((y - top) / height, 0.0, 1.0)
            except Exception:
                pass
        if not self._grid_syncing:
            super()._emit_crosshair(payload)

    def notify_view_changed(self) -> None:
        if self._grid_syncing:
            return
        self.viewChanged.emit(self.view_state())

    def view_state(self) -> Dict[str, Any]:
        state: Dict[str, Any] = {
            "kind": "depth" if self._depth_mode else "kline",
            "symbol": self._symbol,
            "timeframe": self._timeframe,
            "mode": self._mode,
            "spacing": float(self._spacing),
            "right_offset": float(self._right_offset),
            "range": self.visible_time_range(),
        }
        return state

    def _time_at_index(self, index: float) -> Optional[float]:
        times = self._bar_times
        if not times:
            return None
        if len(times) == 1:
            return float(times[0]) + (float(index) * self._tf_ms())
        if index <= 0:
            return float(times[0]) + float(index) * self._tf_ms()
        if index >= len(times) - 1:
            return float(times[-1]) + float(index - (len(times) - 1)) * self._tf_ms()
        lo = int(math.floor(index))
        frac = float(index - lo)
        return float(times[lo]) + (float(times[lo + 1]) - float(times[lo])) * frac

    def _index_at_time(self, timestamp: float) -> Optional[float]:
        times = self._bar_times
        if not times:
            return None
        if len(times) == 1:
            return (float(timestamp) - float(times[0])) / max(1.0, float(self._tf_ms()))
        pos = bisect.bisect_left(times, timestamp)
        if pos <= 0:
            return (float(timestamp) - float(times[0])) / max(1.0, float(self._tf_ms()))
        if pos >= len(times):
            return float(len(times) - 1) + (float(timestamp) - float(times[-1])) / max(1.0, float(self._tf_ms()))
        left, right = float(times[pos - 1]), float(times[pos])
        if right <= left:
            return float(pos)
        return float(pos - 1) + (float(timestamp) - left) / (right - left)

    def visible_time_range(self) -> Optional[Tuple[float, float]]:
        if self._depth_mode or not self._klines:
            return None
        try:
            layout = self._kline_layout()
            view = self._kline_view(layout)
            start = self._time_at_index(float(view["left_idx"]))
            end = self._time_at_index(float(view["right_edge"]))
            if start is None or end is None or end <= start:
                return None
            return (float(start), float(end))
        except Exception:
            return None

    def apply_view_state(self, state: Optional[Dict[str, Any]]) -> bool:
        """Apply another pane's visible time domain without emitting a signal."""
        if not isinstance(state, dict) or state.get("kind") != "kline" or self._depth_mode or not self._klines:
            return False
        time_range = state.get("range")
        if not isinstance(time_range, (list, tuple)) or len(time_range) != 2:
            return False
        start, end = _finite(time_range[0]), _finite(time_range[1])
        if start is None or end is None or end <= start:
            return False
        self._grid_syncing = True
        try:
            layout = self._kline_layout()
            plot_width = max(1.0, float(layout["price_rect"].width()))
            visible_bars = (end - start) / max(1.0, float(self._tf_ms()))
            if visible_bars <= 0.05:
                return False
            self._spacing = _clamp(plot_width / visible_bars, *self._spacing_bounds())
            right_edge = self._index_at_time(end)
            if right_edge is None:
                return False
            self._right_offset = (len(self._klines) - 1) + self._right_padding() - right_edge
            self._clamp_view()
            self.update()
            return True
        except Exception:
            return False
        finally:
            self._grid_syncing = False

    def apply_crosshair(self, payload: Optional[Dict[str, Any]]) -> bool:
        """Mirror a kline crosshair by timestamp/price, suppressing echo."""
        self._grid_syncing = True
        try:
            if not isinstance(payload, dict) or not payload.get("active") or payload.get("kind") != "kline":
                self._hover_pos = None
                self.unsetCursor()
                self.update()
                return False
            if self._depth_mode or not self._klines or not self._symbol:
                self._hover_pos = None
                self.update()
                return False
            timestamp = _finite(payload.get("time"))
            if timestamp is None:
                return False
            index = self._bar_index_for_time(timestamp)
            if index is None:
                nearest = self._index_at_time(timestamp)
                if nearest is None:
                    return False
                index = max(0, min(len(self._klines) - 1, int(round(nearest))))
            layout = self._kline_layout()
            view = self._kline_view(layout)
            rect = layout["price_rect"]
            x = _clamp(float(view["x_of_index"](index)), float(layout["left"]), float(layout["right"]))
            fraction = _finite(payload.get("y_fraction"))
            price = _finite(payload.get("price"))
            if str(payload.get("symbol") or "") == self._symbol and price is not None:
                y = float(view["y_of"](price))
            elif fraction is not None:
                y = float(rect.top()) + fraction * max(1.0, float(rect.height()))
            else:
                y = float(rect.center().y())
            y = _clamp(y, float(rect.top()), float(rect.bottom()))
            self._hover_pos = QPointF(x, y)
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()
            return True
        except Exception:
            return False
        finally:
            self._grid_syncing = False

    def resume(self) -> None:
        """Revive a pane hidden by a layout change without resetting its view."""
        if not self._stopped:
            return
        self._revive()
        self._load_active()
        self._apply_timer_plan()
        self.update()

    def _on_kline_ok(self, seq: int, payload: Any, _force: bool = False) -> None:
        super()._on_kline_ok(seq, payload, _force=_force)
        self.notify_view_changed()

    def wheelEvent(self, event: Any) -> None:  # noqa: N802
        super().wheelEvent(event)
        self.notify_view_changed()

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        if self._dragging or self._replay_scrub_dragging:
            self.notify_view_changed()

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        super().mouseReleaseEvent(event)
        self.notify_view_changed()

    def _drag_to(self, pos: QPointF) -> None:
        super()._drag_to(pos)
        self.notify_view_changed()

    def reset_view(self) -> None:
        super().reset_view()
        self.notify_view_changed()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.notify_view_changed()

    def _on_pine_settings_ui_changed(self, new_ui: Any) -> None:
        super()._on_pine_settings_ui_changed(new_ui)
        self.uiConfigChanged.emit(copy.deepcopy(self._ui))


class ChartPlaceholder(QFrame):
    """Grid-cell placeholder shown while its chart lives in another window."""

    def __init__(self, index: int, restore: Any, ui: Optional[Dict[str, Any]] = None) -> None:
        super().__init__()
        self._index = int(index)
        self.setObjectName("chartGridPlaceholder")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        p = palette(ui or {})
        self.setStyleSheet(
            "QFrame#chartGridPlaceholder { background: %(panel_alt)s; border: 1px dashed %(border)s; }"
            "QLabel { color: %(muted)s; background: transparent; }" % p
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(5)
        lay.addStretch(1)
        title = make_label("图 %d · 已独立显示" % (self._index + 1), "secondary", size=11, bold=True, ui=ui)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)
        hint = make_label("关闭独立窗口后自动回到此占位", "muted", size=9, wrap=True, ui=ui)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(hint)
        back = make_button("收回图表", variant="tool", tooltip="关闭独立窗口并把图表放回主网格")
        back.clicked.connect(lambda _checked=False: restore(self._index))
        lay.addWidget(back, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)


class ChartPane(QFrame):
    """One chart plus compact per-pane symbol/timeframe/detach controls."""

    def __init__(self, grid: "ChartGrid", index: int, ui: Optional[Dict[str, Any]] = None) -> None:
        super().__init__()
        self._grid = grid
        self._index = int(index)
        self._ui = ui or {}
        self._updating = False
        self.setObjectName("chartGridPane")
        self.setMinimumSize(190, 110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.header = QFrame()
        self.header.setObjectName("chartGridPaneHeader")
        self.header.setFixedHeight(26)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(4, 2, 4, 2)
        h.setSpacing(3)
        self.index_label = make_label(str(self._index + 1), "muted", size=9, bold=True, mono=True, ui=self._ui)
        self.index_label.setFixedWidth(16)
        self.index_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.index_label.setToolTip("图 %d" % (self._index + 1))
        h.addWidget(self.index_label)
        self.symbol_combo = QComboBox()
        self.symbol_combo.setEditable(True)
        self.symbol_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.symbol_combo.setMinimumWidth(72)
        self.symbol_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.symbol_combo.setToolTip("本图标的；主工具栏切换标的时同步全部图，独立窗口在联动开启时同步主窗")
        self.symbol_combo.currentIndexChanged.connect(self._on_symbol_changed)
        self.symbol_combo.lineEdit().returnPressed.connect(self._commit_symbol)
        h.addWidget(self.symbol_combo, 1)
        self.tf_combo = QComboBox()
        self.tf_combo.setMinimumWidth(52)
        self.tf_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.tf_combo.setToolTip("本图周期；各图可独立切换")
        for tf in CHART_TIMEFRAMES:
            self.tf_combo.addItem(tf, tf)
        self.tf_combo.currentIndexChanged.connect(self._on_timeframe_changed)
        h.addWidget(self.tf_combo)
        self.detach_btn = QPushButton("⧉")
        self.detach_btn.setFixedSize(22, 22)
        self.detach_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.detach_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detach_btn.setToolTip("在独立窗口打开本图；可跨屏拖动，关闭后恢复占位")
        self.detach_btn.clicked.connect(lambda _checked=False: self._grid.detach_chart(self._index))
        h.addWidget(self.detach_btn)
        lay.addWidget(self.header)

        self.chart = GridChart(grid.bridge, ui_config=grid.ui_config, parent=self)
        self.chart.viewChanged.connect(lambda state, c=self.chart: self._grid._on_view_changed(c, state))
        self.chart.crosshairChanged.connect(lambda payload, c=self.chart: self._grid._on_crosshair(c, payload))
        self.chart.dataUpdated.connect(lambda payload, c=self.chart: self._grid._on_data_updated(c, payload))
        self.chart.errorOccurred.connect(lambda message, c=self.chart: self._grid._on_chart_error(c, message))
        self.chart.uiConfigChanged.connect(lambda new_ui, c=self.chart: self._grid._on_chart_ui_config(c, new_ui))
        self.chart.installEventFilter(self)
        lay.addWidget(self.chart, 1)
        self._apply_style(False)

    @property
    def index(self) -> int:
        return self._index

    def _apply_style(self, active: bool) -> None:
        p = palette(self._ui)
        border = p["accent"] if active else p["border_light"]
        self.setStyleSheet(
            "QFrame#chartGridPane { background: %(panel)s; border: 1px solid %(border)s; }"
            "QFrame#chartGridPaneHeader { background: %(panel_alt)s; border: none;"
            " border-bottom: 1px solid %(border_light)s; }" % {"panel": p["panel"], "panel_alt": p["panel_alt"], "border": border, "border_light": p["border_light"]}
        )

    def set_active(self, active: bool) -> None:
        self._apply_style(bool(active))

    def set_symbols(self, symbols: Sequence[Dict[str, Any]], current: str = "") -> None:
        self._updating = True
        try:
            selected = str(current or self.chart.symbol or "")
            self.symbol_combo.clear()
            for meta in symbols:
                symbol = str(meta.get("symbol") or "")
                if not symbol:
                    continue
                self.symbol_combo.addItem(display_symbol(symbol, meta) or symbol, symbol)
            if selected and self.symbol_combo.findData(selected) < 0:
                self.symbol_combo.addItem(selected, selected)
            index = max(0, self.symbol_combo.findData(selected))
            self.symbol_combo.setCurrentIndex(index)
        finally:
            self._updating = False

    def sync_controls(self, symbol: str, timeframe: str) -> None:
        self._updating = True
        try:
            index = self.symbol_combo.findData(str(symbol or ""))
            if index < 0 and symbol:
                self.symbol_combo.addItem(str(symbol), str(symbol))
                index = self.symbol_combo.count() - 1
            if index >= 0:
                self.symbol_combo.setCurrentIndex(index)
            tf_index = self.tf_combo.findData(str(timeframe or ""))
            if tf_index >= 0:
                self.tf_combo.setCurrentIndex(tf_index)
        finally:
            self._updating = False

    def _on_symbol_changed(self, _index: int) -> None:
        if self._updating:
            return
        self._commit_symbol()

    def _commit_symbol(self) -> None:
        if self._updating:
            return
        symbol = str(self.symbol_combo.currentData() or self.symbol_combo.currentText() or "").strip()
        if symbol:
            self._grid.set_pane_symbol(self._index, symbol)

    def _on_timeframe_changed(self, index: int) -> None:
        if self._updating or index < 0:
            return
        tf = str(self.tf_combo.itemData(index) or "")
        if tf:
            self._grid.set_pane_timeframe(self._index, tf)

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if watched is self.chart and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            self._grid.set_active_pane(self._index)
        return False


class ChartGrid(QWidget):
    """Grid container coordinating independent MarketChart instances."""

    layoutChanged = Signal(int)
    syncChanged = Signal(bool)
    activePaneChanged = Signal(int)
    contextChanged = Signal()
    symbolChanged = Signal(str, object)
    chartDetached = Signal(int, object)
    chartRestored = Signal(int)
    errorOccurred = Signal(str)
    dataUpdated = Signal(dict)
    crosshairChanged = Signal(dict)
    uiConfigChanged = Signal(dict)

    def __init__(
        self,
        bridge: Any,
        ui_config: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
        *,
        symbols: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self.ui_config: Dict[str, Any] = copy.deepcopy(ui_config) if isinstance(ui_config, dict) else {}
        self._layout_count = 1
        self._sync_enabled = True
        self._active_index = 0
        self._context_ready = False
        self._mode = "live"
        self._symbols: List[Dict[str, Any]] = [dict(s) for s in (symbols or []) if isinstance(s, dict) and s.get("symbol")]
        self._meta: Dict[str, Dict[str, Any]] = {str(s["symbol"]): dict(s) for s in self._symbols}
        self._states: List[Dict[str, Any]] = [
            {"symbol": "", "timeframe": "15m", "depth": False} for _ in range(4)
        ]
        self._activated = [False] * 4
        self._syncing = False
        self._shared_view_state: Optional[Dict[str, Any]] = None
        self._last_view_source: Optional[int] = None
        self._crosshair_payload: Optional[Dict[str, Any]] = None
        self._windows: Dict[int, Any] = {}
        self._placeholders: Dict[int, ChartPlaceholder] = {}
        self.setObjectName("chartGrid")
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.toolbar = self._build_toolbar()
        root.addWidget(self.toolbar)
        self.grid_container = QWidget()
        self.grid_container.setObjectName("chartGridContainer")
        self._grid = QGridLayout(self.grid_container)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(4)
        self._grid.setVerticalSpacing(4)
        root.addWidget(self.grid_container, 1)

        self._panes: List[ChartPane] = []
        for index in range(4):
            pane = ChartPane(self, index, self.ui_config)
            pane.set_symbols(self._symbols)
            pane.sync_controls("", "15m")
            pane.chart.stop()
            self._panes.append(pane)
        self._apply_layout()

    @property
    def primary_chart(self) -> GridChart:
        return self._panes[0].chart

    @property
    def charts(self) -> List[GridChart]:
        return [pane.chart for pane in self._panes]

    @property
    def panes(self) -> List[ChartPane]:
        return list(self._panes)

    @property
    def layout_count(self) -> int:
        return self._layout_count

    @property
    def sync_enabled(self) -> bool:
        return self._sync_enabled

    @property
    def active_index(self) -> int:
        return self._active_index

    def _build_toolbar(self) -> QFrame:
        p = palette(self.ui_config)
        bar = QFrame()
        bar.setObjectName("chartGridToolbar")
        bar.setFixedHeight(28)
        bar.setStyleSheet(
            "QFrame#chartGridToolbar { background: %(toolbar)s; border: none;"
            " border-bottom: 1px solid %(toolbar_border)s; }" % p
        )
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(5)
        title = make_label("图表", "secondary", size=9, bold=True, ui=self.ui_config)
        lay.addWidget(title)
        self.layout_seg = Segmented(
            [("1", "1图"), ("2", "2图"), ("4", "4图")],
            variant="segment",
            ui=self.ui_config,
            tooltips={"1": "单图布局", "2": "双图并排", "4": "2×2 四图网格"},
        )
        self.layout_seg.set_value("1")
        self.layout_seg.changed.connect(self._on_layout_selected)
        lay.addWidget(self.layout_seg)
        self.sync_btn = make_button(
            "联动",
            variant="tool",
            tooltip="共享时间范围与十字光标；关闭后各图可独立平移/缩放",
            checkable=True,
        )
        self.sync_btn.setChecked(True)
        self.sync_btn.setFont(_theme_font(self.ui_config))
        self.sync_btn.clicked.connect(self._on_sync_clicked)
        lay.addWidget(self.sync_btn)
        lay.addStretch(1)
        hint = make_label("每格独立周期 · ⧉ 跨屏独立窗口", "muted", size=8, ui=self.ui_config)
        lay.addWidget(hint)
        return bar

    def _on_layout_selected(self, value: str) -> None:
        self.set_layout(int(value))

    def _on_sync_clicked(self, checked: bool) -> None:
        self.set_sync_enabled(bool(checked))

    def set_layout(self, count: int) -> None:
        count = int(count)
        if count not in _LAYOUTS:
            raise ValueError("chart layout must be 1, 2 or 4")
        if count == self._layout_count:
            return
        self._layout_count = count
        self.layout_seg.set_value(str(count))
        self._apply_layout()
        self.layoutChanged.emit(count)
        self.contextChanged.emit()

    def _apply_layout(self) -> None:
        while self._grid.count():
            self._grid.takeAt(0)
        rows, cols = (1, 1) if self._layout_count == 1 else ((1, 2) if self._layout_count == 2 else (2, 2))
        for row in range(2):
            self._grid.setRowStretch(row, 1 if row < rows else 0)
        for col in range(2):
            self._grid.setColumnStretch(col, 1 if col < cols else 0)
        for index, pane in enumerate(self._panes):
            detached = index in self._windows
            if index >= self._layout_count:
                if not detached:
                    pane.hide()
                placeholder = self._placeholders.get(index)
                if placeholder is not None:
                    placeholder.hide()
                if self._activated[index] and not detached:
                    pane.chart.stop()
                continue
            row, col = divmod(index, cols)
            if detached:
                placeholder = self._placeholders.get(index)
                if placeholder is None:
                    placeholder = ChartPlaceholder(index, self.restore_chart, self.ui_config)
                    self._placeholders[index] = placeholder
                self._grid.addWidget(placeholder, row, col)
                placeholder.show()
            else:
                self._grid.addWidget(pane, row, col)
                pane.show()
                if self._context_ready:
                    self._activate_index(index)
        self.grid_container.updateGeometry()

    def initialize(self, symbol: str, timeframe: str = "15m", mode: str = "live", meta: Optional[Dict[str, Any]] = None) -> None:
        self._mode = str(mode or "live")
        if meta:
            self._meta[str(symbol)] = dict(meta)
        for state in self._states:
            state["symbol"] = str(symbol or "")
            state["timeframe"] = str(timeframe or "15m")
            state["depth"] = False
        self._context_ready = True
        self._shared_view_state = None
        self._last_view_source = None
        self._crosshair_payload = None
        for pane in self._panes:
            pane.sync_controls(str(symbol or ""), str(timeframe or "15m"))
        for index in range(self._layout_count):
            if index not in self._windows:
                self._activate_index(index, force=True)
        self.contextChanged.emit()

    def _ensure_context(self) -> None:
        if self._context_ready:
            return
        primary = self.primary_chart
        self.initialize(primary.symbol, primary.timeframe, primary.mode)

    def _activate_index(self, index: int, force: bool = False) -> None:
        if not (0 <= index < 4) or index in self._windows:
            return
        chart = self._panes[index].chart
        state = self._states[index]
        if force or not self._activated[index]:
            self._syncing = True
            try:
                chart.set_mode(self._mode)
                chart.set_depth_mode(bool(state.get("depth")))
                chart.set_timeframe(str(state.get("timeframe") or "15m"))
                chart.set_symbol(str(state.get("symbol") or ""), self._meta.get(str(state.get("symbol") or "")))
            finally:
                self._syncing = False
            self._activated[index] = True
        else:
            chart.resume()

    def set_active_pane(self, index: int) -> None:
        index = int(index)
        if not (0 <= index < 4) or index == self._active_index:
            return
        self._active_index = index
        for pane_index, pane in enumerate(self._panes):
            pane.set_active(pane_index == index)
        self.activePaneChanged.emit(index)

    def set_symbols(self, symbols: Sequence[Dict[str, Any]]) -> None:
        self._symbols = [dict(s) for s in (symbols or []) if isinstance(s, dict) and s.get("symbol")]
        self._meta = {str(s["symbol"]): dict(s) for s in self._symbols}
        for index, pane in enumerate(self._panes):
            pane.set_symbols(self._symbols, str(self._states[index].get("symbol") or ""))

    def meta_for_symbol(self, symbol: str) -> Dict[str, Any]:
        return dict(self._meta.get(str(symbol or "")) or {})

    def chart_at(self, index: int) -> Optional[GridChart]:
        if not (0 <= int(index) < 4):
            return None
        return self._panes[int(index)].chart

    def is_detached(self, index: int) -> bool:
        return int(index) in self._windows

    def window_at(self, index: int) -> Any:
        return self._windows.get(int(index))

    def set_symbol(self, symbol: str, meta: Optional[Dict[str, Any]] = None) -> None:
        self._ensure_context()
        symbol = str(symbol or "").strip()
        if meta:
            self._meta[symbol] = dict(meta)
        # The main toolbar is an explicit group action.  Per-pane selectors stay
        # local; detached panes additionally mirror changes back when linked.
        targets = [i for i, active in enumerate(self._activated) if active]
        self._syncing = True
        try:
            for index in targets:
                self._states[index]["symbol"] = symbol
                self._states[index]["depth"] = False
                chart = self._panes[index].chart
                chart.set_depth_mode(False)
                chart.set_symbol(symbol, self._meta.get(symbol))
                self._panes[index].sync_controls(symbol, str(self._states[index].get("timeframe") or "15m"))
        finally:
            self._syncing = False
        self._shared_view_state = None
        self._last_view_source = None
        self._crosshair_payload = None
        self.symbolChanged.emit(symbol, dict(self._meta.get(symbol) or {}))
        self.contextChanged.emit()

    def set_pane_symbol(self, index: int, symbol: str) -> None:
        if self.is_detached(index) and self._sync_enabled:
            self.set_symbol(symbol)
            return
        self._ensure_context()
        index = int(index)
        if not (0 <= index < 4):
            return
        symbol = str(symbol or "").strip()
        self._states[index]["symbol"] = symbol
        self._states[index]["depth"] = False
        self._syncing = True
        try:
            chart = self._panes[index].chart
            chart.set_depth_mode(False)
            chart.set_symbol(symbol, self._meta.get(symbol))
            self._panes[index].sync_controls(symbol, str(self._states[index].get("timeframe") or "15m"))
        finally:
            self._syncing = False
        self.contextChanged.emit()

    def set_timeframe(self, timeframe: str) -> None:
        self._ensure_context()
        timeframe = str(timeframe or "")
        if timeframe not in CHART_TIMEFRAMES:
            return
        self._syncing = True
        try:
            for index, state in enumerate(self._states):
                state["timeframe"] = timeframe
                if self._activated[index]:
                    self._panes[index].chart.set_timeframe(timeframe)
                self._panes[index].sync_controls(str(state.get("symbol") or ""), timeframe)
        finally:
            self._syncing = False
        self._shared_view_state = None
        self.contextChanged.emit()

    def shift_time_bars(self, delta: int) -> bool:
        charts = self.charts[: self.layout_count] if self.sync_enabled else [self.chart_at(self.active_index)]
        moved = False
        for chart in charts:
            if chart is not None:
                moved = bool(chart.shift_time_bars(delta)) or moved
        return moved

    def set_pane_timeframe(self, index: int, timeframe: str) -> None:
        self._ensure_context()
        index = int(index)
        timeframe = str(timeframe or "")
        if not (0 <= index < 4) or timeframe not in CHART_TIMEFRAMES:
            return
        self._states[index]["timeframe"] = timeframe
        self._syncing = True
        try:
            if self._activated[index]:
                self._panes[index].chart.set_timeframe(timeframe)
            self._panes[index].sync_controls(str(self._states[index].get("symbol") or ""), timeframe)
        finally:
            self._syncing = False
        self.contextChanged.emit()

    def set_mode(self, mode: str) -> None:
        self._ensure_context()
        self._mode = str(mode or "live")
        self._syncing = True
        try:
            for index, active in enumerate(self._activated):
                if active:
                    self._panes[index].chart.set_mode(self._mode)
        finally:
            self._syncing = False
        self.contextChanged.emit()

    def set_depth_mode(self, enabled: bool) -> None:
        self._ensure_context()
        enabled = bool(enabled)
        self._syncing = True
        try:
            for index, state in enumerate(self._states):
                state["depth"] = enabled
                if self._activated[index]:
                    self._panes[index].chart.set_depth_mode(enabled)
        finally:
            self._syncing = False
        self.contextChanged.emit()

    def set_markers(self, markers: list, timeframe: Optional[str] = None) -> None:
        for index, active in enumerate(self._activated):
            if active:
                self._panes[index].chart.set_markers(markers, timeframe)

    def apply_ui_config(self, ui: Optional[Dict[str, Any]]) -> None:
        if isinstance(ui, dict):
            self.ui_config = copy.deepcopy(ui)
        self._syncing = True
        try:
            for pane in self._panes:
                pane.chart.apply_ui_config(self.ui_config)
        finally:
            self._syncing = False

    def refresh_now(self) -> None:
        for index, active in enumerate(self._activated):
            if active:
                self._panes[index].chart.refresh_now()

    def reset_view(self) -> None:
        for index, active in enumerate(self._activated):
            if active:
                self._panes[index].chart.reset_view()

    def set_sync_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._sync_enabled:
            return
        self._sync_enabled = enabled
        self.sync_btn.blockSignals(True)
        self.sync_btn.setChecked(enabled)
        self.sync_btn.blockSignals(False)
        if enabled:
            primary = self.primary_chart
            self._syncing = True
            try:
                for index, active in enumerate(self._activated):
                    if index == 0:
                        continue
                    state = self._states[index]
                    chart = self._panes[index].chart
                    chart.set_depth_mode(bool(state.get("depth")))
            finally:
                self._syncing = False
            self._shared_view_state = primary.view_state()
            self._broadcast_view(0, self._shared_view_state)
            if self._crosshair_payload:
                for index, active in enumerate(self._activated):
                    if index != 0 and active:
                        self._panes[index].chart.apply_crosshair(self._crosshair_payload)
        self.syncChanged.emit(enabled)
        self.contextChanged.emit()

    def _on_view_changed(self, chart: GridChart, state: Dict[str, Any]) -> None:
        if self._syncing:
            return
        index = self.charts.index(chart)
        shared = self._shared_view_state
        if self._sync_enabled and shared and _ranges_close((shared or {}).get("range"), state.get("range")):
            return
        self.set_active_pane(index)
        if not self._sync_enabled:
            return
        time_range = state.get("range")
        if time_range is None:
            return
        self._shared_view_state = copy.deepcopy(state)
        self._last_view_source = index
        self._broadcast_view(index, state)

    def _broadcast_view(self, source: int, state: Dict[str, Any]) -> None:
        for index, active in enumerate(self._activated):
            if index == source or not active:
                continue
            self._panes[index].chart.apply_view_state(state)

    def _on_crosshair(self, chart: GridChart, payload: Dict[str, Any]) -> None:
        if self._syncing or not isinstance(payload, dict):
            return
        index = self.charts.index(chart)
        if payload.get("active"):
            self.set_active_pane(index)
        if not self._sync_enabled:
            return
        self._crosshair_payload = copy.deepcopy(payload)
        for target, active in enumerate(self._activated):
            if target != index and active:
                self._panes[target].chart.apply_crosshair(payload)
        self.crosshairChanged.emit(copy.deepcopy(payload))

    def _on_data_updated(self, chart: GridChart, payload: Dict[str, Any]) -> None:
        self.dataUpdated.emit(payload)
        if self._syncing or not self._sync_enabled or not self._shared_view_state:
            return
        index = self.charts.index(chart)
        if index == self._last_view_source:
            return
        chart.apply_view_state(self._shared_view_state)

    def _on_chart_error(self, chart: GridChart, message: str) -> None:
        self.errorOccurred.emit(str(message or "图表刷新失败"))

    def _on_chart_ui_config(self, chart: GridChart, new_ui: Dict[str, Any]) -> None:
        if self._syncing or not isinstance(new_ui, dict):
            return
        self.ui_config = copy.deepcopy(new_ui)
        self._syncing = True
        try:
            for pane in self._panes:
                if pane.chart is not chart:
                    pane.chart.apply_ui_config(self.ui_config)
        finally:
            self._syncing = False
        self.uiConfigChanged.emit(copy.deepcopy(self.ui_config))

    def detach_chart(self, index: int) -> Any:
        self._ensure_context()
        index = int(index)
        if not (0 <= index < self._layout_count):
            raise ValueError("chart index is not visible in the current layout")
        existing = self._windows.get(index)
        if existing is not None:
            if existing.isMinimized():
                existing.showNormal()
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return existing
        from .chart_window import ChartWindow

        pane = self._panes[index]
        self._grid.removeWidget(pane)
        pane.hide()
        placeholder = ChartPlaceholder(index, self.restore_chart, self.ui_config)
        self._placeholders[index] = placeholder
        rows, cols = (1, 1) if self._layout_count == 1 else ((1, 2) if self._layout_count == 2 else (2, 2))
        row, col = divmod(index, cols)
        self._grid.addWidget(placeholder, row, col)
        placeholder.show()
        window = ChartWindow(pane, index, self.ui_config, self.window() or self)
        window.closed.connect(lambda i=index: self.restore_chart(i))
        self._windows[index] = window
        window.show()
        self.set_active_pane(index)
        self.chartDetached.emit(index, window)
        self.contextChanged.emit()
        return window

    def restore_chart(self, index: int) -> None:
        index = int(index)
        window = self._windows.pop(index, None)
        placeholder = self._placeholders.pop(index, None)
        if window is None and placeholder is None:
            return
        if window is not None:
            try:
                pane = window.take_content()
            except Exception:
                pane = None
            if pane is None:
                pane = self._panes[index]
            try:
                window.hide()
                window.deleteLater()
            except Exception:
                pass
        if placeholder is not None:
            try:
                self._grid.removeWidget(placeholder)
                placeholder.setParent(None)
                placeholder.deleteLater()
            except Exception:
                pass
        self._apply_layout()
        if index < self._layout_count:
            self._panes[index].show()
        self.chartRestored.emit(index)
        self.contextChanged.emit()

    def close_all_windows(self) -> None:
        for index in list(self._windows):
            self.restore_chart(index)

    def stop(self) -> None:
        self.close_all_windows()
        for chart in self.charts:
            chart.stop()


def _theme_font(ui: Optional[Dict[str, Any]]) -> Any:
    from . import theme

    return theme.font(9, False, False, ui)


__all__ = ["CHART_TIMEFRAMES", "ChartGrid", "GridChart"]
