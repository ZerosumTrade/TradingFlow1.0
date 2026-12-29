"""底部 Dock：运行日志页。"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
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

from . import theme as _theme
from .bridge import run_async
from .dock_strategy_page import _elide_for_label
from .widgets import (
    LEVEL_LABELS,
    EmptyState,
    category_label,
    category_role,
    clear_layout,
    fmt_time,
    make_badge,
    make_button,
    make_label,
    palette,
    shorten,
    to_float,
)


# ===========================================================================
# 运行日志页
# ===========================================================================
def _log_data_summary(data: Any) -> str:
    if data is None or data == {} or data == []:
        return "—"
    try:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    except Exception:
        text = str(data)
    return text


class _LogDetailDialog(QDialog):
    def __init__(self, row: Dict[str, Any], ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        p = palette(self._ui)
        self.setWindowTitle("日志详情")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(620, 420)
        self.resize(680, 460)
        self.setStyleSheet("QDialog { background: %s; } QLabel { background: transparent; }" % p["panel"])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(make_label(fmt_time(row.get("ts_ms") or row.get("ts_ms")), "muted", size=10, mono=True, ui=self._ui))
        head.addWidget(make_badge(category_label(row.get("category")), category_role(row.get("category"))))
        lvl = str(row.get("level") or "INFO").upper()
        head.addWidget(make_label(LEVEL_LABELS.get(lvl, lvl), "down" if lvl in ("ERROR", "CRITICAL") else ("warn" if lvl.startswith("WARN") else "muted"), size=10, bold=True, mono=True, ui=self._ui))
        head.addStretch(1)
        lay.addLayout(head)
        msg = QLabel(str(row.get("message") or ""))
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        msg.setFont(_theme.font(12, True, False, self._ui))
        lay.addWidget(msg)
        detail = QPlainTextEdit()
        detail.setReadOnly(True)
        detail.setFont(_theme.font(10, False, True, self._ui))
        data = row.get("data")
        try:
            body = json.dumps(row, ensure_ascii=False, indent=2, default=str)
        except Exception:
            body = str(row)
        detail.setPlainText(body)
        lay.addWidget(detail, 1)
        btn = make_button("关闭", variant="primary")
        btn.clicked.connect(self.accept)
        row_btn = QHBoxLayout()
        row_btn.addStretch(1)
        row_btn.addWidget(btn)
        lay.addLayout(row_btn)


class _LogRow(QFrame):
    def __init__(self, row: Dict[str, Any], ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.row_data = row
        self._ui = ui or {}
        self.setObjectName("logRow")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("双击查看完整日志与 data")
        p = palette(self._ui)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 2, 7, 2)
        lay.setSpacing(6)
        t = fmt_time(row.get("ts_ms") or row.get("ts_ms"))
        if row.get("ts_ms") is None and row.get("ts"):
            t = str(row.get("ts"))[11:19]
        time_lb = make_label(t, "muted", size=9, mono=True, ui=self._ui)
        time_lb.setFixedWidth(56)
        lay.addWidget(time_lb)
        cat = str(row.get("category") or "")
        cat_badge = make_badge(category_label(cat), category_role(cat))
        cat_badge.setFixedWidth(44)
        cat_badge.setFont(_theme.font(9, True, False, self._ui))
        lay.addWidget(cat_badge)
        lvl = str(row.get("level") or "INFO").upper()
        lvl_role = "down" if lvl in ("ERROR", "CRITICAL") else ("warn" if lvl.startswith("WARN") else "muted")
        lvl_lb = make_label(LEVEL_LABELS.get(lvl, lvl), lvl_role, size=9, bold=True, mono=True, ui=self._ui)
        lvl_lb.setFixedWidth(36)
        lay.addWidget(lvl_lb)
        msg = str(row.get("message") or "")
        self._msg_full = msg
        msg_lb = make_label(shorten(msg, 72), "down" if lvl in ("ERROR", "CRITICAL") else "secondary", size=10, ui=self._ui)
        msg_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        msg_lb.setMinimumWidth(0)
        msg_lb.setToolTip(msg)
        self._msg_label = msg_lb
        lay.addWidget(msg_lb, 3)
        data_txt = _log_data_summary(row.get("data"))
        self._data_full = data_txt
        data_lb = make_label(shorten(data_txt, 44), "muted", size=9, mono=True, ui=self._ui)
        data_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        data_lb.setMinimumWidth(0)
        data_lb.setToolTip(shorten(data_txt, 900))
        self._data_label = data_lb
        lay.addWidget(data_lb, 2)
        self.setStyleSheet(
            "QFrame#logRow { background: transparent; border: none; border-bottom: 1px solid %(border_light)s; }"
            " QFrame#logRow:hover { background: %(hover)s; }" % p
        )

    def _refit_text(self) -> None:
        for lb, full in ((self._msg_label, self._msg_full), (self._data_label, self._data_full)):
            lb.setText(_elide_for_label(lb, full, min_width=24))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._refit_text()
        QTimer.singleShot(0, self._refit_text)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802
        try:
            dlg = _LogDetailDialog(self.row_data, self._ui, self.window())
            dlg.exec()
        except Exception:
            pass
        super().mouseDoubleClickEvent(event)


class LogsPage(QWidget):
    LIMIT = 120
    PREFERRED = ["signals", "orders", "risk", "factors", "system", "backtest", "market", "errors"]

    def __init__(self, bridge: Any, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._boot: Dict[str, Any] = {}
        self._category = "all"
        self._logs: List[Dict[str, Any]] = []
        self._categories: List[str] = []
        self._inflight = False
        self._closing = False
        self._loaded = False
        self._sig: Any = None
        self._chips: Dict[str, QPushButton] = {}
        self._chip_group: Optional[QButtonGroup] = None
        self._error = ""

        self.setObjectName("logsPage")
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 5, 10, 6)
        root.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(5)
        head.addWidget(make_label("运行日志", "h2", size=12, bold=True, ui=self._ui))
        self.chip_host = QWidget()
        self.chip_host.setObjectName("logChipHost")
        self.chip_layout = QHBoxLayout(self.chip_host)
        self.chip_layout.setContentsMargins(6, 0, 0, 0)
        self.chip_layout.setSpacing(3)
        self.chip_layout.addStretch(1)
        self.chip_scroll = QScrollArea()
        self.chip_scroll.setObjectName("logChipScroll")
        self.chip_scroll.setWidgetResizable(True)
        self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chip_scroll.setFixedHeight(28)
        self.chip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chip_scroll.setWidget(self.chip_host)
        head.addWidget(self.chip_scroll, 1)
        self.status_label = make_label("", "muted", size=9, mono=True, ui=self._ui)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_label.setMinimumWidth(0)
        self.status_label.setMaximumWidth(150)
        head.addWidget(self.status_label)
        root.addLayout(head)

        self.stack = QStackedWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.rows_layout = QVBoxLayout(inner)
        self.rows_layout.setContentsMargins(0, 0, 2, 0)
        self.rows_layout.setSpacing(0)
        self.rows_layout.addStretch(1)
        self.scroll.setWidget(inner)
        self.stack.addWidget(self.scroll)
        self.empty = EmptyState("暂无日志", "运行策略、下单或回测后，日志会显示在这里。", glyph="◇", ui=self._ui)
        self.stack.addWidget(self.empty)
        root.addWidget(self.stack, 1)

        self._rebuild_chips(["all"])
        self._show_empty("暂无日志", "运行策略、下单或回测后，日志会显示在这里。")
        self.setStyleSheet("QWidget#logsPage { background: %(panel)s; } QScrollArea { background: transparent; border: none; } QScrollArea > QWidget > QWidget { background: transparent; }" % palette(self._ui))

    def _fit_status(self) -> None:
        full = self.status_label.property("fullText") or self.status_label.text()
        self.status_label.setProperty("fullText", full)
        self.status_label.setText(_elide_for_label(self.status_label, full, min_width=24))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_status()
        QTimer.singleShot(0, self._fit_status)

    # ------------------------------------------------------------------ chips
    def _ordered_categories(self, cats: Sequence[Any]) -> List[str]:
        names = [str(c) for c in cats if str(c).strip()]
        out = [c for c in self.PREFERRED if c in names]
        out += [c for c in names if c not in out]
        return out

    def _rebuild_chips(self, cats: Sequence[str]) -> None:
        old = self._chip_group
        while self.chip_layout.count():
            it = self.chip_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._chips = {}
        if old is not None:
            try:
                old.deleteLater()
            except Exception:
                pass
        self._chip_group = QButtonGroup(self)
        self._chip_group.setExclusive(True)
        entries = [("all", "全部")] + [(c, category_label(c)) for c in cats]
        for key, text in entries:
            b = QPushButton(text)
            b.setProperty("variant", "tool")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(_theme.font(10, False, False, self._ui))
            b.setToolTip("筛选类别：%s" % key)
            if key == self._category:
                b.setChecked(True)
            b.clicked.connect(lambda _checked=False, k=key: self._on_chip(k))
            self._chip_group.addButton(b)
            self.chip_layout.addWidget(b)
            self._chips[key] = b
        self.chip_layout.addStretch(1)
        if self._category not in self._chips:
            self._category = "all"
            self._chips["all"].setChecked(True)

    def _on_chip(self, key: str) -> None:
        if key == self._category:
            return
        self._category = key
        self.refresh_now(force=True)

    # ------------------------------------------------------------------ 数据
    def apply_bootstrap(self, boot: Optional[Dict[str, Any]]) -> None:
        self._boot = boot if isinstance(boot, dict) else {}

    def apply_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}

    def on_activated(self) -> None:
        if self._closing:
            return
        self.refresh_now()

    def refresh_now(self, force: bool = False) -> None:
        if self._closing or self._inflight:
            return
        self._inflight = True
        cat = None if self._category == "all" else self._category
        limit = self.LIMIT
        run_async(lambda: self.bridge.logs(cat, limit), on_ok=self._on_loaded, on_error=self._on_err, owner=self)

    def _on_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._inflight = False
        self._error = str(message or "读取日志失败")
        self.status_label.setProperty("fullText", "刷新失败")
        self._fit_status()
        if not self._logs:
            self._show_empty("读取日志失败", "%s\n稍后会自动重试；可点击 F5 手动刷新。" % shorten(self._error, 110))

    def _on_loaded(self, result: Any) -> None:
        self._inflight = False
        if self._closing:
            return
        if not isinstance(result, dict):
            self._on_err("日志返回格式异常")
            return
        rows_raw = result.get("logs") if isinstance(result.get("logs"), list) else []
        cats = self._ordered_categories(result.get("categories") or [])
        if cats != self._categories:
            self._categories = cats
            self._rebuild_chips(cats)
        rows = [dict(r) for r in rows_raw if isinstance(r, dict)]
        rows.sort(key=lambda r: to_float(r.get("ts_ms"), 0.0) or 0.0, reverse=True)
        sig = (self._category, len(rows), tuple((r.get("ts_ms"), r.get("category"), r.get("level"), r.get("message")) for r in rows[:8]))
        if not sig == self._sig:
            self._sig = sig
            self._logs = rows
            self._render()
        self._loaded = True
        self._error = ""
        self.status_label.setProperty("fullText", "%d 条 · 更新 %s" % (len(rows), fmt_time(row_ts(rows[0]) if rows else None)))
        self._fit_status()

    def _show_empty(self, title: str, hint: str) -> None:
        self.empty.set_text(title, hint)
        self.stack.setCurrentIndex(1)

    def _render(self) -> None:
        clear_layout(self.rows_layout)
        if not self._logs:
            if self._category == "all":
                self._show_empty("暂无日志", "运行策略、下单或回测后，日志会显示在这里。")
            else:
                self._show_empty("该类别暂无日志", "当前筛选：%s；可点击「全部」查看其他日志。" % category_label(self._category))
            self.rows_layout.addStretch(1)
            return
        for row in self._logs:
            self.rows_layout.addWidget(_LogRow(row, self._ui))
        self.rows_layout.addStretch(1)
        self.stack.setCurrentIndex(0)

    def stop(self) -> None:
        self._closing = True


def row_ts(row: Optional[Dict[str, Any]]) -> Optional[float]:
    if not isinstance(row, dict):
        return None
    v = to_float(row.get("ts_ms"))
    if v:
        return v
    return None


