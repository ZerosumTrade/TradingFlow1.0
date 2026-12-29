"""策略工坊卡片、条件行与公式预览控件。

从 ``studio.py`` 拆分而来；仅依赖 ``studio_helpers``、共享 UI 服务与 Qt，
不导入 ``studio.py``。"""

from __future__ import annotations

import copy
import json
import math
from typing import Any, Dict, List, Optional, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .strategy_search import factor_search_space_map as _factor_search_space_map
from .studio_helpers import (
    OP_ITEMS,
    ElidedLabel,
    _factor_source,
    _factor_source_display,
    _fill_factor_combo,
    _format_library_time,
    _formula_one_line,
    _formula_text,
    _is_formula_factor,
    _params_summary,
    _repolish,
    _simple_parts,
)


class SchemeCard(QFrame):
    """左侧方案库一行：名称、当前/草稿徽标、ID·周期·因子数、最新收益（绿/红）。"""

    def __init__(
        self,
        summary: Dict[str, Any],
        *,
        is_active: bool = False,
        is_draft: bool = False,
        palette: Optional[Dict[str, Any]] = None,
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._c = palette or theme.palette(ui)
        self._ui = ui or {}
        self._sid = str(summary.get("id") or "")
        self._is_draft = bool(is_draft)
        self.setObjectName("schemeCard")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedHeight(64)
        self._build(summary, is_active=is_active)

    def _build(self, summary: Dict[str, Any], *, is_active: bool) -> None:
        c = self._c
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(1)

        top = QHBoxLayout()
        top.setSpacing(4)
        self.name_lbl = ElidedLabel(str(summary.get("name") or summary.get("id") or "未命名方案"), self)
        self.name_lbl.setFont(theme.font(13, bold=True, ui=self._ui))
        self.name_lbl.setStyleSheet(f"color: {c['text']};")
        top.addWidget(self.name_lbl, 1)
        self.active_badge = QLabel("当前", self)
        self.active_badge.setProperty("role", "badge-blue")
        self.active_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        self.active_badge.setToolTip("当前激活方案（策略引擎正在使用）")
        self.active_badge.setVisible(bool(is_active) and not self._is_draft)
        top.addWidget(self.active_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.draft_badge = QLabel("草稿", self)
        self.draft_badge.setProperty("role", "badge-warn")
        self.draft_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        self.draft_badge.setVisible(self._is_draft)
        top.addWidget(self.draft_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        metrics = summary.get("latest_metrics") if isinstance(summary.get("latest_metrics"), dict) else None
        ret = None
        if metrics is not None:
            try:
                value = float(metrics.get("total_return_pct"))
                ret = value if math.isfinite(value) else None
            except (TypeError, ValueError):
                ret = None
        self.return_lbl = QLabel(self)
        self.return_lbl.setFont(theme.font(11, bold=True, mono=True, ui=self._ui))
        self.return_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self._is_draft:
            self.return_lbl.setText("未保存")
            self.return_lbl.setStyleSheet(f"color: {c['muted']};")
        elif ret is None:
            self.return_lbl.setText("—")
            self.return_lbl.setStyleSheet(f"color: {c['muted']};")
        else:
            color = c["up"] if ret > 0 else (c["down"] if ret < 0 else c["text_secondary"])
            self.return_lbl.setText(f"{ret:+.2f}%")
            self.return_lbl.setStyleSheet(f"color: {color};")
            self.return_lbl.setToolTip("最新回测累计收益 %.2f%%" % ret)
        top.addWidget(self.return_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        self.meta_lbl = ElidedLabel("", self)
        self.meta_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        self.meta_lbl.setStyleSheet(f"color: {c['muted']};")
        bottom.addWidget(self.meta_lbl, 1)
        self.caption_lbl = QLabel("草稿 · 未保存" if self._is_draft else "最新收益", self)
        self.caption_lbl.setFont(theme.font(9, ui=self._ui))
        self.caption_lbl.setStyleSheet(f"color: {c['muted']};")
        bottom.addWidget(self.caption_lbl, 0)
        lay.addLayout(bottom)
        self._apply_meta(summary)

    def _apply_meta(self, summary: Dict[str, Any]) -> None:
        if self._is_draft:
            tf = str(summary.get("timeframe") or "—")
            count = int(summary.get("factor_count") or 0)
            text = f"新方案草稿 · {tf} · {count} 因子"
        else:
            sid = str(summary.get("id") or "—")
            tf = str(summary.get("timeframe") or "—")
            count = int(summary.get("factor_count") or 0)
            text = f"{sid} · {tf} · {count} 因子"
            if summary.get("enabled") is False:
                text += " · 已禁用"
        self.meta_lbl.setFullText(text)
        self.setToolTip(text)

    def set_name(self, name: str) -> None:
        self.name_lbl.setFullText(name or "未命名方案")

    def update_draft_summary(self, summary: Dict[str, Any]) -> None:
        if not self._is_draft:
            return
        self.name_lbl.setFullText(str(summary.get("name") or "未命名方案"))
        self._apply_meta(summary)

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        if bool(self.property("selected")) == selected:
            return
        self.setProperty("selected", selected)
        _repolish(self)


class FactorCard(QFrame):
    """因子定义卡片：序号、名称、输出 ID、kind 徽标、指标摘要、启用、编辑/删除。"""

    def __init__(
        self,
        index: int,
        factor: Dict[str, Any],
        meta: Optional[Dict[str, Any]],
        ref_count: int,
        palette: Dict[str, Any],
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._c = palette
        self._ui = ui or {}
        self.index = index
        self.factor = factor
        self.setObjectName("factorCard")
        enabled = factor.get("enabled", True) is not False
        self.setProperty("disabled", "true" if not enabled else "false")
        self._build(index, factor, meta, ref_count, enabled)

    def _build(
        self,
        index: int,
        factor: Dict[str, Any],
        meta: Optional[Dict[str, Any]],
        ref_count: int,
        enabled: bool,
    ) -> None:
        c = self._c
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 8, 7)
        lay.setSpacing(8)

        self.index_lbl = QLabel(f"{index + 1:02d}", self)
        self.index_lbl.setObjectName("factorIndex")
        self.index_lbl.setFixedSize(26, 26)
        self.index_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.index_lbl, 0, Qt.AlignmentFlag.AlignTop)

        content = QVBoxLayout()
        content.setSpacing(2)
        line1 = QHBoxLayout()
        line1.setSpacing(6)
        self.name_lbl = ElidedLabel(str(factor.get("name") or factor.get("id") or "未命名因子"), self)
        self.name_lbl.setFont(theme.font(12, bold=True, ui=self._ui))
        self.name_lbl.setStyleSheet(f"color: {c['text'] if enabled else c['muted']};")
        self.name_lbl.setToolTip(str(factor.get("name") or ""))
        line1.addWidget(self.name_lbl, 1)
        fid = str(factor.get("id") or "")
        self.id_lbl = ElidedLabel(fid or "—", self)
        self.id_lbl.setObjectName("monoPill")
        self.id_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        self.id_lbl.setMaximumWidth(160)
        self.id_lbl.setToolTip("输出变量 ID（信号条件用此 ID 引用因子）")
        line1.addWidget(self.id_lbl, 0)
        kind = str(factor.get("kind") or (meta or {}).get("kind") or "")
        formula_factor = _is_formula_factor(factor)
        if formula_factor:
            kind_text, kind_role = "自定义公式", "badge-blue"
        elif kind == "external":
            kind_text, kind_role = "外部", "badge-warn"
        elif kind == "builtin":
            kind_text, kind_role = "内置", "badge-blue"
        else:
            kind_text, kind_role = (kind or "未知"), "badge"
        self.kind_badge = QLabel(kind_text, self)
        self.kind_badge.setProperty("role", kind_role)
        self.kind_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        line1.addWidget(self.kind_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        search_count = len(_factor_search_space_map(factor))
        if search_count:
            search_badge = QLabel("寻优 %d 项" % search_count, self)
            search_badge.setObjectName("factorSearchSpaceBadge")
            search_badge.setProperty("role", "badge-green")
            search_badge.setFont(theme.font(9, bold=True, ui=self._ui))
            search_badge.setToolTip("该因子已配置 %d 个数值参数的寻优空间，可在策略实验室中执行参数寻优" % search_count)
            line1.addWidget(search_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.ai_badge: Optional[QLabel] = None
        if formula_factor:
            src = _factor_source(factor)
            if src == "ai":
                self.ai_badge = QLabel("AI 生成", self)
                self.ai_badge.setProperty("role", "badge-warn")
            elif src in ("local-demo", "demo"):
                self.ai_badge = QLabel("本地演示", self)
                self.ai_badge.setProperty("role", "badge-warn")
            if self.ai_badge is not None:
                self.ai_badge.setFont(theme.font(9, bold=True, ui=self._ui))
                self.ai_badge.setToolTip(
                    "由 AI 辅助生成的自定义公式因子（可在「编辑」中查看/修改公式；保存时由后端再次校验）"
                    if src == "ai"
                    else "本地演示生成（非真实 AI 模型）的公式因子；仅用于预览或手工起点"
                )
                line1.addWidget(self.ai_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.disabled_badge = QLabel("已禁用", self)
        self.disabled_badge.setProperty("role", "badge")
        self.disabled_badge.setFont(theme.font(9, ui=self._ui))
        self.disabled_badge.setVisible(not enabled)
        line1.addWidget(self.disabled_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        if ref_count > 0:
            self.ref_lbl = QLabel(f"条件引用 {ref_count} 处", self)
            self.ref_lbl.setFont(theme.font(10, ui=self._ui))
            self.ref_lbl.setStyleSheet(f"color: {c['muted']};")
            self.ref_lbl.setToolTip("信号逻辑中引用该因子的条件数（禁用或删除时请注意）")
            line1.addWidget(self.ref_lbl, 0)
        else:
            self.ref_lbl = None
        content.addLayout(line1)

        indicator_id = str(factor.get("indicator") or "")
        if formula_factor:
            ftxt = _formula_one_line(factor)
            indicator_text = "自定义公式 · " + (ftxt or "（缺少公式表达式）")
            fdesc = str(factor.get("description") or "").strip()
            tip = (ftxt or "") + (("\n" + fdesc) if fdesc else "")
            indicator_text = indicator_text if len(indicator_text) <= 300 else indicator_text[:297] + "…"
        elif meta is not None:
            ind_name = str(meta.get("name") or indicator_id)
            summary = _params_summary(meta, factor.get("params"))
            indicator_text = f"指标 {indicator_id} · {ind_name}    参数 {summary}"
            tip = str(meta.get("description") or "")
        else:
            indicator_text = f"未知指标 {indicator_id or '（空）'} — 请编辑因子并重新选择指标"
            tip = indicator_text
        self.indicator_lbl = ElidedLabel(indicator_text, self)
        self.indicator_lbl.setFont(theme.font(11, ui=self._ui))
        self.indicator_lbl.setStyleSheet(f"color: {c['text_secondary'] if enabled else c['muted']};")
        self.indicator_lbl.setToolTip(tip or indicator_text)
        content.addWidget(self.indicator_lbl)
        lay.addLayout(content, 1)

        self.enabled_cb = QCheckBox("启用", self)
        self.enabled_cb.setFont(theme.font(11, ui=self._ui))
        self.enabled_cb.setChecked(bool(enabled))
        self.enabled_cb.setToolTip("禁用后不参与指标计算；被信号引用的禁用因子会在保存时被后端校验拒绝")
        lay.addWidget(self.enabled_cb, 0, Qt.AlignmentFlag.AlignVCenter)

        self.edit_btn = QPushButton("编辑", self)
        self.edit_btn.setFixedHeight(27)
        self.edit_btn.setMinimumWidth(48)
        self.edit_btn.setAutoDefault(False)
        self.edit_btn.setToolTip("编辑因子名称、ID、指标与参数")
        lay.addWidget(self.edit_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.delete_btn = QPushButton("删除", self)
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.setFixedHeight(27)
        self.delete_btn.setMinimumWidth(48)
        self.delete_btn.setAutoDefault(False)
        self.delete_btn.setToolTip("删除因子（被条件引用时会确认并自动清理相关条件）")
        lay.addWidget(self.delete_btn, 0, Qt.AlignmentFlag.AlignVCenter)


class ConditionRow(QWidget):
    """单条叶子条件：左因子 + 操作符 + 数值/因子右值 + 删除。"""

    def __init__(
        self,
        index: int,
        leaf: Dict[str, Any],
        factors: Sequence[Dict[str, Any]],
        palette: Dict[str, Any],
        ui: Optional[Dict[str, Any]] = None,
        on_changed: Optional[Any] = None,
        on_deleted: Optional[Any] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._c = palette
        self._ui = ui or {}
        self._factors = list(factors)
        self._on_changed = on_changed
        self._on_deleted = on_deleted
        self._ready = False
        self.index = index
        self._leaf = leaf if isinstance(leaf, dict) else {}
        self._left_id = str(self._leaf.get("left") or "")
        raw_op = str(self._leaf.get("op") or ">")
        self._op = raw_op
        right = self._leaf.get("right")
        if isinstance(right, dict):
            self._kind = "factor"
            self._right_factor = str(right.get("factor") or "")
            self._value = 0.0
        else:
            self._kind = "value"
            self._right_factor = ""
            try:
                self._value = float(right)
            except (TypeError, ValueError):
                self._value = 0.0
            if not math.isfinite(self._value):
                self._value = 0.0
        self._build()

    def _build(self) -> None:
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        self.index_lbl = QLabel(str(self.index + 1), self)
        self.index_lbl.setFixedWidth(16)
        self.index_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.index_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        self.index_lbl.setStyleSheet(f"color: {self._c['muted']};")
        lay.addWidget(self.index_lbl)

        self.left_combo = QComboBox(self)
        self.left_combo.setMinimumWidth(120)
        self.left_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.left_combo.setToolTip("左因子（条件左侧的指标输出）")
        _fill_factor_combo(self.left_combo, self._factors, self._left_id)
        lay.addWidget(self.left_combo, 1)

        self.op_combo = QComboBox(self)
        self.op_combo.setFixedWidth(110)
        self.op_combo.setToolTip("比较操作符 / 交叉操作符")
        for code, label in OP_ITEMS:
            self.op_combo.addItem(f"{label}  {code}", code)
        op_idx = self.op_combo.findData(self._op)
        if op_idx < 0 and self._op:
            self.op_combo.addItem(f"未知操作符 · {self._op}", self._op)
            op_idx = self.op_combo.count() - 1
        if op_idx >= 0:
            self.op_combo.setCurrentIndex(op_idx)
        lay.addWidget(self.op_combo)

        self.kind_combo = QComboBox(self)
        self.kind_combo.setFixedWidth(60)
        self.kind_combo.setToolTip("右值类型：数值阈值或另一因子")
        self.kind_combo.addItem("数值", "value")
        self.kind_combo.addItem("因子", "factor")
        self.kind_combo.setCurrentIndex(0 if self._kind == "value" else 1)
        lay.addWidget(self.kind_combo)

        self.right_stack = QStackedWidget(self)
        self.right_stack.setMinimumWidth(120)
        self.right_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.right_stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self.value_spin = QDoubleSpinBox(self)
        self.value_spin.setDecimals(4)
        self.value_spin.setRange(-1_000_000_000_000.0, 1_000_000_000_000.0)
        self.value_spin.setSingleStep(0.1)
        self.value_spin.setKeyboardTracking(False)
        self.value_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.value_spin.setToolTip("数值阈值（支持大额价格量级；保留 4 位小数）")
        try:
            self.value_spin.setValue(self._value)
        except Exception:
            self.value_spin.setValue(0.0)
        self.right_stack.addWidget(self.value_spin)
        self.factor_combo = QComboBox(self)
        self.factor_combo.setToolTip("右因子（与左因子比较 / 交叉）")
        _fill_factor_combo(self.factor_combo, self._factors, self._right_factor)
        self.right_stack.addWidget(self.factor_combo)
        self.right_stack.setCurrentIndex(0 if self._kind == "value" else 1)
        lay.addWidget(self.right_stack, 1)

        self.del_btn = QPushButton("删除", self)
        self.del_btn.setProperty("variant", "danger")
        self.del_btn.setFixedSize(40, 27)
        self.del_btn.setAutoDefault(False)
        self.del_btn.setToolTip("删除该条件")
        lay.addWidget(self.del_btn)

        # 连接放在初始化之后，避免构建时误触发 draft 写入
        self.left_combo.currentIndexChanged.connect(self._on_left_changed)
        self.op_combo.currentIndexChanged.connect(self._on_op_changed)
        self.kind_combo.currentIndexChanged.connect(self._on_kind_changed)
        self.value_spin.valueChanged.connect(self._on_value_changed)
        self.factor_combo.currentIndexChanged.connect(self._on_right_factor_changed)
        self.del_btn.clicked.connect(self._on_delete_clicked)
        self._ready = True

    # ---- 事件
    def _emit_changed(self) -> None:
        if self._ready and callable(self._on_changed):
            self._on_changed()

    def _on_left_changed(self, _index: int) -> None:
        if not self._ready:
            return
        self._left_id = str(self.left_combo.currentData() or "")
        self._emit_changed()

    def _on_op_changed(self, _index: int) -> None:
        if not self._ready:
            return
        self._op = str(self.op_combo.currentData() or ">")
        self._emit_changed()

    def _on_kind_changed(self, _index: int) -> None:
        if not self._ready:
            return
        kind = str(self.kind_combo.currentData() or "value")
        if kind == self._kind:
            return
        self._kind = kind
        self.right_stack.setCurrentIndex(0 if kind == "value" else 1)
        if kind == "factor":
            candidate = str(self.factor_combo.currentData() or "")
            if not candidate:
                candidate = str(self.left_combo.currentData() or "")
            if candidate:
                self.factor_combo.blockSignals(True)
                idx = self.factor_combo.findData(candidate)
                if idx < 0 and self._factors:
                    idx = 0
                if idx >= 0:
                    self.factor_combo.setCurrentIndex(idx)
                self.factor_combo.blockSignals(False)
                self._right_factor = str(self.factor_combo.currentData() or "")
        self._emit_changed()

    def _on_value_changed(self, value: float) -> None:
        if not self._ready:
            return
        try:
            self._value = float(value)
        except (TypeError, ValueError):
            return
        if self._kind == "value":
            self._emit_changed()

    def _on_right_factor_changed(self, _index: int) -> None:
        if not self._ready:
            return
        self._right_factor = str(self.factor_combo.currentData() or "")
        if self._kind == "factor":
            self._emit_changed()

    def _on_delete_clicked(self) -> None:
        if callable(self._on_deleted):
            self._on_deleted()

    # ---- 读取
    def to_leaf(self) -> Dict[str, Any]:
        if self._kind == "factor":
            right: Any = {"factor": self._right_factor}
        else:
            value = float(self._value)
            if math.isfinite(value) and value.is_integer():
                right = int(value)
            else:
                right = round(value, 4) if math.isfinite(value) else 0.0
        return {"left": self._left_id, "op": self._op, "right": right}


class SignalGroupCard(QFrame):
    """一组信号（long_entry / short_entry / long_exit / short_exit）。"""

    def __init__(
        self,
        key: str,
        title: str,
        desc: str,
        side: str,
        condition: Any,
        factors: Sequence[Dict[str, Any]],
        palette: Dict[str, Any],
        ui: Optional[Dict[str, Any]] = None,
        *,
        on_mode_changed: Optional[Any] = None,
        on_row_changed: Optional[Any] = None,
        on_row_deleted: Optional[Any] = None,
        on_add: Optional[Any] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._c = palette
        self._ui = ui or {}
        self.key = key
        self.title = title
        self._factors = list(factors)
        self._on_mode_changed = on_mode_changed
        self._on_row_changed = on_row_changed
        self._on_row_deleted = on_row_deleted
        self._on_add = on_add
        self._ready = False
        self.rows: List[ConditionRow] = []
        self.mode_combo: Optional[QComboBox] = None
        self.add_btn: Optional[QPushButton] = None
        self.preview: Optional[QPlainTextEdit] = None
        mode, leaves = (None, None)
        if condition is not None:
            mode, leaves = _simple_parts(condition)
        self.advanced = condition is not None and mode is None
        self.condition = condition
        self.setObjectName("signalCard")
        self._build(key, title, desc, side, condition, mode, leaves)

    def _build(
        self,
        key: str,
        title: str,
        desc: str,
        side: str,
        condition: Any,
        mode: Optional[str],
        leaves: Optional[List[Any]],
    ) -> None:
        c = self._c
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(6)
        side_lbl = QLabel("多" if side == "long" else "空", self)
        side_lbl.setProperty("role", "badge-green" if side == "long" else "badge-red")
        side_lbl.setFont(theme.font(9, bold=True, ui=self._ui))
        side_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side_lbl.setFixedWidth(24)
        head.addWidget(side_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        title_lbl = QLabel(title, self)
        title_lbl.setFont(theme.font(13, bold=True, ui=self._ui))
        title_lbl.setStyleSheet(f"color: {c['text']};")
        head.addWidget(title_lbl)
        key_lbl = ElidedLabel(key, self)
        key_lbl.setObjectName("monoPill")
        key_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        key_lbl.setMaximumWidth(110)
        key_lbl.setToolTip("signals 中的键名（JSON 源码）")
        head.addWidget(key_lbl)
        desc_lbl = ElidedLabel(desc, self)
        desc_lbl.setFont(theme.font(10, ui=self._ui))
        desc_lbl.setStyleSheet(f"color: {c['muted']};")
        head.addWidget(desc_lbl, 1)

        if self.advanced:
            adv_badge = QLabel("高级嵌套", self)
            adv_badge.setProperty("role", "badge-warn")
            adv_badge.setFont(theme.font(9, bold=True, ui=self._ui))
            head.addWidget(adv_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            mode_lbl = QLabel("组合方式", self)
            mode_lbl.setFont(theme.font(10, ui=self._ui))
            mode_lbl.setStyleSheet(f"color: {c['muted']};")
            head.addWidget(mode_lbl)
            self.mode_combo = QComboBox(self)
            self.mode_combo.setFixedWidth(120)
            self.mode_combo.setToolTip("all：全部条件同时满足；any：任一条件满足")
            self.mode_combo.addItem("all · 全部满足", "all")
            self.mode_combo.addItem("any · 任一满足", "any")
            chosen = mode if mode in ("all", "any") else "all"
            self.mode_combo.setCurrentIndex(0 if chosen == "all" else 1)
            self.mode_combo.currentIndexChanged.connect(self._on_mode_combo)
            head.addWidget(self.mode_combo)
        lay.addLayout(head)

        if self.advanced:
            body = QFrame(self)
            body.setObjectName("advancedBox")
            bl = QVBoxLayout(body)
            bl.setContentsMargins(9, 6, 9, 7)
            bl.setSpacing(5)
            notice = QLabel(
                "高级嵌套逻辑，请到 JSON 源码编辑 — 当前视觉编辑器不会改写该组条件；保存时原样保留。",
                body,
            )
            notice.setObjectName("advancedNotice")
            notice.setFont(theme.font(11, bold=True, ui=self._ui))
            notice.setWordWrap(True)
            bl.addWidget(notice)
            preview = QPlainTextEdit(body)
            preview.setObjectName("advancedPreview")
            preview.setReadOnly(True)
            preview.setFont(theme.font(10, mono=True, ui=self._ui))
            preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            try:
                text = json.dumps(condition, ensure_ascii=False, indent=2, default=str)
            except Exception:
                text = str(condition)
            preview.setPlainText(text)
            lines = text.count("\n") + 1
            preview.setFixedHeight(min(144, max(52, 16 * lines + 16)))
            preview.setToolTip("只读预览；请在「JSON 源码」标签页编辑后点击「从源码应用到草稿」")
            bl.addWidget(preview)
            self.preview = preview
            lay.addWidget(body)
            return

        rows_host = QWidget(self)
        self._rows_layout = QVBoxLayout(rows_host)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(4)
        self.rows = []
        leaf_list = leaves if isinstance(leaves, list) else []
        if not leaf_list:
            hint = QLabel(
                "尚未设置条件 — 点击「添加条件」添加第一条。"
                if condition is None
                else "当前条件为空（保存会被校验拒绝），请添加条件或在 JSON 源码中移除该组。",
                rows_host,
            )
            hint.setFont(theme.font(10, ui=self._ui))
            hint.setStyleSheet(f"color: {c['muted']};")
            hint.setContentsMargins(22, 2, 0, 2)
            self._rows_layout.addWidget(hint)
        for idx, leaf in enumerate(leaf_list):
            row = ConditionRow(
                idx,
                leaf if isinstance(leaf, dict) else {},
                self._factors,
                c,
                self._ui,
                on_changed=(lambda: self._notify_row_changed()),
                on_deleted=(lambda i=idx: self._notify_row_deleted(i)),
                parent=rows_host,
            )
            self.rows.append(row)
            self._rows_layout.addWidget(row)
        lay.addWidget(rows_host)

        foot = QHBoxLayout()
        foot.setSpacing(6)
        foot.addSpacing(22)
        self.add_btn = QPushButton("＋ 添加条件", self)
        self.add_btn.setProperty("variant", "tool")
        self.add_btn.setFont(theme.font(11, ui=self._ui))
        self.add_btn.setAutoDefault(False)
        self.add_btn.setToolTip("在 DRAFT 中为该组信号追加一条条件（保存时由后端校验）")
        self.add_btn.clicked.connect(self._on_add_clicked)
        foot.addWidget(self.add_btn)
        foot.addStretch(1)
        tip_text = (
            "至少配置一个入场信号（多头入场或空头入场）"
            if key in ("long_entry", "short_entry")
            else "该组为空时不触发对应离场信号"
        )
        tip = QLabel(tip_text, self)
        tip.setFont(theme.font(9, ui=self._ui))
        tip.setStyleSheet(f"color: {c['muted']};")
        foot.addWidget(tip)
        lay.addLayout(foot)
        self._ready = True

    # ---- 事件
    def _on_mode_combo(self, _index: int) -> None:
        if not self._ready:
            return
        if callable(self._on_mode_changed):
            self._on_mode_changed()

    def _on_add_clicked(self) -> None:
        if callable(self._on_add):
            self._on_add()

    def _notify_row_changed(self) -> None:
        if callable(self._on_row_changed):
            self._on_row_changed()

    def _notify_row_deleted(self, index: int) -> None:
        if callable(self._on_row_deleted):
            self._on_row_deleted(index)

    def current_mode(self) -> str:
        if self.mode_combo is not None:
            return str(self.mode_combo.currentData() or "all")
        return "all"


class FactorLibraryCard(QFrame):
    """本地因子库条目卡片：徽标/摘要/描述/来源/时间 + 添加到当前方案/编辑/删除。"""

    def __init__(
        self,
        entry: Dict[str, Any],
        *,
        palette: Optional[Dict[str, Any]] = None,
        ui: Optional[Dict[str, Any]] = None,
        in_scheme_same: bool = False,
        conflict_new_id: str = "",
        on_add: Optional[Any] = None,
        on_edit: Optional[Any] = None,
        on_delete: Optional[Any] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._c = palette or theme.palette(ui or {})
        self._ui = ui or {}
        self.entry: Dict[str, Any] = copy.deepcopy(entry) if isinstance(entry, dict) else {}
        self.factor_id = str(self.entry.get("id") or "")
        self.in_scheme_same = bool(in_scheme_same)
        self.conflict_new_id = str(conflict_new_id or "")
        self.setObjectName("factorLibraryCard")
        self.setProperty("in_scheme", "true" if self.in_scheme_same else "false")
        self._build(on_add=on_add, on_edit=on_edit, on_delete=on_delete)

    def _build(self, *, on_add: Any, on_edit: Any, on_delete: Any) -> None:
        c = self._c
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 8, 7)
        lay.setSpacing(8)
        content = QVBoxLayout()
        content.setSpacing(2)

        line1 = QHBoxLayout()
        line1.setSpacing(5)
        name = str(self.entry.get("name") or self.factor_id or "未命名因子")
        self.name_lbl = ElidedLabel(name, self)
        self.name_lbl.setFont(theme.font(12, bold=True, ui=self._ui))
        self.name_lbl.setStyleSheet(f"color: {c['text']};")
        self.name_lbl.setToolTip(name)
        self.name_lbl.setMinimumWidth(80)
        line1.addWidget(self.name_lbl, 1)
        self.id_lbl = ElidedLabel(self.factor_id or "—", self)
        self.id_lbl.setObjectName("monoPill")
        self.id_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        self.id_lbl.setMaximumWidth(140)
        self.id_lbl.setToolTip("因子 ID（加入方案后作为信号条件引用 id）")
        line1.addWidget(self.id_lbl, 0)
        formula_factor = _is_formula_factor(self.entry)
        kind = str(self.entry.get("kind") or "")
        if formula_factor:
            kind_text, kind_role = "自定义公式", "badge-blue"
        elif kind == "external":
            kind_text, kind_role = "外部", "badge-warn"
        elif kind == "builtin":
            kind_text, kind_role = "内置", "badge-blue"
        else:
            kind_text, kind_role = (kind or "未知"), "badge"
        self.kind_badge = QLabel(kind_text, self)
        self.kind_badge.setProperty("role", kind_role)
        self.kind_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        line1.addWidget(self.kind_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        src = _factor_source(self.entry)
        self.ai_badge: Optional[QLabel] = None
        if src == "ai":
            self.ai_badge = QLabel("AI 生成", self)
            self.ai_badge.setProperty("role", "badge-warn")
        elif src in ("local-demo", "demo"):
            self.ai_badge = QLabel("本地演示", self)
            self.ai_badge.setProperty("role", "badge-warn")
        elif src == "user":
            self.ai_badge = QLabel("用户自定义", self)
            self.ai_badge.setProperty("role", "badge")
        if self.ai_badge is not None:
            self.ai_badge.setFont(theme.font(9, bold=True, ui=self._ui))
            line1.addWidget(self.ai_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.added_badge = QLabel("已在当前方案", self)
        self.added_badge.setProperty("role", "badge-blue")
        self.added_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        self.added_badge.setVisible(self.in_scheme_same)
        line1.addWidget(self.added_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.conflict_badge = QLabel("", self)
        self.conflict_badge.setProperty("role", "badge-warn")
        self.conflict_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        if self.conflict_new_id:
            self.conflict_badge.setText("ID 冲突 → 另存为 %s" % self.conflict_new_id)
            self.conflict_badge.setToolTip("当前方案已有同 id 但内容不同的因子；添加时将使用唯一新 id")
            self.conflict_badge.show()
        else:
            self.conflict_badge.hide()
        line1.addWidget(self.conflict_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        content.addLayout(line1)

        if formula_factor:
            summary = "自定义公式 · " + (_formula_one_line(self.entry) or "（缺少公式）")
            tip = _formula_text(self.entry)
        else:
            indicator = str(self.entry.get("indicator") or "—")
            params = self.entry.get("params") if isinstance(self.entry.get("params"), dict) else {}
            summary = "指标 %s · 参数 %s" % (indicator, _params_summary(None, params))
            tip = summary
        self.summary_lbl = ElidedLabel(summary, self)
        self.summary_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        self.summary_lbl.setStyleSheet(f"color: {c['text_secondary']};")
        self.summary_lbl.setToolTip(tip)
        self.summary_lbl.setMinimumWidth(120)
        content.addWidget(self.summary_lbl)

        desc = str(self.entry.get("description") or "").strip()
        self.desc_lbl = ElidedLabel(desc, self)
        self.desc_lbl.setFont(theme.font(10, ui=self._ui))
        self.desc_lbl.setStyleSheet(f"color: {c['text_secondary']};")
        self.desc_lbl.setToolTip(desc)
        self.desc_lbl.setVisible(bool(desc))
        content.addWidget(self.desc_lbl)

        updated = _format_library_time(self.entry.get("updated_at_ms"))
        meta = "来源：%s  ·  更新于 %s" % (_factor_source_display(self.entry), updated)
        tags = self.entry.get("tags")
        if isinstance(tags, list) and tags:
            meta += "  ·  标签：" + ", ".join(str(t) for t in tags[:4])
        self.meta_lbl = ElidedLabel(meta, self)
        self.meta_lbl.setFont(theme.font(9, ui=self._ui))
        self.meta_lbl.setStyleSheet(f"color: {c['muted']};")
        content.addWidget(self.meta_lbl)
        lay.addLayout(content, 1)

        btns = QHBoxLayout()
        btns.setSpacing(4)
        self.add_btn = QPushButton("已在当前方案" if self.in_scheme_same else "添加到当前方案", self)
        self.add_btn.setObjectName("libraryAddBtn")
        self.add_btn.setProperty("variant", "primary" if not self.in_scheme_same else "tool")
        self.add_btn.setAutoDefault(False)
        self.add_btn.setFixedHeight(28)
        self.add_btn.setMinimumWidth(98)
        self.add_btn.setFont(theme.font(10, ui=self._ui))
        self.add_btn.setEnabled(not self.in_scheme_same)
        self.add_btn.setToolTip(
            "该因子已在当前方案中且内容相同" if self.in_scheme_same
            else ("当前方案已有同 id 但内容不同，将使用新 id %s 加入" % self.conflict_new_id if self.conflict_new_id else "克隆该因子定义并加入当前方案（enabled=True；不自动保存方案）")
        )
        if on_add is not None:
            self.add_btn.clicked.connect(lambda _checked=False, e=copy.deepcopy(self.entry): on_add(e))
        btns.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.edit_btn = QPushButton("编辑", self)
        self.edit_btn.setObjectName("libraryEditBtn")
        self.edit_btn.setAutoDefault(False)
        self.edit_btn.setFixedHeight(28)
        self.edit_btn.setFixedWidth(44)
        self.edit_btn.setToolTip("编辑因子库条目（FactorEditDialog → 保存到因子库；不改当前方案）")
        if on_edit is not None:
            self.edit_btn.clicked.connect(lambda _checked=False, e=copy.deepcopy(self.entry): on_edit(e))
        btns.addWidget(self.edit_btn, 0, Qt.AlignmentFlag.AlignTop)
        self.delete_btn = QPushButton("删除", self)
        self.delete_btn.setObjectName("libraryDeleteBtn")
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.setAutoDefault(False)
        self.delete_btn.setFixedHeight(28)
        self.delete_btn.setFixedWidth(44)
        self.delete_btn.setToolTip("从本地因子库删除该条目（需确认；不影响当前方案中已加入的因子）")
        if on_delete is not None:
            self.delete_btn.clicked.connect(lambda _checked=False, e=copy.deepcopy(self.entry): on_delete(e))
        btns.addWidget(self.delete_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(btns, 0)


class FormulaSparkline(QWidget):
    """公式预览迷你折线（自绘；None 断线；无数据时显示占位说明）。"""

    def __init__(self, parent: Optional[QWidget] = None, *, palette: Optional[Dict[str, Any]] = None, ui: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._c = palette or theme.palette(self._ui)
        self._values: List[Optional[float]] = []
        self.setObjectName("formulaSparkline")
        self.setMinimumWidth(200)
        self.setFixedHeight(86)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip("公式预览迷你折线（最近 ≤80 个点；None/无效点断开）")

    @property
    def values(self) -> List[Optional[float]]:
        return list(self._values)

    def set_values(self, values: Sequence[Any]) -> None:
        out: List[Optional[float]] = []
        for item in values or []:
            try:
                number = float(item)
                out.append(number if math.isfinite(number) else None)
            except (TypeError, ValueError):
                out.append(None)
        self._values = out
        self.update()

    def clear_values(self) -> None:
        self._values = []
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        c = self._c
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(QPen(QColor(c.get("border_light", "#E1E6EC")), 1.0))
            painter.setBrush(QColor(c.get("panel_alt", "#F8FAFC")))
            painter.drawRoundedRect(r, 4.0, 4.0)
            vals = self._values
            nums = [v for v in vals if isinstance(v, (int, float))]
            if not nums:
                painter.setPen(QColor(c.get("muted", "#7B8797")))
                painter.setFont(theme.font(10, ui=self._ui))
                painter.drawText(r, int(Qt.AlignmentFlag.AlignCenter), "暂无预览（点击「预览」生成迷你折线）")
                return
            inner = r.adjusted(10.0, 10.0, -10.0, -10.0)
            lo, hi = min(nums), max(nums)
            span = hi - lo
            if span <= 1e-12:
                span = abs(hi) * 0.1 or 1.0
                lo -= span * 0.5
                hi += span * 0.5
            # 横向参考网格
            grid = QPen(QColor(c.get("border_light", "#E1E6EC")), 1.0)
            grid.setStyle(Qt.PenStyle.DotLine)
            painter.setPen(grid)
            for k in (0.25, 0.5, 0.75):
                gy = inner.top() + inner.height() * k
                painter.drawLine(QPointF(inner.left(), gy), QPointF(inner.right(), gy))
            n = len(vals)
            if n > 1:
                step = inner.width() / float(n - 1)
            else:
                step = 0.0

            def _pt(i: int, v: float) -> QPointF:
                x = inner.left() + step * i
                y = inner.bottom() - (v - lo) / span * inner.height()
                return QPointF(x, y)

            pen = QPen(QColor(c.get("accent", "#1F6FD6")), 1.9)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            started = False
            last_pt: Optional[QPointF] = None
            for i, v in enumerate(vals):
                if not isinstance(v, (int, float)):
                    started = False
                    last_pt = None
                    continue
                pt = _pt(i, float(v))
                if not started:
                    path.moveTo(pt)
                    started = True
                else:
                    path.lineTo(pt)
                last_pt = pt
            painter.drawPath(path)
            if last_pt is not None:
                painter.setPen(QPen(QColor("#FFFFFF"), 1.4))
                painter.setBrush(QColor(c.get("accent", "#1F6FD6")))
                painter.drawEllipse(last_pt, 3.4, 3.4)
        finally:
            painter.end()


class FactorFormulaLibraryCard(QFrame):
    """因子公式库条目卡片：名称/分类/来源/公式摘要/时间 + 载入/加入当前方案/复制/删除。"""

    def __init__(
        self,
        entry: Dict[str, Any],
        *,
        palette: Optional[Dict[str, Any]] = None,
        ui: Optional[Dict[str, Any]] = None,
        on_load: Optional[Any] = None,
        on_add: Optional[Any] = None,
        on_delete: Optional[Any] = None,
        on_copy: Optional[Any] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._c = palette or theme.palette(ui or {})
        self._ui = ui or {}
        self.entry: Dict[str, Any] = copy.deepcopy(entry) if isinstance(entry, dict) else {}
        self.formula_id = str(self.entry.get("id") or "")
        self.setObjectName("factorFormulaCard")
        self._build(on_load=on_load, on_add=on_add, on_delete=on_delete, on_copy=on_copy)

    def _build(self, *, on_load: Any, on_add: Any, on_delete: Any, on_copy: Any) -> None:
        c = self._c
        v = QVBoxLayout(self)
        v.setContentsMargins(9, 6, 8, 6)
        v.setSpacing(2)
        line1 = QHBoxLayout()
        line1.setSpacing(5)
        name = str(self.entry.get("name") or self.formula_id or "未命名公式")
        self.name_lbl = ElidedLabel(name, self)
        self.name_lbl.setFont(theme.font(11, bold=True, ui=self._ui))
        self.name_lbl.setStyleSheet(f"color: {c['text']};")
        self.name_lbl.setToolTip(name)
        self.name_lbl.setMinimumWidth(0)
        line1.addWidget(self.name_lbl, 1)
        category = str(self.entry.get("category") or "").strip()
        self.category_badge = QLabel(category or "未分类", self)
        self.category_badge.setProperty("role", "badge" if not category else "badge-blue")
        self.category_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        self.category_badge.setStyleSheet(
            "background: %s; color: %s; border-radius: 3px; padding: 1px 5px;"
            % (self._c.get("accent_soft", "#E4EFFF") if category else self._c.get("panel_alt", "#F8FAFC"), self._c.get("accent", "#1F6FD6") if category else self._c.get("muted", "#7B8797"))
        )
        line1.addWidget(self.category_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        src = str(self.entry.get("source") or "").strip().lower()
        src_text = {"ai": "AI 生成", "local-demo": "本地演示", "user": "用户", "manual": "用户", "builtin": "预置", "system": "系统"}.get(src, src or "用户")
        self.source_badge = QLabel(src_text, self)
        self.source_badge.setProperty("role", "badge-warn" if src == "ai" else "badge")
        self.source_badge.setFont(theme.font(9, ui=self._ui))
        self.source_badge.setStyleSheet(
            "background: %s; color: %s; border-radius: 3px; padding: 1px 5px;"
            % (self._c.get("up_soft", "#E8F6EF") if src == "ai" else self._c.get("panel_alt", "#F8FAFC"), self._c.get("up", "#199C61") if src == "ai" else self._c.get("muted", "#7B8797"))
        )
        line1.addWidget(self.source_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        updated = _format_library_time(self.entry.get("updated_at_ms"))
        self.meta_lbl = ElidedLabel("更新于 " + updated, self)
        self.meta_lbl.setMaximumWidth(90)
        self.meta_lbl.setFont(theme.font(9, ui=self._ui))
        self.meta_lbl.setStyleSheet(f"color: {c['muted']};")
        line1.addWidget(self.meta_lbl, 0)
        v.addLayout(line1)
        formula = " ".join(str(self.entry.get("formula") or "").split())
        self.formula_lbl = ElidedLabel(formula or "（空公式）", self)
        self.formula_lbl.setFont(theme.font(9, mono=True, ui=self._ui))
        self.formula_lbl.setStyleSheet(f"color: {c['text_secondary']};")
        self.formula_lbl.setToolTip(formula)
        self.formula_lbl.setMinimumWidth(120)
        v.addWidget(self.formula_lbl)
        desc = str(self.entry.get("description") or "").strip()
        self.desc_lbl = ElidedLabel(desc, self)
        self.desc_lbl.setFont(theme.font(9, ui=self._ui))
        self.desc_lbl.setStyleSheet(f"color: {c['muted']};")
        self.desc_lbl.setToolTip(desc)
        self.desc_lbl.setVisible(bool(desc))
        v.addWidget(self.desc_lbl)
        row = QGridLayout()
        row.setHorizontalSpacing(4)
        row.setVerticalSpacing(4)
        self.load_btn = QPushButton("载入", self)
        self.load_btn.setObjectName("formulaLibLoadBtn")
        self.load_btn.setFixedHeight(25)
        self.load_btn.setAutoDefault(False)
        self.load_btn.setToolTip("载入到左侧公式编辑区（含名称/分类/说明；可修改后校验/保存）")
        if on_load is not None:
            self.load_btn.clicked.connect(lambda _c=False, e=copy.deepcopy(self.entry): on_load(e))
        row.addWidget(self.load_btn, 0, 0)
        self.add_btn = QPushButton("加入当前方案", self)
        self.add_btn.setObjectName("formulaLibAddBtn")
        self.add_btn.setProperty("variant", "primary")
        self.add_btn.setFixedHeight(25)
        self.add_btn.setAutoDefault(False)
        self.add_btn.setToolTip("作为 formula 因子加入当前方案并保存方案（自动生成唯一 id/name；不改公式库）")
        if on_add is not None:
            self.add_btn.clicked.connect(lambda _c=False, e=copy.deepcopy(self.entry): on_add(e))
        row.addWidget(self.add_btn, 0, 1)
        self.copy_btn = QPushButton("复制", self)
        self.copy_btn.setObjectName("formulaLibCopyBtn")
        self.copy_btn.setFixedHeight(25)
        self.copy_btn.setAutoDefault(False)
        self.copy_btn.setToolTip("复制公式文本到剪贴板")
        if on_copy is not None:
            self.copy_btn.clicked.connect(lambda _c=False, e=copy.deepcopy(self.entry): on_copy(e))
        row.addWidget(self.copy_btn, 1, 0)
        self.delete_btn = QPushButton("删除", self)
        self.delete_btn.setObjectName("formulaLibDeleteBtn")
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.setFixedHeight(25)
        self.delete_btn.setAutoDefault(False)
        self.delete_btn.setToolTip("从因子公式库删除（需确认；不影响当前方案中已加入的因子）")
        if on_delete is not None:
            self.delete_btn.clicked.connect(lambda _c=False, e=copy.deepcopy(self.entry): on_delete(e))
        row.addWidget(self.delete_btn, 1, 1)
        row.setColumnStretch(0, 1)
        row.setColumnStretch(1, 1)
        v.addLayout(row)
