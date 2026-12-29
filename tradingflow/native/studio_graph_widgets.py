"""Graph widgets extracted from studio_graph.py.

GraphNode, _GraphCanvas and FactorRelationPopup.  The canvas and popup only
hold a runtime reference to the editor passed in by SignalGraphEditor; this
module never imports studio_graph.py (shared helpers live in
studio_graph_helpers.py).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .studio_graph_helpers import SIGNAL_TITLES


class GraphNode:
    """图节点（因子 / 信号根 / ALL-ANY-NOT 组 / 条件叶子 / 非标准原始节点）。"""

    __slots__ = (
        "key",
        "kind",
        "signal_key",
        "path",
        "cond",
        "parent",
        "children",
        "slot",
        "depth",
        "mode",
        "x",
        "y",
        "w",
        "h",
        "factor_id",
        "empty",
    )

    def __init__(
        self,
        key: str,
        kind: str,
        *,
        signal_key: str = "",
        path: Tuple[int, ...] = (),
        cond: Any = None,
        parent: Optional["GraphNode"] = None,
        slot: Any = None,
        depth: int = 0,
        mode: str = "",
        w: float = 0.0,
        h: float = 0.0,
        factor_id: str = "",
        empty: bool = False,
    ) -> None:
        self.key = key
        self.kind = kind
        self.signal_key = signal_key
        self.path = tuple(path)
        self.cond = cond
        self.parent = parent
        self.children: List["GraphNode"] = []
        self.slot = slot
        self.depth = depth
        self.mode = mode
        self.x = 0.0
        self.y = 0.0
        self.w = w
        self.h = h
        self.factor_id = factor_id
        self.empty = empty

    @property
    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.w, self.h)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return "GraphNode(%s, %r)" % (self.kind, self.key)


def _count_leaves(cond: Any, depth: int = 0) -> int:
    if depth > 40 or not isinstance(cond, dict):
        return 0
    if "all" in cond and isinstance(cond.get("all"), list):
        return sum(_count_leaves(c, depth + 1) for c in cond.get("all") or [])
    if "any" in cond and isinstance(cond.get("any"), list):
        return sum(_count_leaves(c, depth + 1) for c in cond.get("any") or [])
    if "not" in cond:
        return _count_leaves(cond.get("not"), depth + 1)
    if "left" in cond:
        return 1
    return 0


def _count_ref(cond: Any, fid: str, depth: int = 0) -> int:
    if depth > 40 or not isinstance(cond, dict):
        return 0
    total = 0
    if isinstance(cond.get("all"), list):
        for child in cond.get("all") or []:
            total += _count_ref(child, fid, depth + 1)
        return total
    if isinstance(cond.get("any"), list):
        for child in cond.get("any") or []:
            total += _count_ref(child, fid, depth + 1)
        return total
    if "not" in cond:
        return _count_ref(cond.get("not"), fid, depth + 1)
    if cond.get("left") == fid:
        total += 1
    right = cond.get("right")
    if isinstance(right, dict) and right.get("factor") == fid:
        total += 1
    return total


def _fmt_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not math.isfinite(number):
        return str(value)
    if number == int(number) and abs(number) < 1e15:
        return str(int(number))
    text = ("%.6f" % number).rstrip("0").rstrip(".")
    return text or "0"


def _graph_is_formula(factor: Any) -> bool:
    if not isinstance(factor, dict):
        return False
    return str(factor.get("kind") or "") == "formula" or factor.get("formula") not in (None, "")


def _graph_formula_line(factor: Any) -> str:
    if not isinstance(factor, dict):
        return ""
    return " ".join(str(factor.get("formula") or "").split())


class _GraphCanvas(QWidget):
    """画布控件：事件转发给 SignalGraphEditor（节点/边由 editor 自绘）。"""

    def __init__(self, editor: "SignalGraphEditor") -> None:
        super().__init__(editor)
        self.editor = editor
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setObjectName("graphCanvas")

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            self.editor._paint_canvas(painter, self.rect())
        finally:
            painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor._on_canvas_press(event.position())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.editor._on_canvas_move(event.position(), event.buttons())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor._on_canvas_release(event.position())
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor._on_canvas_double_click(event.position())
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt API
        try:
            self.editor._on_canvas_context_menu(event.pos(), event.globalPos())
        except Exception:
            pass
        event.accept()


class FactorRelationPopup(QFrame):
    """因子卡片多选后的右键悬浮窗：2 因子比较关系 + AND/OR；≥3 仅 AND/OR。Qt.Popup，Esc/外部点击关闭。"""

    def __init__(
        self,
        editor: "SignalGraphEditor",
        *,
        factor_ids: Sequence[str],
        factor_names: Sequence[str],
        signal_key: str,
        on_compare: Any,
        on_group: Any,
    ) -> None:
        super().__init__(editor)
        self.setObjectName("factorRelationPopup")
        # 用独立的 Frameless Tool 悬浮窗（QFrame）：Qt.Popup 在自动化/非激活窗口下会被系统立刻 Close；
        # 外部点击与 Esc 由应用级 eventFilter 负责关闭，交互语义与悬浮窗一致。
        self.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._filter_installed = False
        self.editor = editor
        self.factor_ids = list(factor_ids)
        self.factor_names = list(factor_names)
        self.signal_key = signal_key
        self.relation_buttons: Dict[str, QPushButton] = {}
        self.group_buttons: Dict[str, QPushButton] = {}
        self.and_btn: Optional[QPushButton] = None
        self.or_btn: Optional[QPushButton] = None
        self.cancel_btn: Optional[QPushButton] = None
        self._c = editor._c
        self._ui = editor._ui
        self.setStyleSheet(self._qss())
        self._build(on_compare=on_compare, on_group=on_group)

    def _qss(self) -> str:
        c = self._c
        return f"""
        QFrame#factorRelationPopup {{ background: #FFFFFF; border: 1px solid {c.get('border', '#C7D0DB')}; border-radius: 8px; }}
        QLabel#relationTitle {{ font-size: 13px; font-weight: 700; color: {c.get('text', '#1D2633')}; }}
        QLabel#relationSub {{ font-size: 10px; color: {c.get('text_secondary', '#465365')}; }}
        QLabel#relationHint {{ font-size: 9px; color: {c.get('muted', '#7B8797')}; }}
        QLabel#relationSection {{ font-size: 10px; font-weight: 700; color: {c.get('muted', '#7B8797')}; }}
        QPushButton#relationActionBtn {{ text-align: left; padding: 6px 10px; border: 1px solid {c.get('border_light', '#E1E6EC')}; border-radius: 4px; background: #FFFFFF; color: {c.get('text', '#1D2633')}; font-size: 11px; }}
        QPushButton#relationActionBtn:hover {{ background: {c.get('accent_soft', '#E4EFFF')}; border-color: {c.get('accent', '#1F6FD6')}; color: {c.get('accent', '#1F6FD6')}; }}
        QPushButton#relationGroupBtn {{ text-align: left; padding: 7px 10px; border: 1px solid #C9DDF6; border-radius: 4px; background: #F5F9FF; color: {c.get('accent', '#1F6FD6')}; font-size: 11px; font-weight: 700; }}
        QPushButton#relationGroupBtn:hover {{ background: #D7E8FF; border-color: {c.get('accent', '#1F6FD6')}; }}
        QPushButton#relationCancelBtn {{ padding: 4px 10px; font-size: 10px; }}
        """

    def _build(self, *, on_compare: Any, on_group: Any) -> None:
        c = self._c
        self.setMinimumWidth(390)
        self.setMaximumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(13, 10, 13, 10)
        lay.setSpacing(6)
        title = QLabel("设置因子关联", self)
        title.setObjectName("relationTitle")
        title.setFont(theme.font(13, bold=True, ui=self._ui))
        lay.addWidget(title)
        names = "  →  ".join("%d. %s" % (i + 1, n) for i, n in enumerate(self.factor_names))
        sub = QLabel("已选因子（按选择顺序）：%s" % names, self)
        sub.setObjectName("relationSub")
        sub.setWordWrap(True)
        sub.setFont(theme.font(10, ui=self._ui))
        lay.addWidget(sub)
        if len(self.factor_names) == 2:
            ab = QLabel("A = 先选中的因子（第 1 个） · B = 后选中的因子（第 2 个）", self)
            ab.setObjectName("relationHint")
            ab.setFont(theme.font(9, ui=self._ui))
            lay.addWidget(ab)
            sec = QLabel("比较关系（A → B，追加到当前信号「%s」根条件）" % SIGNAL_TITLES.get(self.signal_key, self.signal_key), self)
            sec.setObjectName("relationSection")
            sec.setFont(theme.font(10, bold=True, ui=self._ui))
            lay.addWidget(sec)
            a, b = self.factor_names[0], self.factor_names[1]
            specs = (
                ("cross_above", "%s 上穿 %s" % (a, b)),
                ("cross_below", "%s 下穿 %s" % (a, b)),
                (">", "%s > %s" % (a, b)),
                (">=", "%s ≥ %s" % (a, b)),
                ("<", "%s < %s" % (a, b)),
                ("<=", "%s ≤ %s" % (a, b)),
            )
            for op, text in specs:
                btn = QPushButton(text, self)
                btn.setObjectName("relationActionBtn")
                btn.setProperty("relationOp", op)
                btn.setAutoDefault(False)
                btn.setFixedHeight(28)
                btn.setFont(theme.font(11, ui=self._ui))
                btn.setToolTip("追加叶子：left=%s，op=%s，right={\"factor\": \"%s\"}；阈值/因子可在 Inspector 修改" % (self.factor_ids[0], op, self.factor_ids[1]))
                btn.clicked.connect(lambda _checked=False, o=op: self._choose_compare(o, on_compare))
                self.relation_buttons[op] = btn
                lay.addWidget(btn)
        sec2 = QLabel(
            "组合条件（每个因子生成占位条件 > 0，阈值可逐项修改；追加到当前信号「%s」根条件）"
            % SIGNAL_TITLES.get(self.signal_key, self.signal_key),
            self,
        )
        sec2.setObjectName("relationSection")
        sec2.setWordWrap(True)
        sec2.setFont(theme.font(10, bold=True, ui=self._ui))
        lay.addWidget(sec2)
        self.and_btn = QPushButton("同时满足 (AND)  ·  全部条件同时成立", self)
        self.and_btn.setObjectName("relationGroupBtn")
        self.and_btn.setProperty("relationMode", "all")
        self.and_btn.setAutoDefault(False)
        self.and_btn.setFixedHeight(30)
        self.and_btn.setFont(theme.font(11, bold=True, ui=self._ui))
        self.and_btn.clicked.connect(lambda _checked=False: self._choose_group("all", on_group))
        self.group_buttons["all"] = self.and_btn
        lay.addWidget(self.and_btn)
        self.or_btn = QPushButton("任一满足 (OR)  ·  任一条件成立", self)
        self.or_btn.setObjectName("relationGroupBtn")
        self.or_btn.setProperty("relationMode", "any")
        self.or_btn.setAutoDefault(False)
        self.or_btn.setFixedHeight(30)
        self.or_btn.setFont(theme.font(11, bold=True, ui=self._ui))
        self.or_btn.clicked.connect(lambda _checked=False: self._choose_group("any", on_group))
        self.group_buttons["any"] = self.or_btn
        lay.addWidget(self.or_btn)
        hint = QLabel("提示：比较/组合会追加到当前信号根条件；Esc、点击外部或「取消」不会修改草稿。", self)
        hint.setObjectName("relationHint")
        hint.setWordWrap(True)
        hint.setFont(theme.font(9, ui=self._ui))
        lay.addWidget(hint)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton("取消 (Esc)", self)
        self.cancel_btn.setObjectName("relationCancelBtn")
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setFixedHeight(24)
        self.cancel_btn.clicked.connect(self.close)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)

    def _choose_compare(self, op: str, callback: Any) -> None:
        try:
            callback(op)
        finally:
            self.close()

    def _choose_group(self, mode: str, callback: Any) -> None:
        try:
            callback(mode)
        finally:
            self.close()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def _install_app_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installEventFilter(self)
            self._filter_installed = True

    def _remove_app_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and self._filter_installed:
            try:
                app.removeEventFilter(self)
            except Exception:
                pass
        self._filter_installed = False

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._install_app_filter()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._remove_app_filter()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._remove_app_filter()
        super().closeEvent(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        if not self.isVisible():
            return False
        et = event.type()
        try:
            if et == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.close()
                return True
            if et in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
                g = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                if not self.frameGeometry().contains(g):
                    self.close()
        except Exception:
            pass
        return False

