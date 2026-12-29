"""TradingFlow 原生主窗口（PySide6 / Qt Widgets，MT5 Light 白底终端）。

结构::

    ┌ 顶部工具栏：品牌 · 实盘/回测模式 · 环境/时钟 · 自动交易 · 实盘总开关 · 面板/设置/帮助 ┐
    ├ 行情观察 (220) │ 主图工具条 + 图表网格 │ 账户 / 下单票 / 持仓委托 (334) ┤
    │                │ 底部 Dock：策略因子 / 回测报告 / 深度盘口 / 运行日志          │
    └ 状态栏：连接 · 数据源 · 当前方案 · 模式 · 风控 · 仅供参考 · 更新时间           ┘

所有业务调用均通过 ``NativeBridge``；安全闸门、模式切换、下单/撤单、收藏与设置
都以真实后端返回为准，界面不做乐观状态。

拆分说明：主图工具栏见 ``chart_toolbar.py``；窗口外框构建见
``main_window_chrome.py``；独立窗口 / 图表 detach / F2 全屏管理见
``main_window_popouts.py``。
"""
from __future__ import annotations

import time
import copy
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QSplitter,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .bridge import error_text, run_async, shutdown_async
from .chart_fullscreen import ChartWorkspaceFullscreenWindow
from .chart_grid import CHART_TIMEFRAMES, ChartGrid
from .chart_toolbar import _ChartToolbar
from .dialogs import (
    ArmDialog,
    AutoTradeDialog,
    ConfirmDialog,
    FavoritesDialog,
    HelpDialog,
    OrderConfirmDialog,
    SettingsDialog,
    confirm,
    show_error,
)
from .dock_tabs import DockTabs
from .indicator_dialog import IndicatorSettingsDialog
from .main_window_chrome import MainWindowChromeMixin
from .main_window_popouts import MainWindowPopoutsMixin
from .order_panel import OrderPanel
from .symbol_browser import SymbolBrowserDialog
from .watchlist import WatchlistPanel
from .widgets import (
    ToastOverlay,
    action_label,
    display_symbol,
    env_state,
    fmt_lots,
    fmt_num,
    fmt_pct,
    fmt_price,
    fmt_time,
    inst_type_label,
    inst_type_role,
    is_tradable_meta,
    market_status_note,
    palette,
    repolish,
    set_badge,
    shorten,
    to_float,
)

TIMEFRAMES: Sequence[str] = CHART_TIMEFRAMES
DOCK_TABS: Sequence[str] = ("strategy", "backtest", "depth", "logs")


class MainWindow(MainWindowChromeMixin, MainWindowPopoutsMixin, QMainWindow):
    """TradingFlow 原生终端主窗口。"""

    POLL_LIVE_MS = 400
    POLL_BT_MS = 1500
    SPARK_MS = 3600

    def __init__(self, bridge: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._app = QApplication.instance()
        self._closing = False
        self._shutdown_done = False
        self._shown_once = False
        self._post_done = False
        self._applying_layout = False
        self._ui_save_pending: Dict[str, Any] = {}
        self._ui_save_inflight = False

        self._boot: Dict[str, Any] = {}
        self._snap: Dict[str, Any] = {}
        self.snapshot: Dict[str, Any] = {}
        self.ui: Dict[str, Any] = {}
        self.mode = "live"
        self.symbol = ""
        self.timeframe = "15m"
        self.view = "kline"
        self._symbols: List[Dict[str, Any]] = []
        self._symbol_map: Dict[str, Dict[str, Any]] = {}
        self._scheme: Optional[Dict[str, Any]] = None
        self.latest_result: Optional[Dict[str, Any]] = None
        self.current_scheme_id: Optional[str] = None
        self._favorites: Dict[str, Any] = {"groups": [], "items": {}}
        self._poll_errors = 0
        self._poll_toast_sent = False
        self._last_poll_error = ""
        self._mode_busy = False
        self._arm_busy = False
        self._auto_busy = False
        self._risk_busy = False
        self._bt_running = False
        self._scheme_token = 0
        self._chart_err_toast_at = 0.0
        self._last_chart_error = ""
        self._shortcuts: Dict[str, QShortcut] = {}
        self._shortcuts_enabled = True
        self._fullscreen_active = False
        self._chart_fullscreen_window: Optional[ChartWorkspaceFullscreenWindow] = None
        self._panel_actions: Dict[str, QAction] = {}
        self._default_layout: Dict[str, Any] = {}
        self._watchlist_open = True
        self._order_open = True
        self._dock_open = True
        self._wl_width_saved = 220
        self._op_width_saved = 334
        self._dock_height_open = 232
        self._default_dock_tab = "strategy"
        self._toolbar_compact = False
        self._exit_scheduled = False
        self._arm_last_error = ""
        self._dock_base_height = 330
        self._dock_auto_expanded = False
        self._dock_user_resized = False
        self._popped: Dict[str, bool] = {"watchlist": False, "order": False, "chart": False}
        # v5.2：底部四卡（strategy/backtest/depth/logs）独立时主 dock 自动最小化；关闭后恢复默认比例
        self._popped_dock: set = set()
        self._dock_popped = False
        self._popouts: Dict[str, Any] = {}
        self._popout_content: Dict[str, Any] = {}
        self._popout_timers: Dict[str, Any] = {}
        self._popout_last_mode = "live"
        self._popout_bt: Any = None
        self._chart_popouts: Dict[int, Any] = {}
        # 兼容旧版单图 popout 的状态字段；V5.5 网格使用 chart_grid 自己的 placeholder。
        self._chart_placeholder: Any = None
        self._browser: Any = None
        self._latency_sig: Any = None
        self._catalog_summary: Dict[str, Any] = {}
        self._catalog_leverage_cache: Dict[str, Any] = {}

        self._load_initial_state()
        self.setWindowTitle("TradingFlow · 量化终端")
        self.setMinimumSize(1180, 720)
        self._initial_size = self._initial_window_size()
        self.resize(*self._initial_size)

        self._build_ui()
        self._init_layout()
        self._connect_signals()
        self._setup_timers()
        self._setup_shortcuts()
        self._sync_overlay_buttons()
        self._sync_mode_buttons()
        self._apply_toolbar_compact(False)
        self._sync_topbar()
        self._sync_footer()
        self._sync_layout_actions()

        # 初始数据
        self._apply_bootstrap_to_widgets(self._boot, initial=True)
        self._initial_chart_load()
        try:
            self._refresh_snapshot(force=True)
        except Exception:
            pass
        self.watchlist.start()

        if self._app is not None:
            try:
                self._app.focusChanged.connect(self._on_focus_changed)
            except Exception:
                pass
        self._clock_timer.start(1000)
        self._update_clock()
        QTimer.singleShot(0, self._post_show)

    # =====================================================================
    # 初始状态
    # =====================================================================
    def _initial_window_size(self) -> Tuple[int, int]:
        """初始窗口尺寸：优先 app_config.window（app.json 1536×900），缺省 1500×900。"""
        width, height = 1500, 900
        try:
            ctrl = getattr(self.bridge, "controller", None)
            app_cfg = getattr(ctrl, "app_config", None)
            if isinstance(app_cfg, dict):
                win = app_cfg.get("window")
                if isinstance(win, dict):
                    vw = to_float(win.get("width"))
                    vh = to_float(win.get("height"))
                    if vw is not None and vw > 0:
                        width = int(vw)
                    if vh is not None and vh > 0:
                        height = int(vh)
        except Exception:
            pass
        return max(1180, min(4096, width)), max(720, min(2400, height))

    def _load_initial_state(self) -> None:
        boot: Dict[str, Any] = {}
        try:
            raw = self.bridge.bootstrap()
            if isinstance(raw, dict):
                boot = raw
        except Exception as exc:
            boot = {}
            self._boot_error = str(exc)
        ui: Dict[str, Any] = {}
        if isinstance(boot.get("ui"), dict):
            ui = dict(boot["ui"])
        else:
            try:
                ui = self.bridge.get_ui() or {}
            except Exception:
                ui = {}
        self._boot = boot
        self.ui = ui if isinstance(ui, dict) else {}
        self._favorites = boot.get("favorites") if isinstance(boot.get("favorites"), dict) else {"groups": [], "items": {}}
        self._symbols = [dict(s) for s in (boot.get("symbols") or []) if isinstance(s, dict) and s.get("symbol")]
        self._symbol_map = {str(s["symbol"]): s for s in self._symbols}
        self.mode = str(boot.get("mode") or "live")
        if self.mode not in ("live", "backtest"):
            self.mode = "live"
        self.current_scheme_id = str(boot.get("active_scheme_id") or "") or None
        self._scheme = boot.get("active_scheme") if isinstance(boot.get("active_scheme"), dict) else None
        self.latest_result = boot.get("latest_result") if isinstance(boot.get("latest_result"), dict) else None
        chart_cfg = self.ui.get("chart") if isinstance(self.ui.get("chart"), dict) else {}
        tf = str(chart_cfg.get("default_timeframe") or "15m")
        self.timeframe = tf if tf in TIMEFRAMES else "15m"
        self.symbol = str(self._symbols[0]["symbol"]) if self._symbols else ""
        # 初始快照（bootstrap 自带）
        snap = boot.get("snapshot") if isinstance(boot.get("snapshot"), dict) else {}
        self._snap = dict(snap)

    # =====================================================================
    # 构建 UI
    # =====================================================================
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralRoot")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._central = central
        self._root_layout = root

        root.addWidget(self._build_topbar())

        # ---- 主工作区
        self.root_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.root_splitter.setObjectName("rootSplitter")
        self.root_splitter.setChildrenCollapsible(False)
        self.root_splitter.setHandleWidth(7)
        _grip = palette(self.ui)["toolbar_border"]
        self.root_splitter.setStyleSheet(
            "QSplitter#rootSplitter::handle:horizontal { background: %(grip)s; border-left: 1px solid %(line)s; border-right: 1px solid %(line)s; }"
            " QSplitter#rootSplitter::handle:horizontal:hover { background: %(accent)s; border-color: %(accent)s; }"
            % {"grip": _grip, "line": palette(self.ui)["border_light"], "accent": palette(self.ui)["accent"]}
        )

        self.watchlist = WatchlistPanel(self.bridge, self.ui)
        self.watchlist.setObjectName("watchlistPanel")
        self.root_splitter.addWidget(self.watchlist)

        # 中间：工具条 + 图表 / 底部 Dock
        self.center_splitter = QSplitter(Qt.Orientation.Vertical)
        self.center_splitter.setObjectName("centerSplitter")
        self.center_splitter.setChildrenCollapsible(False)
        self.center_splitter.setHandleWidth(7)
        self.center_splitter.setStyleSheet(
            "QSplitter#centerSplitter::handle:vertical { background: %(grip)s; border-top: 1px solid %(line)s; border-bottom: 1px solid %(line)s; }"
            " QSplitter#centerSplitter::handle:vertical:hover { background: %(accent)s; border-color: %(accent)s; }"
            % {"grip": _grip, "line": palette(self.ui)["border_light"], "accent": palette(self.ui)["accent"]}
        )

        self.chart_column = QWidget()
        self.chart_column.setObjectName("chartColumn")
        self.chart_column.setMinimumHeight(230)
        self.chart_column.setMinimumWidth(360)
        cc = QVBoxLayout(self.chart_column)
        cc.setContentsMargins(0, 0, 0, 0)
        cc.setSpacing(0)
        self.chart_grid = ChartGrid(self.bridge, ui_config=self.ui, symbols=self._symbols)
        self.chart_grid.setObjectName("chartGridRoot")
        self.chart = self.chart_grid.primary_chart
        try:
            self.chart.replayStateChanged.connect(self._on_replay_state_changed)
        except Exception:
            pass
        try:
            self.chart.allHistoryStateChanged.connect(self._on_all_history_state_changed)
        except Exception:
            pass
        self.chart_toolbar = self._build_chart_toolbar()
        cc.addWidget(self.chart_toolbar)
        cc.addWidget(self.chart_grid, 1)
        self.center_splitter.addWidget(self.chart_column)

        self.dock = DockTabs(self.bridge, self.ui)
        self.center_splitter.addWidget(self.dock)
        self.center_splitter.setStretchFactor(0, 1)
        self.center_splitter.setStretchFactor(1, 0)
        self.root_splitter.addWidget(self.center_splitter)

        self.order_panel = OrderPanel(self.bridge, self.ui)
        self.root_splitter.addWidget(self.order_panel)
        self.root_splitter.setStretchFactor(0, 0)
        self.root_splitter.setStretchFactor(1, 1)
        self.root_splitter.setStretchFactor(2, 0)
        self.root_splitter.setSizes([220, 900, 334])
        self.center_splitter.setSizes([500, 330])

        root.addWidget(self.root_splitter, 1)
        root.addWidget(self._build_footer())

        # Toast 叠加层（右下角、不阻塞）
        self.toast_overlay = ToastOverlay(central, self.ui)
        self.toast_overlay.hide()

    # ------------------------------------------------------------------ K 线倒放（v4.2）
    def _sync_replay_button(self, active: bool) -> None:
        btn = getattr(self, "replay_btn", None)
        if btn is None:
            return
        try:
            btn.blockSignals(True)
            btn.setChecked(bool(active))
            btn.blockSignals(False)
            btn.setToolTip(
                "倒放中：点击退出并恢复完整 K 线（也可用图内浮层退出）"
                if active
                else "K 线倒放：从最新 K 线逐步向历史回退（暂停/单步/调速/退出在图内浮层）；回测模式可同时开启"
            )
        except Exception:
            pass

    def _on_replay_state_changed(self, active: bool = False) -> None:
        self._sync_replay_button(bool(active))

    def _on_replay_clicked(self, checked: bool = False) -> None:
        if getattr(self, "_closing", False):
            return
        if getattr(self, "view", "kline") != "kline":
            self._sync_replay_button(False)
            self._toast("倒放仅适用于 K 线图；请先切回 K 线视图。", "warning")
            return
        toggle = getattr(self.chart, "toggle_reverse_replay", None)
        if not callable(toggle):
            self._sync_replay_button(False)
            self._toast("当前图表不支持倒放。", "warning")
            return
        try:
            active = bool(toggle())
            self._sync_replay_button(active)
            if active:
                self._toast("已开始倒放：可用图内浮层暂停 / 单步 / 调速 / 退出。", "info")
        except Exception as exc:
            self._sync_replay_button(False)
            self._toast("倒放操作失败：%s" % str(exc)[:120], "warning")

    # ------------------------------------------------------------------ 全部历史 K 线（v4.3）
    def _sync_all_history_button(self, active: bool) -> None:
        btn = getattr(self, "all_history_btn", None)
        if btn is None:
            return
        try:
            btn.blockSignals(True)
            btn.setChecked(bool(active))
            btn.blockSignals(False)
            btn.setToolTip(
                "全部历史模式：已加载 API 提供的全部 K 线；点击退出并恢复普通历史范围"
                if active
                else "加载 API 提供的全部历史 K 线（OKX 可回溯至上市；15m 约 25 万根，首次可能需数分钟，已缓存；加载期间暂停自动刷新）"
            )
        except Exception:
            pass

    def _on_all_history_state_changed(self, active: bool = False) -> None:
        self._sync_all_history_button(bool(active))

    def _on_all_history_clicked(self, checked: bool = False) -> None:
        if getattr(self, "_closing", False):
            return
        if getattr(self, "view", "kline") != "kline":
            self._sync_all_history_button(False)
            self._toast("全部历史仅适用于 K 线图；请先切回 K 线视图。", "warning")
            return
        toggle = getattr(self.chart, "toggle_all_history", None)
        if not callable(toggle):
            self._sync_all_history_button(False)
            self._toast("当前图表不支持全部历史加载。", "warning")
            return
        try:
            active = bool(toggle())
            self._sync_all_history_button(active)
            if active:
                self._toast("正在读取全部历史 K 线…首次可能需数分钟（OKX 全量分页），期间暂停自动刷新。", "info")
        except Exception as exc:
            self._sync_all_history_button(False)
            self._toast("加载全部历史失败：%s" % str(exc)[:120], "warning")

    # =====================================================================
    # 信号连接 / 定时器 / 热键
    # =====================================================================
    def _connect_signals(self) -> None:
        self.watchlist.symbolSelected.connect(self._on_symbol_selected)
        self.watchlist.manageRequested.connect(self._open_favorites)
        self.watchlist.favoritesChanged.connect(self._on_watch_favorites_changed)
        self.watchlist.errorOccurred.connect(self._on_watch_error)
        self.watchlist.browserRequested.connect(self._open_symbol_browser)
        self.watchlist.popoutRequested.connect(lambda: self._on_popout_requested("watchlist"))

        self.order_panel.orderSucceeded.connect(self._on_order_succeeded)
        self.order_panel.toastRequested.connect(self._toast)
        self.order_panel.errorRequested.connect(self._show_error)
        self.order_panel.refreshRequested.connect(self._on_panel_refresh)
        self.order_panel.resetRiskRequested.connect(self._on_reset_risk)
        self.order_panel.riskSettingsRequested.connect(lambda: self._open_settings(6))
        self.order_panel.showBacktestRequested.connect(self._show_backtest_tab)
        self.order_panel.popoutRequested.connect(lambda: self._on_popout_requested("order"))
        self.order_panel.snapshotPatched.connect(self._on_order_snapshot_patched)

        self.dock.openStudioRequested.connect(self._open_studio)
        self.dock.runBacktestRequested.connect(self._on_run_backtest)
        self.dock.collapseRequested.connect(self._on_dock_collapse_requested)
        self.dock.popoutRequested.connect(self._on_dock_popout_requested)
        self.dock.tabChanged.connect(self._on_dock_tab_changed)
        self.dock.backtestResult.connect(self._on_backtest_result)
        self.dock.backtestStarted.connect(self._on_backtest_started)
        self.dock.backtestFinished.connect(self._on_backtest_finished)
        self.dock.errorOccurred.connect(self._on_dock_error)
        self.dock.toastRequested.connect(self._toast)

        self.chart.dataUpdated.connect(self._on_chart_data_updated)
        try:
            self.chart.crosshairChanged.connect(self._on_crosshair_changed)
        except Exception:
            pass
        try:
            self.chart.customIndicatorsChanged.connect(self._on_indicators_applied)
        except Exception:
            pass
        self.chart_grid.symbolChanged.connect(self._on_grid_symbol_changed)
        self.chart_grid.uiConfigChanged.connect(self._on_grid_ui_config_changed)
        self.chart_grid.contextChanged.connect(self._sync_chart_popout_header)
        self.chart_grid.chartDetached.connect(self._on_chart_grid_detached)
        self.chart_grid.chartRestored.connect(self._on_chart_grid_restored)
        self.chart_grid.errorOccurred.connect(self._on_chart_error)

        self.root_splitter.splitterMoved.connect(self._on_splitter_moved)
        self.center_splitter.splitterMoved.connect(self._on_splitter_moved)

    def _setup_timers(self) -> None:
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(self.POLL_LIVE_MS)
        self._poll_timer.timeout.connect(self._on_poll_tick)
        self._poll_timer.start(self._poll_interval())

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)

        self._ui_save_timer = QTimer(self)
        self._ui_save_timer.setSingleShot(True)
        self._ui_save_timer.setInterval(520)
        self._ui_save_timer.timeout.connect(self._flush_ui_save)

    def _setup_shortcuts(self) -> None:
        hk = self.ui.get("hotkeys") if isinstance(self.ui.get("hotkeys"), dict) else {}
        mapping: List[Tuple[str, str, Any]] = [
            ("reset_view", "重置视图", self._hotkey_reset),
            ("refresh", "刷新数据", self._hotkey_refresh),
            ("open_studio", "策略工坊", self._hotkey_studio),
            ("toggle_depth", "深度图切换", self._hotkey_depth),
            ("toggle_fullscreen", "全屏模式", self._hotkey_fullscreen),
            ("open_settings", "设置", self._hotkey_settings),
            ("help", "帮助", self._hotkey_help),
        ]
        for name, _label, handler in mapping:
            key = str(hk.get(name) or ("F2" if name == "toggle_fullscreen" else "")).strip()
            if not key:
                continue
            seq = QKeySequence(key)
            if seq.isEmpty():
                continue
            sc = QShortcut(seq, self)
            sc.setContext(Qt.ShortcutContext.ApplicationShortcut if name == "toggle_fullscreen" else Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(handler)
            self._shortcuts[name] = sc

    def _is_text_input(self, w: Any) -> bool:
        if w is None:
            return False
        try:
            return isinstance(w, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit, QTextBrowser))
        except Exception:
            return False

    def _on_focus_changed(self, old: Any, new: Any) -> None:
        if self._closing:
            return
        allow = True
        try:
            if new is not None:
                if new.window() is not self:
                    allow = False
                if self._is_text_input(new):
                    allow = False
        except Exception:
            allow = True
        self._shortcuts_enabled = allow
        for sc in self._shortcuts.values():
            try:
                sc.setEnabled(allow)
            except Exception:
                pass

    def _shortcut_ok(self) -> bool:
        if self._closing:
            return False
        try:
            if QApplication.activeModalWidget() is not None:
                return False
        except Exception:
            pass
        fw = QApplication.focusWidget() if self._app is not None else None
        if fw is not None:
            try:
                if fw.window() is not self:
                    return False
            except Exception:
                pass
            if self._is_text_input(fw):
                return False
        return True

    def _hotkey_reset(self) -> None:
        if self._shortcut_ok():
            self._on_reset_view_clicked()

    def _hotkey_refresh(self) -> None:
        if self._shortcut_ok():
            self.refresh_all()

    def _hotkey_studio(self) -> None:
        if self._shortcut_ok():
            self._open_studio()

    def _hotkey_depth(self) -> None:
        if self._shortcut_ok():
            self._toggle_depth()

    def _hotkey_fullscreen(self) -> None:
        if self._shortcut_ok():
            self._toggle_fullscreen()

    def _hotkey_settings(self) -> None:
        if self._shortcut_ok():
            self._open_settings()

    def _hotkey_help(self) -> None:
        if self._shortcut_ok():
            self._open_help()

    # =====================================================================
    # 布局
    # =====================================================================
    def _init_layout(self) -> None:
        layout = self.ui.get("layout") if isinstance(self.ui.get("layout"), dict) else {}

        def _int(key: str, default: int) -> int:
            v = to_float(layout.get(key), float(default))
            return int(v if v is not None else default)

        self._watchlist_open = bool(layout.get("watchlist_open", True))
        self._order_open = bool(layout.get("order_panel_open", True))
        self._dock_open = bool(layout.get("dock_open", True))
        self._wl_width_saved = max(200, min(520, _int("watchlist_width", 220)))
        self._op_width_saved = max(316, min(560, _int("order_panel_width", 334)))
        # v2：默认 dock 330；兼容旧默认 232（视为 330）；其它值视为用户自定义尺寸（优先保留）
        raw_dock = layout.get("dock_height")
        raw_h: Optional[int] = None
        try:
            raw_h = int(float(raw_dock)) if raw_dock is not None else None
        except Exception:
            raw_h = None
        if raw_h is None or raw_h == 232:
            base_h = 330
            user_resized = False
        else:
            base_h = max(130, min(600, raw_h))
            user_resized = raw_h != 330
        self._dock_base_height = base_h
        self._dock_height_open = base_h
        self._dock_user_resized = bool(user_resized)
        self._dock_auto_expanded = False
        tab = str(layout.get("default_dock_tab") or "strategy")
        self._default_dock_tab = tab if tab in DOCK_TABS else "strategy"
        self._default_layout = {
            "watchlist_width": self._wl_width_saved,
            "order_panel_width": self._op_width_saved,
            "dock_height": self._dock_base_height,
        }

        self.watchlist.setVisible(self._watchlist_open)
        self.order_panel.setVisible(self._order_open)
        self.dock.set_default_tab(self._default_dock_tab)
        self.dock.set_collapsed(not self._dock_open)
        self.watchlist.set_selected(self.symbol)
        # 默认 tab 为回测报告时，自动拉高 dock（用户自定义尺寸优先）
        self._auto_dock_for_tab()

    def _layout_dict(self) -> Dict[str, Any]:
        return {
            "watchlist_open": bool(self._watchlist_open),
            "order_panel_open": bool(self._order_open),
            "dock_open": bool(self._dock_open),
            "watchlist_width": int(self._wl_width_saved),
            "order_panel_width": int(self._op_width_saved),
            "dock_height": int(self._dock_base_height if self._dock_auto_expanded else self._dock_height_open),
            "default_dock_tab": str(self._default_dock_tab),
        }

    def _remember_sizes(self) -> None:
        if self._applying_layout:
            return
        try:
            if (not self._popped.get("watchlist")) and self._watchlist_open and self.watchlist.isVisible() and self.watchlist.width() >= 200:
                self._wl_width_saved = int(self.watchlist.width())
            if (not self._popped.get("order")) and self._order_open and self.order_panel.isVisible() and self.order_panel.width() >= 280:
                self._op_width_saved = int(self.order_panel.width())
            if self._dock_open and self.dock.isVisible() and self.dock.height() >= 100 and not self._dock_auto_expanded:
                self._dock_height_open = int(self.dock.height())
                self._dock_base_height = self._dock_height_open
        except Exception:
            pass

    def _apply_layout_sizes(self) -> None:
        if self._closing:
            return
        self._applying_layout = True
        try:
            total = self.root_splitter.width()
            if total <= 0:
                return
            handle = max(2, self.root_splitter.handleWidth())
            wl_present = (not self._popped.get("watchlist")) and self.watchlist.parent() is self.root_splitter
            op_present = (not self._popped.get("order")) and self.order_panel.parent() is self.root_splitter
            wl = self._wl_width_saved if (self._watchlist_open and wl_present) else 0
            op = self._op_width_saved if (self._order_open and op_present) else 0
            handles = int(wl_present) + int(op_present)
            max_side = max(0, total - 360 - handle * handles)
            if wl + op > max_side and (wl + op) > 0:
                scale = max_side / float(wl + op)
                wl = int(wl * scale)
                op = int(op * scale)
            center = max(320, total - wl - op - handle * handles)
            sizes: List[int] = []
            if wl_present:
                sizes.append(wl)
            sizes.append(center)
            if op_present:
                sizes.append(op)
            self.root_splitter.setSizes(sizes)
            th = self.center_splitter.height()
            if th > 0:
                ch = max(2, self.center_splitter.handleWidth())
                if self._popped.get("chart") and not self.chart_column.isVisible():
                    # v5.2：图表独立窗口打开期间，主图区自动最小化（隐藏），中心区让给 dock
                    if self._dock_popped:
                        self.center_splitter.setSizes([0, 34])
                    elif self._dock_open:
                        self.center_splitter.setSizes([0, th])
                    else:
                        self.center_splitter.setSizes([0, 34])
                elif self._dock_popped:
                    # v5.2：底部页签独立窗口打开期间，主 dock 自动最小化为 34px 条
                    self.center_splitter.setSizes([max(120, th - 34 - ch), 34])
                elif self._dock_open:
                    dh = int(max(130, min(self._dock_height_open, max(130, th - 230))))
                    self.center_splitter.setSizes([max(120, th - dh - ch), dh])
                else:
                    self.center_splitter.setSizes([max(100, th - 34 - ch), 34])
        except Exception:
            pass
        finally:
            self._applying_layout = False

    def _on_splitter_moved(self, *args: Any) -> None:
        if self._applying_layout or self._closing or not self._shown_once:
            return
        try:
            if self.sender() is self.center_splitter and self._dock_open and self.dock.height() > 40:
                # 用户手动拖动 dock 高度：以其为准，不再自动放大/恢复
                self._dock_user_resized = True
                self._dock_auto_expanded = False
        except Exception:
            pass
        self._remember_sizes()
        self._queue_layout_save()

    def _on_dock_collapse_requested(self, collapsed: bool) -> None:
        self._set_dock_open(not collapsed)

    def _set_dock_open(self, open_: bool) -> None:
        if self._closing or open_ == self._dock_open:
            self._sync_layout_actions()
            return
        if not open_:
            self._remember_sizes()
        self._dock_open = bool(open_)
        self.dock.set_collapsed(not self._dock_open)
        if self._dock_open:
            self._auto_dock_for_tab()
        self._apply_layout_sizes()
        self._sync_layout_actions()
        self._queue_layout_save()
        if self._dock_open:
            self.dock.refresh_active()

    def _auto_dock_for_tab(self) -> bool:
        """选「回测报告」且用户未手动调过尺寸时自动把 dock 拉到 380；离开时恢复 base。"""
        try:
            if not self._dock_open:
                return False
            tab = self.dock.current_tab()
            if tab == "backtest":
                if (not self._dock_user_resized) and (not self._dock_auto_expanded) and self._dock_base_height < 380:
                    self._dock_height_open = 380
                    self._dock_auto_expanded = True
                    return True
            else:
                if self._dock_auto_expanded:
                    self._dock_height_open = self._dock_base_height
                    self._dock_auto_expanded = False
                    return True
        except Exception:
            pass
        return False

    def _ensure_dock_open(self) -> None:
        if not self._dock_open:
            self._set_dock_open(True)

    def _on_panel_action(self, name: str, checked: bool) -> None:
        if self._closing:
            return
        if name == "watchlist":
            self._set_panel_open("watchlist", bool(checked))
        elif name == "order":
            self._set_panel_open("order", bool(checked))
        elif name == "dock":
            self._set_dock_open(bool(checked))

    def _set_panel_open(self, which: str, open_: bool) -> None:
        if which == "watchlist":
            if self._popped.get("watchlist"):
                self._close_popout("watchlist")
            if open_ == self._watchlist_open:
                self._sync_layout_actions()
                return
            if not open_:
                self._remember_sizes()
            self._watchlist_open = bool(open_)
            self.watchlist.setVisible(self._watchlist_open)
            if self._watchlist_open:
                QTimer.singleShot(80, self.watchlist.refresh_sparklines)
        elif which == "order":
            if self._popped.get("order"):
                self._close_popout("order")
            if open_ == self._order_open:
                self._sync_layout_actions()
                return
            if not open_:
                self._remember_sizes()
            self._order_open = bool(open_)
            self.order_panel.setVisible(self._order_open)
        else:
            self._set_dock_open(bool(open_))
            return
        self._apply_layout_sizes()
        self._sync_layout_actions()
        self._queue_layout_save()

    def _on_panel_action_safe(self, name: str, checked: bool) -> None:  # pragma: no cover - 兼容
        self._on_panel_action(name, checked)

    def _show_panel_menu(self) -> None:
        self._sync_layout_actions()
        try:
            pos = self.panel_btn.mapToGlobal(QPoint(0, self.panel_btn.height() + 4))
            self._panel_menu.exec(pos)
        except Exception:
            pass

    def _reset_panel_layout(self) -> None:
        if self._closing:
            return
        self._watchlist_open = True
        self._order_open = True
        self._dock_open = True
        self._wl_width_saved = int(self._default_layout.get("watchlist_width", 220))
        self._op_width_saved = int(self._default_layout.get("order_panel_width", 334))
        self._dock_base_height = int(self._default_layout.get("dock_height", 330))
        self._dock_height_open = self._dock_base_height
        self._dock_user_resized = False
        self._dock_auto_expanded = False
        for key in ("watchlist", "order", "chart"):
            if self._popped.get(key):
                self._close_popout(key)
        for key in list(self._popped_dock):
            try:
                self._close_popout(key)
            except Exception:
                pass
        self._dock_popped = False
        self.watchlist.setVisible(True)
        self.order_panel.setVisible(True)
        self.dock.set_collapsed(False)
        self._auto_dock_for_tab()
        self._apply_layout_sizes()
        self._sync_layout_actions()
        self._queue_layout_save()
        self._toast("面板布局已重置为默认。", "info")

    def _sync_layout_actions(self) -> None:
        if not self._panel_actions:
            return
        values = {
            "watchlist": bool(self._watchlist_open) and self.watchlist.isVisible(),
            "order": bool(self._order_open) and self.order_panel.isVisible(),
            "dock": bool(self._dock_open),
        }
        for name, act in self._panel_actions.items():
            try:
                act.blockSignals(True)
                act.setChecked(bool(values.get(name, True)))
                act.blockSignals(False)
            except Exception:
                pass

    # ------------------------------------------------------------------ UI 保存（防抖）
    def _merge_patch(self, base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(base)
        for k, v in (patch or {}).items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = self._merge_patch(out[k], v)
            else:
                out[k] = v
        return out

    def _queue_ui_save(self, patch: Dict[str, Any]) -> None:
        if self._closing:
            return
        self._ui_save_pending = self._merge_patch(self._ui_save_pending, patch)
        try:
            self._ui_save_timer.start()
        except Exception:
            pass

    def _queue_layout_save(self) -> None:
        self._queue_ui_save({"layout": self._layout_dict()})

    def _flush_ui_save(self) -> None:
        if self._closing or self._ui_save_inflight or not self._ui_save_pending:
            return
        patch = self._ui_save_pending
        self._ui_save_pending = {}
        self._ui_save_inflight = True
        run_async(lambda: self.bridge.update_ui(patch), on_ok=self._on_ui_saved, on_error=self._on_ui_save_err, owner=self)

    def _on_ui_saved(self, result: Any) -> None:
        self._ui_save_inflight = False
        # 成功：只更新返回中的 layout/chart 值，不覆盖本地最新状态
        if self._ui_save_pending:
            try:
                self._ui_save_timer.start()
            except Exception:
                pass

    def _on_ui_save_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._ui_save_inflight = False
        self._toast("保存界面布局失败：%s" % (message or "请检查配置文件权限"), "warning")

    def _save_ui_sync(self) -> None:
        try:
            self._ui_save_timer.stop()
        except Exception:
            pass
        pending = dict(self._ui_save_pending)
        self._ui_save_pending = {}
        self._remember_sizes()
        layout = self._layout_dict()
        pending = self._merge_patch(pending, {"layout": layout})
        if not pending:
            return
        try:
            self.bridge.update_ui(pending)
        except Exception:
            pass

    # =====================================================================
    # 数据轮询 / 快照
    # =====================================================================
    def _poll_interval(self) -> int:
        return self.POLL_LIVE_MS if self.mode == "live" else self.POLL_BT_MS

    def _on_poll_tick(self) -> None:
        if self._closing:
            return
        try:
            if QApplication.activeModalWidget() is not None:
                return
        except Exception:
            pass
        self._refresh_snapshot()

    def _refresh_snapshot(self, force: bool = False) -> None:
        if self._closing:
            return
        try:
            raw = self.bridge.snapshot()
        except Exception as exc:
            self._handle_poll_error(str(exc))
            return
        snap = raw.get("snapshot", raw) if isinstance(raw, dict) else None
        if not isinstance(snap, dict):
            self._handle_poll_error("快照格式异常")
            return
        self._apply_snapshot(snap)

    def _apply_snapshot(self, snap: Dict[str, Any]) -> None:
        prev_errors = self._poll_errors
        self._poll_errors = 0
        new_mode = str(snap.get("mode") or self.mode or "live")
        if new_mode not in ("live", "backtest"):
            new_mode = "live"
        if new_mode != self.mode:
            self._handle_external_mode(new_mode)
        self.snapshot = snap
        self._snap = snap
        self.mode = new_mode
        try:
            self.watchlist.apply_snapshot(snap)
        except Exception:
            pass
        try:
            self.order_panel.apply_snapshot(snap)
        except Exception:
            pass
        try:
            self.dock.apply_snapshot(snap)
        except Exception:
            pass
        try:
            self._sync_popouts_snapshot(snap)
        except Exception:
            pass
        try:
            if self._browser is not None:
                self._browser.update_snapshot(snap)
        except Exception:
            pass
        self._sync_topbar()
        self._sync_footer()
        sid = str(snap.get("active_scheme_id") or "")
        if sid and sid != (self.current_scheme_id or ""):
            self.current_scheme_id = sid
            self._reload_scheme_async(sid)
        if prev_errors:
            self._poll_toast_sent = False
            self._last_poll_error = ""
            self._toast("连接已恢复，数据已更新。", "success")

    def _on_order_snapshot_patched(self, snap: Any) -> None:
        """v4.1：下单票杠杆设置成功后即时合并本地 snapshot（保留其它字段，不触发后台刷新）。"""
        if self._closing or not isinstance(snap, dict):
            return
        try:
            self.snapshot = copy.deepcopy(snap)
            self._snap = self.snapshot
            self._sync_topbar()
            self._sync_footer()
        except Exception:
            pass

    def _handle_poll_error(self, message: str) -> None:
        self._poll_errors += 1
        self._last_poll_error = str(message or "连接失败")
        if self._poll_errors == 1:
            self._sync_topbar()
            self._sync_footer()
        if self._poll_errors >= 3 and not self._poll_toast_sent:
            self._poll_toast_sent = True
            self._toast("行情快照刷新失败，正在重连…（保留上次数据）", "warning")

    def _handle_external_mode(self, new_mode: str) -> None:
        """外部（如策略工坊保存并回测）切换了模式：图表 / dock 跟随，不调用后端。"""
        old = self.mode
        if new_mode == old:
            return
        self.mode = new_mode
        try:
            self.chart_grid.set_mode(new_mode)
        except Exception:
            pass
        try:
            self._poll_timer.setInterval(self._poll_interval())
        except Exception:
            pass
        try:
            self.dock.on_mode_changed(new_mode)
        except Exception:
            pass
        self._apply_markers()
        self._sync_mode_buttons()
        self._sync_view_state()
        try:
            self._sync_popouts_snapshot(self.snapshot or {})
        except Exception:
            pass
        self._sync_chart_popout_header()
        if new_mode == "backtest":
            try:
                self.dock.refresh_backtest()
            except Exception:
                pass

    def _on_panel_refresh(self) -> None:
        self._refresh_snapshot(force=True)

    def _env(self) -> Dict[str, Any]:
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else self._snap
        if not snap:
            snap = {}
        return env_state(snap, self._boot)

    # ------------------------------------------------------------------ 顶栏同步
    def _sync_topbar(self) -> None:
        if not hasattr(self, "env_label"):
            return
        p = palette(self.ui)
        env = self._env()
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        armed = bool(live.get("armed", False)) and self.mode == "live"
        auto = bool(live.get("auto_trading", False)) and self.mode == "live"

        # 环境标签
        label = str(env.get("label") or "—")
        if self.env_label.text() != label:
            self.env_label.setText(label)
        role = "down" if env.get("is_real_money") else "secondary"
        if self.env_label.property("role") != role:
            self.env_label.setProperty("role", role)
            repolish(self.env_label)

        # 连接色点
        if self.mode == "backtest":
            dot_color = p["muted"]
            env_tip = "回测模式 · %s；不连接交易账户、不产生实盘委托" % self._backtest_source_info().get("display_name", "合成演示数据")
        elif self._poll_errors > 0:
            dot_color = p["warning"]
            env_tip = "连接中断，正在重连…（保留上次数据）\n%s" % self._last_poll_error
        elif not snap.get("engine_running", False) or env.get("error"):
            dot_color = p["warning"]
            env_tip = "实盘引擎未运行 / 适配器未连接：%s" % (env.get("error") or snap.get("last_error") or "引擎未启动")
        else:
            dot_color = p["up"]
            env_tip = "%s · 已连接%s" % (
                env.get("adapter_name") or env.get("adapter_id"),
                (" · 真实资金" if env.get("is_real_money") else " · 模拟盘"),
            )
        self.env_dot.set_color(dot_color)
        self.env_pill.setToolTip(env_tip + "\n数据更新：%s" % (fmt_time(time.time() * 1000)))

        # 模式
        self.mode_seg.set_value(self.mode)
        for btn in self.mode_seg.buttons.values():
            btn.setEnabled(not self._mode_busy)
        for key in ("live", "backtest"):
            b = self.mode_seg.buttons.get(key)
            if b is not None:
                b.setToolTip(
                    "实盘模式：连接交易适配器（PAPER 模拟盘 / OKX）；可武装并下单"
                    if key == "live"
                    else "回测模式：%s + 回测，不产生实盘委托" % self._backtest_source_info().get("display_name", "合成演示数据")
                )

        # 自动交易
        self.auto_switch.blockSignals(True)
        self.auto_switch.setChecked(auto)
        can_auto = self.mode == "live" and armed and not self._auto_busy and not self._mode_busy and not self._arm_busy
        self.auto_switch.setEnabled(can_auto)
        self.auto_switch.blockSignals(False)
        if self.mode != "live":
            auto_tip = "回测模式下自动交易不可用"
        elif not armed:
            auto_tip = "请先开启实盘总开关（武装），再开启自动交易"
        elif auto:
            auto_tip = "自动交易运行中；点击关闭（需确认）"
        else:
            auto_tip = "自动交易关闭；点击开启（仅实盘且已武装可用，开启前需确认）"
        self.auto_switch.setToolTip(auto_tip)
        self.auto_label.setToolTip(auto_tip)
        self.auto_label.setProperty("role", "secondary" if self.auto_switch.isEnabled() or auto else "muted")
        repolish(self.auto_label)

        # 实盘总开关
        self.arm_btn.blockSignals(True)
        self.arm_btn.setChecked(armed)
        self.arm_btn.setText("实盘总开关 · 已武装" if armed else "实盘总开关 · 未武装")
        self.arm_btn.setEnabled(self.mode == "live" and not self._mode_busy and not self._arm_busy and not self._auto_busy)
        self.arm_btn.blockSignals(False)
        if self.mode != "live":
            arm_tip = "回测模式下实盘总开关不可用；请先切换到实盘模式"
        elif armed:
            arm_tip = "实盘总开关已武装（允许开仓）；点击关闭（自动交易同时关闭，已有持仓不受影响）"
        else:
            arm_tip = "实盘总开关未武装；点击输入确认短语后开启（PAPER 模拟盘不涉及真实资金）"
            if env.get("is_real_money"):
                arm_tip = "真实资金环境：点击输入确认短语并满足环境变量闸门后开启"
        self.arm_btn.setToolTip(arm_tip)

        # 工具栏来源 / 标的
        self._sync_toolbar_source()
        self._sync_toolbar_symbol()
        self._sync_layout_actions()

    def _sync_toolbar_symbol(self) -> None:
        if not hasattr(self, "tb_symbol"):
            return
        meta = self._symbol_map.get(self.symbol) or {}
        disp = display_symbol(self.symbol, meta) or "—"
        self.tb_symbol.setText(shorten(disp, 16))
        self.tb_symbol.setToolTip(
            "%s · %s · %s\n%s" % (disp, meta.get("name") or "", inst_type_label(meta) if self.symbol else "—", market_status_note(meta) if self.symbol else "")
        )
        tradable = is_tradable_meta(meta) if self.symbol else True
        set_badge(self.tb_type, inst_type_label(meta) if self.symbol else "—", inst_type_role(meta) if self.symbol else "badge")
        self.tb_type.setToolTip(meta.get("trade_note") or (market_status_note(meta) if self.symbol else ""))
        self.tb_only.setVisible((not tradable) and bool(self.symbol))
        try:
            self.chart_toolbar.set_only_mode((not tradable) and bool(self.symbol))
        except Exception:
            pass
        self._sync_chart_popout_header()

    def _backtest_source_info(self) -> Dict[str, Any]:
        """回测数据源（缓存 1.5s）：默认 OKX 实盘同步；失败回退合成演示，仅用于界面文案。"""
        now = time.time()
        cached = getattr(self, "_bt_src_cache", None)
        if isinstance(cached, tuple) and len(cached) == 2 and now - cached[0] < 1.5:
            return cached[1]
        info: Dict[str, Any] = {
            "source": "synthetic",
            "display_name": "合成演示数据",
            "is_demo": True,
            "live_sync": False,
        }
        try:
            st = self.bridge.get_backtest_source()
            if isinstance(st, dict) and st.get("ok"):
                src = str(st.get("source") or "synthetic")
                info = {
                    "source": src,
                    "display_name": str(st.get("display_name") or ("OKX 实盘行情（同步实盘）" if src == "okx" else src)),
                    "is_demo": bool(st.get("is_demo")) or src == "synthetic",
                    "live_sync": bool(st.get("live_sync")) or src == "okx",
                }
        except Exception:
            pass
        self._bt_src_cache = (now, info)
        return info

    def _sync_toolbar_source(self) -> None:
        if not hasattr(self, "tb_source"):
            return
        env = self._env()
        if self.mode == "backtest":
            set_badge(self.tb_source, "回测", "badge")
            self.tb_source.setToolTip("图表来源：回测 · %s" % self._backtest_source_info().get("display_name", "合成演示数据"))
        elif str(env.get("adapter_id")) == "okx":
            set_badge(self.tb_source, "OKX", "badge-red" if env.get("is_real_money") else "badge-blue")
            self.tb_source.setToolTip("图表来源：OKX 实时行情（%s）" % ("真实资金" if env.get("is_real_money") else "模拟盘"))
        else:
            set_badge(self.tb_source, "PAPER", "badge-blue")
            self.tb_source.setToolTip("图表来源：PAPER 模拟撮合（合成行情）")

    def _sync_footer(self) -> None:
        if not hasattr(self, "foot_conn"):
            return
        p = palette(self.ui)
        env = self._env()
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
        boot = self._boot or {}
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        risk = snap.get("risk") if isinstance(snap.get("risk"), dict) else {}
        engine_running = bool(snap.get("engine_running", False))
        engine_err = env.get("error") or snap.get("last_error")

        if self._poll_errors > 0:
            self.foot_dot.set_color(p["warning"])
            self.foot_conn.setText("重连中…")
            self.foot_conn.setProperty("role", "warn")
        elif self.mode == "backtest":
            self.foot_dot.set_color(p["muted"])
            bsrc = self._backtest_source_info()
            self.foot_conn.setText("回测研究 · %s" % ("OKX 实盘同步" if (bsrc.get("live_sync") or bsrc.get("source") == "okx") else "离线合成"))
            self.foot_conn.setProperty("role", "secondary")
        elif engine_running and not engine_err:
            self.foot_dot.set_color(p["up"])
            self.foot_conn.setText("%s · 已连接" % env.get("label"))
            self.foot_conn.setProperty("role", "secondary")
        else:
            self.foot_dot.set_color(p["warning"])
            self.foot_conn.setText("%s · 引擎未运行" % env.get("label"))
            self.foot_conn.setProperty("role", "warn")
        repolish(self.foot_conn)

        # 数据源（回测模式显示回测数据源：默认 OKX 实盘行情 → 与回测/图表同源）
        if self.mode == "backtest":
            bsrc = self._backtest_source_info()
            ds_id = str(bsrc.get("source") or "synthetic")
            ds_name = str(bsrc.get("display_name") or ("合成演示数据" if ds_id == "synthetic" else ds_id))
            ds_is_demo = bool(bsrc.get("is_demo")) or ds_id == "synthetic"
        else:
            ds = boot.get("data_source") if isinstance(boot.get("data_source"), dict) else {}
            ds_id = str(ds.get("active") or "synthetic")
            ds_rows = boot.get("data_sources") if isinstance(boot.get("data_sources"), list) else []
            ds_name = ""
            for row in ds_rows:
                if isinstance(row, dict) and str(row.get("source_id") or row.get("id")) == ds_id:
                    ds_name = str(row.get("display_name") or ds_id)
                    break
            ds_name = ds_name or ("Synthetic 合成研究行情" if ds_id == "synthetic" else ds_id)
            ds_is_demo = bool(ds.get("is_demo", ds_id == "synthetic"))
        self.foot_source.setText("数据源 %s%s" % (ds_name, " · 合成" if ds_is_demo else ""))
        self.foot_source.setToolTip("行情数据源：%s（%s）" % (ds_name, ds_id))

        scheme_name = str(snap.get("active_scheme_name") or (self._scheme or {}).get("name") or "—")
        self.foot_scheme.setText("当前方案 %s" % scheme_name)
        self.foot_mode.setText("实盘模式" if self.mode == "live" else "回测模式")
        halted = bool(risk.get("halted"))
        risk_locked = bool(risk.get("locked") or (boot.get("risk") or {}).get("locked"))
        self.foot_risk.setText("风控熔断" if halted else ("风控已锁定" if risk_locked else "风控正常"))
        self.foot_risk.setProperty("role", "down" if halted else "muted")
        repolish(self.foot_risk)
        self.foot_risk.setToolTip(
            "风控状态：%s%s\n回撤 %s%% / 上限 %s%% · 连续亏损 %s 笔"
            % (
                "熔断" if halted else ("已锁定（参数不可调整）" if risk_locked else "正常"),
                "",
                fmt_num(risk.get("drawdown_pct"), 2),
                fmt_num((boot.get("risk") or {}).get("max_drawdown_pct"), 1),
                fmt_num(risk.get("consecutive_losses"), 0),
            )
        )
        if self._poll_errors > 0:
            self.foot_updated.setText("重连中")
            self.foot_updated.setToolTip(self._last_poll_error)
        else:
            self.foot_updated.setText("更新 %s" % time.strftime("%H:%M:%S"))
            self.foot_updated.setToolTip("上次成功读取快照的本机时间")
        self._sync_latency_badge()

    # ------------------------------------------------------------------ API 延迟角标
    def _latency_state(self) -> Tuple[str, str, str]:
        """返回 (文案, tone key, tooltip)。数据全部来自 snapshot，不伪造固定值。"""
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
        if self.mode == "backtest":
            return "回测 · 离线", "muted", "回测模式：不请求交易所 API（回测离线，无实时延迟）"
        env = self._env()
        adapter = str(env.get("adapter_id") or "paper").lower()
        src = str(snap.get("api_latency_source") or "").strip()
        ms = to_float(snap.get("api_latency_ms"))
        at = snap.get("api_latency_at_ms")
        ok = snap.get("api_latency_ok")
        at_txt = fmt_time(at) if at else "—"
        if src == "Paper 本地" or (not src and adapter == "paper" and ms is not None):
            if ms is None:
                return "本地模拟 · —", "up" if snap.get("engine_running", False) else "muted", "Paper 本地模拟撮合：不经过真实交易所网络；来源：Paper 本地"
            tone = "down" if ok is False else "up"
            return ("本地模拟 · %.0f ms" % ms), tone, "来源：Paper 本地 · 更新 %s · 本地模拟撮合延迟，不代表真实网络延迟" % at_txt
        if src == "OKX REST" or (not src and adapter == "okx" and ms is not None):
            if ms is None:
                return "API 延迟 —", "muted", "来源：OKX REST · 暂无有效延迟样本（更新 %s）" % at_txt
            if ok is False:
                tone = "down"
            elif ms <= 300:
                tone = "up"
            elif ms <= 800:
                tone = "warning"
            else:
                tone = "down"
            return ("API 延迟 %.0f ms" % ms), tone, "来源：OKX REST · 更新 %s · 阈值：≤300ms 绿 / ≤800ms 橙 / >800ms 红%s" % (at_txt, " · 最近一次探测失败" if ok is False else "")
        if src == "未连接":
            return "API 延迟 —", "muted", "交易所 API 未连接（来源：未连接）"
        if src == "回测离线":
            return "回测 · 离线", "muted", "回测离线：无实时 API 延迟"
        # 字段缺失（旧快照）容错
        if ms is not None and adapter == "okx":
            tone = "up" if ms <= 300 else ("warning" if ms <= 800 else "down")
            return ("API 延迟 %.0f ms" % ms), tone, "来源：OKX REST · 更新 %s" % at_txt
        return "API 延迟 —", "muted", "暂无 API 延迟数据（未连接或旧版快照）"

    def _sync_latency_badge(self) -> None:
        if not hasattr(self, "foot_latency"):
            return
        p = palette(self.ui)
        text, tone, tip = self._latency_state()
        sig = (text, tone, tip)
        if sig == self._latency_sig:
            return
        self._latency_sig = sig
        key = {"up": "up", "warning": "warning", "down": "down", "muted": "muted", "accent": "accent"}.get(tone, "muted")
        if key == "muted":
            fg = p["muted"]
            bg = p["panel_alt"]
            border = p["border_light"]
        else:
            fg = p[key]
            bg = _soft_mix(fg, 26)
            border = _soft_mix(fg, 110)
        self.foot_latency.setText(text)
        self.foot_latency.setToolTip(tip)
        self.foot_latency.setStyleSheet(
            "QLabel { color: %s; background: %s; border: 1px solid %s; border-radius: 3px; padding: 1px 6px;"
            " font-family: '%s'; font-size: 9px; font-weight: 700; }" % (fg, bg, border, p["font_mono"])
        )

    def _clock_tick(self) -> None:
        self.clock_label.setText(time.strftime("%H:%M:%S"))

    def _update_clock(self) -> None:
        try:
            self.clock_label.setText(time.strftime("%H:%M:%S"))
        except Exception:
            pass

    # =====================================================================
    # 工具栏交互
    # =====================================================================
    def _apply_toolbar_compact(self, compact: bool) -> None:
        self._toolbar_compact = bool(compact)
        if not hasattr(self, "reset_btn"):
            return
        self.tb_type.setVisible(not compact)
        self.reset_btn.setText("重置" if compact else "重置视图")
        self.vol_btn.setText("量" if compact else "成交量")
        self.chart_status.setVisible(not compact)
        if hasattr(self, "indicator_btn"):
            self.indicator_btn.setText("指标" if compact else "⚙ 指标")
        for b in (self.tb_only, self.popout_chart_btn, self.indicator_btn, getattr(self, "replay_btn", None)):
            if b is None:
                continue
            b.setVisible(True)
        if hasattr(self, "all_history_btn"):
            self.all_history_btn.setVisible(True)
            self.all_history_btn.setText("全部" if compact else "全部历史")
        try:
            self._tb_layout.setSpacing(3)
        except Exception:
            pass
        for b in (self.ma_btn, self.vol_btn, self.vol_overlay_btn, self.grid_btn):
            b.setToolTip(
                "深度图模式下不可用；切回 K 线后生效"
                if self.view == "depth"
                else {"ma": "均线叠加（MA 5 / 10 / 20）", "volume": "成交量副图", "volume_overlay": "成交量叠加主图（50% 不透明）", "grid": "浅灰虚线网格"}.get(
                    "ma" if b is self.ma_btn else ("volume" if b is self.vol_btn else ("volume_overlay" if b is self.vol_overlay_btn else "grid")), ""
                )
            )

    def _sync_overlay_buttons(self) -> None:
        if not hasattr(self, "ma_btn"):
            return
        cfg = self.ui.get("chart") if isinstance(self.ui.get("chart"), dict) else {}
        for btn, key in ((self.ma_btn, "show_ma"), (self.vol_btn, "show_volume"), (self.vol_overlay_btn, "volume_overlay"), (self.grid_btn, "show_grid")):
            btn.blockSignals(True)
            btn.setChecked(bool(cfg.get(key, True)))
            btn.blockSignals(False)
        self.tf_seg.set_value(self.timeframe)
        self._sync_indicator_button()
        self._sync_view_state()

    def _sync_view_state(self) -> None:
        if not hasattr(self, "view_seg"):
            return
        self.view_seg.set_value(self.view)
        is_depth = self.view == "depth"
        for b in (self.ma_btn, self.vol_btn, self.vol_overlay_btn, self.grid_btn):
            b.setEnabled((not is_depth) and not self._closing)
            if is_depth:
                b.setToolTip("深度图模式下不可用；切回 K 线后生效")
            else:
                b.setToolTip(
                    "均线叠加（MA 5 / 10 / 20）"
                    if b is self.ma_btn
                    else ("成交量副图" if b is self.vol_btn else ("成交量叠加主图（50% 不透明）" if b is self.vol_overlay_btn else "浅灰虚线网格"))
                )
        if is_depth:
            src = "回测合成" if self.mode == "backtest" else "实时"
            if not self.chart_status.text().startswith("深度"):
                self.chart_status.setText("深度图 · %s" % src)
                self.chart_status.setToolTip("深度图：OKX 真实盘口 / PAPER 模拟盘口 / 回测合成盘口，图内标注来源")
        else:
            if self.chart_status.text().startswith("深度"):
                self.chart_status.setText("K线 · %s" % self.timeframe)
            self.chart_status.setToolTip("图表数据更新状态")

    def _on_overlay_clicked(self, key: str, checked: bool) -> None:
        if key not in ("show_ma", "show_volume", "volume_overlay", "show_grid"):
            return
        if self.view == "depth":
            # 深度图模式下不允许改叠加；恢复按钮状态
            self._sync_overlay_buttons()
            return
        cfg = dict(self.ui.get("chart") or {})
        cfg[key] = bool(checked)
        self.ui["chart"] = cfg
        try:
            self.chart_grid.apply_ui_config(self.ui)
        except Exception as exc:
            self._toast("应用图表叠加失败：%s" % exc, "warning")
        self._queue_ui_save({"chart": {key: bool(checked)}})

    def _on_reset_view_clicked(self) -> None:
        try:
            self.chart_grid.reset_view()
        except Exception as exc:
            self._toast("重置视图失败：%s" % exc, "warning")

    # ------------------------------------------------------------------ 指标设置（v3）
    def _indicator_summary(self) -> str:
        cfg = self.ui.get("chart") if isinstance(self.ui.get("chart"), dict) else {}

        def nums(key: str, default: str) -> str:
            v = cfg.get(key)
            if isinstance(v, (list, tuple)) and v:
                return "/".join(str(x) for x in v[:8])
            return str(v) if v not in (None, "") else default

        parts: List[str] = []
        parts.append(("MA " + nums("ma_periods", "5/10/20")) if bool(cfg.get("show_ma", True)) else "MA 关闭")
        parts.append(("EMA " + nums("ema_periods", "12/26")) if bool(cfg.get("show_ema", False)) else "EMA 关闭")
        if bool(cfg.get("show_boll", False)):
            parts.append("BOLL %s×%s" % (cfg.get("boll_period", 20), cfg.get("boll_mult", 2.0)))
        else:
            parts.append("BOLL 关闭")
        sub = str(cfg.get("sub_indicator") or "macd").lower()
        if sub == "macd":
            parts.append("副图 MACD %s/%s/%s" % (cfg.get("macd_fast", 12), cfg.get("macd_slow", 26), cfg.get("macd_signal", 9)))
        elif sub == "rsi":
            parts.append("副图 RSI %s" % cfg.get("rsi_period", 14))
        elif sub == "kdj":
            parts.append("副图 KDJ %s/%s/%s" % (cfg.get("kdj_period", 9), cfg.get("kdj_k_period", 3), cfg.get("kdj_d_period", 3)))
        elif sub == "atr":
            parts.append("副图 ATR %s" % cfg.get("atr_period", 14))
        else:
            parts.append("副图 无")
        parts.append(
            {
                "locked": "价格范围 锁定初始区间",
                "all": "价格范围 全部数据固定",
                "visible": "价格范围 可见范围",
            }.get(str(cfg.get("price_range_mode") or "locked"), "价格范围 锁定初始区间")
        )
        custom = cfg.get("custom_indicators") if isinstance(cfg.get("custom_indicators"), list) else []
        if custom:
            en = sum(1 for c in custom if isinstance(c, dict) and bool(c.get("enabled", True)))
            parts.append("自定义指标 %d（%d 启用）" % (len(custom), en))
        return " · ".join(parts)

    def _sync_indicator_button(self) -> None:
        if not hasattr(self, "indicator_btn"):
            return
        summary = self._indicator_summary()
        self.indicator_btn.setToolTip(
            "指标设置：MA / EMA / BOLL / MACD / RSI / KDJ / ATR" + ("\n当前：" + summary if summary else "")
        )
        self.indicator_btn.setAccessibleName("指标设置")

    def _open_indicator_settings(self) -> None:
        if self._closing:
            return
        try:
            dlg = IndicatorSettingsDialog(self.bridge, self.ui, self.chart, self)
        except Exception as exc:
            self._show_error("无法打开指标设置", str(exc))
            return
        dlg.applied.connect(self._on_indicators_applied)
        dlg.exec()
        if self._closing:
            return
        self._sync_overlay_buttons()
        self._sync_indicator_button()
        self._sync_view_state()
        self._sync_chart_popout_header()

    def _open_ai_indicator_dialog(self) -> None:
        """直接打开 AI 自定义指标对话框（入口在指标设置内；此方法供联动/测试使用）。"""
        if self._closing:
            return
        try:
            from .ai_indicator_dialog import AICustomIndicatorDialog

            dlg = AICustomIndicatorDialog(self.bridge, self.ui, self.chart, self)
        except Exception as exc:
            self._show_error("无法打开 AI 自定义指标", str(exc))
            return
        dlg.changed.connect(self._on_indicators_applied)
        dlg.exec()
        if self._closing:
            return
        self._sync_overlay_buttons()
        self._sync_indicator_button()
        self._sync_view_state()
        self._sync_chart_popout_header()

    def _on_indicators_applied(self, new_ui: Any) -> None:
        if self._closing:
            return
        if isinstance(new_ui, dict) and new_ui:
            self.ui = dict(new_ui)
        try:
            self.chart_grid.apply_ui_config(self.ui)
        except Exception as exc:
            self._toast("应用指标设置失败：%s" % exc, "warning")
        self._sync_overlay_buttons()
        self._sync_indicator_button()
        self._sync_view_state()
        self._sync_chart_popout_header()

    def _on_symbol_selected(self, symbol: str) -> None:
        self._select_symbol(symbol)

    def _select_symbol(self, symbol: str, *, _from_grid: bool = False) -> None:
        if self._closing:
            return
        sym = str(symbol or "")
        meta = self._symbol_map.get(sym)
        if not isinstance(meta, dict):
            return
        if sym == self.symbol:
            self.watchlist.set_selected(sym)
            self._sync_chart_popout_header()
            return
        self.symbol = sym
        self.watchlist.set_selected(sym)
        self._sync_toolbar_symbol()
        self.chart_status.setText("等待数据")
        try:
            if not _from_grid:
                self.chart_grid.set_symbol(sym, meta)
        except Exception as exc:
            self._toast("切换标的失败：%s" % exc, "error")
            return
        try:
            self.order_panel.set_symbol(sym, meta)
        except Exception:
            pass
        try:
            self.dock.on_symbol_changed(sym, meta)
        except Exception:
            pass
        # 独立窗口同步：深度盘口 / 图表头部 / 浏览器
        try:
            page = self._popout_content.get("depth")
            if page is not None:
                page.set_symbol(sym, meta)
                win = self._popouts.get("depth")
                if win is not None and win.isVisible():
                    page.on_activated()
        except Exception:
            pass
        self._sync_chart_popout_header()
        self._sync_browser_state()
        self._sync_footer()

    def _on_timeframe_changed(self, tf: str) -> None:
        if tf not in TIMEFRAMES or tf == self.timeframe:
            return
        self.timeframe = tf
        self.tf_seg.set_value(tf)
        try:
            self.chart_grid.set_timeframe(tf)
        except Exception as exc:
            self._toast("切换周期失败：%s" % exc, "warning")
            return
        self.chart_status.setText("K线 · %s" % tf) if self.view == "kline" else None
        self._sync_chart_popout_header()

    def _on_view_changed(self, view: str) -> None:
        if view not in ("kline", "depth"):
            return
        if view == self.view:
            self._sync_view_state()
            return
        self.view = view
        try:
            self.chart_grid.set_depth_mode(view == "depth")
        except Exception as exc:
            self._toast("切换视图失败：%s" % exc, "warning")
        self._sync_view_state()

    def _toggle_depth(self) -> None:
        if self._closing:
            return
        new_view = "kline" if self.view == "depth" else "depth"
        self.view_seg.set_value(new_view)
        self._on_view_changed(new_view)

    # =====================================================================
    # 模式切换
    # =====================================================================
    def _sync_mode_buttons(self) -> None:
        if not hasattr(self, "mode_seg"):
            return
        self.mode_seg.set_value(self.mode)
        for btn in self.mode_seg.buttons.values():
            btn.setEnabled(not self._mode_busy)

    def _request_mode(self, target: str) -> None:
        if self._closing or self._mode_busy:
            self._sync_mode_buttons()
            return
        if target not in ("live", "backtest"):
            self._sync_mode_buttons()
            return
        if target == self.mode:
            self._sync_mode_buttons()
            return
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        armed = bool(live.get("armed", False))
        auto = bool(live.get("auto_trading", False))
        if target == "backtest" and (armed or auto):
            extra = "且自动交易开启" if auto else ""
            bt_display = self._backtest_source_info().get("display_name", "合成演示数据")
            msg = (
                "确认切换到回测模式？\n\n当前实盘总开关已武装%s。切换后：\n"
                "· 实盘总开关解除武装（未武装）\n"
                "· 自动交易立即停止\n"
                "· 已有持仓不受影响（不会自动平仓）\n"
                "· 回测模式不产生实盘委托，行情为 %s"
            ) % (extra, bt_display)
            if not confirm(self, "切换到回测模式", msg, ok_text="确认切换", cancel_text="取消", danger=True, ui=self.ui):
                self._sync_mode_buttons()
                return
        if target == "live":
            # 切回实盘：后端总是以 master/auto = off 启动新引擎；无需额外确认
            pass
        self._mode_busy = True
        self._sync_mode_buttons()
        self._sync_topbar()
        run_async(
            lambda: self.bridge.set_mode(target),
            on_ok=lambda res: self._on_mode_ok(target, res),
            on_error=lambda msg, info: self._on_mode_err(target, msg, info),
            owner=self,
        )

    def _on_mode_ok(self, target: str, result: Any) -> None:
        self._mode_busy = False
        if self._closing:
            return
        new_mode = target
        if isinstance(result, dict) and result.get("mode") in ("live", "backtest"):
            new_mode = str(result.get("mode"))
        if new_mode != self.mode:
            self.mode = new_mode
            try:
                self.chart_grid.set_mode(new_mode)
            except Exception:
                pass
            self._poll_timer.setInterval(self._poll_interval())
            try:
                self.dock.on_mode_changed(new_mode)
            except Exception:
                pass
            self._apply_markers()
        self._refresh_snapshot(force=True)
        self._reload_scheme_async()
        if new_mode == "backtest":
            try:
                self.dock.refresh_backtest()
            except Exception:
                pass
        self._sync_mode_buttons()
        self._sync_topbar()
        self._sync_view_state()
        try:
            self._sync_popouts_snapshot(self.snapshot or {})
        except Exception:
            pass
        self._sync_chart_popout_header()
        self._sync_footer()
        if new_mode == "backtest":
            self._toast("已切换到回测模式 · 实盘引擎已停止，总开关与自动交易已复位；已有持仓不受影响。", "info")
        else:
            self._toast("已切换到实盘模式 · 实盘总开关为关闭（未武装），请先确认后武装再开仓。", "info")

    def _on_mode_err(self, target: str, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._mode_busy = False
        if self._closing:
            return
        self._refresh_snapshot(force=True)
        self._sync_mode_buttons()
        self._sync_topbar()
        self._sync_footer()
        cur = "回测模式" if self.mode == "backtest" else "实盘模式"
        detail = str(message or "切换模式失败")
        if target == "live" and self.mode == "backtest":
            detail += "\n\n已保持回测模式；请检查适配器凭证 / 网络后重试。"
        show_error(self, "切换模式失败", detail + "\n\n当前模式：%s" % cur, ui=self.ui)

    # =====================================================================
    # 实盘总开关 / 自动交易
    # =====================================================================
    def _on_arm_clicked(self, *_args: Any) -> None:
        if self._closing:
            return
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        actual = bool(live.get("armed", False)) and self.mode == "live"
        # 先还原按钮视觉状态，后续完全由 snapshot 决定
        self.arm_btn.blockSignals(True)
        self.arm_btn.setChecked(actual)
        self.arm_btn.blockSignals(False)
        if self._mode_busy or self._arm_busy or self._auto_busy:
            self._sync_topbar()
            return
        if self.mode != "live":
            self._sync_topbar()
            self._toast("回测模式下实盘总开关不可用；请先切换到实盘模式。", "warning")
            return
        if not actual:
            self._open_arm_dialog()
        else:
            self._disarm_with_confirm()

    def _open_arm_dialog(self) -> None:
        try:
            dlg = ArmDialog(self.bridge, self.ui, self._boot, self.snapshot or {}, self)
        except Exception as exc:
            self._show_error("无法打开实盘确认框", str(exc))
            self._sync_topbar()
            return
        self._arm_busy = True
        self._sync_topbar()
        try:
            dlg.exec()
        finally:
            self._arm_busy = False
        self._refresh_snapshot(force=True)
        self._sync_topbar()
        self._sync_footer()
        payload = getattr(dlg, "result_payload", None)
        if payload is not None:
            env = self._env()
            if env.get("is_real_money"):
                self._toast("实盘总开关已开启（已武装）· 当前为真实资金环境，开仓将使用真实资金。", "warning")
            else:
                self._toast("实盘总开关已开启（已武装）· 模拟盘不涉及真实资金；自动交易仍关闭。", "success")
        else:
            self._sync_overlay_buttons()

    def _disarm_with_confirm(self) -> None:
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        auto = bool(live.get("auto_trading", False))
        msg = "确认关闭实盘总开关？\n\n关闭后将同时停止自动交易%s；已有持仓不会被自动平仓。\n关闭后开仓按钮将禁用，平仓仍可用（仍需确认）。" % ("（当前自动交易开启）" if auto else "")
        if not confirm(self, "关闭实盘总开关", msg, ok_text="关闭总开关", cancel_text="取消", danger=True, ui=self.ui):
            self._sync_topbar()
            return
        self._arm_busy = True
        self._sync_topbar()
        run_async(lambda: self.bridge.live_master(False), on_ok=self._on_disarm_ok, on_error=self._on_disarm_err, owner=self)

    def _on_disarm_ok(self, result: Any) -> None:
        self._arm_busy = False
        if self._closing:
            return
        self._refresh_snapshot(force=True)
        self._sync_topbar()
        self._sync_footer()
        live = self.snapshot.get("live") if isinstance(self.snapshot, dict) and isinstance(self.snapshot.get("live"), dict) else {}
        if not live.get("armed", False):
            self._toast("实盘总开关已关闭；自动交易已同步停止。", "info")
        else:
            self._toast("后端仍返回已武装状态，已按最新快照同步界面。", "warning")

    def _on_disarm_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._arm_busy = False
        if self._closing:
            return
        self._refresh_snapshot(force=True)
        self._sync_topbar()
        self._sync_footer()
        show_error(self, "关闭实盘总开关失败", "%s\n\n界面已按最新快照恢复状态。" % (message or "请稍后重试"), ui=self.ui)

    def _on_auto_toggled(self, checked: bool) -> None:
        if self._closing:
            return
        snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
        live = snap.get("live") if isinstance(snap.get("live"), dict) else {}
        actual = bool(live.get("auto_trading", False)) and self.mode == "live"
        armed = bool(live.get("armed", False)) and self.mode == "live"
        if bool(checked) == actual:
            self._sync_topbar()
            return
        if checked:
            if self.mode != "live" or not armed:
                self._sync_topbar()
                self._toast("请先开启实盘总开关（武装）后再开启自动交易。", "warning")
                return
            self._open_auto_dialog()
        else:
            self._disable_auto_with_confirm()

    def _open_auto_dialog(self) -> None:
        try:
            dlg = AutoTradeDialog(self.bridge, self.ui, self._boot, self.snapshot or {}, self)
        except Exception as exc:
            self._show_error("无法打开自动交易确认框", str(exc))
            self._sync_topbar()
            return
        self._auto_busy = True
        self._sync_topbar()
        try:
            dlg.exec()
        finally:
            self._auto_busy = False
        self._refresh_snapshot(force=True)
        self._sync_topbar()
        self._sync_footer()
        if getattr(dlg, "result_payload", None) is not None:
            env = self._env()
            if env.get("is_real_money"):
                self._toast("自动交易已开启 · 真实资金环境将按策略信号自动下单，请密切监控。", "warning")
            else:
                self._toast("自动交易已开启 · 将按当前方案信号自动下单（模拟盘）。", "warning")

    def _disable_auto_with_confirm(self) -> None:
        if not confirm(
            self,
            "关闭自动交易",
            "确认关闭自动交易？\n\n关闭后策略信号不再自动下单；已有持仓不受影响，实盘总开关保持当前状态。\n开启自动交易前仍需再次确认。",
            ok_text="关闭自动交易",
            cancel_text="取消",
            ui=self.ui,
        ):
            self._sync_topbar()
            return
        self._auto_busy = True
        self._sync_topbar()
        run_async(lambda: self.bridge.live_auto(False), on_ok=self._on_auto_off_ok, on_error=self._on_auto_off_err, owner=self)

    def _on_auto_off_ok(self, result: Any) -> None:
        self._auto_busy = False
        if self._closing:
            return
        self._refresh_snapshot(force=True)
        self._sync_topbar()
        self._sync_footer()
        live = self.snapshot.get("live") if isinstance(self.snapshot, dict) and isinstance(self.snapshot.get("live"), dict) else {}
        if not live.get("auto_trading", False):
            self._toast("自动交易已关闭；实盘总开关状态保持不变。", "info")
        else:
            self._toast("后端仍返回自动交易开启状态，已按最新快照同步界面。", "warning")

    def _on_auto_off_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._auto_busy = False
        if self._closing:
            return
        self._refresh_snapshot(force=True)
        self._sync_topbar()
        self._sync_footer()
        show_error(self, "关闭自动交易失败", "%s\n\n界面已按最新快照恢复状态。" % (message or "请稍后重试"), ui=self.ui)

    # =====================================================================
    # 图表事件
    # =====================================================================
    def _on_chart_data_updated(self, info: Any) -> None:
        if not isinstance(info, dict):
            return
        kind = str(info.get("kind") or "kline")
        now = fmt_time(time.time() * 1000)
        if kind == "depth":
            src = "回测合成" if info.get("mode") == "backtest" else ("OKX 实时" if info.get("simulated") is False else "模拟重建")
            self.chart_status.setText("深度图 · %s" % src)
            self.chart_status.setToolTip(
                "深度图来源：%s%s\n档位：%s · 周期：%s · 更新 %s"
                % (
                    info.get("source_label") or ("回测合成盘口" if info.get("mode") == "backtest" else "盘口"),
                    " · 模拟" if info.get("simulated") else "",
                    info.get("count"),
                    info.get("timeframe") or self.timeframe,
                    now,
                )
            )
        else:
            status = str(info.get("status") or "")
            if info.get("offline") or info.get("stale") or status in ("离线缓存", "数据延迟"):
                self.chart_status.setText("K线 · %s" % (status or "数据延迟"))
            else:
                self.chart_status.setText("K线更新")
            self.chart_status.setToolTip(
                "K 线：%s · %s · %s 根%s%s\n更新 %s"
                % (
                    info.get("symbol") or display_symbol(self.symbol, self._symbol_map.get(self.symbol)),
                    info.get("timeframe") or self.timeframe,
                    info.get("count"),
                    " · 模拟数据" if info.get("simulated") else "",
                    (" · " + status) if status and status not in ("实时", "Paper 模拟", "回测") else "",
                    now,
                )
            )

    def _on_chart_error(self, message: str) -> None:
        self._last_chart_error = str(message or "图表刷新失败")
        self.chart_status.setText("图表刷新失败")
        self.chart_status.setToolTip(self._last_chart_error)
        now = time.time()
        if now - self._chart_err_toast_at > 15.0:
            self._chart_err_toast_at = now
            self._toast("图表刷新失败：%s" % shorten(self._last_chart_error, 100), "warning")

    def _on_crosshair_changed(self, info: Any) -> None:
        # 可选：十字光标信息可扩展至状态栏；当前保持 slim 状态栏简洁。
        return None

    def _on_grid_symbol_changed(self, symbol: str, meta: Any) -> None:
        if self._closing:
            return
        sym = str(symbol or "")
        if not sym or sym == self.symbol:
            return
        if sym not in self._symbol_map:
            if not isinstance(meta, dict) or not meta:
                return
            self._symbol_map[sym] = dict(meta)
            self._symbols.append(dict(meta))
            self.chart_grid.set_symbols(self._symbols)
        self._select_symbol(sym, _from_grid=True)

    def _on_grid_ui_config_changed(self, new_ui: Any) -> None:
        if self._closing or not isinstance(new_ui, dict):
            return
        self.ui = dict(new_ui)
        self._sync_overlay_buttons()
        self._sync_indicator_button()
        self._sync_view_state()
        self._sync_chart_popout_header()

    def _apply_markers(self) -> None:
        try:
            if self.mode == "backtest" and isinstance(self.latest_result, dict):
                self.chart_grid.set_markers(self.latest_result.get("markers") or [], self.latest_result.get("timeframe"))
            else:
                self.chart_grid.set_markers([], None)
        except Exception:
            pass

    def _initial_chart_load(self) -> None:
        try:
            self.chart_grid.initialize(self.symbol, self.timeframe, self.mode, self._symbol_map.get(self.symbol))
        except Exception:
            pass
        self._apply_markers()
        self._sync_view_state()

    # =====================================================================
    # 方案 / 回测 / 策略工坊
    # =====================================================================
    def _reload_scheme_async(self, scheme_id: Optional[str] = None) -> None:
        sid = str(scheme_id or self.current_scheme_id or "").strip()
        if not sid:
            try:
                self.dock.set_scheme(None)
            except Exception:
                pass
            return
        self._scheme_token += 1
        token = self._scheme_token

        def task() -> Dict[str, Any]:
            return {"scheme": self.bridge.scheme(sid), "latest": self.bridge.latest_result(sid)}

        def _ok(result: Any) -> None:
            if token != self._scheme_token or self._closing:
                return
            if not isinstance(result, dict):
                return
            scheme = result.get("scheme")
            if isinstance(scheme, dict) and scheme.get("id"):
                self._scheme = scheme
                self.current_scheme_id = str(scheme.get("id") or sid)
                try:
                    self.dock.set_scheme(scheme)
                except Exception:
                    pass
                self._sync_popouts_scheme()
            latest = result.get("latest")
            self.latest_result = latest if isinstance(latest, dict) else None
            try:
                self.order_panel.set_latest_result(self.latest_result)
            except Exception:
                pass
            if self.mode == "backtest":
                self._apply_markers()
            self._sync_footer()
            self._refresh_popout_backtest()

        def _err(message: str, info: Optional[Dict[str, Any]] = None) -> None:
            if token != self._scheme_token or self._closing:
                return
            # 保留 bootstrap 的旧值，不刷屏

        run_async(task, on_ok=_ok, on_error=_err, owner=self)

    def _open_studio(self) -> None:
        if self._closing:
            return
        try:
            from .studio import FactorStudioDialog
        except Exception as exc:
            self._show_error("策略工坊不可用", "无法加载策略工坊：%s" % exc)
            return
        try:
            dlg = FactorStudioDialog(self.bridge, scheme_id=self.current_scheme_id, parent=self)
        except Exception as exc:
            self._show_error("无法打开策略工坊", str(exc))
            return
        try:
            dlg.saved.connect(self._on_studio_saved)
        except Exception:
            pass
        try:
            dlg.activated.connect(self._on_studio_activated)
        except Exception:
            pass
        try:
            dlg.backtested.connect(self._on_studio_backtested)
        except Exception:
            pass
        try:
            dlg.exec()
        finally:
            if not self._closing:
                try:
                    self._refresh_snapshot(force=True)
                except Exception:
                    pass
                try:
                    self._reload_scheme_async()
                except Exception:
                    pass
                try:
                    self.dock.refresh_backtest()
                except Exception:
                    pass
                self._refresh_popout_backtest()
                try:
                    self.watchlist.refresh_sparklines()
                except Exception:
                    pass

    def _on_studio_saved(self, scheme_id: str) -> None:
        if self._closing:
            return
        sid = str(scheme_id or "")
        if not sid:
            return
        if not self.current_scheme_id or sid == self.current_scheme_id:
            self._reload_scheme_async(sid)
            try:
                self.dock.refresh_backtest()
            except Exception:
                pass
            self._refresh_popout_backtest()
            self._toast("方案已保存：%s" % (self._scheme or {}).get("name", sid), "success")

    def _on_studio_activated(self, scheme_id: str) -> None:
        if self._closing:
            return
        sid = str(scheme_id or "")
        if not sid:
            return
        self.current_scheme_id = sid
        self._refresh_snapshot(force=True)
        self._reload_scheme_async(sid)
        try:
            self.dock.refresh_backtest()
        except Exception:
            pass
        self._refresh_popout_backtest()
        name = str((self._scheme or {}).get("name") or (self.snapshot or {}).get("active_scheme_name") or sid)
        self._toast("当前方案已切换：%s" % name, "info")

    def _on_studio_backtested(self, result: Any, scheme_id: str) -> None:
        if self._closing:
            return
        sid = str(scheme_id or "")
        if sid:
            self.current_scheme_id = sid
        if isinstance(result, dict):
            self.latest_result = result
            try:
                self.order_panel.set_latest_result(result)
            except Exception:
                pass
        # 工坊「保存并回测」可能已把控制器切到回测模式：立即同步模式与图表
        self._refresh_snapshot(force=True)
        self._apply_markers()
        self._reload_scheme_async(sid)
        try:
            self.dock.refresh_backtest()
        except Exception:
            pass
        self._refresh_popout_backtest()
        self._toast("回测完成 · 已更新「回测报告」与图表标记。", "success")

    def _on_run_backtest(self) -> None:
        if self._closing:
            return
        self._ensure_dock_open()
        sid = self.current_scheme_id
        self.dock.run_backtest(sid)

    def _show_backtest_tab(self) -> None:
        if self._closing:
            return
        self._ensure_dock_open()
        self.dock.select_tab("backtest")

    def _on_backtest_started(self, scheme_id: str = "") -> None:
        self._bt_running = True
        if not self._closing:
            self._toast("回测运行中… 完成后会自动更新「回测报告」与图表标记。", "info")

    def _on_backtest_finished(self, ok: bool = True, scheme_id: str = "") -> None:
        self._bt_running = False
        if not self._closing and not ok:
            self._toast("回测失败：请查看「回测报告」错误提示或运行日志。", "error")

    def _on_backtest_result(self, result: Any) -> None:
        if self._closing or not isinstance(result, dict):
            return
        self.latest_result = result
        try:
            self.order_panel.set_latest_result(result)
        except Exception:
            pass
        if self.mode == "backtest":
            self._apply_markers()
        m = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
        if m:
            ann_ret = m.get("annualized_return_pct")
            ann_toast = (" · 年化 %s" % fmt_pct(ann_ret, 2)) if ann_ret is not None else ""
            self._toast(
                "回测完成 · 总收益 %s%s · 最大回撤 %s · %s 笔"
                % (fmt_pct(m.get("total_return_pct"), 2), ann_toast, fmt_pct(m.get("max_drawdown_pct"), 2, sign=False), fmt_num(m.get("total_trades"), 0)),
                "success",
            )
        else:
            self._toast("回测完成 · 结果已更新到「回测报告」。", "success")
        # 独立回测窗与主 dock 回测页同源：任一处跑完，另一处刷新到最新结果
        try:
            if self._popout_bt is not None:
                self._popout_bt.refresh()
        except Exception:
            pass
        try:
            self.dock.refresh_backtest()
        except Exception:
            pass

    def _on_dock_tab_changed(self, key: str) -> None:
        # 默认 tab 由 ui.layout.default_dock_tab 决定；运行期切换不改写默认值。
        if self._closing:
            return
        try:
            if self._auto_dock_for_tab():
                self._apply_layout_sizes()
        except Exception:
            pass

    # =====================================================================
    # 全部标的浏览器（v2）
    # =====================================================================
    def _catalog_summary_data(self) -> Dict[str, Any]:
        if isinstance(self._catalog_summary, dict) and self._catalog_summary:
            return dict(self._catalog_summary)
        c = self._boot.get("catalog") if isinstance(self._boot, dict) else None
        if isinstance(c, dict):
            if isinstance(c.get("summary"), dict):
                c = c["summary"]
            return dict(c)
        return {}

    def _open_symbol_browser(self) -> None:
        if self._closing:
            return
        try:
            snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
            if self._browser is None:
                self._browser = SymbolBrowserDialog(
                    self.bridge,
                    self.ui,
                    favorites=copy.deepcopy(self.watchlist.favorites_data()),
                    symbols=list(self._symbols),
                    snapshot=snap,
                    summary=self._catalog_summary_data(),
                    parent=self,
                )
                self._browser.activated.connect(self._on_browser_activated)
                self._browser.favoritesChanged.connect(self._on_browser_favorites_changed)
                self._browser.catalogLoaded.connect(self._on_catalog_loaded)
                self._browser.errorOccurred.connect(self._on_browser_error)
            else:
                self._browser.sync_state(
                    favorites=copy.deepcopy(self.watchlist.favorites_data()),
                    symbols=list(self._symbols),
                    snapshot=snap,
                    summary=self._catalog_summary_data(),
                )
            self._browser.open_browser()
        except Exception as exc:
            self._show_error("无法打开全部标的", str(exc))

    def _on_catalog_loaded(self, summary: Any) -> None:
        if isinstance(summary, dict) and summary:
            self._catalog_summary = dict(summary)
            try:
                self._boot["catalog"] = dict(summary)
            except Exception:
                pass
            try:
                self.watchlist.set_catalog_summary(summary)
            except Exception:
                pass

    def _on_browser_error(self, message: str) -> None:
        self._toast(str(message or "标的浏览器操作失败"), "error")

    def _on_browser_favorites_changed(self, data: Any) -> None:
        if isinstance(data, dict):
            self._favorites = data
            try:
                self.watchlist.set_favorites(data)
            except Exception:
                pass
            self._sync_browser_state()

    def _on_browser_activated(self, symbol: str, meta: Any, select_main: bool) -> None:
        if self._closing:
            return
        sym = str(symbol or "")
        if not sym:
            return
        meta_d = dict(meta) if isinstance(meta, dict) else {}
        boot: Optional[Dict[str, Any]] = None
        try:
            raw = self.bridge.bootstrap()
            if isinstance(raw, dict):
                boot = raw
        except Exception:
            boot = None
        if boot is not None:
            self._apply_bootstrap_to_widgets(boot, initial=False)
        # bootstrap 尚未合并新激活标的时，用 activate_symbol 返回的 meta 兜底合并
        if sym not in self._symbol_map and meta_d:
            self._symbols.append(meta_d)
            self._symbol_map[sym] = meta_d
            fav: Dict[str, Any] = copy.deepcopy(self._favorites or self.watchlist.favorites_data())
            try:
                live_fav = self.watchlist.favorites_data()
                if isinstance(live_fav, dict) and live_fav:
                    fav = live_fav
            except Exception:
                pass
            boot2 = dict(self._boot or {})
            boot2["symbols"] = list(self._symbols)
            boot2["favorites"] = fav
            self._apply_bootstrap_to_widgets(boot2, initial=False)
        try:
            self._refresh_snapshot(force=True)
        except Exception:
            pass
        if select_main and sym in self._symbol_map:
            self._select_symbol(sym)
        self._sync_browser_state()
        self._sync_popouts_snapshot(self.snapshot or {})
        self._sync_toolbar_symbol()
        self._sync_footer()
        if select_main:
            try:
                self.raise_()
                self.activateWindow()
            except Exception:
                pass

    def _sync_browser_state(self) -> None:
        if self._browser is None:
            return
        try:
            snap = self.snapshot if isinstance(getattr(self, "snapshot", None), dict) else {}
            self._browser.sync_state(
                favorites=copy.deepcopy(self.watchlist.favorites_data()),
                symbols=list(self._symbols),
                snapshot=snap,
                summary=self._catalog_summary_data(),
            )
        except Exception:
            pass

    # ------------------------------------------------------------------ 交易所 / AI 设置联动
    def _on_exchange_saved(self, result: Any) -> None:
        if self._closing or not isinstance(result, dict):
            return
        snap = result.get("snapshot")
        if isinstance(snap, dict):
            inner = snap.get("snapshot") if isinstance(snap.get("snapshot"), dict) else snap
            if isinstance(inner, dict) and "mode" in inner:
                try:
                    self._apply_snapshot(inner)
                except Exception:
                    pass
        try:
            self._refresh_snapshot(force=True)
        except Exception:
            pass
        # 轻量重读 bootstrap 中 adapter/live/catalog 等元信息（不重排布局）
        try:
            run_async(self.bridge.bootstrap, on_ok=self._on_exchange_bootstrap, on_error=lambda *a: None, owner=self)
        except Exception:
            pass
        applied = bool(result.get("applied"))
        eng_err = result.get("engine_error")
        if eng_err:
            self._toast("交易所设置已保存，但实盘引擎启动失败：%s" % shorten(str(eng_err), 100), "warning")
        elif applied:
            self._toast("交易所设置已保存并应用：实盘引擎已重启，实盘总开关已解除武装（未武装）。", "success")
        elif self.mode == "backtest":
            self._toast("交易所设置已保存；当前为回测模式，切回实盘模式后生效。", "info")
        else:
            self._toast("交易所设置已保存。", "success")
        self._sync_topbar()
        self._sync_footer()

    def _on_exchange_bootstrap(self, boot: Any) -> None:
        if self._closing or not isinstance(boot, dict):
            return
        L = ("live", "catalog", "adapters", "data_sources", "data_source", "risk", "backtest", "fee_defaults")
        try:
            for k in L:
                if k in boot:
                    self._boot[k] = copy.deepcopy(boot[k])
        except Exception:
            pass
        if isinstance(boot.get("catalog"), dict):
            self._on_catalog_loaded(boot.get("catalog"))
        self._sync_topbar()
        self._sync_footer()
        self._sync_browser_state()

    def _on_ai_saved(self, result: Any) -> None:
        # 智能体设置不影响主窗行情/交易；回测页 AI 分析会读取最新配置。仅刷新浏览器/页面外的状态无需处理。
        return None

    # =====================================================================
    # 收藏 / 设置 / 帮助 / 风控 / 退出
    # =====================================================================
    def _open_favorites(self) -> None:
        if self._closing:
            return
        try:
            dlg = FavoritesDialog(self.bridge, self.watchlist.favorites_data(), self._symbols, self.ui, self)
        except Exception as exc:
            self._show_error("无法打开收藏管理", str(exc))
            return
        try:
            dlg.saved.connect(self._on_favorites_saved)
        except Exception:
            pass
        dlg.exec()

    def _on_favorites_saved(self, data: Any) -> None:
        if isinstance(data, dict):
            self._favorites = data
            try:
                self.watchlist.set_favorites(data)
            except Exception:
                pass
            self._toast("收藏分组已保存并生效。", "success")

    def _on_watch_favorites_changed(self, data: Any) -> None:
        if isinstance(data, dict):
            self._favorites = data

    def _on_watch_error(self, message: str) -> None:
        self._toast(str(message or "操作失败"), "error")

    def _open_settings(self, initial_page: int = 0) -> None:
        if self._closing:
            return
        try:
            page = int(initial_page or 0)
        except (TypeError, ValueError):
            page = 0
        try:
            dlg = SettingsDialog(self.bridge, self.ui, self._boot, self.snapshot or {}, self, initial_page=page)
        except Exception as exc:
            self._show_error("无法打开设置", str(exc))
            return
        dlg.saved.connect(self._on_settings_saved)
        dlg.riskSaved.connect(self._on_risk_settings_saved)
        dlg.exitRequested.connect(self._request_exit)
        dlg.riskReset.connect(self._on_risk_reset_from_settings)
        dlg.exchangeSaved.connect(self._on_exchange_saved)
        dlg.aiSaved.connect(self._on_ai_saved)
        dlg.exec()
        if self._closing:
            return
        self._refresh_snapshot(force=True)

    def _on_risk_settings_saved(self, payload: Any) -> None:
        """v5.2：风控设置/锁定保存后更新本地缓存并刷新快照（主窗角标/页脚同步）。"""
        try:
            if isinstance(payload, dict) and isinstance(payload.get("settings"), dict):
                self._boot.setdefault("risk", {}).update(payload["settings"])
                if "locked" in payload:
                    self._boot["risk"]["locked"] = bool(payload.get("locked"))
        except Exception:
            pass
        try:
            self._refresh_snapshot(force=True)
        except Exception:
            pass
        try:
            self._toast("风控设置已保存并即时生效。", "success")
        except Exception:
            pass

    def _on_settings_saved(self, ui_saved: Any) -> None:
        if self._closing:
            return
        if isinstance(ui_saved, dict) and ui_saved:
            self.ui = dict(ui_saved)
        try:
            self.chart_grid.apply_ui_config(self.ui)
        except Exception:
            pass
        try:
            self.order_panel.apply_ui(self.ui)
        except Exception:
            pass
        self._sync_overlay_buttons()
        self._sync_view_state()
        self._toast("设置已保存并应用。", "success")

    def _open_help(self) -> None:
        if self._closing:
            return
        try:
            HelpDialog(self.ui, self._boot, self.snapshot or {}, self).exec()
        except Exception as exc:
            self._show_error("无法打开帮助", str(exc))

    def _on_reset_risk(self) -> None:
        if self._closing or self._risk_busy:
            return
        if not confirm(
            self,
            "解除熔断 / 重置风控状态",
            "确认重置风控状态？\n\n将解除熔断并清零回撤计数、连续亏损计数与单分钟订单计数；不会平仓，也不会修改风控限额配置。",
            ok_text="确认重置",
            cancel_text="取消",
            danger=True,
            ui=self.ui,
        ):
            return
        self._risk_busy = True
        run_async(lambda: self.bridge.reset_risk(), on_ok=self._on_reset_risk_ok, on_error=self._on_reset_risk_err, owner=self)

    def _on_reset_risk_ok(self, result: Any) -> None:
        self._risk_busy = False
        if self._closing:
            return
        self._refresh_snapshot(force=True)
        self._toast("风控状态已重置。", "success")

    def _on_reset_risk_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._risk_busy = False
        if self._closing:
            return
        self._refresh_snapshot(force=True)
        self._show_error("重置风控状态失败", str(message or "请稍后重试"))

    def _on_risk_reset_from_settings(self, result: Any) -> None:
        self._refresh_snapshot(force=True)
        self._toast("风控状态已重置。", "success")

    def _request_exit(self) -> None:
        if self._exit_scheduled or self._closing:
            return
        self._exit_scheduled = True
        QTimer.singleShot(20, self._do_exit)

    def _do_exit(self) -> None:
        try:
            self.shutdown()
        finally:
            try:
                if self._app is not None:
                    self._app.quit()
            except Exception:
                pass

    # =====================================================================
    # 下单 / Toast
    # =====================================================================
    def _on_order_succeeded(self, result: Any) -> None:
        if self._closing:
            return
        order: Dict[str, Any] = {}
        if isinstance(result, dict):
            order = result.get("order") if isinstance(result.get("order"), dict) else {}
        self._refresh_snapshot(force=True)
        if not order:
            self._toast("委托已提交。", "success")
            return
        sym = str(order.get("symbol") or "")
        meta = self._symbol_map.get(sym) or {}
        prec = int(to_float(meta.get("price_precision"), 2) or 2)
        label = action_label(order.get("reason")) if order.get("reason") else ("买入" if order.get("side") == "buy" else "卖出")
        disp = display_symbol(sym, meta)
        lots = fmt_lots(order.get("lots"))
        status = str(order.get("status") or "").lower()
        price = order.get("avg_price") if status == "filled" else order.get("price")
        if price in (None, 0, 0.0):
            price = order.get("avg_price") or order.get("price")
        if status == "filled":
            msg = "%s 已成交：%s %s 手 @ %s" % (label, disp, lots, fmt_price(price, prec))
            self._toast(msg, "success")
        elif status in ("open", "new", "pending", "partially_filled", "live"):
            msg = "委托已提交：%s %s %s 手 @ %s（挂单，可在「委托」中撤单）" % (label, disp, lots, fmt_price(price, prec))
            self._toast(msg, "success")
        elif status in ("canceled", "cancelled", "rejected"):
            self._toast("委托状态：%s（%s）" % (status, disp), "warning")
        else:
            self._toast("委托已提交：%s %s %s 手" % (label, disp, lots), "success")

    def _toast(self, text: str, kind: str = "info", duration: Optional[int] = None) -> None:
        if self._closing:
            return
        try:
            self.toast_overlay.show_message(str(text), kind, duration)
        except Exception:
            pass

    def _show_error(self, title: str, message: str) -> None:
        if self._closing:
            return
        show_error(self, str(title or "操作失败"), str(message or ""), ui=self.ui)

    def _on_dock_error(self, message: str) -> None:
        self._toast(str(message or "操作失败"), "error")

    # =====================================================================
    # 刷新 / 生命周期
    # =====================================================================
    def _fill_symbol_leverage(self, symbols: List[Dict[str, Any]]) -> None:
        """v4：bootstrap symbols 缺 max_leverage 时，从 catalog 缓存补齐（不覆盖已有值）。

        lead 的 bootstrap 现已带 max_leverage；此处为稳妥兜底（浏览器已加载的 catalog 或
        只读 bridge.catalog() 一次），供 order_panel「最大杠杆」/杠杆估算使用。
        """
        try:
            missing = [s for s in (symbols or []) if isinstance(s, dict) and s.get("max_leverage") in (None, "")]
            if not missing:
                return
            cache = self._catalog_leverage_cache if isinstance(self._catalog_leverage_cache, dict) else {}
            if not cache:
                rows: List[Dict[str, Any]] = []
                try:
                    if self._browser is not None:
                        rows = list(getattr(self._browser, "_catalog", None) or [])
                except Exception:
                    rows = []
                if not rows:
                    try:
                        raw = self.bridge.catalog()
                        rows = raw if isinstance(raw, list) else []
                    except Exception:
                        rows = []
                for r in rows:
                    if isinstance(r, dict) and r.get("symbol") and r.get("max_leverage") not in (None, ""):
                        cache[str(r.get("symbol"))] = r.get("max_leverage")
                self._catalog_leverage_cache = cache
            for s in missing:
                v = cache.get(str(s.get("symbol")))
                if v not in (None, ""):
                    s["max_leverage"] = v
        except Exception:
            pass

    def _apply_bootstrap_to_widgets(self, boot: Dict[str, Any], initial: bool = False) -> None:
        boot = boot if isinstance(boot, dict) else {}
        self._boot = boot
        if isinstance(boot.get("ui"), dict) and boot.get("ui"):
            self.ui = dict(boot["ui"])
        symbols = [dict(s) for s in (boot.get("symbols") or []) if isinstance(s, dict) and s.get("symbol")]
        if symbols:
            self._symbols = symbols
            self._symbol_map = {str(s["symbol"]): s for s in symbols}
            self._fill_symbol_leverage(self._symbols)
        self._favorites = boot.get("favorites") if isinstance(boot.get("favorites"), dict) else self._favorites
        if boot.get("active_scheme_id"):
            self.current_scheme_id = str(boot.get("active_scheme_id"))
        if isinstance(boot.get("active_scheme"), dict):
            self._scheme = boot["active_scheme"]
        if "latest_result" in boot:
            lr = boot.get("latest_result")
            self.latest_result = lr if isinstance(lr, dict) else None
        if self._symbols and self.symbol not in self._symbol_map:
            self.symbol = str(self._symbols[0]["symbol"])
        if isinstance(boot.get("catalog"), dict):
            self._on_catalog_loaded(boot.get("catalog"))

        try:
            self.watchlist.apply_bootstrap(boot)
            self.watchlist.set_selected(self.symbol)
        except Exception:
            pass
        try:
            self.order_panel.apply_bootstrap(boot)
            if self.symbol:
                self.order_panel.set_symbol(self.symbol, self._symbol_map.get(self.symbol))
            self.order_panel.set_latest_result(self.latest_result)
        except Exception:
            pass
        try:
            self.dock.apply_bootstrap(boot)
            self.dock.set_scheme(self._scheme)
            if self.symbol:
                self.dock.on_symbol_changed(self.symbol, self._symbol_map.get(self.symbol))
        except Exception:
            pass
        self._sync_toolbar_symbol()
        self._sync_toolbar_source()
        self._sync_overlay_buttons()
        self._sync_footer()
        self._sync_popouts_scheme()
        self._sync_browser_state()
        if not initial and self.symbol:
            try:
                self.chart_grid.set_symbol(self.symbol, self._symbol_map.get(self.symbol))
                self.order_panel.set_symbol(self.symbol, self._symbol_map.get(self.symbol))
                self.dock.on_symbol_changed(self.symbol, self._symbol_map.get(self.symbol))
            except Exception:
                pass
            self._apply_markers()
        self._sync_popouts_snapshot(self.snapshot or {})

    def refresh_all(self) -> None:
        """F5 / 手动刷新：重读 bootstrap、快照、方案、图表与当前 dock 页。"""
        if self._closing:
            return
        try:
            boot = self.bridge.bootstrap()
        except Exception as exc:
            self._toast("刷新失败：%s" % (str(exc) or "无法读取应用状态"), "error")
            self._refresh_snapshot(force=True)
            return
        if not isinstance(boot, dict):
            self._toast("刷新失败：返回数据格式异常", "error")
            return
        self._apply_bootstrap_to_widgets(boot, initial=False)
        try:
            self.chart_grid.apply_ui_config(self.ui)
        except Exception:
            pass
        self._apply_markers()
        self._refresh_snapshot(force=True)
        self._reload_scheme_async()
        try:
            self.chart_grid.refresh_now()
        except Exception:
            pass
        try:
            self.dock.refresh_active()
        except Exception:
            pass
        try:
            self.watchlist.refresh_sparklines()
        except Exception:
            pass
        self._sync_topbar()
        self._sync_footer()
        self._sync_browser_state()
        self._sync_popouts_snapshot(self.snapshot or {})
        self._toast("已刷新行情、方案与界面数据。", "info")

    def _post_show(self) -> None:
        if self._closing or self._post_done:
            return
        self._post_done = True
        self._apply_layout_sizes()
        try:
            self._reload_scheme_async()
        except Exception:
            pass
        try:
            self.watchlist.refresh_sparklines()
        except Exception:
            pass
        try:
            self._refresh_snapshot(force=True)
        except Exception:
            pass
        try:
            self.chart_grid.refresh_now()
        except Exception:
            pass
        if not self._catalog_summary_data():
            try:
                run_async(self.bridge.catalog_summary, on_ok=self._on_catalog_loaded, on_error=lambda *a: None, owner=self)
            except Exception:
                pass

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._shown_once:
            self._shown_once = True
            QTimer.singleShot(0, self._apply_layout_sizes)
        if self.dock is not None and not self.dock.is_collapsed():
            try:
                self.dock._sync_timers()
            except Exception:
                pass

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        try:
            if hasattr(self, "toast_overlay") and self.toast_overlay.isVisible():
                self.toast_overlay.reposition()
        except Exception:
            pass

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        try:
            self.shutdown()
        except Exception:
            pass
        try:
            event.accept()
        except Exception:
            pass
        try:
            super().closeEvent(event)
        except Exception:
            pass

    def shutdown(self) -> None:
        """停止定时器 / chart / 后台轮询；同步保存布局；停止控制器。可重复调用。"""
        if self._shutdown_done:
            return
        if self._fullscreen_active:
            try:
                self._toggle_fullscreen()
            except Exception:
                pass
        self._shutdown_done = True
        self._closing = True
        # 取消回调并有限等待正在执行的请求；运行中的阻塞 I/O 不能强杀，但不会再触碰已销毁 UI。
        try:
            shutdown_async(timeout_ms=250)
        except Exception:
            pass
        for timer_name in ("_poll_timer", "_clock_timer", "_ui_save_timer"):
            t = getattr(self, timer_name, None)
            if t is not None:
                try:
                    t.stop()
                except Exception:
                    pass
        try:
            self._save_ui_sync()
        except Exception:
            pass
        for name in ("_shortcuts",):
            for sc in list(getattr(self, name, {}).values()):
                try:
                    sc.setEnabled(False)
                except Exception:
                    pass
        if self._app is not None:
            try:
                self._app.focusChanged.disconnect(self._on_focus_changed)
            except Exception:
                pass
        try:
            self._close_all_popouts()
        except Exception:
            pass
        if self._browser is not None:
            try:
                self._browser.shutdown()
            except Exception:
                pass
        try:
            self.chart_grid.stop()
        except Exception:
            pass
        for widget in (getattr(self, "watchlist", None), getattr(self, "order_panel", None), getattr(self, "dock", None)):
            if widget is not None:
                fn = getattr(widget, "stop", None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
        try:
            if hasattr(self, "toast_overlay"):
                self.toast_overlay.hide()
        except Exception:
            pass
        try:
            self._app = None
        except Exception:
            pass
        try:
            self.bridge.shutdown()
        except Exception:
            pass


def _soft_mix(color: Any, alpha: int = 80) -> str:
    c = QColor(str(color))
    c.setAlpha(max(0, min(255, int(alpha))))
    return "rgba(%d, %d, %d, %d)" % (c.red(), c.green(), c.blue(), c.alpha())


__all__ = ["MainWindow", "MainWindowChromeMixin", "MainWindowPopoutsMixin", "_ChartToolbar"]
