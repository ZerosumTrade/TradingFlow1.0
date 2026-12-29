"""左侧「行情观察」：分组筛选 / 搜索 / 6 标的行 / 自绘 sparkline / 星标收藏。"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .bridge import run_async
from .widgets import (
    EmptyState,
    Sparkline,
    StatusDot,
    display_symbol,
    env_state,
    fmt_pct,
    fmt_price,
    inst_type_label,
    inst_type_role,
    is_tradable_meta,
    make_badge,
    make_button,
    make_label,
    market_status_note,
    palette,
    shorten,
    to_float,
)


def _soft(color: Any, alpha: int = 30) -> str:
    c = QColor(str(color))
    c.setAlpha(max(0, min(255, int(alpha))))
    return "rgba(%d, %d, %d, %d)" % (c.red(), c.green(), c.blue(), c.alpha())


def _elide(label: QLabel, text: Any, *, fallback: int = 120) -> str:
    """按控件实际宽度省略，窄栏和长代码都不会硬裁切。"""
    value = str(text or "")
    width = label.width()
    if width < 20:
        width = fallback
    try:
        return QFontMetrics(label.font()).elidedText(value, Qt.TextElideMode.ElideRight, max(12, width - 2))
    except Exception:
        return value


class _WatchRow(QWidget):
    """单个标的行：自绘选中/悬停背景与左侧蓝色选中条。"""

    clicked = Signal(str)

    def __init__(self, meta: Dict[str, Any], ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self.meta = meta
        self.symbol = str(meta.get("symbol") or "")
        self._tradable = is_tradable_meta(meta)
        self._selected = False
        self._hover = False
        self.setFixedHeight(56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setToolTip(
            "%s · %s · %s\n%s\n点击切换主图 / 下单票 / 盘口；点击 ☆ 收藏"
            % (
                display_symbol(self.symbol, meta),
                meta.get("name") or "",
                inst_type_label(meta),
                market_status_note(meta),
            )
        )

        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 4, 6, 4)
        lay.setSpacing(4)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(1)
        line1 = QHBoxLayout()
        line1.setContentsMargins(0, 0, 0, 0)
        line1.setSpacing(3)
        dot_color = str(meta.get("color") or "1F6FD6")
        self.dot = StatusDot(dot_color, 7)
        line1.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self.sym_label = make_label(shorten(display_symbol(self.symbol, meta), 11), "secondary", size=12, bold=True, mono=True, ui=self._ui)
        self.sym_label.setToolTip("%s · %s" % (display_symbol(self.symbol, meta), meta.get("name") or ""))
        self.sym_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.sym_label.setMinimumWidth(0)
        line1.addWidget(self.sym_label, 1)
        self.type_badge = make_badge(inst_type_label(meta), inst_type_role(meta))
        self.type_badge.setFont(_theme.font(8, True, False, self._ui))
        self.type_badge.setToolTip(meta.get("trade_note") or market_status_note(meta))
        line1.addWidget(self.type_badge)
        left.addLayout(line1)
        name = str(meta.get("name") or "")
        for _suf in (" 永续", " 现货", " 交割"):
            if name.endswith(_suf):
                name = name[: -len(_suf)]
                break
        name_line = QHBoxLayout()
        name_line.setContentsMargins(0, 0, 0, 0)
        name_line.setSpacing(4)
        self.name_label = make_label(shorten(name, 9) if name else "—", "muted", size=9, ui=self._ui)
        self.name_label.setToolTip(name)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name_label.setMinimumWidth(0)
        name_line.addWidget(self.name_label, 1)
        self.status_badge = make_badge("仅行情", "badge-warn")
        self.status_badge.setFont(_theme.font(8, True, False, self._ui))
        self.status_badge.setToolTip(meta.get("trade_note") or market_status_note(meta))
        self.status_badge.setVisible(not self._tradable)
        name_line.addWidget(self.status_badge)
        left.addLayout(name_line)
        lay.addLayout(left, 1)

        self._right_host = QWidget(self)
        right = QVBoxLayout(self._right_host)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        r1 = QHBoxLayout()
        r1.setContentsMargins(0, 0, 0, 0)
        r1.setSpacing(2)
        self.price_label = make_label("—", "mono", size=12, bold=True, ui=self._ui)
        self.price_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.price_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.price_label.setMinimumWidth(0)
        r1.addWidget(self.price_label, 1)
        self.star_btn = QPushButton("☆", self)
        self.star_btn.setProperty("variant", "star")
        self.star_btn.setCheckable(True)
        self.star_btn.setFixedSize(20, 20)
        self.star_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star_btn.setToolTip("收藏 / 取消收藏")
        self.star_btn.setAccessibleName("收藏 %s" % display_symbol(self.symbol, meta))
        self.star_btn.setStyleSheet(
            "QPushButton { font-size: 14px; padding: 0; min-height: 0; }"
            " QPushButton:checked { color: #D99A1A; }"
            " QPushButton:!checked { color: %s; }" % palette(self._ui)["muted"]
        )
        r1.addWidget(self.star_btn)
        right.addLayout(r1)
        r2 = QHBoxLayout()
        r2.setContentsMargins(0, 0, 0, 0)
        r2.setSpacing(4)
        self.change_label = make_label("—", "muted", size=10, bold=True, mono=True, ui=self._ui)
        self.change_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.change_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.change_label.setMinimumWidth(0)
        r2.addWidget(self.change_label, 1)
        self.spark = Sparkline(58, 24, self._ui)
        r2.addWidget(self.spark)
        right.addLayout(r2)
        lay.addWidget(self._right_host, 0)
        self._fit_layout()

    def _fit_layout(self) -> None:
        compact = self.width() < 250
        self.type_badge.setVisible(not compact)
        self.status_badge.setVisible(not compact and not self._tradable)
        self.spark.setVisible(not compact)
        self._right_host.setFixedWidth(92 if compact else 132)
        self.sym_label.setFont(_theme.font(11 if compact else 12, True, True, self._ui))
        self.name_label.setFont(_theme.font(8 if compact else 9, False, False, self._ui))
        self.price_label.setFont(_theme.font(11 if compact else 12, True, True, self._ui))
        self.change_label.setFont(_theme.font(9 if compact else 10, True, True, self._ui))
        sym = self.sym_label.toolTip().split(" · ", 1)[0] or self.symbol
        self.sym_label.setText(_elide(self.sym_label, sym, fallback=70))
        name = self.name_label.toolTip() or "—"
        self.name_label.setText(_elide(self.name_label, name, fallback=70))
        for lb in (self.price_label, self.change_label):
            full = lb.toolTip() or lb.text()
            lb.setText(_elide(lb, full, fallback=64))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_layout()
        QTimer.singleShot(0, self._fit_layout)

    # ------------------------------------------------------------------
    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self.spark.set_ui(self._ui)
        self.update()

    def set_selected(self, selected: bool) -> None:
        if self._selected != bool(selected):
            self._selected = bool(selected)
            self.update()

    def set_quote(self, price: Any, change_pct: Any, precision: int) -> None:
        p = palette(self._ui)
        pv = to_float(price)
        if pv is None:
            self.price_label.setText("—")
            self.price_label.setProperty("role", "mono")
        else:
            self.price_label.setText(fmt_price(pv, precision))
            self.price_label.setProperty("role", "mono")
        ch = to_float(change_pct)
        if ch is None:
            self.change_label.setText("—")
            self.change_label.setProperty("role", "muted")
        else:
            self.change_label.setText(fmt_pct(ch, 2))
            self.change_label.setProperty("role", "up" if ch > 0 else ("down" if ch < 0 else "muted"))
        for lb in (self.price_label, self.change_label):
            lb.setToolTip(lb.text())
            try:
                st = lb.style()
                st.unpolish(lb)
                st.polish(lb)
            except Exception:
                pass
        QTimer.singleShot(0, self._fit_layout)

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.symbol)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = palette(self._ui)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = self.rect()
        if self._selected:
            painter.fillRect(r, QColor(p["selection"]))
        elif self._hover:
            painter.fillRect(r, QColor(p["hover"]))
        # 底部分隔线
        pen = QPen(QColor(p["border_light"]))
        pen.setWidth(1)
        painter.setPen(pen)
        painter.drawLine(r.left() + 8, r.bottom(), r.right() - 6, r.bottom())
        # 左侧选中蓝条
        if self._selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p["accent"]))
            bar = r.adjusted(0, 8, 0, -8)
            painter.drawRoundedRect(bar.left(), bar.top(), 3, max(4, bar.height()), 1.5, 1.5)
        painter.end()


class WatchlistPanel(QWidget):
    symbolSelected = Signal(str)
    favoritesChanged = Signal(dict)
    manageRequested = Signal()
    browserRequested = Signal()
    popoutRequested = Signal()
    errorOccurred = Signal(str)

    SPARK_INTERVAL_MS = 3600

    def __init__(self, bridge: Any, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._closing = False
        self._boot: Dict[str, Any] = {}
        self._snapshot: Dict[str, Any] = {}
        self._symbols: List[Dict[str, Any]] = []
        self._symbol_map: Dict[str, Dict[str, Any]] = {}
        self._tickers: Dict[str, Dict[str, Any]] = {}
        self._sparklines: Dict[str, Dict[str, Any]] = {}
        self._favorites: Dict[str, Any] = {"groups": [], "items": {}}
        self._fav_saved: Dict[str, Any] = {"groups": [], "items": {}}
        self._fav_inflight = False
        self._fav_pending: Optional[Dict[str, Any]] = None
        self._search = ""
        self._filter = "all"
        self._selected = ""
        self._spark_inflight = False
        self._rows: Dict[str, _WatchRow] = {}
        self._catalog_total = 0

        self.setObjectName("watchlistPanel")
        p = palette(self._ui)
        self.setStyleSheet(
            "QWidget#watchlistPanel { background: %(panel)s; border: none; }"
            " QWidget#watchHeader { background: %(panel)s; border: none; }"
            " QWidget#watchFooter { background: %(panel_alt)s; border-top: 1px solid %(border_light)s; }"
            " QScrollArea { background: %(panel)s; border: none; }"
            " QScrollArea > QWidget > QWidget { background: %(panel)s; }" % p
        )
        self.setMinimumWidth(204)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- 标题 / 筛选
        header = QWidget()
        header.setObjectName("watchHeader")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(12, 9, 8, 9)
        hl.setSpacing(6)
        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(5)
        self.title_label = make_label("行情观察", "h2", size=14, bold=True, ui=self._ui)
        row1.addWidget(self.title_label)
        self.count_badge = make_badge("0", "badge")
        row1.addWidget(self.count_badge)
        row1.addStretch(1)
        self.all_btn = make_button("全部标的", variant="tool", tooltip="浏览全部标的：搜索、按类型筛选、加入自选并切换图表")
        self.all_btn.setObjectName("allSymBtn")
        self.all_btn.setFont(_theme.font(10, True, False, self._ui))
        self.all_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.all_btn.setMinimumWidth(0)
        self.all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.all_btn.setStyleSheet(
            "QPushButton#allSymBtn { color: %(accent)s; background: %(accent_soft)s; border: 1px solid %(accent_border)s;"
            " border-radius: 3px; padding: 3px 7px; font-weight: 600; }"
            " QPushButton#allSymBtn:hover { background: %(accent)s; color: %(panel)s; border-color: %(accent)s; }"
            " QPushButton#allSymBtn:pressed { background: %(accent_hover)s; color: %(panel)s; }"
            % dict(p, accent_border=_soft(p["accent"], 120))
        )
        self.all_btn.clicked.connect(self.browserRequested.emit)
        row1.addWidget(self.all_btn)
        hl.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(5)
        self.filter_combo = QComboBox()
        self.filter_combo.setToolTip("按全部 / 收藏 / 分组筛选行情列表")
        self.filter_combo.setMinimumWidth(76)
        self.filter_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        row2.addWidget(self.filter_combo, 1)
        self.manage_btn = make_button("管理收藏", variant="tool", tooltip="管理收藏分组、星标与归属")
        self.manage_btn.setFont(_theme.font(10, False, False, self._ui))
        self.manage_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.manage_btn.setMinimumWidth(0)
        self.manage_btn.clicked.connect(self.manageRequested.emit)
        row2.addWidget(self.manage_btn)
        self.popout_btn = make_button("⧉", variant="tool", tooltip="在独立窗口打开行情观察")
        self.popout_btn.setFixedSize(24, 24)
        self.popout_btn.setFont(_theme.font(11, False, False, self._ui))
        self.popout_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.popout_btn.clicked.connect(self.popoutRequested.emit)
        row2.addWidget(self.popout_btn)
        hl.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setContentsMargins(0, 0, 0, 0)
        row3.setSpacing(5)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索当前自选（代码 / 名称）")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setToolTip("搜索显示名、中文名或代码（如 BTC）")
        self.search_edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search_edit.textChanged.connect(self._on_search_changed)
        row3.addWidget(self.search_edit, 1)
        hl.addLayout(row3)
        root.addWidget(header)

        sep = QFrame()
        sep.setProperty("role", "separator")
        sep.setFixedHeight(1)
        root.addWidget(sep)

        # ---------------- 列表 / 空态
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.rows_scroll = QScrollArea()
        self.rows_scroll.setWidgetResizable(True)
        self.rows_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.rows_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.rows_host = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_host)
        self.rows_layout.setContentsMargins(5, 4, 5, 4)
        self.rows_layout.setSpacing(1)
        self.rows_layout.addStretch(1)
        self.rows_scroll.setWidget(self.rows_host)
        self.stack.addWidget(self.rows_scroll)
        self.empty_state = EmptyState("没有匹配的标的", "试试调整筛选或搜索关键词。", ui=self._ui)
        self.stack.addWidget(self.empty_state)
        root.addWidget(self.stack, 1)

        # ---------------- 底部来源
        footer = QWidget()
        footer.setObjectName("watchFooter")
        footer.setFixedHeight(26)
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(11, 0, 10, 0)
        fl.setSpacing(4)
        self.foot_dot = StatusDot(p["accent"], 6)
        fl.addWidget(self.foot_dot)
        self.foot_label = make_label("缩略图 3.6s 自动刷新", "muted", size=9, ui=self._ui)
        self.foot_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.foot_label.setMinimumWidth(0)
        fl.addWidget(self.foot_label, 1)
        self.foot_right = make_label("纸面行情", "muted", size=9, ui=self._ui)
        self.foot_right.setMinimumWidth(40)
        fl.addWidget(self.foot_right)
        root.addWidget(footer)

        # ---------------- 定时器
        self._spark_timer = QTimer(self)
        self._spark_timer.setInterval(self.SPARK_INTERVAL_MS)
        self._spark_timer.timeout.connect(self._on_spark_timer)

        self._apply_filter()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(220, 560)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(204, 0)

    def _fit_header(self) -> None:
        compact = self.width() < 240
        self.manage_btn.setText("收藏" if compact else "管理收藏")
        self.all_btn.setText("全部" if compact else ("全部标的 {:,}".format(self._catalog_total) if self._catalog_total else "全部标的"))
        QTimer.singleShot(0, self._fit_footer)

    def _fit_footer(self) -> None:
        full = self.foot_label.property("fullText") or self.foot_label.text()
        self.foot_label.setProperty("fullText", full)
        self.foot_label.setText(_elide(self.foot_label, full, fallback=110))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_header()
        QTimer.singleShot(0, self._fit_footer)

    # ------------------------------------------------------------------ 数据入口
    def apply_bootstrap(self, bootstrap: Optional[Dict[str, Any]]) -> None:
        boot = bootstrap if isinstance(bootstrap, dict) else {}
        self._boot = boot
        symbols = boot.get("symbols") if isinstance(boot.get("symbols"), list) else []
        changed = [str(s.get("symbol") or "") for s in symbols if isinstance(s, dict)] != [str(s.get("symbol") or "") for s in self._symbols]
        self._symbols = [dict(s) for s in symbols if isinstance(s, dict) and s.get("symbol")]
        self._symbol_map = {str(s["symbol"]): s for s in self._symbols}
        if isinstance(boot.get("catalog"), dict):
            self.set_catalog_summary(boot.get("catalog"))
        self._favorites = self._normalise_favorites(boot.get("favorites"))
        self._fav_saved = copy.deepcopy(self._favorites)
        if changed:
            self._build_rows()
        self._rebuild_filter_combo()
        self._refresh_star_states()
        self._apply_filter()
        self._update_footer()
        if not self._selected and self._symbols:
            self.set_selected(str(self._symbols[0]["symbol"]))
        # 应用最近一次快照 / sparkline
        if self._snapshot:
            self.apply_snapshot(self._snapshot)
        self._refresh_row_quotes()

    def apply_snapshot(self, snapshot: Optional[Dict[str, Any]]) -> None:
        snap = snapshot if isinstance(snapshot, dict) else {}
        self._snapshot = snap
        self._tickers = snap.get("tickers") if isinstance(snap.get("tickers"), dict) else {}
        self._refresh_row_quotes()
        self._update_footer()

    def set_favorites(self, favorites: Optional[Dict[str, Any]]) -> None:
        self._favorites = self._normalise_favorites(favorites)
        self._fav_saved = copy.deepcopy(self._favorites)
        self._fav_pending = None
        self._rebuild_filter_combo()
        self._refresh_star_states()
        self._apply_filter()

    def set_catalog_summary(self, summary: Any) -> None:
        """更新「全部标的 N」按钮（bootstrap.catalog / bridge.catalog_summary）。"""
        data = summary if isinstance(summary, dict) else {}
        if isinstance(data.get("summary"), dict):
            data = data["summary"]
        total = to_float(data.get("total"))
        if total is None:
            counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
            try:
                total = float(sum(int(v) for k, v in counts.items() if str(k).upper() != "TOTAL"))
            except Exception:
                total = None
        if total is not None and total > 0:
            self._catalog_total = int(total)
            try:
                self.all_btn.setToolTip("浏览全部 {:,} 个标的（现货 / 永续 / 交割），搜索、筛选并加入自选".format(self._catalog_total))
                self._fit_header()
            except Exception:
                pass

    def catalog_total(self) -> int:
        return int(self._catalog_total)

    def favorites_data(self) -> Dict[str, Any]:
        return copy.deepcopy(self._favorites)

    def selected_symbol(self) -> str:
        return self._selected

    def set_selected(self, symbol: str) -> None:
        sym = str(symbol or "")
        self._selected = sym
        for s, row in self._rows.items():
            row.set_selected(s == sym)
        row = self._rows.get(sym)
        if row is not None and row.isVisible():
            try:
                self.rows_scroll.ensureWidgetVisible(row, 0, 8)
            except Exception:
                pass

    # ------------------------------------------------------------------ 行构建
    def _build_rows(self) -> None:
        for row in self._rows.values():
            try:
                row.setParent(None)
                row.deleteLater()
            except Exception:
                pass
        self._rows = {}
        # 清空除 stretch 之外的内容
        while self.rows_layout.count():
            it = self.rows_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        for meta in self._symbols:
            sym = str(meta.get("symbol") or "")
            row = _WatchRow(meta, self._ui)
            row.clicked.connect(self._on_row_clicked)
            row.star_btn.toggled.connect(lambda checked, s=sym: self._on_star_toggled(s, checked))
            self._rows[sym] = row
            self.rows_layout.addWidget(row)
        self.rows_layout.addStretch(1)
        self.set_selected(self._selected)

    def _refresh_star_states(self) -> None:
        items = self._favorites.get("items") or {}
        for sym, row in self._rows.items():
            starred = sym in items
            row.star_btn.blockSignals(True)
            row.star_btn.setChecked(starred)
            row.star_btn.setText("★" if starred else "☆")
            row.star_btn.blockSignals(False)

    # ------------------------------------------------------------------ 行情渲染
    def _refresh_row_quotes(self) -> None:
        for sym, row in self._rows.items():
            meta = self._symbol_map.get(sym) or {}
            precision = int(meta.get("price_precision") or 2)
            tk = self._tickers.get(sym) or {}
            sp = self._sparklines.get(sym) if isinstance(self._sparklines.get(sym), dict) else {}
            price = tk.get("price")
            change = tk.get("change_pct_24h")
            if price is None and sp:
                price = sp.get("last")
            if change is None and sp:
                change = sp.get("change_pct")
            if sp:
                closes = sp.get("closes") or []
                if closes:
                    # 迷你走势颜色与行内 24h 涨跌保持一致（涨绿跌红）；无涨跌数据时按自身趋势
                    row.spark.set_data(closes, up=(change >= 0) if change is not None else None)
            row.set_quote(price, change, precision)

    def _update_footer(self) -> None:
        snap = self._snapshot or {}
        mode = str(snap.get("mode") or "live")
        adapter = snap.get("adapter") if isinstance(snap.get("adapter"), dict) else {}
        if mode == "backtest":
            env = env_state(self._snapshot or {}, self._boot)
            text = "回测模式 · OKX 同步缩略图" if env.get("backtest_live_sync") else "回测模式 · 合成缩略图"
            p = palette(self._ui)
            self.foot_dot.set_color(p["muted"])
        else:
            aid = str(adapter.get("adapter_id") or "paper").upper()
            sim = bool(adapter.get("is_simulated", True))
            text = "缩略图 3.6s 自动刷新" if not sim else "缩略图 3.6s · 模拟行情"
            self.foot_dot.set_color(palette(self._ui)["accent"] if adapter.get("connected", False) else palette(self._ui)["warning"])
        self.foot_label.setText(text)
        self.foot_label.setProperty("fullText", text)
        self._fit_footer()
        vis = [s for s, row in self._rows.items() if row.isVisible()]
        self.foot_right.setText("%d 标的" % len(vis))

    # ------------------------------------------------------------------ 筛选 / 搜索
    def _normalise_favorites(self, fav: Any) -> Dict[str, Any]:
        data = fav if isinstance(fav, dict) else {}
        groups: List[Dict[str, str]] = []
        for g in data.get("groups") or []:
            if isinstance(g, dict) and g.get("id") and g.get("name"):
                groups.append({"id": str(g["id"]), "name": str(g["name"])})
        gids = {g["id"] for g in groups}
        items: Dict[str, str] = {}
        for sym, gid in (data.get("items") or {}).items():
            # 不按当前 active symbols 过滤：浏览器可先写 favorites（新激活标的），
            # 随后 bootstrap 刷新 symbols 时再显示对应行。
            if gid is not None and str(gid) in gids:
                items[str(sym)] = str(gid)
        return {"groups": groups, "items": items}

    def _rebuild_filter_combo(self) -> None:
        p = palette(self._ui)
        current = self._filter
        self.filter_combo.blockSignals(True)
        self.filter_combo.clear()
        self.filter_combo.addItem("全部标的", "all")
        fav_count = len(self._favorites.get("items") or {})
        self.filter_combo.addItem("★ 收藏 (%d)" % fav_count, "fav")
        for g in self._favorites.get("groups") or []:
            self.filter_combo.addItem("◆ %s" % g.get("name"), "group:%s" % g.get("id"))
        idx = self.filter_combo.findData(current)
        if idx < 0:
            current = "all"
            idx = 0
        self._filter = current
        self.filter_combo.setCurrentIndex(idx)
        self.filter_combo.blockSignals(False)

    def _on_filter_changed(self, index: int) -> None:
        data = self.filter_combo.itemData(index)
        self._filter = str(data or "all")
        self._apply_filter()

    def _on_search_changed(self, text: str) -> None:
        self._search = str(text or "").strip().lower()
        self._apply_filter()

    def _visible_symbols(self) -> List[str]:
        groups = {g["id"]: g for g in self._favorites.get("groups") or []}
        items = self._favorites.get("items") or {}
        out: List[str] = []
        for meta in self._symbols:
            sym = str(meta.get("symbol") or "")
            if self._filter == "fav":
                if sym not in items:
                    continue
            elif self._filter.startswith("group:"):
                gid = self._filter.split(":", 1)[1]
                if gid not in groups or items.get(sym) != gid:
                    continue
            if self._search:
                hay = " ".join(
                    str(x or "")
                    for x in (
                        meta.get("symbol"),
                        meta.get("display"),
                        meta.get("name"),
                        meta.get("base"),
                        meta.get("quote"),
                    )
                ).lower()
                if self._search not in hay and self._search.replace("/", "") not in hay.replace("/", ""):
                    continue
            out.append(sym)
        return out

    def _apply_filter(self) -> None:
        visible = set(self._visible_symbols())
        for sym, row in self._rows.items():
            row.setVisible(sym in visible)
        total = len(self._rows)
        count = len(visible)
        if count == total:
            self.count_badge.setText(str(total))
        else:
            self.count_badge.setText("%d/%d" % (count, total))
        if count == 0:
            if self._filter == "fav" and not self._favorites.get("items"):
                self.empty_state.set_text("尚未收藏标的", "点击任意标的右侧的 ☆ 即可收藏；或打开「管理收藏」分配分组。")
            elif self._filter.startswith("group:"):
                self.empty_state.set_text("该分组暂无标的", "打开「管理收藏」把标的分配到该分组，或切换筛选。")
            else:
                self.empty_state.set_text("没有匹配的标的", "试试调整筛选或搜索关键词。")
            self.stack.setCurrentIndex(1)
        else:
            self.stack.setCurrentIndex(0)
        self._update_footer()

    # ------------------------------------------------------------------ 交互
    def _on_row_clicked(self, symbol: str) -> None:
        self.set_selected(symbol)
        self.symbolSelected.emit(symbol)

    def _on_star_toggled(self, symbol: str, checked: bool) -> None:
        row = self._rows.get(symbol)
        if row is None:
            return
        groups = self._favorites.get("groups") or []
        if checked and not groups:
            row.star_btn.blockSignals(True)
            row.star_btn.setChecked(False)
            row.star_btn.setText("☆")
            row.star_btn.blockSignals(False)
            self.errorOccurred.emit("尚未创建收藏分组：请先打开「管理收藏」添加分组，再收藏标的。")
            return
        data = copy.deepcopy(self._favorites)
        items = data.setdefault("items", {})
        if checked:
            items[symbol] = items.get(symbol) or str(groups[0]["id"])
            row.star_btn.setText("★")
        else:
            items.pop(symbol, None)
            row.star_btn.setText("☆")
        self._favorites = self._normalise_favorites(data)
        self._rebuild_filter_combo()
        self._apply_filter()
        self._queue_save(self._favorites)

    def _queue_save(self, data: Dict[str, Any]) -> None:
        if self._closing:
            return
        if self._fav_inflight:
            self._fav_pending = copy.deepcopy(data)
            return
        self._start_save(data)

    def _start_save(self, data: Dict[str, Any]) -> None:
        if self._closing:
            return
        self._fav_inflight = True
        payload = copy.deepcopy(data)
        run_async(lambda: self.bridge.update_favorites(payload), on_ok=self._on_fav_ok, on_error=self._on_fav_err, owner=self)

    def _on_fav_ok(self, result: Any) -> None:
        self._fav_inflight = False
        saved = result.get("favorites", result) if isinstance(result, dict) else None
        if isinstance(saved, dict):
            self._fav_saved = self._normalise_favorites(saved)
        if self._fav_pending is not None:
            pending = self._fav_pending
            self._fav_pending = None
            self._start_save(pending)
            return
        # 后端结果为准
        self._favorites = copy.deepcopy(self._fav_saved)
        self._rebuild_filter_combo()
        self._refresh_star_states()
        self._apply_filter()
        self.favoritesChanged.emit(copy.deepcopy(self._favorites))

    def _on_fav_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._fav_inflight = False
        pending = self._fav_pending
        self._fav_pending = None
        self._favorites = copy.deepcopy(self._fav_saved)
        self._rebuild_filter_combo()
        self._refresh_star_states()
        self._apply_filter()
        self.errorOccurred.emit("收藏保存失败：%s" % (message or "请稍后重试"))

    # ------------------------------------------------------------------ Sparkline
    def _on_spark_timer(self) -> None:
        if self._closing or not self.isVisible():
            return
        self.refresh_sparklines()

    def refresh_sparklines(self) -> None:
        if self._closing or self._spark_inflight:
            return
        self._spark_inflight = True
        run_async(self.bridge.sparklines, on_ok=self._on_spark_ok, on_error=self._on_spark_err, owner=self)

    def _on_spark_ok(self, result: Any) -> None:
        self._spark_inflight = False
        data = result if isinstance(result, dict) else {}
        if isinstance(data.get("sparklines"), dict):
            data = data["sparklines"]
        if not isinstance(data, dict):
            return
        for sym, item in data.items():
            if isinstance(item, dict):
                self._sparklines[str(sym)] = item
        for sym, row in self._rows.items():
            sp = self._sparklines.get(sym)
            if isinstance(sp, dict):
                closes = sp.get("closes") or []
                row.spark.set_data(closes, change_pct=to_float(sp.get("change_pct")))
        self._refresh_row_quotes()

    def _on_spark_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._spark_inflight = False
        # 静默：保留旧 sparkline，不刷屏；底部提示保留
        self.foot_label.setText("缩略图刷新失败 · 稍后重试")
        self.foot_dot.set_color(palette(self._ui)["warning"])

    # ------------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if not self._spark_timer.isActive():
            self._spark_timer.start()

    def stop(self) -> None:
        self._closing = True
        self._spark_timer.stop()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if self._spark_timer.isActive():
            QTimer.singleShot(150, self.refresh_sparklines)

    def apply_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        p = palette(self._ui)
        self.setStyleSheet(
            "QWidget#watchlistPanel { background: %(panel)s; border: none; }"
            " QWidget#watchHeader { background: %(panel)s; border: none; }"
            " QWidget#watchFooter { background: %(panel_alt)s; border-top: 1px solid %(border_light)s; }"
            " QScrollArea { background: %(panel)s; border: none; }"
            " QScrollArea > QWidget > QWidget { background: %(panel)s; }" % p
        )
        for row in self._rows.values():
            row.set_ui(self._ui)
        self.empty_state.set_ui(self._ui)
        self.foot_dot.set_color(p["accent"])


__all__ = ["WatchlistPanel"]
