"""底部 Dock：策略因子页。"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .widgets import (
    EmptyState,
    clear_layout,
    display_symbol,
    fmt_num,
    fmt_time,
    hline,
    make_badge,
    make_button,
    make_label,
    palette,
    set_badge,
    shorten,
    to_float,
)


# ===========================================================================
# 策略因子页
# ===========================================================================
_OP_TEXT = {"<=": "≤", ">=": "≥", "==": "=", "!=": "≠", ">": ">", "<": "<", "cross_above": "上穿", "cross_below": "下穿"}


def _short_factor_name(name: Any) -> str:
    s = str(name or "")
    s = re.sub(r"\([^)]*\)", "", s).strip()
    return s or str(name or "—")


def _fmt_param_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return ("%g" % v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt_param_value(x) for x in v) + "]"
    return str(v)


def _fmt_params(params: Any) -> str:
    if not isinstance(params, dict) or not params:
        return "默认参数"
    parts = []
    for k, v in params.items():
        parts.append("%s=%s" % (k, _fmt_param_value(v)))
    return ", ".join(parts)


def _elide_for_label(label: QLabel, text: str, *, min_width: int = 36) -> str:
    """按控件实际宽度做像素级省略（带 …），避免 Ignored 策略下的硬裁剪。"""
    try:
        w = label.width()
        if w < 20:
            w = 150
        fm = QFontMetrics(label.font())
        return fm.elidedText(str(text), Qt.TextElideMode.ElideRight, max(min_width, w - 2))
    except Exception:
        return str(text)


def _wrap_fit_text(label: QLabel, text: str, max_height: int) -> str:
    """在固定最大高度内按词换行，超出时截断并加 …（保留 tooltip 全文）。"""
    try:
        w = label.width()
        if w < 30:
            w = 220
        fm = QFontMetrics(label.font())
        src = str(text or "")
        if not src:
            return ""
        for n in range(len(src), 0, -1):
            cand = src[:n].rstrip()
            suffix = "…" if n < len(src) else ""
            rect = fm.boundingRect(0, 0, max(40, w - 2), 2000, int(Qt.TextFlag.TextWordWrap), cand + suffix)
            if rect.height() <= max_height:
                return cand + suffix
        return src[:8] + "…"
    except Exception:
        return str(text)


def _paint_elided(painter: QPainter, rect: QRectF, text: str, flags: int) -> None:
    """自绘表格单元也使用像素级省略，避免窄栏时文字互相覆盖。"""
    try:
        painter.drawText(rect, flags, painter.fontMetrics().elidedText(str(text), Qt.TextElideMode.ElideRight, max(10, int(rect.width()) - 2)))
    except Exception:
        painter.drawText(rect, flags, str(text))


class StrategyPage(QWidget):
    openStudioRequested = Signal()
    runBacktestRequested = Signal()

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._scheme: Optional[Dict[str, Any]] = None
        self._boot: Dict[str, Any] = {}
        self._snap: Dict[str, Any] = {}
        self._last_signal_sig: Any = None
        self._symbol_names: Dict[str, str] = {}
        self._factor_labels: List[Dict[str, Any]] = []
        self._logic_labels: List[Tuple[QLabel, str]] = []
        self._latest_full = ""
        self._desc_full = ""
        self._meta_full = ""
        self._narrow: Optional[bool] = None
        self._tag_badges: List[QLabel] = []
        self._tag_extra: Optional[QLabel] = None
        self._tag_extra_count = 0

        p = palette(self._ui)
        self.setStyleSheet(
            """
QWidget#strategyPage { background: %(panel)s; }
QFrame#strategyCard { background: %(panel_alt)s; border: 1px solid %(border_light)s; border-radius: 3px; }
QFrame#factorRow { background: transparent; border: none; border-bottom: 1px solid %(border_light)s; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
""" % p
        )
        self.setObjectName("strategyPage")
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 7, 10, 7)
        root.setSpacing(9)
        self.setMinimumWidth(0)
        root.addWidget(self._build_scheme_card(), 34)
        root.addWidget(self._build_factor_card(), 33)
        root.addWidget(self._build_signal_card(), 33)

    # ------------------------------------------------------------------ 卡片 1
    def _card(self, name: str) -> Tuple[QFrame, QVBoxLayout]:
        f = QFrame()
        f.setObjectName(name)
        f.setMinimumWidth(0)
        lay = QVBoxLayout(f)
        lay.setContentsMargins(9, 6, 9, 6)
        lay.setSpacing(4)
        return f, lay

    def _build_scheme_card(self) -> QFrame:
        card, lay = self._card("strategyCard")
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(5)
        eyebrow = make_label("当前方案", "eyebrow", size=9, ui=self._ui)
        top.addWidget(eyebrow)
        self.scheme_active_badge = make_badge("ACTIVE", "badge-blue")
        top.addWidget(self.scheme_active_badge)
        top.addStretch(1)
        self.scheme_tf_badge = make_badge("—", "badge")
        top.addWidget(self.scheme_tf_badge)
        lay.addLayout(top)

        self.scheme_name = make_label("尚未选择方案", "h2", size=13, bold=True, ui=self._ui)
        self.scheme_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.scheme_name.setMinimumWidth(0)
        lay.addWidget(self.scheme_name)
        self.scheme_desc = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        self.scheme_desc.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.scheme_desc.setMinimumWidth(0)
        self.scheme_desc.setMaximumHeight(31)
        lay.addWidget(self.scheme_desc)

        self.tags_row = QHBoxLayout()
        self.tags_row.setSpacing(4)
        self.tags_row.setContentsMargins(0, 0, 0, 0)
        self.tags_row.addStretch(1)
        lay.addLayout(self.tags_row)

        self.scheme_meta = make_label("", "secondary", size=10, ui=self._ui)
        self.scheme_meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.scheme_meta.setMinimumWidth(0)
        lay.addWidget(self.scheme_meta)
        lay.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.studio_btn = make_button("策略工坊", tooltip="打开策略工坊（G）")
        self.studio_btn.setFont(_theme.font(10, True, False, self._ui))
        self.studio_btn.clicked.connect(self.openStudioRequested.emit)
        self.backtest_btn = make_button("运行回测", variant="primary", tooltip="按当前方案运行回测并切换到「回测报告」")
        self.backtest_btn.setFont(_theme.font(10, True, False, self._ui))
        self.backtest_btn.clicked.connect(self.runBacktestRequested.emit)
        btn_row.addWidget(self.studio_btn, 1)
        btn_row.addWidget(self.backtest_btn, 1)
        lay.addLayout(btn_row)
        return card

    # ------------------------------------------------------------------ 卡片 2
    def _build_factor_card(self) -> QFrame:
        card, lay = self._card("strategyCard")
        top = QHBoxLayout()
        top.setSpacing(5)
        top.addWidget(make_label("因子矩阵", "h2", size=12, bold=True, ui=self._ui))
        top.addStretch(1)
        self.factor_count = make_label("", "muted", size=9, ui=self._ui)
        top.addWidget(self.factor_count)
        lay.addLayout(top)

        self.factor_scroll = QScrollArea()
        self.factor_scroll.setWidgetResizable(True)
        self.factor_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.factor_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.factor_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner = QWidget()
        self.factor_rows_layout = QVBoxLayout(inner)
        self.factor_rows_layout.setContentsMargins(0, 0, 2, 0)
        self.factor_rows_layout.setSpacing(0)
        self.factor_rows_layout.addStretch(1)
        self.factor_scroll.setWidget(inner)
        lay.addWidget(self.factor_scroll, 1)
        return card

    # ------------------------------------------------------------------ 卡片 3
    def _build_signal_card(self) -> QFrame:
        card, lay = self._card("strategyCard")
        top = QHBoxLayout()
        top.setSpacing(5)
        top.addWidget(make_label("信号逻辑", "h2", size=12, bold=True, ui=self._ui))
        top.addStretch(1)
        self.logic_hint = make_label("ALL / ANY", "muted", size=9, ui=self._ui)
        top.addWidget(self.logic_hint)
        lay.addLayout(top)

        self.logic_box = QVBoxLayout()
        self.logic_box.setContentsMargins(0, 0, 0, 0)
        self.logic_box.setSpacing(2)
        lay.addLayout(self.logic_box)

        lay.addWidget(hline(card))
        latest_head = QHBoxLayout()
        latest_head.setSpacing(5)
        latest_head.addWidget(make_label("最新信号", "eyebrow", size=9, ui=self._ui))
        latest_head.addStretch(1)
        self.latest_time = make_label("", "muted", size=9, mono=True, ui=self._ui)
        self.latest_time.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.latest_time.setMinimumWidth(0)
        latest_head.addWidget(self.latest_time)
        lay.addLayout(latest_head)

        line1 = QHBoxLayout()
        line1.setSpacing(5)
        self.latest_action_badge = make_badge("监听中", "badge-blue")
        line1.addWidget(self.latest_action_badge)
        self.latest_symbol = make_label("等待信号", "secondary", size=11, bold=True, mono=True, ui=self._ui)
        self.latest_symbol.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.latest_symbol.setMinimumWidth(0)
        line1.addWidget(self.latest_symbol, 1)
        lay.addLayout(line1)
        self.latest_reason = make_label("策略线程评估最新已收盘 K 线；触发后在此显示。", "muted", size=9, ui=self._ui)
        self.latest_reason.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.latest_reason.setMinimumWidth(0)
        lay.addWidget(self.latest_reason)
        lay.addStretch(1)
        return card

    # ------------------------------------------------------------------ 数据
    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        p = palette(self._ui)
        self.setStyleSheet(
            """
QWidget#strategyPage { background: %(panel)s; }
QFrame#strategyCard { background: %(panel_alt)s; border: 1px solid %(border_light)s; border-radius: 3px; }
QFrame#factorRow { background: transparent; border: none; border-bottom: 1px solid %(border_light)s; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
""" % p
        )

    def set_bootstrap(self, bootstrap: Optional[Dict[str, Any]]) -> None:
        boot = bootstrap if isinstance(bootstrap, dict) else {}
        self._boot = boot
        names: Dict[str, str] = {}
        for row in boot.get("symbols") or []:
            if isinstance(row, dict) and row.get("symbol"):
                names[str(row["symbol"])] = display_symbol(row["symbol"], row)
        self._symbol_names = names
        self._last_signal_sig = None
        if self._scheme is None and isinstance(boot.get("active_scheme"), dict):
            self.set_scheme(boot.get("active_scheme"))
        else:
            self._apply_latest_signal(self._snap)

    def set_scheme(self, scheme: Optional[Dict[str, Any]]) -> None:
        self._scheme = dict(scheme) if isinstance(scheme, dict) else None
        self._render_scheme()
        self._render_factors()
        self._render_logic()

    def set_snapshot(self, snapshot: Optional[Dict[str, Any]]) -> None:
        self._snap = snapshot if isinstance(snapshot, dict) else {}
        self._apply_latest_signal(self._snap)

    def _render_scheme(self) -> None:
        s = self._scheme
        if not s:
            self.scheme_name.setText("尚未选择方案")
            self.scheme_name.setToolTip("")
            self.scheme_desc.setText("打开策略工坊创建方案，或从方案库中设为当前方案。")
            self._desc_full = "打开策略工坊创建方案，或从方案库中设为当前方案。"
            self.scheme_tf_badge.setText("—")
            self.scheme_meta.setText("")
            self._meta_full = ""
            self._clear_tags()
            self.scheme_active_badge.setVisible(False)
            self._refit_texts()
            return
        self.scheme_active_badge.setVisible(True)
        full_name = str(s.get("name") or s.get("id") or "未命名方案")
        self.scheme_name.setText(shorten(full_name, 24))
        self.scheme_name.setToolTip(full_name)
        desc = str(s.get("description") or "（暂无描述）")
        self._desc_full = desc
        self.scheme_desc.setText(shorten(desc, 82))
        self.scheme_desc.setToolTip(desc)
        tf = str(s.get("timeframe") or "—")
        self.scheme_tf_badge.setText(tf)
        factors = s.get("factors") if isinstance(s.get("factors"), list) else []
        symbols = s.get("symbols") if isinstance(s.get("symbols"), list) else []
        enabled_n = len([f for f in factors if isinstance(f, dict) and f.get("enabled", True)])
        self._meta_full = "%s · %d 标的 · %d 因子" % (tf, len(symbols), len(factors))
        self.scheme_meta.setText(self._meta_full)
        self.scheme_meta.setToolTip("周期 %s · 标的 %d 个 · 因子 %d 个（启用 %d）" % (tf, len(symbols), len(factors), enabled_n))
        self._set_tags(s.get("tags") if isinstance(s.get("tags"), list) else [])
        self._refit_texts()

    def _clear_tags(self) -> None:
        while self.tags_row.count():
            it = self.tags_row.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._tag_badges = []
        self._tag_extra = None

    def _set_tags(self, tags: Sequence[Any]) -> None:
        self._clear_tags()
        shown = [str(t) for t in tags if str(t).strip()][:3]
        total = len([t for t in tags if str(t).strip()])
        for t in shown:
            b = make_badge(t, "badge")
            b.setFont(_theme.font(9, False, False, self._ui))
            self.tags_row.addWidget(b)
            self._tag_badges.append(b)
        self._tag_extra = make_badge("+%d" % max(0, total - len(shown)), "badge")
        self._tag_extra_count = max(0, total - len(shown))
        self._tag_extra.setFont(_theme.font(9, False, False, self._ui))
        self._tag_extra.setVisible(total > len(shown))
        self.tags_row.addWidget(self._tag_extra)
        self.tags_row.addStretch(1)

    def _render_factors(self) -> None:
        clear_layout(self.factor_rows_layout)
        self._factor_labels = []
        s = self._scheme or {}
        factors = [f for f in (s.get("factors") or []) if isinstance(f, dict)]
        enabled = [f for f in factors if f.get("enabled", True)]
        self.factor_count.setText(("%d / %d 启用" % (len(enabled), len(factors))) if factors else "0 项")
        if not factors:
            self.factor_rows_layout.addWidget(EmptyState("尚未配置因子", "打开策略工坊添加因子并设置参数。", compact=True, glyph="◇", ui=self._ui))
            return
        for i, f in enumerate(factors):
            row = QFrame()
            row.setObjectName("factorRow")
            row.setMinimumHeight(27)
            row.setMaximumHeight(27)
            v = QVBoxLayout(row)
            v.setContentsMargins(1, 1, 2, 2)
            v.setSpacing(0)
            name = str(f.get("name") or f.get("id") or "因子")
            ind = str(f.get("indicator") or f.get("kind") or "—")
            params = _fmt_params(f.get("params"))
            enabled_f = bool(f.get("enabled", True))
            top = QHBoxLayout()
            top.setSpacing(4)
            name_lb = make_label(("● " if enabled_f else "○ ") + shorten(name, 22), "secondary" if enabled_f else "muted", size=10, bold=True, ui=self._ui)
            name_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            name_lb.setMinimumWidth(0)
            name_lb.setToolTip(name)
            top.addWidget(name_lb, 1)
            ind_lb = make_label(shorten(ind, 18), "muted", size=9, mono=True, ui=self._ui)
            ind_lb.setToolTip(ind)
            top.addWidget(ind_lb)
            v.addLayout(top)
            sub = make_label(shorten(params, 46), "muted", size=8, mono=True, ui=self._ui)
            sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            sub.setMinimumWidth(0)
            sub.setToolTip(params)
            v.addWidget(sub)
            self._factor_labels.append({"row": row, "name_lb": name_lb, "ind_lb": ind_lb, "sub_lb": sub, "name": ("● " if enabled_f else "○ ") + name, "ind": ind, "params": params})
            tip = "%s\n指标：%s\n参数：%s\n状态：%s" % (name, ind, params, "启用" if enabled_f else "停用")
            row.setToolTip(tip)
            self.factor_rows_layout.addWidget(row)
        self.factor_rows_layout.addStretch(1)
        self._refit_texts()

    def _factor_map(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for f in (self._scheme or {}).get("factors") or []:
            if isinstance(f, dict) and f.get("id"):
                out[str(f["id"])] = f
        return out

    def _render_logic(self) -> None:
        clear_layout(self.logic_box)
        self._logic_labels = []
        s = self._scheme or {}
        fmap = self._factor_map()
        signals = s.get("signals") if isinstance(s.get("signals"), dict) else {}
        rows = [
            ("long_entry", "多开", "up"),
            ("short_entry", "空开", "down"),
            ("long_exit", "多平", "warn"),
            ("short_exit", "空平", "accent"),
        ]
        for key, label, tone in rows:
            node = signals.get(key)
            text = self._node_text(node, fmap)
            row_w = QWidget()
            h = QHBoxLayout(row_w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(5)
            tag = make_label(label, tone, size=10, bold=True, ui=self._ui)
            tag.setFixedWidth(26)
            h.addWidget(tag)
            shown = shorten(text, 44) if text else "未配置"
            lb = make_label(shown, "secondary" if text else "muted", size=10, ui=self._ui)
            lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            lb.setMinimumWidth(0)
            lb.setToolTip(text or "未配置该信号条件")
            h.addWidget(lb, 1)
            self._logic_labels.append((lb, text))
            self.logic_box.addWidget(row_w)
        self._refit_texts()

    def _node_text(self, node: Any, fmap: Dict[str, Dict[str, Any]]) -> str:
        if not isinstance(node, dict):
            return ""
        if "all" in node and isinstance(node["all"], list):
            parts = [self._node_text(x, fmap) for x in node["all"]]
            return " 且 ".join([p for p in parts if p]) or ""
        if "any" in node and isinstance(node["any"], list):
            parts = [self._node_text(x, fmap) for x in node["any"]]
            return " 或 ".join([p for p in parts if p]) or ""
        if "left" in node and "op" in node:
            left = str(node.get("left") or "")
            lf = fmap.get(left)
            left_name = _short_factor_name(lf.get("name")) if lf else left
            op = str(node.get("op") or "")
            right = node.get("right")
            if isinstance(right, str):
                rf = fmap.get(right)
                right_text = _short_factor_name(rf.get("name")) if rf else right
            elif isinstance(right, float):
                right_text = "%g" % right
            elif right is None:
                right_text = "—"
            else:
                right_text = str(right)
            return "%s %s %s" % (left_name, _OP_TEXT.get(op, op), right_text)
        if "conditions" in node and isinstance(node["conditions"], list):
            mode = str(node.get("mode") or "all")
            parts = [self._node_text(x, fmap) for x in node["conditions"]]
            return (" 且 " if mode == "all" else " 或 ").join([p for p in parts if p]) or ""
        return ""

    def _apply_latest_signal(self, snap: Dict[str, Any]) -> None:
        if not hasattr(self, "latest_action_badge"):
            return
        sig = snap.get("last_signal") if isinstance(snap.get("last_signal"), dict) else None
        sig_key = None
        if sig is not None:
            sig_key = (
                sig.get("symbol"),
                sig.get("action"),
                sig.get("time"),
                tuple(str(r) for r in (sig.get("reasons") or [])),
                sig.get("evaluated_at_ms"),
            )
        if sig_key == self._last_signal_sig:
            return
        self._last_signal_sig = sig_key
        mode = str(snap.get("mode") or "live")
        if sig is None:
            set_badge(self.latest_action_badge, "监听中", "badge-blue")
            self.latest_symbol.setText("等待信号")
            self.latest_time.setText("")
            hint = "策略线程按当前方案评估最新已收盘 K 线；触发后会在此显示。" if mode == "live" else "回测模式下不产生实时信号；请查看「回测报告」的交易标记。"
            self._latest_full = hint
            self.latest_reason.setText(hint)
            self.latest_reason.setToolTip("")
            self._refit_texts()
            return
        action = str(sig.get("action") or "HOLD")
        label, role = self._signal_badge(action)
        set_badge(self.latest_action_badge, label, role)
        sym = str(sig.get("symbol") or "")
        self.latest_symbol.setText(self._symbol_names.get(sym) or display_symbol(sym))
        self.latest_symbol.setToolTip(self._symbol_names.get(sym) or display_symbol(sym))
        self.latest_time.setText(fmt_time(sig.get("evaluated_at_ms") or sig.get("time")))
        reasons = [str(r) for r in (sig.get("reasons") or []) if str(r).strip()]
        if not reasons:
            reasons = ["触发 %s（%s）" % (label, str(sig.get("timeframe") or "—"))]
        full = "；".join(reasons)
        self._latest_full = full
        self.latest_reason.setText(shorten(full, 46))
        self.latest_reason.setToolTip(full)
        prices = to_float(sig.get("price"))
        if prices:
            self.latest_reason.setToolTip("%s\n触发价 %s" % (full, fmt_num(prices, 4)))
        self._refit_texts()

    # ------------------------------------------------------------------ 自适应窄屏
    def _refit_texts(self) -> None:
        """依据策略页宽度收紧文案：1366/1536 显示完整摘要，1180 窄屏省略但保留 tooltip。"""
        if getattr(self, "_refitting", False):
            return
        self._refitting = True
        try:
            narrow = self.width() > 0 and self.width() < 660
            self._narrow = narrow
            if hasattr(self, "scheme_desc"):
                if narrow:
                    self.scheme_desc.setWordWrap(False)
                    self.scheme_desc.setMaximumHeight(18)
                    self.scheme_desc.setText(_elide_for_label(self.scheme_desc, self._desc_full))
                else:
                    self.scheme_desc.setWordWrap(True)
                    self.scheme_desc.setMaximumHeight(48)
                    self.scheme_desc.setText(_wrap_fit_text(self.scheme_desc, self._desc_full, 48))
                self.scheme_desc.setToolTip(self._desc_full)
            if hasattr(self, "scheme_name"):
                full_name = self.scheme_name.toolTip() or self.scheme_name.text()
                self.scheme_name.setText(_elide_for_label(self.scheme_name, full_name))
            if hasattr(self, "scheme_meta"):
                self.scheme_meta.setText(_elide_for_label(self.scheme_meta, self._meta_full))
            for lb, text in self._logic_labels:
                if text:
                    lb.setText(_elide_for_label(lb, text))
                    lb.setToolTip(text)
                else:
                    lb.setText("未配置")
            if self._latest_full:
                self.latest_reason.setText(_elide_for_label(self.latest_reason, self._latest_full))
            for item in self._factor_labels:
                nm = str(item.get("name") or "")
                row = item.get("row")
                row_w = row.width() if row is not None else max(150, self.width() // 3 - 30)
                ind_w = max(42, min(120, int(row_w * 0.38)))
                item["ind_lb"].setFixedWidth(ind_w)
                item["name_lb"].setText(_elide_for_label(item["name_lb"], nm, min_width=28))
                item["ind_lb"].setText(_elide_for_label(item["ind_lb"], item.get("ind") or "", min_width=24))
                item["sub_lb"].setText(_elide_for_label(item["sub_lb"], item.get("params") or "", min_width=28))
            if self._tag_extra is not None:
                card_w = self.scheme_name.parentWidget().width() if self.scheme_name.parentWidget() else self.width() // 3
                available = max(60, card_w - 24)
                hidden = 0
                for badge in self._tag_badges:
                    badge.setVisible(True)
                total_w = sum(b.sizeHint().width() for b in self._tag_badges if b.isVisible()) + 4 * max(0, len(self._tag_badges) - 1)
                if self._tag_extra_count:
                    total_w += self._tag_extra.sizeHint().width() + 4
                for badge in reversed(self._tag_badges):
                    if total_w <= available:
                        break
                    badge.setVisible(False)
                    hidden += 1
                    total_w -= badge.sizeHint().width() + 4
                extra_n = hidden + self._tag_extra_count
                self._tag_extra.setText("+%d" % extra_n)
                self._tag_extra.setVisible(extra_n > 0)
        except Exception:
            pass
        finally:
            self._refitting = False

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._refit_texts()
        QTimer.singleShot(0, self._refit_texts)

    @staticmethod
    def _signal_badge(action: str) -> Tuple[str, str]:
        a = str(action or "").upper()
        if a == "BUY":
            return "买入开多", "badge-green"
        if a == "SELL":
            return "卖出开空", "badge-red"
        if a == "EXIT_LONG":
            return "平多", "badge-warn"
        if a == "EXIT_SHORT":
            return "平空", "badge-warn"
        if a == "HOLD":
            return "观望", "badge"
        return action or "—", "badge-blue"


