"""SMC / Pine 指标独立设置窗口（v5.2，参考 TradingView 指标设置页）。

* 由仪表盘旁的「⚙ 指标设置」按钮打开；独立顶层窗口（非模态，可同时看图表/改颜色）；
* 三个标签页：**输入**（按 Pine group 分组，53 个输入的 bool/int/float/string/color 控件）、
  **样式**（K 线背景染色 / K 线实体染色 Color Candles + Bullish/Bearish 颜色 + 全部绘图颜色）、
  **可见范围**（整条指标启用、绘图对象/回放说明）；
* 颜色支持透明度；默认颜色按 TradingFlow 本体主题显示，自定义颜色按所选 RGB 原样显示（绕过主题映射）；
* 应用 → ``bridge.update_ui({"chart": {"custom_indicators": ...}})`` → ``chart.apply_ui_config`` →
  发 ``changed`` / ``chart.customIndicatorsChanged``；失败不丢输入；取消不改动已应用内容；
* 「恢复默认设置」= 参考预设（SMC：内部/摆动结构、OB、EQH/EQL 开；PD 区/FVG/MTF/分形/Color Candles 关）。
"""
from __future__ import annotations

import copy
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .dialogs import _dialog_style, _footer_row, _header
from .pine_drawings import pine_harmonize_color
from .pine_drawings import _color as _pine_color
from .widgets import make_button, make_label, palette
from tradingflow.indicators import pine_engine as _pine_engine
from tradingflow.indicators.pine_presets import pine_preset_for, preset_input_values


def _color_hex(col: QColor) -> str:
    """QColor → '#RRGGBB'（alpha=255）或 '#RRGGBBAA'。"""
    if col.alpha() >= 255:
        return "#%02X%02X%02X" % (col.red(), col.green(), col.blue())
    return "#%02X%02X%02X%02X" % (col.red(), col.green(), col.blue(), col.alpha())


def _as_qcolor(value: Any) -> Optional[QColor]:
    if isinstance(value, QColor):
        return QColor(value) if value.isValid() else None
    if not isinstance(value, str) or not value.strip():
        return None
    # Pine 的 8 位 hex 是 #RRGGBBAA；Qt 的 QColor(str) 却按 #AARRGGBB 解析 → 必须用 Pine 规则解析。
    c = _pine_color(value.strip())
    return c if c.isValid() else None


class ColorControl(QWidget):
    """颜色选择控件：色块按钮 + hex/透明度文本 + ↺ 恢复主题默认。"""

    colorPicked = Signal(str)
    resetRequested = Signal()

    def __init__(self, color: QColor, ui: Optional[Dict[str, Any]], title: str = "", *, big: bool = False) -> None:
        super().__init__()
        self._ui = ui or {}
        self._title = title or "颜色"
        self._pal = palette(ui)
        self._color = QColor(color)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.swatch = QPushButton()
        self.swatch.setObjectName("pineColorSwatch")
        self.swatch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swatch.setFixedSize(48 if big else 38, 26 if big else 22)
        self.swatch.setToolTip("点击选择颜色（支持透明度；自定义颜色按所选色原样显示）")
        self.swatch.clicked.connect(self._pick)
        self.hex_label = make_label("", "muted", size=10, mono=True, ui=ui)
        self.hex_label.setMinimumWidth(104 if big else 92)
        self.hex_label.setToolTip("当前颜色（含透明度百分比）")
        self.reset_btn = make_button("↺", variant="tool", tooltip="恢复该颜色的主题默认值（清除自定义覆盖）")
        self.reset_btn.setObjectName("pineColorResetBtn")
        self.reset_btn.setFixedSize(24, 24)
        self.reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reset_btn.clicked.connect(self.resetRequested.emit)
        lay.addWidget(self.swatch)
        lay.addWidget(self.hex_label)
        lay.addWidget(self.reset_btn)
        self.set_color(color)

    def set_color(self, color: QColor) -> None:
        if not color.isValid():
            return
        self._color = QColor(color)
        r, g, b, a = color.red(), color.green(), color.blue(), color.alpha()
        # 棋盘格底 + 半透明色：用白底合成近似显示；QSS 的 rgba 可直接显示透明
        border = self._pal.get("border", "#C7D0DB")
        self.swatch.setStyleSheet(
            "QPushButton#pineColorSwatch { background-color: rgba(%d,%d,%d,%d); border: 1px solid %s; border-radius: 4px; }"
            " QPushButton#pineColorSwatch:hover { border: 2px solid %s; }"
            % (r, g, b, a, border, self._pal.get("accent", "#1F6FD6"))
        )
        self.hex_label.setText("%s · %d%%" % (_color_hex(color)[:7].upper(), int(round(a / 255.0 * 100.0))))

    def color(self) -> QColor:
        return QColor(self._color)

    def _pick(self) -> None:
        c = QColorDialog.getColor(
            self._color, self, "选择颜色 — %s" % self._title,
            QColorDialog.ColorDialogOption.ShowAlphaChannel
            | QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if c.isValid():
            self.colorPicked.emit(_color_hex(c))


class PineIndicatorSettingsDialog(QDialog):
    """Pine 指标独立设置窗口；针对完整 Pine 输入的通用控件 + SMC K 线染色增强。"""

    changed = Signal(dict)
    applied = Signal(dict)

    def __init__(
        self,
        bridge: Any,
        ui: Optional[Dict[str, Any]] = None,
        chart: Any = None,
        parent: Optional[QWidget] = None,
        spec_index: Optional[int] = None,
        spec: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._bridge = bridge
        self._ui: Dict[str, Any] = copy.deepcopy(ui if isinstance(ui, dict) else {})
        self._chart = chart
        self._spec_index = -1
        self._spec: Dict[str, Any] = {}
        self._raw_spec: Dict[str, Any] = {}
        self._inputs: List[Dict[str, Any]] = []
        self._values: List[Any] = []
        self._color_candles = False
        self._enabled = True
        self._preset: Optional[Dict[str, Any]] = None
        self._syncing = False
        self._applied_once = False
        self._value_binders: List[Tuple[int, Callable[[], None]]] = []
        self._color_widgets: Dict[int, ColorControl] = {}
        self._tbg_idx: Optional[int] = None
        self._bull_idx: Optional[int] = None
        self._bear_idx: Optional[int] = None
        self._tabs: Optional[QTabWidget] = None
        self._candle_check: Optional[QCheckBox] = None
        self._tbg_check: Optional[QCheckBox] = None
        self._enabled_check: Optional[QCheckBox] = None

        self.setObjectName("pineIndicatorSettingsDialog")
        self.setWindowTitle("指标设置 — SMC Marks" if self._is_smc_like(spec, ui) else "指标设置")
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMinimumSize(560, 620)
        self.resize(640, 820)
        self._resolve_spec(ui, spec_index, spec)
        self._init_state()
        self._build_ui()
        self._sync_widgets()
        self.setWindowTitle("指标设置 — %s" % self._indicator_name())
        self.setStyleSheet(self._style())

    # ------------------------------------------------------------------ 数据初始化
    @staticmethod
    def _is_smc_like(spec: Optional[Dict[str, Any]], ui: Optional[Dict[str, Any]]) -> bool:
        if isinstance(spec, dict):
            titles = {str(x.get("title") or "") for x in (spec.get("inputs") or []) if isinstance(x, dict)}
            if "Show SMC Glossary" in titles:
                return True
            if "SMC" in str(spec.get("name") or ""):
                return True
        return False

    def _resolve_spec(self, ui: Optional[Dict[str, Any]], spec_index: Optional[int], spec: Optional[Dict[str, Any]]) -> None:
        chart_cfg = (ui or {}).get("chart") if isinstance(ui, dict) else {}
        specs = chart_cfg.get("custom_indicators") if isinstance(chart_cfg, dict) else None
        specs = specs if isinstance(specs, list) else []
        idx = -1
        if isinstance(spec_index, int) and 0 <= spec_index < len(specs) and isinstance(specs[spec_index], dict):
            idx = spec_index
        elif isinstance(spec, dict):
            for i, it in enumerate(specs):
                if isinstance(it, dict) and spec.get("id") and it.get("id") == spec.get("id"):
                    idx = i
                    break
        if idx < 0:
            raise ValueError("未找到要设置的 Pine 指标（可能已被移除）")
        self._spec_index = idx
        self._raw_spec = copy.deepcopy(specs[idx])
        try:
            normalized = _pine_engine.normalize_pine_indicator(self._raw_spec)
        except Exception:
            normalized = None
        self._spec = normalized if isinstance(normalized, dict) else copy.deepcopy(self._raw_spec)
        self._inputs = list(self._spec.get("inputs") or [])
        if not self._inputs:
            raise ValueError("该指标没有可编辑输入")
        self._preset = pine_preset_for(self._inputs)

    def _default_values(self) -> List[Any]:
        if self._preset is not None:
            return preset_input_values(self._inputs, self._preset)
        return [None] * len(self._inputs)

    def _init_state(self) -> None:
        n = len(self._inputs)
        raw_iv = self._spec.get("input_values")
        vals = list(raw_iv) if isinstance(raw_iv, (list, tuple)) else []
        if len(vals) < n:
            vals = vals + [None] * (n - len(vals))
        vals = vals[:n]
        # 旧 SMC spec 没有 input_values：初始显示参考预设；有显式覆盖则尊重已保存值。
        if not any(v is not None for v in vals) and self._preset is not None:
            vals = preset_input_values(self._inputs, self._preset)
        self._values = vals
        self._color_candles = bool(self._spec.get("color_candles"))
        self._enabled = bool(self._spec.get("enabled", True))
        for i, inp in enumerate(self._inputs):
            title = str(inp.get("title") or "")
            typ = str(inp.get("type") or "")
            if typ == "bool" and "trend background" in title.lower():
                self._tbg_idx = i
            if typ == "color" and title.strip().lower() == "bullish trend":
                self._bull_idx = i
            if typ == "color" and title.strip().lower() == "bearish trend":
                self._bear_idx = i

    def _indicator_name(self) -> str:
        return str(self._spec.get("name") or self._raw_spec.get("name") or "Pine 指标")

    # ------------------------------------------------------------------ 主题 / 值
    def _style(self) -> str:
        p = palette(self._ui)
        extra = (
            "QTabWidget#pineSettingsTabs::pane { border: 1px solid %(bl)s; border-radius: 6px; background: %(panel)s; top: -1px; }"
            " QTabWidget#pineSettingsTabs QTabBar::tab { background: transparent; color: %(sec)s; padding: 8px 18px; margin-right: 2px;"
            " border: none; border-bottom: 2px solid transparent; font-weight: 600; }"
            " QTabWidget#pineSettingsTabs QTabBar::tab:selected { color: %(acc)s; border-bottom: 2px solid %(acc)s; }"
            " QTabWidget#pineSettingsTabs QTabBar::tab:hover { color: %(acc)s; }"
            " QFrame#pineGroupCard { background: %(panel)s; border: 1px solid %(bl)s; border-radius: 6px; }"
            " QFrame#pineKillCard { background: %(panel_alt)s; border: 1px solid %(bl)s; border-radius: 6px; }"
            " QFrame#pineRowSep { background: %(bl)s; max-height: 1px; min-height: 1px; border: none; }"
            " QPushButton#pineColorResetBtn { background: transparent; border: 1px solid transparent; border-radius: 4px; color: %(muted)s; padding: 0; }"
            " QPushButton#pineColorResetBtn:hover { border-color: %(border)s; color: %(acc)s; background: %(accent_soft)s; }"
            " QCheckBox { spacing: 6px; }"
            " QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox { min-height: 26px; border: 1px solid %(border)s; border-radius: 4px;"
            " background: %(panel)s; color: %(text)s; padding: 0 7px; selection-background-color: %(accent_soft)s; }"
            " QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid %(acc)s; }"
            " QComboBox QAbstractItemView { background: %(panel)s; color: %(text)s; selection-background-color: %(accent_soft)s; }"
            " QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }"
            " QScrollBar::handle:vertical { background: %(border)s; border-radius: 4px; min-height: 24px; }"
        ) % {
            "bl": p.get("border_light", "#E1E6EC"), "panel": p.get("panel", "#FFFFFF"),
            "panel_alt": p.get("panel_alt", "#F8FAFC"), "sec": p.get("text_secondary", "#465365"),
            "acc": p.get("accent", "#1F6FD6"), "muted": p.get("muted", "#7B8797"),
            "border": p.get("border", "#C7D0DB"), "text": p.get("text", "#1D2633"),
            "accent_soft": p.get("accent_soft", "#E4EFFF"),
        }
        return _dialog_style(self._ui, extra)

    def _raw_default(self, idx: int) -> Any:
        try:
            return self._inputs[idx].get("default")
        except Exception:
            return None

    def _effective(self, idx: int) -> Any:
        """控件应显示的值：状态覆盖 > 输入默认。"""
        if 0 <= idx < len(self._values) and self._values[idx] is not None:
            return self._values[idx]
        return self._raw_default(idx)

    def _theme_default_color(self, idx: int) -> Optional[QColor]:
        try:
            return pine_harmonize_color(self._raw_default(idx), self._ui)
        except Exception:
            return _as_qcolor(self._raw_default(idx))

    def _display_color(self, idx: int) -> QColor:
        """颜色控件显示值：自定义覆盖原样；否则显示本体主题映射后的默认色。"""
        val = self._values[idx] if 0 <= idx < len(self._values) else None
        if val is not None:
            c = _as_qcolor(val)
            if c is not None:
                return c
        td = self._theme_default_color(idx)
        return td if td is not None else QColor("#7B8797")

    def _is_color(self, idx: int) -> bool:
        try:
            return str(self._inputs[idx].get("type") or "") == "color"
        except Exception:
            return False

    def _on_value_changed(self, idx: int, value: Any) -> None:
        if self._syncing or not (0 <= idx < len(self._inputs)):
            return
        typ = str(self._inputs[idx].get("type") or "")
        if typ == "color":
            self.set_color_override(idx, value)
            return
        raw = self._raw_default(idx)
        try:
            same = (value == raw)
        except Exception:
            same = False
        self._values[idx] = None if same else value
        self._sync_widgets()
        self._set_status("已修改（尚未应用）—— 点击「应用」或「确定」保存并重绘图表。", "muted")

    def set_color_override(self, idx: int, value: Any) -> bool:
        c = _as_qcolor(value)
        if c is None or not (0 <= idx < len(self._inputs)) or not self._is_color(idx):
            return False
        base = self._theme_default_color(idx)
        if base is not None and c.rgba() == base.rgba():
            self._values[idx] = None
        else:
            self._values[idx] = _color_hex(c)
        self._sync_widgets()
        self._set_status("已修改颜色（尚未应用）—— 点击「应用」或「确定」保存并重绘图表。", "muted")
        return True

    def set_input_by_title(self, title: str, value: Any) -> bool:
        for i, inp in enumerate(self._inputs):
            if str(inp.get("title") or "") == str(title):
                if self._is_color(i):
                    return self.set_color_override(i, value)
                self._values[i] = value if value != self._raw_default(i) else None
                self._sync_widgets()
                return True
        return False

    def input_by_title(self, title: str) -> Optional[int]:
        for i, inp in enumerate(self._inputs):
            if str(inp.get("title") or "") == str(title):
                return i
        return None

    def set_color_candles(self, on: bool) -> None:
        self._color_candles = bool(on)
        self._sync_widgets()

    def set_background_coloring(self, on: bool) -> bool:
        if self._tbg_idx is None:
            return False
        self._values[self._tbg_idx] = bool(on) if bool(on) != bool(self._raw_default(self._tbg_idx)) else None
        self._sync_widgets()
        return True

    # ------------------------------------------------------------------ 构建 UI
    def _scroll_page(self) -> Tuple[QScrollArea, QVBoxLayout]:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(12, 12, 12, 14)
        lay.setSpacing(10)
        sa.setWidget(inner)
        return sa, lay

    def _card(self, object_name: str = "pineGroupCard") -> Tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName(object_name)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(13, 10, 13, 11)
        lay.setSpacing(6)
        return card, lay

    def _control_tooltip(self, idx: int, title: str) -> str:
        inp = self._inputs[idx]
        loc = self._values[idx] if idx < len(self._values) else None
        lines = [title]
        tip = str(inp.get("tooltip") or "").strip()
        if tip:
            lines.append(tip)
        lines.append("脚本默认：" + str(inp.get("default")))
        if loc is not None:
            lines.append("当前覆盖：" + str(loc))
        return "\n".join(lines)

    def _bind(self, idx: int, sync: Callable[[], None]) -> None:
        self._value_binders.append((idx, sync))

    def _make_input_control(self, idx: int) -> QWidget:
        inp = self._inputs[idx]
        typ = str(inp.get("type") or "")
        title = str(inp.get("title") or "")
        tip = self._control_tooltip(idx, title)
        if typ == "bool":
            cb = QCheckBox()
            cb.setObjectName("pineInputBool_%d" % idx)
            cb.setToolTip(tip)
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.toggled.connect(lambda checked, i=idx: self._on_value_changed(i, bool(checked)))
            self._bind(idx, lambda c=cb, i=idx: c.setChecked(bool(self._effective(i))))
            return cb
        if typ == "int":
            sb = QSpinBox()
            sb.setObjectName("pineInputInt_%d" % idx)
            sb.setMinimumWidth(130)
            sb.setToolTip(tip)
            try:
                mn = int(inp.get("min")) if inp.get("min") is not None else -999999
                mx = int(inp.get("max")) if inp.get("max") is not None else max(9999, int(inp.get("default") or 0) * 10)
                sb.setRange(max(-999999, mn), min(999999, mx))
            except Exception:
                sb.setRange(-999999, 999999)
            try:
                st = int(inp.get("step")) if inp.get("step") is not None else 1
                sb.setSingleStep(max(1, st))
            except Exception:
                sb.setSingleStep(1)
            sb.valueChanged.connect(lambda v, i=idx: self._on_value_changed(i, int(v)))
            self._bind(idx, lambda s=sb, i=idx: s.setValue(self._as_int(self._effective(i), s)))
            return sb
        if typ == "float":
            ds = QDoubleSpinBox()
            ds.setObjectName("pineInputFloat_%d" % idx)
            ds.setMinimumWidth(140)
            ds.setToolTip(tip)
            try:
                mn = float(inp.get("min")) if inp.get("min") is not None else -999999.0
                mx = float(inp.get("max")) if inp.get("max") is not None else max(9999.0, float(inp.get("default") or 0) * 10.0)
                ds.setRange(max(-999999.0, mn), min(999999.0, mx))
            except Exception:
                ds.setRange(-999999.0, 999999.0)
            try:
                st = float(inp.get("step")) if inp.get("step") is not None else 0.05
                ds.setSingleStep(max(0.001, st))
            except Exception:
                ds.setSingleStep(0.05)
            ds.setDecimals(2)
            ds.valueChanged.connect(lambda v, i=idx: self._on_value_changed(i, round(float(v), 6)))
            self._bind(idx, lambda s=ds, i=idx: s.setValue(self._as_float(self._effective(i), s)))
            return ds
        if typ == "string":
            opts = inp.get("options") if isinstance(inp.get("options"), list) else None
            if opts:
                cb = QComboBox()
                cb.setObjectName("pineInputCombo_%d" % idx)
                cb.setMinimumWidth(156)
                cb.setToolTip(tip)
                cb.addItems([str(x) for x in opts])
                cb.currentTextChanged.connect(lambda v, i=idx: self._on_value_changed(i, str(v)))
                self._bind(idx, lambda c=cb, i=idx: c.setCurrentText(str(self._effective(i) if self._effective(i) is not None else "")))
                return cb
            le = QLineEdit()
            le.setObjectName("pineInputText_%d" % idx)
            le.setMinimumWidth(180)
            le.setToolTip(tip)
            le.editingFinished.connect(lambda i=idx, w=le: self._on_value_changed(i, w.text()))
            self._bind(idx, lambda w=le, i=idx: w.setText(str(self._effective(i) if self._effective(i) is not None else "")))
            return le
        if typ == "color":
            cc = ColorControl(self._display_color(idx), self._ui, title)
            cc.setObjectName("pineColorControl_%d" % idx)
            cc.colorPicked.connect(lambda hx, i=idx: self.set_color_override(i, hx))
            cc.resetRequested.connect(lambda i=idx: self._reset_color(i))
            self._color_widgets[idx] = cc
            self._bind(idx, lambda w=cc, i=idx: w.set_color(self._display_color(i)))
            return cc
        lb = make_label(str(self._effective(idx)), "muted", size=11, ui=self._ui)
        return lb

    @staticmethod
    def _as_int(value: Any, sb: QSpinBox) -> int:
        try:
            return max(sb.minimum(), min(sb.maximum(), int(value)))
        except Exception:
            return sb.minimum()

    @staticmethod
    def _as_float(value: Any, ds: QDoubleSpinBox) -> float:
        try:
            return max(ds.minimum(), min(ds.maximum(), float(value)))
        except Exception:
            return ds.minimum()

    def _build_inputs_tab(self) -> QWidget:
        sa, lay = self._scroll_page()
        groups: "OrderedDict[str, List[int]]" = OrderedDict()
        for i, inp in enumerate(self._inputs):
            g = str(inp.get("group") or "其他 / 通用")
            groups.setdefault(g, []).append(i)
        lay.addWidget(make_label(
            "输入 — 按 Pine group 分组；修改后点击底部「应用」实时联动图表（或「确定」保存并关闭）。",
            "muted", size=10, wrap=True, ui=self._ui,
        ))
        for gname, idxs in groups.items():
            card, cl = self._card("pineGroupCard")
            cl.addWidget(make_label(str(gname).upper(), "muted", size=10, bold=True, ui=self._ui))
            for j, idx in enumerate(idxs):
                inp = self._inputs[idx]
                title = str(inp.get("title") or "")
                row = QWidget()
                h = QHBoxLayout(row)
                h.setContentsMargins(0, 2, 0, 2)
                h.setSpacing(10)
                lb = make_label(title, "secondary", size=11, ui=self._ui)
                lb.setMinimumWidth(215)
                lb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                lb.setToolTip(self._control_tooltip(idx, title))
                h.addWidget(lb, 1)
                ctl = self._make_input_control(idx)
                h.addWidget(ctl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                cl.addWidget(row)
                if j < len(idxs) - 1:
                    sep = QFrame()
                    sep.setObjectName("pineRowSep")
                    sep.setFixedHeight(1)
                    sep.setStyleSheet("background: %s;" % palette(self._ui).get("border_light", "#E1E6EC"))
                    cl.addWidget(sep)
            lay.addWidget(card)
        lay.addStretch(1)
        return sa

    def _color_row(self, idx: int, label_text: Optional[str] = None, *, big: bool = False) -> QWidget:
        inp = self._inputs[idx]
        title = label_text or str(inp.get("title") or "")
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 2, 0, 2)
        h.setSpacing(10)
        lb = make_label(title, "secondary", size=11, ui=self._ui)
        lb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lb.setToolTip(self._control_tooltip(idx, str(inp.get("title") or "")))
        h.addWidget(lb, 1)
        ctl = self._make_input_control(idx)
        # _make_input_control 已创建 ColorControl 并登记；直接复用
        h.addWidget(ctl, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return row

    def _build_style_tab(self) -> QWidget:
        sa, lay = self._scroll_page()
        # ---- K线染色卡片
        card, cl = self._card("pineKillCard")
        cl.addWidget(make_label("K线染色（Color Candles）", "secondary", size=12, bold=True, ui=self._ui))
        desc = (
            "SMC 源码只提供趋势背景「Confirmed Swing Trend Background」（bgcolor），没有 barcolor；"
            "下方「K线实体染色」是 TradingFlow 的应用级选项（不修改 Pine 源码）：开启后用同一组 "
            "Bullish / Bearish Trend 颜色给蜡烛实体与影线着色。默认开关与参考设置页一致：背景与实体染色均关闭。"
        )
        d = make_label(desc, "muted", size=10, wrap=True, ui=self._ui)
        cl.addWidget(d)
        # 背景染色开关 = SMC 输入 Confirmed Swing Trend Background
        if self._tbg_idx is not None:
            tb = QCheckBox()
            tb.setObjectName("pineSettingsBgColoring")
            tb.setToolTip("SMC：Confirmed Swing Trend Background（bgcolor）——开启后在 K 线背景叠加趋势色")
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.toggled.connect(lambda checked: self._on_value_changed(self._tbg_idx, bool(checked)))
            self._bind(self._tbg_idx, lambda c=tb, i=self._tbg_idx: c.setChecked(bool(self._effective(i))))
            self._tbg_check = tb
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 3, 0, 3)
            h.addWidget(tb)
            h.addWidget(make_label("K线背景染色（SMC：Confirmed Swing Trend Background）", "secondary", size=11, ui=self._ui), 1)
            cl.addWidget(row)
        cc = QCheckBox()
        cc.setObjectName("pineSettingsCandleColoring")
        cc.setToolTip("应用级 Color Candles：使用趋势背景同源的 Bullish / Bearish Trend 颜色给 K 线实体与影线着色")
        cc.setCursor(Qt.CursorShape.PointingHandCursor)
        cc.toggled.connect(lambda checked: self.set_color_candles(bool(checked)))
        self._candle_check = cc
        self._bind(-1, lambda c=cc: c.setChecked(bool(self._color_candles)))
        rowc = QWidget()
        hc = QHBoxLayout(rowc)
        hc.setContentsMargins(0, 3, 0, 3)
        hc.addWidget(cc)
        hc.addWidget(make_label("K线实体染色（Color Candles · 应用级）", "secondary", size=11, ui=self._ui), 1)
        tip = make_label("默认关闭（参考图 Color Candles 未勾选）", "muted", size=10, ui=self._ui)
        hc.addWidget(tip)
        cl.addWidget(rowc)
        for idx, lbl in ((self._bull_idx, "上涨趋势色 · Bullish Trend"), (self._bear_idx, "下跌趋势色 · Bearish Trend")):
            if idx is None:
                continue
            w = self._color_row(idx, lbl, big=True)
            cl.addWidget(w)
        cl.addWidget(make_label(
            "颜色选择支持透明度（↺ 恢复为主题默认色）；自定义颜色按所选 RGB 原样显示，不再被本体主题映射覆盖。"
            "背景色默认透明度约 8% / 区域约 20%，建议保持较低透明度。",
            "muted", size=10, wrap=True, ui=self._ui,
        ))
        lay.addWidget(card)
        # ---- 其余颜色
        rest = [i for i, inp in enumerate(self._inputs) if str(inp.get("type") or "") == "color" and i not in (self._bull_idx, self._bear_idx)]
        lay.addWidget(make_label("其他绘图颜色（%d 项）" % len(rest), "secondary", size=12, bold=True, ui=self._ui))
        groups: "OrderedDict[str, List[int]]" = OrderedDict()
        for i in rest:
            groups.setdefault(str(self._inputs[i].get("group") or "其他 / 通用"), []).append(i)
        for gname, idxs in groups.items():
            card, cl = self._card("pineGroupCard")
            cl.addWidget(make_label(str(gname).upper(), "muted", size=10, bold=True, ui=self._ui))
            for j, idx in enumerate(idxs):
                cl.addWidget(self._color_row(idx))
                if j < len(idxs) - 1:
                    sep = QFrame()
                    sep.setFixedHeight(1)
                    sep.setStyleSheet("background: %s;" % palette(self._ui).get("border_light", "#E1E6EC"))
                    cl.addWidget(sep)
            lay.addWidget(card)
        lay.addStretch(1)
        return sa

    def _build_visibility_tab(self) -> QWidget:
        sa, lay = self._scroll_page()
        card, cl = self._card("pineKillCard")
        cl.addWidget(make_label("图表可见性", "secondary", size=12, bold=True, ui=self._ui))
        ec = QCheckBox()
        ec.setObjectName("pineSettingsEnabled")
        ec.setCursor(Qt.CursorShape.PointingHandCursor)
        ec.toggled.connect(lambda checked: self._set_enabled(bool(checked)))
        self._enabled_check = ec
        self._bind(-2, lambda c=ec: c.setChecked(bool(self._enabled)))
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 2, 0, 2)
        h.addWidget(ec)
        h.addWidget(make_label("在图表上显示此指标（enabled）", "secondary", size=11, ui=self._ui), 1)
        cl.addWidget(row)
        cl.addWidget(make_label("关闭后整条指标不参与图表绘制（配置仍保留，可随时重新启用）；SMC 的逐项显示开关"
                                "（Show HH/HL… / Show Order Blocks / Show Equal Highs / Lows 等）位于「输入」页。",
                                "muted", size=10, wrap=True, ui=self._ui))
        lay.addWidget(card)
        card2, cl2 = self._card("pineGroupCard")
        cl2.addWidget(make_label("当前指标信息", "secondary", size=12, bold=True, ui=self._ui))
        kinds = self._spec.get("drawing_kinds") or self._raw_spec.get("drawing_kinds") or []
        info = [
            ("指标", self._indicator_name()),
            ("引擎 / 类型", "Pine Script v6 · %s" % ("主图叠加" if str(self._spec.get("kind") or "overlay") == "overlay" else str(self._spec.get("kind") or ""))),
            ("输入数量", "%d 个（bool / int / float / string / color）" % len(self._inputs)),
            ("绘图对象", " / ".join(str(k) for k in kinds) if kinds else "plot 序列"),
            ("可见范围", "当前图表可见区间；回放时按进度重算并按预热裁剪（不显示未来）"),
            ("配色", "默认同步 TradingFlow 本体主题；自定义颜色按所选值显示；颜色映射不影响引擎数据"),
            ("K线实体染色", "在「样式」页设置（Color Candles，默认关闭）；背景染色由 Confirmed Swing Trend Background 控制"),
        ]
        for k, v in info:
            r = QWidget()
            h = QHBoxLayout(r)
            h.setContentsMargins(0, 1, 0, 1)
            kk = make_label(k, "muted", size=10, ui=self._ui)
            kk.setFixedWidth(92)
            vv = make_label(v, "secondary", size=11, wrap=True, ui=self._ui)
            vv.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            h.addWidget(kk)
            h.addWidget(vv, 1)
            cl2.addWidget(r)
        lay.addWidget(card2)
        lay.addStretch(1)
        return sa

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(9)
        root.addWidget(_header(
            "%s · 指标设置" % self._indicator_name(),
            "Pine Script v6 · 主图叠加 · %d 个输入 · 独立设置窗口 · 应用后实时联动图表" % len(self._inputs),
            "info", self._ui,
        ))
        tabs = QTabWidget()
        tabs.setObjectName("pineSettingsTabs")
        tabs.setDocumentMode(True)
        tabs.addTab(self._build_inputs_tab(), "输入")
        tabs.addTab(self._build_style_tab(), "样式")
        tabs.addTab(self._build_visibility_tab(), "可见范围")
        self._tabs = tabs
        root.addWidget(tabs, 1)
        self.status_label = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        self.status_label.setObjectName("pineSettingsStatus")
        root.addWidget(self.status_label)
        row = _footer_row()
        self.reset_btn = make_button("恢复默认设置", tooltip="重置为参考默认开关（SMC 参考预设）与默认颜色；点击「应用」后生效")
        self.reset_btn.setObjectName("pineSettingsResetBtn")
        self.reset_btn.clicked.connect(self._on_reset)
        row.addWidget(self.reset_btn)
        row.addStretch(1)
        self.cancel_btn = make_button("取消", tooltip="关闭且不改动已保存/已应用的设置")
        self.cancel_btn.setObjectName("pineSettingsCancelBtn")
        self.cancel_btn.clicked.connect(self.reject)
        self.apply_btn = make_button("应用", tooltip="保存到 ui.chart.custom_indicators 并即时重绘（窗口保持打开）")
        self.apply_btn.setObjectName("pineSettingsApplyBtn")
        self.apply_btn.clicked.connect(lambda: self._apply(close=False))
        self.ok_btn = make_button("确定", variant="primary", tooltip="保存并重绘后关闭窗口")
        self.ok_btn.setObjectName("pineSettingsOkBtn")
        self.ok_btn.clicked.connect(lambda: self._apply(close=True))
        row.addWidget(self.cancel_btn)
        row.addWidget(self.apply_btn)
        row.addWidget(self.ok_btn)
        root.addLayout(row)
        self._select_tab("输入")

    def _select_tab(self, name: str) -> None:
        if self._tabs is None:
            return
        for i in range(self._tabs.count()):
            if self._tabs.tabText(i) == name:
                self._tabs.setCurrentIndex(i)
                return

    def _sync_widgets(self) -> None:
        old = self._syncing
        self._syncing = True
        try:
            for idx, fn in self._value_binders:
                try:
                    fn()
                except Exception:
                    continue
            for idx, w in self._color_widgets.items():
                try:
                    w.set_color(self._display_color(idx))
                except Exception:
                    continue
        finally:
            self._syncing = old

    def _reset_color(self, idx: int) -> None:
        if 0 <= idx < len(self._values):
            self._values[idx] = None
            self._sync_widgets()
            self._set_status("已恢复该颜色的主题默认值（尚未应用）。", "muted")

    def _set_enabled(self, on: bool) -> None:
        if self._syncing:
            return
        self._enabled = bool(on)
        self._set_status("已修改可见性（尚未应用）。", "muted")

    def _on_reset(self) -> None:
        self._values = list(self._default_values())
        self._color_candles = bool(self._preset.get("color_candles", False)) if isinstance(self._preset, dict) else False
        self._enabled = True
        self._sync_widgets()
        if self._preset is not None:
            self._set_status("已恢复参考默认开关（内部/摆动结构、OB、EQH/EQL 开；PD 区/FVG/MTF/分形/Color Candles 关；颜色随本体主题）—— 点击「应用」生效。", "muted")
        else:
            self._set_status("已恢复脚本默认设置 —— 点击「应用」生效。", "muted")

    def _set_status(self, text: str, tone: str = "muted") -> None:
        p = palette(self._ui)
        color = {"up": p.get("up"), "down": p.get("down"), "warning": p.get("warning")}.get(tone) or p.get("muted", "#7B8797")
        self.status_label.setStyleSheet("color: %s; background: transparent;" % color)
        self.status_label.setText(text)

    # ------------------------------------------------------------------ 应用 / 持久化
    def _collect(self) -> Tuple[List[Any], bool, bool]:
        n = len(self._inputs)
        iv = [None] * n
        for i in range(n):
            v = self._values[i] if i < len(self._values) else None
            if v is not None:
                iv[i] = v
        return iv, bool(self._color_candles), bool(self._enabled)

    def _apply(self, close: bool = False) -> bool:
        try:
            iv, cc, enabled = self._collect()
            specs = [copy.deepcopy(s) for s in (((self._ui.get("chart") or {}).get("custom_indicators")) or []) if isinstance(s, dict)]
            if not (0 <= self._spec_index < len(specs)):
                self._set_status("应用失败：指标已不在配置中。", "down")
                return False
            spec = specs[self._spec_index]
            if any(v is not None for v in iv):
                spec["input_values"] = copy.deepcopy(iv)
            else:
                spec.pop("input_values", None)
            if cc:
                spec["color_candles"] = True
            else:
                spec.pop("color_candles", None)
            spec["enabled"] = bool(enabled)
            # 顺手补全参照元数据（分组/说明）；不修改 pine_code / id / name
            if self._inputs:
                spec["inputs"] = copy.deepcopy(self._inputs)
            try:
                saved = self._bridge.update_ui({"chart": {"custom_indicators": copy.deepcopy(specs)}})
            except Exception as exc:
                self._set_status("保存失败：%s（设置未写入）" % (str(exc) or "写入失败"), "down")
                return False
            merged: Dict[str, Any]
            if isinstance(saved, dict) and saved:
                merged = copy.deepcopy(self._ui)
                merged.update(saved)
            else:
                merged = copy.deepcopy(self._ui)
            ch = dict(merged.get("chart") or {})
            ch["custom_indicators"] = copy.deepcopy(specs)
            merged["chart"] = ch
            self._ui = merged
            try:
                if self._chart is not None:
                    self._chart.apply_ui_config(self._ui)
            except Exception as exc:
                self._set_status("已保存，但应用到图表失败：%s" % (str(exc) or "重绘失败"), "down")
                return False
            self._raw_spec = copy.deepcopy(spec)
            self._applied_once = True
            n_colors = sum(1 for i in range(len(self._inputs)) if self._is_color(i) and self._values[i] is not None)
            n_ov = sum(1 for v in iv if v is not None)
            self._set_status(
                "已应用并保存 · %s（覆盖 %d 项 · 自定义颜色 %d 项 · K线实体染色 %s）" % (
                    self._indicator_name(), n_ov, n_colors, "开" if cc else "关"),
                "up",
            )
            try:
                self.changed.emit(copy.deepcopy(self._ui))
                self.applied.emit(copy.deepcopy(self._ui))
                sig = getattr(self._chart, "customIndicatorsChanged", None)
                if sig is not None:
                    try:
                        sig.emit(copy.deepcopy(self._ui))
                    except Exception:
                        pass
            except Exception:
                pass
            if close:
                self.accept()
            return True
        except Exception as exc:
            self._set_status("应用失败：%s" % (str(exc) or "未知错误"), "down")
            return False

    def apply_changes(self) -> bool:
        """测试 / 联动入口：等同点击「应用」。"""
        return self._apply(close=False)

    def restore_reference_defaults(self) -> None:
        self._on_reset()


__all__ = ["PineIndicatorSettingsDialog", "ColorControl"]
