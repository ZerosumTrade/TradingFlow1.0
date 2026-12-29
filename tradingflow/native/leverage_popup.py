"""Leverage popup extracted from order_panel.py.

Self-contained widget: it only depends on shared helpers/theme/widgets and
never imports order_panel (which re-exports LeveragePopup for compatibility).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .dialogs import _dialog_style
from .order_panel_helpers import _LEVERAGE_NOTE, _quick_leverages
from .widgets import hline, make_button, make_label, palette


class LeveragePopup(QFrame):
    """杠杆悬浮选择弹层（v4.1）：快捷倍数 + 自定义整数；异步提交由 OrderPanel 处理。"""

    leverageRequested = Signal(float)
    closed = Signal()

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("leveragePopup")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._ui = ui or {}
        p = palette(self._ui)
        self.setStyleSheet(
            _dialog_style(self._ui)
            + (
                " QFrame#leveragePopup { background: %(panel)s; border: 1px solid %(border)s; border-radius: 6px; }"
                " QLabel { background: transparent; border: none; }"
                " QPushButton[levOpt=\"true\"] { background: %(panel_alt)s; color: %(text)s; border: 1px solid %(border_light)s;"
                " border-radius: 4px; padding: 3px 0px; font-size: 11px; font-weight: 600; }"
                " QPushButton[levOpt=\"true\"]:hover { border: 1px solid %(accent)s; color: %(accent)s; }"
                " QPushButton[levOpt=\"true\"]:checked { background: %(accent_soft)s; color: %(accent)s;"
                " border: 2px solid %(accent)s; font-weight: 700; }"
                " QPushButton[levOpt=\"true\"]:disabled { background: %(window)s; color: %(muted)s; border: 1px solid %(border_light)s; }"
            )
            % p
        )
        self.setFixedWidth(400)
        self._symbol = ""
        self._display = "—"
        self._current = 5.0
        self._max = 5
        self._editable = False
        self._context = ""
        self._options: List[int] = []
        self._busy = False
        self._closed_emitted = False
        self._model: Dict[str, Any] = {}
        self.option_buttons: Dict[int, QPushButton] = {}
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._option_tip = "点击选择杠杆倍数"

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 11, 14, 11)
        root.setSpacing(7)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.title_label = make_label("选择杠杆", "secondary", size=13, bold=True, ui=self._ui)
        self.title_label.setObjectName("levPopupTitle")
        head.addWidget(self.title_label, 1)
        self.close_btn = make_button("×", variant="tool", tooltip="关闭（Esc）")
        self.close_btn.setObjectName("levPopupCloseBtn")
        self.close_btn.setFixedSize(24, 24)
        self.close_btn.setFont(_theme.font(12, True, False, self._ui))
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_btn.clicked.connect(self.close)
        head.addWidget(self.close_btn)
        root.addLayout(head)

        self.subtitle_label = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        self.subtitle_label.setObjectName("levPopupSubtitle")
        root.addWidget(self.subtitle_label)
        self.source_label = make_label("", "muted", size=9, mono=True, wrap=True, ui=self._ui)
        self.source_label.setObjectName("levPopupSource")
        root.addWidget(self.source_label)
        root.addWidget(hline(self))
        root.addWidget(make_label("快捷倍数", "secondary", size=10, bold=True, ui=self._ui))
        self.options_grid = QGridLayout()
        self.options_grid.setContentsMargins(0, 0, 0, 0)
        self.options_grid.setHorizontalSpacing(6)
        self.options_grid.setVerticalSpacing(6)
        for c in range(5):
            self.options_grid.setColumnStretch(c, 1)
        root.addLayout(self.options_grid)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(6)
        custom_row.addWidget(make_label("自定义（整数）", "muted", size=10, ui=self._ui))
        self.custom_spin = QSpinBox()
        self.custom_spin.setObjectName("levCustomSpin")
        self.custom_spin.setRange(1, 100)
        self.custom_spin.setSuffix("×")
        self.custom_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.custom_spin.setFixedWidth(86)
        self.custom_spin.setFixedHeight(28)
        self.custom_spin.setKeyboardTracking(False)
        self.custom_spin.valueChanged.connect(self._on_spin_changed)
        custom_row.addWidget(self.custom_spin)
        self.custom_apply_btn = make_button("确定", variant="primary", tooltip="应用自定义杠杆（1–最大杠杆 的整数）", min_height=28)
        self.custom_apply_btn.setObjectName("levCustomApplyBtn")
        self.custom_apply_btn.clicked.connect(self._apply_custom)
        custom_row.addWidget(self.custom_apply_btn)
        custom_row.addStretch(1)
        root.addLayout(custom_row)

        self.status_label = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        self.status_label.setObjectName("levPopupStatus")
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)
        self.error_label = QLabel("")
        self.error_label.setObjectName("levPopupError")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_label.setStyleSheet(
            "QLabel#levPopupError { color: #B91C1C; background: #FDECEC; border: 1px solid #F3B4B4;"
            " border-radius: 3px; padding: 5px 7px; font-size: 10px; }"
        )
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)

        self.note_label = make_label(_LEVERAGE_NOTE, "muted", size=9, wrap=True, ui=self._ui)
        self.note_label.setObjectName("levPopupNote")
        self.note_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        root.addWidget(self.note_label)

        foot = QHBoxLayout()
        foot.setSpacing(6)
        foot.addStretch(1)
        self.cancel_btn = make_button("取消", tooltip="关闭弹层（不修改杠杆）", min_height=26)
        self.cancel_btn.setObjectName("levPopupCancelBtn")
        self.cancel_btn.clicked.connect(self.close)
        foot.addWidget(self.cancel_btn)
        root.addLayout(foot)

    # ------------------------------------------------------------------ 配置 / 状态
    def configure(self, model: Dict[str, Any], reset_feedback: bool = True) -> None:
        m = dict(model or {})
        self._model = m
        self._symbol = str(m.get("symbol") or "")
        self._display = str(m.get("display") or self._symbol or "—")
        try:
            self._max = max(1, int(round(float(m.get("max") or 5))))
        except Exception:
            self._max = 5
        try:
            self._current = float(m.get("current") or 5.0)
        except Exception:
            self._current = 5.0
        self._editable = bool(m.get("editable"))
        self._context = str(m.get("context") or "")
        opts = m.get("options")
        if isinstance(opts, (list, tuple)) and opts:
            try:
                self._options = [int(x) for x in opts]
            except Exception:
                self._options = _quick_leverages(self._max)
        else:
            self._options = _quick_leverages(self._max)
        self._option_tip = str(m.get("option_tip") or ("点击选择 %s 杠杆" % self._display))
        if reset_feedback:
            self._busy = False
            self.error_label.setVisible(False)
            self.error_label.setText("")
            self.status_label.setVisible(False)
            self.status_label.setText("")
        self.title_label.setText("选择杠杆 · %s" % self._display)
        self.subtitle_label.setText(str(m.get("subtitle") or ""))
        src = str(m.get("source") or "")
        self.source_label.setText(src)
        self.source_label.setVisible(bool(src))
        self.note_label.setText(str(m.get("note") or _LEVERAGE_NOTE))
        self._rebuild_options()
        self._sync_selection()
        self._update_enabled()
        self.adjustSize()

    def update_state(self, model: Dict[str, Any]) -> None:
        if self._busy:
            return
        self.configure(model, reset_feedback=False)

    def _rebuild_options(self) -> None:
        while self.options_grid.count():
            item = self.options_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                try:
                    w.setParent(None)
                    w.deleteLater()
                except Exception:
                    pass
        for b in list(self.option_buttons.values()):
            try:
                self._group.removeButton(b)
            except Exception:
                pass
        self.option_buttons = {}
        for idx, lev in enumerate(self._options):
            b = QPushButton("%d×" % lev)
            b.setObjectName("levOpt%d" % lev)
            b.setProperty("levOpt", True)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setMinimumHeight(30)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda checked=False, v=lev: self._choose(v))
            self._group.addButton(b)
            self.options_grid.addWidget(b, idx // 5, idx % 5)
            self.option_buttons[int(lev)] = b

    def _sync_selection(self) -> None:
        for lev, b in self.option_buttons.items():
            b.blockSignals(True)
            b.setChecked(abs(float(lev) - float(self._current)) < 1e-6)
            b.blockSignals(False)
        self.custom_spin.blockSignals(True)
        self.custom_spin.setRange(1, self._max)
        try:
            cur_i = int(round(float(self._current)))
        except Exception:
            cur_i = 1
        cur_i = max(1, min(self._max, cur_i))
        if not self.custom_spin.hasFocus():
            self.custom_spin.setValue(cur_i)
        elif self.custom_spin.value() > self._max:
            self.custom_spin.setValue(cur_i)
        self.custom_spin.blockSignals(False)

    def _update_enabled(self) -> None:
        allow = bool(self._editable and not self._busy)
        for b in self.option_buttons.values():
            b.setEnabled(allow)
            b.setToolTip(self._option_tip if self._editable else (self._model.get("disabled_tip") or "当前环境不支持修改杠杆"))
        self.custom_spin.setEnabled(allow)
        self.custom_apply_btn.setEnabled(allow)
        self.cancel_btn.setEnabled(True)
        self.close_btn.setEnabled(True)
        if hasattr(self, "custom_spin"):
            self.custom_spin.setToolTip(
                "自定义整数杠杆（1–%d×）" % self._max if self._editable else (self._model.get("disabled_tip") or "当前环境不支持修改杠杆")
            )

    def _on_spin_changed(self, *_args: Any) -> None:
        if self.error_label.isVisible():
            self.error_label.setVisible(False)
            self.error_label.setText("")

    def _choose(self, lev: int) -> None:
        if self._busy or not self._editable:
            return
        v = float(lev)
        if v < 1 or v > self._max or abs(v - round(v)) > 1e-6:
            self.set_error("杠杆需为 1–%d× 的整数。" % self._max)
            return
        self.error_label.setVisible(False)
        self.error_label.setText("")
        self.leverageRequested.emit(v)

    def _apply_custom(self) -> None:
        if self._busy or not self._editable:
            return
        v = int(self.custom_spin.value())
        if v < 1 or v > self._max:
            self.set_error("杠杆需为 1–%d× 的整数。" % self._max)
            return
        self.error_label.setVisible(False)
        self.error_label.setText("")
        self.leverageRequested.emit(float(v))

    def set_busy(self, busy: bool, target: Optional[float] = None) -> None:
        self._busy = bool(busy)
        if busy:
            self.error_label.setVisible(False)
            self.error_label.setText("")
            self.status_label.setText("正在设置杠杆…")
            self.status_label.setVisible(True)
        else:
            self.status_label.setVisible(False)
            self.status_label.setText("")
        self._update_enabled()

    def set_error(self, message: str) -> None:
        self.error_label.setText(str(message or ""))
        self.error_label.setVisible(bool(message))
        if message:
            self.status_label.setVisible(False)
            self.status_label.setText("")

    # ------------------------------------------------------------------ 关闭（Esc / 外部点击 / 取消）
    def _emit_closed(self) -> None:
        if self._closed_emitted:
            return
        self._closed_emitted = True
        try:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
        except Exception:
            pass
        try:
            self.closed.emit()
        except Exception:
            pass

    def showEvent(self, event: Any) -> None:  # noqa: N802
        try:
            super().showEvent(event)
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self)
            self.setFocus()
        except Exception:
            pass

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._emit_closed()
        try:
            super().closeEvent(event)
        except Exception:
            try:
                event.accept()
            except Exception:
                pass

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self._emit_closed()
        try:
            super().hideEvent(event)
        except Exception:
            pass

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        try:
            super().keyPressEvent(event)
        except Exception:
            pass

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802
        try:
            if self.isVisible():
                et = event.type()
                if et == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                    self.close()
                    return False
                if et == QEvent.Type.MouseButtonPress:
                    gp = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                    if not self.frameGeometry().contains(gp):
                        self.close()
                        return False
        except Exception:
            pass
        try:
            return super().eventFilter(obj, event)
        except Exception:
            return False
