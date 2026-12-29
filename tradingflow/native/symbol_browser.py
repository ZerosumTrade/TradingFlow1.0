"""全部标的浏览器（v2）：2,135 个 OKX 产品的搜索 / 类型筛选 / 激活 / 自选。

使用 ``QTableView + QAbstractTableModel + QSortFilterProxyModel``，只绘制可见行，
不为 2,135 行创建 QWidget；非模态独立窗口（由 MainWindow 单例管理）。
"""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, QSize, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .bridge import run_async
from .widgets import (
    EmptyState,
    action_label,
    display_symbol,
    env_state,
    fmt_price,
    inst_type_code,
    inst_type_label,
    inst_type_role,
    is_tradable_meta,
    make_badge,
    make_button,
    make_label,
    market_status,
    palette,
    repolish,
    set_badge,
    shorten,
    to_float,
)


def _soft(color: Any, alpha: int = 30) -> str:
    c = QColor(str(color))
    c.setAlpha(max(0, min(255, int(alpha))))
    return "rgba(%d, %d, %d, %d)" % (c.red(), c.green(), c.blue(), c.alpha())


def _soft_qcolor(color: Any, alpha: int = 30) -> QColor:
    """QPainter 用：QColor 不解析 rgba() 字符串，直接设置 alpha（0-255）。"""
    c = QColor(str(color))
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def _fmt_captured(value: Any) -> str:
    s = str(value or "").strip()
    if not s:
        return "—"
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return s[:16].replace("T", " ")


_TYPE_COLOR_KEYS = {"SWAP": "accent", "SPOT": "up", "FUTURES": "warning"}


class SymbolTableModel(QAbstractTableModel):
    """2,135 行标的模型（仅数据，不创建控件）。"""

    HEADERS = ["★", "标的", "类型", "交易状态", "最大杠杆", "最新价"]

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._rows: List[Dict[str, Any]] = []
        self._index: Dict[str, int] = {}
        self._favorites: Set[str] = set()
        self._tickers: Dict[str, Dict[str, Any]] = {}
        self._active: Set[str] = set()

    # ------------------------------------------------------------------ 基础
    def set_rows(self, rows: Sequence[Dict[str, Any]]) -> None:
        self.beginResetModel()
        self._rows = [dict(r) for r in rows if isinstance(r, dict) and r.get("symbol")]
        self._index = {str(r.get("symbol")): i for i, r in enumerate(self._rows)}
        self.endResetModel()

    def row_count(self) -> int:
        return len(self._rows)

    def row_at(self, row: int) -> Dict[str, Any]:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return {}

    def row_for(self, symbol: str) -> int:
        return int(self._index.get(str(symbol), -1))

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.HEADERS):
                return self.HEADERS[section]
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.TextAlignmentRole:
            if section == 0:
                return int(Qt.AlignmentFlag.AlignCenter)
            if section in (4, 5):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if not index.isValid():
            return None
        row = self.row_at(index.row())
        if not row:
            return None
        col = index.column()
        sym = str(row.get("symbol") or "")
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role == Qt.ItemDataRole.UserRole + 1:
            return sym in self._favorites
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return "★" if sym in self._favorites else "☆"
            if col == 1:
                return display_symbol(sym, row)
            if col == 2:
                return inst_type_label(row)
            if col == 3:
                return market_status(row)[0]
            if col == 4:
                v = to_float(row.get("max_leverage"))
                if v is None or v <= 0:
                    return "—"
                return ("%d×" % int(round(v))) if abs(v - round(v)) < 1e-6 else ("%g×" % v)
            if col == 5:
                tk = self._tickers.get(sym) if isinstance(self._tickers, dict) else None
                price = to_float((tk or {}).get("price"))
                if price is None:
                    return "—"
                return fmt_price(price, int(to_float(row.get("price_precision"), 2) or 2))
        if role == Qt.ItemDataRole.ToolTipRole and col == 4:
            v = to_float(row.get("max_leverage"))
            if v is not None and v > 0:
                return "最大杠杆 %s×（来自 OKX 标的目录；实际杠杆以 OKX 账户同步为准）" % (("%d" % int(round(v))) if abs(v - round(v)) < 1e-6 else ("%g" % v))
            return "该标的未提供最大杠杆数据"
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (0, 4, 5):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter) if col in (4, 5) else int(Qt.AlignmentFlag.AlignCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    # ------------------------------------------------------------------ 状态更新
    def _emit_all(self) -> None:
        if self._rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self._rows) - 1, len(self.HEADERS) - 1))

    def set_favorites(self, symbols: Set[str]) -> None:
        new = {str(s) for s in (symbols or set())}
        if new == self._favorites:
            return
        self._favorites = new
        self._emit_all()

    def set_tickers(self, tickers: Optional[Dict[str, Any]]) -> None:
        new = tickers if isinstance(tickers, dict) else {}
        if new is self._tickers:
            return
        self._tickers = new
        self._emit_all()

    def set_active(self, active: Set[str]) -> None:
        self._active = {str(s) for s in (active or set())}

    def favorites(self) -> Set[str]:
        return set(self._favorites)


class SymbolFilterProxy(QSortFilterProxyModel):
    """搜索（symbol/base/display/name/type）+ 类型/自选筛选。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._query = ""
        self._tab = "all"
        self._favorites: Set[str] = set()

    def set_query(self, text: str) -> None:
        q = str(text or "").strip().lower()
        if q != self._query:
            self._query = q
            self.invalidateFilter()

    def set_tab(self, tab: str) -> None:
        t = str(tab or "all")
        if t != self._tab:
            self._tab = t
            self.invalidateFilter()

    def set_favorites(self, favorites: Set[str]) -> None:
        new = {str(s) for s in (favorites or set())}
        if new != self._favorites:
            self._favorites = new
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        model = self.sourceModel()
        if not isinstance(model, SymbolTableModel):
            return True
        row = model.row_at(source_row)
        if not row:
            return False
        sym = str(row.get("symbol") or "")
        tab = self._tab
        if tab in ("SWAP", "SPOT", "FUTURES"):
            if inst_type_code(row) != tab:
                return False
        elif tab == "fav":
            if sym not in self._favorites:
                return False
        q = self._query
        if q:
            hay = " ".join(
                str(x or "")
                for x in (sym, row.get("display"), row.get("base"), row.get("quote"), row.get("name"), inst_type_label(row), row.get("trade_note"))
            ).lower()
            for tok in q.split():
                if tok not in hay:
                    return False
        return True


class SymbolRowDelegate(QStyledItemDelegate):
    """MT5 风格行绘制：★ / 标的双行 / 类型胶囊 / 交易状态 / 最新价。"""

    ROW_HEIGHT = 42

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(80, self.ROW_HEIGHT)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        p = palette(self._ui)
        row = index.data(Qt.ItemDataRole.UserRole) or {}
        if not isinstance(row, dict):
            row = {}
        col = index.column()
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bg = p["selection"] if selected else (p["hover"] if hover else p["panel"])
        painter.fillRect(rect, QColor(bg))
        painter.setPen(QPen(QColor(p["border_light"]), 1))
        painter.drawLine(rect.left() + 8, rect.bottom(), rect.right() - 8, rect.bottom())
        sym = str(row.get("symbol") or "")
        favorite = bool(index.data(Qt.ItemDataRole.UserRole + 1))
        cy = rect.center().y()

        if col == 0:
            painter.setFont(_theme.font(14, True, False, self._ui))
            painter.setPen(QColor("#D99A1A" if favorite else p["muted"]))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "★" if favorite else "☆")
            painter.restore()
            return

        if col == 1:
            display = display_symbol(sym, row)
            code = sym
            x = rect.left() + 9
            painter.setFont(_theme.font(12, True, True, self._ui))
            painter.setPen(QColor(p["text"]))
            fm = QFontMetrics(painter.font())
            painter.drawText(
                QRectF(x, rect.top() + 3, rect.width() - 14, 19),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                fm.elidedText(display, Qt.TextElideMode.ElideRight, max(40, rect.width() - 16)),
            )
            painter.setFont(_theme.font(9, False, True, self._ui))
            painter.setPen(QColor(p["muted"]))
            fm2 = QFontMetrics(painter.font())
            painter.drawText(
                QRectF(x, rect.top() + 21, rect.width() - 14, 16),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                fm2.elidedText(code, Qt.TextElideMode.ElideRight, max(40, rect.width() - 16)),
            )
            painter.restore()
            return

        if col == 2:
            label = inst_type_label(row)
            code = inst_type_code(row)
            ckey = _TYPE_COLOR_KEYS.get(code, "accent")
            color = p.get(ckey, p["accent"])
            font = _theme.font(9, True, False, self._ui)
            painter.setFont(font)
            fm = QFontMetrics(font)
            w = max(40, fm.horizontalAdvance(label) + 16)
            pill = QRectF(rect.left() + 6, cy - 10, w, 20)
            painter.setPen(QPen(_soft_qcolor(color, 120), 1))
            painter.setBrush(QBrush(_soft_qcolor(color, 28)))
            painter.drawRoundedRect(pill, 3, 3)
            painter.setPen(QColor(color))
            painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), label)
            painter.restore()
            return

        if col == 3:
            text, _role = market_status(row)
            tradable = is_tradable_meta(row)
            if tradable:
                color = p["up"]
            elif inst_type_code(row) == "SWAP":
                color = p["warning"]
            else:
                color = p["muted"]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QRectF(rect.left() + 9, cy - 2.4, 4.8, 4.8))
            font = _theme.font(10, bool(tradable), False, self._ui)
            painter.setFont(font)
            painter.setPen(QColor(color if tradable else p["text_secondary"]))
            fm = QFontMetrics(font)
            painter.drawText(
                QRectF(rect.left() + 19, rect.top(), rect.width() - 24, rect.height()),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                fm.elidedText(text, Qt.TextElideMode.ElideRight, max(30, rect.width() - 24)),
            )
            painter.restore()
            return

        if col == 4:
            v = to_float(row.get("max_leverage"))
            if v is None or v <= 0:
                painter.setFont(_theme.font(10, False, True, self._ui))
                painter.setPen(QColor(p["muted"]))
                painter.drawText(rect.adjusted(0, 0, -10, 0), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), "—")
            else:
                txt = ("%d×" % int(round(v))) if abs(v - round(v)) < 1e-6 else ("%g×" % v)
                painter.setFont(_theme.font(10, True, True, self._ui))
                painter.setPen(QColor(p["accent"] if v >= 50 else p["text_secondary"]))
                painter.drawText(rect.adjusted(0, 0, -10, 0), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), txt)
            painter.restore()
            return

        if col == 5:
            tk = (self._ui.get("_browser_tickers") or {}).get(sym) if isinstance(self._ui.get("_browser_tickers"), dict) else None
            # 最新价：由 MainWindow 注入到 delegate.tickers
            tk = self.tickers.get(sym) if hasattr(self, "tickers") else None  # type: ignore[attr-defined]
            price = to_float((tk or {}).get("price"))
            if price is None:
                painter.setFont(_theme.font(10, False, True, self._ui))
                painter.setPen(QColor(p["muted"]))
                painter.drawText(rect.adjusted(0, 0, -12, 0), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), "—")
            else:
                prec = int(to_float(row.get("price_precision"), 2) or 2)
                chg = to_float((tk or {}).get("change_pct_24h"))
                color = p["text"]
                if chg is not None:
                    color = p["up"] if chg > 0 else (p["down"] if chg < 0 else p["text"])
                painter.setFont(_theme.font(11, True, True, self._ui))
                painter.setPen(QColor(color))
                painter.drawText(
                    rect.adjusted(0, 0, -12, 0),
                    int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                    fmt_price(price, prec),
                )
            painter.restore()
            return
        painter.restore()


class SymbolBrowserDialog(QDialog):
    """非模态「全部标的」浏览器（单例由 MainWindow 持有）。"""

    activated = Signal(str, object, bool)  # symbol, meta, select_main
    favoritesChanged = Signal(dict)
    catalogLoaded = Signal(dict)
    errorOccurred = Signal(str)

    def __init__(
        self,
        bridge: Any,
        ui: Optional[Dict[str, Any]] = None,
        favorites: Optional[Dict[str, Any]] = None,
        symbols: Optional[Sequence[Dict[str, Any]]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        summary: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._closing = False
        self._favorites: Dict[str, Any] = self._norm_favorites(favorites) if isinstance(favorites, dict) else {"groups": [], "items": {}}
        self._active: Set[str] = set()
        self._active_meta: Dict[str, Dict[str, Any]] = {}
        self._catalog: List[Dict[str, Any]] = []
        self._catalog_syms: Set[str] = set()
        self._summary: Dict[str, Any] = {}
        self._tickers: Dict[str, Dict[str, Any]] = {}
        self._loaded = False
        self._loading = False
        self._error = ""
        self._busy = False
        self._tab = "all"
        self._query = ""
        self._selected_symbol = ""
        self._chips: Dict[str, QPushButton] = {}
        self._chip_group: Optional[QButtonGroup] = None

        self.setWindowTitle("全部标的 · TradingFlow")
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setMinimumSize(920, 580)
        self.resize(1140, 780)
        p = palette(self._ui)
        self.setStyleSheet(
            """
QDialog { background: %(panel)s; }
QWidget#browserRoot { background: %(panel)s; }
QLineEdit { min-height: 24px; }
QTableView#symbolTable { background: %(panel)s; border: 1px solid %(border_light)s; border-radius: 3px;
                         selection-background-color: %(selection)s; selection-color: %(text)s; outline: 0; }
QTableView#symbolTable::item { border: none; padding: 0; }
QHeaderView::section { background: %(panel_alt)s; color: %(text_secondary)s; border: none;
                       border-bottom: 1px solid %(border)s; padding: 5px 8px; font-weight: 600; font-size: 11px; }
QScrollBar:vertical { background: #F1F4F7; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #C2CCD8; min-height: 26px; border-radius: 4px; margin: 2px; }
""" % p
        )

        self.model = SymbolTableModel(self._ui)
        self.proxy = SymbolFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.delegate = SymbolRowDelegate(self._ui)
        self.delegate.tickers = {}
        self.delegate.setParent(self)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)
        self._root_layout = root

        # ---- 标题 + 摘要 + 来源
        head = QHBoxLayout()
        head.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        trow = QHBoxLayout()
        trow.setSpacing(7)
        title = make_label("全部标的", None, size=17, bold=True, ui=self._ui)
        title.setStyleSheet("color: %s;" % p["text"])
        trow.addWidget(title)
        self.total_badge = make_badge("—", "badge-blue")
        self.total_badge.setFont(_theme.font(10, True, True, self._ui))
        trow.addWidget(self.total_badge)
        trow.addStretch(1)
        title_col.addLayout(trow)
        self.summary_label = make_label("加载中…", "muted", size=9, ui=self._ui)
        title_col.addWidget(self.summary_label)
        head.addLayout(title_col, 1)
        self.source_label = make_label("来源 OKX 公共产品（只读）", "muted", size=9, ui=self._ui)
        self.source_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.source_label)
        root.addLayout(head)

        # ---- 类型 tabs + 搜索
        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(4)
        self.chip_host = QWidget()
        self.chip_layout = QHBoxLayout(self.chip_host)
        self.chip_layout.setContentsMargins(0, 0, 0, 0)
        self.chip_layout.setSpacing(4)
        tabs_row.addWidget(self.chip_host, 1)
        root.addLayout(tabs_row)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索 symbol / 币种 / 名称（如 BTC、ETH、永续、USDT）…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFont(_theme.font(11, False, False, self._ui))
        self.search_edit.setMinimumHeight(30)
        self.search_edit.textChanged.connect(self._on_search_changed)
        search_row.addWidget(self.search_edit, 1)
        self.shown_label = make_label("显示 —", "muted", size=9, mono=True, ui=self._ui)
        search_row.addWidget(self.shown_label)
        root.addLayout(search_row)

        # ---- 内容栈：加载 / 错误 / 空态 / 表格
        self.stack = QStackedWidget()
        self.loading_page = EmptyState("正在加载全部标的…", "从 OKX 公共产品目录读取 2,135 个现货 / 永续 / 交割合约。", glyph="◇", ui=self._ui)
        self.stack.addWidget(self.loading_page)
        self.error_page = QWidget()
        ep = QVBoxLayout(self.error_page)
        ep.setContentsMargins(0, 0, 0, 0)
        ep.setSpacing(8)
        self.error_state = EmptyState("无法加载全部标的", "", glyph="◇", ui=self._ui)
        ep.addWidget(self.error_state, 1)
        erow = QHBoxLayout()
        erow.addStretch(1)
        self.retry_btn = make_button("重试", variant="primary")
        self.retry_btn.clicked.connect(self.refresh_catalog)
        erow.addWidget(self.retry_btn)
        erow.addStretch(1)
        ep.addLayout(erow)
        ep.addStretch(1)
        self.stack.addWidget(self.error_page)
        self.empty_page = QWidget()
        np = QVBoxLayout(self.empty_page)
        np.setContentsMargins(0, 0, 0, 0)
        np.setSpacing(8)
        self.empty_state = EmptyState("没有匹配的标的", "试试更换关键词，或切换类型 / 自选筛选。", glyph="◇", ui=self._ui)
        np.addWidget(self.empty_state, 1)
        nrow = QHBoxLayout()
        nrow.addStretch(1)
        self.clear_filter_btn = make_button("清空筛选", variant="primary")
        self.clear_filter_btn.clicked.connect(self._clear_filters)
        nrow.addWidget(self.clear_filter_btn)
        nrow.addStretch(1)
        np.addLayout(nrow)
        np.addStretch(1)
        self.stack.addWidget(self.empty_page)
        self.table = QTableView()
        self.table.setObjectName("symbolTable")
        self.table.setModel(self.proxy)
        self.table.setItemDelegate(self.delegate)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setMouseTracking(True)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(SymbolRowDelegate.ROW_HEIGHT)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setStretchLastSection(False)
        hh.setFixedHeight(30)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 46)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 126)
        self.table.setColumnWidth(4, 92)
        self.table.setColumnWidth(5, 132)
        self.table.clicked.connect(self._on_table_clicked)
        self.table.doubleClicked.connect(self._on_table_double_clicked)
        self.table.selectionModel().currentRowChanged.connect(self._on_current_changed)
        self.stack.addWidget(self.table)
        root.addWidget(self.stack, 1)

        # ---- 底部状态 + 操作
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status_label = make_label("双击标的或点击「查看 K 线」→ 激活并加入自选；仅行情品种可看行情，不可下单。", "muted", size=9, ui=self._ui)
        self.status_label.setSizePolicy(self.status_label.sizePolicy().horizontalPolicy(), self.status_label.sizePolicy().verticalPolicy())
        foot.addWidget(self.status_label, 1)
        self.view_btn = make_button("查看 K 线", variant="primary", tooltip="激活该标的、加入自选并切换主图/下单票/盘口", min_height=30)
        self.view_btn.setFont(_theme.font(11, True, False, self._ui))
        self.view_btn.setEnabled(False)
        self.view_btn.clicked.connect(self._on_view_clicked)
        self.close_btn = make_button("关闭", tooltip="关闭浏览器（主窗口继续运行）")
        self.close_btn.clicked.connect(self.close)
        foot.addWidget(self.view_btn)
        foot.addWidget(self.close_btn)
        root.addLayout(foot)

        self._apply_state(None, snapshot, summary, symbols)
        self._set_stack("loading")
        self._rebuild_chips()
        self._apply_filter()

    # ==================================================================
    # 状态同步
    # ==================================================================
    def _norm_favorites(self, fav: Any) -> Dict[str, Any]:
        data = fav if isinstance(fav, dict) else {}
        groups: List[Dict[str, str]] = []
        for g in data.get("groups") or []:
            if isinstance(g, dict) and g.get("id") and g.get("name"):
                groups.append({"id": str(g["id"]), "name": str(g["name"])})
        gids = {g["id"] for g in groups}
        items: Dict[str, str] = {}
        for sym, gid in (data.get("items") or {}).items():
            if gid is not None and str(gid) in gids:
                items[str(sym)] = str(gid)
        return {"groups": groups, "items": items}

    def _apply_state(
        self,
        favorites: Optional[Dict[str, Any]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        summary: Optional[Dict[str, Any]] = None,
        symbols: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> None:
        if favorites is not None:
            self._favorites = self._norm_favorites(favorites)
        if symbols is not None:
            self._active_meta = {str(s.get("symbol")): dict(s) for s in symbols if isinstance(s, dict) and s.get("symbol")}
            self._active = set(self._active_meta.keys())
        if snapshot is not None and isinstance(snapshot, dict):
            tk = snapshot.get("tickers") if isinstance(snapshot.get("tickers"), dict) else {}
            self._tickers = tk
            self.delegate.tickers = tk
            self.model.set_tickers(tk)
        if isinstance(summary, dict):
            if isinstance(summary.get("summary"), dict):
                summary = summary["summary"]
            if summary:
                self._summary = dict(summary)
        self.model.set_favorites(set((self._favorites.get("items") or {}).keys()))
        self.proxy.set_favorites(set((self._favorites.get("items") or {}).keys()))
        self.model.set_active(self._active)
        self._update_summary()

    def sync_state(
        self,
        *,
        favorites: Optional[Dict[str, Any]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        summary: Optional[Dict[str, Any]] = None,
        symbols: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> None:
        """主窗快照/收藏/激活列表变化时同步浏览器（不重读目录）。"""
        if self._closing:
            return
        if self._busy:
            # 激活/保存途中仅同步价格，避免打断当前操作
            if snapshot is not None and isinstance(snapshot, dict):
                tk = snapshot.get("tickers") if isinstance(snapshot.get("tickers"), dict) else {}
                self._tickers = tk
                self.delegate.tickers = tk
                self.model.set_tickers(tk)
            return
        self._apply_state(favorites, snapshot, summary, symbols)
        if self._loaded:
            self._rebuild_chips()
            self._apply_filter()

    def update_snapshot(self, snapshot: Optional[Dict[str, Any]]) -> None:
        if self._closing or not isinstance(snapshot, dict):
            return
        tk = snapshot.get("tickers") if isinstance(snapshot.get("tickers"), dict) else {}
        if tk is self._tickers:
            return
        self._tickers = tk
        self.delegate.tickers = tk
        self.model.set_tickers(tk)

    def _update_summary(self) -> None:
        s = self._summary or {}
        total = int(to_float(s.get("total"), 0) or 0)
        counts = s.get("counts") if isinstance(s.get("counts"), dict) else {}
        try:
            c_spot = int(counts.get("SPOT", 0) or 0)
            c_swap = int(counts.get("SWAP", 0) or 0)
            c_fut = int(counts.get("FUTURES", 0) or 0)
        except Exception:
            c_spot = c_swap = c_fut = 0
        tradable = int(to_float(s.get("tradable"), 0) or 0)
        if total:
            self.total_badge.setText("{:,}".format(total))
            self.total_badge.setToolTip("全部标的数量（OKX 公共产品目录）")
            self.summary_label.setText(
                "永续 {swap:,} · 现货 {spot:,} · 交割 {fut:,} · 可交易 {tr:,}".format(swap=c_swap, spot=c_spot, fut=c_fut, tr=tradable)
            )
        elif self._catalog:
            self.total_badge.setText("{:,}".format(len(self._catalog)))
            self.summary_label.setText("共 {:,} 个产品".format(len(self._catalog)))
        src = str(s.get("source") or "").strip()
        cap = _fmt_captured(s.get("captured_at"))
        if src:
            self.source_label.setText("来源 OKX 公共产品 · 快照 %s" % cap)
            self.source_label.setToolTip("%s\n快照时间：%s" % (src, cap))
        else:
            self.source_label.setText("来源 OKX 公共产品（只读）")
            self.source_label.setToolTip("数据源：OKX 公共产品接口 / 内置目录")

    # ==================================================================
    # 打开 / 加载
    # ==================================================================
    def open_browser(self) -> None:
        self.show()
        try:
            self.raise_()
            self.activateWindow()
        except Exception:
            pass
        if not self._loaded and not self._loading:
            self.refresh_catalog()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._loaded and not self._loading:
            QTimer.singleShot(0, self.refresh_catalog)

    def refresh_catalog(self) -> None:
        if self._closing or self._loading:
            return
        self._loading = True
        self._error = ""
        self._set_stack("loading")
        self.loading_page.set_text("正在加载全部标的…", "从 OKX 公共产品目录读取现货 / 永续 / 交割合约。")
        self.status_label.setText("正在加载全部标的…")
        self.view_btn.setEnabled(False)

        def task() -> Dict[str, Any]:
            cat = self.bridge.catalog()
            if isinstance(cat, dict):
                cat = cat.get("instruments") or cat.get("rows") or cat.get("items") or []
            summary: Dict[str, Any] = {}
            fn = getattr(self.bridge, "catalog_summary", None)
            if callable(fn):
                try:
                    summary = fn() or {}
                except Exception:
                    summary = {}
            return {"catalog": list(cat or []), "summary": summary if isinstance(summary, dict) else {}}

        run_async(task, on_ok=self._on_catalog_ok, on_error=self._on_catalog_err, owner=self)

    def _on_catalog_ok(self, result: Any) -> None:
        self._loading = False
        if self._closing:
            return
        if not isinstance(result, dict):
            self._on_catalog_err("标的目录返回格式异常")
            return
        rows = [dict(r) for r in (result.get("catalog") or []) if isinstance(r, dict) and r.get("symbol")]
        summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
        self._catalog = rows
        self._catalog_syms = {str(r.get("symbol")) for r in rows}
        if summary:
            self._summary = summary
        elif rows:
            counts = {"SPOT": 0, "SWAP": 0, "FUTURES": 0}
            for r in rows:
                c = inst_type_code(r)
                if c in counts:
                    counts[c] += 1
            self._summary = {"total": len(rows), "counts": counts, "tradable": sum(1 for r in rows if is_tradable_meta(r))}
        self._loaded = True
        self._error = ""
        self.model.set_rows(rows)
        self._apply_state(self._favorites, None, self._summary, None)
        self._rebuild_chips()
        self._apply_filter()
        self._update_summary()
        self.catalogLoaded.emit(dict(self._summary or {}))
        self.status_label.setText("已加载 {:,} 个标的 · 双击或「查看 K 线」激活并加入自选；仅行情品种不可下单。".format(len(rows)))

    def _on_catalog_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._loading = False
        if self._closing:
            return
        self._error = str(message or "加载失败")
        self.model.set_rows([])
        self._loaded = False
        self.error_state.set_text("无法加载全部标的", "%s\n请检查后端/网络后点击「重试」。" % shorten(self._error, 120))
        self._set_stack("error")
        self.status_label.setText("加载失败：%s" % shorten(self._error, 90))
        self.update_summary_failed = True

    # ==================================================================
    # 筛选 / tabs
    # ==================================================================
    def _set_stack(self, which: str) -> None:
        self.stack.setCurrentIndex({"loading": 0, "error": 1, "empty": 2, "table": 3}.get(which, 3))

    def _rebuild_chips(self) -> None:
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
        p = palette(self._ui)
        dt = {"SWAP": "永续", "SPOT": "现货", "FUTURES": "交割"}
        counts = {"all": len(self._catalog), "SWAP": 0, "SPOT": 0, "FUTURES": 0, "fav": 0}
        for r in self._catalog:
            c = inst_type_code(r)
            if c in counts:
                counts[c] += 1
        counts["fav"] = sum(1 for s in (self._favorites.get("items") or {}) if s in self._catalog_syms)
        entries: List[Tuple[str, str]] = [
            ("all", "全部 {:,}".format(counts["all"])),
            ("SWAP", "永续 {:,}".format(counts["SWAP"])),
            ("SPOT", "现货 {:,}".format(counts["SPOT"])),
            ("FUTURES", "交割 {:,}".format(counts["FUTURES"])),
            ("fav", "★ 自选 {:,}".format(counts["fav"])),
        ]
        for key, text in entries:
            b = QPushButton(text)
            b.setProperty("variant", "tool")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(_theme.font(10, True, False, self._ui))
            b.setToolTip("筛选类型：%s" % text)
            if key == self._tab:
                b.setChecked(True)
            b.clicked.connect(lambda _checked=False, k=key: self._on_tab(k))
            self._chip_group.addButton(b)
            self.chip_layout.addWidget(b)
            self._chips[key] = b
        self.chip_layout.addStretch(1)
        if self._tab not in self._chips:
            self._tab = "all"

    def _on_tab(self, key: str) -> None:
        self._tab = str(key or "all")
        self.proxy.set_tab(self._tab)
        self._apply_filter()

    def _on_search_changed(self, text: str) -> None:
        self._query = str(text or "").strip()
        self.proxy.set_query(self._query)
        self._apply_filter()

    def _clear_filters(self) -> None:
        self._tab = "all"
        self._query = ""
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        if self._chip_group is not None and "all" in self._chips:
            self._chips["all"].setChecked(True)
        self.proxy.set_tab("all")
        self.proxy.set_query("")
        self._apply_filter()

    def _apply_filter(self) -> None:
        if not self._loaded:
            return
        if not self.table.currentIndex().isValid():
            self._selected_symbol = ""
        rows = self.proxy.rowCount()
        total = self.model.row_count()
        self.shown_label.setText("显示 {:,} / {:,}".format(rows, total))
        if rows == 0:
            if self._tab == "fav":
                self.empty_state.set_text("还没有自选标的", "在列表点击 ★ 或「查看 K 线」即可把标的加入自选。")
            elif self._query:
                self.empty_state.set_text("没有匹配「%s」的标的" % shorten(self._query, 24), "试试更短的代码/币种（如 BTC、ETH），或切换类型筛选。")
            else:
                self.empty_state.set_text("该类型暂无标的", "切换其他类型或点击「清空筛选」。")
            self._set_stack("empty")
        else:
            self._set_stack("table")
        self._sync_view_btn()

    def _sync_view_btn(self) -> None:
        self.view_btn.setEnabled(bool(self._selected_symbol) and not self._busy and self._loaded)
        self.view_btn.setText("激活中…" if self._busy else "查看 K 线")

    # ==================================================================
    # 选择 / 查看 / 星标
    # ==================================================================
    def _row_from_proxy(self, index: QModelIndex) -> Dict[str, Any]:
        if not index.isValid():
            return {}
        src = self.proxy.mapToSource(index)
        if not src.isValid():
            return {}
        return self.model.row_at(src.row())

    def _on_current_changed(self, current: QModelIndex, previous: QModelIndex) -> None:
        row = self._row_from_proxy(current)
        self._selected_symbol = str(row.get("symbol") or "")
        self._sync_view_btn()

    def _on_table_clicked(self, index: QModelIndex) -> None:
        if index.isValid() and index.column() == 0:
            row = self._row_from_proxy(index)
            sym = str(row.get("symbol") or "")
            if sym:
                self._toggle_star(sym)

    def _on_table_double_clicked(self, index: QModelIndex) -> None:
        row = self._row_from_proxy(index)
        sym = str(row.get("symbol") or "")
        if sym:
            self._begin_activate(sym, select_main=True, add_favorite=True)

    def _on_view_clicked(self) -> None:
        if self._selected_symbol:
            self._begin_activate(self._selected_symbol, select_main=True, add_favorite=True)

    def select_symbol_row(self, symbol: str) -> bool:
        """定位并选中某标的（供测试/快捷定位使用）。"""
        sym = str(symbol or "")
        src_row = self.model.row_for(sym)
        if src_row < 0:
            return False
        self._tab = "all"
        self._query = ""
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        if "all" in self._chips:
            self._chips["all"].setChecked(True)
        self.proxy.set_tab("all")
        self.proxy.set_query("")
        self._apply_filter()
        idx = self.proxy.mapFromSource(self.model.index(src_row, 1))
        if not idx.isValid():
            return False
        self.table.setCurrentIndex(idx)
        self.table.scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtCenter)
        self._selected_symbol = sym
        self._sync_view_btn()
        return True

    def _default_group_id(self) -> str:
        groups = self._favorites.get("groups") or []
        if groups:
            return str(groups[0].get("id"))
        gid = "watch"
        existing = {g.get("id") for g in groups}
        n = 2
        while gid in existing:
            gid = "watch%d" % n
            n += 1
        self._favorites.setdefault("groups", []).append({"id": gid, "name": "自选"})
        return gid

    def _toggle_star(self, symbol: str) -> None:
        if self._busy or self._closing:
            return
        sym = str(symbol or "")
        if not sym:
            return
        items = self._favorites.get("items") or {}
        is_fav = sym in items
        if is_fav:
            # 移出自选：无需激活；直接保存
            data = copy.deepcopy(self._favorites)
            data.setdefault("items", {}).pop(sym, None)
            self._busy = True
            self.table.setEnabled(False)
            self._sync_view_btn()
            self.status_label.setText("正在移出自选：%s…" % display_symbol(sym, self._catalog_row(sym)))
            run_async(lambda: self.bridge.update_favorites(data), on_ok=self._on_star_off_ok, on_error=self._on_star_off_err, owner=self)
        else:
            self._begin_activate(sym, select_main=False, add_favorite=True)

    def _catalog_row(self, symbol: str) -> Dict[str, Any]:
        for r in self._catalog:
            if r.get("symbol") == symbol:
                return r
        return self._active_meta.get(symbol) or {"symbol": symbol}

    def _on_star_off_ok(self, result: Any) -> None:
        self._busy = False
        self.table.setEnabled(True)
        if self._closing:
            return
        saved = result.get("favorites", result) if isinstance(result, dict) else None
        if isinstance(saved, dict):
            self._favorites = self._norm_favorites(saved)
        self.model.set_favorites(set((self._favorites.get("items") or {}).keys()))
        self.proxy.set_favorites(set((self._favorites.get("items") or {}).keys()))
        self._rebuild_chips()
        self._apply_filter()
        self.status_label.setText("已移出自选（标的仍保留在全部标的中，可随时重新加入）。")
        self.favoritesChanged.emit(copy.deepcopy(self._favorites))
        self._sync_view_btn()

    def _on_star_off_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._busy = False
        self.table.setEnabled(True)
        if self._closing:
            return
        self.status_label.setText("移出自选失败：%s" % shorten(str(message or "请稍后重试"), 90))
        self.errorOccurred.emit("移出自选失败：%s" % (message or "请稍后重试"))
        self._sync_view_btn()

    # ------------------------------------------------------------------ 激活流程
    def _begin_activate(self, symbol: str, *, select_main: bool, add_favorite: bool) -> None:
        if self._busy or self._closing:
            return
        sym = str(symbol or "")
        if not sym:
            return
        self._busy = True
        self.table.setEnabled(False)
        self._sync_view_btn()
        row = self._catalog_row(sym)
        self.status_label.setText("正在激活 %s（%s）…" % (display_symbol(sym, row), inst_type_label(row)))
        run_async(lambda: self.bridge.activate_symbol(sym), on_ok=lambda res: self._on_activated(sym, res, select_main, add_favorite), on_error=lambda msg, info: self._on_activate_err(sym, msg, info), owner=self)

    def _on_activate_err(self, symbol: str, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._busy = False
        self.table.setEnabled(True)
        if self._closing:
            return
        self.status_label.setText("激活失败：%s" % shorten(str(message or "请稍后重试"), 100))
        self.errorOccurred.emit("激活 %s 失败：%s" % (symbol, message or "请稍后重试"))
        self._sync_view_btn()

    def _on_activated(self, symbol: str, result: Any, select_main: bool, add_favorite: bool) -> None:
        if self._closing:
            self._busy = False
            return
        res = result if isinstance(result, dict) else {}
        meta = res.get("meta") if isinstance(res.get("meta"), dict) else None
        if not meta:
            meta = dict(self._catalog_row(symbol))
        meta.setdefault("symbol", symbol)
        self._active.add(symbol)
        self._active_meta[symbol] = dict(meta)
        row = self._catalog_row(symbol)
        if add_favorite and symbol not in (self._favorites.get("items") or {}):
            data = copy.deepcopy(self._favorites)
            gid = self._default_group_id()
            data.setdefault("items", {})[symbol] = gid
            self.status_label.setText("已激活 %s · 正在加入自选…" % display_symbol(symbol, meta))
            run_async(
                lambda: self.bridge.update_favorites(data),
                on_ok=lambda saved: self._on_fav_saved(symbol, meta, select_main, saved),
                on_error=lambda msg, info: self._on_fav_err(symbol, meta, select_main, msg),
                owner=self,
            )
            return
        self._busy = False
        self.table.setEnabled(True)
        self._finish_activation(symbol, meta, select_main, fav_ok=True, fav_error="")

    def _on_fav_saved(self, symbol: str, meta: Dict[str, Any], select_main: bool, result: Any) -> None:
        saved = result.get("favorites", result) if isinstance(result, dict) else None
        if isinstance(saved, dict):
            self._favorites = self._norm_favorites(saved)
        self._busy = False
        self.table.setEnabled(True)
        self.model.set_favorites(set((self._favorites.get("items") or {}).keys()))
        self.proxy.set_favorites(set((self._favorites.get("items") or {}).keys()))
        self._rebuild_chips()
        self._apply_filter()
        self.favoritesChanged.emit(copy.deepcopy(self._favorites))
        self._finish_activation(symbol, meta, select_main, fav_ok=True, fav_error="")

    def _on_fav_err(self, symbol: str, meta: Dict[str, Any], select_main: bool, message: str) -> None:
        self._busy = False
        self.table.setEnabled(True)
        self._finish_activation(symbol, meta, select_main, fav_ok=False, fav_error=str(message or "加入自选失败"))
        self.errorOccurred.emit("已激活 %s，但加入自选失败：%s" % (symbol, message or "请稍后重试"))

    def _finish_activation(self, symbol: str, meta: Dict[str, Any], select_main: bool, *, fav_ok: bool, fav_error: str) -> None:
        if self._closing:
            return
        disp = display_symbol(symbol, meta)
        if fav_ok:
            self.status_label.setText("已激活 %s · 已加入自选%s。" % (disp, "，正在切换主图" if select_main else ""))
        else:
            self.status_label.setText("已激活 %s（加入自选失败：%s）。" % (disp, shorten(fav_error, 60)))
        self._sync_view_btn()
        self.activated.emit(symbol, dict(meta), bool(select_main))
        if select_main:
            self.hide()

    # ------------------------------------------------------------------ 关闭 / 清理
    def closeEvent(self, event: Any) -> None:  # noqa: N802
        # 非模态：关闭仅隐藏，目录缓存保留，下次打开即时显示
        event.ignore()
        self.hide()

    def shutdown(self) -> None:
        self._closing = True
        self._busy = False
        try:
            self.hide()
        except Exception:
            pass


__all__ = ["SymbolBrowserDialog", "SymbolTableModel", "SymbolFilterProxy", "SymbolRowDelegate"]
