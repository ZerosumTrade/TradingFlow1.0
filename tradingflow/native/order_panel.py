"""右侧交易侧栏：账户 strip、MT5 风格下单票、持仓 / 委托 tabs。

* 所有开仓 / 平仓都通过 ``OrderConfirmDialog`` 二次确认，并由对话框异步调用后端；
* 实盘总开关未武装（未 armed）时开仓按钮禁用、平仓仍可用（仍需确认）；
* 回测模式下账户区显示上次回测摘要，不显示假余额，下单票禁用并提示；
* 界面状态始终来自最新 snapshot（live / armed / auto / 账户 / 持仓 / 委托）。
"""
from __future__ import annotations

import copy
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .bridge import run_async
from ..backtest.metrics import result_annualized_return_pct, result_long_short_stats
from .dialogs import ConfirmDialog, OrderConfirmDialog, _soft
from .leverage_popup import LeveragePopup
from .order_panel_helpers import (
    _LEVERAGE_NOTE,
    _decimals_for_step,
    _lev_sanitize,
    _lev_text,
    _quick_leverages,
    _set_elided,
)
from .widgets import (
    EmptyState,
    Segmented,
    action_label,
    clear_layout,
    display_symbol,
    env_state,
    fmt_lots,
    fmt_num,
    fmt_pct,
    fmt_price,
    fmt_signed,
    fmt_time,
    inst_type_label,
    inst_type_role,
    is_tradable_meta,
    make_badge,
    make_button,
    make_label,
    market_status_note,
    palette,
    repolish,
    set_badge,
    to_float,
)


class OrderPanel(QWidget):
    orderSucceeded = Signal(object)  # {"order": {...}, "snapshot": {...}}
    toastRequested = Signal(str, str)  # message, kind
    errorRequested = Signal(str, str)  # title, message
    refreshRequested = Signal()
    resetRiskRequested = Signal()
    riskSettingsRequested = Signal()  # v5.2：打开风控设置（参数/OKX 限速/锁定）
    showBacktestRequested = Signal()
    popoutRequested = Signal()
    snapshotPatched = Signal(dict)  # v4.1：杠杆设置成功后即时同步主窗 snapshot（保留其它字段）

    def __init__(self, bridge: Any, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._boot: Dict[str, Any] = {}
        self._snap: Dict[str, Any] = {}
        self._symbols: List[Dict[str, Any]] = []
        self._symbol_map: Dict[str, Dict[str, Any]] = {}
        self._symbol = ""
        self._meta: Dict[str, Any] = {}
        self._tradable = True
        self._mode = "live"
        self._armed = False
        self._auto = False
        self._busy = False
        self._updating = False
        self._closing = False
        self._order_type = "market"
        self._est: Dict[str, Any] = {}
        self._quick_lots: List[float] = []
        self._latest_result: Optional[Dict[str, Any]] = None
        self._tickers: Dict[str, Dict[str, Any]] = {}
        self._positions: List[Dict[str, Any]] = []
        self._orders: List[Dict[str, Any]] = []
        self._account: Optional[Dict[str, Any]] = None
        self._risk: Dict[str, Any] = {}
        self._engine_error: Optional[str] = None
        self._engine_running = False
        self._pos_sig: Any = None
        self._ord_sig: Any = None
        self._bt_sig: Any = None
        self._lev_popup: Optional[LeveragePopup] = None
        self._lev_busy = False
        self._lev_token = 0
        self._lev_last_error: Optional[Tuple[str, str]] = None

        self.setObjectName("orderPanel")
        self.setMinimumWidth(316)
        self._apply_style()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- 账户 strip（live / backtest 两页）
        self.acct_strip = QFrame()
        self.acct_strip.setProperty("role", "acct")
        self.acct_strip.setObjectName("acctStrip")
        al = QVBoxLayout(self.acct_strip)
        al.setContentsMargins(12, 7, 12, 8)
        al.setSpacing(0)
        self.acct_stack = QStackedWidget()
        self.acct_stack.addWidget(self._build_live_account())
        self.acct_stack.addWidget(self._build_bt_account())
        al.addWidget(self.acct_stack)
        root.addWidget(self.acct_strip)

        # ---------------- 下单票
        self.ticket = QWidget()
        self.ticket.setObjectName("ticketBox")
        tl = QVBoxLayout(self.ticket)
        tl.setContentsMargins(12, 8, 12, 8)
        tl.setSpacing(6)
        self._build_ticket(tl)
        self.ticket.setMinimumWidth(0)
        self.ticket_scroll = QScrollArea()
        self.ticket_scroll.setObjectName("orderTicketScroll")
        self.ticket_scroll.setWidgetResizable(True)
        self.ticket_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.ticket_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ticket_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.ticket_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.ticket_scroll.setWidget(self.ticket)
        root.addWidget(self.ticket_scroll, 0)

        # ---------------- 持仓 / 委托
        self.tabs_frame = QWidget()
        self.tabs_frame.setObjectName("tabsFrame")
        tbl = QVBoxLayout(self.tabs_frame)
        tbl.setContentsMargins(0, 0, 0, 0)
        tbl.setSpacing(0)
        self.tabs_head = QWidget()
        self.tabs_head.setObjectName("tabsHead")
        th = QHBoxLayout(self.tabs_head)
        th.setContentsMargins(8, 3, 8, 0)
        th.setSpacing(2)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self.pos_tab_btn = QPushButton("持仓")
        self.ord_tab_btn = QPushButton("委托")
        for b in (self.pos_tab_btn, self.ord_tab_btn):
            b.setProperty("variant", "tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(_theme.font(11, True, False, self._ui))
            self._tab_group.addButton(b)
            th.addWidget(b)
        th.addStretch(1)
        self.tabs_refresh = make_label("", "muted", size=9, ui=self._ui)
        th.addWidget(self.tabs_refresh)
        tbl.addWidget(self.tabs_head)
        self.tabs_stack = QStackedWidget()
        self.positions_page = self._make_list_page("posScroll", "posLayout")
        self.orders_page = self._make_list_page("ordScroll", "ordLayout")
        self.tabs_stack.addWidget(self.positions_page[0])
        self.tabs_stack.addWidget(self.orders_page[0])
        tbl.addWidget(self.tabs_stack, 1)
        self.pos_tab_btn.setChecked(True)
        self.pos_tab_btn.clicked.connect(lambda: self._switch_tab(0))
        self.ord_tab_btn.clicked.connect(lambda: self._switch_tab(1))
        root.addWidget(self.tabs_frame, 1)

        self.set_symbol("")
        self._sync_ticket_state()
        self._render_positions(force=True)
        self._render_orders(force=True)
        self._render_leverage_ui()

    def _refit_elided(self) -> None:
        for label in self.findChildren(QLabel):
            full = label.property("fullText")
            if full is not None:
                _set_elided(label, full)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._refit_elided()
        QTimer.singleShot(0, self._refit_elided)

    # ------------------------------------------------------------------ 样式
    def _apply_style(self) -> None:
        p = palette(self._ui)
        self.setStyleSheet(
            """
QWidget#orderPanel { background: %(panel)s; }
QWidget#ticketBox { background: %(panel)s; border: none; }
QWidget#tabsHead { background: %(panel_alt)s; border-top: 1px solid %(border_light)s; border-bottom: 1px solid %(border_light)s; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QFrame#posRow, QFrame#ordRow { background: %(panel_alt)s; border: 1px solid %(border_light)s; border-radius: 3px; }
QFrame#posRow:hover, QFrame#ordRow:hover { border-color: %(border)s; }
QPushButton#buyBtn:disabled, QPushButton#sellBtn:disabled { background: %(window)s; color: %(muted)s; border: 1px solid %(border_light)s; }
""" % p
        )
        # 平仓按钮：红 / 绿描边
        if hasattr(self, "close_long_btn"):
            self.close_long_btn.setStyleSheet(
                "QPushButton { color: %(down)s; border: 1px solid %(down_border)s; background: %(panel)s; font-weight: 600; }"
                " QPushButton:hover { background: %(down_soft)s; border-color: %(down)s; }"
                " QPushButton:pressed { background: %(down_soft)s; }"
                " QPushButton:disabled { color: #A6AFBB; border-color: #DCE2E9; background: %(window)s; }"
                % dict(p, down_border=_soft(p["down"], 130))
            )
            self.close_short_btn.setStyleSheet(
                "QPushButton { color: %(up)s; border: 1px solid %(up_border)s; background: %(panel)s; font-weight: 600; }"
                " QPushButton:hover { background: %(up_soft)s; border-color: %(up)s; }"
                " QPushButton:pressed { background: %(up_soft)s; }"
                " QPushButton:disabled { color: #A6AFBB; border-color: #DCE2E9; background: %(window)s; }"
                % dict(p, up_border=_soft(p["up"], 130))
            )
        if hasattr(self, "halt_row"):
            self.halt_row.setStyleSheet("QFrame#haltRow { background: %s; border: 1px solid %s; border-radius: 3px; }" % (p["down_soft"], _soft(p["down"], 120)))

    # ------------------------------------------------------------------ 账户（live）
    def _stat_label(self, caption: str) -> Tuple[QWidget, QLabel]:
        cell = QWidget()
        v = QVBoxLayout(cell)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        cap = make_label(caption, "muted", size=9, wrap=True, ui=self._ui)
        cap.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cap.setMinimumWidth(0)
        v.addWidget(cap)
        val = make_label("—", "secondary", size=11, bold=True, mono=True, ui=self._ui)
        val.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        val.setMinimumWidth(0)
        v.addWidget(val)
        return cell, val

    def _build_live_account(self) -> QWidget:
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(5)
        top.addWidget(make_label("账户权益", "eyebrow", size=9, ui=self._ui))
        self.acct_badge = make_badge("PAPER · 模拟盘", "badge-blue")
        top.addWidget(self.acct_badge)
        top.addStretch(1)
        self.risk_state_badge = make_badge("风控正常", "badge-green")
        top.addWidget(self.risk_state_badge)
        self.risk_settings_btn = make_button("风控设置", variant="ghost", tooltip="打开风控设置：调整风险参数 / OKX 每秒下单上限 / 风控锁定")
        self.risk_settings_btn.setObjectName("orderRiskSettingsBtn")
        self.risk_settings_btn.setFont(_theme.font(9, False, False, self._ui))
        self.risk_settings_btn.setFixedHeight(22)
        self.risk_settings_btn.setAutoDefault(False)
        self.risk_settings_btn.clicked.connect(self.riskSettingsRequested.emit)
        top.addWidget(self.risk_settings_btn)
        lay.addLayout(top)

        eq_row = QHBoxLayout()
        eq_row.setSpacing(4)
        self.equity_label = make_label("—", "big", size=21, bold=True, mono=True, ui=self._ui)
        self.equity_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.equity_label.setMinimumWidth(0)
        eq_row.addWidget(self.equity_label, 1)
        eq_row.addWidget(make_label("USDT", "muted", size=10, ui=self._ui), 0, Qt.AlignmentFlag.AlignBottom)
        self.leverage_label = make_label("杠杆 —", "muted", size=9, mono=True, ui=self._ui)
        eq_row.addWidget(self.leverage_label, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(eq_row)

        grid = QHBoxLayout()
        grid.setSpacing(6)
        c1, self.avail_label = self._stat_label("可用资金")
        c2, self.margin_label = self._stat_label("保证金占用")
        c3, self.risk_ratio_label = self._stat_label("风险度")
        for c in (c1, c2, c3):
            grid.addWidget(c, 1)
        lay.addLayout(grid)
        grid2 = QHBoxLayout()
        grid2.setSpacing(6)
        c4, self.pnl_label = self._stat_label("浮动盈亏")
        c5, self.drawdown_label = self._stat_label("回撤 / 上限")
        c6, self.balance_label = self._stat_label("账户余额")
        for c in (c4, c5, c6):
            grid2.addWidget(c, 1)
        lay.addLayout(grid2)

        self.halt_row = QFrame()
        self.halt_row.setObjectName("haltRow")
        hl = QHBoxLayout(self.halt_row)
        hl.setContentsMargins(7, 3, 5, 3)
        hl.setSpacing(4)
        self.halt_label = make_label("风控熔断", "down", size=10, bold=True, wrap=True, ui=self._ui)
        hl.addWidget(self.halt_label, 1)
        self.halt_btn = make_button("解除熔断", variant="danger", tooltip="确认后调用 bridge.reset_risk 重置风控状态")
        self.halt_btn.setFont(_theme.font(9, True, False, self._ui))
        self.halt_btn.setFixedHeight(22)
        self.halt_btn.clicked.connect(self.resetRiskRequested.emit)
        hl.addWidget(self.halt_btn)
        self.halt_row.setVisible(False)
        lay.addWidget(self.halt_row)
        self._apply_style()
        return host

    def _build_bt_account(self) -> QWidget:
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(5)
        top.addWidget(make_label("回测研究环境", "h2", size=13, bold=True, ui=self._ui))
        top.addWidget(make_badge("不连接账户", "badge"))
        top.addStretch(1)
        self.bt_env_badge = make_badge("回测模式", "badge-blue")
        top.addWidget(self.bt_env_badge)
        lay.addLayout(top)
        bt_note = make_label("回测不连接账户、不显示余额，不产生实盘委托。", "muted", size=10, wrap=False, ui=self._ui)
        bt_note.setToolTip("回测研究环境：不连接交易账户、不显示余额，也不产生实盘委托。")
        bt_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(bt_note)
        self.bt_title = make_label("尚未运行回测", "secondary", size=11, bold=True, ui=self._ui)
        self.bt_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bt_title.setMinimumWidth(0)
        lay.addWidget(self.bt_title)
        self.bt_stats = make_label("可在底部「策略因子」点击「运行回测」，结果会显示在「回测报告」。", "muted", size=10, wrap=False, ui=self._ui)
        self.bt_stats.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.bt_stats)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.bt_equity = make_label("", "muted", size=9, mono=True, ui=self._ui)
        row.addWidget(self.bt_equity)
        row.addStretch(1)
        self.bt_link = make_button("回测报告 →", variant="link", tooltip="切换到下方「回测报告」标签页")
        self.bt_link.setFont(_theme.font(10, True, False, self._ui))
        self.bt_link.clicked.connect(self.showBacktestRequested.emit)
        row.addWidget(self.bt_link)
        lay.addLayout(row)
        lay.addStretch(1)
        return host

    # ------------------------------------------------------------------ 下单票
    def _build_ticket(self, tl: QVBoxLayout) -> None:
        # 标题 + 武装徽标
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(make_label("下单票", "h2", size=13, bold=True, ui=self._ui))
        self.ticket_env_badge = make_badge("PAPER", "badge")
        head.addWidget(self.ticket_env_badge)
        self.tradable_badge = make_badge("仅行情", "badge-warn")
        self.tradable_badge.setToolTip("该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）")
        self.tradable_badge.setVisible(False)
        head.addWidget(self.tradable_badge)
        head.addStretch(1)
        self.armed_badge = make_badge("未武装", "badge")
        head.addWidget(self.armed_badge)
        self.popout_btn = make_button("⧉", variant="tool", tooltip="在独立窗口打开交易侧栏")
        self.popout_btn.setFixedSize(24, 24)
        self.popout_btn.setFont(_theme.font(11, False, False, self._ui))
        self.popout_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.popout_btn.clicked.connect(self.popoutRequested.emit)
        head.addWidget(self.popout_btn)
        tl.addLayout(head)

        # 标的
        sym_row = QHBoxLayout()
        sym_row.setSpacing(5)
        self.symbol_label = make_label("—", "h2", size=14, bold=True, mono=True, ui=self._ui)
        self.symbol_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.symbol_label.setMinimumWidth(0)
        sym_row.addWidget(self.symbol_label, 1)
        self.type_badge = make_badge("永续", "badge-blue")
        sym_row.addWidget(self.type_badge)
        self.contract_label = make_label("", "muted", size=9, ui=self._ui)
        self.contract_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.contract_label.setMinimumWidth(0)
        sym_row.addWidget(self.contract_label, 1)
        tl.addLayout(sym_row)

        # v4：当前标的杠杆徽标（OKX 实际杠杆 / Paper 模拟 / 回测语境）
        lev_row = QHBoxLayout()
        lev_row.setSpacing(5)
        self.ticket_leverage_badge = QPushButton("杠杆 5×（模拟）")
        self.ticket_leverage_badge.setObjectName("ticketLeverageBtn")
        self.ticket_leverage_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ticket_leverage_badge.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.ticket_leverage_badge.setFixedHeight(22)
        self.ticket_leverage_badge.setFont(_theme.font(9, True, True, self._ui))
        self.ticket_leverage_badge.setToolTip("当前标的杠杆（OKX 账户实际杠杆 / PAPER 模拟默认杠杆）· 点击选择杠杆倍数")
        self.ticket_leverage_badge.clicked.connect(self._open_leverage_popup)
        self.ticket_leverage_btn = self.ticket_leverage_badge
        lev_row.addWidget(self.ticket_leverage_badge)
        lev_row.addStretch(1)
        tl.addLayout(lev_row)

        # Bid / Ask
        quote = QFrame()
        quote.setProperty("role", "card")
        ql = QHBoxLayout(quote)
        ql.setContentsMargins(9, 5, 9, 5)
        ql.setSpacing(6)
        left = QVBoxLayout()
        left.setSpacing(0)
        left.addWidget(make_label("买价 BID", "muted", size=9, ui=self._ui))
        self.bid_label = make_label("—", "up", size=14, bold=True, mono=True, ui=self._ui)
        self.bid_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bid_label.setMinimumWidth(0)
        left.addWidget(self.bid_label)
        ql.addLayout(left, 1)
        mid = QVBoxLayout()
        mid.setSpacing(0)
        mid.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mcap = make_label("点差", "muted", size=9, ui=self._ui)
        mcap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mid.addWidget(mcap)
        self.spread_label = make_label("—", "secondary", size=11, bold=True, mono=True, ui=self._ui)
        self.spread_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.spread_label.setMinimumWidth(0)
        self.spread_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mid.addWidget(self.spread_label)
        ql.addLayout(mid, 1)
        right = QVBoxLayout()
        right.setSpacing(0)
        acap = make_label("卖价 ASK", "muted", size=9, ui=self._ui)
        acap.setAlignment(Qt.AlignmentFlag.AlignRight)
        right.addWidget(acap)
        self.ask_label = make_label("—", "down", size=14, bold=True, mono=True, ui=self._ui)
        self.ask_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.ask_label.setMinimumWidth(0)
        self.ask_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        right.addWidget(self.ask_label)
        ql.addLayout(right, 1)
        tl.addWidget(quote)

        # 手数 + 快捷
        lots_row = QHBoxLayout()
        lots_row.setSpacing(4)
        lots_row.addWidget(make_label("手数", "muted", size=10, ui=self._ui))
        self.lots_spin = QDoubleSpinBox()
        self.lots_spin.setDecimals(2)
        self.lots_spin.setRange(0.01, 500.0)
        self.lots_spin.setSingleStep(0.01)
        self.lots_spin.setValue(1.0)
        self.lots_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.lots_spin.setFixedWidth(82)
        self.lots_spin.setToolTip("手数：按品种 min_lots / lot_step / max_lots 校验")
        self.lots_spin.setKeyboardTracking(False)
        self.lots_spin.valueChanged.connect(self._on_inputs_changed)
        lots_row.addWidget(self.lots_spin)
        lots_row.addStretch(1)
        self.quick_buttons: List[QPushButton] = []
        self._quick_host = QWidget()
        self._quick_layout = QHBoxLayout(self._quick_host)
        self._quick_layout.setContentsMargins(0, 0, 0, 0)
        self._quick_layout.setSpacing(3)
        self._rebuild_quick_buttons([0.5, 1, 2, 5])
        lots_row.addWidget(self._quick_host)
        tl.addLayout(lots_row)

        # 订单类型 + 限价
        type_row = QHBoxLayout()
        type_row.setSpacing(6)
        type_row.addWidget(make_label("类型", "muted", size=10, ui=self._ui))
        self.type_seg = Segmented(
            [("market", "市价"), ("limit", "限价")],
            variant="segment",
            ui=self._ui,
            tooltips={"market": "市价单：按当前对手价成交，可能滑点", "limit": "限价单：价格偏离标记价不得超过风控上限（默认 1.5%）"},
        )
        self.market_btn = self.type_seg.buttons["market"]
        self.limit_btn = self.type_seg.buttons["limit"]
        self.type_seg.changed.connect(self._on_order_type_changed)
        type_row.addWidget(self.type_seg)
        type_row.addStretch(1)
        tl.addLayout(type_row)

        self.limit_row = QWidget()
        lrl = QHBoxLayout(self.limit_row)
        lrl.setContentsMargins(0, 0, 0, 0)
        lrl.setSpacing(5)
        lrl.addWidget(make_label("限价", "muted", size=10, ui=self._ui))
        self.price_spin = QDoubleSpinBox()
        self.price_spin.setDecimals(2)
        self.price_spin.setRange(0.0, 1e12)
        self.price_spin.setSingleStep(0.1)
        self.price_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.price_spin.setFixedWidth(118)
        self.price_spin.setToolTip("限价单委托价格（必须大于 0，且需在风控价格偏离上限内）")
        self.price_spin.setKeyboardTracking(False)
        self.price_spin.valueChanged.connect(self._on_inputs_changed)
        lrl.addWidget(self.price_spin)
        lrl.addWidget(make_label("USDT", "muted", size=9, ui=self._ui))
        lrl.addStretch(1)
        self.limit_hint = make_label("", "muted", size=9, ui=self._ui)
        lrl.addWidget(self.limit_hint)
        self.limit_row.setVisible(False)
        tl.addWidget(self.limit_row)

        # 预估
        est = QFrame()
        est.setProperty("role", "card")
        el = QHBoxLayout(est)
        el.setContentsMargins(9, 5, 9, 5)
        el.setSpacing(6)
        c1, self.notional_label = self._stat_label("预估名义 (USDT)")
        c2, self.est_margin_label = self._stat_label("预估保证金")
        c3, self.fee_label = self._stat_label("预估手续费")
        for c in (c1, c2, c3):
            el.addWidget(c, 1)
        tl.addWidget(est)

        # 错误 / 提示
        self.error_label = make_label("", "down", size=10, wrap=True, ui=self._ui)
        self.error_label.setVisible(False)
        tl.addWidget(self.error_label)

        # 开仓大按钮
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.sell_btn = make_button("卖出开空", variant="sell", min_height=36)
        self.buy_btn = make_button("买入开多", variant="buy", min_height=36)
        self.sell_btn.setObjectName("sellBtn")
        self.buy_btn.setObjectName("buyBtn")
        self.sell_btn.setFont(_theme.font(13, True, False, self._ui))
        self.buy_btn.setFont(_theme.font(13, True, False, self._ui))
        self.sell_btn.setToolTip("卖出开空（需要先开启实盘总开关；提交前二次确认）")
        self.buy_btn.setToolTip("买入开多（需要先开启实盘总开关；提交前二次确认）")
        self.sell_btn.clicked.connect(lambda: self._on_open("open_short"))
        self.buy_btn.clicked.connect(lambda: self._on_open("open_long"))
        btn_row.addWidget(self.sell_btn, 1)
        btn_row.addWidget(self.buy_btn, 1)
        tl.addLayout(btn_row)

        # 平仓次级按钮
        close_row = QHBoxLayout()
        close_row.setSpacing(6)
        self.close_long_btn = make_button("平多 · 无持仓", tooltip="平掉当前标的全部多头持仓（无需武装，仍需确认）", min_height=26)
        self.close_short_btn = make_button("平空 · 无持仓", tooltip="平掉当前标的全部空头持仓（无需武装，仍需确认）", min_height=26)
        self.close_long_btn.setObjectName("closeLongBtn")
        self.close_short_btn.setObjectName("closeShortBtn")
        self.close_long_btn.setFont(_theme.font(10, True, False, self._ui))
        self.close_short_btn.setFont(_theme.font(10, True, False, self._ui))
        self.close_long_btn.clicked.connect(lambda: self._close_current("long"))
        self.close_short_btn.clicked.connect(lambda: self._close_current("short"))
        close_row.addWidget(self.close_long_btn, 1)
        close_row.addWidget(self.close_short_btn, 1)
        tl.addLayout(close_row)

        self.hint_label = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        tl.addWidget(self.hint_label)
        self._apply_style()

    def _rebuild_quick_buttons(self, lots_list: List[float]) -> None:
        clear_layout(self._quick_layout)
        self.quick_buttons = []
        self._quick_lots = []
        for v in lots_list[:5]:
            fv = to_float(v)
            if fv is None or fv <= 0:
                continue
            text = ("%g" % fv)
            btn = make_button(text, variant="tool", tooltip="快捷设置手数 %s 手" % text)
            btn.setFixedSize(30, 23)
            btn.setFont(_theme.font(9, False, True, self._ui))
            btn.setStyleSheet("QPushButton { padding: 0 2px; }")
            btn.clicked.connect(lambda _checked=False, val=fv: self._set_lots(val))
            self._quick_layout.addWidget(btn)
            self.quick_buttons.append(btn)
            self._quick_lots.append(fv)

    def _set_lots(self, value: float) -> None:
        if self._mode != "live":
            return
        try:
            self.lots_spin.setValue(float(value))
        except Exception:
            pass

    # ------------------------------------------------------------------ 数据入口
    def apply_bootstrap(self, bootstrap: Optional[Dict[str, Any]]) -> None:
        boot = bootstrap if isinstance(bootstrap, dict) else {}
        self._boot = boot
        self._symbols = [dict(s) for s in (boot.get("symbols") or []) if isinstance(s, dict) and s.get("symbol")]
        self._symbol_map = {str(s["symbol"]): s for s in self._symbols}
        self._latest_result = boot.get("latest_result") if isinstance(boot.get("latest_result"), dict) else None
        order_cfg = self._ui.get("order") if isinstance(self._ui.get("order"), dict) else {}
        quick = order_cfg.get("quick_lots") if isinstance(order_cfg.get("quick_lots"), list) else [0.5, 1, 2, 5]
        if [float(to_float(x, 0.0) or 0.0) for x in quick] != self._quick_lots:
            self._rebuild_quick_buttons(list(quick))
        if not self._order_type:
            default = str(order_cfg.get("default_order_type") or "market")
            self._order_type = default if default in ("market", "limit") else "market"
            self._sync_type_seg()
        if self._symbol:
            self.set_symbol(self._symbol)
        self._render_account()
        self._render_backtest_summary()

    def apply_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self._apply_style()
        order_cfg = self._ui.get("order") if isinstance(self._ui.get("order"), dict) else {}
        quick = order_cfg.get("quick_lots") if isinstance(order_cfg.get("quick_lots"), list) else [0.5, 1, 2, 5]
        if [float(to_float(x, 0.0) or 0.0) for x in quick] != self._quick_lots:
            self._rebuild_quick_buttons(list(quick))
        # 设置对话框保存的默认订单类型 / 默认手数：即时应用到当前下单票
        default_type = str(order_cfg.get("default_order_type") or "")
        if default_type in ("market", "limit") and default_type != self._order_type:
            self._order_type = default_type
            self._sync_type_seg()
        default_lots = to_float(order_cfg.get("default_lots"))
        if default_lots and default_lots > 0 and self._meta:
            step = to_float(self._meta.get("lot_step"), 0.01) or 0.01
            mn = to_float(self._meta.get("min_lots"), step) or step
            mx = to_float(self._meta.get("max_lots"), 500.0) or 500.0
            dec = _decimals_for_step(step)
            val = min(max(round(default_lots / step) * step, mn), mx)
            self._updating = True
            try:
                self.lots_spin.setValue(round(val, dec))
            finally:
                self._updating = False
        self._update_estimates()
        self._sync_ticket_state()
        self._apply_style()

    def set_latest_result(self, result: Optional[Dict[str, Any]]) -> None:
        self._latest_result = result if isinstance(result, dict) else None
        self._render_backtest_summary()

    def set_symbol(self, symbol: str, meta: Optional[Dict[str, Any]] = None) -> None:
        sym = str(symbol or "")
        if not sym and self._symbols:
            sym = str(self._symbols[0].get("symbol") or "")
        self._symbol = sym
        self._meta = dict(meta) if isinstance(meta, dict) else dict(self._symbol_map.get(sym) or {})
        if not self._meta and sym:
            self._meta = {"symbol": sym, "display": display_symbol(sym), "price_precision": 2, "contract_size": 1.0, "lot_step": 0.01, "min_lots": 0.01, "max_lots": 100000.0}
        m = self._meta
        self._tradable = is_tradable_meta(m) if sym else True
        self._updating = True
        try:
            disp = display_symbol(sym, m)
            _set_elided(self.symbol_label, disp if sym else "—")
            cs = to_float(m.get("contract_size"), 1.0) or 1.0
            base = str(m.get("base") or (disp.split("/")[0] if "/" in disp else ""))
            if sym and self._tradable:
                _set_elided(self.contract_label, "1 手 = %g %s" % (cs, base))
            elif sym:
                _set_elided(self.contract_label, "仅行情 · 不支持合约下单")
            else:
                _set_elided(self.contract_label, "")
            set_badge(self.type_badge, inst_type_label(m) if sym else "—", inst_type_role(m) if sym else "badge")
            self.type_badge.setToolTip((m.get("trade_note") or market_status_note(m)) if sym else "")
            # 手数输入
            lot_step = to_float(m.get("lot_step"), 0.01) or 0.01
            min_lots = to_float(m.get("min_lots"), lot_step) or lot_step
            max_lots = to_float(m.get("max_lots"), 500.0) or 500.0
            if not self._tradable:
                # 仅行情品种：简化手数展示（避免 1e-6 步进把输入框撑成 10.000000 被裁切）
                lot_step = 1.0 if min_lots >= 1 else 0.01
                dec = 0 if min_lots >= 1 else 2
                cur = 0.0
            else:
                dec = _decimals_for_step(lot_step)
                cur = self.lots_spin.value()
            self.lots_spin.blockSignals(True)
            self.lots_spin.setDecimals(dec)
            self.lots_spin.setRange(min_lots, max_lots)
            self.lots_spin.setSingleStep(lot_step)
            default_lots = to_float((self._ui.get("order") or {}).get("default_lots"), 1.0) or 1.0
            keep = cur if cur > 0 else default_lots
            if keep < min_lots or keep > max_lots:
                keep = default_lots
            keep = round(keep / lot_step) * lot_step
            keep = min(max(keep, min_lots), max_lots)
            self.lots_spin.setValue(round(keep, dec))
            self.lots_spin.blockSignals(False)
            # 限价输入
            prec = int(to_float(m.get("price_precision"), 2) or 2)
            self.price_spin.blockSignals(True)
            self.price_spin.setDecimals(max(0, min(8, prec)))
            self.price_spin.setSingleStep(10.0 ** (-max(0, min(8, prec))))
            ref = self._ref_price()
            if ref:
                self.price_spin.setValue(round(ref, prec))
            self.price_spin.blockSignals(False)
        finally:
            self._updating = False
        self._render_quotes()
        self._update_estimates()
        self._sync_ticket_state()
        self._render_positions(force=True)
        self._render_orders(force=True)
        self._render_leverage_ui()

    def apply_snapshot(self, snapshot: Optional[Dict[str, Any]]) -> None:
        snap = snapshot if isinstance(snapshot, dict) else {}
        self._snap = snap
        self._mode = str(snap.get("mode") or self._mode or "live")
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        self._armed = bool(live.get("armed", False))
        self._auto = bool(live.get("auto_trading", False))
        adapter = snap.get("adapter") if isinstance(snap.get("adapter"), dict) else {}
        self._engine_error = adapter.get("error") or snap.get("last_error")
        self._engine_running = bool(snap.get("engine_running", False))
        tk = snap.get("tickers") if isinstance(snap.get("tickers"), dict) else {}
        self._tickers = tk
        self._positions = list(snap.get("positions") or []) if isinstance(snap.get("positions"), list) else []
        self._orders = list(snap.get("orders") or []) if isinstance(snap.get("orders"), list) else []
        acct = snap.get("account")
        self._account = acct if isinstance(acct, dict) else None
        self._risk = snap.get("risk") if isinstance(snap.get("risk"), dict) else {}
        # 限价预填：仅在用户未手动修改或切换品种后无值时补
        self._render_account()
        self._render_quotes()
        self._sync_ticket_state()
        self._update_estimates()
        self._render_positions()
        self._render_orders()
        self._render_leverage_ui()

    # ------------------------------------------------------------------ 账户渲染
    def _render_account(self) -> None:
        p = palette(self._ui)
        is_bt = self._mode == "backtest"
        self.acct_stack.setCurrentIndex(1 if is_bt else 0)
        self._render_backtest_summary()
        if is_bt:
            return
        env = env_state(self._snap, self._boot)
        self.acct_badge.setText(str(env.get("label") or "—"))
        self.acct_badge.setProperty("role", "badge-red" if env.get("is_real_money") else "badge-blue")
        repolish(self.acct_badge)
        acct = self._account or {}
        risk = self._risk or {}
        if acct:
            equity = to_float(acct.get("equity"))
            available = to_float(acct.get("available"))
            margin = to_float(acct.get("margin_used"))
            pnl = to_float(acct.get("unrealized_pnl"))
            balance = to_float(acct.get("balance"))
            _set_elided(self.equity_label, fmt_num(equity, 2))
            _set_elided(self.avail_label, fmt_num(available, 2))
            _set_elided(self.margin_label, fmt_num(margin, 2))
            _set_elided(self.pnl_label, fmt_signed(pnl, 2))
            self.pnl_label.setProperty("role", "up" if (pnl or 0) > 0 else ("down" if (pnl or 0) < 0 else "secondary"))
            repolish(self.pnl_label)
            _set_elided(self.balance_label, fmt_num(balance, 2))
            ratio = (margin / equity * 100.0) if (equity and margin is not None) else 0.0
            _set_elided(self.risk_ratio_label, fmt_pct(ratio, 1, sign=False))
            self.risk_ratio_label.setProperty("role", "down" if ratio >= 60 else "secondary")
            repolish(self.risk_ratio_label)
        else:
            for lb in (self.equity_label, self.avail_label, self.margin_label, self.pnl_label, self.balance_label, self.risk_ratio_label):
                _set_elided(lb, "—")
                lb.setProperty("role", "secondary")
                repolish(lb)
        self._render_account_leverage()
        dd = to_float(risk.get("drawdown_pct"), 0.0) or 0.0
        rr = self._boot.get("risk") if isinstance(self._boot.get("risk"), dict) else {}
        lim = to_float(rr.get("max_drawdown_pct"), 18.0) or 18.0
        _set_elided(self.drawdown_label, "%s%% / %s%%" % (fmt_num(dd, 1), fmt_num(lim, 1)))
        self.drawdown_label.setProperty("role", "down" if dd >= lim * 0.8 else "secondary")
        repolish(self.drawdown_label)
        halted = bool(risk.get("halted"))
        locked = bool(risk.get("locked"))
        if halted:
            set_badge(self.risk_state_badge, "风控熔断", "badge-red")
            self.risk_state_badge.setToolTip("风控熔断中；请检查回撤/连亏与风控设置")
        elif locked:
            set_badge(self.risk_state_badge, "风控已锁定", "badge-blue")
            self.risk_state_badge.setToolTip("风控参数已锁定：不可调整；可在「风控设置」中解除锁定")
        else:
            set_badge(self.risk_state_badge, "风控正常", "badge-green")
            self.risk_state_badge.setToolTip("风控正常；可点击「风控设置」调整参数")
        if halted:
            reason = str(risk.get("halt_reason") or risk.get("halt_code") or "触发风控")
            self.halt_label.setText("风控熔断：%s" % reason)
            self.halt_row.setVisible(True)
        else:
            self.halt_row.setVisible(False)

    def _render_backtest_summary(self) -> None:
        res = self._latest_result if isinstance(self._latest_result, dict) else None
        self._bt_sig = None
        if not res:
            self.bt_title.setText("尚未运行回测")
            self.bt_stats.setText("可在底部「策略因子」点击「运行回测」，结果会显示在「回测报告」。")
            self.bt_stats.setToolTip("")
            self.bt_equity.setText("")
            self.bt_link.setVisible(False)
            return
        m = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
        name = str(res.get("scheme_name") or (self._boot.get("active_scheme") or {}).get("name") or "当前方案")
        self.bt_title.setText("上次回测 · %s" % name)
        ret = to_float(m.get("total_return_pct"), 0.0) or 0.0
        ann = result_annualized_return_pct(res)
        ls = result_long_short_stats(res)
        dd = to_float(m.get("max_drawdown_pct"), 0.0) or 0.0
        trades = to_float(m.get("total_trades"), 0.0) or 0.0
        color = palette(self._ui)["up"] if ret > 0 else (palette(self._ui)["down"] if ret < 0 else palette(self._ui)["text_secondary"])
        self.bt_stats.setText(
            "总收益 <span style='color:%s; font-weight:700'>%s</span> · 年化 %s · 回撤 %s%% · %s 笔"
            % (color, fmt_pct(ret, 2), fmt_pct(ann, 2) if ann is not None else "—", fmt_num(dd, 2), fmt_num(trades, 0))
        )
        self.bt_stats.setTextFormat(Qt.TextFormat.RichText)
        self.bt_stats.setToolTip(
            "总收益 %s · 年化收益 %s · 最大回撤 %s%% · 交易 %s 笔 · 胜率 %s%% · 盈亏比 %s\n"
            "多仓盈利 %s USDT（%s 笔，胜率 %s%%） · 空仓（空头）盈利 %s USDT（%s 笔，胜率 %s%%）"
            % (
                fmt_pct(ret, 2), fmt_pct(ann, 2) if ann is not None else "—", fmt_num(dd, 2), fmt_num(trades, 0),
                fmt_num(m.get("win_rate_pct"), 1), fmt_num(m.get("profit_factor"), 2),
                fmt_num(ls.get("long_profit"), 2), fmt_num(ls.get("long_trades"), 0), fmt_num(ls.get("long_win_rate_pct"), 1),
                fmt_num(ls.get("short_profit"), 2), fmt_num(ls.get("short_trades"), 0), fmt_num(ls.get("short_win_rate_pct"), 1),
            )
        )
        self.bt_equity.setText(
            "期末 %s / 初始 %s USDT" % (fmt_num(m.get("final_equity"), 2), fmt_num(m.get("initial_balance"), 2))
        )
        self.bt_link.setVisible(True)

    # ------------------------------------------------------------------ 行情
    def _ref_price(self) -> Optional[float]:
        tk = self._tickers.get(self._symbol) if isinstance(self._tickers, dict) else None
        if isinstance(tk, dict):
            for key in ("price", "bid", "ask"):
                v = to_float(tk.get(key))
                if v and v > 0:
                    return v
        pos = self._position_for(self._symbol, None)
        if pos is not None:
            v = to_float(pos.get("mark_price"))
            if v and v > 0:
                return v
        v = to_float(self._meta.get("reference_price"))
        return v if v and v > 0 else None

    def _render_quotes(self) -> None:
        tk = self._tickers.get(self._symbol) if isinstance(self._tickers, dict) else None
        prec = int(to_float(self._meta.get("price_precision"), 2) or 2)
        if self._mode != "live" or not isinstance(tk, dict):
            _set_elided(self.bid_label, "—")
            _set_elided(self.ask_label, "—")
            _set_elided(self.spread_label, "—")
            self.spread_label.setToolTip("")
            return
        bid = to_float(tk.get("bid"))
        ask = to_float(tk.get("ask"))
        last = to_float(tk.get("price"))
        _set_elided(self.bid_label, fmt_price(bid, prec))
        _set_elided(self.ask_label, fmt_price(ask, prec))
        if bid is not None and ask is not None:
            spread = ask - bid
            pct = (spread / last * 100.0) if last else 0.0
            _set_elided(self.spread_label, fmt_price(spread, prec))
            self.spread_label.setToolTip("点差 %s · %s%%" % (fmt_price(spread, prec), fmt_num(pct, 3)))
        elif last is not None:
            _set_elided(self.spread_label, "—")
        else:
            _set_elided(self.spread_label, "—")

    # ------------------------------------------------------------------ 校验 / 预估
    def _limits(self) -> Tuple[float, float]:
        risk = self._risk if isinstance(self._risk, dict) else {}
        limits = risk.get("limits") if isinstance(risk.get("limits"), dict) else {}
        rcfg = self._boot.get("risk") if isinstance(self._boot.get("risk"), dict) else {}
        mn = to_float(limits.get("min_order_notional", rcfg.get("min_order_notional")), 0.0) or 0.0
        mx = to_float(limits.get("max_order_notional", rcfg.get("max_order_notional")), 0.0) or 0.0
        return mn, mx

    def _old_leverage(self) -> float:
        fees = self._boot.get("fee_defaults") if isinstance(self._boot.get("fee_defaults"), dict) else {}
        risk = self._risk if isinstance(self._risk, dict) else {}
        acct = self._account if isinstance(self._account, dict) else {}
        for v in (risk.get("leverage"), fees.get("leverage"), acct.get("leverage")):
            fv = to_float(v)
            if fv and fv > 0:
                return fv
        return 5.0

    # ------------------------------------------------------------------ 杠杆（v4：同步 OKX 标的实际杠杆）
    def _live_leverage_map(self) -> Dict[str, Any]:
        snap = self._snap if isinstance(self._snap, dict) else {}
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        m = live.get("leverage_map") if isinstance(live.get("leverage_map"), dict) else {}
        return m

    def _leverage_entry(self) -> Dict[str, Any]:
        sym = str(self._symbol or "")
        if not sym:
            return {}
        e = self._live_leverage_map().get(sym)
        return e if isinstance(e, dict) else {}

    def _leverage_actual(self) -> Optional[float]:
        """OKX snapshot.live.leverage_map 中当前标的的实际杠杆；无同步数据返回 None。"""
        e = self._leverage_entry()
        for k in ("leverage", "long", "short", "net"):
            fv = to_float(e.get(k))
            if fv is not None and fv > 0:
                return float(fv)
        return None

    def _max_leverage(self) -> Optional[float]:
        """当前标的最大杠杆：优先 leverage_map.max_leverage（账户同步值），其次 catalog/meta。"""
        meta = self._meta if isinstance(self._meta, dict) else {}
        for v in (self._leverage_entry().get("max_leverage"), meta.get("max_leverage")):
            fv = to_float(v)
            if fv is not None and fv > 0:
                return float(fv)
        return None

    def _leverage(self) -> float:
        actual = self._leverage_actual()
        if actual is not None:
            return actual
        meta = self._meta if isinstance(self._meta, dict) else {}
        mv = to_float(meta.get("leverage"))
        if mv is not None and mv > 0:
            return float(mv)
        return self._old_leverage()

    def _leverage_tip_actual(self) -> str:
        e = self._leverage_entry()
        actual = self._leverage_actual()
        maxl = self._max_leverage()
        txt = "OKX 账户实际杠杆 %s×" % _lev_text(actual)
        extra: List[str] = []
        long_v = to_float(e.get("long"))
        short_v = to_float(e.get("short"))
        if long_v and short_v:
            extra.append("多 %s× / 空 %s×" % (_lev_text(long_v), _lev_text(short_v)))
        extra.append("同步自 OKX")
        txt += "（" + "，".join(extra) + "）"
        if maxl:
            txt += " · 最大 %s×" % _lev_text(maxl)
        live = self._snap.get("live") if isinstance(self._snap, dict) and isinstance(self._snap.get("live"), dict) else {}
        ts = to_float(e.get("updated_at_ms")) or to_float(live.get("leverage_updated_at_ms"))
        if ts and ts > 0:
            txt += " · 更新 %s" % fmt_time(ts)
        return txt

    def _render_account_leverage(self) -> None:
        if not hasattr(self, "leverage_label"):
            return
        if self._mode == "backtest":
            self.leverage_label.setText("杠杆 —")
            self.leverage_label.setToolTip("回测研究不使用真实杠杆")
            return
        actual = self._leverage_actual()
        maxl = self._max_leverage()
        env = env_state(self._snap, self._boot)
        if actual is not None:
            self.leverage_label.setText("杠杆 %s×" % _lev_text(actual))
            self.leverage_label.setToolTip(self._leverage_tip_actual())
            self.leverage_label.setProperty("role", "secondary")
        elif self._account:
            lev = self._old_leverage()
            self.leverage_label.setText("杠杆 %s×" % fmt_num(lev, 0))
            if str(env.get("adapter_id") or "") == "okx":
                tip = "OKX 账户实际杠杆尚未同步：当前按账户 / 默认杠杆 %s× 估算" % _lev_text(lev)
                if maxl:
                    tip += " · 最大 %s×" % _lev_text(maxl)
                self.leverage_label.setToolTip(tip)
            else:
                tip = "PAPER 模拟盘：默认杠杆 %s×（模拟，非真实杠杆）" % _lev_text(lev)
                if maxl:
                    tip += " · 最大 %s×（标的目录）" % _lev_text(maxl)
                self.leverage_label.setToolTip(tip)
            self.leverage_label.setProperty("role", "muted")
        else:
            self.leverage_label.setText("杠杆 —")
            self.leverage_label.setToolTip("暂无账户 / 杠杆数据" if not maxl else "暂无账户杠杆数据 · 最大 %s×" % _lev_text(maxl))
        try:
            repolish(self.leverage_label)
        except Exception:
            pass

    def _ticket_leverage_state(self) -> Tuple[str, str, str]:
        """返回 (徽标文案, tooltip, tone)；tone: accent（OKX 实际）/ muted（模拟/默认/回测）。"""
        is_bt = self._mode == "backtest"
        env = env_state(self._snap, self._boot)
        adapter = str(env.get("adapter_id") or "")
        actual = self._leverage_actual()
        maxl = self._max_leverage()
        lev = self._leverage()
        if is_bt:
            return "杠杆 — · 回测研究", "回测研究不使用真实杠杆（不连接真实账户）", "muted"
        if not self._tradable:
            return "仅行情 · 不适用杠杆", "该品种仅提供行情、不支持下单，不适用杠杆", "muted"
        if actual is not None:
            txt = "杠杆 %s×" % _lev_text(actual)
            if maxl:
                txt += " · 最大 %s×" % _lev_text(maxl)
            return txt, self._leverage_tip_actual() + "；保证金预估按此实际杠杆计算", "accent"
        if adapter == "okx":
            txt = "杠杆 %s×（默认）" % _lev_text(lev)
            if maxl:
                txt += " · 最大 %s×" % _lev_text(maxl)
            tip = "OKX 账户实际杠杆尚未同步：按账户 / 默认杠杆 %s× 估算，实际以 OKX 为准" % _lev_text(lev)
            if maxl:
                tip += " · 最大 %s×" % _lev_text(maxl)
            return txt, tip, "muted"
        txt = "杠杆 %s×（模拟）" % _lev_text(lev)
        tip = "PAPER 模拟盘：默认杠杆 %s×（模拟，非真实杠杆）" % _lev_text(lev)
        if maxl:
            tip += " · 最大 %s×（标的目录）" % _lev_text(maxl)
        return txt, tip, "muted"

    def _render_ticket_leverage(self) -> None:
        if not hasattr(self, "ticket_leverage_badge"):
            return
        text, tip, tone = self._ticket_leverage_state()
        self.ticket_leverage_badge.setText(text)
        self.ticket_leverage_badge.setToolTip(tip + "；点击选择杠杆倍数")
        p = palette(self._ui)
        if tone == "accent":
            fg = p["accent"]
            bg = _soft(p["accent"], 24)
            border = _soft(p["accent"], 120)
        else:
            fg = p["muted"]
            bg = p["panel_alt"]
            border = p["border_light"]
        self.ticket_leverage_badge.setStyleSheet(
            "QPushButton#ticketLeverageBtn { color: %s; background: %s; border: 1px solid %s; border-radius: 3px;"
            " padding: 1px 6px; font-size: 9px; font-weight: 700; text-align: left; }"
            " QPushButton#ticketLeverageBtn:hover { border: 1px solid %s; color: %s; }"
            " QPushButton#ticketLeverageBtn:pressed { background: %s; }"
            % (fg, bg, border, p["accent"], p["accent"], _soft(p["accent"], 46))
        )

    def _render_leverage_ui(self) -> None:
        self._render_account_leverage()
        self._render_ticket_leverage()
        try:
            if self._lev_popup is not None and self._lev_popup.isVisible():
                self._lev_popup.update_state(self._leverage_popup_model())
        except Exception:
            pass

    # ------------------------------------------------------------------ 杠杆选择弹层（v4.1）
    def _leverage_popup_model(self) -> Dict[str, Any]:
        env = env_state(self._snap, self._boot)
        adapter = str(env.get("adapter_id") or "")
        actual = self._leverage_actual()
        maxl = self._max_leverage()
        lev = self._leverage()
        is_bt = self._mode == "backtest"
        tradable = bool(self._tradable)
        sym = str(self._symbol or "")
        meta = self._meta if isinstance(self._meta, dict) else {}
        disp = display_symbol(sym, meta) or sym or "—"
        try:
            max_i = int(round(float(maxl))) if maxl else max(1, int(round(max(lev, 5.0))))
        except Exception:
            max_i = max(1, int(round(max(lev, 5.0))))
        max_i = max(1, max_i, int(round(max(lev, 1.0))))
        options = _quick_leverages(max_i)
        live = self._snap.get("live") if isinstance(self._snap, dict) and isinstance(self._snap.get("live"), dict) else {}
        e = self._leverage_entry()
        ts = to_float(e.get("updated_at_ms")) or to_float(live.get("leverage_updated_at_ms"))
        base: Dict[str, Any] = {
            "symbol": sym,
            "display": disp,
            "current": float(lev),
            "max": max_i,
            "options": options,
            "editable": False,
            "context": "paper",
            "subtitle": "",
            "source": "",
            "note": _LEVERAGE_NOTE,
            "option_tip": "点击选择 %s× 杠杆" % disp,
            "disabled_tip": "当前环境不支持修改杠杆",
        }
        if is_bt:
            base.update({
                "context": "backtest",
                "subtitle": "当前 — · 回测模式不适用杠杆",
                "source": "回测研究环境：不连接真实账户，不适用杠杆设置",
                "note": "回测模式不适用杠杆；请切回实盘模式（OKX 账户）后再设置。",
                "disabled_tip": "回测模式不适用杠杆",
            })
            return base
        if not tradable:
            base.update({
                "context": "only",
                "subtitle": "当前 — · 仅行情品种不适用杠杆",
                "source": "该品种仅提供行情，不支持下单",
                "note": "仅行情品种不支持下单，不适用杠杆设置；不会发送任何请求。",
                "disabled_tip": "仅行情品种不适用杠杆",
            })
            return base
        if actual is not None:
            long_v = to_float(e.get("long"))
            short_v = to_float(e.get("short"))
            sub = "当前 %s× · 最大 %s×（OKX 账户实际）" % (_lev_text(actual), _lev_text(maxl or max_i))
            src = "来源：OKX 账户"
            if long_v and short_v and abs(long_v - short_v) > 1e-6:
                src += " · 多 %s× / 空 %s×" % (_lev_text(long_v), _lev_text(short_v))
            if ts and ts > 0:
                src += " · 更新 %s" % fmt_time(ts)
            base.update({
                "context": "okx",
                "editable": True,
                "subtitle": sub,
                "source": src,
                "note": _LEVERAGE_NOTE,
            })
            return base
        if adapter == "okx":
            base.update({
                "context": "okx_unsynced",
                "editable": True,
                "subtitle": "当前 %s×（默认，尚未同步 OKX 实际）· 最大 %s×" % (_lev_text(lev), _lev_text(maxl or max_i)),
                "source": "来源：默认 / 账户杠杆（OKX leverage_map 尚未同步；实际以 OKX 为准）",
                "note": _LEVERAGE_NOTE,
            })
            return base
        base.update({
            "context": "paper",
            "subtitle": "当前 %s×（Paper 模拟盘固定）" % _lev_text(lev),
            "source": "来源：PAPER 模拟盘 · 固定 5×，不连接交易所",
            "note": "Paper 模拟盘固定 5×，不支持逐标的修改杠杆；不会向 OKX 发送请求。回测不适用。",
            "disabled_tip": "Paper 模拟盘固定 5×，不支持修改",
        })
        return base

    def _position_leverage_popup(self, popup: LeveragePopup) -> None:
        try:
            popup.adjustSize()
        except Exception:
            pass
        badge = self.ticket_leverage_badge
        try:
            gp = badge.mapToGlobal(QPoint(0, 0))
        except Exception:
            gp = QPoint(0, 0)
        screen = None
        try:
            screen = QApplication.screenAt(gp) or QApplication.primaryScreen()
        except Exception:
            screen = None
        try:
            avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        except Exception:
            avail = QRect(0, 0, 1920, 1080)
        pw = max(320, min(popup.width(), 420))
        ph = max(120, popup.height())
        x = gp.x() + badge.width() // 2 - pw // 2
        x = max(avail.left() + 8, min(x, avail.right() - pw - 8))
        y = gp.y() - ph - 8
        if y < avail.top() + 8:
            y = gp.y() + badge.height() + 8
        y = max(avail.top() + 8, min(y, avail.bottom() - ph - 8))
        popup.move(int(x), int(y))

    def _open_leverage_popup(self) -> None:
        if self._closing:
            return
        if self._lev_popup is not None:
            # 再次点击徽标：关闭已打开的弹层（toggle）
            self._close_leverage_popup()
            return
        try:
            popup = LeveragePopup(self._ui, self)
            popup.configure(self._leverage_popup_model(), reset_feedback=True)
            popup.leverageRequested.connect(self._on_leverage_requested)
            popup.closed.connect(self._on_leverage_popup_closed)
            self._lev_popup = popup
            popup.show()
            popup.adjustSize()
            self._position_leverage_popup(popup)
            popup.raise_()
            popup.setFocus()
        except Exception as exc:
            self._lev_popup = None
            try:
                self.toastRequested.emit("无法打开杠杆选择：%s" % _lev_sanitize(str(exc)), "warning")
            except Exception:
                pass

    def _close_leverage_popup(self) -> None:
        p = self._lev_popup
        if p is None:
            return
        try:
            p.close()
        except Exception:
            self._on_leverage_popup_closed()

    def _on_leverage_popup_closed(self) -> None:
        self._lev_busy = False
        self._lev_token += 1
        self._lev_popup = None
        self._lev_last_error = None

    def _on_leverage_requested(self, lev: Any) -> None:
        popup = self._lev_popup
        if popup is None or not popup.isVisible() or self._lev_busy:
            return
        model = popup._model if isinstance(popup._model, dict) else {}
        if not bool(model.get("editable")):
            return
        try:
            target = int(round(float(lev)))
            mx = int(model.get("max") or 1)
        except Exception:
            return
        if target < 1 or target > mx:
            popup.set_error("杠杆需为 1–%d× 的整数。" % mx)
            return
        sym = str(self._symbol or "")
        if not sym:
            return
        self._lev_busy = True
        self._lev_token += 1
        token = self._lev_token
        self._lev_last_error = None
        popup.set_busy(True, float(target))
        try:
            run_async(
                lambda s=sym, t=int(target): self.bridge.set_symbol_leverage({"symbol": s, "leverage": t}),
                on_ok=lambda r: self._on_leverage_set_ok(token, sym, target, r),
                on_error=lambda m, i=None: self._on_leverage_set_err(token, sym, target, m, i or {}),
                owner=self,
            )
        except Exception as exc:
            self._on_leverage_set_err(token, sym, target, str(exc), {})

    def _on_leverage_set_ok(self, token: int, sym: str, target: int, result: Any) -> None:
        if token != self._lev_token:
            return
        popup = self._lev_popup
        if popup is None or not popup.isVisible():
            self._lev_busy = False
            return
        self._lev_busy = False
        if not isinstance(result, dict):
            self._on_leverage_set_err(token, sym, target, "返回数据格式异常，请稍后重试", {})
            return
        if result.get("ok") is False:
            self._on_leverage_set_err(token, sym, target, result.get("message") or "设置失败", {"code": result.get("code") or ""})
            return
        try:
            new_lev = float(result.get("leverage") or target)
        except Exception:
            new_lev = float(target)
        entry = result.get("leverage_map") if isinstance(result.get("leverage_map"), dict) else None
        now_ms = int(time.time() * 1000)
        snap = dict(self._snap) if isinstance(self._snap, dict) else {}
        live = dict(snap.get("live") or {}) if isinstance(snap.get("live"), dict) else {}
        lev_map = dict(live.get("leverage_map") or {}) if isinstance(live.get("leverage_map"), dict) else {}
        existing = dict(lev_map.get(sym) or {}) if isinstance(lev_map.get(sym), dict) else {}
        if entry:
            existing.update(entry)
        existing["symbol"] = sym
        existing["leverage"] = new_lev
        if existing.get("long") is None:
            existing["long"] = new_lev
        if existing.get("short") is None:
            existing["short"] = new_lev
        if to_float(existing.get("max_leverage")) is None:
            ml = self._max_leverage()
            if ml:
                existing["max_leverage"] = ml
        if not existing.get("source"):
            existing["source"] = "okx_account"
        ts = result.get("leverage_updated_at_ms") or existing.get("updated_at_ms") or now_ms
        existing["updated_at_ms"] = ts
        lev_map[sym] = existing
        live["leverage_map"] = lev_map
        live["leverage_updated_at_ms"] = ts
        snap["live"] = live
        self._snap = snap
        # 立即刷新账户区 / 徽标 / 保证金预估（保留其它 snapshot 字段）
        self._render_leverage_ui()
        self._update_estimates()
        self._render_account()
        self._render_ticket_leverage()
        try:
            self.snapshotPatched.emit(copy.deepcopy(snap))
        except Exception:
            pass
        disp = display_symbol(sym, self._meta if isinstance(self._meta, dict) else {}) or sym
        try:
            self.toastRequested.emit("杠杆已设置为 %s×（%s）" % (_lev_text(new_lev), disp), "success")
        except Exception:
            pass
        self._close_leverage_popup()

    def _leverage_error_text(self, code: str, raw: str) -> str:
        c = str(code or "").upper()
        r = str(raw or "")
        clean = _lev_sanitize(r)
        low = (r + " " + c).lower()
        perm = (
            c in ("EXCHANGE_AUTH_ERROR", "EXCHANGE_PERMISSION_DENIED", "EXCHANGE_FORBIDDEN", "OKX_AUTH_ERROR", "AUTH_ERROR", "PERMISSION_DENIED")
            or ("交易权限" in r)
            or ("只读" in r)
            or ("permission" in low)
            or ("read-only" in low)
            or ("readonly" in low)
        )
        if c == "LEVERAGE_NOT_SUPPORTED":
            return "设置失败：当前环境不支持逐标的修改杠杆（Paper 模拟盘固定 5×）。"
        if perm:
            return "设置失败：修改杠杆需要交易权限的 API Key（当前 Key 可能是只读 / 无交易权限）；请到 设置 → 交易所 API 更换后重试。"
        if c == "WRONG_MODE":
            return "设置失败：回测模式不支持调整杠杆；请先切回实盘模式。"
        if c == "LIVE_ENGINE_UNAVAILABLE":
            return "设置失败：实盘引擎未运行，无法调整杠杆；请检查 OKX 连接后重试。"
        if c == "INVALID_ARGUMENT":
            return "设置失败：杠杆参数无效（需为 1–最大杠杆 的整数）。"
        if c == "LEVERAGE_OUT_OF_RANGE" or ("杠杆" in r and "范围" in r):
            return "设置失败：" + (clean or "杠杆超出允许范围，请重新选择。")
        return "设置失败：" + (clean or "请稍后重试")

    def _on_leverage_set_err(self, token: int, sym: str, target: int, message: Any, info: Optional[Dict[str, Any]] = None) -> None:
        if token != self._lev_token:
            return
        popup = self._lev_popup
        if popup is None or not popup.isVisible():
            self._lev_busy = False
            return
        self._lev_busy = False
        info = info or {}
        code = str(info.get("code") or "").strip()
        if not code:
            m = re.search(r"\b([A-Z][A-Z0-9_]{3,})\b", str(message or ""))
            if m:
                code = m.group(1)
        text = self._leverage_error_text(code, str(message or ""))
        self._lev_last_error = (text, code)
        try:
            popup.set_busy(False)
            popup.set_error(text)
            # 失败不假装成功：把高亮/自定义值恢复为当前实际杠杆，便于重试或取消
            popup._sync_selection()
        except Exception:
            pass
        # 不修改本地 leverage_map；弹层保持打开，可重试 / 取消

    def _fee_rate(self, order_type: Optional[str] = None) -> float:
        fees = self._boot.get("fee_defaults") if isinstance(self._boot.get("fee_defaults"), dict) else {}
        ot = order_type or self._order_type
        if ot == "limit":
            return to_float(fees.get("maker_fee_rate"), 0.0002) or 0.0002
        return to_float(fees.get("taker_fee_rate"), 0.0005) or 0.0005

    def _calc_est(self, lots: float, price: Optional[float], order_type: Optional[str] = None) -> Dict[str, Any]:
        cs = to_float(self._meta.get("contract_size"), 1.0) or 1.0
        lev = self._leverage()
        rate = self._fee_rate(order_type)
        if not price or price <= 0 or lots <= 0:
            return {"notional": None, "margin": None, "fee": None, "price": price, "leverage": lev, "rate": rate, "contract_size": cs}
        notional = lots * cs * price
        return {
            "notional": notional,
            "margin": notional / lev if lev else None,
            "fee": notional * rate,
            "price": price,
            "leverage": lev,
            "rate": rate,
            "contract_size": cs,
        }

    def _order_price_for_est(self) -> Optional[float]:
        if self._order_type == "limit":
            v = self.price_spin.value()
            return v if v > 0 else None
        # 市价：用中间价 / 最新价
        tk = self._tickers.get(self._symbol) if isinstance(self._tickers, dict) else None
        if isinstance(tk, dict):
            last = to_float(tk.get("price"))
            if last and last > 0:
                return last
            bid = to_float(tk.get("bid"))
            ask = to_float(tk.get("ask"))
            if bid and ask:
                return (bid + ask) / 2.0
        return None

    def validate_order(self) -> Tuple[bool, str, Dict[str, Any]]:
        """返回 (是否可开仓, 错误文案, 估算 dict)。"""
        if not self._tradable:
            return False, "该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）。", {}
        lots = float(self.lots_spin.value())
        step = to_float(self._meta.get("lot_step"), 0.01) or 0.01
        min_lots = to_float(self._meta.get("min_lots"), step) or step
        max_lots = to_float(self._meta.get("max_lots"), 500.0) or 500.0
        if lots <= 0:
            return False, "手数必须大于 0。", self._calc_est(lots, None)
        if lots < min_lots - 1e-9:
            return False, "手数低于最小手数 %s。" % fmt_lots(min_lots), self._calc_est(lots, self._order_price_for_est())
        if lots > max_lots + 1e-9:
            return False, "手数超过最大手数 %s。" % fmt_lots(max_lots), self._calc_est(lots, self._order_price_for_est())
        steps = lots / step
        if abs(steps - round(steps)) > 1e-6:
            return False, "手数必须为步进 %s 的整数倍。" % ("%g" % step), self._calc_est(lots, self._order_price_for_est())
        price = self._order_price_for_est()
        est = self._calc_est(lots, price)
        if self._order_type == "limit":
            if self.price_spin.value() <= 0:
                return False, "限价单价格必须大于 0。", est
        if price is None or price <= 0:
            return False, "暂无法获取有效参考价，请稍后重试或检查实盘引擎是否运行。", est
        mn, mx = self._limits()
        notional = est.get("notional") or 0.0
        if mn and notional < mn - 1e-9:
            return False, "预估名义 %s USDT 低于最小下单名义 %s USDT。" % (fmt_num(notional, 2), fmt_num(mn, 2)), est
        if mx and notional > mx + 1e-9:
            return False, "预估名义 %s USDT 超过单笔最大名义 %s USDT（风控上限）。" % (fmt_num(notional, 2), fmt_num(mx, 2)), est
        return True, "", est

    def _update_estimates(self) -> None:
        if not self._tradable:
            self._est = {}
            _set_elided(self.notional_label, "—")
            _set_elided(self.est_margin_label, "—")
            _set_elided(self.fee_label, "—")
            self.limit_hint.setText("")
            self.est_margin_label.setToolTip("")
            return
        lots = float(self.lots_spin.value())
        price = self._order_price_for_est()
        est = self._calc_est(lots, price)
        self._est = est
        n = est.get("notional")
        mg = est.get("margin")
        fee = est.get("fee")
        _set_elided(self.notional_label, fmt_num(n, 2) if n is not None else "—")
        _set_elided(self.est_margin_label, fmt_num(mg, 2) if mg is not None else "—")
        _set_elided(self.fee_label, fmt_num(fee, 4) if fee is not None else "—")
        rate = est.get("rate") or 0.0
        self.fee_label.setToolTip("按 %s %.2f%% 估算，实际以成交回报为准" % ("maker" if self._order_type == "limit" else "taker", rate * 100.0))
        # v4：保证金预估随实际杠杆同步，tooltip 注明杠杆来源
        lev = est.get("leverage") or self._leverage()
        actual = self._leverage_actual()
        env = env_state(self._snap, self._boot)
        if actual is not None:
            self.est_margin_label.setToolTip(
                "保证金 = 预估名义 ÷ %s×（OKX 账户实际杠杆，同步自 OKX）" % _lev_text(actual)
            )
        elif str(env.get("adapter_id") or "") == "okx":
            self.est_margin_label.setToolTip(
                "保证金 = 预估名义 ÷ %s×（OKX 实际杠杆尚未同步，按账户 / 默认杠杆估算）" % _lev_text(lev)
            )
        else:
            self.est_margin_label.setToolTip(
                "保证金 = 预估名义 ÷ %s×（PAPER 模拟盘默认杠杆）" % _lev_text(lev)
            )
        # 限价偏离提示
        if self._order_type == "limit":
            last = self._ref_price()
            pv = self.price_spin.value()
            if last and pv > 0:
                dev = abs(pv - last) / last * 100.0
                rcfg = self._boot.get("risk") if isinstance(self._boot.get("risk"), dict) else {}
                lim = to_float(rcfg.get("max_price_deviation_pct"), 1.5) or 1.5
                self.limit_hint.setText("偏离 %.2f%%（上限 %.1f%%）" % (dev, lim))
                self.limit_hint.setProperty("role", "down" if dev > lim + 1e-9 else "muted")
            else:
                self.limit_hint.setText("")
                self.limit_hint.setProperty("role", "muted")
            repolish(self.limit_hint)

    # ------------------------------------------------------------------ 操作类型切换
    def _sync_type_seg(self) -> None:
        if hasattr(self, "type_seg"):
            self.type_seg.set_value(self._order_type)
            if hasattr(self, "limit_row"):
                self.limit_row.setVisible(self._order_type == "limit")
                if self._order_type == "limit" and self.price_spin.value() <= 0:
                    ref = self._ref_price()
                    if ref:
                        prec = int(to_float(self._meta.get("price_precision"), 2) or 2)
                        self.price_spin.blockSignals(True)
                        self.price_spin.setValue(round(ref, prec))
                        self.price_spin.blockSignals(False)

    def _on_order_type_changed(self, key: str) -> None:
        if key not in ("market", "limit"):
            return
        self._order_type = key
        self._sync_type_seg()
        self._on_inputs_changed()

    def _on_inputs_changed(self, *_args: Any) -> None:
        if self._updating:
            return
        self._update_estimates()
        self._sync_ticket_state()

    # ------------------------------------------------------------------ 状态同步
    def _position_for(self, symbol: str, side: Optional[str]) -> Optional[Dict[str, Any]]:
        for pos in self._positions:
            if not isinstance(pos, dict):
                continue
            if str(pos.get("symbol") or "") != str(symbol):
                continue
            if side is not None and str(pos.get("side") or "") != side:
                continue
            return pos
        return None

    def _sync_ticket_state(self) -> None:
        if not hasattr(self, "buy_btn"):
            return
        env = env_state(self._snap, self._boot)
        self._mode = str(env.get("mode") or self._mode or "live")
        is_bt = self._mode == "backtest"
        armed = self._armed and not is_bt
        tradable = bool(self._tradable)
        # 环境 / 武装徽标
        self.ticket_env_badge.setText(str(env.get("short") or "—"))
        self.ticket_env_badge.setProperty("role", str(env.get("badge") or "badge"))
        repolish(self.ticket_env_badge)
        if is_bt:
            set_badge(self.armed_badge, "回测 · 不可下单", "badge")
        elif armed:
            set_badge(self.armed_badge, "已武装", "badge-red")
        else:
            set_badge(self.armed_badge, "未武装", "badge")
        self.armed_badge.setToolTip("实盘总开关已开启 · 允许开仓，自动交易仍需单独确认" if armed else ("回测模式不产生实盘委托" if is_bt else "实盘总开关未开启：仅可平仓"))
        self.tradable_badge.setVisible(not tradable)
        if not tradable:
            self.armed_badge.setToolTip("仅行情品种：不支持下单")

        ok, err, _est = self.validate_order()
        lots = float(self.lots_spin.value())
        has_long = self._position_for(self._symbol, "long") is not None
        has_short = self._position_for(self._symbol, "short") is not None
        can_open = tradable and (not is_bt) and armed and ok and (not self._busy)
        can_close_long = tradable and (not is_bt) and has_long and (not self._busy)
        can_close_short = tradable and (not is_bt) and has_short and (not self._busy)

        self.lots_spin.setEnabled(tradable and not is_bt and not self._busy)
        self.price_spin.setEnabled(tradable and (not is_bt) and self._order_type == "limit" and not self._busy)
        for key, btn in self.type_seg.buttons.items():
            btn.setEnabled(tradable and not is_bt and not self._busy)
        for b in self.quick_buttons:
            b.setEnabled(tradable and not is_bt and not self._busy)
        self.buy_btn.setEnabled(can_open)
        self.sell_btn.setEnabled(can_open)

        # 平仓按钮文案（显示当前标的持仓手数）
        for side, btn in (("long", self.close_long_btn), ("short", self.close_short_btn)):
            pos = self._position_for(self._symbol, side)
            label = "平多" if side == "long" else "平空"
            if pos is not None:
                btn.setText("%s · %s 手" % (label, fmt_lots(pos.get("lots"))))
            else:
                btn.setText("%s · 无持仓" % label)
            btn.setEnabled(tradable and (not is_bt) and (pos is not None) and (not self._busy))

        # 错误 / 提示
        show_err = (not is_bt) and bool(err) and tradable
        self.error_label.setText(err if show_err else "")
        self.error_label.setVisible(show_err)
        if is_bt:
            hint = "回测模式仅用于研究，不产生实盘委托；切回实盘模式后可下单。"
            role = "muted"
        elif not tradable:
            hint = "该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）。"
            role = "warn"
        elif self._busy:
            hint = "正在处理委托…"
            role = "muted"
        elif self._engine_error or (self._mode == "live" and not self._engine_running):
            hint = "实盘引擎未运行：%s。开仓与撤单暂不可用。" % (str(self._engine_error or "适配器不可用")[:80])
            role = "down"
        elif not armed:
            hint = "实盘总开关未开启：开仓前请先在顶部武装；平仓不受限，仍需二次确认。"
            role = "warn"
        elif self._auto:
            hint = "自动交易运行中；手动委托仍需二次确认，风控与限额由后端实时校验。"
            role = "muted"
        else:
            hint = "每笔委托均需二次确认；风控与限额由后端实时校验。"
            role = "muted"
        self.hint_label.setText(hint)
        self.hint_label.setProperty("role", role)
        repolish(self.hint_label)
        self.ticket.setToolTip("")
        # 账户 / 回测页
        self.acct_stack.setCurrentIndex(1 if is_bt else 0)
        if is_bt and self._bt_sig != self._latest_result:
            self._render_backtest_summary()
            self._bt_sig = self._latest_result
        if is_bt:
            self.bt_env_badge.setText(str(env.get("label") or "回测模式"))
            self.bt_env_badge.setProperty("role", "badge")
            repolish(self.bt_env_badge)

    # ------------------------------------------------------------------ 列表渲染
    def _make_list_page(self, scroll_name: str, layout_name: str) -> Tuple[QScrollArea, QVBoxLayout]:
        sa = QScrollArea()
        sa.setObjectName(scroll_name)
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sa.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner = QWidget()
        inner.setObjectName(layout_name + "Host")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(5)
        lay.addStretch(1)
        sa.setWidget(inner)
        return sa, lay

    def _switch_tab(self, index: int) -> None:
        self.tabs_stack.setCurrentIndex(0 if index == 0 else 1)
        self.pos_tab_btn.setChecked(index == 0)
        self.ord_tab_btn.setChecked(index == 1)

    def _pos_signature(self) -> Any:
        rows = []
        for p in self._positions:
            if not isinstance(p, dict):
                continue
            rows.append(
                (
                    p.get("symbol"),
                    p.get("side"),
                    p.get("lots"),
                    p.get("entry_price"),
                    p.get("mark_price"),
                    p.get("unrealized_pnl"),
                    p.get("unrealized_pnl_pct"),
                )
            )
        return (self._mode, self._busy, self._symbol, tuple(rows))

    def _ord_signature(self) -> Any:
        rows = []
        for o in self._orders:
            if not isinstance(o, dict):
                continue
            rows.append((o.get("id"), o.get("symbol"), o.get("side"), o.get("status"), o.get("lots"), o.get("price"), o.get("reason"), o.get("created_at")))
        return (self._mode, self._busy, tuple(rows))

    def _render_positions(self, force: bool = False) -> None:
        if not hasattr(self, "tabs_stack"):
            return
        sig = self._pos_signature()
        if not force and sig == self._pos_sig:
            self._update_tab_counts()
            return
        self._pos_sig = sig
        lay = self.positions_page[1]
        clear_layout(lay)
        if self._mode == "backtest":
            lay.addWidget(EmptyState("回测模式不产生实盘委托", "回测交易明细请查看底部「回测报告」。", glyph="◇", ui=self._ui))
        elif not self._positions:
            lay.addWidget(EmptyState("暂无持仓", "成交后自动显示；可在上方下单票开仓，或等待策略信号。", glyph="◇", ui=self._ui))
        else:
            for pos in self._positions:
                if isinstance(pos, dict):
                    lay.addWidget(self._build_position_row(pos))
        lay.addStretch(1)
        self._update_tab_counts()

    def _render_orders(self, force: bool = False) -> None:
        if not hasattr(self, "tabs_stack"):
            return
        sig = self._ord_signature()
        if not force and sig == self._ord_sig:
            self._update_tab_counts()
            return
        self._ord_sig = sig
        lay = self.orders_page[1]
        clear_layout(lay)
        if self._mode == "backtest":
            lay.addWidget(EmptyState("回测模式不产生实盘委托", "切回实盘模式后可查看挂单与撤单。", glyph="◇", ui=self._ui))
        elif not self._orders:
            lay.addWidget(EmptyState("暂无委托", "限价委托提交后会显示在这里，可随时撤单。", glyph="◇", ui=self._ui))
        else:
            for order in self._orders:
                if isinstance(order, dict):
                    lay.addWidget(self._build_order_row(order))
        lay.addStretch(1)
        self._update_tab_counts()

    def _update_tab_counts(self) -> None:
        if not hasattr(self, "pos_tab_btn"):
            return
        n_pos = len([p for p in self._positions if isinstance(p, dict)])
        n_ord = len([o for o in self._orders if isinstance(o, dict)])
        self.pos_tab_btn.setText(("持仓 %d" % n_pos) if n_pos else "持仓")
        self.ord_tab_btn.setText(("委托 %d" % n_ord) if n_ord else "委托")
        self.tabs_refresh.setText("")

    def _build_position_row(self, pos: Dict[str, Any]) -> QFrame:
        p = palette(self._ui)
        sym = str(pos.get("symbol") or "")
        meta = self._symbol_map.get(sym) or {}
        side = "long" if str(pos.get("side") or "long") == "long" else "short"
        prec = int(to_float(meta.get("price_precision"), 2) or 2)
        pnl = to_float(pos.get("unrealized_pnl"), 0.0) or 0.0
        pnl_pct = to_float(pos.get("unrealized_pnl_pct"), 0.0) or 0.0
        row = QFrame()
        row.setObjectName("posRow")
        v = QVBoxLayout(row)
        v.setContentsMargins(8, 5, 7, 5)
        v.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(5)
        sym_lb = make_label(display_symbol(sym, meta), "secondary", size=11, bold=True, mono=True, ui=self._ui)
        sym_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sym_lb.setMinimumWidth(0)
        _set_elided(sym_lb, display_symbol(sym, meta))
        top.addWidget(sym_lb, 1)
        top.addWidget(make_badge("多" if side == "long" else "空", "badge-green" if side == "long" else "badge-red"))
        pnl_lb = make_label(("%s (%s)" % (fmt_signed(pnl, 2), fmt_pct(pnl_pct, 2))), "up" if pnl > 0 else ("down" if pnl < 0 else "secondary"), size=11, bold=True, mono=True, ui=self._ui)
        pnl_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pnl_lb.setMinimumWidth(0)
        _set_elided(pnl_lb, "%s (%s)" % (fmt_signed(pnl, 2), fmt_pct(pnl_pct, 2)))
        top.addWidget(pnl_lb, 1)
        v.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        info = "%s 手 · 开 %s · 标 %s" % (
            fmt_lots(pos.get("lots")),
            fmt_price(pos.get("entry_price"), prec),
            fmt_price(pos.get("mark_price"), prec),
        )
        info_lb = make_label(info, "muted", size=9, mono=True, ui=self._ui)
        info_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        info_lb.setMinimumWidth(0)
        _set_elided(info_lb, info)
        info_lb.setToolTip(
            "开仓价 %s · 标记价 %s\n杠杆 %s× · 保证金 %s USDT · 强平价 %s"
            % (
                fmt_price(pos.get("entry_price"), prec),
                fmt_price(pos.get("mark_price"), prec),
                fmt_num(pos.get("leverage"), 1),
                fmt_num(pos.get("margin"), 2),
                fmt_price(pos.get("liquidation_price"), prec),
            )
        )
        bottom.addWidget(info_lb, 1)
        close_btn = make_button("平仓", variant="danger", tooltip="按市价平掉该持仓（二次确认）")
        close_btn.setFixedHeight(22)
        close_btn.setFont(_theme.font(9, True, False, self._ui))
        close_btn.setEnabled(self._mode == "live" and not self._busy)
        close_btn.clicked.connect(lambda _checked=False, s=sym, sd=side: self._request_close(s, sd))
        bottom.addWidget(close_btn)
        v.addLayout(bottom)

        row.setToolTip("该持仓按最新标记价计算浮动盈亏；平仓按钮会弹出确认框。")
        return row

    def _build_order_row(self, order: Dict[str, Any]) -> QFrame:
        p = palette(self._ui)
        sym = str(order.get("symbol") or "")
        meta = self._symbol_map.get(sym) or {}
        prec = int(to_float(meta.get("price_precision"), 2) or 2)
        row = QFrame()
        row.setObjectName("ordRow")
        v = QVBoxLayout(row)
        v.setContentsMargins(8, 5, 7, 5)
        v.setSpacing(2)
        reason = str(order.get("reason") or "")
        act = action_label(reason) if reason else ("买入" if order.get("side") == "buy" else "卖出")
        side = str(order.get("side") or "")
        otype = str(order.get("order_type") or "limit")
        top = QHBoxLayout()
        top.setSpacing(5)
        sym_lb = make_label(display_symbol(sym, meta), "secondary", size=11, bold=True, mono=True, ui=self._ui)
        sym_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sym_lb.setMinimumWidth(0)
        _set_elided(sym_lb, display_symbol(sym, meta))
        top.addWidget(sym_lb, 1)
        top.addWidget(make_badge("限价" if otype == "limit" else "市价", "badge-blue" if otype == "limit" else "badge"))
        top.addWidget(make_badge(act, "badge-green" if side == "buy" else "badge-red"))
        if order.get("reduce_only"):
            top.addWidget(make_badge("只减仓", "badge"))
        cancel_btn = make_button("撤单", variant="danger", tooltip="撤销该挂单（轻确认）")
        cancel_btn.setFixedHeight(22)
        cancel_btn.setFont(_theme.font(9, True, False, self._ui))
        cancel_btn.setEnabled(self._mode == "live" and not self._busy)
        cancel_btn.clicked.connect(lambda _checked=False, o=dict(order): self._request_cancel(o))
        top.addWidget(cancel_btn)
        v.addLayout(top)

        price = to_float(order.get("price"))
        body = "%s 手 @ %s" % (fmt_lots(order.get("lots")), fmt_price(price, prec) if price else "市价")
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        time_lb = make_label(fmt_time(order.get("created_at")), "muted", size=9, mono=True, ui=self._ui)
        time_lb.setFixedWidth(64)
        _set_elided(time_lb, fmt_time(order.get("created_at")))
        bottom.addWidget(time_lb)
        body_lb = make_label(body, "secondary", size=10, mono=True, ui=self._ui)
        body_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        body_lb.setMinimumWidth(0)
        _set_elided(body_lb, body)
        bottom.addWidget(body_lb, 1)
        oid = str(order.get("id") or "")
        id_lb = make_label("#" + oid, "muted", size=9, mono=True, ui=self._ui)
        id_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        id_lb.setMinimumWidth(0)
        id_lb.setMaximumWidth(90)
        _set_elided(id_lb, "#" + oid)
        id_lb.setToolTip("委托号：%s\n状态：%s" % (oid, order.get("status")))
        bottom.addWidget(id_lb)
        v.addLayout(bottom)
        return row

    # ------------------------------------------------------------------ 下单
    def _env_spec_base(self, symbol: str) -> Dict[str, Any]:
        meta = self._symbol_map.get(symbol) or {}
        env = env_state(self._snap, self._boot)
        return {
            "symbol": symbol,
            "display": display_symbol(symbol, meta),
            "price_precision": int(to_float(meta.get("price_precision"), 2) or 2),
            "contract_size": to_float(meta.get("contract_size"), 1.0) or 1.0,
            "env_label": str(env.get("label") or "—"),
            "adapter_id": str(env.get("adapter_id") or "paper"),
            "is_real_money": bool(env.get("is_real_money")),
            "mode": self._mode,
            "scheme_name": str(self._snap.get("active_scheme_name") or (self._boot.get("active_scheme") or {}).get("name") or ""),
        }

    def _build_open_spec(self, action: str) -> Dict[str, Any]:
        lots = float(self.lots_spin.value())
        otype = self._order_type
        price = self.price_spin.value() if otype == "limit" else None
        ref = self._ref_price()
        est = self._calc_est(lots, (price if otype == "limit" else ref), otype)
        spec = self._env_spec_base(self._symbol)
        spec.update(
            {
                "action": action,
                "order_type": otype,
                "lots": lots,
                "price": price,
                "ref_price": ref,
                "notional": est.get("notional"),
                "margin": est.get("margin"),
                "fee": est.get("fee"),
                "leverage": est.get("leverage"),
                "fee_rate": est.get("rate"),
                "is_close": False,
                "position_lots": 0.0,
            }
        )
        return spec

    def _build_close_spec(self, pos: Dict[str, Any]) -> Dict[str, Any]:
        sym = str(pos.get("symbol") or self._symbol)
        meta = self._symbol_map.get(sym) or {}
        lots = to_float(pos.get("lots"), 0.0) or 0.0
        ref = to_float(pos.get("mark_price")) or self._ref_price()
        est = self._calc_est(lots, ref, "market")
        spec = self._env_spec_base(sym)
        spec.update(
            {
                "action": "close_long" if str(pos.get("side")) == "long" else "close_short",
                "order_type": "market",
                "lots": lots,
                "price": None,
                "ref_price": ref,
                "notional": est.get("notional"),
                "margin": None,
                "fee": est.get("fee"),
                "leverage": to_float(pos.get("leverage"), self._leverage()),
                "fee_rate": est.get("rate"),
                "is_close": True,
                "position_lots": lots,
            }
        )
        return spec

    def _on_open(self, action: str) -> None:
        if self._closing or self._busy:
            return
        if not self._tradable:
            self.toastRequested.emit("该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）。", "warning")
            self._sync_ticket_state()
            return
        if self._mode != "live":
            self.toastRequested.emit("回测模式不产生实盘委托；请先切换到实盘模式。", "warning")
            return
        if not self._armed:
            self.toastRequested.emit("实盘总开关未开启：请先点击顶部「实盘总开关」完成武装后再开仓。", "warning")
            return
        ok, err, _est = self.validate_order()
        if not ok:
            self.error_label.setText(err)
            self.error_label.setVisible(True)
            return
        spec = self._build_open_spec(action)
        self._run_order_dialog(spec)

    def _close_current(self, side: str) -> None:
        pos = self._position_for(self._symbol, side)
        if pos is None:
            return
        self._request_close(str(pos.get("symbol") or self._symbol), side)

    def _request_close(self, symbol: str, side: str) -> None:
        if self._closing or self._busy:
            return
        if not self._tradable:
            self.toastRequested.emit("该品种仅提供行情，不支持下单。", "warning")
            return
        if self._mode != "live":
            self.toastRequested.emit("回测模式不产生实盘委托。", "warning")
            return
        pos = self._position_for(symbol, side)
        if pos is None:
            self.toastRequested.emit("当前没有可平的%s持仓。" % ("多头" if side == "long" else "空头"), "warning")
            return
        spec = self._build_close_spec(pos)
        self._run_order_dialog(spec)

    def _run_order_dialog(self, spec: Dict[str, Any]) -> None:
        try:
            dlg = OrderConfirmDialog(self.bridge, spec, self._ui, self)
        except Exception as exc:
            self.errorRequested.emit("无法打开下单确认", str(exc))
            return
        dlg.exec()
        if dlg.order_result is not None:
            payload = dlg.result_payload if isinstance(dlg.result_payload, dict) else {"order": dlg.order_result}
            self.orderSucceeded.emit(payload)
        else:
            # 取消或失败：刷新一次，保证界面与后端口径一致
            self.refreshRequested.emit()

    # ------------------------------------------------------------------ 撤单
    def _request_cancel(self, order: Dict[str, Any]) -> None:
        if self._closing or self._busy:
            return
        if self._mode != "live":
            self.toastRequested.emit("回测模式不产生实盘委托，无法撤单。", "warning")
            return
        oid = str(order.get("id") or "")
        if not oid:
            return
        sym = str(order.get("symbol") or "")
        meta = self._symbol_map.get(sym) or {}
        prec = int(to_float(meta.get("price_precision"), 2) or 2)
        price = to_float(order.get("price"))
        act = action_label(order.get("reason")) if order.get("reason") else ("买入" if order.get("side") == "buy" else "卖出")
        msg = "确认撤销以下挂单？\n\n%s · %s · %s 手 @ %s\n委托号：%s" % (
            display_symbol(sym, meta),
            act,
            fmt_lots(order.get("lots")),
            fmt_price(price, prec) if price else "市价",
            oid,
        )
        dlg = ConfirmDialog(self, title="撤销委托", message=msg, ok_text="确认撤单", cancel_text="取消", danger=True, ui=self._ui)
        if dlg.exec() != 1:  # QDialog.Accepted == 1
            return
        self._set_busy(True)
        run_async(lambda: self.bridge.cancel_order(oid, sym), on_ok=self._on_cancel_ok, on_error=self._on_cancel_err, owner=self)

    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._sync_ticket_state()
        self._render_positions(force=True)
        self._render_orders(force=True)

    def _on_cancel_ok(self, result: Any) -> None:
        order = result.get("order") if isinstance(result, dict) and isinstance(result.get("order"), dict) else {}
        sym = str(order.get("symbol") or "")
        meta = self._symbol_map.get(sym) or {}
        self._set_busy(False)
        msg = "撤单成功：%s %s %s 手" % (
            display_symbol(sym, meta),
            action_label(order.get("reason")) if order.get("reason") else "",
            fmt_lots(order.get("lots")),
        )
        self.toastRequested.emit(msg.strip(), "success")
        self.refreshRequested.emit()

    def _on_cancel_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_busy(False)
        self.toastRequested.emit("撤单失败：%s" % (message or "请稍后重试"), "error")
        self.refreshRequested.emit()

    # ------------------------------------------------------------------ 生命周期
    def stop(self) -> None:
        self._closing = True


__all__ = ["OrderPanel"]
