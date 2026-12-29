"""MainWindow 独立窗口 / 弹出管理 mixin（自 ``main_window.py`` 拆出）。

包含底部四卡与侧栏独立窗口、图表 detach/restore 以及 F2 工作区全屏管理。
本模块不导入 ``main_window``，避免循环依赖；``MainWindow`` 继承本 mixin。
"""
from __future__ import annotations

from typing import Any, Dict

from PySide6.QtCore import QTimer

from .card_windows import CardWindow
from .chart_fullscreen import ChartWorkspaceFullscreenWindow
from .widgets import (
    display_symbol,
    inst_type_label,
    inst_type_role,
    is_tradable_meta,
)


class MainWindowPopoutsMixin:
    """独立窗口、图表 detach/restore 与 F2 工作区全屏管理。"""

    def _toggle_fullscreen(self) -> None:
        if self._fullscreen_active:
            window = self._chart_fullscreen_window
            if window is not None:
                window.restore()
            self._fullscreen_active = False
            self._chart_fullscreen_window = None
            return
        chart_cfg = self.ui.get("chart") if isinstance(self.ui.get("chart"), dict) else {}
        if bool(chart_cfg.get("drawing_toolbar_collapsed", False)):
            chart_cfg["drawing_toolbar_collapsed"] = False
            self.ui["chart"] = chart_cfg
            try:
                self.chart_grid.apply_ui_config(self.ui)
            except Exception:
                pass
            self._queue_ui_save({"chart": {"drawing_toolbar_collapsed": False}})
        window = ChartWorkspaceFullscreenWindow(self.chart_column, self)
        self._chart_fullscreen_window = window
        self._fullscreen_active = True
        window.show_fullscreen()
        if bool(chart_cfg.get("fullscreen_reminder", True)):
            QTimer.singleShot(0, window.show_hint)

    # =====================================================================
    # 独立卡片窗口（v2）：底部四卡新实例；Watchlist / OrderPanel / Chart reparent
    # =====================================================================
    def _on_popout_requested(self, key: str) -> None:
        if self._closing:
            return
        if key in ("watchlist", "order", "chart"):
            self._open_reparent_popout(key)
        elif key in ("strategy", "backtest", "depth", "logs"):
            self._open_card_popout(key)

    def _on_dock_popout_requested(self, key: str) -> None:
        if key in ("strategy", "backtest", "depth", "logs"):
            self._open_card_popout(key)

    def _focus_existing_popout(self, key: str) -> bool:
        win = self._popouts.get(key)
        if win is None:
            return False
        try:
            if win.isMinimized():
                win.showNormal()
            win.show()
            win.raise_()
            win.activateWindow()
        except Exception:
            pass
        return True

    def _open_reparent_popout(self, key: str) -> None:
        if self._focus_existing_popout(key):
            return
        if self._closing:
            return
        try:
            if key == "watchlist":
                if self._popped.get("watchlist") or not self.watchlist.parent() is self.root_splitter:
                    return
                self._remember_sizes()
                self.watchlist.setParent(None)
                self._popped["watchlist"] = True
                win = CardWindow(
                    "行情观察 · TradingFlow",
                    self.watchlist,
                    ui=self.ui,
                    parent=self,
                    size=(360, 820),
                    minimum=(250, 500),
                    name="watchlist",
                )
                win.closed.connect(lambda k="watchlist": self._on_popout_closed(k))
                self._popouts["watchlist"] = win
                self._popout_content["watchlist"] = self.watchlist
                win.show()
                self._apply_layout_sizes()
                self._sync_layout_actions()
                QTimer.singleShot(120, self.watchlist.refresh_sparklines)
            elif key == "order":
                if self._popped.get("order") or not self.order_panel.parent() is self.root_splitter:
                    return
                self._remember_sizes()
                self.order_panel.setParent(None)
                self._popped["order"] = True
                win = CardWindow(
                    "交易 · TradingFlow",
                    self.order_panel,
                    ui=self.ui,
                    parent=self,
                    size=(430, 880),
                    minimum=(340, 600),
                    name="order",
                )
                win.closed.connect(lambda k="order": self._on_popout_closed(k))
                self._popouts["order"] = win
                self._popout_content["order"] = self.order_panel
                win.show()
                self._apply_layout_sizes()
                self._sync_layout_actions()
            elif key == "chart":
                self.chart_grid.detach_chart(0)
        except Exception as exc:
            self._toast("打开独立窗口失败：%s" % exc, "error")

    def _open_card_popout(self, key: str) -> None:
        if self._focus_existing_popout(key):
            return
        if self._closing:
            return
        try:
            content: Any = None
            if key == "strategy":
                from .dock_tabs import StrategyPage

                page = StrategyPage(self.ui)
                page.set_bootstrap(self._boot)
                page.set_scheme(self._scheme)
                page.set_snapshot(self.snapshot or {})
                page.openStudioRequested.connect(self._open_studio)
                page.runBacktestRequested.connect(self._on_run_backtest)
                content = page
                win = CardWindow("策略因子 · TradingFlow", page, ui=self.ui, parent=self, size=(1100, 720), minimum=(760, 480), name="strategy")
            elif key == "backtest":
                from .backtest_view import BacktestTab

                bt = BacktestTab(self.bridge)
                content = bt
                self._popout_bt = bt
                # v5.2：整页纵向滚动后，独立回测窗可自由缩小（不再被 900×600 强制限制/裁切）
                win = CardWindow("回测报告 · TradingFlow", bt, ui=self.ui, parent=self, size=(1360, 880), minimum=(640, 360), name="backtest")
                for sig_name, handler in (
                    ("resultReady", self._on_backtest_result),
                    ("backtestStarted", self._on_backtest_started),
                    ("backtestFinished", self._on_backtest_finished),
                ):
                    sig = getattr(bt, sig_name, None)
                    if sig is not None:
                        try:
                            sig.connect(handler)
                        except Exception:
                            pass
                QTimer.singleShot(160, lambda b=bt: self._safe_refresh_bt(b))
            elif key == "depth":
                from .dock_tabs import DepthPage

                page = DepthPage(self.bridge, self.ui)
                page.set_bootstrap(self._boot)
                page.set_snapshot(self.snapshot or {})
                page.set_symbol(self.symbol, self._symbol_map.get(self.symbol))
                content = page
                win = CardWindow("深度盘口 · TradingFlow", page, ui=self.ui, parent=self, size=(1100, 780), minimum=(760, 520), name="depth")
                timer = QTimer(win)
                timer.setInterval(900 if self.mode != "backtest" else 1400)
                timer.timeout.connect(lambda p=page, w=win: self._popout_depth_tick(p, w))
                timer.start()
                self._popout_timers["depth"] = timer
                QTimer.singleShot(160, lambda p=page, w=win: self._popout_depth_tick(p, w, force=True))
            elif key == "logs":
                from .dock_tabs import LogsPage

                page = LogsPage(self.bridge, self.ui)
                page.apply_bootstrap(self._boot)
                content = page
                win = CardWindow("运行日志 · TradingFlow", page, ui=self.ui, parent=self, size=(1100, 760), minimum=(760, 480), name="logs")
                timer = QTimer(win)
                timer.setInterval(3500)
                timer.timeout.connect(lambda p=page, w=win: self._popout_logs_tick(p, w))
                timer.start()
                self._popout_timers["logs"] = timer
                QTimer.singleShot(160, lambda p=page: p.on_activated())
            else:
                return
            win.closed.connect(lambda k=key: self._on_popout_closed(k))
            self._popouts[key] = win
            self._popout_content[key] = content
            win.show()
            win.raise_()
            win.activateWindow()
            if key in ("strategy", "backtest", "depth", "logs"):
                self._on_dock_popout_opened(key)
        except Exception as exc:
            self._toast("打开「%s」独立窗口失败：%s" % (key, exc), "error")

    def _safe_refresh_bt(self, bt: Any) -> None:
        if self._closing or bt is None:
            return
        try:
            fn = getattr(bt, "refresh", None)
            if callable(fn):
                fn()
        except Exception:
            pass

    def _popout_depth_tick(self, page: Any, win: Any, force: bool = False) -> None:
        if self._closing or win is None or not win.isVisible() or win.isMinimized():
            return
        try:
            if force:
                page.set_snapshot(self.snapshot or {})
                page.on_activated()
            else:
                page.refresh_now()
        except Exception:
            pass

    def _popout_logs_tick(self, page: Any, win: Any) -> None:
        if self._closing or win is None or not win.isVisible() or win.isMinimized():
            return
        try:
            page.refresh_now()
        except Exception:
            pass

    # ------------------------------------------------------------ v5.2 独立窗口自动最小化 / 恢复默认比例
    def _on_dock_popout_opened(self, key: str) -> None:
        """底部页签独立窗口打开：主 dock 自动最小化为 34px 条并禁用展开（关闭后恢复默认）。"""
        if key not in ("strategy", "backtest", "depth", "logs"):
            return
        self._popped_dock.add(key)
        if len(self._popped_dock) != 1:
            return
        self._dock_popped = True
        try:
            self.dock.set_collapsed(True)
            self.dock.collapse_btn.setEnabled(False)
            self.dock.collapse_btn.setToolTip("独立窗口打开中：底部面板已自动最小化；关闭独立窗口后恢复默认比例")
        except Exception:
            pass
        self._apply_layout_sizes()
        self._sync_layout_actions()

    def _restore_dock_after_popout(self) -> None:
        """关闭最后一个底部独立窗口：恢复主 dock 默认打开与默认比例（回测 tab 自动 380，其余 330）。"""
        self._dock_popped = False
        self._dock_open = True
        self._dock_base_height = 330
        self._dock_height_open = 330
        self._dock_user_resized = False
        self._dock_auto_expanded = False
        try:
            self.dock.collapse_btn.setEnabled(True)
            self.dock.collapse_btn.setToolTip("折叠 / 展开底部面板")
            self.dock.set_collapsed(False)
            self._auto_dock_for_tab()
        except Exception:
            pass
        self._apply_layout_sizes()
        self._sync_layout_actions()
        self._queue_layout_save()

    def _close_popout(self, key: str) -> None:
        if key == "chart":
            self.chart_grid.close_all_windows()
            return
        win = self._popouts.get(key)
        if win is None:
            return
        try:
            win.close()
        except Exception:
            self._on_popout_closed(key)

    def _on_popout_closed(self, key: str) -> None:
        win = self._popouts.pop(key, None)
        if win is None:
            return
        timer = self._popout_timers.pop(key, None)
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass
            try:
                timer.deleteLater()
            except Exception:
                pass
        try:
            if key in ("watchlist", "order"):
                w = win.take_content()
                self._popout_content.pop(key, None)
                if w is not None:
                    w.setParent(self.root_splitter)
                    if key == "watchlist":
                        self.root_splitter.insertWidget(0, w)
                        self._popped["watchlist"] = False
                        # v5.5：关闭独立窗口后恢复主面板默认比例（自选默认 220）
                        self._wl_width_saved = 220
                        w.setVisible(self._watchlist_open)
                        QTimer.singleShot(120, self.watchlist.refresh_sparklines)
                    else:
                        self.root_splitter.addWidget(w)
                        self._popped["order"] = False
                        # v5.2：关闭独立窗口后恢复主面板默认比例（交易侧栏默认 334）
                        self._op_width_saved = 334
                        w.setVisible(self._order_open)
                        w.show()
                    self._apply_layout_sizes()
                    self._sync_layout_actions()
                    self._queue_layout_save()
                    QTimer.singleShot(0, self._apply_layout_sizes)
            elif key == "chart":
                self.chart_grid.restore_chart(0)
            else:
                content = self._popout_content.pop(key, None)
                if key == "backtest":
                    self._popout_bt = None
                if content is not None:
                    stop = getattr(content, "stop", None)
                    if callable(stop):
                        try:
                            stop()
                        except Exception:
                            pass
                if key in ("strategy", "backtest", "depth", "logs"):
                    self._popped_dock.discard(key)
                    if not self._popped_dock and self._dock_popped:
                        self._restore_dock_after_popout()
        except Exception:
            pass
        try:
            win.hide()
            win.deleteLater()
        except Exception:
            pass

    def _close_all_popouts(self) -> None:
        self.chart_grid.close_all_windows()
        for key in list(self._popouts.keys()):
            try:
                self._close_popout(key)
            except Exception:
                self._on_popout_closed(key)

    def _sync_chart_popout_header(self) -> None:
        if not self._chart_popouts:
            return
        for index, win in list(self._chart_popouts.items()):
            chart = self.chart_grid.chart_at(index)
            if chart is None or not hasattr(win, "update_header"):
                continue
            try:
                symbol = chart.symbol
                meta = self.chart_grid.meta_for_symbol(symbol) or self._symbol_map.get(symbol) or {}
                disp = display_symbol(symbol, meta) or "—"
                tradable = is_tradable_meta(meta) if symbol else True
                win.update_header(
                    disp,
                    inst_type_label(meta) if symbol else "—",
                    inst_type_role(meta) if symbol else "badge",
                    (not tradable) and bool(symbol),
                    chart.timeframe,
                    "实盘模式" if self.mode == "live" else ("回测模式 · OKX 实盘同步" if (self._backtest_source_info().get("live_sync") or self._backtest_source_info().get("source") == "okx") else "回测模式 · 合成研究"),
                )
            except Exception:
                pass

    def _on_chart_grid_detached(self, index: int, window: Any) -> None:
        self._chart_popouts[int(index)] = window
        self._popped["chart"] = True
        if int(index) == 0:
            self._popouts["chart"] = window
            if self.chart_grid.layout_count == 1:
                # 兼容旧版单图独立窗口：隐藏整个主图区，让 dock 占满中心。
                self._chart_popout_saved_dock = (
                    int(self._dock_height_open), int(self._dock_base_height), bool(self._dock_user_resized)
                )
                self.chart_column.hide()
                self._apply_layout_sizes()
        self._sync_chart_popout_header()

    def _on_chart_grid_restored(self, index: int) -> None:
        self._chart_popouts.pop(int(index), None)
        self._popped["chart"] = bool(self._chart_popouts)
        if int(index) == 0:
            self._popouts.pop("chart", None)
            if self.chart_grid.layout_count == 1:
                self.chart_column.show()
                saved = getattr(self, "_chart_popout_saved_dock", None)
                if saved:
                    self._dock_height_open, self._dock_base_height, self._dock_user_resized = saved
                else:
                    self._dock_height_open = 330
                    self._dock_base_height = 330
                    self._dock_user_resized = False
                # 旧版单图 popout 关闭后恢复默认 330（不保留独立前的自定义 dock 高度）
                self._dock_height_open = 330
                self._dock_base_height = 330
                self._dock_user_resized = False
                self._apply_layout_sizes()
        self._sync_chart_popout_header()

    def _sync_popouts_snapshot(self, snap: Dict[str, Any]) -> None:
        if not self._popouts:
            return
        mode = str((snap or {}).get("mode") or self.mode or "live")
        mode_changed = mode != self._popout_last_mode
        for key in ("strategy", "depth"):
            page = self._popout_content.get(key)
            if page is None:
                continue
            try:
                page.set_snapshot(snap)
            except Exception:
                pass
            if key == "depth" and mode_changed:
                try:
                    page.reset_for_mode()
                    win = self._popouts.get("depth")
                    if win is not None and win.isVisible() and not win.isMinimized():
                        page.on_activated()
                except Exception:
                    pass
        self._popout_last_mode = mode
        self._sync_chart_popout_header()

    def _sync_popouts_scheme(self) -> None:
        page = self._popout_content.get("strategy")
        if page is not None:
            try:
                page.set_scheme(self._scheme)
            except Exception:
                pass

    def _refresh_popout_backtest(self) -> None:
        if self._popout_bt is not None:
            self._safe_refresh_bt(self._popout_bt)


__all__ = ["MainWindowPopoutsMixin"]
