"""策略实验室面板（从 strategy_lab 拆分）。

``StrategyLabPanel`` 负责参数寻优、前向验证、组合/多腿回测与逐笔/订单流回放面板；
独立窗口与 AI 自动对照寻优对话框仍保留在 ``strategy_lab`` 中。
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .bridge import error_text, run_async
from .strategy_lab_helpers import (
    _MAX_REPLAY_EVENTS,
    _OBJECTIVES,
    _SOURCES,
    _TIMEFRAMES,
    _canonical_hash,
    _compact_json,
    _dict,
    _escape,
    _expand_synthetic_ohlcv,
    _fmt,
    _fmt_time,
    _leg_key,
    _metric_rows,
    _metrics_dict,
    _response_error,
    _set_table,
    apply_best_to_scheme,
)
from .strategy_search import (
    estimate_combination_count,
    extract_search_space,
    factor_search_space_map,
    finite_number as _number,
)

# AIAutoOptimizeDialog 仍保留在 strategy_lab.py；由 strategy_lab 导入完成后注入，避免循环导入。
_AI_AUTO_OPTIMIZE_DIALOG: Optional[Any] = None


class StrategyLabPanel(QWidget):
    """可嵌入策略工坊的策略实验室面板。"""

    schemeApplied = Signal(object)

    def __init__(
        self,
        bridge: Any,
        scheme: Optional[Dict[str, Any]] = None,
        *,
        scheme_id: Optional[str] = None,
        scheme_provider: Optional[Any] = None,
        parent: Optional[QWidget] = None,
        ui: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("strategyLabPanel")
        self._bridge = bridge
        self._ui = ui or {}
        self._c = theme.palette(self._ui)
        self._scheme = copy.deepcopy(scheme) if isinstance(scheme, dict) else {}
        self._scheme_id = str(scheme_id or self._scheme.get("id") or "") or None
        self._scheme_provider = scheme_provider
        self._running = False
        self._saving = False
        self._token = 0
        self._active_kind = ""
        self._results: Dict[str, Dict[str, Any]] = {}
        self._last_payloads: Dict[str, Dict[str, Any]] = {}
        self._portfolio_result_binding: Optional[Dict[str, str]] = None
        self._best_candidate: Optional[Dict[str, Any]] = None
        self._forward_best_candidate: Optional[Dict[str, Any]] = None
        self._portfolio_legs: List[Dict[str, Any]] = []
        self._saved_schemes: List[Dict[str, Any]] = []
        self._replay_events: List[Dict[str, Any]] = []
        self._replay_index = -1
        self._replay_timer = QTimer(self)
        self._replay_timer.timeout.connect(self._on_replay_timer)
        self._build_ui()
        self.setStyleSheet(self._build_qss())
        self._fit_header()
        if self._scheme:
            self._portfolio_legs.append(self._current_leg(self._scheme, 1.0))
        self._render_leg_editor()
        self._refresh_header()
        self.refresh_search_space()
        self.refresh_scheme()
        self._load_saved_schemes_async()
        self._update_actions()

    @property
    def is_running(self) -> bool:
        return bool(self._running or self._saving)

    # ------------------------------------------------------------------ 外观
    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QWidget#strategyLabPanel {{ background: {c['bg']}; }}
        QFrame#strategyLabHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QLabel#strategyLabTitle {{ font-size: 18px; font-weight: 700; color: {c['text']}; }}
        QLabel#strategyLabEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QLabel#strategyLabMeta {{ color: {c['text_secondary']}; font-size: 11px; }}
        QLabel#strategyLabSection {{ color: {c['text']}; font-size: 12px; font-weight: 700; }}
        QLabel#strategyLabHint {{ color: {c['muted']}; font-size: 10px; }}
        QLabel#strategyLabStatus {{ color: {c['muted']}; font-size: 10px; }}
        QFrame#strategyLabCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#strategyLabError {{ background: {c['down_soft']}; border: 1px solid #F1C2C4; border-radius: 4px; }}
        QLabel#strategyLabErrorText {{ color: {c['down']}; font-size: 11px; }}
        QFrame#strategyLabReplay {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QLabel#strategyLabCursor {{ color: {c['accent']}; font-family: "{c['font_mono']}"; font-size: 12px; font-weight: 700; }}
        QLabel#strategyLabEventValue {{ color: {c['text']}; font-family: "{c['font_mono']}"; font-size: 12px; font-weight: 600; }}
        QTabWidget#strategyLabTabs::pane {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; top: -1px; }}
        QTabWidget#strategyLabTabs QTabBar::tab {{ padding: 6px 12px; margin-right: 2px; }}
        QProgressBar#strategyLabBusy {{ background: {c['border_light']}; border: none; min-height: 3px; max-height: 3px; }}
        QProgressBar#strategyLabBusy::chunk {{ background: {c['accent']}; }}
        QScrollArea#strategyLabScroll {{ background: transparent; border: none; }}
        QScrollArea#strategyLabScroll > QWidget > QWidget {{ background: transparent; }}
        QTableWidget {{ min-height: 90px; }}
        """

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        self.busy_bar = QProgressBar(self)
        self.busy_bar.setObjectName("strategyLabBusy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedHeight(3)
        self.busy_bar.hide()
        root.addWidget(self.busy_bar)
        self.error_banner = QFrame(self)
        self.error_banner.setObjectName("strategyLabError")
        error_layout = QHBoxLayout(self.error_banner)
        error_layout.setContentsMargins(10, 6, 10, 6)
        self.error_label = QLabel("", self.error_banner)
        self.error_label.setObjectName("strategyLabErrorText")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        error_layout.addWidget(self.error_label, 1)
        self.error_banner.hide()
        root.addWidget(self.error_banner)

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("strategyLabTabs")
        self.tabs.addTab(self._scroll_page(self._build_optimize_page(), "strategyOptimizePage"), "参数寻优")
        self.tabs.addTab(self._scroll_page(self._build_forward_page(), "strategyForwardPage"), "前向验证")
        self.tabs.addTab(self._scroll_page(self._build_portfolio_page(), "strategyPortfolioPage"), "组合/多腿回测")
        self.tabs.addTab(self._scroll_page(self._build_replay_page(), "strategyReplayPage"), "逐笔/订单流回放")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs, 1)

        footer = QFrame(self)
        footer.setObjectName("strategyLabFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 5, 12, 5)
        self.status_label = QLabel("选择标签页并启动任务；所有寻优/回测均在后台执行。", footer)
        self.status_label.setObjectName("strategyLabStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer_layout.addWidget(self.status_label, 1)
        root.addWidget(footer)

    def _build_header(self) -> QFrame:
        header = QFrame(self)
        header.setObjectName("strategyLabHeader")
        layout = QVBoxLayout(header)
        layout.setContentsMargins(14, 8, 14, 7)
        layout.setSpacing(5)
        self._header_layout = layout
        top = QHBoxLayout()
        top.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eyebrow = QLabel("STRATEGY LAB", header)
        eyebrow.setObjectName("strategyLabEyebrow")
        title = QLabel("策略实验室", header)
        title.setObjectName("strategyLabTitle")
        title.setFont(theme.font(18, bold=True, ui=self._ui))
        titles.addWidget(eyebrow)
        titles.addWidget(title)
        top.addLayout(titles)
        self.scheme_label = QLabel("", header)
        self.scheme_label.setObjectName("strategyLabMeta")
        self.scheme_label.setWordWrap(True)
        self.scheme_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.scheme_label, 1)
        self._header_top = top
        self._header_actions_row = QWidget(header)
        self._header_actions_row.setObjectName("strategyLabActionsRow")
        self._header_actions = QGridLayout(self._header_actions_row)
        self._header_actions.setContentsMargins(0, 0, 0, 0)
        self._header_actions.setHorizontalSpacing(6)
        self._header_actions.setVerticalSpacing(5)
        layout.addWidget(self._header_actions_row)
        self._header_actions_row.hide()
        self._header_compact: Optional[bool] = None
        self._header_action_columns = 0
        action_buttons: List[QPushButton] = []
        self.start_btn = QPushButton("启动参数寻优", header)
        self.start_btn.setObjectName("strategyLabStartBtn")
        self.start_btn.setProperty("variant", "primary")
        self.start_btn.setAutoDefault(False)
        self.start_btn.clicked.connect(self.start_current_task)
        action_buttons.append(self.start_btn)
        self.cancel_btn = QPushButton("取消", header)
        self.cancel_btn.setObjectName("strategyLabCancelBtn")
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self.cancel_task)
        action_buttons.append(self.cancel_btn)
        self.ai_btn = QPushButton("AI 自动对照寻优", header)
        self.ai_btn.setObjectName("strategyLabAiAutoBtn")
        self.ai_btn.setAutoDefault(False)
        self.ai_btn.clicked.connect(self._open_ai_auto)
        action_buttons.append(self.ai_btn)
        self.apply_btn = QPushButton("应用最佳参数", header)
        self.apply_btn.setObjectName("strategyLabApplyBestBtn")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.clicked.connect(self._apply_best)
        action_buttons.append(self.apply_btn)
        self.save_portfolio_btn = QPushButton("保存组合", header)
        self.save_portfolio_btn.setObjectName("strategyLabSavePortfolioBtn")
        self.save_portfolio_btn.setAutoDefault(False)
        self.save_portfolio_btn.clicked.connect(self._save_portfolio)
        action_buttons.append(self.save_portfolio_btn)
        self._header_action_buttons = action_buttons
        layout.addLayout(top)
        return header

    def _fit_header(self) -> None:
        if not hasattr(self, "_header_action_buttons"):
            return
        compact = self.width() < 780
        columns = (3 if self.width() < 620 else 5) if compact else 0
        if compact == self._header_compact and columns == self._header_action_columns:
            return
        self._header_compact = compact
        self._header_action_columns = columns
        for button in self._header_action_buttons:
            self._header_top.removeWidget(button)
            self._header_actions.removeWidget(button)
        if compact:
            for index, button in enumerate(self._header_action_buttons):
                self._header_actions.addWidget(button, index // columns, index % columns)
            for column in range(5):
                self._header_actions.setColumnStretch(column, 1 if column < columns else 0)
            self._header_actions_row.show()
        else:
            for button in self._header_action_buttons:
                self._header_top.addWidget(button)
            self._header_actions_row.hide()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_header()

    def _scroll_page(self, content: QWidget, object_name: str) -> QScrollArea:
        content.setObjectName(object_name)
        scroll = QScrollArea(self)
        scroll.setObjectName("strategyLabScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(content)
        return scroll

    def _card(self, parent: QWidget, title: str = "") -> Tuple[QFrame, QVBoxLayout]:
        card = QFrame(parent)
        card.setObjectName("strategyLabCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(5)
        if title:
            label = QLabel(title, card)
            label.setObjectName("strategyLabSection")
            layout.addWidget(label)
        return card, layout

    def _table(self, parent: QWidget, object_name: str, headers: Sequence[str], widths: Sequence[int]) -> QTableWidget:
        table = QTableWidget(parent)
        table.setObjectName(object_name)
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(list(headers))
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setMinimumHeight(90)
        table.setMaximumHeight(260)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for index, width in enumerate(widths):
            table.setColumnWidth(index, width)
        return table

    def _spin(self, parent: QWidget, object_name: str, minimum: float, maximum: float, value: float, *, integer: bool = False, decimals: int = 2) -> QWidget:
        spin = QSpinBox(parent) if integer else QDoubleSpinBox(parent)
        spin.setObjectName(object_name)
        if integer:
            spin.setRange(int(minimum), int(maximum))
        else:
            spin.setRange(minimum, maximum)
            spin.setDecimals(decimals)
        spin.setValue(value)
        return spin

    def _combo(self, parent: QWidget, object_name: str, items: Iterable[Tuple[str, str]], current: str = "") -> QComboBox:
        combo = QComboBox(parent)
        combo.setObjectName(object_name)
        for value, label in items:
            combo.addItem(label, value)
        index = combo.findData(current)
        if index >= 0:
            combo.setCurrentIndex(index)
        return combo

    # ------------------------------------------------------------------ 页面
    def _build_optimize_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 9, 10, 10)
        layout.setSpacing(7)
        intro = QLabel("从因子的 min / max / step 寻优空间生成候选；超过 max_trials 时由后端随机采样/自动截断。", page)
        intro.setObjectName("strategyLabHint")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        controls_card, controls = self._card(page, "寻优设置")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        self.objective_combo = self._combo(controls_card, "strategyObjectiveCombo", _OBJECTIVES, "total_return_pct")
        self.max_trials_spin = self._spin(controls_card, "strategyMaxTrialsSpin", 1, 200, 50, integer=True)
        self.train_ratio_spin = self._spin(controls_card, "strategyTrainRatioSpin", 0.1, 0.95, 0.7, decimals=2)
        self.forward_cb = QCheckBox("同时执行前向验证", controls_card)
        self.forward_cb.setObjectName("strategyForwardEnabledCb")
        self.timeframe_combo = self._combo(controls_card, "strategyTimeframeCombo", [(item, item) for item in _TIMEFRAMES], "15m")
        self.bars_spin = self._spin(controls_card, "strategyBarsSpin", 100, 16000, 1200, integer=True)
        self.source_combo = self._combo(controls_card, "strategySourceCombo", _SOURCES, "auto")
        for row, col, label, widget in (
            (0, 0, "优化目标", self.objective_combo),
            (0, 2, "最大试验数", self.max_trials_spin),
            (0, 4, "训练占比", self.train_ratio_spin),
            (1, 0, "周期", self.timeframe_combo),
            (1, 2, "K 线数", self.bars_spin),
            (1, 4, "数据源", self.source_combo),
        ):
            cap = QLabel(label, controls_card)
            cap.setObjectName("strategyLabHint")
            grid.addWidget(cap, row, col)
            grid.addWidget(widget, row, col + 1)
        grid.addWidget(self.forward_cb, 2, 0, 1, 3)
        self.search_estimate_label = QLabel("", controls_card)
        self.search_estimate_label.setObjectName("strategyLabHint")
        self.search_estimate_label.setWordWrap(True)
        grid.addWidget(self.search_estimate_label, 2, 3, 1, 3)
        controls.addLayout(grid)
        layout.addWidget(controls_card)

        space_card, space_layout = self._card(page, "当前寻优空间")
        self.search_space_table = self._table(space_card, "strategySearchSpaceTable", ["因子", "参数", "最小", "最大", "步长", "候选数"], [120, 110, 80, 80, 80, 70])
        space_layout.addWidget(self.search_space_table)
        layout.addWidget(space_card)

        trials_card, trials_layout = self._card(page, "试验结果 trials")
        self.trials_table = self._table(trials_card, "strategyTrialsTable", ["#", "参数", "收益%", "回撤%", "Sharpe", "盈利因子", "交易数"], [42, 330, 75, 75, 75, 85, 65])
        trials_layout.addWidget(self.trials_table)
        layout.addWidget(trials_card)

        best_card, best_layout = self._card(page, "最佳候选 best")
        self.best_table = self._table(best_card, "strategyBestTable", ["指标", "数值"], [180, 520])
        best_layout.addWidget(self.best_table)
        layout.addWidget(best_card)
        layout.addStretch(1)
        return page

    def _build_forward_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 9, 10, 10)
        layout.setSpacing(7)
        intro = QLabel("训练集挑选候选，样本外区间只做评估；forward.trials 固定展示训练集前 5 名。", page)
        intro.setObjectName("strategyLabHint")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        summary_card, summary_layout = self._card(page, "样本外摘要")
        self.forward_summary_label = QLabel("尚未执行前向验证。", summary_card)
        self.forward_summary_label.setObjectName("strategyLabMeta")
        self.forward_summary_label.setWordWrap(True)
        summary_layout.addWidget(self.forward_summary_label)
        layout.addWidget(summary_card)
        trials_card, trials_layout = self._card(page, "样本外试验 forward.trials")
        self.forward_trials_table = self._table(trials_card, "strategyForwardTrialsTable", ["训练名次", "参数", "收益%", "回撤%", "Sharpe", "盈利因子", "交易数"], [80, 300, 75, 75, 75, 85, 65])
        trials_layout.addWidget(self.forward_trials_table)
        layout.addWidget(trials_card)
        best_card, best_layout = self._card(page, "样本外最佳 forward.best")
        self.forward_best_table = self._table(best_card, "strategyForwardBestTable", ["指标", "数值"], [180, 520])
        best_layout.addWidget(self.forward_best_table)
        layout.addWidget(best_card)
        layout.addStretch(1)
        return page

    def _build_portfolio_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 9, 10, 10)
        layout.setSpacing(7)
        intro = QLabel("各腿按初始资金权重独立回测后汇总；当前版本不支持资金转移式再平衡。", page)
        intro.setObjectName("strategyLabHint")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        controls_card, controls = self._card(page, "组合设置")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        self.initial_balance_spin = self._spin(controls_card, "strategyInitialBalanceSpin", 100, 100_000_000, 100000, decimals=2)
        self.fee_rate_spin = self._spin(controls_card, "strategyFeeRateSpin", 0, 0.01, 0.0005, decimals=6)
        self.slippage_spin = self._spin(controls_card, "strategySlippageSpin", 0, 1000, 1.0, decimals=2)
        self.portfolio_bars_spin = self._spin(controls_card, "strategyPortfolioBarsSpin", 100, 16000, 1200, integer=True)
        self.portfolio_source_combo = self._combo(controls_card, "strategyPortfolioSourceCombo", _SOURCES, "auto")
        self.rebalance_cb = QCheckBox("再平衡（当前后端不支持）", controls_card)
        self.rebalance_cb.setObjectName("strategyRebalanceCb")
        for row, col, label, widget in (
            (0, 0, "初始资金", self.initial_balance_spin),
            (0, 2, "手续费率", self.fee_rate_spin),
            (0, 4, "滑点 bps", self.slippage_spin),
            (1, 0, "K 线数", self.portfolio_bars_spin),
            (1, 2, "数据源", self.portfolio_source_combo),
        ):
            cap = QLabel(label, controls_card)
            cap.setObjectName("strategyLabHint")
            grid.addWidget(cap, row, col)
            grid.addWidget(widget, row, col + 1)
        grid.addWidget(self.rebalance_cb, 1, 4, 1, 2)
        controls.addLayout(grid)
        layout.addWidget(controls_card)

        legs_card, legs_layout = self._card(page, "组合腿（权重可直接编辑）")
        self.legs_table = self._table(legs_card, "strategyLegsTable", ["方案", "权重", "标的", "周期"], [250, 90, 220, 90])
        self.legs_table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.legs_table.setMaximumHeight(180)
        self.legs_table.itemChanged.connect(self._invalidate_portfolio_binding)
        for widget in (self.initial_balance_spin, self.fee_rate_spin, self.slippage_spin, self.portfolio_bars_spin):
            widget.valueChanged.connect(self._invalidate_portfolio_binding)
        self.portfolio_source_combo.currentIndexChanged.connect(self._invalidate_portfolio_binding)
        self.rebalance_cb.toggled.connect(self._invalidate_portfolio_binding)
        legs_layout.addWidget(self.legs_table)
        actions = QHBoxLayout()
        self.add_current_leg_btn = QPushButton("添加当前方案", legs_card)
        self.add_current_leg_btn.setObjectName("strategyAddCurrentLegBtn")
        self.add_current_leg_btn.clicked.connect(self._add_current_leg)
        actions.addWidget(self.add_current_leg_btn)
        self.saved_scheme_combo = QComboBox(legs_card)
        self.saved_scheme_combo.setObjectName("strategySavedSchemeCombo")
        self.saved_scheme_combo.setMinimumWidth(180)
        actions.addWidget(self.saved_scheme_combo, 1)
        self.add_saved_leg_btn = QPushButton("添加已保存方案", legs_card)
        self.add_saved_leg_btn.setObjectName("strategyAddSavedLegBtn")
        self.add_saved_leg_btn.clicked.connect(self._add_saved_leg)
        actions.addWidget(self.add_saved_leg_btn)
        self.remove_leg_btn = QPushButton("移除所选", legs_card)
        self.remove_leg_btn.setObjectName("strategyRemoveLegBtn")
        self.remove_leg_btn.clicked.connect(self._remove_selected_leg)
        actions.addWidget(self.remove_leg_btn)
        legs_layout.addLayout(actions)
        layout.addWidget(legs_card)

        summary_card, summary_layout = self._card(page, "组合结果 portfolio")
        self.portfolio_summary_label = QLabel("尚未运行组合回测。", summary_card)
        self.portfolio_summary_label.setObjectName("strategyLabMeta")
        self.portfolio_summary_label.setWordWrap(True)
        summary_layout.addWidget(self.portfolio_summary_label)
        layout.addWidget(summary_card)
        result_card, result_layout = self._card(page, "各腿结果 legs")
        self.portfolio_legs_table = self._table(result_card, "strategyPortfolioLegsTable", ["方案", "权重", "分配资金", "收益%", "回撤%", "Sharpe", "交易数", "胜率%"], [150, 65, 90, 75, 75, 70, 65, 70])
        result_layout.addWidget(self.portfolio_legs_table)
        layout.addWidget(result_card)
        correlation_card, correlation_layout = self._card(page, "收益相关矩阵")
        self.correlation_table = self._table(correlation_card, "strategyCorrelationTable", ["方案"], [150])
        correlation_layout.addWidget(self.correlation_table)
        layout.addWidget(correlation_card)
        layout.addStretch(1)
        return page

    def _build_replay_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 9, 10, 10)
        layout.setSpacing(7)
        intro = QLabel("后端一次回测后，在已加载事件上纯 UI 播放/单步回放；无 events 时展示明确标注的合成 OHLC 事件。", page)
        intro.setObjectName("strategyLabHint")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        controls_card, controls = self._card(page, "回放设置")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        self.event_source_combo = self._combo(controls_card, "strategyEventSourceCombo", (("synthetic", "合成事件"), ("provided", "自定义事件 JSON"), ("live", "实时/缓存逐笔")), "synthetic")
        self.replay_symbol_edit = QLineEdit(controls_card)
        self.replay_symbol_edit.setObjectName("strategyReplaySymbolEdit")
        self.replay_symbol_edit.setText(str((self._scheme.get("symbols") or ["BTC-USDT-SWAP"])[0]))
        self.replay_timeframe_combo = self._combo(controls_card, "strategyReplayTimeframeCombo", [(item, item) for item in _TIMEFRAMES], "15m")
        self.replay_bars_spin = self._spin(controls_card, "strategyReplayBarsSpin", 100, 16000, 1200, integer=True)
        self.replay_balance_spin = self._spin(controls_card, "strategyReplayBalanceSpin", 100, 100_000_000, 100000, decimals=2)
        self.replay_fee_spin = self._spin(controls_card, "strategyReplayFeeSpin", 0, 0.01, 0.0005, decimals=6)
        self.replay_slippage_spin = self._spin(controls_card, "strategyReplaySlippageSpin", 0, 1000, 1.0, decimals=2)
        self.replay_position_spin = self._spin(controls_card, "strategyReplayPositionSpin", 0.01, 1.0, 0.1, decimals=2)
        self.replay_leverage_spin = self._spin(controls_card, "strategyReplayLeverageSpin", 1, 100, 3, integer=True)
        self.replay_source_combo = self._combo(controls_card, "strategyReplaySourceCombo", _SOURCES, "auto")
        for row, col, label, widget in (
            (0, 0, "事件源", self.event_source_combo),
            (0, 2, "标的", self.replay_symbol_edit),
            (0, 4, "周期", self.replay_timeframe_combo),
            (1, 0, "K 线数", self.replay_bars_spin),
            (1, 2, "初始资金", self.replay_balance_spin),
            (1, 4, "手续费率", self.replay_fee_spin),
            (2, 0, "滑点 bps", self.replay_slippage_spin),
            (2, 2, "仓位比例 (0.01=1%)", self.replay_position_spin),
            (2, 4, "杠杆", self.replay_leverage_spin),
            (3, 0, "数据源", self.replay_source_combo),
        ):
            cap = QLabel(label, controls_card)
            cap.setObjectName("strategyLabHint")
            grid.addWidget(cap, row, col)
            grid.addWidget(widget, row, col + 1)
        controls.addLayout(grid)
        event_row = QHBoxLayout()
        event_row.addWidget(QLabel("事件 JSON（可选）", controls_card))
        self.replay_events_edit = QPlainTextEdit(controls_card)
        self.replay_events_edit.setObjectName("strategyReplayEventsEdit")
        self.replay_events_edit.setPlaceholderText('[{"time": 1700000000000, "price": 68000, "qty": 0.2, "side": "buy"}]')
        self.replay_events_edit.setFixedHeight(58)
        event_row.addWidget(self.replay_events_edit, 1)
        self.replay_load_events_btn = QPushButton("载入事件文件", controls_card)
        self.replay_load_events_btn.setObjectName("strategyReplayLoadEventsBtn")
        self.replay_load_events_btn.clicked.connect(self._load_replay_events_file)
        event_row.addWidget(self.replay_load_events_btn)
        controls.addLayout(event_row)
        layout.addWidget(controls_card)

        summary_card, summary_layout = self._card(page, "回放结果")
        self.replay_summary_label = QLabel("尚未运行逐笔/订单流回放。", summary_card)
        self.replay_summary_label.setObjectName("strategyLabMeta")
        self.replay_summary_label.setWordWrap(True)
        summary_layout.addWidget(self.replay_summary_label)
        layout.addWidget(summary_card)

        replay_card = QFrame(page)
        replay_card.setObjectName("strategyLabReplay")
        replay_layout = QVBoxLayout(replay_card)
        replay_layout.setContentsMargins(10, 8, 10, 8)
        replay_layout.setSpacing(6)
        control_row = QHBoxLayout()
        self.replay_first_btn = QPushButton("回到开头", replay_card)
        self.replay_first_btn.setObjectName("strategyReplayFirstBtn")
        self.replay_first_btn.clicked.connect(lambda: self._step_replay(-len(self._replay_events)))
        control_row.addWidget(self.replay_first_btn)
        self.replay_prev_btn = QPushButton("上一步", replay_card)
        self.replay_prev_btn.setObjectName("strategyReplayPrevBtn")
        self.replay_prev_btn.clicked.connect(lambda: self._step_replay(-1))
        control_row.addWidget(self.replay_prev_btn)
        self.replay_play_btn = QPushButton("播放", replay_card)
        self.replay_play_btn.setObjectName("strategyReplayPlayBtn")
        self.replay_play_btn.setProperty("variant", "primary")
        self.replay_play_btn.clicked.connect(self._toggle_replay_play)
        control_row.addWidget(self.replay_play_btn)
        self.replay_next_btn = QPushButton("下一步", replay_card)
        self.replay_next_btn.setObjectName("strategyReplayNextBtn")
        self.replay_next_btn.clicked.connect(lambda: self._step_replay(1))
        control_row.addWidget(self.replay_next_btn)
        control_row.addWidget(QLabel("速度", replay_card))
        self.replay_speed_combo = QComboBox(replay_card)
        self.replay_speed_combo.setObjectName("strategyReplaySpeedCombo")
        for speed in (0.25, 0.5, 1.0, 2.0, 4.0, 8.0):
            self.replay_speed_combo.addItem("%gx" % speed, speed)
        self.replay_speed_combo.setCurrentIndex(self.replay_speed_combo.findData(1.0))
        self.replay_speed_combo.currentIndexChanged.connect(self._on_replay_speed_changed)
        control_row.addWidget(self.replay_speed_combo)
        control_row.addStretch(1)
        self.replay_cursor_label = QLabel("0 / 0", replay_card)
        self.replay_cursor_label.setObjectName("strategyLabCursor")
        control_row.addWidget(self.replay_cursor_label)
        replay_layout.addLayout(control_row)
        self.replay_slider = QSlider(Qt.Orientation.Horizontal, replay_card)
        self.replay_slider.setObjectName("strategyReplayCursorSlider")
        self.replay_slider.setRange(0, 0)
        self.replay_slider.setValue(0)
        self.replay_slider.valueChanged.connect(self._on_replay_slider_changed)
        replay_layout.addWidget(self.replay_slider)
        event_grid = QGridLayout()
        event_grid.setHorizontalSpacing(14)
        event_grid.setVerticalSpacing(4)
        self.replay_event_labels: Dict[str, QLabel] = {}
        for index, (key, caption) in enumerate((("time", "时间"), ("price", "价格"), ("buy_qty", "买入量"), ("sell_qty", "卖出量"), ("delta", "Delta"), ("equity", "权益"))):
            cap = QLabel(caption, replay_card)
            cap.setObjectName("strategyLabHint")
            value = QLabel("—", replay_card)
            value.setObjectName("strategyLabEventValue")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            event_grid.addWidget(cap, index // 3, (index % 3) * 2)
            event_grid.addWidget(value, index // 3, (index % 3) * 2 + 1)
            self.replay_event_labels[key] = value
        replay_layout.addLayout(event_grid)
        self.replay_orderflow_label = QLabel("订单流：—", replay_card)
        self.replay_orderflow_label.setObjectName("strategyLabHint")
        self.replay_orderflow_label.setWordWrap(True)
        replay_layout.addWidget(self.replay_orderflow_label)
        layout.addWidget(replay_card)

        trades_card, trades_layout = self._card(page, "闭合交易 trades")
        self.replay_trades_table = self._table(trades_card, "strategyReplayTradesTable", ["ID", "方向", "入场", "出场", "入场价", "出场价", "数量", "净盈亏", "收益%", "原因"], [55, 60, 130, 130, 85, 85, 70, 85, 70, 100])
        trades_layout.addWidget(self.replay_trades_table)
        layout.addWidget(trades_card)
        fills_card, fills_layout = self._card(page, "逐笔成交 fills")
        self.replay_fills_table = self._table(fills_card, "strategyReplayFillsTable", ["ID", "时间", "动作", "方向", "数量", "成交价", "费用", "余额", "权益", "原因"], [55, 130, 100, 55, 70, 85, 70, 85, 85, 100])
        fills_layout.addWidget(self.replay_fills_table)
        layout.addWidget(fills_card)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------ 方案 / 空间
    def _current_leg(self, scheme: Dict[str, Any], weight: float) -> Dict[str, Any]:
        return {
            "name": str(scheme.get("name") or scheme.get("id") or "当前方案"),
            "scheme": copy.deepcopy(scheme),
            "scheme_id": str(scheme.get("id") or "") or None,
            "weight": float(weight),
            "symbols": copy.deepcopy(scheme.get("symbols") or []),
            "timeframe": str(scheme.get("timeframe") or "15m"),
            "_current": True,
        }

    def set_scheme(self, scheme: Dict[str, Any], scheme_id: Optional[str] = None) -> None:
        self._scheme = copy.deepcopy(scheme) if isinstance(scheme, dict) else {}
        self._scheme_id = str(scheme_id or self._scheme.get("id") or "") or None
        if self._scheme:
            if not self._portfolio_legs:
                self._portfolio_legs.append(self._current_leg(self._scheme, 1.0))
            elif self._portfolio_legs[0].get("_current"):
                weight = self._portfolio_legs[0].get("weight", 1.0)
                try:
                    item = self.legs_table.item(0, 1)
                    if item is not None:
                        weight = float(item.text())
                except (TypeError, ValueError):
                    pass
                self._portfolio_legs[0] = self._current_leg(self._scheme, float(weight))
            self._render_leg_editor()
        self._refresh_header()
        self.refresh_search_space()

    def refresh_scheme(self) -> Dict[str, Any]:
        if callable(self._scheme_provider):
            try:
                value = self._scheme_provider()
                if isinstance(value, dict):
                    self.set_scheme(value)
            except Exception:
                pass
        return copy.deepcopy(self._scheme)

    def _refresh_header(self) -> None:
        scheme = self._scheme if isinstance(self._scheme, dict) else {}
        name = str(scheme.get("name") or "未命名方案")
        sid = str(scheme.get("id") or "—")
        factors = [factor for factor in (scheme.get("factors") or []) if isinstance(factor, dict)]
        self.scheme_label.setText("当前方案：<b>%s</b> · ID %s · %d 个因子" % (_escape(name), _escape(sid), len(factors)))

    def refresh_search_space(self) -> None:
        entries, warnings = extract_search_space(self._scheme)
        rows: List[List[Any]] = []
        source_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for factor in self._scheme.get("factors") or []:
            if not isinstance(factor, dict):
                continue
            factor_id = str(factor.get("id") or "")
            for param, spec in factor_search_space_map(factor).items():
                source_by_key[(factor_id, param)] = spec
        for entry in entries:
            factor_id, param = str(entry["factor_id"]), str(entry["param"])
            spec = source_by_key.get((factor_id, param), {})
            rows.append([factor_id, param, _fmt(spec.get("min")), _fmt(spec.get("max")), _fmt(spec.get("step")), len(entry["values"])])
        _set_table(self.search_space_table, ["因子", "参数", "最小", "最大", "步长", "候选数"], rows, [120, 110, 80, 80, 80, 70])
        combinations = estimate_combination_count(entries)
        limit = int(self.max_trials_spin.value())
        if not entries:
            text = "尚未配置寻优空间：请在「策略工坊 → 因子编辑器」中为数值参数勾选「加入寻优空间」。"
        elif combinations > limit:
            text = "预计组合 %s 个，超过 max_trials=%d；后端将随机采样/自动截断。" % (format(combinations, ","), limit)
        else:
            text = "预计组合 %s 个；max_trials=%d。" % (format(combinations, ","), limit)
        if warnings:
            text += " 提示：" + "；".join(warnings[:3])
        self.search_estimate_label.setText(text)
        self.search_estimate_label.setToolTip(text)

    def _load_saved_schemes_async(self) -> None:
        getter = getattr(self._bridge, "schemes", None)
        if not callable(getter):
            return

        def work() -> List[Dict[str, Any]]:
            raw = getter()
            if isinstance(raw, dict):
                raw = raw.get("schemes")
            return [dict(item) for item in (raw or []) if isinstance(item, dict)] if isinstance(raw, list) else []

        def ok(rows: List[Dict[str, Any]]) -> None:
            self._saved_schemes = rows
            self.saved_scheme_combo.clear()
            self.saved_scheme_combo.addItem("选择已保存方案…", "")
            for item in rows:
                self.saved_scheme_combo.addItem(str(item.get("name") or item.get("id") or "未命名"), str(item.get("id") or ""))

        run_async(work, on_ok=ok, owner=self)

    # ------------------------------------------------------------------ Payload
    def _source_payload_value(self, combo: QComboBox) -> Optional[str]:
        value = str(combo.currentData() or "auto")
        return None if value == "auto" else value

    def build_optimize_payload(self, *, forward: bool = False) -> Dict[str, Any]:
        scheme = self.refresh_scheme()
        if not scheme:
            raise ValueError("当前没有可寻优的方案草稿")
        entries, _warnings = extract_search_space(scheme)
        if not entries:
            raise ValueError("寻优空间为空：请先在因子编辑器中为数值参数勾选「加入寻优空间」")
        payload: Dict[str, Any] = {
            "scheme": copy.deepcopy(scheme),
            "search_space": entries,
            "objective": str(self.objective_combo.currentData() or "total_return_pct"),
            "max_trials": int(self.max_trials_spin.value()),
            "train_ratio": float(self.train_ratio_spin.value()),
            "forward": bool(forward),
            "timeframe": str(self.timeframe_combo.currentData() or "15m"),
            "bars": int(self.bars_spin.value()),
            "symbols": copy.deepcopy(scheme.get("symbols") or []),
        }
        if self._scheme_id:
            payload["scheme_id"] = self._scheme_id
        source = self._source_payload_value(self.source_combo)
        if source:
            payload["source"] = source
        return payload

    def build_portfolio_payload(self) -> Dict[str, Any]:
        self._sync_leg_weights_from_table()
        if not self._portfolio_legs:
            raise ValueError("请至少添加一个组合腿")
        legs: List[Dict[str, Any]] = []
        for leg in self._portfolio_legs:
            try:
                weight = float(leg.get("weight") or 0)
            except (TypeError, ValueError):
                raise ValueError("组合腿权重必须是数字")
            if weight <= 0:
                raise ValueError("组合腿权重必须大于 0")
            item: Dict[str, Any] = {"weight": weight}
            if isinstance(leg.get("scheme"), dict) and leg["scheme"]:
                item["scheme"] = copy.deepcopy(leg["scheme"])
            elif leg.get("scheme_id"):
                item["scheme_id"] = str(leg["scheme_id"])
            else:
                raise ValueError("组合腿缺少方案")
            if leg.get("symbols"):
                item["symbols"] = copy.deepcopy(leg["symbols"])
            if leg.get("timeframe"):
                item["timeframe"] = str(leg["timeframe"])
            legs.append(item)
        payload: Dict[str, Any] = {
            "legs": legs,
            "initial_balance": float(self.initial_balance_spin.value()),
            "fee_rate": float(self.fee_rate_spin.value()),
            "slippage_bps": float(self.slippage_spin.value()),
            "bars": int(self.portfolio_bars_spin.value()),
            "rebalance": bool(self.rebalance_cb.isChecked()),
        }
        source = self._source_payload_value(self.portfolio_source_combo)
        if source:
            payload["source"] = source
        return payload

    def build_replay_payload(self) -> Dict[str, Any]:
        scheme = self.refresh_scheme()
        if not scheme:
            raise ValueError("当前没有可回放的方案草稿")
        event_source = str(self.event_source_combo.currentData() or "synthetic")
        payload: Dict[str, Any] = {
            "scheme": copy.deepcopy(scheme),
            "event_source": event_source,
            "symbol": self.replay_symbol_edit.text().strip() or str((scheme.get("symbols") or ["BTC-USDT-SWAP"])[0]),
            "timeframe": str(self.replay_timeframe_combo.currentData() or "15m"),
            "bars": int(self.replay_bars_spin.value()),
            "initial_balance": float(self.replay_balance_spin.value()),
            "fee_rate": float(self.replay_fee_spin.value()),
            "slippage_bps": float(self.replay_slippage_spin.value()),
            # The spin box is a ratio (0.01–1.0); the backend contract is a
            # percentage (1–100), matching normal backtest configuration.
            "position_size_pct": float(self.replay_position_spin.value()) * 100.0,
            "leverage": int(self.replay_leverage_spin.value()),
            "synthetic_if_empty": event_source == "synthetic",
        }
        if self._scheme_id:
            payload["scheme_id"] = self._scheme_id
        source = self._source_payload_value(self.replay_source_combo)
        if source:
            payload["source"] = source
        text = self.replay_events_edit.toPlainText().strip()
        if text:
            try:
                events = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError("事件 JSON 解析失败：第 %d 行第 %d 列 %s" % (exc.lineno, exc.colno, exc.msg))
            if not isinstance(events, list) or not all(isinstance(item, dict) for item in events):
                raise ValueError("事件 JSON 必须为对象数组")
            payload["events"] = events
            payload["event_source"] = "provided"
        return payload

    # ------------------------------------------------------------------ 异步任务
    def start_current_task(self) -> None:
        if self.is_running:
            return
        index = int(self.tabs.currentIndex())
        try:
            if index == 0:
                payload = self.build_optimize_payload(forward=bool(self.forward_cb.isChecked()))
                self._start_task("optimize", "optimize_strategy", payload, self._handle_optimize_result)
            elif index == 1:
                payload = self.build_optimize_payload(forward=True)
                self._start_task("forward", "forward_validate_strategy", payload, self._handle_forward_result)
            elif index == 2:
                payload = self.build_portfolio_payload()
                self._start_task("portfolio", "run_portfolio_backtest", payload, self._handle_portfolio_result)
            else:
                payload = self.build_replay_payload()
                self._start_replay_task(payload)
        except ValueError as exc:
            self._show_error(str(exc))
        except Exception as exc:
            message, _info = error_text(exc)
            self._show_error(message or "无法启动任务")

    def _start_replay_task(self, payload: Dict[str, Any]) -> None:
        """合成回放后端需要 OHLCV 数组；先异步取 K 线，再启动回放。"""
        if str(payload.get("event_source") or "") != "synthetic":
            self._start_task("replay", "run_event_replay", payload, self._handle_replay_result)
            return
        getter = getattr(self._bridge, "klines", None)
        if not callable(getter):
            self._show_error("当前版本不支持获取合成回放 K 线（bridge.klines 不可用）")
            return
        self._running = True
        self._active_kind = "replay_prepare"
        self._token += 1
        token = self._token
        self._clear_error()
        self._update_actions()
        self._set_status("正在后台准备合成回放 K 线…", "accent")

        def work() -> Dict[str, Any]:
            response = getter(str(payload.get("symbol") or ""), str(payload.get("timeframe") or "15m"), int(payload.get("bars") or 1200))
            if isinstance(response, dict):
                rows = response.get("klines") or response.get("data")
            else:
                rows = response
            if not isinstance(rows, list) or not rows or not all(isinstance(item, dict) for item in rows):
                raise ValueError("未获取到可用于合成回放的 OHLCV K 线")
            prepared = copy.deepcopy(payload)
            prepared["bars"] = rows
            return prepared

        def ok(prepared: Dict[str, Any]) -> None:
            if token != self._token:
                return
            self._start_task("replay", "run_event_replay", prepared, self._handle_replay_result)

        def err(message: str, _info: Dict[str, Any]) -> None:
            if token != self._token:
                return
            self._running = False
            self._active_kind = ""
            self._update_actions()
            self._show_error("准备合成回放 K 线失败：" + str(message))

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _start_task(self, kind: str, method_name: str, payload: Dict[str, Any], on_success: Any) -> None:
        method = getattr(self._bridge, method_name, None)
        if not callable(method):
            self._show_error("当前版本不支持此能力（bridge.%s 不可用）" % method_name)
            return
        self._running = True
        self._active_kind = kind
        self._token += 1
        token = self._token
        self._last_payloads[kind] = copy.deepcopy(payload)
        if kind == "portfolio":
            self._portfolio_result_binding = None
        self._clear_error()
        self._update_actions()
        self._set_status("正在后台执行%s…" % {"optimize": "参数寻优", "forward": "前向验证", "portfolio": "组合回测", "replay": "逐笔/订单流回放"}.get(kind, "任务"), "accent")

        def work() -> Any:
            return method(copy.deepcopy(payload))

        def ok(response: Any) -> None:
            if token != self._token:
                return
            self._running = False
            self._active_kind = ""
            self._update_actions()
            error = _response_error(response)
            if error:
                self._show_error(error)
                return
            if not isinstance(response, dict):
                self._show_error("后端返回格式异常（非对象）")
                return
            self._results[kind] = response
            on_success(response)

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._token:
                return
            self._running = False
            self._active_kind = ""
            self._update_actions()
            self._show_error(str(message or "任务执行失败"))

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def cancel_task(self) -> None:
        if not self._running:
            return
        self._token += 1
        self._running = False
        self._active_kind = ""
        self.busy_bar.hide()
        self._update_actions()
        self._set_status("已取消 UI 等待；后台任务可能继续运行，其返回结果将被忽略。", "warn")

    def _update_actions(self) -> None:
        running = bool(self._running or self._saving)
        self.busy_bar.setVisible(self._running)
        self.start_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(self._running)
        self.ai_btn.setEnabled(not running)
        self.apply_btn.setEnabled((not running) and (self._best_candidate is not None or self._forward_best_candidate is not None))
        self.save_portfolio_btn.setEnabled((not running) and self._portfolio_result_binding is not None)
        self.tabs.setEnabled(not running)
        labels = ("启动参数寻优", "启动前向验证", "启动组合回测", "启动逐笔回放")
        index = int(self.tabs.currentIndex()) if hasattr(self, "tabs") else 0
        self.start_btn.setText(labels[index] if 0 <= index < len(labels) else "启动任务")

    def _on_tab_changed(self, _index: int) -> None:
        self._update_actions()

    def _set_status(self, text: str, tone: str = "muted") -> None:
        color = {"accent": self._c["accent"], "error": self._c["down"], "warn": self._c["warning"], "success": self._c["up"]}.get(tone, self._c["muted"])
        self.status_label.setText(str(text))
        self.status_label.setToolTip(str(text))
        self.status_label.setStyleSheet("color: %s; font-size: 10px;" % color)

    def _show_error(self, text: str) -> None:
        self.error_label.setText(str(text or "任务执行失败"))
        self.error_banner.show()
        self._set_status(str(text or "任务执行失败"), "error")

    def _clear_error(self) -> None:
        self.error_label.setText("")
        self.error_banner.hide()

    # ------------------------------------------------------------------ 结果展示
    def _handle_optimize_result(self, result: Dict[str, Any]) -> None:
        trials = [item for item in (result.get("trials") or []) if isinstance(item, dict)]
        self._populate_trials(self.trials_table, trials)
        best = _dict(result.get("best"))
        self._populate_best(self.best_table, best)
        self._best_candidate = best or None
        if isinstance(result.get("forward"), dict):
            self._populate_forward(result["forward"])
        self._update_actions()
        self._set_status("参数寻优完成：%d 个候选，最佳 %s。" % (len(trials), _fmt(_metrics_dict(best).get("total_return_pct"), "%")), "success")

    def _handle_forward_result(self, result: Dict[str, Any]) -> None:
        trials = [item for item in (result.get("trials") or []) if isinstance(item, dict)]
        if trials:
            self._populate_trials(self.trials_table, trials)
        forward = _dict(result.get("forward"))
        self._populate_forward(forward)
        best = _dict(forward.get("best")) or _dict(result.get("best"))
        self._populate_best(self.forward_best_table, best)
        self._best_candidate = best or None
        self._update_actions()
        self._set_status("前向验证完成：样本外最佳 %s。" % _fmt(_metrics_dict(best).get("total_return_pct"), "%"), "success")

    def _populate_trials(self, table: QTableWidget, trials: Sequence[Dict[str, Any]]) -> None:
        rows: List[List[Any]] = []
        for index, trial in enumerate(trials[:200], start=1):
            metrics = _metrics_dict(trial)
            rows.append([index, _compact_json(trial.get("params") or {}, 420), _fmt(metrics.get("total_return_pct")), _fmt(metrics.get("max_drawdown_pct")), _fmt(metrics.get("sharpe")), _fmt(metrics.get("profit_factor")), _fmt(metrics.get("total_trades"))])
        _set_table(table, [table.horizontalHeaderItem(index).text() if table.horizontalHeaderItem(index) else "" for index in range(table.columnCount())], rows)

    def _populate_best(self, table: QTableWidget, best: Dict[str, Any]) -> None:
        _set_table(table, ["指标", "数值"], _metric_rows(best, include_params=True, params=best.get("params")), [180, 520])

    def _populate_forward(self, forward: Dict[str, Any]) -> None:
        trials = [item for item in (forward.get("trials") or []) if isinstance(item, dict)]
        rows: List[List[Any]] = []
        for trial in trials:
            metrics = _metrics_dict(trial)
            rows.append([trial.get("train_rank", "—"), _compact_json(trial.get("params") or {}, 380), _fmt(metrics.get("total_return_pct")), _fmt(metrics.get("max_drawdown_pct")), _fmt(metrics.get("sharpe")), _fmt(metrics.get("profit_factor")), _fmt(metrics.get("total_trades"))])
        _set_table(self.forward_trials_table, ["训练名次", "参数", "收益%", "回撤%", "Sharpe", "盈利因子", "交易数"], rows, [80, 300, 75, 75, 75, 85, 65])
        best = _dict(forward.get("best"))
        self._forward_best_candidate = best or None
        self._populate_best(self.forward_best_table, best)
        robustness = _dict(forward.get("robustness"))
        split = _fmt_time(forward.get("split_time"))
        robust_value = robustness.get("robust")
        robust_text = "—" if robust_value is None else str(robust_value)
        text = "切分时间：%s · 样本外候选：%d · 稳健：%s" % (split, len(trials), robust_text)
        details = []
        for key, label in (("forward_rank", "样本外名次"), ("degradation_pct", "退化幅度"), ("profitable_trials", "盈利候选"), ("evaluated_trials", "评估候选")):
            if key in robustness:
                details.append("%s %s" % (label, _fmt(robustness.get(key))))
        if details:
            text += " · " + " · ".join(details)
        self.forward_summary_label.setText(text)

    def _handle_portfolio_result(self, result: Dict[str, Any]) -> None:
        payload = self._last_payloads.get("portfolio")
        if isinstance(payload, dict):
            self._portfolio_result_binding = {
                "payload_sha256": _canonical_hash(payload),
                "result_sha256": _canonical_hash(result),
            }
        else:
            self._portfolio_result_binding = None
        legs = [item for item in (result.get("legs") or []) if isinstance(item, dict)]
        rows: List[List[Any]] = []
        for leg in legs:
            metrics = _metrics_dict(leg)
            rows.append([leg.get("name") or leg.get("scheme_id") or "—", _fmt(leg.get("weight")), _fmt(leg.get("allocation")), _fmt(metrics.get("total_return_pct")), _fmt(metrics.get("max_drawdown_pct")), _fmt(metrics.get("sharpe")), _fmt(metrics.get("total_trades")), _fmt(metrics.get("win_rate_pct"))])
        _set_table(self.portfolio_legs_table, ["方案", "权重", "分配资金", "收益%", "回撤%", "Sharpe", "交易数", "胜率%"], rows, [150, 65, 90, 75, 75, 70, 65, 70])
        portfolio = _dict(result.get("portfolio"))
        metrics = _metrics_dict(portfolio)
        self.portfolio_summary_label.setText("组合收益 %s · 最大回撤 %s · Sharpe %s · 交易 %s 笔" % (_fmt(metrics.get("total_return_pct"), "%"), _fmt(metrics.get("max_drawdown_pct"), "%"), _fmt(metrics.get("sharpe")), _fmt(metrics.get("trade_count") or metrics.get("total_trades"))))
        correlation = portfolio.get("correlation")
        if isinstance(correlation, list):
            headers = ["方案"] + [str(leg.get("name") or index + 1) for index, leg in enumerate(legs)]
            corr_rows = [[str(leg.get("name") or index + 1)] + [_fmt(value) for value in row] for index, (leg, row) in enumerate(zip(legs, correlation)) if isinstance(row, list)]
            _set_table(self.correlation_table, headers, corr_rows, [130] * len(headers))
        else:
            _set_table(self.correlation_table, ["方案"], [], [150])
        self._update_actions()
        self._set_status("组合回测完成：%d 条腿，组合收益 %s。" % (len(legs), _fmt(metrics.get("total_return_pct"), "%")), "success")

    def _handle_replay_result(self, result: Dict[str, Any]) -> None:
        metrics = _metrics_dict(result)
        orderflow = _dict(result.get("orderflow"))
        mode = str(result.get("mode") or "—")
        self.replay_summary_label.setText("模式 %s · 事件 %s · 聚合 K 线 %s · 收益 %s · 回撤 %s · 交易 %s 笔" % (mode, _fmt(result.get("event_count")), _fmt(result.get("bars")), _fmt(metrics.get("total_return_pct"), "%"), _fmt(metrics.get("max_drawdown_pct"), "%"), _fmt(metrics.get("total_trades"))))
        self.replay_orderflow_label.setText("订单流：买入 %s · 卖出 %s · Delta %s · 平均价差 %s bps · 未知方向量 %s" % (_fmt(orderflow.get("buy_volume")), _fmt(orderflow.get("sell_volume")), _fmt(orderflow.get("delta")), _fmt(orderflow.get("spread_bps_avg") or orderflow.get("spread_avg")), _fmt(orderflow.get("unknown_side_volume"))))
        trades = [item for item in (result.get("trades") or []) if isinstance(item, dict)]
        trade_rows = [[item.get("id"), item.get("side"), _fmt_time(item.get("entry_time")), _fmt_time(item.get("exit_time")), _fmt(item.get("entry_price")), _fmt(item.get("exit_price")), _fmt(item.get("qty")), _fmt(item.get("pnl")), _fmt(item.get("pnl_pct")), item.get("exit_reason")] for item in trades]
        _set_table(self.replay_trades_table, ["ID", "方向", "入场", "出场", "入场价", "出场价", "数量", "净盈亏", "收益%", "原因"], trade_rows, [55, 60, 130, 130, 85, 85, 70, 85, 70, 100])
        fills = [item for item in (result.get("fills") or []) if isinstance(item, dict)]
        fill_rows = [[item.get("id"), _fmt_time(item.get("time")), item.get("action"), item.get("side"), _fmt(item.get("qty")), _fmt(item.get("price")), _fmt(item.get("fee")), _fmt(item.get("balance_after")), _fmt(item.get("equity_after")), item.get("reason")] for item in fills]
        _set_table(self.replay_fills_table, ["ID", "时间", "动作", "方向", "数量", "成交价", "费用", "余额", "权益", "原因"], fill_rows, [55, 130, 100, 55, 70, 85, 70, 85, 85, 100])
        self._load_replay_events(result, self._last_payloads.get("replay") or {})
        self._set_status("逐笔/订单流回放完成：%d 个事件，可使用播放/单步控制。" % len(self._replay_events), "success")

    # ------------------------------------------------------------------ 组合腿
    def _invalidate_portfolio_binding(self, *_args: Any) -> None:
        self._portfolio_result_binding = None
        if hasattr(self, "save_portfolio_btn"):
            self.save_portfolio_btn.setEnabled(False)

    def _render_leg_editor(self) -> None:
        self.legs_table.setRowCount(len(self._portfolio_legs))
        self.legs_table.setColumnCount(4)
        for row, leg in enumerate(self._portfolio_legs):
            values = [leg.get("name") or leg.get("scheme_id") or "—", _fmt(leg.get("weight")), ", ".join(str(item) for item in (leg.get("symbols") or [])), leg.get("timeframe") or "—"]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if col == 1:
                    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable)
                else:
                    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                self.legs_table.setItem(row, col, item)
        self.legs_table.resizeColumnsToContents()

    def _add_current_leg(self) -> None:
        scheme = self.refresh_scheme()
        if not scheme:
            self._show_error("当前没有可添加的方案")
            return
        leg = self._current_leg(scheme, 1.0)
        key = _leg_key(leg)
        if key and any(_leg_key(existing) == key for existing in self._portfolio_legs):
            self._show_error("该方案已在组合腿中，请勿重复添加")
            return
        self._portfolio_legs.append(leg)
        self._invalidate_portfolio_binding()
        self._render_leg_editor()

    def _add_saved_leg(self) -> None:
        sid = str(self.saved_scheme_combo.currentData() or "")
        scheme = next((item for item in self._saved_schemes if str(item.get("id") or "") == sid), None)
        if not scheme:
            self._show_error("请先选择已保存方案")
            return
        leg = {"name": str(scheme.get("name") or sid), "scheme_id": sid, "weight": 1.0, "symbols": copy.deepcopy(scheme.get("symbols") or []), "timeframe": str(scheme.get("timeframe") or "15m")}
        key = _leg_key(leg)
        if key and any(_leg_key(existing) == key for existing in self._portfolio_legs):
            self._show_error("该方案已在组合腿中，请勿重复添加")
            return
        self._portfolio_legs.append(leg)
        self._invalidate_portfolio_binding()
        self._render_leg_editor()

    def _remove_selected_leg(self) -> None:
        row = int(self.legs_table.currentRow())
        if row < 0 or row >= len(self._portfolio_legs):
            return
        self._portfolio_legs.pop(row)
        self._invalidate_portfolio_binding()
        self._render_leg_editor()

    def _sync_leg_weights_from_table(self) -> None:
        for row in range(min(len(self._portfolio_legs), self.legs_table.rowCount())):
            item = self.legs_table.item(row, 1)
            if item is not None:
                try:
                    self._portfolio_legs[row]["weight"] = float(item.text())
                except (TypeError, ValueError):
                    pass

    # ------------------------------------------------------------------ 最佳参数 / 保存 / AI
    def _apply_best(self) -> None:
        candidate = self._forward_best_candidate if int(self.tabs.currentIndex()) == 1 else self._best_candidate
        if not isinstance(candidate, dict):
            candidate = self._best_candidate
        if not isinstance(candidate, dict):
            return
        scheme = apply_best_to_scheme(self.refresh_scheme(), candidate)
        if scheme is None:
            self._show_error("最佳候选缺少可应用的 params / scheme")
            return
        self.schemeApplied.emit(scheme)
        self._set_status("最佳参数已应用到当前草稿；请检查后保存。", "success")

    def _save_portfolio(self) -> None:
        result = self._results.get("portfolio")
        if not isinstance(result, dict):
            self._show_error("尚未运行组合回测，无法保存组合")
            return
        binding = self._portfolio_result_binding
        if not isinstance(binding, dict):
            self._show_error("组合配置或结果已变更，请重新运行组合回测后再保存")
            return
        try:
            payload = self.build_portfolio_payload()
        except ValueError as exc:
            self._show_error(str(exc))
            return
        if _canonical_hash(payload) != binding.get("payload_sha256"):
            self._show_error("组合配置已变更，请重新运行组合回测后再保存")
            return
        if _canonical_hash(result) != binding.get("result_sha256"):
            self._show_error("组合结果已变更，请重新运行组合回测后再保存")
            return
        default = Path.cwd() / "strategy_portfolio.json"
        path, _selected = QFileDialog.getSaveFileName(self, "保存组合", str(default), "JSON 文件 (*.json);;所有文件 (*)")
        if not path:
            return
        if not str(path).lower().endswith(".json"):
            path += ".json"
        wrapper = {
            "format": "tradingflow.strategy_portfolio.v1",
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "payload_sha256": binding["payload_sha256"],
            "result_sha256": binding["result_sha256"],
            "payload": payload,
            "result": result,
        }
        self._saving = True
        self._update_actions()

        def work() -> str:
            Path(path).write_text(json.dumps(wrapper, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return str(path)

        def ok(saved_path: str) -> None:
            self._saving = False
            self._update_actions()
            self._set_status("组合已保存：%s" % saved_path, "success")

        def err(message: str, _info: Dict[str, Any]) -> None:
            self._saving = False
            self._update_actions()
            self._show_error("保存组合失败：" + str(message))

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _open_ai_auto(self) -> None:
        if self.is_running:
            return
        try:
            payload = self.build_optimize_payload(forward=False)
        except ValueError as exc:
            self._show_error(str(exc))
            return
        dialog_cls = _AI_AUTO_OPTIMIZE_DIALOG
        if dialog_cls is None:
            raise RuntimeError("AIAutoOptimizeDialog 尚未注册；请通过 tradingflow.native.strategy_lab 使用策略实验室")
        dlg = dialog_cls(bridge=self._bridge, scheme=payload["scheme"], scheme_id=self._scheme_id, search_space=payload["search_space"], objective=payload["objective"], max_trials=payload["max_trials"], timeframe=payload["timeframe"], bars=payload["bars"], source=payload.get("source"), parent=self, ui=self._ui)
        dlg.exec()
        if isinstance(dlg.applied_scheme, dict):
            self.schemeApplied.emit(dlg.applied_scheme)

    # ------------------------------------------------------------------ 纯 UI 回放
    def _load_replay_events(self, result: Dict[str, Any], payload: Dict[str, Any]) -> None:
        raw_events = result.get("events")
        if not isinstance(raw_events, list):
            raw_events = _dict(result.get("orderflow")).get("events")
        synthetic = (
            str(result.get("mode") or "").lower() == "synthetic"
            or str(result.get("source") or "").lower() == "synthetic"
            or str(result.get("event_source") or "").lower() == "synthetic"
        )
        if (not isinstance(raw_events, list) or not raw_events) and synthetic:
            # Compatibility fallback for older backends: expand the exact same
            # OHLCV input with the backend's deterministic four-tick rule.  If
            # the input is unavailable, leave the player empty rather than
            # inventing a sine-wave price series.
            raw_events = _expand_synthetic_ohlcv(payload.get("bars"), str(payload.get("timeframe") or "15m"))
        if not isinstance(raw_events, list):
            raw_events = []
        events: List[Dict[str, Any]] = []
        for index, item in enumerate(raw_events[:_MAX_REPLAY_EVENTS]):
            if not isinstance(item, dict):
                continue
            side = str(item.get("side") or "").lower()
            qty = _number(item.get("qty"))
            if qty is None:
                qty = _number(item.get("size"))
            if qty is None:
                qty = _number(item.get("volume"))
            qty = qty if qty is not None else 0.0
            event = copy.deepcopy(item)
            event.update({
                "time": item.get("time"),
                "price": _number(item.get("price")),
                "qty": qty,
                "side": side,
                "kind": item.get("kind") or "trade",
                "bid": _number(item.get("bid")),
                "ask": _number(item.get("ask")),
                "bid_qty": _number(item.get("bid_qty")) if item.get("bid_qty") is not None else (_number(item.get("bid_size")) or 0.0),
                "ask_qty": _number(item.get("ask_qty")) if item.get("ask_qty") is not None else (_number(item.get("ask_size")) or 0.0),
                "index": index,
            })
            events.append(event)
        fills_by_index: Dict[int, List[Dict[str, Any]]] = {}
        for fill in result.get("fills") or []:
            if not isinstance(fill, dict):
                continue
            try:
                fills_by_index.setdefault(int(fill.get("event_index")), []).append(fill)
            except (TypeError, ValueError):
                continue
        equity_curve = result.get("equity_curve") if isinstance(result.get("equity_curve"), list) else []
        curve_index = 0
        for index, event in enumerate(events):
            event_fills = fills_by_index.get(int(event.get("index", index)), [])
            event["fills"] = event_fills
            fill = event_fills[-1] if event_fills else {}
            event["equity"] = _number(fill.get("equity_after"))
            if event["equity"] is None:
                event["equity"] = _number(fill.get("balance_after"))
            event_time = _number(event.get("time"))
            while curve_index + 1 < len(equity_curve) and event_time is not None:
                next_time = _number(_dict(equity_curve[curve_index + 1]).get("time"))
                if next_time is None or next_time > event_time:
                    break
                curve_index += 1
            if event["equity"] is None and equity_curve:
                event["equity"] = _number(_dict(equity_curve[curve_index]).get("equity"))
        self._replay_events = events
        self._replay_synthetic = synthetic
        self._replay_index = 0 if events else -1
        self.replay_slider.setRange(0, max(0, len(events) - 1))
        self.replay_slider.setValue(self._replay_index)
        self._update_replay_view()
        if not events:
            message = "后端未返回可播放的 normalized events；已禁止伪造价格曲线"
            self.replay_summary_label.setText(self.replay_summary_label.text() + " · " + message)
        elif synthetic:
            self.replay_summary_label.setText(self.replay_summary_label.text() + " · 合成 OHLC 回放（后端 normalized events）")

    def _toggle_replay_play(self) -> None:
        if not self._replay_events:
            return
        if self._replay_timer.isActive():
            self._replay_timer.stop()
            self.replay_play_btn.setText("播放")
            return
        if self._replay_index >= len(self._replay_events) - 1:
            self._replay_index = 0
        self._replay_timer.start(self._replay_interval())
        self.replay_play_btn.setText("暂停")

    def _replay_interval(self) -> int:
        speed = _number(self.replay_speed_combo.currentData()) or 1.0
        return max(50, int(600 / max(0.25, speed)))

    def _on_replay_speed_changed(self, _index: int) -> None:
        if self._replay_timer.isActive():
            self._replay_timer.start(self._replay_interval())

    def _on_replay_timer(self) -> None:
        if not self._replay_events:
            self._replay_timer.stop()
            self.replay_play_btn.setText("播放")
            return
        if self._replay_index >= len(self._replay_events) - 1:
            self._replay_timer.stop()
            self.replay_play_btn.setText("播放")
            return
        self._replay_index += 1
        self.replay_slider.setValue(self._replay_index)
        self._update_replay_view()

    def _step_replay(self, delta: int) -> None:
        self._replay_timer.stop()
        self.replay_play_btn.setText("播放")
        if not self._replay_events:
            return
        self._replay_index = max(0, min(len(self._replay_events) - 1, self._replay_index + int(delta)))
        self.replay_slider.setValue(self._replay_index)
        self._update_replay_view()

    def _on_replay_slider_changed(self, value: int) -> None:
        if not self._replay_events:
            return
        self._replay_index = max(0, min(len(self._replay_events) - 1, int(value)))
        self._update_replay_view()

    def _update_replay_view(self) -> None:
        total = len(self._replay_events)
        self.replay_cursor_label.setText("%d / %d" % (self._replay_index + 1 if total else 0, total))
        for button in (self.replay_first_btn, self.replay_prev_btn, self.replay_play_btn, self.replay_next_btn, self.replay_slider):
            button.setEnabled(bool(total))
        if not total or self._replay_index < 0:
            for label in self.replay_event_labels.values():
                label.setText("—")
            return
        event = self._replay_events[self._replay_index]
        side = str(event.get("side") or "").lower()
        buy_qty = float(event.get("qty") or 0) if side == "buy" else float(event.get("bid_qty") or 0)
        sell_qty = float(event.get("qty") or 0) if side == "sell" else float(event.get("ask_qty") or 0)
        values = {
            "time": _fmt_time(event.get("time")),
            "price": _fmt(event.get("price")),
            "buy_qty": _fmt(buy_qty),
            "sell_qty": _fmt(sell_qty),
            "delta": _fmt(buy_qty - sell_qty),
            "equity": _fmt(event.get("equity")),
        }
        for key, value in values.items():
            self.replay_event_labels[key].setText(value)

    def _load_replay_events_file(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(self, "载入回放事件", str(Path.cwd()), "JSON 文件 (*.json);;所有文件 (*)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except Exception as exc:
            self._show_error("读取事件文件失败：" + str(exc))
            return
        if not isinstance(data, list):
            self._show_error("事件文件顶层必须是 JSON 数组")
            return
        self.replay_events_edit.setPlainText(json.dumps(data, ensure_ascii=False, indent=2))
        self.event_source_combo.setCurrentIndex(self.event_source_combo.findData("provided"))

    def shutdown(self) -> None:
        self._replay_timer.stop()
        if self._running:
            self._token += 1
            self._running = False
        self._update_actions()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._replay_timer.stop()
        if hasattr(self, "replay_play_btn"):
            self.replay_play_btn.setText("播放")
        super().hideEvent(event)
