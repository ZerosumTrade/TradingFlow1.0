"""底部 Dock：策略因子 / 回测报告（嵌入 BacktestTab）/ 深度盘口 / 运行日志。

* 顶部自绘 tab bar + 收起按钮；仅当前激活 tab 才启动对应的轮询定时器；
* 盘口使用 bridge.orderbook + bridge.trades，逐档自绘深度背景条；
* 日志支持类别筛选与 data 摘要，双击可查看完整详情；
* 回测页按约定接口懒加载 ``BacktestTab`` 并转发其信号。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .dock_depth_page import DepthPage, _DepthRow, _RatioBar, _TradeRow
from .dock_logs_page import LogsPage, _LogDetailDialog, _LogRow, _log_data_summary, row_ts
from .dock_strategy_page import (
    StrategyPage,
    _OP_TEXT,
    _elide_for_label,
    _fmt_param_value,
    _fmt_params,
    _paint_elided,
    _short_factor_name,
    _wrap_fit_text,
)
from .widgets import EmptyState, env_state, make_button, make_label, palette, shorten, to_float


# ===========================================================================
# DockTabs
# ===========================================================================
class DockTabs(QWidget):
    TAB_DEFS: List[Tuple[str, str]] = [
        ("strategy", "策略因子"),
        ("backtest", "回测报告"),
        ("depth", "深度盘口"),
        ("logs", "运行日志"),
    ]

    openStudioRequested = Signal()
    runBacktestRequested = Signal()
    collapseRequested = Signal(bool)
    popoutRequested = Signal(str)
    tabChanged = Signal(str)
    backtestResult = Signal(object)
    backtestStarted = Signal(str)
    backtestFinished = Signal(bool, str)
    errorOccurred = Signal(str)
    toastRequested = Signal(str, str)

    def __init__(self, bridge: Any, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._boot: Dict[str, Any] = {}
        self._snap: Dict[str, Any] = {}
        self._tab = "strategy"
        self._collapsed = False
        self._closing = False
        self._bt: Any = None
        self._bt_error: Optional[str] = None
        self._bt_first_shown = False
        self._last_mode = str(self._snap.get("mode") or "live")

        self.setObjectName("dockTabs")
        p = palette(self._ui)
        self.setStyleSheet(
            """
QWidget#dockTabs { background: %(panel)s; }
QWidget#dockHeader { background: %(panel_alt)s; border: none; border-bottom: 1px solid %(border_light)s; }
QWidget#backtestHost { background: %(panel)s; }
""" % p
        )
        self.setMinimumHeight(34)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header = QWidget()
        self.header.setObjectName("dockHeader")
        self.header.setFixedHeight(34)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(7, 0, 7, 0)
        hl.setSpacing(1)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self.tab_buttons: Dict[str, QPushButton] = {}
        for key, text in self.TAB_DEFS:
            b = QPushButton(text)
            b.setProperty("variant", "tab")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(_theme.font(11, True, False, self._ui))
            b.setToolTip("切换到「%s」" % text)
            self._tab_group.addButton(b)
            self.tab_buttons[key] = b
            hl.addWidget(b)
            b.clicked.connect(lambda _checked=False, k=key: self._on_tab_clicked(k))
        hl.addStretch(1)
        self.dock_note = make_label("", "muted", size=9, ui=self._ui)
        hl.addWidget(self.dock_note)
        self.popout_btn = make_button("⧉ 独立窗口", variant="ghost", tooltip="将当前卡片在独立窗口打开（可自由缩放 / 最大化）")
        self.popout_btn.setFont(_theme.font(10, False, False, self._ui))
        self.popout_btn.setFixedHeight(26)
        self.popout_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.popout_btn.clicked.connect(self._on_popout_clicked)
        hl.addWidget(self.popout_btn)
        self.collapse_btn = make_button("收起 ▾", variant="ghost", tooltip="折叠 / 展开底部面板")
        self.collapse_btn.setFont(_theme.font(10, False, False, self._ui))
        self.collapse_btn.setFixedHeight(26)
        self.collapse_btn.clicked.connect(self._on_collapse_clicked)
        hl.addWidget(self.collapse_btn)
        root.addWidget(self.header)

        self.content = QStackedWidget()
        self.content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.strategy_page = StrategyPage(self._ui)
        self.strategy_page.openStudioRequested.connect(self.openStudioRequested.emit)
        self.strategy_page.runBacktestRequested.connect(self.runBacktestRequested.emit)
        self.content.addWidget(self.strategy_page)

        self.backtest_host = QWidget()
        self.backtest_host.setObjectName("backtestHost")
        self._bt_layout = QVBoxLayout(self.backtest_host)
        self._bt_layout.setContentsMargins(0, 0, 0, 0)
        self._bt_layout.setSpacing(0)
        self._bt_placeholder = EmptyState("回测报告加载中…", "首次打开时按当前方案加载最新回测结果。", glyph="◇", ui=self._ui)
        self._bt_layout.addWidget(self._bt_placeholder)
        self.content.addWidget(self.backtest_host)

        self.depth_page = DepthPage(bridge, self._ui)
        self.content.addWidget(self.depth_page)
        self.logs_page = LogsPage(bridge, self._ui)
        self.content.addWidget(self.logs_page)
        root.addWidget(self.content, 1)

        # 定时器：仅当前 tab 激活时运行
        self._depth_timer = QTimer(self)
        self._depth_timer.timeout.connect(self._on_depth_tick)
        self._logs_timer = QTimer(self)
        self._logs_timer.setInterval(3500)
        self._logs_timer.timeout.connect(self._on_logs_tick)

        self._apply_tab_ui()
        self._sync_timers()

    # ------------------------------------------------------------------ 配置
    def _apply_tab_ui(self) -> None:
        for key, btn in self.tab_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(key == self._tab)
            btn.blockSignals(False)
        self.content.setCurrentIndex([k for k, _ in self.TAB_DEFS].index(self._tab))
        self.collapse_btn.setText("展开 ▴" if self._collapsed else "收起 ▾")
        self.content.setVisible(not self._collapsed)
        self._fit_header()
        label = dict(self.TAB_DEFS).get(self._tab, "当前卡片")
        self.popout_btn.setToolTip("在独立窗口打开「%s」（可自由缩放 / 最大化）" % label)

    def _depth_interval(self) -> int:
        cfg = self._ui.get("depth") if isinstance(self._ui.get("depth"), dict) else {}
        ms = int(to_float(cfg.get("refresh_ms"), 800) or 800)
        return max(500, min(3000, ms)) if self._last_mode != "backtest" else 1400

    def _fit_header(self) -> None:
        if not hasattr(self, "popout_btn"):
            return
        width = self.width()
        self.dock_note.setVisible(width >= 720)
        self.popout_btn.setText("⧉" if width < 640 else "⧉ 独立窗口")
        self.collapse_btn.setText(("▴" if self._collapsed else "▾") if width < 520 else ("展开 ▴" if self._collapsed else "收起 ▾"))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_header()

    def apply_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        p = palette(self._ui)
        self.setStyleSheet(
            """
QWidget#dockTabs { background: %(panel)s; }
QWidget#dockHeader { background: %(panel_alt)s; border: none; border-bottom: 1px solid %(border_light)s; }
QWidget#backtestHost { background: %(panel)s; }
""" % p
        )
        self.strategy_page.set_ui(self._ui)
        self.depth_page.apply_ui(self._ui)
        self.logs_page.apply_ui(self._ui)
        if self._bt is not None:
            fn = getattr(self._bt, "apply_ui_config", None)
            if callable(fn):
                try:
                    fn(self._ui)
                except Exception:
                    pass

    def apply_bootstrap(self, boot: Optional[Dict[str, Any]]) -> None:
        self._boot = boot if isinstance(boot, dict) else {}
        self.strategy_page.set_bootstrap(self._boot)
        self.depth_page.set_bootstrap(self._boot)
        self.logs_page.apply_bootstrap(self._boot)

    def apply_snapshot(self, snapshot: Optional[Dict[str, Any]]) -> None:
        snap = snapshot if isinstance(snapshot, dict) else {}
        self._snap = snap
        mode = str(snap.get("mode") or "live")
        self._last_mode = mode
        self.strategy_page.set_snapshot(snap)
        self.depth_page.set_snapshot(snap)
        self.logs_page.apply_bootstrap(self._boot)
        self._update_note()
        if self.isVisible() and not self._collapsed:
            self._sync_timers()

    def _update_note(self) -> None:
        mode = self._last_mode
        if mode == "backtest":
            env = env_state(self._snap, self._boot)
            self.dock_note.setText(
                "回测研究 · OKX 实盘同步" if env.get("backtest_live_sync") else "回测研究 · 合成数据"
            )
        else:
            self.dock_note.setText("")

    def set_scheme(self, scheme: Optional[Dict[str, Any]]) -> None:
        self.strategy_page.set_scheme(scheme)

    def set_latest_result(self, result: Optional[Dict[str, Any]]) -> None:
        # 当前方案结果由 BacktestTab 自行加载；这里只保证 strategy 卡与主窗一致（暂无展示项）
        pass

    # ------------------------------------------------------------------ tab 切换
    def current_tab(self) -> str:
        return self._tab

    def select_tab(self, key: str, *, refresh: bool = True) -> None:
        keys = [k for k, _ in self.TAB_DEFS]
        if key not in keys:
            key = "strategy"
        if key == self._tab and not refresh:
            return
        self._tab = key
        self._apply_tab_ui()
        if key == "backtest":
            self._ensure_backtest()
        self.tabChanged.emit(key)
        if refresh:
            self._on_tab_shown(key)

    def _on_tab_clicked(self, key: str) -> None:
        if key == self._tab:
            self._apply_tab_ui()
            return
        self.select_tab(key)

    def _on_popout_clicked(self) -> None:
        self.popoutRequested.emit(self._tab)

    def set_default_tab(self, key: str) -> None:
        if key in self.tab_buttons:
            self._tab = key
            self._apply_tab_ui()

    # ------------------------------------------------------------------ 折叠
    def _on_collapse_clicked(self) -> None:
        self.collapseRequested.emit(not self._collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = bool(collapsed)
        if self._collapsed:
            self._stop_timers()
            self.setMaximumHeight(34)
        else:
            self.setMaximumHeight(16777215)
        self._apply_tab_ui()
        self._sync_timers()
        if not self._collapsed and self.isVisible():
            self._on_tab_shown(self._tab)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def _on_collapse_state(self, collapsed: bool) -> None:
        self.set_collapsed(collapsed)

    # ------------------------------------------------------------------ 回测嵌入
    def _ensure_backtest(self) -> Any:
        if self._bt is not None:
            return self._bt
        try:
            from .backtest_view import BacktestTab  # 延迟导入：允许主窗先出首屏
        except Exception as exc:  # noqa: BLE001
            self._bt_error = str(exc)
            try:
                self._bt_placeholder.set_text("回测模块未就绪", "无法加载 BacktestTab：%s" % shorten(str(exc), 100))
            except Exception:
                pass
            return None
        try:
            bt = BacktestTab(self.bridge, self.backtest_host)
            self._bt_layout.addWidget(bt)
            self._bt_placeholder.setVisible(False)
            self._bt = bt
            self._bt_error = None
            self._wire_backtest(bt)
            return bt
        except Exception as exc:  # noqa: BLE001
            self._bt_error = str(exc)
            try:
                self._bt_placeholder.set_text("回测模块初始化失败", str(exc))
            except Exception:
                pass
            return None

    def _wire_backtest(self, bt: Any) -> None:
        for name, handler in (
            ("resultReady", self._on_bt_result),
            ("backtestStarted", self._on_bt_started),
            ("backtestFinished", self._on_bt_finished),
        ):
            sig = getattr(bt, name, None)
            if sig is None:
                continue
            try:
                sig.connect(handler)
            except Exception:
                pass

    def _on_bt_result(self, result: Any) -> None:
        self.backtestResult.emit(result)

    def _on_bt_started(self, *args: Any) -> None:
        sid = str(args[0]) if args else ""
        self.backtestStarted.emit(sid)

    def _on_bt_finished(self, *args: Any) -> None:
        ok = bool(args[0]) if args else True
        sid = str(args[1]) if len(args) > 1 else ""
        self.backtestFinished.emit(ok, sid)

    def ensure_backtest(self) -> Any:
        return self._ensure_backtest()

    def backtest_tab(self) -> Any:
        return self._bt

    def refresh_backtest(self) -> None:
        bt = self._ensure_backtest()
        if bt is not None:
            fn = getattr(bt, "refresh", None)
            if callable(fn):
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001
                    self.errorOccurred.emit("刷新回测报告失败：%s" % exc)

    def run_backtest(self, scheme_id: Optional[str] = None) -> Any:
        bt = self._ensure_backtest()
        self.select_tab("backtest")
        if bt is None:
            self.toastRequested.emit("回测模块未就绪：%s" % (self._bt_error or "BacktestTab 不可用"), "error")
            return None
        fn = getattr(bt, "run_backtest", None)
        if callable(fn):
            try:
                fn(scheme_id)
            except TypeError:
                fn()
            except Exception as exc:  # noqa: BLE001
                self.toastRequested.emit("启动回测失败：%s" % exc, "error")
        return bt

    def current_result(self) -> Optional[Dict[str, Any]]:
        bt = self._bt
        if bt is None:
            return None
        fn = getattr(bt, "current_result", None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                return None
        return None

    # ------------------------------------------------------------------ 刷新 / 定时器
    def _on_tab_shown(self, key: str) -> None:
        if self._closing:
            return
        self._stop_timers()
        if self._collapsed or not self.isVisible():
            return
        if key == "depth":
            self._depth_timer.start(self._depth_interval())
            self.depth_page.on_activated()
        elif key == "logs":
            self._logs_timer.start(3500)
            self.logs_page.on_activated()
        elif key == "backtest":
            bt = self._ensure_backtest()
            if bt is not None and not self._bt_first_shown:
                self._bt_first_shown = True
                try:
                    fn = getattr(bt, "refresh", None)
                    if callable(fn):
                        fn()
                except Exception:
                    pass

    def _stop_timers(self) -> None:
        self._depth_timer.stop()
        self._logs_timer.stop()

    def _sync_timers(self) -> None:
        if self._closing:
            self._stop_timers()
            return
        active = self.isVisible() and not self._collapsed
        if active and self._tab == "depth":
            if not self._depth_timer.isActive():
                self._depth_timer.start(self._depth_interval())
        else:
            self._depth_timer.stop()
        if active and self._tab == "logs":
            if not self._logs_timer.isActive():
                self._logs_timer.start(3500)
        else:
            self._logs_timer.stop()

    def _on_depth_tick(self) -> None:
        if not self._closing and self.isVisible() and not self._collapsed and self._tab == "depth":
            self.depth_page.refresh_now()

    def _on_logs_tick(self) -> None:
        if not self._closing and self.isVisible() and not self._collapsed and self._tab == "logs":
            self.logs_page.refresh_now()

    def refresh_active(self, force: bool = True) -> None:
        key = self._tab
        if key == "depth":
            self.depth_page.refresh_now()
        elif key == "logs":
            self.logs_page.refresh_now(force=force)
        elif key == "backtest":
            self.refresh_backtest()
        elif key == "strategy":
            pass

    def on_symbol_changed(self, symbol: str, meta: Optional[Dict[str, Any]] = None) -> None:
        self.depth_page.set_symbol(symbol, meta)
        if self._tab == "depth" and self.isVisible() and not self._collapsed:
            self.depth_page.on_activated()

    def on_mode_changed(self, mode: str) -> None:
        self._last_mode = str(mode or "live")
        self.depth_page.reset_for_mode()
        if self._tab == "depth" and self.isVisible() and not self._collapsed:
            self._depth_timer.start(self._depth_interval())
            self.depth_page.on_activated()
        self._update_note()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._collapsed and not self._closing:
            self._on_tab_shown(self._tab)
            self._sync_timers()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self._stop_timers()
        super().hideEvent(event)

    def stop(self) -> None:
        self._closing = True
        self._stop_timers()
        self.depth_page.stop()
        self.logs_page.stop()
        bt = self._bt
        if bt is not None:
            fn = getattr(bt, "stop", None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass


__all__ = ["DockTabs", "StrategyPage", "DepthPage", "LogsPage"]
