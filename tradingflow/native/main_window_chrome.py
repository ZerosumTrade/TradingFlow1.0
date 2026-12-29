"""MainWindow 窗口外框构建 mixin（自 ``main_window.py`` 拆出）。

包含顶部栏、面板菜单、主图工具栏、底部状态栏及分隔线构建方法。
本模块不导入 ``main_window``，避免循环依赖；``MainWindow`` 继承本 mixin，
所有 ``self.*`` 属性名、signal 连接、objectName、文案与布局数值保持不变。
"""
from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from . import theme as _theme
from .chart_grid import CHART_TIMEFRAMES
from .chart_toolbar import _ChartToolbar
from .widgets import (
    BrandMark,
    Segmented,
    StatusDot,
    ToggleSwitch,
    display_symbol,
    make_badge,
    make_button,
    make_label,
    palette,
    shorten,
)

TIMEFRAMES: Sequence[str] = CHART_TIMEFRAMES


class MainWindowChromeMixin:
    """窗口外框（顶栏 / 面板菜单 / 主图工具栏 / 底栏）构建逻辑。"""

    def _build_topbar(self) -> QFrame:
        p = palette(self.ui)
        bar = QFrame()
        bar.setObjectName("topBar")
        bar.setProperty("role", "topbar")
        bar.setFixedHeight(54)
        bar.setStyleSheet(
            """
QFrame#topBar { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 %(panel)s, stop:1 %(panel_alt)s);
                border: none; border-bottom: 1px solid %(toolbar_border)s; }
QFrame#envPill { background: %(panel)s; border: 1px solid %(border_light)s; border-radius: 13px; }
""" % p
        )
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 0, 12, 0)
        h.setSpacing(7)

        # ---- 品牌
        mark = BrandMark(30, self.ui)
        h.addWidget(mark, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_col = QVBoxLayout()
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.setSpacing(0)
        brand_line = QHBoxLayout()
        brand_line.setContentsMargins(0, 0, 0, 0)
        brand_line.setSpacing(4)
        b1 = make_label("TRADINGFLOW", None, size=15, bold=True, ui=self.ui)
        b1.setStyleSheet("color: %s; letter-spacing: 1.2px;" % p["accent"])
        b2 = make_label("量化终端", None, size=15, bold=True, ui=self.ui)
        b2.setStyleSheet("color: %s;" % p["text"])
        brand_line.addWidget(b1)
        brand_line.addWidget(b2)
        brand_line.addStretch(1)
        brand_col.addLayout(brand_line)
        sub = make_label("QUANT TERMINAL", "muted", size=8, bold=True, ui=self.ui)
        sub.setStyleSheet("color: %s; letter-spacing: 1.6px;" % p["muted"])
        brand_col.addWidget(sub)
        h.addLayout(brand_col)
        h.addSpacing(3)
        h.addWidget(self._vsep(24))
        h.addSpacing(3)

        # ---- 模式切换
        self.mode_seg = Segmented(
            [("live", "实盘模式"), ("backtest", "回测模式")],
            variant="segment",
            ui=self.ui,
            spacing=0,
            tooltips={
                "live": "实盘模式：连接交易适配器（PAPER 模拟盘 / OKX）；可武装并下单",
            "backtest": "回测模式：回测数据源（默认 OKX 实盘同步）+ 回测，不产生实盘委托",
            },
        )
        self.mode_seg.changed.connect(self._request_mode)
        for _k, btn in self.mode_seg.buttons.items():
            btn.setMinimumWidth(76)
            btn.setMinimumHeight(28)
        h.addWidget(self.mode_seg)

        # ---- 环境 / 连接点 / 时钟
        pill = QFrame()
        pill.setObjectName("envPill")
        self.env_pill = pill
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(8, 3, 10, 3)
        pl.setSpacing(5)
        self.env_dot = StatusDot(p["up"], 7)
        pl.addWidget(self.env_dot)
        self.env_label = make_label("—", "secondary", size=11, bold=True, ui=self.ui)
        pl.addWidget(self.env_label)
        self.clock_label = make_label("--:--:--", "muted", size=9, mono=True, ui=self.ui)
        self.clock_label.setToolTip("本机时间（顶部时钟）；数据更新时间见右下状态栏")
        pl.addWidget(self.clock_label)
        h.addWidget(pill)
        h.addStretch(1)

        # ---- 自动交易
        self.auto_label = make_label("自动交易", "secondary", size=10, ui=self.ui)
        h.addWidget(self.auto_label)
        self.auto_switch = ToggleSwitch(self.ui)
        self.auto_switch.setAccessibleName("自动交易开关")
        self.auto_switch.toggled.connect(self._on_auto_toggled)
        h.addWidget(self.auto_switch)
        h.addSpacing(4)

        # ---- 实盘总开关
        self.arm_btn = QPushButton("实盘总开关 · 未武装")
        self.arm_btn.setObjectName("armBtn")
        self.arm_btn.setCheckable(True)
        self.arm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.arm_btn.setMinimumWidth(150)
        self.arm_btn.setFixedHeight(30)
        self.arm_btn.setFont(_theme.font(11, True, False, self.ui))
        self.arm_btn.setStyleSheet(
            """
QPushButton#armBtn { background: %(panel_alt)s; color: %(text_secondary)s; border: 1px solid %(border)s;
                     border-radius: 3px; padding: 4px 10px; font-weight: 600; }
QPushButton#armBtn:hover { border-color: %(accent)s; color: %(text)s; background: %(hover)s; }
QPushButton#armBtn:pressed { background: %(accent_soft)s; }
QPushButton#armBtn:checked { background: %(down)s; color: %(panel)s; border: 1px solid %(down)s; }
QPushButton#armBtn:checked:hover { background: %(sell)s; border-color: %(sell)s; color: %(panel)s; }
QPushButton#armBtn:disabled { background: %(window)s; color: %(muted)s; border-color: %(border_light)s; }
""" % p
        )
        self.arm_btn.clicked.connect(self._on_arm_clicked)
        h.addWidget(self.arm_btn)

        # ---- 面板 / 设置 / 帮助
        self.panel_btn = make_button("面板 ▾", variant="tool", tooltip="面板开关：行情观察 / 交易侧栏 / 底部面板")
        self.panel_btn.clicked.connect(self._show_panel_menu)
        self.settings_btn = make_button("设置", variant="tool", tooltip="设置（S）")
        self.settings_btn.clicked.connect(lambda: self._open_settings(0))
        self.help_btn = make_button("帮助", variant="tool", tooltip="帮助与快捷键（F1）")
        self.help_btn.clicked.connect(self._open_help)
        h.addWidget(self.panel_btn)
        h.addWidget(self.settings_btn)
        h.addWidget(self.help_btn)

        self._build_panel_menu()
        self.topbar = bar
        return bar

    def _build_panel_menu(self) -> None:
        menu = QMenu(self)
        for name, text in (("watchlist", "行情观察"), ("order", "交易侧栏"), ("dock", "底部面板")):
            act = QAction(text, self)
            act.setCheckable(True)
            act.setChecked(True)
            act.triggered.connect(lambda checked=False, n=name: self._on_panel_action(n, checked))
            menu.addAction(act)
            self._panel_actions[name] = act
        menu.addSeparator()
        reset = QAction("重置面板布局", self)
        reset.triggered.connect(lambda _checked=False: self._reset_panel_layout())
        menu.addAction(reset)
        self._panel_menu = menu

    def _build_chart_toolbar(self) -> _ChartToolbar:
        p = palette(self.ui)
        tb = _ChartToolbar(self.ui)
        tb.setStyleSheet(
            """
QFrame#chartToolbar { background: %(panel)s; border: none; border-bottom: 1px solid %(border_light)s; }
QFrame#chartToolbar QPushButton[variant="segment"] { padding: 3px 5px; min-height: 18px; font-size: 11px; }
QFrame#chartToolbar QPushButton[variant="tool"] { padding: 3px 4px; font-size: 11px; }
""" % p
        )
        lay = QHBoxLayout(tb)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(3)
        self._tb_layout = lay

        meta = self._symbol_map.get(self.symbol) or {}
        self.tb_symbol = make_label(shorten(display_symbol(self.symbol, meta) or "—", 16), "secondary", size=13, bold=True, mono=True, ui=self.ui)
        self.tb_type = make_badge("永续", "badge-blue")
        self.tb_only = make_badge("仅行情", "badge-warn")
        self.tb_only.setFont(_theme.font(8, True, False, self.ui))
        self.tb_only.setToolTip("仅行情品种：可查看 K 线 / 深度图，不支持下单（当前仅支持 USDT 线性永续）")
        self.tb_only.setVisible(False)
        self.tb_source = make_badge("PAPER", "badge-blue")
        lay.addWidget(self.tb_symbol)
        lay.addWidget(self.tb_type)
        lay.addWidget(self.tb_only)
        lay.addWidget(self.tb_source)
        self._tb_sep1 = self._vsep(18)
        lay.addWidget(self._tb_sep1)

        self.tf_seg = Segmented(
            [(tf, tf) for tf in TIMEFRAMES],
            variant="segment",
            ui=self.ui,
            spacing=0,
            tooltips={tf: "切换周期：%s（回测标记按匹配周期显示）" % tf for tf in TIMEFRAMES},
        )
        self.tf_seg.changed.connect(self._on_timeframe_changed)
        self.tf_seg.set_value(self.timeframe)
        lay.addWidget(self.tf_seg)
        self._tb_sep2 = self._vsep(18)
        lay.addWidget(self._tb_sep2)

        self.view_seg = Segmented(
            [("kline", "K线"), ("depth", "深度图")],
            variant="segment",
            ui=self.ui,
            spacing=0,
            tooltips={"kline": "K 线视图：连续缩放 / 平移 / 回测标记", "depth": "实时深度图（D 切换）：OKX 真实盘口 / PAPER 模拟 / 回测模拟盘口并标注"},
        )
        self.view_seg.changed.connect(self._on_view_changed)
        self.view_seg.set_value("kline")
        lay.addWidget(self.view_seg)
        lay.addSpacing(0)

        self.ma_btn = make_button("MA", variant="tool", tooltip="均线叠加（MA 5 / 10 / 20）", checkable=True)
        self.vol_btn = make_button("成交量", variant="tool", tooltip="成交量副图", checkable=True)
        self.vol_overlay_btn = make_button("量叠", variant="tool", tooltip="成交量叠加主图（50% 不透明）", checkable=True)
        self.grid_btn = make_button("网格", variant="tool", tooltip="浅灰虚线网格", checkable=True)
        for b in (self.ma_btn, self.vol_btn, self.vol_overlay_btn, self.grid_btn):
            b.setFont(_theme.font(10, False, False, self.ui))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            lay.addWidget(b)
        self.ma_btn.clicked.connect(lambda checked=False: self._on_overlay_clicked("show_ma", checked))
        self.vol_btn.clicked.connect(lambda checked=False: self._on_overlay_clicked("show_volume", checked))
        self.vol_overlay_btn.clicked.connect(lambda checked=False: self._on_overlay_clicked("volume_overlay", checked))
        self.grid_btn.clicked.connect(lambda checked=False: self._on_overlay_clicked("show_grid", checked))

        # v4.2：K 线倒放（逆序回放；回测模式可同时开启）
        self.replay_btn = make_button(
            "倒放",
            variant="tool",
            tooltip="K 线倒放：从最新 K 线逐步向历史回退（暂停/单步/调速/退出在图内浮层）；回测模式可同时开启",
            checkable=True,
        )
        self.replay_btn.setObjectName("chartReplayBtn")
        self.replay_btn.setFont(_theme.font(10, False, False, self.ui))
        self.replay_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.replay_btn.clicked.connect(self._on_replay_clicked)
        lay.addWidget(self.replay_btn)

        # v4.3：全部历史 K 线（读取 API 提供的全部历史；首次可能较慢）
        self.all_history_btn = make_button(
            "全部历史",
            variant="tool",
            tooltip="加载 API 提供的全部历史 K 线（OKX 可回溯至上市；15m 约 25 万根，首次可能需数分钟，已缓存；加载期间暂停自动刷新）",
            checkable=True,
        )
        self.all_history_btn.setObjectName("chartAllHistoryBtn")
        self.all_history_btn.setFont(_theme.font(10, False, False, self.ui))
        self.all_history_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.all_history_btn.clicked.connect(self._on_all_history_clicked)
        lay.addWidget(self.all_history_btn)

        self.reset_btn = make_button("重置视图", variant="tool", tooltip="重置图表视图（R）：恢复默认缩放 / 平移 / 纵向偏移")
        self.reset_btn.setFont(_theme.font(10, False, False, self.ui))
        self.reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.reset_btn.clicked.connect(self._on_reset_view_clicked)
        lay.addWidget(self.reset_btn)
        self.popout_chart_btn = make_button("⧉", variant="tool", tooltip="在独立窗口打开行情图表（当前标的与周期）")
        self.popout_chart_btn.setFixedSize(24, 24)
        self.popout_chart_btn.setFont(_theme.font(11, False, False, self.ui))
        self.popout_chart_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.popout_chart_btn.clicked.connect(lambda: self._on_popout_requested("chart"))
        lay.addWidget(self.popout_chart_btn)
        lay.addStretch(1)
        self.chart_status = make_label("等待数据", "muted", size=9, mono=True, ui=self.ui)
        self.chart_status.setToolTip("图表数据更新状态")
        lay.addWidget(self.chart_status)  # type: ignore[arg-type]
        # v3：K 线画布右上角「指标」按钮（最右，1366 / 1180 紧凑模式下仍可见）
        self.indicator_btn = make_button(
            "⚙ 指标",
            variant="tool",
            tooltip="指标设置：MA / EMA / BOLL / MACD / RSI / KDJ / ATR",
            min_height=24,
        )
        self.indicator_btn.setObjectName("indicatorBtn")
        self.indicator_btn.setFont(_theme.font(10, True, False, self.ui))
        self.indicator_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.indicator_btn.clicked.connect(self._open_indicator_settings)
        lay.addWidget(self.indicator_btn)
        tb.compactChanged.connect(self._apply_toolbar_compact)
        self.chart_toolbar = tb
        return tb

    def _build_footer(self) -> QFrame:
        p = palette(self.ui)
        f = QFrame()
        f.setObjectName("footerBar")
        f.setProperty("role", "footer")
        f.setFixedHeight(26)
        h = QHBoxLayout(f)
        h.setContentsMargins(10, 0, 10, 0)
        h.setSpacing(5)
        self.foot_dot = StatusDot(p["up"], 6)
        h.addWidget(self.foot_dot)
        self.foot_conn = make_label("—", "secondary", size=10, bold=True, ui=self.ui)
        h.addWidget(self.foot_conn)
        h.addWidget(self._foot_sep())
        self.foot_source = make_label("", "muted", size=9, ui=self.ui)
        h.addWidget(self.foot_source)
        h.addWidget(self._foot_sep())
        self.foot_scheme = make_label("", "muted", size=9, ui=self.ui)
        h.addWidget(self.foot_scheme)
        h.addWidget(self._foot_sep())
        self.foot_mode = make_label("", "muted", size=9, ui=self.ui)
        h.addWidget(self.foot_mode)
        h.addWidget(self._foot_sep())
        self.foot_risk = make_label("", "muted", size=9, bold=True, ui=self.ui)
        h.addWidget(self.foot_risk)
        h.addStretch(1)
        self.foot_disclaimer = make_label("仅供研究，不构成投资建议", "muted", size=9, ui=self.ui)
        h.addWidget(self.foot_disclaimer)
        h.addWidget(self._foot_sep())
        self.foot_updated = make_label("更新 —", "muted", size=9, mono=True, ui=self.ui)
        h.addWidget(self.foot_updated)
        h.addSpacing(3)
        self.foot_latency = QLabel("API 延迟 —")
        self.foot_latency.setFont(_theme.font(9, True, True, self.ui))
        self.foot_latency.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.foot_latency.setToolTip("交易所 API 实时延迟（来自快照 api_latency_ms；≤300ms 绿 / ≤800ms 橙 / >800ms 红）")
        self.foot_latency.setStyleSheet(
            "QLabel { color: %s; background: %s; border: 1px solid %s; border-radius: 3px; padding: 1px 6px; }"
            % (palette(self.ui)["muted"], palette(self.ui)["panel_alt"], palette(self.ui)["border_light"])
        )
        h.addWidget(self.foot_latency)
        self.footer = f
        return f

    @staticmethod
    def _vsep(height: int = 20) -> QFrame:
        line = QFrame()
        line.setFixedSize(1, height)
        line.setStyleSheet("background: %s; border: none;" % "#E1E6EC")
        line.setObjectName("tbVsep")
        return line

    def _foot_sep(self) -> QLabel:
        lb = QLabel("·")
        lb.setFont(_theme.font(10, False, False, self.ui))
        lb.setStyleSheet("color: %s; background: transparent;" % palette(self.ui)["border"])
        return lb


__all__ = ["MainWindowChromeMixin"]
