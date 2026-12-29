"""MarketChart 绘图 / 品种叠加 mixin（自 ``chart.py`` 拆出）。

包含绘图工具栏构建与状态同步、样式/文本/模板/叠加对话框、绘图与叠加渲染、
命中测试以及绘图鼠标手势状态机。本模块不导入 ``chart.py``，避免循环依赖；
所需 Qt、主题、绘图模型、模板与纯函数依赖均在此直接导入。``MarketChart``
继承本 mixin，所有 ``self.*`` 属性名、signal 连接、objectName、文案与布局
数值保持不变；鼠标 / 键盘事件入口仍留在 ``chart.py`` 的 ``MarketChart`` 中。
"""
from __future__ import annotations

import bisect
import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..timeframes import TF_MS
from . import theme
from .chart_drawings import (
    FIB_LEVELS,
    Drawing,
    DrawingPoint,
    DrawingStyle,
    SymbolOverlay,
    create_drawing,
    drawing_handle_hits,
    drawing_hit_test,
    series_values,
)
from .chart_math import _clamp, _decimals_for_step, _fmt_num
from .drawing_templates import builtin_templates


class ChartDrawingMixin:
    """绘图工具栏、样式 / 模板 / 叠加对话框、绘图渲染与手势状态机。"""

    # ------------------------------------------------------------------ 叠加请求回调
    def _on_overlay_ok(self, overlay_id: str, seq: int, payload: Any) -> None:
        if self._stopped:
            return
        state = self._overlay_data.get(overlay_id)
        if state is None or int(state.get("seq", -1)) != int(seq):
            return
        state["busy"] = False
        try:
            bars = self._normalize_klines(payload)
            sig = tuple((bar["time"], bar["close"]) for bar in bars)
            if state.get("sig") == sig and state.get("bars"):
                state["error"] = ""
                return
            state["bars"] = bars
            state["times"] = [int(bar["time"]) for bar in bars]
            state["sig"] = sig
            state["normalized"] = series_values(bars, "normalized")
            state["independent"] = series_values(bars, "independent")
            state["normalized_times"] = [point.time for point in state["normalized"]]
            state["independent_times"] = [point.time for point in state["independent"]]
            state["error"] = ""
            self._overlay_revision += 1
            self.update()
        except Exception:
            state["error"] = "叠加行情解析失败"
            self._overlay_revision += 1
            self.update()

    def _on_overlay_err(self, overlay_id: str, seq: int, msg: Any, info: Any = None) -> None:
        if self._stopped:
            return
        state = self._overlay_data.get(overlay_id)
        if state is None or int(state.get("seq", -1)) != int(seq):
            return
        state["busy"] = False
        state["error"] = str(msg or "叠加行情加载失败")
        self._overlay_revision += 1
        self.update()

    def _on_overlay_done(self, overlay_id: str, seq: int) -> None:
        state = self._overlay_data.get(overlay_id)
        if state is not None and int(state.get("seq", -1)) == int(seq):
            state["busy"] = False

    def _on_overlay_tick(self) -> None:
        if self._stopped or self._depth_mode or self._mode != "live" or self._replay_active:
            return
        if self._dragging or self._replay_scrub_dragging or self._drawing_gesture is not None:
            return
        for overlay in self._overlay_specs:
            if overlay.enabled:
                self._request_overlay(overlay.id)

    def _sync_overlay_requests(self) -> None:
        for overlay in self._overlay_specs:
            state = self._overlay_data.get(overlay.id) or {}
            if overlay.enabled and not state.get("bars") and not state.get("busy"):
                self._request_overlay(overlay.id)

    # ------------------------------------------------------------------ 绘图工具栏 / 编辑器
    def _build_drawing_toolbar(self) -> None:
        frame = QFrame(self)
        frame.setObjectName("chartDrawingToolbar")
        frame.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        specs = [
            ("select", "↖", "选择 / 移动 / 缩放"),
            ("trend", "╱", "趋势线"),
            ("horizontal", "─", "水平线"),
            ("rectangle", "▭", "矩形"),
            ("ellipse", "◯", "椭圆"),
            ("fib", "Fib", "斐波那契回撤"),
            ("text", "T", "文本框"),
            ("eraser", "⌫", "橡皮擦 / 删除"),
        ]
        for tool, label, tip in specs:
            button = QToolButton(frame)
            button.setText(label)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.setCheckable(tool != "eraser")
            button.setAutoRaise(True)
            button.setFixedSize(26, 25)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, key=tool: self._on_drawing_tool_clicked(key))
            layout.addWidget(button)
            self._drawing_tool_buttons[tool] = button
        delete_button = QToolButton(frame)
        self._drawing_delete_button = delete_button
        delete_button.setText("⌦")
        delete_button.setToolTip("删除选中图形（Delete）")
        delete_button.setAccessibleName("删除选中图形")
        delete_button.setAutoRaise(True)
        delete_button.setFixedSize(26, 25)
        delete_button.clicked.connect(lambda _checked=False: self.delete_selected_drawing())
        layout.addWidget(delete_button)
        for label, tip, handler in (
            ("模板", "保存 / 加载图形模板", self._open_template_dialog),
            ("叠加", "添加品种叠加对比", self._open_overlay_dialog),
            ("样式", "颜色 / 线宽 / 透明度", self._open_style_dialog),
        ):
            button = QToolButton(frame)
            button.setText(label)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.setAutoRaise(True)
            button.setFixedSize(38, 25)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, fn=handler: fn())
            layout.addWidget(button)
            self._drawing_aux_buttons.append(button)
        snap_button = QToolButton(frame)
        snap_button.setText("吸附")
        snap_button.setToolTip("绘图对象吸附：价格 OHLC，时间吸附到 K 线左侧/右侧")
        snap_button.setAccessibleName("K 线吸附")
        snap_button.setCheckable(True)
        snap_button.setAutoRaise(True)
        snap_button.setFixedSize(38, 25)
        snap_button.setCursor(Qt.CursorShape.PointingHandCursor)
        snap_button.clicked.connect(self._toggle_drawing_snap)
        layout.addWidget(snap_button)
        self._drawing_snap_button = snap_button
        snap_combo = QComboBox(frame)
        snap_combo.setToolTip("选择绘图价格吸附锚点（开盘/收盘/最高/最低）")
        for key, label in (("open", "开盘"), ("close", "收盘"), ("high", "最高"), ("low", "最低")):
            snap_combo.addItem(label, key)
        snap_combo.setCurrentIndex(max(0, snap_combo.findData(str(self._chart_cfg().get("drawing_snap_anchor") or "close"))))
        snap_combo.currentIndexChanged.connect(self._on_drawing_snap_anchor_changed)
        layout.addWidget(snap_combo)
        self._drawing_snap_anchor_combo = snap_combo
        collapse_button = QToolButton(frame)
        collapse_button.setText("‹")
        collapse_button.setToolTip("折叠绘图工具栏")
        collapse_button.setAccessibleName("折叠绘图工具栏")
        collapse_button.setAutoRaise(True)
        collapse_button.setFixedSize(30, 22)
        collapse_button.setCursor(Qt.CursorShape.PointingHandCursor)
        collapse_button.clicked.connect(self._toggle_drawing_toolbar)
        layout.addWidget(collapse_button)
        self._drawing_collapse_button = collapse_button
        pal = theme.palette(self._ui)
        frame.setStyleSheet(
            "QFrame#chartDrawingToolbar { background: %(panel)s; border: 1px solid %(border)s; border-radius: 5px; }"
            " QToolButton { color: %(text)s; background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 1px 3px; font-size: 10px; font-weight: 600; }"
            " QToolButton:hover { background: %(accent_soft)s; border-color: %(border)s; }"
            " QToolButton:checked { background: %(accent_soft)s; color: %(accent)s; border-color: %(accent)s; }"
            % {
                "panel": pal.get("panel", "#FFFFFF"), "border": pal.get("border", "#C7D0DB"),
                "text": pal.get("text", "#1D2633"), "accent": pal.get("accent", "#1F6FD6"),
                "accent_soft": pal.get("accent_soft", "#E4EFFF"),
            }
        )
        self._drawing_toolbar = frame
        frame.setVisible(self._drawing_toolbar_visible and not self._drawing_toolbar_collapsed)
        frame.adjustSize()
        self._sync_drawing_tool_buttons()
        self._sync_drawing_snap_controls()

    def _on_drawing_tool_clicked(self, tool: str) -> None:
        if tool == "eraser":
            self.set_drawing_tool("eraser")
            self._show_hud("橡皮擦：点击图形删除；Esc 退出", 1.4)
            return
        self.set_drawing_tool(tool)

    def _sync_drawing_tool_buttons(self) -> None:
        for tool, button in self._drawing_tool_buttons.items():
            try:
                button.blockSignals(True)
                button.setChecked(tool == self._drawing_tool)
                button.blockSignals(False)
            except Exception:
                pass

    def _drawing_snap_anchor_name(self, explicit: Optional[str] = None) -> str:
        value = str(explicit or self._chart_cfg().get("drawing_snap_anchor") or "close").strip().lower()
        return value if value in ("open", "close", "high", "low") else "close"

    def _sync_drawing_snap_controls(self) -> None:
        cfg = self._chart_cfg()
        enabled = bool(cfg.get("drawing_snap_enabled", False))
        if self._drawing_snap_button is not None:
            self._drawing_snap_button.blockSignals(True)
            self._drawing_snap_button.setChecked(enabled)
            self._drawing_snap_button.blockSignals(False)
        if self._drawing_snap_anchor_combo is not None:
            self._drawing_snap_anchor_combo.blockSignals(True)
            self._drawing_snap_anchor_combo.setCurrentIndex(max(0, self._drawing_snap_anchor_combo.findData(self._drawing_snap_anchor_name())))
            self._drawing_snap_anchor_combo.blockSignals(False)

    def _save_drawing_snap_options(self, patch: Dict[str, Any]) -> None:
        cfg = self._chart_cfg()
        cfg.update(patch)
        bridge = self._bridge
        if bridge is not None and callable(getattr(bridge, "update_ui", None)):
            try:
                bridge.update_ui({"chart": patch})
            except Exception as exc:
                self._show_hud("吸附设置保存失败：%s" % (str(exc) or "未知错误"), 2.0)
        self._sync_drawing_snap_controls()
        self._base_cache_key = None
        self.update()

    def _toggle_drawing_snap(self) -> None:
        self._save_drawing_snap_options({"drawing_snap_enabled": not bool(self._chart_cfg().get("drawing_snap_enabled", False))})

    def _on_drawing_snap_anchor_changed(self, _index: int) -> None:
        value = str(self._drawing_snap_anchor_combo.currentData() or "close") if self._drawing_snap_anchor_combo is not None else "close"
        self._save_drawing_snap_options({"drawing_snap_anchor": value})
        selected = self._drawing_store.selected
        if selected is not None and bool(self._chart_cfg().get("drawing_snap_enabled", False)):
            selected.snap_anchor = value
            self._drawing_store.update(selected.id, selected)
            self._persist_annotations()

    def _snap_drawing_anchor(
        self,
        anchor: DrawingPoint,
        anchor_name: Optional[str] = None,
        *,
        pos_x: Optional[float] = None,
        view: Optional[Dict[str, Any]] = None,
    ) -> DrawingPoint:
        if not self._bar_times:
            return anchor
        name = self._drawing_snap_anchor_name(anchor_name)
        tf_ms = max(1, int(self._tf_ms()))
        pos = bisect.bisect_right(self._bar_times, anchor.time) - 1
        candidates = [i for i in (pos - 1, pos, pos + 1) if 0 <= i < len(self._bar_times)]
        if not candidates:
            return anchor
        def _distance(i: int) -> float:
            start = float(self._bar_times[i])
            end = start + tf_ms
            if start <= anchor.time <= end:
                return 0.0
            return min(abs(anchor.time - start), abs(anchor.time - end))
        index = min(candidates, key=_distance)
        bar = self._klines[index]
        start = float(bar["time"])
        end = start + tf_ms
        if pos_x is not None and view is not None:
            right_side = float(pos_x) >= float(view["x_of_index"](index))
        else:
            right_side = anchor.time >= (start + end) / 2.0
        return DrawingPoint(end if right_side else start, float(bar[name]))

    def _snap_drawing(self, drawing: Drawing, anchor_name: Optional[str] = None) -> Drawing:
        if not bool(self._chart_cfg().get("drawing_snap_enabled", False)) and drawing.snap_anchor is None:
            return drawing
        name = self._drawing_snap_anchor_name(anchor_name or drawing.snap_anchor)
        return drawing.with_points([self._snap_drawing_anchor(point, name) for point in drawing.points])

    def _toggle_drawing_toolbar(self) -> None:
        cfg = self._chart_cfg()
        cfg["drawing_toolbar_collapsed"] = not self._drawing_toolbar_collapsed
        self._drawing_toolbar_collapsed = bool(cfg["drawing_toolbar_collapsed"])
        patch = {"drawing_toolbar_collapsed": self._drawing_toolbar_collapsed}
        bridge = self._bridge
        if bridge is not None and callable(getattr(bridge, "update_ui", None)):
            try:
                bridge.update_ui({"chart": patch})
            except Exception as exc:
                self._show_hud("绘图工具栏状态保存失败：%s" % (str(exc) or "未知错误"), 2.0)
        self._sync_drawing_toolbar_visibility()
        self._base_cache_key = None
        self.update()

    def _sync_drawing_toolbar_visibility(self) -> None:
        self._drawing_toolbar_collapsed = bool(self._chart_cfg().get("drawing_toolbar_collapsed", False))
        if self._drawing_toolbar is not None:
            self._drawing_toolbar.setVisible(self._drawing_toolbar_visible and not self._drawing_toolbar_collapsed)

    def _position_drawing_toolbar(self, layout: Optional[Dict[str, Any]] = None) -> None:
        frame = self._drawing_toolbar
        if frame is None or not self._drawing_toolbar_visible or self._drawing_toolbar_collapsed:
            return
        try:
            layout = layout or self._kline_layout()
            pr: QRectF = layout["price_rect"]
            compact = float(self.width()) < 420.0
            if compact != self._drawing_toolbar_compact:
                self._drawing_toolbar_compact = compact
                for button in self._drawing_tool_buttons.values():
                    button.setFixedSize(20 if compact else 26, 25)
                if self._drawing_delete_button is not None:
                    self._drawing_delete_button.setVisible(not compact)
                for button in self._drawing_aux_buttons:
                    button.setVisible(not compact)
                frame.adjustSize()
            x = float(pr.left()) + 4.0
            y = float(pr.top()) + 6.0
            if y + frame.height() > float(pr.bottom()) - 2.0:
                y = max(float(pr.top()) + 2.0, float(pr.bottom()) - float(frame.height()) - 2.0)
            target_x, target_y = int(round(x)), int(round(y))
            if frame.x() != target_x or frame.y() != target_y:
                frame.move(target_x, target_y)
                frame.raise_()
        except Exception:
            pass

    def _open_style_dialog(self) -> None:
        selected = self._drawing_store.selected
        source = selected.style if selected is not None else self._drawing_default_style
        target_id = selected.id if selected is not None else None
        dlg = QDialog(QWidget.window(self))
        dlg.setWindowTitle("图形样式" if selected is not None else "默认绘图样式")
        dlg.setModal(True)
        form = QFormLayout(dlg)
        color = QColor(source.color)
        fill_color = QColor(source.fill_color)
        color_button = QPushButton(source.color, dlg)
        fill_button = QPushButton(source.fill_color, dlg)

        def paint_color_button(button: QPushButton, value: QColor) -> None:
            button.setText(value.name())
            button.setStyleSheet("background: %s; color: white; border: 1px solid #888; padding: 4px;" % value.name())

        paint_color_button(color_button, color)
        paint_color_button(fill_button, fill_color)

        def choose_color(button: QPushButton, initial: QColor) -> None:
            picked = QColorDialog.getColor(initial, dlg, "选择颜色")
            if picked.isValid():
                paint_color_button(button, picked)

        color_button.clicked.connect(lambda: choose_color(color_button, QColor(color_button.text())))
        fill_button.clicked.connect(lambda: choose_color(fill_button, QColor(fill_button.text())))
        width = QDoubleSpinBox(dlg)
        width.setRange(0.5, 12.0)
        width.setSingleStep(0.5)
        width.setValue(source.width)
        opacity = QSlider(Qt.Orientation.Horizontal, dlg)
        opacity.setRange(0, 100)
        opacity.setValue(int(round(source.opacity * 100)))
        opacity_label = QLabel("%d%%" % opacity.value(), dlg)
        opacity.valueChanged.connect(lambda value: opacity_label.setText("%d%%" % value))
        opacity_row = QWidget(dlg)
        opacity_layout = QHBoxLayout(opacity_row)
        opacity_layout.setContentsMargins(0, 0, 0, 0)
        opacity_layout.addWidget(opacity)
        opacity_layout.addWidget(opacity_label)
        fill_opacity = QDoubleSpinBox(dlg)
        fill_opacity.setRange(0.0, 1.0)
        fill_opacity.setSingleStep(0.05)
        fill_opacity.setValue(source.fill_opacity)
        line_style = QComboBox(dlg)
        line_style.addItem("实线", "solid")
        line_style.addItem("虚线", "dashed")
        line_style.addItem("点线", "dotted")
        line_style.setCurrentIndex(max(0, line_style.findData(source.line_style)))
        form.addRow("线条颜色", color_button)
        form.addRow("填充颜色", fill_button)
        form.addRow("线宽", width)
        form.addRow("透明度", opacity_row)
        form.addRow("填充透明度", fill_opacity)
        form.addRow("线型", line_style)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dlg)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        self._drawing_dialog = dlg
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.set_drawing_style(DrawingStyle(
                color=color_button.text(), fill_color=fill_button.text(), width=width.value(),
                opacity=opacity.value() / 100.0, fill_opacity=fill_opacity.value(),
                line_style=str(line_style.currentData()),
            ), target_id)

    def _open_text_editor(self, drawing: Drawing) -> Optional[Dict[str, Any]]:
        text, ok = QInputDialog.getText(
            QWidget.window(self), "编辑文本框", "内容（可换行）：", QLineEdit.EchoMode.Normal, drawing.text,
        )
        if not ok:
            return None
        return self.edit_drawing_text(drawing.id, text)

    def _open_template_dialog(self) -> None:
        dlg = QDialog(QWidget.window(self))
        dlg.setWindowTitle("图形模板")
        dlg.setModal(True)
        root = QVBoxLayout(dlg)
        hint = QLabel("内置模板按当前可见价格窗口生成；保存模板不会改变当前图形。", dlg)
        hint.setWordWrap(True)
        root.addWidget(hint)
        list_widget = QListWidget(dlg)
        root.addWidget(list_widget, 1)
        name_edit = QLineEdit(dlg)
        name_edit.setPlaceholderText("新模板名称")
        root.addWidget(name_edit)
        buttons = QDialogButtonBox(dlg)
        save_button = buttons.addButton("保存当前图形", QDialogButtonBox.ButtonRole.ActionRole)
        load_button = buttons.addButton("加载选中模板", QDialogButtonBox.ButtonRole.AcceptRole)
        delete_button = buttons.addButton("删除用户模板", QDialogButtonBox.ButtonRole.ActionRole)
        close_button = buttons.addButton("关闭", QDialogButtonBox.ButtonRole.RejectRole)
        root.addWidget(buttons)

        def refresh() -> None:
            list_widget.clear()
            for template in builtin_templates() + self._drawing_templates:
                item = QListWidgetItem(("[内置] " if template.builtin else "") + template.name + " · " + template.description)
                item.setData(Qt.ItemDataRole.UserRole, template.id)
                item.setData(Qt.ItemDataRole.UserRole + 1, template.builtin)
                list_widget.addItem(item)
            if list_widget.count():
                list_widget.setCurrentRow(0)
            delete_button.setEnabled(False)

        def selected_id() -> str:
            item = list_widget.currentItem()
            return str(item.data(Qt.ItemDataRole.UserRole) or "") if item is not None else ""

        def save_current() -> None:
            name = name_edit.text().strip()
            if not name:
                name, ok = QInputDialog.getText(dlg, "保存图形模板", "模板名称：", QLineEdit.EchoMode.Normal, "")
                if not ok or not name.strip():
                    return
                name = name.strip()
            self.save_drawing_template(name)
            name_edit.clear()
            refresh()

        def load_selected() -> None:
            key = selected_id()
            if not key:
                return
            try:
                self.load_drawing_template(key)
            except Exception as exc:
                self._show_hud("加载模板失败：%s" % exc, 2.0)
                return
            dlg.accept()

        def delete_selected() -> None:
            item = list_widget.currentItem()
            if item is None or item.data(Qt.ItemDataRole.UserRole + 1):
                return
            self.delete_drawing_template(selected_id())
            refresh()

        save_button.clicked.connect(save_current)
        load_button.clicked.connect(load_selected)
        delete_button.clicked.connect(delete_selected)
        close_button.clicked.connect(dlg.reject)
        list_widget.itemDoubleClicked.connect(lambda _item: load_selected())
        list_widget.itemSelectionChanged.connect(
            lambda: delete_button.setEnabled(bool(list_widget.currentItem() and not list_widget.currentItem().data(Qt.ItemDataRole.UserRole + 1)))
        )
        refresh()
        self._drawing_dialog = dlg
        dlg.exec()

    def _open_overlay_dialog(self) -> None:
        dlg = QDialog(QWidget.window(self))
        dlg.setWindowTitle("品种叠加对比")
        dlg.setModal(True)
        root = QVBoxLayout(dlg)
        form = QFormLayout()
        symbol_edit = QLineEdit(dlg)
        symbol_edit.setPlaceholderText("例如 ETH-USDT-SWAP")
        tf_combo = QComboBox(dlg)
        for tf in TF_MS:
            tf_combo.addItem(tf)
        if self._timeframe in TF_MS:
            tf_combo.setCurrentText(self._timeframe)
        mode_combo = QComboBox(dlg)
        mode_combo.addItem("价格归一化（涨跌幅 %）", "normalized")
        mode_combo.addItem("独立价格轴", "independent")
        form.addRow("标的", symbol_edit)
        form.addRow("周期", tf_combo)
        form.addRow("模式", mode_combo)
        root.addLayout(form)
        add_button = QPushButton("添加叠加", dlg)
        root.addWidget(add_button)
        list_widget = QListWidget(dlg)
        root.addWidget(list_widget, 1)
        remove_button = QPushButton("删除选中叠加", dlg)
        close_button = QPushButton("关闭", dlg)
        row = QHBoxLayout()
        row.addWidget(remove_button)
        row.addStretch(1)
        row.addWidget(close_button)
        root.addLayout(row)

        def refresh(select_id: Optional[str] = None) -> None:
            list_widget.blockSignals(True)
            list_widget.clear()
            for overlay in self.overlay_snapshot():
                state = "加载中" if overlay["loading"] else ("错误" if overlay["error"] else ("%d bars" % overlay["bars"]))
                item = QListWidgetItem("%s · %s · %s · %s" % (
                    overlay["symbol"], overlay["timeframe"],
                    "归一化" if overlay["mode"] == "normalized" else "独立轴", state,
                ))
                item.setData(Qt.ItemDataRole.UserRole, overlay["id"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if overlay["enabled"] else Qt.CheckState.Unchecked)
                list_widget.addItem(item)
                if select_id == overlay["id"]:
                    item.setSelected(True)
            list_widget.blockSignals(False)

        def add_overlay() -> None:
            try:
                overlay = self.add_overlay(
                    symbol_edit.text(), tf_combo.currentText(), mode=str(mode_combo.currentData()),
                )
            except Exception as exc:
                self._show_hud("添加叠加失败：%s" % exc, 2.2)
                return
            symbol_edit.clear()
            refresh(overlay["id"])

        def remove_selected() -> None:
            item = list_widget.currentItem()
            if item is not None:
                self.remove_overlay(str(item.data(Qt.ItemDataRole.UserRole) or ""))
                refresh()

        add_button.clicked.connect(add_overlay)
        remove_button.clicked.connect(remove_selected)
        close_button.clicked.connect(dlg.accept)
        list_widget.itemChanged.connect(lambda item: self.set_overlay_enabled(
            str(item.data(Qt.ItemDataRole.UserRole) or ""), item.checkState() == Qt.CheckState.Checked,
        ))
        refresh()
        self._drawing_dialog = dlg
        dlg.exec()

    # ------------------------------------------------------------------ 绘图 / 叠加渲染
    def _drawing_qcolor(self, color: Any, opacity: float = 1.0) -> QColor:
        value = QColor(str(color or "#1F6FD6"))
        if not value.isValid():
            value = QColor("#1F6FD6")
        value.setAlphaF(max(0.0, min(1.0, float(opacity))) * max(0.0, min(1.0, float(value.alphaF()))))
        return value

    def _drawing_pen(self, style: DrawingStyle, *, highlight: bool = False) -> QPen:
        pen = QPen(self._drawing_qcolor(style.color, style.opacity), style.width + (1.0 if highlight else 0.0))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if style.line_style == "dashed":
            pen.setDashPattern([5.0, 4.0])
        elif style.line_style == "dotted":
            pen.setDashPattern([1.0, 3.0])
        return pen

    def _drawing_screen_points(self, drawing: Drawing, layout: Dict[str, Any], view: Dict[str, Any]) -> List[Tuple[float, float]]:
        return [
            (float(self._x_of_time(view, layout, point.time)), float(view["y_of"](point.price)))
            for point in drawing.points
        ]

    def _drawing_text_size(self, drawing: Drawing) -> Tuple[float, float]:
        text = drawing.text or "文本"
        rect = self._fm["ui11"].boundingRect(
            QRectF(0.0, 0.0, 300.0, 500.0), Qt.TextFlag.TextWordWrap, text,
        )
        return max(80.0, min(320.0, float(rect.width()) + 18.0)), max(28.0, float(rect.height()) + 14.0)

    def _paint_single_drawing(self, painter: QPainter, drawing: Drawing, layout: Dict[str, Any], view: Dict[str, Any], *, highlight: bool = False) -> None:
        pts = self._drawing_screen_points(drawing, layout, view)
        if not pts:
            return
        pr: QRectF = layout["price_rect"]
        style = drawing.style
        pen = self._drawing_pen(style, highlight=highlight)
        painter.save()
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if drawing.kind == "horizontal":
            py = pts[0][1]
            painter.drawLine(QPointF(float(pr.left()), py), QPointF(float(pr.right()), py))
        elif drawing.kind == "trend":
            painter.drawLine(QPointF(*pts[0]), QPointF(*pts[1]))
        elif drawing.kind in ("rectangle", "ellipse"):
            rect = QRectF(QPointF(*pts[0]), QPointF(*pts[1])).normalized()
            fill = self._drawing_qcolor(style.fill_color, style.fill_opacity * (1.35 if highlight else 1.0))
            painter.setBrush(fill)
            if drawing.kind == "rectangle":
                painter.drawRect(rect)
            else:
                painter.drawEllipse(rect)
        elif drawing.kind == "fib":
            x0, y0 = pts[0]
            x1, y1 = pts[1]
            left, right = sorted((x0, x1))
            for index, level in enumerate(FIB_LEVELS):
                y = y0 + (y1 - y0) * level
                fib_pen = self._drawing_pen(style)
                if index not in (0, len(FIB_LEVELS) - 1):
                    fib_pen.setDashPattern([3.0, 3.0])
                painter.setPen(fib_pen)
                painter.drawLine(QPointF(left, y), QPointF(right, y))
                label = "%g" % level
                label_x = right + 4.0 if right + 42.0 <= float(pr.right()) else left - 40.0
                painter.setFont(self._fonts["mono9"])
                painter.setPen(self._drawing_qcolor(style.color, style.opacity))
                painter.drawText(QRectF(label_x, y - 8.0, 38.0, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        elif drawing.kind == "text":
            x, y = pts[0]
            width, height = self._drawing_text_size(drawing)
            rect = QRectF(x, y, width, height)
            fill = self._drawing_qcolor(style.fill_color, style.fill_opacity)
            painter.setPen(pen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 3.0, 3.0)
            painter.setPen(self._drawing_qcolor(style.color, style.opacity))
            painter.setFont(self._fonts["ui11"])
            painter.drawText(rect.adjusted(7.0, 5.0, -7.0, -5.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, drawing.text or "文本")
        painter.restore()

    def _paint_user_drawings(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any], *, hidden_id: Optional[str] = None) -> None:
        if not len(self._drawing_store):
            return
        pr: QRectF = layout["price_rect"]
        painter.save()
        painter.setClipRect(pr)
        for drawing in self._drawing_store:
            if not drawing.enabled or drawing.id == hidden_id:
                continue
            self._paint_single_drawing(painter, drawing, layout, view)
        painter.restore()

    def _paint_drawing_handles(self, painter: QPainter, drawing: Drawing, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        pts = self._drawing_screen_points(drawing, layout, view)
        if not pts:
            return
        pr: QRectF = layout["price_rect"]
        color = self._drawing_qcolor(drawing.style.color, 1.0)
        painter.save()
        painter.setClipRect(pr)
        for x, y in pts:
            rect = QRectF(x - 3.5, y - 3.5, 7.0, 7.0)
            painter.setPen(QPen(color, 1.2))
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawRect(rect)
        painter.restore()

    def _paint_drawing_interaction_overlay(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        gesture = self._drawing_gesture
        draft = gesture.get("draft") if isinstance(gesture, dict) else None
        pr: QRectF = layout["price_rect"]
        painter.save()
        painter.setClipRect(pr)
        if isinstance(draft, Drawing):
            self._paint_single_drawing(painter, draft, layout, view, highlight=True)
            self._paint_drawing_handles(painter, draft, layout, view)
        else:
            hovered = self._drawing_store.get(self._drawing_hover_id) if self._drawing_hover_id else None
            if hovered is not None and hovered.enabled:
                self._paint_single_drawing(painter, hovered, layout, view, highlight=True)
            selected = self._drawing_store.selected
            if selected is not None and selected.enabled:
                self._paint_drawing_handles(painter, selected, layout, view)
        painter.restore()

    def _drawing_time_at_x(self, view: Dict[str, Any], x: float) -> float:
        times = self._bar_times
        if not times:
            return 0.0
        index = float(view["idx_at_x"](float(x)))
        if index <= 0.0:
            return float(times[0]) + index * self._tf_ms()
        if index >= len(times) - 1:
            return float(times[-1]) + (index - (len(times) - 1)) * self._tf_ms()
        lower = int(math.floor(index))
        upper = min(len(times) - 1, lower + 1)
        span = float(times[upper] - times[lower])
        fraction = (index - lower) / span if span > 0.0 else 0.0
        return float(times[lower]) + fraction * span

    def _overlay_visible_entries(self, overlay: SymbolOverlay, layout: Dict[str, Any], view: Dict[str, Any]) -> List[Tuple[float, float]]:
        state = self._overlay_data.get(overlay.id) or {}
        times = state.get(str(overlay.mode) + "_times") or state.get("times") or []
        values = state.get(overlay.mode)
        if not times or not values:
            values = series_values(state.get("bars") or [], overlay.mode)
        if not times or not values:
            return []
        pr: QRectF = layout["price_rect"]
        spacing = float(view["spacing"])
        t_left = self._drawing_time_at_x(view, float(pr.left()) - spacing)
        t_right = self._drawing_time_at_x(view, float(pr.right()) + spacing)
        i0 = max(0, bisect.bisect_left(times, t_left) - 1)
        i1 = min(len(values), bisect.bisect_right(times, t_right) + 1)
        return [(float(values[i].time), float(values[i].value)) for i in range(i0, i1)]

    @staticmethod
    def _overlay_value_range(values: Sequence[Tuple[float, float]], mode: str) -> Tuple[float, float]:
        if not values:
            return (-1.0, 1.0) if mode == "normalized" else (0.0, 1.0)
        lo = min(value for _t, value in values)
        hi = max(value for _t, value in values)
        if mode == "normalized":
            lo, hi = min(lo, 0.0), max(hi, 0.0)
        span = hi - lo
        pad = span * 0.08 if span > 0.0 else max(abs(hi) * 0.01, 0.01 if mode == "normalized" else 1e-9)
        return lo - pad, hi + pad

    def _paint_symbol_overlays(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        enabled = [item for item in self._overlay_specs if item.enabled]
        if not enabled:
            return
        pr: QRectF = layout["price_rect"]
        painter.save()
        painter.setClipRect(pr)
        for row, overlay in enumerate(enabled):
            entries = self._overlay_visible_entries(overlay, layout, view)
            if len(entries) < 2:
                continue
            lo, hi = self._overlay_value_range(entries, overlay.mode)
            if hi <= lo:
                continue

            def y_of(value: float) -> float:
                return float(pr.bottom()) - (value - lo) / (hi - lo) * float(pr.height())

            color = self._drawing_qcolor(overlay.color, overlay.opacity)
            pen = QPen(color, overlay.width)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            started = False
            previous_time: Optional[float] = None
            max_gap = max(4 * TF_MS.get(overlay.timeframe, self._tf_ms()), 4 * self._tf_ms())
            for ts, value in entries:
                x = float(self._x_of_time(view, layout, ts))
                y = y_of(value)
                if not started or (previous_time is not None and ts - previous_time > max_gap):
                    path.moveTo(x, y)
                    started = True
                else:
                    path.lineTo(x, y)
                previous_time = ts
            painter.drawPath(path)
            last_ts, last_value = entries[-1]
            last_x = _clamp(float(self._x_of_time(view, layout, last_ts)), float(pr.left()) + 2.0, float(pr.right()) - 2.0)
            last_y = _clamp(y_of(last_value), float(pr.top()) + 2.0, float(pr.bottom()) - 16.0)
            label = "%s %s %s" % (
                overlay.symbol, overlay.timeframe,
                ("%+.2f%%" % last_value) if overlay.mode == "normalized" else _fmt_num(last_value, self._price_prec),
            )
            fm = self._fm["mono9"]
            width = min(float(pr.width()) - 4.0, float(fm.horizontalAdvance(label)) + 12.0)
            rect = QRectF(float(pr.right()) - width - 3.0, last_y - row * 17.0, width, 16.0)
            painter.setPen(QPen(color, 1.0))
            painter.setBrush(self._c("chart_bg", 232))
            painter.drawRoundedRect(rect, 2.5, 2.5)
            painter.setFont(self._fonts["mono9"])
            painter.setPen(color)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, fm.elidedText(label, Qt.TextElideMode.ElideRight, int(max(10.0, width - 6.0))))
        painter.restore()

    def _paint_overlay_independent_axis(self, painter: QPainter, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        overlay = next((item for item in self._overlay_specs if item.enabled and item.mode == "independent"), None)
        axis_w = float(layout.get("overlay_axis_w") or 0.0)
        if overlay is None or axis_w <= 0.0:
            return
        entries = self._overlay_visible_entries(overlay, layout, view)
        if not entries:
            return
        lo, hi = self._overlay_value_range(entries, "independent")
        pr: QRectF = layout["price_rect"]
        right = float(layout["right"])
        axis_left = right + float(layout["axis_w"]) - axis_w
        color = self._drawing_qcolor(overlay.color, overlay.opacity)
        painter.save()
        painter.setClipRect(QRectF(axis_left, float(pr.top()), axis_w, float(pr.height())))
        painter.fillRect(QRectF(axis_left, float(pr.top()), axis_w, float(pr.height())), self._c("chart_bg"))
        painter.setPen(QPen(self._c("border_light"), 1.0))
        painter.drawLine(QPointF(axis_left, float(pr.top())), QPointF(axis_left, float(pr.bottom())))
        painter.setFont(self._fonts["mono9"])
        painter.setPen(color)
        title = "%s %s" % (overlay.symbol, overlay.timeframe)
        painter.drawText(QRectF(axis_left + 3.0, float(pr.top()) + 2.0, axis_w - 6.0, 14.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._fm["mono9"].elidedText(title, Qt.TextElideMode.ElideRight, int(max(10.0, axis_w - 6.0))))
        step = (hi - lo) / 4.0
        decimals = max(0, min(8, _decimals_for_step(step)))
        for index in range(5):
            value = lo + (hi - lo) * index / 4.0
            y = float(pr.bottom()) - index / 4.0 * float(pr.height())
            painter.setPen(QPen(color, 1.0))
            painter.drawLine(QPointF(axis_left, y), QPointF(axis_left + 4.0, y))
            painter.setPen(color)
            painter.drawText(QRectF(axis_left + 5.0, y - 8.0, axis_w - 8.0, 16.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, _fmt_num(value, decimals))
        painter.restore()

    def _symbol_overlay_legend_row(self, overlay_index: int, hover_idx: Optional[int]) -> List[Dict[str, Any]]:
        enabled = [item for item in self._overlay_specs if item.enabled]
        if overlay_index >= len(enabled):
            return []
        overlay = enabled[overlay_index]
        state = self._overlay_data.get(overlay.id) or {}
        color = self._drawing_qcolor(overlay.color, overlay.opacity)
        values = state.get(overlay.mode) or series_values(state.get("bars") or [], overlay.mode)
        if state.get("busy") and not values:
            value_text = "加载中"
        elif state.get("error") and not values:
            value_text = "加载失败"
        elif values:
            value = float(values[-1].value)
            value_text = ("%+.2f%%" % value) if overlay.mode == "normalized" else _fmt_num(value, self._price_prec)
        else:
            value_text = "等待数据"
        return [
            self._text_token("●" if overlay.enabled else "○", "mono10b", color, gap=4.0),
            self._text_token("%s · %s" % (overlay.symbol, overlay.timeframe), "mono10b", color, gap=6.0),
            self._text_token("归一化" if overlay.mode == "normalized" else "独立轴", "ui10", "muted", gap=6.0),
            self._text_token(value_text, "mono10b", color, gap=8.0),
        ]

    # ------------------------------------------------------------------ 绘图鼠标状态机
    def _drawing_layout_view(self) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        if self._depth_mode or not self._klines or not self._symbol:
            return None, None
        layout = self._kline_layout()
        return layout, self._kline_view(layout)

    def _drawing_anchor_at(self, pos: QPointF, layout: Dict[str, Any], view: Dict[str, Any]) -> DrawingPoint:
        pr: QRectF = layout["price_rect"]
        x = _clamp(float(pos.x()), float(pr.left()), float(pr.right()))
        y = _clamp(float(pos.y()), float(pr.top()), float(pr.bottom()))
        return DrawingPoint(self._drawing_time_at_x(view, x), float(view["price_of"](y)))

    def _drawing_handle_at(self, pos: QPointF, layout: Dict[str, Any], view: Dict[str, Any]) -> Optional[Tuple[str, int]]:
        selected = self._drawing_store.selected
        if selected is None or not selected.enabled:
            return None
        points = self._drawing_screen_points(selected, layout, view)
        hits = drawing_handle_hits(points, float(pos.x()), float(pos.y()), tolerance=8.0)
        if not hits:
            return None
        return selected.id, hits[0]

    def _drawing_hit_at(self, pos: QPointF, layout: Dict[str, Any], view: Dict[str, Any]) -> Optional[str]:
        pr: QRectF = layout["price_rect"]
        if not pr.adjusted(-2.0, -2.0, 2.0, 2.0).contains(pos):
            return None
        bounds = (float(pr.left()), float(pr.top()), float(pr.right()), float(pr.bottom()))
        for drawing in reversed(list(self._drawing_store)):
            if not drawing.enabled:
                continue
            points = self._drawing_screen_points(drawing, layout, view)
            text_size = self._drawing_text_size(drawing) if drawing.kind == "text" else None
            distance = drawing_hit_test(
                drawing, points, float(pos.x()), float(pos.y()), tolerance=7.0,
                text_size=text_size, plot_bounds=bounds,
            )
            if distance <= 7.0:
                return drawing.id
        return None

    def _begin_drawing_press(self, drawing: Drawing, pos: QPointF, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        self._drawing_long_press_timer.stop()
        self._drawing_press = {
            "drawing_id": drawing.id, "pos": QPointF(pos), "layout": layout, "view": view,
        }
        self._drawing_long_press_timer.start()

    def _cancel_drawing_press(self) -> None:
        self._drawing_long_press_timer.stop()
        self._drawing_press = None

    def _on_drawing_long_press(self) -> None:
        press = self._drawing_press
        self._drawing_press = None
        if not isinstance(press, dict):
            return
        drawing = self._drawing_store.get(str(press.get("drawing_id") or ""))
        if drawing is None or drawing.locked:
            return
        menu = QMenu(self)
        labels = (("open", "吸附到开盘价"), ("close", "吸附到收盘价"), ("high", "吸附到最高价"), ("low", "吸附到最低价"))
        for key, label in labels:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(drawing.snap_anchor == key)
            action.triggered.connect(lambda _checked=False, anchor=key, item=drawing: self._set_drawing_snap_anchor(item, anchor))
        menu.addSeparator()
        no_snap = menu.addAction("关闭该图形吸附")
        no_snap.triggered.connect(lambda _checked=False, item=drawing: self._set_drawing_snap_anchor(item, None))
        pos = QPointF(press.get("pos") or QPointF(0, 0))
        chosen = menu.exec(self.mapToGlobal(pos.toPoint()))
        if chosen is not None:
            layout, view = self._drawing_layout_view()
            if layout is not None and view is not None:
                self._begin_drawing_move(drawing, pos, layout, view)

    def _begin_drawing_create(self, tool: str, pos: QPointF, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        raw_anchor = self._drawing_anchor_at(pos, layout, view)
        snap_enabled = bool(self._chart_cfg().get("drawing_snap_enabled", False))
        anchor = self._snap_drawing_anchor(raw_anchor, pos_x=float(pos.x()), view=view) if snap_enabled else raw_anchor
        points = [anchor] if tool in ("horizontal", "text") else [anchor, DrawingPoint(anchor.time, anchor.price)]
        style = copy.deepcopy(self._drawing_default_style)
        if tool == "text":
            style.fill_opacity = max(0.82, float(style.fill_opacity))
        draft = create_drawing(tool, points, style=style)
        if snap_enabled:
            draft.snap_anchor = self._drawing_snap_anchor_name()
        self._drawing_gesture = {
            "kind": "create", "tool": tool, "start_pos": QPointF(pos), "current_pos": QPointF(pos),
            "start_anchor": anchor, "draft": draft,
        }
        self._drawing_hover_id = None
        self._hover_pos = QPointF(pos)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def _set_drawing_snap_anchor(self, drawing: Drawing, anchor: Optional[str]) -> None:
        drawing.snap_anchor = str(anchor).strip().lower() if anchor in ("open", "close", "high", "low") else None
        self._drawing_store.update(drawing.id, drawing)
        self._persist_annotations()
        self._show_hud("吸附锚点：%s" % {"open": "开盘价", "close": "收盘价", "high": "最高价", "low": "最低价"}.get(drawing.snap_anchor, "关闭"), 1.2)

    def _begin_drawing_move(self, drawing: Drawing, pos: QPointF, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        anchor = self._drawing_anchor_at(pos, layout, view)
        self._drawing_gesture = {
            "kind": "move", "start_pos": QPointF(pos), "current_pos": QPointF(pos),
            "start_anchor": anchor, "original": drawing.clone(), "draft": drawing.clone(), "handle_index": None,
        }
        self._drawing_base_hidden_id = drawing.id
        self._base_cache_key = None
        self._hover_pos = QPointF(pos)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.update()

    def _begin_drawing_resize(self, drawing: Drawing, handle_index: int, pos: QPointF, layout: Dict[str, Any], view: Dict[str, Any]) -> None:
        raw_anchor = self._drawing_anchor_at(pos, layout, view)
        anchor = self._snap_drawing_anchor(raw_anchor, drawing.snap_anchor, pos_x=float(pos.x()), view=view) if (
            bool(self._chart_cfg().get("drawing_snap_enabled", False)) or drawing.snap_anchor
        ) else raw_anchor
        self._drawing_gesture = {
            "kind": "resize", "start_pos": QPointF(pos), "current_pos": QPointF(pos),
            "start_anchor": anchor, "original": drawing.clone(), "draft": drawing.clone(), "handle_index": int(handle_index),
        }
        self._drawing_base_hidden_id = drawing.id
        self._base_cache_key = None
        self._hover_pos = QPointF(pos)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def _update_drawing_gesture(self, pos: QPointF) -> None:
        gesture = self._drawing_gesture
        if not isinstance(gesture, dict):
            return
        layout, view = self._drawing_layout_view()
        if layout is None or view is None:
            self._cancel_drawing_gesture(update=False)
            self.update()
            return
        pr: QRectF = layout["price_rect"]
        if not pr.adjusted(-8.0, -8.0, 8.0, 8.0).contains(pos):
            return
        raw_anchor = self._drawing_anchor_at(pos, layout, view)
        gesture["current_pos"] = QPointF(pos)
        draft: Drawing = gesture["draft"]
        if gesture["kind"] == "create":
            anchor = self._snap_drawing_anchor(raw_anchor, pos_x=float(pos.x()), view=view) if bool(self._chart_cfg().get("drawing_snap_enabled", False)) else raw_anchor
            start: DrawingPoint = gesture["start_anchor"]
            if gesture["tool"] in ("horizontal", "text"):
                points = [DrawingPoint(start.time, anchor.price)] if gesture["tool"] == "horizontal" else [start]
            else:
                points = [start, anchor]
            draft = draft.with_points(points)
        elif gesture["kind"] == "move":
            start = gesture["start_anchor"]
            draft = gesture["original"].translated(raw_anchor.time - start.time, raw_anchor.price - start.price)
            draft = self._snap_drawing(draft)
        else:
            original: Drawing = gesture["original"]
            anchor = self._snap_drawing_anchor(raw_anchor, original.snap_anchor, pos_x=float(pos.x()), view=view) if (
                bool(self._chart_cfg().get("drawing_snap_enabled", False)) or original.snap_anchor
            ) else raw_anchor
            points = [DrawingPoint(point.time, point.price) for point in original.points]
            index = int(gesture.get("handle_index") or 0)
            if 0 <= index < len(points):
                points[index] = anchor
            draft = original.with_points(points)
        gesture["draft"] = draft
        self._hover_pos = QPointF(pos)
        self.update()

    def _finish_drawing_gesture(self, pos: Optional[QPointF] = None) -> None:
        gesture = self._drawing_gesture
        if not isinstance(gesture, dict):
            return
        if pos is not None:
            self._update_drawing_gesture(QPointF(pos))
        gesture = self._drawing_gesture or gesture
        draft = gesture.get("draft")
        kind = str(gesture.get("kind") or "")
        self._drawing_gesture = None
        self._drawing_base_hidden_id = None
        self._base_cache_key = None
        if not isinstance(draft, Drawing):
            self.update()
            return
        created_text: Optional[Drawing] = None
        if kind == "create":
            start_pos: QPointF = gesture.get("start_pos", QPointF(pos or QPointF()))
            end_pos: QPointF = gesture.get("current_pos", start_pos)
            distance = math.hypot(float(end_pos.x()) - float(start_pos.x()), float(end_pos.y()) - float(start_pos.y()))
            too_small = draft.kind not in ("horizontal", "text") and distance < 4.0
            if not too_small:
                self._drawing_store.add(draft)
                self._persist_annotations()
                if draft.kind == "text":
                    created_text = draft
                    self._drawing_tool = "select"
                    self._chart_cfg()["drawing_tool"] = "select"
                    self._sync_drawing_tool_buttons()
        elif kind in ("move", "resize"):
            original = gesture.get("original")
            changed = not isinstance(original, Drawing) or [p.to_dict() for p in original.points] != [p.to_dict() for p in draft.points]
            if changed and self._drawing_store.update(draft.id, draft):
                self._persist_annotations()
        self.setCursor(Qt.CursorShape.CrossCursor if self._drawing_tool != "select" else Qt.CursorShape.ArrowCursor)
        self._flush_drag_pending()
        self.update()
        if created_text is not None:
            self._open_text_editor(created_text)

    def _cancel_drawing_gesture(self, *, update: bool = True) -> None:
        had = self._drawing_gesture is not None or self._drawing_base_hidden_id is not None
        self._drawing_gesture = None
        self._drawing_base_hidden_id = None
        if had:
            self._base_cache_key = None
        if update and had:
            self.update()


__all__ = ["ChartDrawingMixin"]
