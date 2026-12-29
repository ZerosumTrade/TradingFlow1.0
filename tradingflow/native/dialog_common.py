"""原生终端对话框公共部件：样式/尺寸、滚动容器、标题、提示、信息卡与轻确认框。

从 ``dialogs.py`` 拆出，供 ``dialogs.py`` 与 ``settings_dialog.py`` 共用；
本模块不导入 ``dialogs``，避免循环依赖。
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .theme import font
from .widgets import make_button, make_label, palette


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _soft(color: Any, alpha: int = 30) -> str:
    c = QColor(str(color))
    c.setAlpha(max(0, min(255, int(alpha))))
    return "rgba(%d, %d, %d, %d)" % (c.red(), c.green(), c.blue(), c.alpha())


def _dialog_style(ui: Optional[Dict[str, Any]], extra: str = "") -> str:
    p = palette(ui)
    return (
        "QDialog { background: %(panel)s; }"
        " QLabel { background: transparent; border: none; }"
        " QToolTip { background: #FFFFE1; color: %(text)s; border: 1px solid %(border)s; padding: 4px 6px; }"
        " QScrollArea { background: transparent; border: none; }"
        % p
    ) + extra


def _dialog_geometry(preferred_width: int, preferred_height: int, minimum_width: int, minimum_height: int) -> Tuple[int, int, int, int]:
    """按屏幕可用逻辑尺寸夹取对话框；高 DPI 下也不超出桌面。"""
    width, height = preferred_width, preferred_height
    min_w, min_h = minimum_width, minimum_height
    try:
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            min_w = min(minimum_width, max(320, avail.width() - 32))
            min_h = min(minimum_height, max(240, avail.height() - 32))
            width = min(preferred_width, max(min_w, avail.width() - 48))
            height = min(preferred_height, max(min_h, avail.height() - 48))
    except Exception:
        pass
    return width, height, min_w, min_h


def _scroll_dialog_content(root: QVBoxLayout, *, object_name: str = "dialogContentScroll") -> QScrollArea:
    """把对话框主体移入滚动区，保留最后一行 footer 固定可见。"""
    items = []
    while root.count():
        items.append(root.takeAt(0))
    scroll = QScrollArea(root.parentWidget())
    scroll.setObjectName(object_name)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    host = QWidget()
    host.setObjectName(object_name + "Host")
    host.setMinimumWidth(0)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(root.spacing())
    for item in items[:-1]:
        if item.widget() is not None:
            layout.addWidget(item.widget())
        elif item.layout() is not None:
            layout.addLayout(item.layout())
    scroll.setWidget(host)
    root.addWidget(scroll, 1)
    for item in items[-1:]:
        root.addItem(item)
    return scroll


def _header(title: str, subtitle: str = "", tone: Optional[str] = None, ui: Optional[Dict[str, Any]] = None) -> QWidget:
    p = palette(ui)
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(11)
    if tone:
        key = {"warning": "warning", "danger": "down", "info": "accent", "success": "up", "buy": "buy", "sell": "sell"}.get(tone, "accent")
        glyph = {"warning": "!", "danger": "!", "info": "i", "success": "✓", "buy": "↑", "sell": "↓"}.get(tone, "i")
        ic = QLabel(glyph)
        ic.setFixedSize(32, 32)
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic.setFont(font(16, True, False, ui))
        ic.setStyleSheet(
            "background: %s; color: %s; border: 1px solid %s; border-radius: 16px;"
            % (_soft(p[key], 32), p[key], _soft(p[key], 110))
        )
        h.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(3)
    t = make_label(title, "h1", ui=ui)
    t.setFont(font(18, True, False, ui))
    col.addWidget(t)
    if subtitle:
        s = make_label(subtitle, "secondary", size=11, wrap=True, ui=ui)
        col.addWidget(s)
    h.addLayout(col, 1)
    return row


def _notice(text: str, tone: str = "info", *, title: str = "", ui: Optional[Dict[str, Any]] = None) -> QFrame:
    p = palette(ui)
    key = {"danger": "down", "warning": "warning", "success": "up", "info": "accent"}.get(tone, "accent")
    base = p[key]
    bg = {"danger": p["down_soft"], "success": p["up_soft"], "warning": _soft(p["warning"], 30), "info": p["accent_soft"]}.get(tone, p["accent_soft"])
    border = _soft(base, 140)
    frame = QFrame()
    frame.setObjectName("noticeBox")
    frame.setStyleSheet(
        "QFrame#noticeBox { background: %s; border: 1px solid %s; border-radius: 4px; }"
        " QLabel { background: transparent; border: none; color: %s; }" % (bg, border, p["text"])
    )
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(11, 8, 11, 8)
    lay.setSpacing(3)
    if title:
        t = QLabel(title)
        t.setFont(font(11, True, False, ui))
        t.setStyleSheet("color: %s; background: transparent;" % base)
        lay.addWidget(t)
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lb.setFont(font(11, False, False, ui))
    lay.addWidget(lb)
    return frame


def _info_grid(items: Sequence[Tuple[str, str, bool]], ui: Optional[Dict[str, Any]] = None, cols: int = 2) -> QFrame:
    """caption / value / mono 的紧凑信息卡。"""
    frame = QFrame()
    frame.setProperty("role", "card")
    grid = QGridLayout(frame)
    grid.setContentsMargins(12, 9, 12, 10)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(9)
    for i, item in enumerate(items):
        cap, val = item[0], item[1]
        mono = bool(item[2]) if len(item) > 2 else False
        r, c = divmod(i, cols)
        cell = QWidget()
        v = QVBoxLayout(cell)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(1)
        v.addWidget(make_label(cap, "muted", size=9, ui=ui))
        lb = make_label(val, "secondary", size=11, bold=True, mono=mono, wrap=True, selectable=True, ui=ui)
        lb.setStyleSheet("color: %s; background: transparent;" % palette(ui)["text"])
        v.addWidget(lb)
        grid.addWidget(cell, r, c)
        grid.setColumnStretch(c, 1)
    return frame


def _footer_row(*, left: Optional[QWidget] = None) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 2, 0, 0)
    row.setSpacing(8)
    if left is not None:
        row.addWidget(left)
    row.addStretch(1)
    return row


def _set_error_label(label: QLabel, message: str) -> None:
    label.setText(str(message or ""))
    label.setVisible(bool(message))


# ---------------------------------------------------------------------------
# 通用：确认
# ---------------------------------------------------------------------------
class ConfirmDialog(QDialog):
    """MT5 风格轻确认框（取消 / 确认）。"""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        title: str = "请确认",
        message: str = "",
        ok_text: str = "确认",
        cancel_text: str = "取消",
        danger: bool = False,
        icon_kind: str = "warning",
        ui: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self.setWindowTitle(str(title))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(440)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        root.addWidget(_header(title, "", "warning" if not danger else "danger", self._ui))
        body = make_label(message, "secondary", size=11, wrap=True, selectable=True, ui=self._ui)
        body.setMinimumWidth(380)
        root.addWidget(body)
        row = _footer_row()
        self.cancel_btn = make_button(cancel_text, tooltip="取消（Esc）")
        self.ok_btn = make_button(ok_text, variant="danger" if danger else "primary")
        self.ok_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.ok_btn)
        root.addLayout(row)


def confirm(
    parent: Optional[QWidget],
    title: str,
    message: str,
    *,
    ok_text: str = "确认",
    cancel_text: str = "取消",
    danger: bool = False,
    ui: Optional[Dict[str, Any]] = None,
) -> bool:
    """同步轻确认，返回是否点击确认。"""
    dlg = ConfirmDialog(parent, title=title, message=message, ok_text=ok_text, cancel_text=cancel_text, danger=danger, ui=ui)
    return dlg.exec() == QDialog.DialogCode.Accepted


__all__ = [
    "ConfirmDialog",
    "confirm",
    "_soft",
    "_dialog_style",
    "_dialog_geometry",
    "_scroll_dialog_content",
    "_header",
    "_notice",
    "_info_grid",
    "_footer_row",
    "_set_error_label",
]
