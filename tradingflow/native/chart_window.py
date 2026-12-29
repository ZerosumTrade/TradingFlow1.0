"""Native top-level window for a detached chart-grid pane.

The pane is reparented, not copied: its :class:`MarketChart` instance, data,
view state and signal connections stay alive while the user drags the window to
another monitor.  Closing the window asks ``ChartGrid`` to put the same pane
back into its grid cell.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from . import theme as _theme
from .card_windows import CardWindow
from .widgets import make_badge, make_button, make_label, palette, set_badge


class ChartWindow(CardWindow):
    """A freely movable native chart window sharing its pane with the grid."""

    def __init__(
        self,
        pane: QWidget,
        index: int,
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(
            "行情图表 · TradingFlow",
            None,
            ui=ui,
            parent=parent,
            size=(1080, 720),
            minimum=(520, 360),
            name="chart-grid-%d" % (int(index) + 1),
        )
        self._pane = pane
        self._index = int(index)
        self._shown_once = False
        p = palette(ui or {})

        host = QWidget()
        host.setObjectName("chartGridWindowHost")
        host.setStyleSheet("QWidget#chartGridWindowHost { background: %s; }" % p["panel"])
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QFrame()
        head.setObjectName("chartGridWindowHead")
        head.setFixedHeight(38)
        head.setStyleSheet(
            "QFrame#chartGridWindowHead { background: %(panel_alt)s; border: none;"
            " border-bottom: 1px solid %(border_light)s; }" % p
        )
        h = QHBoxLayout(head)
        h.setContentsMargins(10, 0, 10, 0)
        h.setSpacing(6)
        self.symbol_label = make_label("—", "secondary", size=12, bold=True, mono=True, ui=ui)
        h.addWidget(self.symbol_label)
        self.type_badge = make_badge("永续", "badge-blue")
        h.addWidget(self.type_badge)
        self.only_badge = make_badge("仅行情", "badge-warn")
        self.only_badge.setVisible(False)
        h.addWidget(self.only_badge)
        self.tf_label = make_label("—", "muted", size=10, mono=True, ui=ui)
        h.addWidget(self.tf_label)
        self.mode_label = make_label("", "muted", size=9, ui=ui)
        h.addWidget(self.mode_label)
        self.link_label = make_label("联动", "accent", size=9, bold=True, ui=ui)
        self.link_label.setToolTip("与主网格共享标的、时间范围与十字光标；可在主网格工具栏关闭联动")
        h.addWidget(self.link_label)
        h.addStretch(1)
        self.reset_btn = make_button("重置视图", variant="tool", tooltip="重置图表视图（R）")
        self.reset_btn.setFont(_theme.font(10, False, False, ui))
        self.reset_btn.clicked.connect(self._reset)
        h.addWidget(self.reset_btn)
        self.refresh_btn = make_button("刷新", variant="tool", tooltip="刷新当前图表（F5）")
        self.refresh_btn.setFont(_theme.font(10, False, False, ui))
        self.refresh_btn.clicked.connect(self._refresh)
        h.addWidget(self.refresh_btn)
        lay.addWidget(head)
        lay.addWidget(pane, 1)
        self.set_content(host)
        self._host = host

    @property
    def pane(self) -> QWidget:
        return self._pane

    @property
    def chart(self) -> Optional[QWidget]:
        return getattr(self._pane, "chart", None)

    def _reset(self) -> None:
        chart = self.chart
        if chart is not None:
            try:
                chart.reset_view()
            except Exception:
                pass

    def _refresh(self) -> None:
        chart = self.chart
        if chart is not None:
            try:
                chart.refresh_now()
            except Exception:
                pass

    def update_header(
        self,
        symbol_text: str,
        type_text: str,
        type_role: str,
        only_market: bool,
        tf_text: str,
        mode_text: str = "",
    ) -> None:
        try:
            self.symbol_label.setText(str(symbol_text or "—"))
            set_badge(self.type_badge, str(type_text or "—"), str(type_role or "badge"))
            self.only_badge.setVisible(bool(only_market))
            self.tf_label.setText(str(tf_text or "—"))
            self.mode_label.setText(str(mode_text or ""))
            self.setWindowTitle("行情图表 · %s · %s · TradingFlow" % (symbol_text or "—", tf_text or "—"))
        except Exception:
            pass

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._shown_once:
            self._shown_once = True
            # Logical pixels are DPR-independent.  Clamp only the first show so
            # subsequent moves/resizes (including cross-monitor drags) stick.
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                width = min(self.width(), max(520, available.width() - 80))
                height = min(self.height(), max(360, available.height() - 80))
                self.resize(width, height)
                self.move(available.center() - self.rect().center())
        self._pane.show()


__all__ = ["ChartWindow"]
