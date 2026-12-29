# -*- coding: utf-8 -*-
"""TradingFlow K 线工作区独立无边框全屏窗口。

只提升图表工作区，不改变主程序窗口状态。工作区 widget 被临时 reparent 到
全屏窗口，退出时按原 splitter 索引与尺寸恢复。
"""
from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class ChartWorkspaceFullscreenWindow(QWidget):
    """K 线工作区全屏容器；F2 退出，←/→ 长按每 120ms 移动一根。"""

    def __init__(self, workspace: QWidget, owner: Any):
        super().__init__(None)
        self._workspace = workspace
        self._owner = owner
        self._splitter = workspace.parentWidget()
        self._index = self._splitter.indexOf(workspace) if self._splitter is not None else -1
        self._sizes = list(self._splitter.sizes()) if self._splitter is not None else []
        self._placeholder: Optional[QFrame] = None
        self._hint: Optional[QFrame] = None
        self._key_direction = 0
        self._key_timer = QTimer(self)
        self._key_timer.setInterval(120)
        self._key_timer.timeout.connect(self._move_timeline)
        self._restoring = False
        self.setObjectName("chartWorkspaceFullscreen")
        self.setWindowTitle("K线工作区 · TradingFlow")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(workspace, 1)
        self._take_workspace()
        self.resize(1280, 720)

    def _take_workspace(self) -> None:
        if self._splitter is None or self._index < 0:
            return
        self._placeholder = QFrame(self._splitter)
        self._placeholder.setObjectName("chartWorkspaceFullscreenPlaceholder")
        self._placeholder.setMinimumSize(360, 230)
        lay = QVBoxLayout(self._placeholder)
        lay.setContentsMargins(12, 12, 12, 12)
        label = QLabel("K线工作区已全屏 · 按 F2 返回", self._placeholder)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("color: #6B7280; font-size: 13px;")
        lay.addWidget(label)
        self._workspace.setParent(None)
        self._splitter.insertWidget(self._index, self._placeholder)
        if self._sizes:
            self._splitter.setSizes(self._sizes)
        self._workspace.setParent(self)
        self._workspace.show()

    def show_fullscreen(self) -> None:
        self.showFullScreen()
        # 强制工作区使用全屏窗口几何，避免从 splitter reparent 后保留旧尺寸。
        self._workspace.setGeometry(self.rect())
        if self._workspace.layout() is not None:
            self._workspace.layout().activate()
        QApplication.processEvents()
        self._workspace.setFocus()

    def show_hint(self) -> None:
        if self._hint is not None:
            self._hint.close()
        hint = QFrame(self)
        hint.setObjectName("fullscreenReminder")
        hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        hint.setStyleSheet(
            "QFrame#fullscreenReminder { background: rgba(0, 0, 0, 128); border-radius: 8px; }"
            "QLabel { color: rgba(255, 255, 255, 255); background: transparent; font-size: 15px; font-weight: 600; }"
        )
        lay = QVBoxLayout(hint)
        lay.setContentsMargins(22, 14, 22, 14)
        label = QLabel("全屏模式使用F2热键打开或关闭", hint)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(label)
        hint.adjustSize()
        hint.move(self.rect().center() - hint.rect().center())
        self._hint = hint
        hint.show()
        QTimer.singleShot(1500, hint.close)

    def _move_timeline(self) -> None:
        if self._key_direction:
            self._owner.chart_grid.shift_time_bars(self._key_direction)

    def keyPressEvent(self, event: Any) -> None:
        if event.key() == Qt.Key.Key_F2:
            self._owner._toggle_fullscreen()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            direction = 1 if event.key() == Qt.Key.Key_Left else -1
            if self._key_direction != direction:
                self._key_direction = direction
                self._owner.chart_grid.shift_time_bars(direction)
                self._key_timer.start()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: Any) -> None:
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            direction = 1 if event.key() == Qt.Key.Key_Left else -1
            if self._key_direction == direction:
                self._key_timer.stop()
                self._key_direction = 0
            event.accept()
            return
        super().keyReleaseEvent(event)

    def restore(self) -> None:
        if self._restoring:
            return
        self._restoring = True
        self._key_timer.stop()
        self._key_direction = 0
        if self._hint is not None:
            self._hint.close()
            self._hint = None
        self.hide()
        if self._splitter is not None and self._index >= 0:
            self._workspace.setParent(None)
            if self._placeholder is not None:
                self._placeholder.setParent(None)
                self._placeholder.deleteLater()
                self._placeholder = None
            self._splitter.insertWidget(self._index, self._workspace)
            if self._sizes:
                self._splitter.setSizes(self._sizes)
            self._workspace.show()
        self._restoring = False
        self.close()

    def closeEvent(self, event: Any) -> None:
        if not self._restoring:
            self._owner._toggle_fullscreen()
            event.ignore()
            return
        event.accept()


__all__ = ["ChartWorkspaceFullscreenWindow"]
