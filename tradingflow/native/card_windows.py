"""独立卡片窗口（v2）：CardWindow 基础顶层窗口 + ChartPopout（图表独立窗口）。

* 底部四卡（策略因子 / 回测报告 / 深度盘口 / 运行日志）使用**新实例**承载；
* Watchlist / OrderPanel / Chart 通过 reparent 现有控件进入 CardWindow，关闭时由
  MainWindow 收回原 splitter / 布局（ChartPopout.take_chart）。
* 窗口使用原生边框，可自由缩放 / 最大化 / 最小化；关闭只隐藏或通知主窗，不退出程序。
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .widgets import (
    inst_type_label,
    inst_type_role,
    is_tradable_meta,
    make_badge,
    make_button,
    make_label,
    palette,
    repolish,
    set_badge,
)


class CardWindow(QWidget):
    """独立顶层窗口：承载一个卡片控件；关闭时发出 ``closed``（不销毁内容）。"""

    closed = Signal()

    def __init__(
        self,
        title: str,
        content: Optional[QWidget] = None,
        *,
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
        size: tuple = (1100, 760),
        minimum: tuple = (720, 480),
        name: str = "",
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self._ui = ui or {}
        self._allow_close = True
        self._name = name or title
        self.setObjectName("cardWindow")
        self.setWindowTitle(str(title))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMinimumSize(int(minimum[0]), int(minimum[1]))
        self.resize(int(size[0]), int(size[1]))
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(0)
        self._content: Optional[QWidget] = None
        if content is not None:
            self.set_content(content)
        self.setStyleSheet(
            "QWidget#cardWindow { background: %s; }" % palette(self._ui).get("panel", "#FFFFFF")
        )

    def set_content(self, content: QWidget) -> None:
        if self._content is not None and self._content is not content:
            try:
                self._root.removeWidget(self._content)
            except Exception:
                pass
        self._content = content
        content.setParent(self)
        self._root.addWidget(content)

    def content(self) -> Optional[QWidget]:
        return self._content

    def take_content(self) -> Optional[QWidget]:
        c = self._content
        if c is not None:
            try:
                self._root.removeWidget(c)
            except Exception:
                pass
            c.setParent(None)
            self._content = None
        return c

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        try:
            self.closed.emit()
        except Exception:
            pass
        try:
            event.accept()
        except Exception:
            pass
        try:
            super().closeEvent(event)
        except Exception:
            pass


class ChartPopout(CardWindow):
    """图表独立窗口：承载**同一个** MarketChart（reparent），带精简头部与重置/刷新按钮。"""

    def __init__(self, chart: QWidget, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(
            "行情图表 · TradingFlow",
            None,
            ui=ui,
            parent=parent,
            size=(1180, 780),
            minimum=(760, 520),
            name="chart",
        )
        p = palette(ui or {})
        self._chart = chart
        host = QWidget()
        host.setObjectName("chartPopHost")
        host.setStyleSheet("QWidget#chartPopHost { background: %s; }" % p["panel"])
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QFrame()
        head.setObjectName("chartPopHead")
        head.setFixedHeight(38)
        head.setStyleSheet(
            "QFrame#chartPopHead { background: %(panel_alt)s; border: none; border-bottom: 1px solid %(border_light)s; }"
            % p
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
        self._body = QVBoxLayout()
        self._body.setContentsMargins(0, 0, 0, 0)
        self._body.setSpacing(0)
        self._chart.setParent(host)
        self._body.addWidget(self._chart, 1)
        lay.addLayout(self._body, 1)
        self.set_content(host)
        self._host = host

    def _reset(self) -> None:
        try:
            self._chart.reset_view()
        except Exception:
            pass

    def _refresh(self) -> None:
        try:
            self._chart.refresh_now()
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

    def take_chart(self) -> Optional[QWidget]:
        """关闭时取出 MarketChart，供主窗放回原 chart_column。"""
        chart = self._chart
        try:
            self._body.removeWidget(chart)
        except Exception:
            pass
        try:
            chart.setParent(None)
        except Exception:
            pass
        self._chart = None  # type: ignore[assignment]
        return chart


__all__ = ["CardWindow", "ChartPopout"]
