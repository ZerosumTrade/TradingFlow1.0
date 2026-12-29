"""主图工具栏控件（自 ``main_window.py`` 拆出）。

保持原 ``_ChartToolbar`` 的类名、信号、objectName 与紧凑模式判定逻辑不变；
``MainWindow`` 通过 ``from .chart_toolbar import _ChartToolbar`` 回导。
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QSizePolicy, QWidget


class _ChartToolbar(QFrame):
    """主图工具条：宽度不足时切换紧凑模式（隐藏次要文案，保持关键控件可见）。"""

    compactChanged = Signal(bool)

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._compact = False
        self._only_mode = False
        self.setObjectName("chartToolbar")
        self.setFixedHeight(40)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def is_compact(self) -> bool:
        return bool(self._compact)

    def set_only_mode(self, only: bool) -> None:
        """当前标的为仅行情时，在 1366 宽度下也进入紧凑模式（保留「仅行情」徽标）。"""
        only = bool(only)
        if only != self._only_mode:
            self._only_mode = only
            self._evaluate_compact()

    def _evaluate_compact(self) -> None:
        w = self.width()
        compact = w < 720 or (self._only_mode and w < 840)
        if compact != self._compact:
            self._compact = compact
            self.compactChanged.emit(compact)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._evaluate_compact()


# 公开别名；原私有名 ``_ChartToolbar`` 保持为实际类名，兼容既有引用。
ChartToolbar = _ChartToolbar


__all__ = ["ChartToolbar", "_ChartToolbar"]
