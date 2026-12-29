"""原生策略工坊 v4 · 图形化指标关联编辑器（QPainter 自绘画布）。

设计
====
* 画布左侧为当前方案的**因子/指标节点**，右侧为当前显示的**信号条件树**（根 → ALL/ANY/NOT 组 → 比较叶子）。
* 连线：信号根→组/叶子、组→子组/叶子（灰色贝塞尔箭头）；叶子→其因子节点（蓝色实线＝左因子引用，
  橙色虚线＝右因子引用）。节点/连线随选中高亮。
* 交互：
  - 拖 **因子节点** 到某个叶子 → 设置该叶子的 ``left``（更改关联指标）；
  - 拖 **叶子节点** 到另一个组/根 → 重挂（reparent）并保持其它条件顺序；拖到 NOT 组 → 替换其唯一子条件；
  - 拖到因子节点 → 设置该叶子的 ``left``（便捷）；
  - 节点可自由拖动（连线跟随），`自动布局` / `重置视图` 重排；
  - 双击 ALL/ANY 组（或根节点）可切换组合方式；右侧 Inspector 可编辑叶子（左因子/操作符/右值）、
    组（ALL/ANY/NOT）、根（ALL/ANY 包裹或切换）。
* 统一出口：所有修改构造新 ``signals`` dict 后发出 ``signalsChanged(new_signals, focus_key)``；
  由 ``FactorStudioDialog._apply_signals`` 落盘到 draft 并刷新信号逻辑 / JSON / 统计 / 恢复图谱。
  未显示的其它信号键、未知键原样保留（基于当前 signals 的深拷贝修改）。
* 支持任意嵌套（all/any/not）递归渲染；超过 24 层 / 600 节点时截断为原始节点避免卡死；
  all/any 允许为空（保存时由现有校验报错）；NOT 始终只有一个子条件。
* 不依赖 Web / 浏览器；仅 QtCore/QtGui/QtWidgets；配色来自 ``theme``（MT5 Light）。
"""
from __future__ import annotations

import copy
import json
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .studio_graph_helpers import (
    ALL_OPS,
    OP_ITEMS,
    OP_LABELS,
    SIGNAL_KEYS,
    SIGNAL_TITLES,
    _OP_SYMBOL,
    _count_leaves,
    _count_ref,
    _fmt_number,
    _graph_formula_line,
    _graph_is_formula,
)
from .studio_graph_widgets import FactorRelationPopup, GraphNode, _GraphCanvas

__all__ = ["SignalGraphEditor", "GraphNode", "SIGNAL_KEYS", "SIGNAL_TITLES", "OP_ITEMS"]

FACTOR_W, FACTOR_H = 168.0, 52.0
ROOT_W, ROOT_H = 150.0, 44.0
GROUP_W, GROUP_H = 104.0, 38.0
LEAF_W, LEAF_H = 186.0, 46.0
RAW_W, RAW_H = 176.0, 44.0
GAP_X = 12.0
ROW_STEP = 92.0
TOP_Y = 18.0
FACTOR_X = 16.0
FACTOR_GAP = 10.0
TREE_LEFT_PAD = 44.0
OVERVIEW_GAP = 24.0
MAX_DEPTH = 24
MAX_NODES = 600

_GROUP_STYLE: Dict[str, Dict[str, Any]] = {
    "all": {"label": "ALL", "sub": "全部满足", "bg": "#EAF2FF", "border": "#B9D4F8", "fg": "#1F6FD6"},
    "any": {"label": "ANY", "sub": "任一满足", "bg": "#FFF4DE", "border": "#E8CC96", "fg": "#A66A0B"},
    "not": {"label": "NOT", "sub": "取反 · 单条件", "bg": "#FDECEC", "border": "#F1C2C4", "fg": "#C53D43"},
}


class SignalGraphEditor(QWidget):
    """图形化关联编辑器（嵌在 FactorStudioDialog 的「图形化关联」Tab）。"""

    signalsChanged = Signal(object, str)  # (new_signals, focus_key)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        ui: Optional[Dict[str, Any]] = None,
        palette: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._c = palette or theme.palette(self._ui)
        self._scheme: Dict[str, Any] = {}
        self._signals: Dict[str, Any] = {}
        self._factors: List[Dict[str, Any]] = []
        self._factor_by_id: Dict[str, Dict[str, Any]] = {}
        self._indicator_by_id: Dict[str, Dict[str, Any]] = {}
        self._indicator_names: Dict[str, str] = {}
        self._nodes: List[GraphNode] = []
        self._node_by_key: Dict[str, GraphNode] = {}
        self._visible_signals: List[str] = ["long_entry"]
        self._selected_key: str = ""
        self._drag: Optional[Dict[str, Any]] = None
        self._drop_key: str = ""
        self._updating_buttons = False
        self._multi_factor_keys: List[str] = []
        self._active_signal_key: str = "long_entry"
        self._relation_popup: Optional[FactorRelationPopup] = None
        self.statusMessage: Optional[Any] = None
        self._default_hint = "点击因子卡片可多选 → 右键设关联；拖因子→叶子改指标；拖叶子→组/根"
        self._canvas_w = 660
        self._canvas_h = 360
        self._inspector_apply_btn: Optional[QPushButton] = None
        self.inspector_factor_combo: Optional[QComboBox] = None
        self.inspector_op_combo: Optional[QComboBox] = None
        self.inspector_right_kind_combo: Optional[QComboBox] = None
        self.inspector_right_stack: Optional[QStackedWidget] = None
        self.inspector_value_spin: Optional[QDoubleSpinBox] = None
        self.inspector_right_factor_combo: Optional[QComboBox] = None
        self.inspector_mode_combo: Optional[QComboBox] = None
        self._build_ui()
        self.setStyleSheet(self._qss())

    # ------------------------------------------------------------------ 外观
    def _qss(self) -> str:
        c = self._c
        return f"""
        SignalGraphEditor {{ background: transparent; }}
        QFrame#graphInspector {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QLabel#graphInspectorTitle {{ font-size: 12px; font-weight: 700; color: {c['text']}; }}
        QLabel#graphHint {{ font-size: 10px; color: {c['muted']}; }}
        QLabel#graphInspectorHint {{ font-size: 10px; color: {c['muted']}; }}
        QLabel#graphFieldLabel {{ font-size: 10px; color: {c['text_secondary']}; }}
        QLabel#graphNodeTitle {{ font-size: 11px; font-weight: 700; color: {c['text']}; }}
        QScrollArea#graphScroll {{ background: transparent; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QScrollArea#graphScroll > QWidget > QWidget {{ background: transparent; }}
        QPushButton#graphSignalBtn {{ padding: 4px 8px; min-height: 18px; font-size: 11px; }}
        QPushButton#graphToolBtn {{ padding: 4px 8px; min-height: 18px; font-size: 11px; }}
        """

    def _tool_button(self, text: str, tip: str, name: str) -> QPushButton:
        btn = QPushButton(text, self)
        btn.setObjectName(name)
        btn.setProperty("variant", "tool")
        btn.setFont(theme.font(11, ui=self._ui))
        btn.setFixedHeight(27)
        btn.setAutoDefault(False)
        btn.setToolTip(tip)
        return btn

    def _build_ui(self) -> None:
        c = self._c
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(5)

        # ---- 第一行：标题 + 信号切换 + 总览
        top = QHBoxLayout()
        top.setSpacing(5)
        title = QLabel("图形化关联", self)
        title.setFont(theme.font(13, bold=True, ui=self._ui))
        title.setStyleSheet(f"color: {c['text']};")
        top.addWidget(title)
        self.signal_stats_lbl = QLabel("", self)
        self.signal_stats_lbl.setFont(theme.font(10, ui=self._ui))
        self.signal_stats_lbl.setStyleSheet(f"color: {c['muted']};")
        top.addWidget(self.signal_stats_lbl)
        top.addStretch(1)
        self.signal_buttons: Dict[str, QPushButton] = {}
        for key in SIGNAL_KEYS:
            btn = QPushButton(SIGNAL_TITLES[key], self)
            btn.setObjectName("graphSignalBtn")
            btn.setCheckable(True)
            btn.setProperty("variant", "tool")
            btn.setFont(theme.font(11, ui=self._ui))
            btn.setFixedHeight(26)
            btn.setAutoDefault(False)
            btn.setToolTip("显示/隐藏「%s」信号树（可多选；编辑当前信号）" % SIGNAL_TITLES[key])
            btn.clicked.connect(lambda checked, k=key: self._on_signal_button_clicked(k, checked))
            self.signal_buttons[key] = btn
            top.addWidget(btn)
        self.overview_btn = QPushButton("总览", self)
        self.overview_btn.setObjectName("graphSignalBtn")
        self.overview_btn.setCheckable(True)
        self.overview_btn.setProperty("variant", "tool")
        self.overview_btn.setFont(theme.font(11, ui=self._ui))
        self.overview_btn.setFixedHeight(26)
        self.overview_btn.setAutoDefault(False)
        self.overview_btn.setToolTip("同时显示四组信号树（总览）；取消则只显示第一组")
        self.overview_btn.clicked.connect(self._on_overview_clicked)
        top.addWidget(self.overview_btn)
        root.addLayout(top)

        # ---- 第二行：工具按钮
        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.btn_add_condition = self._tool_button("＋ 添加条件", "向选中的组/根添加一条比较条件（默认使用首个可用因子）", "graphAddCondBtn")
        self.btn_add_condition.clicked.connect(lambda: self.add_condition())
        self.btn_add_all = self._tool_button("＋ ALL 组", "向选中的组/根添加一个 ALL（全部满足）子组", "graphAddAllBtn")
        self.btn_add_all.clicked.connect(lambda: self.add_group("all"))
        self.btn_add_any = self._tool_button("＋ ANY 组", "向选中的组/根添加一个 ANY（任一满足）子组", "graphAddAnyBtn")
        self.btn_add_any.clicked.connect(lambda: self.add_group("any"))
        self.btn_add_not = self._tool_button("＋ NOT 组", "向选中的组/根添加一个 NOT（取反，单条件）组", "graphAddNotBtn")
        self.btn_add_not.clicked.connect(lambda: self.add_not())
        self.btn_delete = self._tool_button("删除选中", "删除选中的条件/组（根节点＝清空该信号；因子节点请到因子定义删除）", "graphDeleteBtn")
        self.btn_delete.clicked.connect(lambda: self.delete_selected())
        self.btn_auto_layout = self._tool_button("自动布局", "按当前信号结构重新自动排布节点", "graphAutoLayoutBtn")
        self.btn_auto_layout.clicked.connect(lambda: self.auto_layout())
        self.btn_reset_view = self._tool_button("重置视图", "重新自动布局并滚动到左上角", "graphResetViewBtn")
        self.btn_reset_view.clicked.connect(lambda: self.reset_view())
        for btn in (
            self.btn_add_condition,
            self.btn_add_all,
            self.btn_add_any,
            self.btn_add_not,
            self.btn_delete,
            self.btn_auto_layout,
            self.btn_reset_view,
        ):
            tools.addWidget(btn)
        tools.addStretch(1)
        self.hint_lbl = QLabel(self._default_hint, self)
        self.hint_lbl.setObjectName("graphHint")
        self.hint_lbl.setFont(theme.font(10, ui=self._ui))
        self.hint_lbl.setStyleSheet(f"color: {c['muted']};")
        tools.addWidget(self.hint_lbl)
        root.addLayout(tools)

        # ---- 画布 + Inspector
        body = QHBoxLayout()
        body.setSpacing(7)
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("graphScroll")
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.canvas = _GraphCanvas(self)
        self.scroll.setWidget(self.canvas)
        body.addWidget(self.scroll, 1)

        self.inspector = QFrame(self)
        self.inspector.setObjectName("graphInspector")
        self.inspector.setFixedWidth(250)
        self.inspector.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.inspector_layout = QVBoxLayout(self.inspector)
        self.inspector_layout.setContentsMargins(10, 8, 10, 8)
        self.inspector_layout.setSpacing(5)
        body.addWidget(self.inspector)
        root.addLayout(body, 1)

    # ------------------------------------------------------------------ 数据装载
    def load_data(
        self,
        scheme: Any,
        indicators: Optional[Sequence[Dict[str, Any]]] = None,
        *,
        select_key: Optional[str] = None,
    ) -> None:
        """从当前 draft 重建图谱（不发出 signalsChanged）。保留可见信号与选中（若仍存在）。"""
        try:
            self.hint_lbl.setText(self._default_hint)
        except Exception:
            pass
        self._scheme = copy.deepcopy(scheme) if isinstance(scheme, dict) else {}
        signals = self._scheme.get("signals")
        self._signals = copy.deepcopy(signals) if isinstance(signals, dict) else {}
        self._factors = [copy.deepcopy(f) for f in (self._scheme.get("factors") or []) if isinstance(f, dict)]
        self._factor_by_id = {str(f.get("id") or ""): f for f in self._factors if f.get("id")}
        self._indicator_by_id = {}
        self._indicator_names = {}
        for meta in indicators or []:
            if isinstance(meta, dict) and meta.get("id"):
                mid = str(meta["id"])
                self._indicator_by_id[mid] = dict(meta)
                self._indicator_names[mid] = str(meta.get("name") or mid)
        if not self._visible_signals:
            self._visible_signals = ["long_entry"]
        self._visible_signals = [k for k in SIGNAL_KEYS if k in self._visible_signals] or ["long_entry"]
        present = [k for k in SIGNAL_KEYS if self._signals.get(k) is not None]
        if present and not any(self._signals.get(k) is not None for k in self._visible_signals):
            self._visible_signals = [present[0]]
        self._rebuild_all(select_key=select_key)

    def _signal_leaf_count(self, key: str) -> int:
        return _count_leaves(self._signals.get(key))

    def _update_signal_buttons(self) -> None:
        self._updating_buttons = True
        try:
            for key, btn in self.signal_buttons.items():
                btn.blockSignals(True)
                btn.setText("%s  %d" % (SIGNAL_TITLES[key], self._signal_leaf_count(key)))
                btn.setChecked(key in self._visible_signals)
                btn.blockSignals(False)
            all_checked = all(k in self._visible_signals for k in SIGNAL_KEYS)
            self.overview_btn.blockSignals(True)
            self.overview_btn.setChecked(all_checked)
            self.overview_btn.blockSignals(False)
        finally:
            self._updating_buttons = False

    def _on_signal_button_clicked(self, key: str, checked: bool) -> None:
        if self._updating_buttons:
            return
        visible = [k for k in SIGNAL_KEYS if k in self._visible_signals]
        if checked:
            if key not in visible:
                visible.append(key)
        else:
            visible = [k for k in visible if k != key]
            if not visible:
                visible = [key]
        self._visible_signals = [k for k in SIGNAL_KEYS if k in visible]
        self._rebuild_all(select_key=self._selected_key)

    def _on_overview_clicked(self, checked: bool) -> None:
        if self._updating_buttons:
            return
        self._visible_signals = list(SIGNAL_KEYS) if checked else [SIGNAL_KEYS[0]]
        self._rebuild_all(select_key=self._selected_key)

    def show_overview(self) -> None:
        self._visible_signals = list(SIGNAL_KEYS)
        self._rebuild_all(select_key=self._selected_key)

    def show_signals(self, keys: Sequence[str]) -> None:
        """显示给定的信号子集（顶部 4 个按钮可多选；用于跨信号拖拽叶子/根）。"""
        wanted = {str(k) for k in (keys or [])}
        valid = [k for k in SIGNAL_KEYS if k in wanted]
        if not valid:
            valid = [SIGNAL_KEYS[0]]
        self._visible_signals = valid
        self._update_signal_buttons()
        self._rebuild_all(select_key=self._selected_key)

    def show_signal(self, key: str) -> None:
        if key not in SIGNAL_KEYS:
            return
        self._visible_signals = [key]
        self._update_signal_buttons()
        self._rebuild_all(select_key="r:%s" % key)

    # ------------------------------------------------------------------ 构图
    @staticmethod
    def _cond_key(signal: str, path: Tuple[int, ...]) -> str:
        return "c:%s:%s" % (signal, ".".join(str(i) for i in path))

    @staticmethod
    def _root_key(signal: str) -> str:
        return "r:%s" % signal

    @staticmethod
    def _factor_key(fid: str) -> str:
        return "f:%s" % fid

    def _add_node(self, node: GraphNode) -> GraphNode:
        self._nodes.append(node)
        self._node_by_key[node.key] = node
        return node

    def _factor_name(self, fid: str) -> str:
        factor = self._factor_by_id.get(str(fid or ""))
        if factor:
            return str(factor.get("name") or factor.get("id") or fid)
        return str(fid or "（未选择因子）")

    def _indicator_name(self, factor: Dict[str, Any]) -> str:
        ind = str(factor.get("indicator") or "")
        return self._indicator_names.get(ind, ind) or ind

    def _leaf_title(self, cond: Dict[str, Any]) -> str:
        left = str(cond.get("left") or "")
        op = str(cond.get("op") or "")
        right = cond.get("right")
        left_name = self._factor_name(left) if left else "（未选择因子）"
        symbol = _OP_SYMBOL.get(op, op or "?")
        if isinstance(right, dict):
            right_text = self._factor_name(str(right.get("factor") or ""))
        elif isinstance(right, (int, float)) and not isinstance(right, bool):
            right_text = _fmt_number(right)
        else:
            right_text = str(right if right is not None else "—")
        return "%s  %s  %s" % (left_name, symbol, right_text)

    def _leaf_sub(self, cond: Dict[str, Any]) -> str:
        left = str(cond.get("left") or "—")
        op = str(cond.get("op") or "—")
        right = cond.get("right")
        if isinstance(right, dict):
            rtext = str(right.get("factor") or "—")
        elif isinstance(right, (int, float)) and not isinstance(right, bool):
            rtext = _fmt_number(right)
        else:
            rtext = str(right if right is not None else "—")
        return "%s  %s  %s" % (left, op, rtext)

    def _build_nodes(self) -> None:
        self._nodes = []
        self._node_by_key = {}
        for factor in self._factors:
            fid = str(factor.get("id") or "")
            if not fid:
                continue
            node = GraphNode(
                self._factor_key(fid),
                "factor",
                factor_id=fid,
                w=FACTOR_W,
                h=FACTOR_H,
            )
            self._add_node(node)
        for sig in SIGNAL_KEYS:
            if sig not in self._visible_signals:
                continue
            root = GraphNode(
                self._root_key(sig),
                "root",
                signal_key=sig,
                w=ROOT_W,
                h=ROOT_H,
                empty=self._signals.get(sig) is None,
            )
            self._add_node(root)
            cond = self._signals.get(sig)
            if cond is not None:
                child = self._build_cond(sig, cond, (), root, None, 1)
                if child is not None:
                    child.parent = root
                    root.children = [child]
                    root.empty = False
        # 父节点 children 在递归过程中已填充；保证顺序

    def _build_cond(
        self,
        sig: str,
        cond: Any,
        path: Tuple[int, ...],
        parent: Optional[GraphNode],
        slot: Any,
        depth: int,
    ) -> Optional[GraphNode]:
        if len(self._nodes) >= MAX_NODES:
            return None
        key = self._cond_key(sig, path)
        if depth > MAX_DEPTH:
            return self._add_node(
                GraphNode(key, "raw", signal_key=sig, path=path, cond=cond, parent=parent, slot=slot, depth=depth, w=RAW_W, h=RAW_H)
            )
        if not isinstance(cond, dict):
            return self._add_node(
                GraphNode(key, "raw", signal_key=sig, path=path, cond=cond, parent=parent, slot=slot, depth=depth, w=RAW_W, h=RAW_H)
            )
        keys = set(cond.keys())
        if keys == {"all"} or keys == {"any"}:
            mode = "all" if "all" in keys else "any"
            children = cond.get(mode)
            if not isinstance(children, list):
                return self._add_node(
                    GraphNode(key, "raw", signal_key=sig, path=path, cond=cond, parent=parent, slot=slot, depth=depth, w=RAW_W, h=RAW_H)
                )
            node = GraphNode(
                key, "group", signal_key=sig, path=path, cond=cond, parent=parent, slot=slot,
                depth=depth, mode=mode, w=GROUP_W, h=GROUP_H,
            )
            self._add_node(node)
            node.children = []
            for index, child_cond in enumerate(children):
                child = self._build_cond(sig, child_cond, path + (index,), node, index, depth + 1)
                if child is not None:
                    node.children.append(child)
            return node
        if keys == {"not"}:
            node = GraphNode(
                key, "group", signal_key=sig, path=path, cond=cond, parent=parent, slot=slot,
                depth=depth, mode="not", w=GROUP_W, h=GROUP_H,
            )
            self._add_node(node)
            node.children = []
            if isinstance(cond.get("not"), dict):
                child = self._build_cond(sig, cond.get("not"), path + (0,), node, "not", depth + 1)
                if child is not None:
                    node.children.append(child)
            return node
        if keys <= {"left", "op", "right"} and all(k in keys for k in ("left", "op", "right")):
            leaf_width = 220.0 if isinstance(cond.get("right"), dict) else LEAF_W
            return self._add_node(
                GraphNode(key, "leaf", signal_key=sig, path=path, cond=cond, parent=parent, slot=slot, depth=depth, w=leaf_width, h=LEAF_H)
            )
        return self._add_node(
            GraphNode(key, "raw", signal_key=sig, path=path, cond=cond, parent=parent, slot=slot, depth=depth, w=RAW_W, h=RAW_H)
        )

    # ------------------------------------------------------------------ 布局
    def _subtree_width(self, node: GraphNode, cache: Dict[str, float]) -> float:
        if node.key in cache:
            return cache[node.key]
        if not node.children:
            cache[node.key] = node.w
            return node.w
        total = sum(self._subtree_width(child, cache) for child in node.children) + GAP_X * (len(node.children) - 1)
        width = max(node.w, total)
        cache[node.key] = width
        return width

    def _place(self, node: GraphNode, left: float, top: float, cache: Dict[str, float]) -> None:
        node.x = round(left + (cache[node.key] - node.w) / 2.0, 1)
        node.y = round(top, 1)
        if not node.children:
            return
        children_width = sum(cache[c.key] for c in node.children) + GAP_X * (len(node.children) - 1)
        cursor = left + (cache[node.key] - children_width) / 2.0
        for child in node.children:
            self._place(child, cursor, top + ROW_STEP, cache)
            cursor += cache[child.key] + GAP_X

    def _apply_layout(self) -> None:
        if not self._nodes:
            self._canvas_w = max(480, int(self.scroll.viewport().width()) if self.scroll.viewport().width() > 0 else 660)
            self._canvas_h = max(240, int(self.scroll.viewport().height()) if self.scroll.viewport().height() > 0 else 320)
            self.canvas.setFixedSize(self._canvas_w, self._canvas_h)
            self.canvas.update()
            return
        viewport_w = max(480, int(self.scroll.viewport().width()) if self.scroll.viewport().width() > 10 else 660)
        viewport_h = max(240, int(self.scroll.viewport().height()) if self.scroll.viewport().height() > 10 else 320)
        # 1) 因子列
        y = TOP_Y
        factor_nodes = [n for n in self._nodes if n.kind == "factor"]
        for node in factor_nodes:
            node.x = FACTOR_X
            node.y = y
            y += node.h + FACTOR_GAP
        factor_bottom = y - FACTOR_GAP if factor_nodes else TOP_Y
        # 2) 信号树
        roots = [n for n in self._nodes if n.kind == "root"]
        cache: Dict[str, float] = {}
        for root in roots:
            self._subtree_width(root, cache)
        tree_left = FACTOR_X + FACTOR_W + TREE_LEFT_PAD
        content_right = tree_left
        max_bottom = factor_bottom
        if roots:
            if len(roots) == 1:
                tw = cache[roots[0].key]
                avail = max(0.0, viewport_w - tree_left - 24.0)
                offset = tree_left + max(0.0, (avail - tw) / 2.0) if tw <= avail else tree_left
                self._place(roots[0], offset, TOP_Y, cache)
                content_right = offset + tw
                max_bottom = max(max_bottom, self._tree_bottom(roots[0]))
            else:
                cursor = tree_left
                for root in roots:
                    self._place(root, cursor, TOP_Y, cache)
                    cursor += cache[root.key] + OVERVIEW_GAP
                    max_bottom = max(max_bottom, self._tree_bottom(root))
                content_right = cursor - OVERVIEW_GAP
        content_w = int(math.ceil(max(content_right + 24.0, viewport_w)))
        content_h = int(math.ceil(max(max_bottom + 24.0, viewport_h - 2)))
        self._canvas_w = max(320, content_w)
        self._canvas_h = max(200, content_h)
        self.canvas.setFixedSize(self._canvas_w, self._canvas_h)
        self.canvas.update()

    def _tree_bottom(self, node: GraphNode) -> float:
        bottom = node.y + node.h
        for child in node.children:
            bottom = max(bottom, self._tree_bottom(child))
        return bottom

    def _rebuild_all(self, select_key: Optional[str] = None) -> None:
        self._close_relation_popup()
        self._multi_factor_keys = []
        self._build_nodes()
        if select_key and select_key in self._node_by_key:
            self._selected_key = select_key
        elif self._selected_key not in self._node_by_key:
            roots = [n for n in self._nodes if n.kind == "root"]
            self._selected_key = roots[0].key if roots else ""
        roots = [n for n in self._nodes if n.kind == "root"]
        if roots and self._active_signal_key not in {r.signal_key for r in roots}:
            self._active_signal_key = roots[0].signal_key
        elif not roots:
            self._active_signal_key = self._visible_signals[0] if self._visible_signals else "long_entry"
        self._drag = None
        self._drop_key = ""
        self._update_signal_buttons()
        self._apply_layout()
        self._sync_inspector()
        self._update_toolbar_stats()
        self.canvas.update()

    def _update_toolbar_stats(self) -> None:
        counts = self.graph_summary()
        try:
            self.signal_stats_lbl.setText(
                "%d 因子 · %d 信号 · %d 条件 · %d 边" % (
                    counts["factors"], counts["roots"], counts["leaves"], counts["edges"]
                )
            )
        except Exception:
            pass

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        if self._nodes:
            self._apply_layout()
            self._sync_inspector()

    # ------------------------------------------------------------------ 摘要 / 节点查询
    @property
    def nodes(self) -> List[GraphNode]:
        """当前画布节点（供测试 / 检查器外部读取；按构建顺序）。"""
        return self._nodes

    @property
    def selected_key(self) -> str:
        """当前选中节点 key（空串=未选中）。"""
        return self._selected_key

    def selected_node(self) -> Optional[GraphNode]:
        return self._node_by_key.get(self._selected_key)

    def node(self, key: str) -> Optional[GraphNode]:
        return self._node_by_key.get(str(key or ""))

    def leaf_nodes(self) -> List[GraphNode]:
        return [n for n in self._nodes if n.kind == "leaf"]

    def _edge_defs(self) -> List[Dict[str, str]]:
        edges: List[Dict[str, str]] = []
        for node in self._nodes:
            if node.parent is not None:
                edges.append({"source": node.parent.key, "target": node.key, "kind": "tree"})
        for node in self._nodes:
            if node.kind != "leaf" or not isinstance(node.cond, dict):
                continue
            left = str(node.cond.get("left") or "")
            if left and self._factor_key(left) in self._node_by_key:
                edges.append({"source": self._factor_key(left), "target": node.key, "kind": "factor_left"})
            right = node.cond.get("right")
            if isinstance(right, dict):
                rf = str(right.get("factor") or "")
                if rf and self._factor_key(rf) in self._node_by_key:
                    edges.append({"source": self._factor_key(rf), "target": node.key, "kind": "factor_right"})
        return edges

    def graph_summary(self) -> Dict[str, Any]:
        counts = {"factors": 0, "roots": 0, "groups": 0, "leaves": 0, "raw": 0}
        kind_map = {"factor": "factors", "root": "roots", "group": "groups", "leaf": "leaves", "raw": "raw"}
        for node in self._nodes:
            counts[kind_map.get(node.kind, "raw")] = counts.get(kind_map.get(node.kind, "raw"), 0) + 1
        edges = self._edge_defs()
        out = dict(counts)
        out["tree_edges"] = sum(1 for e in edges if e["kind"] == "tree")
        out["factor_left_edges"] = sum(1 for e in edges if e["kind"] == "factor_left")
        out["factor_right_edges"] = sum(1 for e in edges if e["kind"] == "factor_right")
        out["factor_edges"] = out["factor_left_edges"] + out["factor_right_edges"]
        out["edges"] = len(edges)
        out["visible_signals"] = list(self._visible_signals)
        out["selected"] = self._selected_key
        return out

    def edge_defs(self) -> List[Dict[str, str]]:
        return self._edge_defs()

    # ------------------------------------------------------------------ 选中 / Inspector
    def select_node(self, key: str) -> bool:
        if key and key not in self._node_by_key:
            return False
        self._multi_factor_keys = []
        self._selected_key = str(key or "")
        node = self._node_by_key.get(self._selected_key)
        if node is not None and node.signal_key:
            self._active_signal_key = node.signal_key
        self._sync_inspector()
        self.canvas.update()
        return True

    # ------------------------------------------------------------------ 因子多选 / 关联悬浮窗（v4.2）
    def factor_selection_keys(self) -> List[str]:
        return [k for k in self._multi_factor_keys if k in self._node_by_key]

    def clear_factor_selection(self) -> None:
        if self._multi_factor_keys:
            self._multi_factor_keys = []
            self.canvas.update()
            self._sync_inspector()

    def _factor_node_name(self, key: str) -> str:
        node = self._node_by_key.get(str(key or ""))
        factor = self._factor_by_id.get(node.factor_id, {}) if node is not None else {}
        return str(factor.get("name") or (node.factor_id if node is not None else key))

    def _current_signal_key(self) -> str:
        roots = [n.signal_key for n in self._nodes if n.kind == "root"]
        if roots and self._active_signal_key in roots:
            return self._active_signal_key
        if roots:
            self._active_signal_key = roots[0]
            return self._active_signal_key
        if self._visible_signals:
            self._active_signal_key = self._visible_signals[0]
        return self._active_signal_key or "long_entry"

    def _notify_status(self, text: str) -> None:
        cb = getattr(self, "statusMessage", None)
        if callable(cb):
            try:
                cb(str(text))
            except Exception:
                pass

    def toggle_factor_selection(self, key: str) -> bool:
        """点击因子卡片：切换多选（普通点击与 Ctrl+点击一致）；不改变叶子/组单选行为。"""
        node = self._node_by_key.get(str(key or ""))
        if node is None or node.kind != "factor":
            return False
        keys = self.factor_selection_keys()
        if node.key in keys:
            keys = [k for k in keys if k != node.key]
            self._multi_factor_keys = keys
            if self._selected_key == node.key:
                self._selected_key = keys[-1] if keys else ""
            if keys:
                self._flash("已取消选择「%s」；当前已选 %d 个因子，右键选中的卡片设置关联" % (self._factor_node_name(node.key), len(keys)))
            else:
                self._flash(self._default_hint)
        else:
            keys.append(node.key)
            self._multi_factor_keys = keys
            self._selected_key = node.key
            if len(keys) >= 2:
                names = "、".join(self._factor_node_name(k) for k in keys)
                self._flash("已选择 %d 个因子（%s）；右键选中的因子卡片设置比较 / AND / OR" % (len(keys), names))
            else:
                self._flash("已选择 1 个因子「%s」；再点击其它因子卡片可多选（≥2 后右键设置关联）" % self._factor_node_name(node.key))
        self._sync_inspector()
        self.canvas.update()
        return True

    def _close_relation_popup(self, *, drop: bool = False) -> None:
        popup = getattr(self, "_relation_popup", None)
        if popup is not None:
            try:
                popup.close()
            except Exception:
                pass
        if drop:
            self._relation_popup = None

    def _relation_validation_errors(self, factor_ids: Sequence[str]) -> List[str]:
        errs: List[str] = []
        seen = set()
        for fid in factor_ids:
            factor = self._factor_by_id.get(str(fid or ""))
            if factor is None:
                errs.append("因子不存在：%s" % fid)
                continue
            if str(fid) in seen:
                errs.append("因子重复：%s" % fid)
            seen.add(str(fid))
            if factor.get("enabled", True) is False:
                errs.append("因子「%s」已禁用，请先在因子定义中启用" % (factor.get("name") or fid))
        return errs

    def _on_canvas_context_menu(self, pos: QPointF, global_pos: Optional[QPoint] = None) -> bool:
        keys = self.factor_selection_keys()
        node = self._node_at(pos)
        if node is not None and node.kind == "factor":
            if len(keys) >= 2 and node.key in keys:
                self.show_factor_relation_popup(global_pos)
                return True
            if len(keys) >= 2:
                self._flash("请右键已选中的因子卡片（当前已选 %d 个）" % len(keys))
                return False
        self._flash("请先同时选中至少 2 个因子卡片（点击因子卡片多选），再右键设置关联方式")
        return False

    def show_factor_relation_popup(self, global_pos: Optional[QPoint] = None) -> Optional[FactorRelationPopup]:
        keys = self.factor_selection_keys()
        if len(keys) < 2:
            self._flash("请先同时选中至少 2 个因子卡片（点击因子卡片多选），再右键设置关联方式")
            return None
        factor_ids = [str(self._node_by_key[k].factor_id) for k in keys if k in self._node_by_key]
        names = [self._factor_node_name(k) for k in keys]
        sig = self._current_signal_key()
        self._close_relation_popup(drop=True)
        popup = FactorRelationPopup(
            self,
            factor_ids=factor_ids,
            factor_names=names,
            signal_key=sig,
            on_compare=self.apply_factor_relation,
            on_group=self.apply_factor_group,
        )
        self._relation_popup = popup
        anchor = global_pos
        if anchor is None:
            node = self._node_by_key.get(keys[-1])
            if node is not None:
                anchor = self.canvas.mapToGlobal(QPoint(int(node.x + node.w / 2), int(node.y + node.h / 2)))
            else:
                anchor = self.canvas.mapToGlobal(QPoint(220, 140))
        popup.adjustSize()
        w = max(popup.minimumWidth(), popup.sizeHint().width())
        h = max(80, popup.sizeHint().height())
        try:
            screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
            avail = screen.availableGeometry() if screen is not None else QRectF(0, 0, 1920, 1080)
            x = min(max(int(avail.left()) + 4, int(anchor.x()) + 12), max(int(avail.left()) + 4, int(avail.right()) - w - 4))
            y = min(max(int(avail.top()) + 4, int(anchor.y()) + 14), max(int(avail.top()) + 4, int(avail.bottom()) - h - 4))
        except Exception:
            x, y = int(anchor.x()) + 12, int(anchor.y()) + 14
        popup.move(x, y)
        popup.show()
        popup.raise_()
        return popup

    def _append_to_signal_root(self, sig: str, new_cond: Dict[str, Any]) -> Optional[Tuple[int, ...]]:
        """把 new_cond 追加到信号根条件（all/any append；空根→new；单叶/NOT/其他→包成 all）；返回新节点 path。"""
        cond = self._signals.get(sig)
        if cond is None:
            self._signals[sig] = new_cond
            return ()
        if isinstance(cond, dict):
            keys = set(cond.keys())
            if keys == {"all"} or keys == {"any"}:
                mode = "all" if "all" in cond else "any"
                children = cond.get(mode)
                if isinstance(children, list):
                    children.append(new_cond)
                    return (len(children) - 1,)
        self._signals[sig] = {"all": [cond, new_cond]}
        return (1,)

    def apply_factor_relation(self, op: str) -> bool:
        """A=先选因子，B=后选因子：追加比较叶（left=A, op, right={factor:B}）到当前信号根。"""
        op = str(op or "")
        if op not in ALL_OPS:
            self._flash("不支持的比较操作符：%s" % op)
            return False
        keys = self.factor_selection_keys()
        self._close_relation_popup(drop=True)
        if len(keys) != 2:
            self._flash("比较关系需要恰好选中 2 个因子卡片（A=先选，B=后选）")
            return False
        node_a, node_b = self._node_by_key.get(keys[0]), self._node_by_key.get(keys[1])
        if node_a is None or node_b is None:
            return False
        a, b = self._factor_by_id.get(node_a.factor_id), self._factor_by_id.get(node_b.factor_id)
        errs = self._relation_validation_errors([node_a.factor_id, node_b.factor_id])
        if errs:
            msg = "无法添加因子关联：" + errs[0]
            self._flash(msg)
            self._notify_status(msg)
            return False
        sig = self._current_signal_key()
        leaf = {
            "left": str(node_a.factor_id),
            "op": op,
            "right": {"factor": str(node_b.factor_id)},
        }
        path = self._append_to_signal_root(sig, leaf)
        if path is None:
            return False
        self._active_signal_key = sig
        focus = self._cond_key(sig, path)
        name_a = str((a or {}).get("name") or node_a.factor_id)
        name_b = str((b or {}).get("name") or node_b.factor_id)
        symbol = _OP_SYMBOL.get(op, op)
        self._dispatch(focus)
        title = SIGNAL_TITLES.get(sig, sig)
        self._flash("已追加因子关联：%s %s %s → 信号「%s」" % (name_a, symbol, name_b, title))
        self._notify_status("已追加因子关联：%s %s %s → 当前信号「%s」（尚未保存）" % (name_a, symbol, name_b, title))
        return True

    def apply_factor_group(self, mode: str) -> bool:
        """选中的 ≥2 个因子 → AND(all)/OR(any) 新条件组，追加到当前信号根（同模式可 append 叶子；否则子组）。"""
        mode = "any" if str(mode or "").lower() in ("any", "or") else "all"
        keys = self.factor_selection_keys()
        self._close_relation_popup(drop=True)
        if len(keys) < 2:
            self._flash("组合条件需要同时选中至少 2 个因子卡片")
            return False
        node_ids = [str(self._node_by_key[k].factor_id) for k in keys if k in self._node_by_key]
        errs = self._relation_validation_errors(node_ids)
        if errs:
            msg = "无法添加因子组合：" + errs[0]
            self._flash(msg)
            self._notify_status(msg)
            return False
        sig = self._current_signal_key()
        leaves = [{"left": fid, "op": ">", "right": 0} for fid in node_ids]
        group = {mode: leaves}
        cond = self._signals.get(sig)
        focus_path: Optional[Tuple[int, ...]] = None
        flatten = False
        if cond is None:
            self._signals[sig] = group
            focus_path = ()
        elif isinstance(cond, dict) and (set(cond.keys()) == {"all"} or set(cond.keys()) == {"any"}):
            cur_mode = "all" if "all" in cond else "any"
            children = cond.get(cur_mode)
            if not isinstance(children, list):
                children = []
                cond[cur_mode] = children
            if cur_mode == mode:
                start = len(children)
                children.extend(copy.deepcopy(leaves))
                focus_path = (start,)
                flatten = True
            else:
                children.append(group)
                focus_path = (len(children) - 1,)
        else:
            self._signals[sig] = {"all": [cond, group]}
            focus_path = (1,)
        if focus_path is None:
            return False
        self._active_signal_key = sig
        focus = self._cond_key(sig, focus_path)
        self._dispatch(focus)
        title = SIGNAL_TITLES.get(sig, sig)
        mode_cn = "同时满足 (AND)" if mode == "all" else "任一满足 (OR)"
        names = "、".join(self._factor_node_name(k) for k in keys)
        self._flash("已追加因子组合：%s · %s → 信号「%s」" % (mode_cn, names, title))
        self._notify_status("已追加因子组合：%s（%d 个因子）→ 当前信号「%s」（尚未保存）" % (mode_cn, len(node_ids), title))
        return True

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                try:
                    widget.setParent(None)
                    widget.deleteLater()
                except Exception:
                    pass

    def _insp_label(self, text: str, *, muted: bool = False, bold: bool = False, size: int = 10) -> QLabel:
        label = QLabel(text, self.inspector)
        label.setWordWrap(True)
        label.setFont(theme.font(size, bold=bold, ui=self._ui))
        label.setStyleSheet("color: %s;" % (self._c["muted"] if muted else self._c["text"]))
        return label

    def _fill_factor_combo(self, combo: QComboBox, current: str) -> None:
        combo.blockSignals(True)
        combo.clear()
        for factor in self._factors:
            fid = str(factor.get("id") or "")
            if not fid:
                continue
            label = "%s · %s" % (factor.get("name") or fid, fid)
            if factor.get("enabled", True) is False:
                label += "（已禁用）"
            combo.addItem(label, fid)
        idx = combo.findData(str(current or ""))
        if idx < 0 and current:
            combo.addItem("未知因子 · %s（不存在）" % current, str(current))
            idx = combo.count() - 1
        if idx < 0 and combo.count():
            idx = 0
        if idx >= 0:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)

    def _sync_inspector(self) -> None:
        self._clear_layout(self.inspector_layout)
        self._inspector_apply_btn = None
        self.inspector_factor_combo = None
        self.inspector_op_combo = None
        self.inspector_right_kind_combo = None
        self.inspector_right_stack = None
        self.inspector_value_spin = None
        self.inspector_right_factor_combo = None
        self.inspector_mode_combo = None
        header = QLabel("检查器", self.inspector)
        header.setObjectName("graphInspectorTitle")
        header.setFont(theme.font(12, bold=True, ui=self._ui))
        self.inspector_layout.addWidget(header)
        node = self.selected_node()
        if node is None:
            self.inspector_layout.addWidget(self._insp_label("未选中节点。点击画布中的节点查看/编辑；拖因子到叶子可更改关联指标，拖叶子到组/根可移动归属。", muted=True))
            self.inspector_layout.addStretch(1)
            return
        if node.kind == "leaf" and isinstance(node.cond, dict):
            title = self._insp_label(self._leaf_title(node.cond), bold=True, size=11)
            self.inspector_layout.addWidget(title)
            self.inspector_layout.addWidget(self._insp_label("条件叶子 · %s" % self._leaf_sub(node.cond), muted=True))
            self.inspector_layout.addWidget(self._insp_label("左因子（关联指标）", muted=True))
            self.inspector_factor_combo = QComboBox(self.inspector)
            self.inspector_factor_combo.setToolTip("选择该条件左侧关联的因子/指标")
            self._fill_factor_combo(self.inspector_factor_combo, str(node.cond.get("left") or ""))
            self.inspector_layout.addWidget(self.inspector_factor_combo)
            self.inspector_layout.addWidget(self._insp_label("操作符", muted=True))
            self.inspector_op_combo = QComboBox(self.inspector)
            for code, symbol in OP_ITEMS:
                self.inspector_op_combo.addItem("%s  %s" % (OP_LABELS.get(code, code), symbol), code)
            op = str(node.cond.get("op") or "")
            op_idx = self.inspector_op_combo.findData(op)
            if op_idx < 0 and op:
                self.inspector_op_combo.addItem("未知操作符 · %s" % op, op)
                op_idx = self.inspector_op_combo.count() - 1
            if op_idx >= 0:
                self.inspector_op_combo.setCurrentIndex(op_idx)
            self.inspector_layout.addWidget(self.inspector_op_combo)
            self.inspector_layout.addWidget(self._insp_label("右值类型", muted=True))
            self.inspector_right_kind_combo = QComboBox(self.inspector)
            self.inspector_right_kind_combo.addItem("数值", "value")
            self.inspector_right_kind_combo.addItem("因子", "factor")
            right = node.cond.get("right")
            is_factor = isinstance(right, dict)
            self.inspector_right_kind_combo.setCurrentIndex(1 if is_factor else 0)
            self.inspector_layout.addWidget(self.inspector_right_kind_combo)
            self.inspector_right_stack = QStackedWidget(self.inspector)
            self.inspector_right_stack.setStyleSheet("QStackedWidget { background: transparent; }")
            self.inspector_value_spin = QDoubleSpinBox(self.inspector)
            self.inspector_value_spin.setDecimals(4)
            self.inspector_value_spin.setRange(-1_000_000_000_000.0, 1_000_000_000_000.0)
            self.inspector_value_spin.setSingleStep(0.1)
            self.inspector_value_spin.setKeyboardTracking(False)
            self.inspector_value_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
            try:
                self.inspector_value_spin.setValue(float(right) if not is_factor else 0.0)
            except (TypeError, ValueError):
                self.inspector_value_spin.setValue(0.0)
            self.inspector_right_stack.addWidget(self.inspector_value_spin)
            self.inspector_right_factor_combo = QComboBox(self.inspector)
            self._fill_factor_combo(self.inspector_right_factor_combo, str(right.get("factor") or "") if isinstance(right, dict) else "")
            self.inspector_right_stack.addWidget(self.inspector_right_factor_combo)
            self.inspector_right_stack.setCurrentIndex(1 if is_factor else 0)
            self.inspector_layout.addWidget(self.inspector_right_stack)
            self.inspector_right_kind_combo.currentIndexChanged.connect(self._on_inspector_kind_changed)
            self._inspector_apply_btn = QPushButton("应用修改", self.inspector)
            self._inspector_apply_btn.setProperty("variant", "primary")
            self._inspector_apply_btn.setFixedHeight(28)
            self._inspector_apply_btn.setAutoDefault(False)
            self._inspector_apply_btn.setToolTip("把上面的字段写回草稿并同步信号逻辑 / JSON / 图谱")
            self._inspector_apply_btn.clicked.connect(lambda: self.apply_inspector())
            self.inspector_layout.addWidget(self._inspector_apply_btn)
            self.inspector_layout.addWidget(self._insp_label("也可拖因子节点到该叶子（改左因子），或拖该叶子到其它组/根（移动归属）。", muted=True))
            self.inspector_layout.addStretch(1)
            return
        if node.kind == "group":
            style = _GROUP_STYLE.get(node.mode, _GROUP_STYLE["all"])
            self.inspector_layout.addWidget(self._insp_label("%s 组" % style["label"], bold=True, size=12))
            self.inspector_layout.addWidget(self._insp_label("子条件 %d 个 · %s" % (len(node.children), style["sub"]), muted=True))
            if node.mode == "not":
                self.inspector_layout.addWidget(self._insp_label("NOT 组只允许 1 个子条件；拖叶子到 NOT 组会替换其当前子条件。", muted=True))
            self.inspector_layout.addWidget(self._insp_label("组合方式（ALL / ANY / NOT）", muted=True))
            self.inspector_mode_combo = QComboBox(self.inspector)
            self.inspector_mode_combo.addItem("ALL · 全部满足", "all")
            self.inspector_mode_combo.addItem("ANY · 任一满足", "any")
            self.inspector_mode_combo.addItem("NOT · 取反（单条件）", "not")
            idx = self.inspector_mode_combo.findData(node.mode)
            if idx >= 0:
                self.inspector_mode_combo.setCurrentIndex(idx)
            self.inspector_layout.addWidget(self.inspector_mode_combo)
            self._inspector_apply_btn = QPushButton("应用修改", self.inspector)
            self._inspector_apply_btn.setProperty("variant", "primary")
            self._inspector_apply_btn.setFixedHeight(28)
            self._inspector_apply_btn.setAutoDefault(False)
            self._inspector_apply_btn.clicked.connect(lambda: self.apply_inspector())
            self.inspector_layout.addWidget(self._inspector_apply_btn)
            self.inspector_layout.addWidget(self._insp_label("ALL/ANY 为空时仍可显示，但保存前需补条件；切换为 NOT 且多子条件时会包成 NOT(ALL(...))。", muted=True))
            self.inspector_layout.addStretch(1)
            return
        if node.kind == "root":
            sig = node.signal_key
            cond = self._signals.get(sig)
            self.inspector_layout.addWidget(self._insp_label("%s · 信号根节点" % SIGNAL_TITLES.get(sig, sig), bold=True, size=12))
            self.inspector_layout.addWidget(self._insp_label("signal key：%s" % sig, muted=True))
            if cond is None:
                self.inspector_layout.addWidget(self._insp_label("尚未设置条件；用下方「添加条件 / ALL / ANY / NOT 组」创建。", muted=True))
            elif isinstance(cond, dict) and ("all" in cond or "any" in cond):
                kind = "all" if "all" in cond else "any"
                self.inspector_layout.addWidget(self._insp_label("当前：%s 组 · %d 个子条件" % ("ALL" if kind == "all" else "ANY", len(cond.get(kind) or [])), muted=True))
            else:
                self.inspector_layout.addWidget(self._insp_label("当前：自定义根结构（切换 ALL/ANY 将包裹为对应组）。", muted=True))
            self.inspector_layout.addWidget(self._insp_label("根组合方式（ALL / ANY）", muted=True))
            self.inspector_mode_combo = QComboBox(self.inspector)
            cur = ""
            if isinstance(cond, dict):
                if ("all" in cond) != ("any" in cond):
                    cur = "all" if "all" in cond else "any"
                elif "all" in cond:
                    cur = "all"
            self.inspector_mode_combo.addItem("（保持当前结构）", "")
            self.inspector_mode_combo.addItem("ALL · 全部满足", "all")
            self.inspector_mode_combo.addItem("ANY · 任一满足", "any")
            idx = self.inspector_mode_combo.findData(cur) if cur else 0
            if idx >= 0:
                self.inspector_mode_combo.setCurrentIndex(idx)
            self.inspector_layout.addWidget(self.inspector_mode_combo)
            self._inspector_apply_btn = QPushButton("应用修改", self.inspector)
            self._inspector_apply_btn.setProperty("variant", "primary")
            self._inspector_apply_btn.setFixedHeight(28)
            self._inspector_apply_btn.setAutoDefault(False)
            self._inspector_apply_btn.clicked.connect(lambda: self.apply_inspector())
            self.inspector_layout.addWidget(self._inspector_apply_btn)
            self.inspector_layout.addWidget(self._insp_label("根节点即该 signal 的 condition；选中根后可用上方「添加条件 / ALL / ANY / NOT 组」。", muted=True))
            self.inspector_layout.addStretch(1)
            return
        if node.kind == "factor":
            factor = self._factor_by_id.get(node.factor_id, {})
            self.inspector_layout.addWidget(self._insp_label("因子节点", bold=True, size=12))
            self.inspector_layout.addWidget(self._insp_label(str(factor.get("name") or node.factor_id), bold=True, size=11))
            self.inspector_layout.addWidget(self._insp_label("id：%s" % node.factor_id, muted=True))
            if _graph_is_formula(factor):
                src = str(factor.get("source") or "").strip().lower()
                src_text = {"ai": "AI 生成", "local-demo": "本地演示（非真实 AI 模型）", "demo": "本地演示（非真实 AI 模型）", "user": "用户自定义"}.get(src, src or "自定义")
                self.inspector_layout.addWidget(self._insp_label("自定义公式 · 来源：%s" % src_text, muted=True))
                formula_text = _graph_formula_line(factor)
                box = QPlainTextEdit(self.inspector)
                box.setReadOnly(True)
                box.setPlainText(formula_text)
                box.setFont(theme.font(9, mono=True, ui=self._ui))
                box.setMaximumHeight(96)
                box.setToolTip(formula_text)
                self.inspector_layout.addWidget(box)
                desc = str(factor.get("description") or "").strip()
                if desc:
                    self.inspector_layout.addWidget(self._insp_label("说明：%s" % desc, muted=True))
            else:
                self.inspector_layout.addWidget(self._insp_label("指标：%s（%s）" % (self._indicator_name(factor), factor.get("indicator") or "—"), muted=True))
                params = factor.get("params") if isinstance(factor.get("params"), dict) else {}
                ptext = ", ".join("%s=%s" % (k, _fmt_number(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v) for k, v in params.items()) or "无参数"
                self.inspector_layout.addWidget(self._insp_label("参数：%s" % ptext, muted=True))
            enabled = factor.get("enabled", True) is not False
            refs = sum(_count_ref(self._signals.get(sig), node.factor_id) for sig in SIGNAL_KEYS)
            self.inspector_layout.addWidget(self._insp_label("状态：%s · 条件引用 %d 次" % ("启用" if enabled else "已禁用", refs), muted=True))
            sel_keys = self.factor_selection_keys()
            if node.key in sel_keys and len(sel_keys) >= 2:
                names = "、".join(self._factor_node_name(k) for k in sel_keys)
                self.inspector_layout.addWidget(
                    self._insp_label(
                        "已多选 %d 个因子（按选择顺序）：%s。右键已选中的因子卡片可设置比较 / AND / OR 关联（A=先选，B=后选）。"
                        % (len(sel_keys), names),
                        bold=True,
                    )
                )
            elif len(sel_keys) == 1 and sel_keys[0] == node.key:
                self.inspector_layout.addWidget(self._insp_label("已选中 1 个因子；再点击其它因子卡片可多选，≥2 后右键设置关联方式。", muted=True))
            self.inspector_layout.addWidget(self._insp_label("拖该因子节点到任意叶子可立即设置其左因子；因子的增删改请在「因子定义」页完成。", muted=True))
            self.inspector_layout.addStretch(1)
            return
        # raw
        self.inspector_layout.addWidget(self._insp_label("非标准条件节点（只读）", bold=True, size=11))
        self.inspector_layout.addWidget(self._insp_label("该节点无法用图形控件编辑，请到「JSON 源码」修改。其它节点编辑不会丢失它。", muted=True))
        try:
            preview = json.dumps(node.cond, ensure_ascii=False, indent=2)[:600]
        except Exception:
            preview = str(node.cond)
        text = QPlainTextEdit(self.inspector)
        text.setReadOnly(True)
        text.setPlainText(preview)
        text.setFont(theme.font(9, mono=True, ui=self._ui))
        text.setMaximumHeight(120)
        self.inspector_layout.addWidget(text)
        self.inspector_layout.addStretch(1)

    def _on_inspector_kind_changed(self, index: int) -> None:
        if self.inspector_right_stack is not None:
            self.inspector_right_stack.setCurrentIndex(1 if index == 1 else 0)

    # ------------------------------------------------------------------ 修改（in-place + emit）
    def _dispatch(self, focus_key: str) -> None:
        new_signals = copy.deepcopy(self._signals)
        if isinstance(self._scheme, dict):
            self._scheme["signals"] = copy.deepcopy(new_signals)
        self.signalsChanged.emit(new_signals, str(focus_key or ""))
        # 没有父级接收者（独立测试）时也保持本地一致；父级已 load_data 时等价重建
        self._rebuild_all(select_key=focus_key)

    def _default_leaf(self) -> Optional[Dict[str, Any]]:
        factors = [f for f in self._factors if f.get("id")]
        if not factors:
            return None
        first = next((f for f in factors if f.get("enabled", True) is not False), factors[0])
        return {"left": str(first.get("id") or ""), "op": ">", "right": 0.0}

    def _resolve_add_target(self, target_key: Optional[str]) -> Optional[GraphNode]:
        key = target_key if target_key is not None else self._selected_key
        node = self._node_by_key.get(key) if key else None
        if node is not None:
            if node.kind in ("root", "group"):
                return node
            if node.kind == "leaf" and node.parent is not None and node.parent.kind in ("root", "group"):
                return node.parent
            if node.kind in ("raw",) and node.parent is not None and node.parent.kind in ("root", "group"):
                return node.parent
        roots = [n for n in self._nodes if n.kind == "root"]
        if self._visible_signals:
            root = self._node_by_key.get(self._root_key(self._visible_signals[0]))
            if root is not None:
                return root
        return roots[0] if roots else None

    def _replace_condition(self, node: GraphNode, new_cond: Any) -> None:
        parent = node.parent
        if parent is None:
            return
        if parent.kind == "root":
            self._signals[parent.signal_key] = new_cond
        elif parent.kind == "group":
            if parent.mode == "not":
                parent.cond["not"] = new_cond
            else:
                try:
                    parent.cond[parent.mode][node.slot] = new_cond
                except Exception:
                    pass

    def _remove_condition_node(self, node: GraphNode) -> None:
        parent = node.parent
        if parent is None:
            return
        if parent.kind == "root":
            self._signals.pop(parent.signal_key, None)
        elif parent.kind == "group":
            if parent.mode == "not":
                self._remove_condition_node(parent)
            else:
                try:
                    del parent.cond[parent.mode][node.slot]
                except Exception:
                    pass

    def _insert_into_target(self, target: GraphNode, new_cond: Any) -> Optional[Tuple[str, Tuple[int, ...]]]:
        """把 new_cond 挂到 target（root/group/not）下，返回 (signal, path)。"""
        if target.kind == "root":
            sig = target.signal_key
            cond = self._signals.get(sig)
            if cond is None:
                # 空根首次添加「条件」时包成标准 ALL 组（与信号逻辑简单结构一致）；
                # 添加 ALL/ANY/NOT 组时直接作为根条件。
                if isinstance(new_cond, dict) and {"left", "op", "right"} <= set(new_cond.keys()):
                    self._signals[sig] = {"all": [new_cond]}
                    return sig, (0,)
                self._signals[sig] = new_cond
                return sig, ()
            if isinstance(cond, dict) and ("all" in cond or "any" in cond):
                mode = "all" if "all" in cond else "any"
                children = cond.get(mode)
                if isinstance(children, list):
                    children.append(new_cond)
                    return sig, (len(children) - 1,)
            self._signals[sig] = {"all": [cond, new_cond]}
            return sig, (1,)
        if target.kind == "group":
            sig = target.signal_key
            if target.mode in ("all", "any"):
                children = target.cond.get(target.mode)
                if not isinstance(children, list):
                    return None
                children.append(new_cond)
                return sig, target.path + (len(children) - 1,)
            if target.mode == "not":
                old = target.cond.get("not")
                if old is None:
                    target.cond["not"] = new_cond
                    return sig, target.path + (0,)
                target.cond["not"] = {"all": [old, new_cond]}
                return sig, target.path + (0, 1)
        return None

    def _attach_new(self, new_cond: Any, target_key: Optional[str], label: str) -> bool:
        target = self._resolve_add_target(target_key)
        if target is None:
            self._flash("请先在画布中选择一个组或根节点")
            return False
        result = self._insert_into_target(target, new_cond)
        if result is None:
            return False
        sig, path = result
        self._dispatch(self._cond_key(sig, path))
        self._flash("%s已添加" % label)
        return True

    def add_condition(self, target_key: Optional[str] = None) -> bool:
        leaf = self._default_leaf()
        if leaf is None:
            self._flash("请先在「因子定义」中添加因子，再添加条件")
            return False
        return self._attach_new(leaf, target_key, "条件")

    def add_group(self, mode: str = "all", target_key: Optional[str] = None) -> bool:
        mode = "any" if str(mode) == "any" else "all"
        leaf = self._default_leaf()
        if leaf is None:
            self._flash("请先在「因子定义」中添加因子，再添加分组")
            return False
        return self._attach_new({mode: [leaf]}, target_key, " %s 组" % mode.upper())

    def add_not(self, target_key: Optional[str] = None) -> bool:
        leaf = self._default_leaf()
        if leaf is None:
            self._flash("请先在「因子定义」中添加因子，再添加 NOT 组")
            return False
        return self._attach_new({"not": leaf}, target_key, " NOT 组")

    def delete_selected(self) -> bool:
        node = self.selected_node()
        if node is None:
            return False
        if node.kind == "factor":
            self._flash("因子节点请到「因子定义」删除")
            return False
        if node.kind == "root":
            self._signals.pop(node.signal_key, None)
            self._dispatch(node.key)
            self._flash("已清空「%s」的条件" % SIGNAL_TITLES.get(node.signal_key, node.signal_key))
            return True
        parent = node.parent
        # 计算删除后的焦点：父组（all/any）保留则选父组，否则选根
        focus = ""
        anc = parent
        while anc is not None:
            if anc.kind == "root":
                focus = anc.key
                break
            if anc.kind == "group" and anc.mode in ("all", "any"):
                focus = anc.key
                break
            anc = anc.parent
        sig = node.signal_key
        if not focus:
            focus = self._root_key(sig)
        self._remove_condition_node(node)
        self._dispatch(focus)
        self._flash("已删除选中节点")
        return True

    def _on_inspector_apply(self) -> None:  # 占位，实际由 apply_inspector 处理
        self.apply_inspector()

    def apply_inspector(self) -> bool:
        """把 Inspector 当前字段写回选中节点；成功返回 True。"""
        node = self.selected_node()
        if node is None:
            return False
        if node.kind == "leaf" and isinstance(node.cond, dict):
            if self.inspector_factor_combo is None or self.inspector_op_combo is None:
                return False
            left = str(self.inspector_factor_combo.currentData() or "")
            op = str(self.inspector_op_combo.currentData() or "")
            kind = str(self.inspector_right_kind_combo.currentData() or "value") if self.inspector_right_kind_combo is not None else "value"
            if not left:
                self._flash("左因子不能为空")
                return False
            if op not in ALL_OPS:
                self._flash("操作符非法")
                return False
            if kind == "factor":
                rf = str(self.inspector_right_factor_combo.currentData() or "") if self.inspector_right_factor_combo is not None else ""
                if not rf:
                    self._flash("请选择右因子")
                    return False
                right: Any = {"factor": rf}
            else:
                value = float(self.inspector_value_spin.value()) if self.inspector_value_spin is not None else 0.0
                right = int(value) if math.isfinite(value) and value.is_integer() else round(value, 4)
            node.cond["left"] = left
            node.cond["op"] = op
            node.cond["right"] = right
            self._dispatch(node.key)
            self._flash("已更新条件 → %s" % self._leaf_title(node.cond))
            return True
        if node.kind == "group" and isinstance(node.cond, dict) and self.inspector_mode_combo is not None:
            new_mode = str(self.inspector_mode_combo.currentData() or node.mode)
            if new_mode == node.mode:
                return False
            old_mode = node.mode
            if old_mode == "not":
                children = [node.cond.get("not")] if isinstance(node.cond.get("not"), dict) else []
            else:
                children = list(node.cond.get(old_mode) or []) if isinstance(node.cond.get(old_mode), list) else []
            if new_mode == "not":
                if not children:
                    self._flash("空组无法切换为 NOT（NOT 需要一个子条件）")
                    return False
                new_cond = {"not": children[0]} if len(children) == 1 else {"not": {"all": children}}
            else:
                new_cond = {new_mode: children}
            if node.parent is None:
                return False
            self._replace_condition(node, new_cond)
            node.cond = new_cond
            node.mode = new_mode
            self._dispatch(node.key)
            self._flash("组合方式已切换为 %s" % new_mode.upper())
            return True
        if node.kind == "root" and self.inspector_mode_combo is not None:
            new_mode = str(self.inspector_mode_combo.currentData() or "")
            if not new_mode:
                return False
            sig = node.signal_key
            cond = self._signals.get(sig)
            if cond is None:
                leaf = self._default_leaf()
                if leaf is None:
                    self._flash("请先在「因子定义」中添加因子")
                    return False
                self._signals[sig] = {new_mode: [leaf]}
            elif isinstance(cond, dict) and ("all" in cond or "any" in cond):
                old_mode = "all" if "all" in cond else "any"
                if old_mode == new_mode:
                    return False
                self._signals[sig] = {new_mode: list(cond.get(old_mode) or [])}
            else:
                self._signals[sig] = {new_mode: [cond]}
            self._dispatch(node.key)
            self._flash("根组合方式已设为 %s" % new_mode.upper())
            return True
        return False

    def toggle_group_mode(self, key: str) -> bool:
        """快捷切换 ALL↔ANY（组或根；根仅当顶层为 all/any 时）。"""
        node = self._node_by_key.get(str(key or ""))
        if node is None:
            return False
        if node.kind == "group" and node.mode in ("all", "any") and isinstance(node.cond, dict):
            old_mode = node.mode
            new_mode = "any" if old_mode == "all" else "all"
            new_cond = {new_mode: list(node.cond.get(old_mode) or [])}
            self._replace_condition(node, new_cond)
            node.cond = new_cond
            node.mode = new_mode
            self._dispatch(node.key)
            self._flash("组合方式 %s → %s" % (old_mode.upper(), new_mode.upper()))
            return True
        if node.kind == "root":
            sig = node.signal_key
            cond = self._signals.get(sig)
            if isinstance(cond, dict) and (("all" in cond) != ("any" in cond)):
                old_mode = "all" if "all" in cond else "any"
                new_mode = "any" if old_mode == "all" else "all"
                self._signals[sig] = {new_mode: list(cond.get(old_mode) or [])}
                self._dispatch(node.key)
                self._flash("根组合方式 %s → %s" % (old_mode.upper(), new_mode.upper()))
                return True
        return False

    def set_factor_for_leaf(self, leaf_key: str, factor_id: str) -> bool:
        node = self._node_by_key.get(str(leaf_key or ""))
        if node is None or node.kind != "leaf" or not isinstance(node.cond, dict):
            return False
        fid = str(factor_id or "")
        if fid not in self._factor_by_id:
            self._flash("未知因子：%s" % fid)
            return False
        if node.cond.get("left") == fid:
            return False
        node.cond["left"] = fid
        self._dispatch(node.key)
        self._flash("已将条件左因子设为 %s" % fid)
        return True

    def move_leaf_to(self, leaf_key: str, target_key: str) -> bool:
        """把叶子移动到另一个组/根（保持其它条件顺序）；拖到 NOT 组则替换其子条件。"""
        leaf = self._node_by_key.get(str(leaf_key or ""))
        target = self._node_by_key.get(str(target_key or ""))
        if leaf is None or leaf.kind != "leaf" or not isinstance(leaf.cond, dict):
            return False
        if target is None or target.kind not in ("root", "group"):
            return False
        if target is leaf.parent:
            return False
        if target.kind == "group" and target.mode == "not" and leaf.parent is target:
            return False
        # 若 target 是 leaf 的后代（leaf 无子节点，不会发生）或祖先? 允许移动到祖先组/根。
        parent_before = leaf.parent
        # 记录插入前的目标路径索引（删除源之后重新取 target 引用；同一 dict 内对象保持）
        moved = leaf.cond
        self._remove_condition_node(leaf)
        # 若 target 是源路径上的 NOT 且被连带移除（不可能：target==其唯一 child 的 NOT 已早退）
        result = self._insert_into_target(target, moved)
        if result is None:
            # 回滚：若目标失效，尝试恢复原父（保底：不丢失）
            if parent_before is not None:
                self._insert_into_target(parent_before, moved)
            self._rebuild_all(select_key=leaf_key)
            return False
        sig, path = result
        focus = self._cond_key(sig, path)
        self._dispatch(focus)
        self._flash("已移动条件到 %s" % (SIGNAL_TITLES.get(sig, sig) + " / " + (target.mode.upper() if target.kind == "group" else "根")))
        return True

    def _flash(self, text: str) -> None:
        try:
            self.hint_lbl.setText(str(text or self._default_hint))
        except Exception:
            pass

    def auto_layout(self) -> None:
        self._apply_layout()
        self._sync_inspector()

    def reset_view(self) -> None:
        self._apply_layout()
        try:
            self.scroll.verticalScrollBar().setValue(0)
            self.scroll.horizontalScrollBar().setValue(0)
        except Exception:
            pass
        self._sync_inspector()

    # ------------------------------------------------------------------ 鼠标：选中 / 拖动 / 放置
    def _node_at(self, pos: QPointF, kinds: Optional[Sequence[str]] = None) -> Optional[GraphNode]:
        for node in reversed(self._nodes):
            if kinds is not None and node.kind not in kinds:
                continue
            if node.rect.adjusted(-2.0, -2.0, 2.0, 2.0).contains(pos):
                return node
        return None

    def _nearest_leaf(self, pos: QPointF, margin: float = 36.0) -> Optional[GraphNode]:
        best: Optional[GraphNode] = None
        best_dist = 1e18
        for node in self._nodes:
            if node.kind != "leaf":
                continue
            r = node.rect
            dx = max(r.left() - pos.x(), 0.0, pos.x() - r.right())
            dy = max(r.top() - pos.y(), 0.0, pos.y() - r.bottom())
            dist = math.hypot(dx, dy)
            if dist <= margin and dist < best_dist:
                best = node
                best_dist = dist
        return best

    def _on_canvas_press(self, pos: QPointF) -> None:
        node = self._node_at(pos)
        if node is not None:
            if node.kind == "factor":
                # 因子卡片：按下只准备拖动/选中 Inspector；松开未拖动时才 toggle 多选
                self._selected_key = node.key
                self._sync_inspector()
            else:
                self._multi_factor_keys = []
                self.select_node(node.key)
            self._drag = {
                "key": node.key,
                "offset": QPointF(pos.x() - node.x, pos.y() - node.y),
                "start": QPointF(pos),
                "moved": False,
            }
            self._drop_key = ""
            self.canvas.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self._drag = None
            self._drop_key = ""
            self._multi_factor_keys = []
            self.select_node("")
        self.canvas.update()

    def _on_canvas_move(self, pos: QPointF, buttons: Any) -> None:
        drag = self._drag
        if drag is None:
            hover = self._node_at(pos)
            self.canvas.setCursor(Qt.CursorShape.OpenHandCursor if hover is not None else Qt.CursorShape.ArrowCursor)
            return
        node = self._node_by_key.get(drag["key"])
        if node is None:
            return
        dx = pos.x() - drag["start"].x()
        dy = pos.y() - drag["start"].y()
        if abs(dx) + abs(dy) > 3:
            drag["moved"] = True
        if drag["moved"]:
            node.x = max(2.0, min(self._canvas_w - node.w - 2.0, pos.x() - drag["offset"].x()))
            node.y = max(2.0, min(self._canvas_h - node.h - 2.0, pos.y() - drag["offset"].y()))
            self._drop_key = ""
            if node.kind == "factor":
                target = self._nearest_leaf(pos)
                self._drop_key = target.key if target is not None and target.key != self._selected_key else ""
            elif node.kind == "leaf":
                target = self._node_at(pos, kinds=("group", "root"))
                if target is not None and target is not node.parent:
                    self._drop_key = target.key
                else:
                    factor = self._node_at(pos, kinds=("factor",))
                    if factor is not None:
                        self._drop_key = factor.key
            self.canvas.update()

    def _on_canvas_release(self, pos: QPointF) -> None:
        drag = self._drag
        self._drag = None
        drop_key = self._drop_key
        self._drop_key = ""
        self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
        if drag is None:
            return
        node = self._node_by_key.get(drag["key"])
        if not drag.get("moved"):
            if node is not None and node.kind == "factor":
                self.toggle_factor_selection(node.key)
            self.canvas.update()
            return
        target = self._node_by_key.get(drop_key) if drop_key else None
        acted = False
        if node is not None and target is not None:
            if node.kind == "factor" and target.kind == "leaf":
                acted = self.set_factor_for_leaf(target.key, node.factor_id)
            elif node.kind == "leaf" and target.kind in ("group", "root"):
                acted = self.move_leaf_to(node.key, target.key)
            elif node.kind == "leaf" and target.kind == "factor":
                acted = self.set_factor_for_leaf(node.key, target.factor_id)
        if not acted:
            self._flash("已移动节点位置（可点「自动布局」重排）")
        self.canvas.update()

    def _on_canvas_double_click(self, pos: QPointF) -> None:
        node = self._node_at(pos)
        if node is None:
            return
        if node.kind == "group" and node.mode in ("all", "any"):
            self.toggle_group_mode(node.key)
        elif node.kind == "root":
            self.toggle_group_mode(node.key)

    # ------------------------------------------------------------------ 绘制
    def _elide(self, painter: QPainter, text: str, width: float) -> str:
        if width <= 8:
            return ""
        return QFontMetrics(painter.font()).elidedText(str(text), Qt.TextElideMode.ElideRight, int(width))

    def _paint_canvas(self, painter: QPainter, rect: Any) -> None:
        c = self._c
        w = float(self.canvas.width())
        h = float(self.canvas.height())
        painter.fillRect(0, 0, int(w), int(h), QColor(c.get("chart_bg", "#FFFFFF")))
        # 点阵背景
        dot = QColor(c.get("chart_grid", "#D2D8E0"))
        dot.setAlpha(95)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot)
        for gx in range(14, int(w), 24):
            for gy in range(14, int(h), 24):
                painter.drawEllipse(QPointF(gx, gy), 0.9, 0.9)
        if not self._nodes:
            painter.setPen(QColor(c.get("text_secondary", "#465365")))
            painter.setFont(theme.font(13, bold=True, ui=self._ui))
            painter.drawText(QRectF(0, h / 2 - 26, w, 24), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), "暂无因子与信号节点")
            painter.setPen(QColor(c.get("muted", "#7B8797")))
            painter.setFont(theme.font(10, ui=self._ui))
            painter.drawText(QRectF(0, h / 2 + 2, w, 22), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), "请先在因子定义中添加因子，并在信号逻辑中添加条件")
            return
        selected = self.selected_node()
        sel_key = selected.key if selected is not None else ""
        highlight_factors = set()
        if selected is not None:
            if selected.kind == "leaf" and isinstance(selected.cond, dict):
                highlight_factors.add(str(selected.cond.get("left") or ""))
                right = selected.cond.get("right")
                if isinstance(right, dict):
                    highlight_factors.add(str(right.get("factor") or ""))
            elif selected.kind == "factor":
                highlight_factors.add(selected.factor_id)
        # 1) 边
        edge_defs = self._edge_defs()
        for edge in edge_defs:
            src = self._node_by_key.get(edge["source"])
            dst = self._node_by_key.get(edge["target"])
            if src is None or dst is None:
                continue
            incident = (sel_key in (src.key, dst.key)) or (selected is not None and selected.kind == "factor" and src.kind == "factor" and src.factor_id == selected.factor_id and dst.kind == "leaf")
            self._paint_edge(painter, edge, src, dst, incident, selected)
        # 2) 节点
        for node in self._nodes:
            is_sel = node.key == sel_key
            is_drop = bool(self._drop_key) and node.key == self._drop_key
            self._paint_node(painter, node, is_sel, is_drop, node.kind == "factor" and node.factor_id in highlight_factors)

    def _paint_edge(self, painter: QPainter, edge: Dict[str, str], src: GraphNode, dst: GraphNode, incident: bool, selected: Optional[GraphNode]) -> None:
        c = self._c
        kind = edge["kind"]
        if kind == "tree":
            p0 = QPointF(src.x + src.w / 2.0, src.y + src.h)
            p3 = QPointF(dst.x + dst.w / 2.0, dst.y)
            c1 = QPointF(p0.x(), p0.y() + max(18.0, (p3.y() - p0.y()) * 0.48))
            c2 = QPointF(p3.x(), p3.y() - max(18.0, (p3.y() - p0.y()) * 0.48))
            base = QColor(c.get("muted", "#7B8797"))
            base.setAlpha(180)
            color = QColor(c.get("accent", "#1F6FD6")) if incident else base
            width = 2.0 if incident else 1.35
        else:
            p0 = QPointF(src.x + src.w, src.y + src.h / 2.0)
            p3 = QPointF(dst.x, dst.y + dst.h / 2.0)
            dx = p3.x() - p0.x()
            c1 = QPointF(p0.x() + dx * 0.55, p0.y())
            c2 = QPointF(p3.x() - dx * 0.55, p3.y())
            if kind == "factor_right":
                color = QColor(c.get("warning", "#BE7A12"))
                width = 2.2 if incident else 1.35
            else:
                color = QColor(c.get("accent", "#1F6FD6"))
                width = 2.2 if incident else 1.45
            if not incident:
                color.setAlpha(125 if kind == "factor_left" else 110)
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if kind == "factor_right":
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([4.0, 3.0])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(p0)
        path.cubicTo(c1, c2, p3)
        painter.drawPath(path)
        # 箭头
        self._paint_arrow(painter, p3, c2, color)

    def _paint_arrow(self, painter: QPainter, tip: QPointF, control: QPointF, color: QColor) -> None:
        dx = tip.x() - control.x()
        dy = tip.y() - control.y()
        length = math.hypot(dx, dy)
        if length < 0.001:
            return
        ux, uy = dx / length, dy / length
        size = 6.2
        base_x = tip.x() - ux * size
        base_y = tip.y() - uy * size
        nx, ny = -uy, ux
        poly = QPolygonF(
            [
                QPointF(tip.x() - ux * 1.5, tip.y() - uy * 1.5),
                QPointF(base_x + nx * (size * 0.48), base_y + ny * (size * 0.48)),
                QPointF(base_x - nx * (size * 0.48), base_y - ny * (size * 0.48)),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(poly)

    def _paint_node(self, painter: QPainter, node: GraphNode, selected: bool, drop: bool, factor_highlight: bool = False) -> None:
        c = self._c
        r = node.rect
        if node.kind == "factor":
            factor = self._factor_by_id.get(node.factor_id, {})
            enabled = factor.get("enabled", True) is not False
            multi_rank = 0
            if node.key in self._multi_factor_keys:
                try:
                    multi_rank = self._multi_factor_keys.index(node.key) + 1
                except ValueError:
                    multi_rank = 0
            if selected or factor_highlight or drop or multi_rank:
                bg = QColor(c.get("accent_soft", "#E4EFFF"))
                border = QColor(c.get("accent", "#1F6FD6"))
                border_w = 2.4 if multi_rank else 2.2
            else:
                bg = QColor(c.get("panel", "#FFFFFF") if enabled else c.get("panel_alt", "#F8FAFC"))
                border = QColor(c.get("border", "#C7D0DB") if enabled else c.get("border_light", "#E1E6EC"))
                border_w = 1.2
            self._node_box(painter, r, bg, border, border_w, radius=6.0)
            if drop:
                painter.setPen(QPen(QColor(c.get("accent", "#1F6FD6")), 1.0, Qt.PenStyle.CustomDashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(r.adjusted(-2.0, -2.0, 2.0, 2.0), 7.0, 7.0)
            # 左侧色条
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c.get("accent", "#1F6FD6")) if enabled else QColor(c.get("border", "#C7D0DB")))
            painter.drawRoundedRect(QRectF(r.left() + 1.0, r.top() + 1.5, 3.0, r.height() - 3.0), 1.5, 1.5)
            # 名称
            painter.setFont(theme.font(11, bold=True, ui=self._ui))
            name_color = QColor(c.get("text", "#1D2633") if enabled else c.get("muted", "#7B8797"))
            painter.setPen(name_color)
            name_avail = r.width() - (42.0 if multi_rank else 28.0)
            name = self._elide(painter, str(factor.get("name") or node.factor_id), name_avail)
            painter.drawText(QRectF(r.left() + 12.0, r.top() + 7.0, name_avail, 17.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), name)
            # 多选序号徽标 / 状态点 / 已禁用
            if multi_rank:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(c.get("accent", "#1F6FD6")))
                painter.drawEllipse(QPointF(r.right() - 15.0, r.top() + 14.0), 8.2, 8.2)
                painter.setFont(theme.font(9, bold=True, ui=self._ui))
                painter.setPen(QColor("#FFFFFF"))
                painter.drawText(QRectF(r.right() - 23.0, r.top() + 6.0, 16.0, 16.0), int(Qt.AlignmentFlag.AlignCenter), str(multi_rank))
            elif enabled:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(c.get("up", "#199C61")))
                painter.drawEllipse(QPointF(r.right() - 12.0, r.top() + 13.5), 3.0, 3.0)
            else:
                painter.setFont(theme.font(8, bold=True, ui=self._ui))
                painter.setPen(QColor(c.get("muted", "#7B8797")))
                painter.drawText(QRectF(r.right() - 46.0, r.top() + 7.0, 40.0, 14.0), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), "已禁用")
            # 第二行
            painter.setFont(theme.font(9, mono=True, ui=self._ui))
            painter.setPen(QColor(c.get("muted", "#7B8797")))
            if _graph_is_formula(factor):
                sub = "%s · 自定义公式 · %s" % (node.factor_id, _graph_formula_line(factor))
            else:
                sub = "%s · %s" % (node.factor_id, self._indicator_name(factor))
            painter.drawText(QRectF(r.left() + 12.0, r.top() + 27.0, r.width() - 22.0, 15.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._elide(painter, sub, r.width() - 24.0))
            return
        if node.kind == "root":
            empty = node.empty or self._signals.get(node.signal_key) is None
            title = SIGNAL_TITLES.get(node.signal_key, node.signal_key)
            if selected or drop:
                bg = QColor(c.get("accent_soft", "#E4EFFF"))
                border = QColor(c.get("accent", "#1F6FD6"))
                border_w = 2.2
            elif empty:
                bg = QColor(c.get("panel_alt", "#F8FAFC"))
                border = QColor(c.get("border", "#C7D0DB"))
                border_w = 1.1
            else:
                bg = QColor(c.get("accent_soft", "#E4EFFF"))
                border = QColor("#B9D4F8")
                border_w = 1.4
            self._node_box(painter, r, bg, border, border_w, radius=7.0)
            if drop:
                painter.setPen(QPen(QColor(c.get("accent", "#1F6FD6")), 1.1, Qt.PenStyle.CustomDashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(r.adjusted(-2.5, -2.5, 2.5, 2.5), 8.0, 8.0)
            painter.setFont(theme.font(12, bold=True, ui=self._ui))
            painter.setPen(QColor(c.get("text", "#1D2633") if not empty else c.get("text_secondary", "#465365")))
            painter.drawText(QRectF(r.left() + 11.0, r.top() + 6.0, r.width() - 20.0, 18.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), title)
            painter.setFont(theme.font(9, mono=True, ui=self._ui))
            painter.setPen(QColor(c.get("muted", "#7B8797")))
            n = _count_leaves(self._signals.get(node.signal_key))
            sub = "未设置条件" if empty else ("%s · %d 条件" % (node.signal_key, n))
            painter.drawText(QRectF(r.left() + 11.0, r.top() + 24.0, r.width() - 18.0, 14.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._elide(painter, sub, r.width() - 20.0))
            return
        if node.kind == "group":
            style = _GROUP_STYLE.get(node.mode, _GROUP_STYLE["all"])
            bg = QColor(style["bg"])
            border = QColor(style["border"])
            if selected or drop:
                border = QColor(style["fg"])
                border_w = 2.2
            else:
                border_w = 1.3
            self._node_box(painter, r, bg, border, border_w, radius=6.0)
            if drop:
                painter.setPen(QPen(QColor(c.get("accent", "#1F6FD6")), 1.2, Qt.PenStyle.CustomDashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(r.adjusted(-2.5, -2.5, 2.5, 2.5), 8.0, 8.0)
            painter.setFont(theme.font(11, bold=True, ui=self._ui))
            painter.setPen(QColor(style["fg"]))
            painter.drawText(QRectF(r.left() + 8.0, r.top() + 4.0, r.width() - 12.0, 17.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), style["label"])
            painter.setFont(theme.font(8, ui=self._ui))
            painter.setPen(QColor(c.get("text_secondary", "#465365")))
            sub = style["sub"]
            if not node.children:
                sub = "空组 · 待添加"
            painter.drawText(QRectF(r.left() + 8.0, r.top() + 20.0, r.width() - 10.0, 13.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._elide(painter, sub, r.width() - 14.0))
            return
        if node.kind == "leaf":
            cond = node.cond if isinstance(node.cond, dict) else {}
            if selected or drop:
                bg = QColor(c.get("accent_soft", "#E4EFFF"))
                border = QColor(c.get("accent", "#1F6FD6"))
                border_w = 2.2
            else:
                bg = QColor(c.get("panel", "#FFFFFF"))
                border = QColor(c.get("border", "#C7D0DB"))
                border_w = 1.2
            self._node_box(painter, r, bg, border, border_w, radius=6.0)
            if drop:
                painter.setPen(QPen(QColor(c.get("accent", "#1F6FD6")), 1.1, Qt.PenStyle.CustomDashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(r.adjusted(-2.5, -2.5, 2.5, 2.5), 8.0, 8.0)
            # 左因子色点
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c.get("accent", "#1F6FD6")))
            painter.drawEllipse(QPointF(r.left() + 9.0, r.top() + 14.0), 2.6, 2.6)
            painter.setFont(theme.font(10, bold=True, ui=self._ui))
            painter.setPen(QColor(c.get("text", "#1D2633")))
            painter.drawText(QRectF(r.left() + 16.0, r.top() + 5.0, r.width() - 22.0, 18.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._elide(painter, self._leaf_title(cond), r.width() - 24.0))
            painter.setFont(theme.font(8, mono=True, ui=self._ui))
            painter.setPen(QColor(c.get("muted", "#7B8797")))
            painter.drawText(QRectF(r.left() + 10.0, r.top() + 24.0, r.width() - 18.0, 14.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._elide(painter, self._leaf_sub(cond), r.width() - 20.0))
            return
        # raw
        self._node_box(painter, r, QColor(c.get("panel_alt", "#F8FAFC")), QColor(c.get("border", "#C7D0DB")), 1.2, radius=6.0, dashed=True)
        painter.setFont(theme.font(10, bold=True, ui=self._ui))
        painter.setPen(QColor(c.get("text_secondary", "#465365")))
        painter.drawText(QRectF(r.left() + 10.0, r.top() + 6.0, r.width() - 20.0, 16.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "非标准条件（JSON）")
        try:
            preview = json.dumps(node.cond, ensure_ascii=False)
        except Exception:
            preview = str(node.cond)
        painter.setFont(theme.font(8, mono=True, ui=self._ui))
        painter.setPen(QColor(c.get("muted", "#7B8797")))
        painter.drawText(QRectF(r.left() + 10.0, r.top() + 23.0, r.width() - 18.0, 13.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._elide(painter, preview, r.width() - 20.0))

    def _node_box(self, painter: QPainter, r: QRectF, bg: QColor, border: QColor, width: float, *, radius: float = 6.0, dashed: bool = False) -> None:
        # 轻阴影
        shadow = QColor(20, 32, 48, 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shadow)
        painter.drawRoundedRect(r.translated(0.0, 2.0), radius, radius)
        painter.setBrush(bg)
        pen = QPen(border, width)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawRoundedRect(r, radius, radius)
