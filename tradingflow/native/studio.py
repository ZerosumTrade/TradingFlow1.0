"""原生「策略工坊」：方案库、因子定义、信号编排、JSON 源码与保存/回测。

功能概览
========
* 左侧方案库：摘要（名称 / ID / 周期 / 因子数 / 最新收益）、当前方案、新建、导入、导出、
  删除（后端保护 active / 最后一个方案）与「设为当前方案」。
* 顶部元信息：名称、ID、周期、启用、描述、标签、标的 chips。
* 主要标签页：
  - 因子定义：卡片列表 + 添加 / 编辑（按指标 schema 动态参数表单）/ 启用 / 删除；
  - 信号逻辑：四组信号（多头入场 / 空头入场 / 平多 / 平空），all / any + 条件行；
    嵌套高级逻辑保留原对象并在视觉页提示到 JSON 源码编辑；
  - JSON 源码：完整方案，可格式化、应用（带行列定位的基本校验），支持高级嵌套。
  - 策略实验室：参数寻优、前向验证、组合/多腿回测、逐笔/订单流回放。
* 保存方案 / 保存并回测：均先调用 ``bridge.validate_scheme``，再异步保存；
  「保存并回测」会 select → set_mode("backtest") → run_backtest，成功后发出
  ``backtested(result, id)``、``activated(id)``、``saved(id)`` 并关闭。
* 所有耗时操作使用 ``run_async``；异步进行时禁用编辑区并显示进度条，避免并发修改。
* 配色/字体全部来自 ``theme``（MT5 Light 白底、蓝色强调、绿涨红跌），无 Web 依赖。
"""
from __future__ import annotations

import copy
import json
import math
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QShortcut,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from ..indicators.custom_formula import CUSTOM_FORMULA_MAX_EXPR_LEN, validate_formula_expr
from .ai_errors import (
    UNCONFIGURED_TEXT as FACTOR_AI_UNCONFIGURED_TEXT,
    ai_elapsed_text as _ai_elapsed_text,
    ai_error_code as _ai_error_code,
    ai_error_text as _ai_error_text,
    ai_generated_at_text as _ai_generated_at_text,
    ai_is_unconfigured as _ai_is_unconfigured,
    redact_sensitive as _redact_sensitive,
)
from .bridge import error_text, run_async
from .studio_ai import AIOptimizeDialog, formula_client_errors, merge_proposal_scheme, validate_proposal_scheme
from .studio_graph import SignalGraphEditor
from .strategy_lab import StrategyLabDialog, StrategyLabPanel
from .strategy_search import (
    MAX_SEARCH_VALUES as _MAX_SEARCH_SPACE_VALUES,
    build_search_space_entry,
    expand_search_space_values as _expand_search_space_values,
    factor_search_space_map as _factor_search_space_map,
    finite_number,
)

__all__ = ["FactorStudioDialog", "FactorEditDialog", "JsonCodeEdit"]


# ---------------------------------------------------------------------------
# 拆分子模块回导：保持 ``tradingflow.native.studio`` 的公开/私有名字兼容
# ---------------------------------------------------------------------------
from .studio_helpers import (
    _dialog_geometry,
    TIMEFRAMES,
    SCHEME_ID_RE,
    FACTOR_ID_RE,
    SIGNAL_KEYS,
    SIGNAL_GROUPS,
    OP_ITEMS,
    OP_LABELS,
    ALL_OPS,
    SIGNAL_LABELS,
    ALL_SIGNAL_KEYS,
    _DEFAULT_SYMBOLS,
    _DRAFT_KEY,
    _MAX_ERRORS,
    _pretty,
    _fmt_param,
    _params_summary,
    FORMULA_KIND,
    FORMULA_AI_EXAMPLES,
    FORMULA_GUIDE_REL,
    FORMULA_RAW_TOKENS,
    FORMULA_OPERATORS,
    FORMULA_FUNCTION_TEMPLATES,
    _is_formula_factor,
    _formula_text,
    _formula_one_line,
    _factor_source,
    _friendly_factor_ai_error,
    _LIBRARY_FACTOR_KEYS,
    _library_entry_factor,
    _factor_definition_errors,
    _factor_core_signature,
    _unique_draft_factor_id,
    _format_library_time,
    _factor_source_display,
    _factor_display,
    _is_leaf,
    _simple_parts,
    _condition_is_simple,
    _count_refs,
    _count_all_refs,
    _clean_factor_refs,
    _remap_factor_refs,
    _extract_errors,
    _errors_from_info,
    _normalized,
    _repolish,
    ElidedLabel,
    _LineNumberArea,
    JsonCodeEdit,
    _fill_factor_combo,
)
from .factor_edit_dialog import FactorEditDialog
from .studio_cards import (
    SchemeCard,
    FactorCard,
    ConditionRow,
    SignalGroupCard,
    FactorLibraryCard,
    FormulaSparkline,
    FactorFormulaLibraryCard,
)


class FactorStudioDialog(QDialog):
    """原生策略工坊：方案库 + 元信息 + 因子/信号/JSON/策略实验室 + 保存并回测。"""

    saved = Signal(str)  # 保存成功（scheme_id）
    activated = Signal(str)  # 已成功调用 bridge.select_scheme 并持久化（scheme_id）
    backtested = Signal(object, str)  # 回测完成（完整 result dict, scheme_id）

    def __init__(self, bridge: Any, scheme_id: Optional[str] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self.setObjectName("factorStudio")
        self.setWindowTitle("策略工坊 · TradingFlow")
        self.setModal(True)
        self._requested_id: Optional[str] = str(scheme_id).strip() if scheme_id else None
        self._ui: Dict[str, Any] = {}
        try:
            self._ui = bridge.get_ui() or {}
        except Exception:
            self._ui = {}
        self._c = theme.palette(self._ui)

        self._schemes: List[Dict[str, Any]] = []
        self._active_scheme_id: Optional[str] = None
        self._indicators: List[Dict[str, Any]] = []
        self._meta_by_id: Dict[str, Dict[str, Any]] = {}
        self._known_symbols: List[str] = list(_DEFAULT_SYMBOLS)
        self._symbol_buttons: Dict[str, QPushButton] = {}

        self._draft: Dict[str, Any] = {}
        self._original: Optional[Dict[str, Any]] = None
        self._editing_id: Optional[str] = None
        self._is_new: bool = False
        self._json_dirty: bool = False
        self._json_syncing: bool = False
        self._syncing: bool = False
        self._busy: bool = False
        self._busy_mode: str = ""
        self._allow_close: bool = False
        self._last_saved_at: Optional[str] = None
        self._last_dir: Optional[str] = None
        self._factor_cards: List[FactorCard] = []
        self._signal_cards: Dict[str, SignalGroupCard] = {}
        self._scheme_cards: Dict[str, SchemeCard] = {}
        self._scheme_items: Dict[str, QListWidgetItem] = {}
        self._advanced_groups: set = set()
        # v4.2 本地因子库
        self._factor_library: List[Dict[str, Any]] = []
        self._library_cards: List[FactorLibraryCard] = []
        self._library_filtered: List[Dict[str, Any]] = []
        self._library_loaded: bool = False
        self._library_error: str = ""
        self._library_tab_index: int = -1
        # v5.0 因子公式 / 社区指标 / 因子公式库
        self._formula_tab_index: int = -1
        self._formula_library: List[Dict[str, Any]] = []
        self._formula_lib_cards: List[FactorFormulaLibraryCard] = []
        self._formula_library_loaded: bool = False
        self._formula_library_error: str = ""
        self._formula_editing_id: Optional[str] = None
        self._community_indicators: List[Dict[str, Any]] = []
        self._community_loaded: bool = False
        self._community_error: str = ""
        self._formula_preview_values: List[Optional[float]] = []
        self._formula_preview_running: bool = False
        self._formula_preview_token: int = 0
        self._formula_validation_state: str = "unknown"  # unknown | valid | invalid
        self._pending_formula_add: Optional[Dict[str, Any]] = None
        self._formula_syncing: bool = False
        # v5.1：从「添加/编辑因子」弹窗进入因子公式页的联动状态
        self._formula_pending_edit_index: Optional[int] = None
        self._formula_pending_return_to_factors: bool = False
        self._strategy_lab_tab_index: int = -1
        self._strategy_lab_panel: Optional[StrategyLabPanel] = None

        # 按屏幕逻辑尺寸夹取；高 DPI 小屏可缩到 860×460，内容区自行滚动/重排。
        width, height, min_w, min_h = _dialog_geometry(1260, 760, 1040, 640)
        min_w = min(min_w, 860)
        min_h = min(min_h, 460)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self._build_ui()
        self.setStyleSheet(self._build_qss())
        self._bootstrap()

    # ------------------------------------------------------------------ 外观
    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QDialog#factorStudio {{ background: {c['bg']}; }}
        QFrame#studioHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QLabel#studioTitle {{ font-size: 20px; font-weight: 700; color: {c['text']}; }}
        QLabel#studioEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QFrame#studioVsep {{ background: {c['border_light']}; border: none; }}
        QFrame#studioSide {{ background: #FFFFFF; border: none; border-right: 1px solid {c['border_light']}; }}
        QFrame#schemeCard {{ background: transparent; border: none; border-bottom: 1px solid {c['border_light']}; border-left: 3px solid transparent; }}
        QFrame#schemeCard[selected="true"] {{ background: {c['accent_soft']}; border-left: 3px solid {c['accent']}; border-bottom: 1px solid {c['border_light']}; }}
        QListWidget#schemeList {{ background: transparent; border: none; outline: 0; }}
        QListWidget#schemeList::item {{ background: transparent; border: none; padding: 0; margin: 0; }}
        QListWidget#schemeList::item:selected, QListWidget#schemeList::item:hover {{ background: transparent; }}
        QFrame#studioMeta {{ background: #FFFFFF; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#studioError {{ background: {c['down_soft']}; border: 1px solid #F1C2C4; border-radius: 4px; }}
        QLabel#errorText {{ color: {c['down']}; }}
        QLabel#fieldLabel {{ color: {c['text_secondary']}; font-size: 11px; }}
        QLineEdit#schemeIdEdit[locked="true"] {{ background: {c['panel_alt']}; color: {c['text_secondary']}; }}
        QTabWidget#studioTabs::pane {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; top: -1px; }}
        QTabWidget#studioTabs QTabBar::tab {{ background: transparent; color: {c['text_secondary']}; border: none; border-bottom: 2px solid transparent; padding: 7px 14px; margin-right: 2px; }}
        QTabWidget#studioTabs QTabBar::tab:hover {{ color: {c['accent']}; background: {c['hover']}; }}
        QTabWidget#studioTabs QTabBar::tab:selected {{ color: {c['accent']}; border-bottom: 2px solid {c['accent']}; font-weight: 700; }}
        QFrame#factorCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#factorCard[disabled="true"] {{ background: {c['panel_alt']}; }}
        QLabel#factorIndex {{ background: {c['accent_soft']}; color: {c['accent']}; border-radius: 13px; font-family: "{c['font_mono']}"; font-size: 11px; font-weight: 700; }}
        QLabel#monoPill {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 3px; color: {c['text_secondary']}; font-family: "{c['font_mono']}"; font-size: 10px; padding: 1px 5px; }}
        QFrame#signalCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#advancedBox {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 3px; }}
        QLabel#advancedNotice {{ color: {c['warning']}; }}
        QPlainTextEdit#advancedPreview {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 3px; color: {c['text_secondary']}; font-family: "{c['font_mono']}"; font-size: 10px; }}
        QFrame#draftCard {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#studioFooter {{ background: {c['toolbar']}; border: none; border-top: 1px solid {c['toolbar_border']}; }}
        QProgressBar#studioBusy {{ background: {c['border_light']}; border: none; border-radius: 0; min-height: 3px; max-height: 3px; }}
        QProgressBar#studioBusy::chunk {{ background: {c['accent']}; border-radius: 0; }}
        QScrollArea {{ background: transparent; border: none; }}
        QScrollArea > QWidget > QWidget {{ background: transparent; }}
        QFrame#emptyBox {{ background: {c['panel_alt']}; border: 1px dashed {c['border']}; border-radius: 4px; }}
        QLabel#emptyHint {{ color: {c['muted']}; font-size: 11px; }}
        QPushButton#studioStrategyLabBtn {{ background: {c['panel']}; color: {c['accent']}; border: 1px solid #B9D4F8; font-weight: 700; padding: 5px 12px; }}
        QPushButton#studioStrategyLabBtn:hover {{ background: {c['accent_soft']}; border-color: {c['accent']}; }}
        QPushButton#studioStrategyLabBtn:disabled {{ background: #F4F6F8; color: #A6AFBB; border-color: #DCE2E9; }}
        QPushButton#studioAiOptimizeBtn {{ background: {c['accent_soft']}; color: {c['accent']}; border: 1px solid #B9D4F8; font-weight: 700; padding: 5px 12px; }}
        QPushButton#studioAiOptimizeBtn:hover {{ background: #D7E8FF; border-color: {c['accent']}; }}
        QPushButton#studioAiOptimizeBtn:disabled {{ background: #F4F6F8; color: #A6AFBB; border-color: #DCE2E9; }}
        QFrame#factorLibraryCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#factorLibraryCard[in_scheme="true"] {{ background: #F5F9FF; border-color: #C9DDF6; }}
        QPushButton#libraryAddBtn:disabled {{ background: {c['panel_alt']}; color: {c['muted']}; border: 1px solid {c['border_light']}; }}
        QFrame#factorFormulaCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#formulaPreviewCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#formulaTokenCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QPushButton[compact="true"] {{ padding: 1px 4px; min-height: 16px; max-height: 16px; font-size: 10px; }}
        QPushButton[formulaAction="true"] {{ padding: 2px 8px; min-height: 18px; max-height: 18px; }}
        QPushButton#formulaCommunityBtn {{ text-align: left; }}
        QLabel#formulaSectionTitle {{ font-size: 11px; font-weight: 700; color: {c['text_secondary']}; }}
        QLabel#formulaMuted {{ font-size: 10px; color: {c['muted']}; }}
        QLabel#formulaFeedback {{ font-size: 10px; }}
        QSplitter#studioMainSplitter, QSplitter#formulaSplitter {{ background: transparent; }}
        QSplitter#studioMainSplitter::handle, QSplitter#formulaSplitter::handle {{ background: {c['border_light']}; }}
        QSplitter#studioMainSplitter::handle:hover, QSplitter#formulaSplitter::handle:hover {{ background: {c['accent']}; }}
        """

    def _field_label(self, text: str) -> QLabel:
        label = QLabel(text, self)
        label.setObjectName("fieldLabel")
        label.setFont(theme.font(11, ui=self._ui))
        label.setFixedWidth(44)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return label

    # ------------------------------------------------------------------ UI 组装
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        body = QWidget(self)
        body.setObjectName("studioBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        self.sidebar = self._build_sidebar()
        self.editor_area = self._build_editor()
        self.editor_area.installEventFilter(self)
        # v5.1：左侧方案库 ↔ 右侧编辑区 可拖动调整比例
        self.studio_main_splitter = QSplitter(Qt.Orientation.Horizontal, body)
        self.studio_main_splitter.setObjectName("studioMainSplitter")
        self.studio_main_splitter.setHandleWidth(6)
        self.studio_main_splitter.setChildrenCollapsible(False)
        self.studio_main_splitter.addWidget(self.sidebar)
        self.studio_main_splitter.addWidget(self.editor_area)
        self.studio_main_splitter.setStretchFactor(0, 0)
        self.studio_main_splitter.setStretchFactor(1, 1)
        self.studio_main_splitter.setSizes([286, 1100])
        bl.addWidget(self.studio_main_splitter, 1)
        root.addWidget(body, 1)
        root.addWidget(self._build_footer())

    def _build_header(self) -> QFrame:
        header = QFrame(self)
        header.setObjectName("studioHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 8, 12, 8)
        hl.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eyebrow = QLabel("FACTOR STUDIO", header)
        eyebrow.setObjectName("studioEyebrow")
        eyebrow.setFont(theme.font(9, bold=True, ui=self._ui))
        title = QLabel("策略工坊", header)
        title.setObjectName("studioTitle")
        title.setFont(theme.font(20, bold=True, ui=self._ui))
        titles.addWidget(eyebrow)
        titles.addWidget(title)
        hl.addLayout(titles)
        hl.addSpacing(8)
        vsep = QFrame(header)
        vsep.setObjectName("studioVsep")
        vsep.setFixedSize(1, 28)
        hl.addWidget(vsep)
        hl.addSpacing(4)

        cap = QLabel("当前方案", header)
        cap.setFont(theme.font(11, ui=self._ui))
        cap.setStyleSheet(f"color: {self._c['muted']};")
        hl.addWidget(cap)
        self.active_dot = QLabel("●", header)
        self.active_dot.setFont(theme.font(10, ui=self._ui))
        self.active_dot.setStyleSheet(f"color: {self._c['accent']};")
        hl.addWidget(self.active_dot)
        self.active_name_lbl = QLabel("—", header)
        self.active_name_lbl.setFont(theme.font(13, bold=True, ui=self._ui))
        self.active_name_lbl.setStyleSheet(f"color: {self._c['text']};")
        self.active_name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.active_name_lbl.setMinimumWidth(0)
        hl.addWidget(self.active_name_lbl, 1)
        self.active_id_lbl = QLabel("", header)
        self.active_id_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        self.active_id_lbl.setStyleSheet(f"color: {self._c['muted']};")
        hl.addWidget(self.active_id_lbl)
        self.editing_badge = QLabel("", header)
        self.editing_badge.setProperty("role", "badge-warn")
        self.editing_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        self.editing_badge.hide()
        hl.addWidget(self.editing_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        hl.addStretch(1)
        self.strategy_lab_btn = QPushButton("策略实验室", header)
        self.strategy_lab_btn.setObjectName("studioStrategyLabBtn")
        self.strategy_lab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.strategy_lab_btn.setFont(theme.font(11, bold=True, ui=self._ui))
        self.strategy_lab_btn.setFixedHeight(28)
        self.strategy_lab_btn.setAutoDefault(False)
        self.strategy_lab_btn.setToolTip("打开策略实验室：参数寻优、前向验证、组合回测与逐笔/订单流回放")
        self.strategy_lab_btn.clicked.connect(self._on_strategy_lab_clicked)
        hl.addWidget(self.strategy_lab_btn)
        self.ai_optimize_btn = QPushButton("AI 优化", header)
        self.ai_optimize_btn.setObjectName("studioAiOptimizeBtn")
        self.ai_optimize_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ai_optimize_btn.setFont(theme.font(11, bold=True, ui=self._ui))
        self.ai_optimize_btn.setFixedHeight(28)
        self.ai_optimize_btn.setAutoDefault(False)
        self.ai_optimize_btn.setToolTip(
            "让 AI 分析当前方案与最近回测，提出因子/参数/信号逻辑优化建议（不自动保存）"
        )
        self.ai_optimize_btn.clicked.connect(self._on_ai_optimize_clicked)
        hl.addWidget(self.ai_optimize_btn)
        self.header_close_btn = QPushButton("关闭", header)
        self.header_close_btn.setProperty("variant", "ghost")
        self.header_close_btn.setFont(theme.font(11, ui=self._ui))
        self.header_close_btn.setAutoDefault(False)
        self.header_close_btn.setFixedHeight(28)
        self.header_close_btn.setToolTip("关闭策略工坊（Esc）")
        self.header_close_btn.clicked.connect(self._on_close_clicked)
        hl.addWidget(self.header_close_btn)
        return header

    def _fit_header(self) -> None:
        if not hasattr(self, "active_name_lbl"):
            return
        width = self.width()
        self.active_id_lbl.setVisible(width >= 1080)
        self.editing_badge.setVisible(width >= 1100 and bool(self.editing_badge.text()))
        full = self.active_name_lbl.property("fullText") or self.active_name_lbl.text()
        self.active_name_lbl.setProperty("fullText", full)
        self.active_name_lbl.setToolTip(full)
        if self.active_name_lbl.width() > 10:
            self.active_name_lbl.setText(self.active_name_lbl.fontMetrics().elidedText(full, Qt.TextElideMode.ElideRight, max(20, self.active_name_lbl.width() - 2)))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_header()
        self._fit_meta_controls()
        self._fit_tab_headers()
        QTimer.singleShot(0, self._fit_header)
        QTimer.singleShot(0, self._fit_meta_controls)
        QTimer.singleShot(0, self._fit_tab_headers)

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802
        if obj is self.editor_area and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self._fit_meta_controls)
            QTimer.singleShot(0, self._fit_tab_headers)
        return super().eventFilter(obj, event)

    def _build_sidebar(self) -> QFrame:
        c = self._c
        side = QFrame(self)
        side.setObjectName("studioSide")
        # v5.1：不再固定宽度，由主 QSplitter 自由拖动（226–400 范围）
        side.setMinimumWidth(226)
        side.setMaximumWidth(420)
        side.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 10, 10, 10)
        v.setSpacing(7)

        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel("方案库", side)
        title.setFont(theme.font(14, bold=True, ui=self._ui))
        title.setStyleSheet(f"color: {c['text']};")
        head.addWidget(title)
        self.lib_count_lbl = QLabel("0 个方案", side)
        self.lib_count_lbl.setProperty("role", "badge")
        self.lib_count_lbl.setFont(theme.font(9, ui=self._ui))
        head.addWidget(self.lib_count_lbl)
        head.addStretch(1)
        v.addLayout(head)

        hint = QLabel("选择方案载入编辑；保存后立即写回方案库。", side)
        hint.setFont(theme.font(10, ui=self._ui))
        hint.setStyleSheet(f"color: {c['muted']};")
        hint.setWordWrap(True)
        v.addWidget(hint)

        self.scheme_list = QListWidget(side)
        self.scheme_list.setObjectName("schemeList")
        self.scheme_list.setFrameShape(QFrame.Shape.NoFrame)
        self.scheme_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scheme_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.scheme_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.scheme_list.setSpacing(0)
        self.scheme_list.setMinimumHeight(160)
        self.scheme_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.scheme_list.currentItemChanged.connect(self._on_library_current_changed)
        v.addWidget(self.scheme_list, 1)

        self.new_btn = QPushButton("＋ 新建方案", side)
        self.new_btn.setProperty("variant", "primary")
        self.new_btn.setMinimumHeight(30)
        self.new_btn.setAutoDefault(False)
        self.new_btn.setToolTip("新建草稿（默认 EMA9/EMA21/RSI14 + 多空交叉）；保存前不落盘")
        self.new_btn.clicked.connect(self._on_new_clicked)
        v.addWidget(self.new_btn)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.import_btn = QPushButton("导入方案", side)
        self.import_btn.setAutoDefault(False)
        self.import_btn.setToolTip("从 .tradingflow.json / .json 文件导入（支持 wrapper 或裸 scheme）")
        self.import_btn.clicked.connect(self._on_import_clicked)
        self.export_btn = QPushButton("导出当前", side)
        self.export_btn.setAutoDefault(False)
        self.export_btn.setToolTip("导出已保存的方案为 <id>.tradingflow.json（UTF-8，不转义中文）")
        self.export_btn.clicked.connect(self._on_export_clicked)
        row1.addWidget(self.import_btn, 1)
        row1.addWidget(self.export_btn, 1)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.set_current_btn = QPushButton("设为当前方案", side)
        self.set_current_btn.setAutoDefault(False)
        self.set_current_btn.setToolTip("将当前编辑的方案设为当前激活方案（需已保存且无未保存修改）")
        self.set_current_btn.clicked.connect(self._on_set_current_clicked)
        self.delete_btn = QPushButton("删除当前", side)
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.setAutoDefault(False)
        self.delete_btn.setToolTip("删除当前编辑的方案（需确认；active / 最后一个方案由后端保护）")
        self.delete_btn.clicked.connect(self._on_delete_clicked)
        row2.addWidget(self.set_current_btn, 1)
        row2.addWidget(self.delete_btn, 1)
        v.addLayout(row2)

        draft = QFrame(side)
        draft.setObjectName("draftCard")
        dl = QVBoxLayout(draft)
        dl.setContentsMargins(9, 6, 9, 6)
        dl.setSpacing(1)
        draft_cap = QLabel("草稿状态", draft)
        draft_cap.setFont(theme.font(9, ui=self._ui))
        draft_cap.setStyleSheet(f"color: {c['muted']};")
        dl.addWidget(draft_cap)
        self.draft_state_lbl = QLabel("—", draft)
        self.draft_state_lbl.setFont(theme.font(11, bold=True, ui=self._ui))
        self.draft_state_lbl.setWordWrap(True)
        dl.addWidget(self.draft_state_lbl)
        self.draft_info_lbl = ElidedLabel("", draft)
        self.draft_info_lbl.setFont(theme.font(10, mono=True, ui=self._ui))
        self.draft_info_lbl.setStyleSheet(f"color: {c['muted']};")
        dl.addWidget(self.draft_info_lbl)
        v.addWidget(draft)
        return side

    def _build_editor(self) -> QWidget:
        area = QWidget(self)
        area.setObjectName("studioEditor")
        v = QVBoxLayout(area)
        v.setContentsMargins(14, 10, 14, 8)
        v.setSpacing(6)
        v.addWidget(self._build_meta_card())

        self.error_banner = QFrame(area)
        self.error_banner.setObjectName("studioError")
        el = QHBoxLayout(self.error_banner)
        el.setContentsMargins(12, 6, 6, 6)
        el.setSpacing(6)
        self.error_label = QLabel("", self.error_banner)
        self.error_label.setObjectName("errorText")
        self.error_label.setWordWrap(True)
        self.error_label.setFont(theme.font(11, ui=self._ui))
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        el.addWidget(self.error_label, 1)
        err_close = QPushButton("×", self.error_banner)
        err_close.setProperty("variant", "close-btn")
        err_close.setFixedSize(24, 24)
        err_close.setAutoDefault(False)
        err_close.setToolTip("关闭错误提示")
        err_close.clicked.connect(self._clear_error)
        el.addWidget(err_close, 0, Qt.AlignmentFlag.AlignTop)
        self.error_banner.hide()
        v.addWidget(self.error_banner)

        self.tabs = QTabWidget(area)
        self.tabs.setObjectName("studioTabs")
        self.tabs.setMovable(False)
        self.tabs.addTab(self._build_factors_tab(), "因子定义")
        self.tabs.addTab(self._build_signals_tab(), "信号逻辑")
        self.tabs.addTab(self._build_json_tab(), "JSON 源码")
        self._json_tab_index = 2
        self._graph_tab_index = self.tabs.addTab(self._build_graph_tab(), "图形化关联")
        self._library_tab_index = self.tabs.addTab(self._build_library_tab(), "因子库")
        self._formula_tab_index = self.tabs.addTab(self._build_formula_tab(), "因子公式")
        self._strategy_lab_tab_index = self.tabs.addTab(self._build_strategy_lab_tab(), "策略实验室")
        self.tabs.setTabToolTip(0, "配置因子：指标、参数、启用状态")
        self.tabs.setTabToolTip(1, "编排四组信号条件：all / any + 条件行")
        self.tabs.setTabToolTip(2, "查看/编辑完整方案 JSON，支持嵌套高级逻辑")
        self.tabs.setTabToolTip(self._graph_tab_index, "图形化编辑因子/指标关联与 ALL / ANY / NOT 条件树")
        self.tabs.setTabToolTip(self._library_tab_index, "本地因子库：保存/复用/管理因子（AI 生成自动入库；可 bulk 保存当前方案因子）")
        self.tabs.setTabToolTip(self._formula_tab_index, "因子公式：K 线原始数据/函数/社区指标卡片 + 校验/预览 + 因子公式库快捷调用")
        self.tabs.setTabToolTip(self._strategy_lab_tab_index, "策略实验室：参数寻优、前向验证、组合/多腿回测、逐笔/订单流回放")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        v.addWidget(self.tabs, 1)
        return area

    def _build_strategy_lab_tab(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("studioStrategyLabTab")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._strategy_lab_panel = StrategyLabPanel(
            self.bridge,
            self._draft,
            scheme_provider=self._strategy_lab_snapshot,
            parent=page,
            ui=self._ui,
        )
        self._strategy_lab_panel.schemeApplied.connect(self._apply_strategy_lab_scheme)
        layout.addWidget(self._strategy_lab_panel)
        return page

    def _build_graph_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("studioTabPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(0)
        self.graph_editor = SignalGraphEditor(ui=self._ui, palette=self._c, parent=page)
        self.graph_editor.signalsChanged.connect(self._apply_signals)
        self.graph_editor.statusMessage = lambda text: self._set_status(str(text), "warn")
        lay.addWidget(self.graph_editor)
        return page

    def _build_library_tab(self) -> QWidget:
        c = self._c
        page = QWidget()
        page.setObjectName("studioTabPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("因子库", page)
        title.setFont(theme.font(13, bold=True, ui=self._ui))
        title.setStyleSheet(f"color: {c['text']};")
        head.addWidget(title)
        self.library_count_lbl = QLabel("共 0 个已保存因子", page)
        self.library_count_lbl.setFont(theme.font(10, ui=self._ui))
        self.library_count_lbl.setStyleSheet(f"color: {c['muted']};")
        head.addWidget(self.library_count_lbl)
        head.addStretch(1)
        self.library_refresh_btn = QPushButton("刷新", page)
        self.library_refresh_btn.setObjectName("libraryRefreshBtn")
        self.library_refresh_btn.setAutoDefault(False)
        self.library_refresh_btn.setFixedHeight(28)
        self.library_refresh_btn.setToolTip("从本地因子库重新读取列表（保留当前搜索条件）")
        self.library_refresh_btn.clicked.connect(self._on_library_refresh_clicked)
        head.addWidget(self.library_refresh_btn)
        self.library_save_all_btn = QPushButton("保存当前方案全部因子到库", page)
        self.library_save_all_btn.setObjectName("librarySaveAllBtn")
        self.library_save_all_btn.setProperty("variant", "primary")
        self.library_save_all_btn.setAutoDefault(False)
        self.library_save_all_btn.setFixedHeight(28)
        self.library_save_all_btn.setToolTip("遍历当前草稿的全部因子并逐个 Upsert 到本地因子库；失败数会显示，不影响草稿")
        self.library_save_all_btn.clicked.connect(self._on_library_save_all_clicked)
        head.addWidget(self.library_save_all_btn)
        lay.addLayout(head)

        srow = QHBoxLayout()
        srow.setSpacing(6)
        self.library_search_edit = QLineEdit(page)
        self.library_search_edit.setObjectName("librarySearchEdit")
        self.library_search_edit.setPlaceholderText("搜索名称 / ID / 公式 / 描述…")
        self.library_search_edit.setClearButtonEnabled(True)
        self.library_search_edit.setFont(theme.font(11, ui=self._ui))
        self.library_search_edit.textChanged.connect(lambda _text: self._render_factor_library())
        srow.addWidget(self.library_search_edit, 1)
        lay.addLayout(srow)
        hint = QLabel(
            "AI 生成因子成功后会自动保存到本地因子库；添加/编辑因子时勾选「同时保存到本地因子库」也可入库。"
            "点击卡片「添加到当前方案」即可在编辑方案时直接复用；库条目与方案因子相互独立。",
            page,
        )
        hint.setObjectName("emptyHint")
        hint.setWordWrap(True)
        hint.setFont(theme.font(10, ui=self._ui))
        lay.addWidget(hint)

        self.library_load_lbl = QLabel("", page)
        self.library_load_lbl.setWordWrap(True)
        self.library_load_lbl.setFont(theme.font(10, ui=self._ui))
        self.library_load_lbl.setStyleSheet(f"color: {c['down']};")
        self.library_load_lbl.hide()
        lay.addWidget(self.library_load_lbl)

        self.library_scroll = QScrollArea(page)
        self.library_scroll.setWidgetResizable(True)
        self.library_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.library_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.library_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.library_host = QWidget()
        self.library_host.setObjectName("factorLibraryHost")
        self.library_layout = QVBoxLayout(self.library_host)
        self.library_layout.setContentsMargins(0, 0, 6, 0)
        self.library_layout.setSpacing(6)
        self.library_scroll.setWidget(self.library_host)
        lay.addWidget(self.library_scroll, 1)
        return page

    # ------------------------------------------------------------------ 因子公式页（v5.0）
    def _formula_section_label(self, text: str, parent: QWidget, *, muted: bool = False) -> QLabel:
        lbl = QLabel(text, parent)
        lbl.setObjectName("formulaMuted" if muted else "formulaSectionTitle")
        lbl.setWordWrap(False)
        return lbl

    def _build_formula_tab(self) -> QWidget:
        """因子公式：左侧 K 线原始数据/函数/社区指标卡片 + 编辑/校验/预览；右侧因子公式库。"""
        page = QWidget()
        page.setObjectName("studioTabPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(0)
        # v5.1：编辑区 ↔ 因子公式库 可自由拖动比例（默认约 62% / 38%）
        self.formula_splitter = QSplitter(Qt.Orientation.Horizontal, page)
        self.formula_splitter.setObjectName("formulaSplitter")
        self.formula_splitter.setHandleWidth(7)
        self.formula_splitter.setChildrenCollapsible(False)
        lay.addWidget(self.formula_splitter, 1)

        left_scroll = QScrollArea(page)
        left_scroll.setObjectName("formulaEditorScroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        left_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        left_scroll.setMinimumWidth(300)
        self.formula_editor_scroll = left_scroll
        left = QWidget()
        left.setObjectName("formulaEditorHost")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(2, 0, 4, 2)
        lv.setSpacing(3)

        # 标题 + 编写指引
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("因子公式", left)
        title.setObjectName("formulaPageTitle")
        title.setFont(theme.font(13, bold=True, ui=self._ui))
        head.addWidget(title)
        sub = QLabel("点击卡片插入公式 → 校验 → 预览 → 保存到因子公式库", left)
        sub.setObjectName("formulaMuted")
        sub.setWordWrap(False)
        sub.setMinimumWidth(0)
        sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        head.addWidget(sub, 1)
        self.formula_guide_btn = QPushButton("编写指引：" + FORMULA_GUIDE_REL, left)
        self.formula_guide_btn.setObjectName("formulaGuideBtn")
        self.formula_guide_btn.setProperty("variant", "tool")
        self.formula_guide_btn.setFixedHeight(25)
        # 保留完整路径文本（测试/提示可读），但允许窄宽时压缩，不再把整页撑宽裁切
        self.formula_guide_btn.setMinimumWidth(86)
        self.formula_guide_btn.setMaximumWidth(300)
        self.formula_guide_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.formula_guide_btn.setAutoDefault(False)
        self.formula_guide_btn.setToolTip("公式 DSL / 社区指标编写指引：" + FORMULA_GUIDE_REL)
        self.formula_guide_btn.clicked.connect(self._on_formula_guide_clicked)
        head.addWidget(self.formula_guide_btn)
        lv.addLayout(head)

        # 名称 / 分类 / 说明（v5.1：拆两行，窄宽不再挤掉「说明」）
        def _flabel(text: str) -> QLabel:
            lbl = QLabel(text, left)
            lbl.setObjectName("formulaMuted")
            return lbl

        fields = QHBoxLayout()
        fields.setSpacing(5)
        fields.addWidget(_flabel("名称"))
        self.formula_name_edit = QLineEdit(left)
        self.formula_name_edit.setObjectName("formulaNameEdit")
        self.formula_name_edit.setPlaceholderText("例如：SuperTrend 趋势")
        self.formula_name_edit.setMaxLength(80)
        self.formula_name_edit.setFixedWidth(150)
        self.formula_name_edit.setFixedHeight(26)
        fields.addWidget(self.formula_name_edit)
        fields.addWidget(_flabel("分类"))
        self.formula_category_edit = QLineEdit(left)
        self.formula_category_edit.setObjectName("formulaCategoryEdit")
        self.formula_category_edit.setPlaceholderText("趋势 / 动量 / 波动率")
        self.formula_category_edit.setMaxLength(40)
        self.formula_category_edit.setFixedWidth(112)
        self.formula_category_edit.setFixedHeight(26)
        fields.addWidget(self.formula_category_edit)
        fields.addStretch(1)
        lv.addLayout(fields)
        fields2 = QHBoxLayout()
        fields2.setSpacing(5)
        fields2.addWidget(_flabel("说明"))
        self.formula_desc_edit = QLineEdit(left)
        self.formula_desc_edit.setObjectName("formulaDescEdit")
        self.formula_desc_edit.setPlaceholderText("一句话说明公式含义（可选，≤500 字）")
        self.formula_desc_edit.setMaxLength(500)
        self.formula_desc_edit.setMinimumWidth(80)
        self.formula_desc_edit.setFixedHeight(26)
        fields2.addWidget(self.formula_desc_edit, 1)
        lv.addLayout(fields2)

        # 公式编辑区
        fhead = QHBoxLayout()
        fhead.setSpacing(6)
        fhead.addWidget(self._formula_section_label("公式（可换行→单行；≤%d 字符；支持单个比较 > >= < <= == !=）" % CUSTOM_FORMULA_MAX_EXPR_LEN, left))
        fhead.addStretch(1)
        self.formula_char_lbl = QLabel("0 / %d" % CUSTOM_FORMULA_MAX_EXPR_LEN, left)
        self.formula_char_lbl.setObjectName("formulaMuted")
        fhead.addWidget(self.formula_char_lbl)
        lv.addLayout(fhead)
        self.formula_edit = QPlainTextEdit(left)
        self.formula_edit.setObjectName("factorFormulaPageEdit")
        self.formula_edit.setPlaceholderText('例如：community("supertrend_atr", "SuperTrend", 10, 3)\n或 (ema(close, 9) - ema(close, 21)) / close * 100')
        self.formula_edit.setToolTip(
            "变量：open/high/low/close/volume/hl2/hlc3/ohlc4；函数：ma/ema/rsi/atr/std/highest/lowest/ref/abs/max/min；"
            "函数 community(\"id\", \"输出\", 默认参数...)。\n"
            "支持单个比较 > >= < <= == !=（返回 1.0/0.0；任一侧缺失→None；可参与算术/嵌套）。\n"
            "不支持逻辑 and/or/not、链式比较（a > b > c）、三元、赋值、属性/下标。"
        )
        self.formula_edit.setFixedHeight(50)
        self.formula_edit.setFont(theme.font(11, mono=True, ui=self._ui))
        self.formula_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.formula_edit.setTabChangesFocus(True)
        self.formula_edit.textChanged.connect(self._on_formula_text_changed)
        lv.addWidget(self.formula_edit)
        self.formula_validation_lbl = QLabel("尚未校验：输入或点击卡片构建公式后，点击「校验」/「预览」。", left)
        self.formula_validation_lbl.setObjectName("formulaFeedback")
        self.formula_validation_lbl.setWordWrap(True)
        self.formula_validation_lbl.setMaximumHeight(30)
        self.formula_validation_lbl.setFont(theme.font(10, ui=self._ui))
        self.formula_validation_lbl.setStyleSheet(f"color: {self._c['muted']};")
        lv.addWidget(self.formula_validation_lbl)

        # 校验 / 预览 / 保存 / 清空
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.formula_validate_btn = QPushButton("校验", left)
        self.formula_validate_btn.setObjectName("formulaValidateBtn")
        self.formula_validate_btn.setProperty("formulaAction", "true")
        self.formula_validate_btn.setFixedHeight(27)
        self.formula_validate_btn.setAutoDefault(False)
        self.formula_validate_btn.setToolTip("调用 bridge.validate_factor_formula 校验公式（支持 community()/hl2/hlc3/ohlc4）")
        self.formula_validate_btn.clicked.connect(self._on_formula_validate_clicked)
        actions.addWidget(self.formula_validate_btn)
        self.formula_preview_btn = QPushButton("预览", left)
        self.formula_preview_btn.setObjectName("formulaPreviewBtn")
        self.formula_preview_btn.setProperty("formulaAction", "true")
        self.formula_preview_btn.setFixedHeight(27)
        self.formula_preview_btn.setAutoDefault(False)
        self.formula_preview_btn.setToolTip("异步调用 bridge.preview_factor_formula（当前标的/周期，bars=300；无行情时后端会回退合成样例并标注）")
        self.formula_preview_btn.clicked.connect(self._on_formula_preview_clicked)
        actions.addWidget(self.formula_preview_btn)
        self.formula_save_btn = QPushButton("保存到因子公式库", left)
        self.formula_save_btn.setObjectName("formulaSaveBtn")
        self.formula_save_btn.setProperty("variant", "primary")
        self.formula_save_btn.setProperty("formulaAction", "true")
        self.formula_save_btn.setFixedHeight(27)
        self.formula_save_btn.setAutoDefault(False)
        self.formula_save_btn.clicked.connect(self._on_formula_save_clicked)
        actions.addWidget(self.formula_save_btn)
        self.formula_add_factor_btn = QPushButton("保存并添加为因子", left)
        self.formula_add_factor_btn.setObjectName("formulaAddFactorBtn")
        self.formula_add_factor_btn.setProperty("variant", "primary")
        self.formula_add_factor_btn.setProperty("formulaAction", "true")
        self.formula_add_factor_btn.setFixedHeight(27)
        self.formula_add_factor_btn.setAutoDefault(False)
        self.formula_add_factor_btn.setToolTip(
            "校验当前公式并保存到因子公式库 → 作为 formula 因子加入当前方案（保留名称/说明）→ 自动保存方案并返回「因子定义」查看；"
            "从「编辑因子」带入时按钮变为「更新当前因子」（保留 id/启用状态/信号引用）"
        )
        self.formula_add_factor_btn.clicked.connect(self._on_formula_editor_add_as_factor)
        actions.addWidget(self.formula_add_factor_btn)
        self.formula_clear_btn = QPushButton("清空", left)
        self.formula_clear_btn.setObjectName("formulaClearBtn")
        self.formula_clear_btn.setProperty("formulaAction", "true")
        self.formula_clear_btn.setFixedHeight(27)
        self.formula_clear_btn.setAutoDefault(False)
        self.formula_clear_btn.setToolTip("清空名称/分类/说明/公式与当前编辑 id（不影响公式库）")
        self.formula_clear_btn.clicked.connect(self._on_formula_clear_clicked)
        actions.addWidget(self.formula_clear_btn)
        actions.addStretch(1)
        lv.addLayout(actions)
        self.formula_page_msg_lbl = QLabel("", left)
        self.formula_page_msg_lbl.setObjectName("formulaFeedback")
        self.formula_page_msg_lbl.setWordWrap(True)
        self.formula_page_msg_lbl.setMaximumHeight(28)
        self.formula_page_msg_lbl.setFont(theme.font(10, ui=self._ui))
        self.formula_page_msg_lbl.setStyleSheet(f"color: {self._c['muted']};")
        self.formula_page_msg_lbl.setVisible(False)
        lv.addWidget(self.formula_page_msg_lbl)

        # 迷你折线预览 + 统计
        pcard = QFrame(left)
        pcard.setObjectName("formulaPreviewCard")
        ph = QHBoxLayout(pcard)
        ph.setContentsMargins(8, 5, 8, 5)
        ph.setSpacing(8)
        self.formula_sparkline = FormulaSparkline(pcard, palette=self._c, ui=self._ui)
        self.formula_sparkline.setFixedWidth(220)
        self.formula_sparkline.setFixedHeight(66)
        ph.addWidget(self.formula_sparkline)
        pv = QVBoxLayout()
        pv.setSpacing(2)
        self.formula_preview_badge_lbl = QLabel("尚未预览", pcard)
        self.formula_preview_badge_lbl.setObjectName("formulaPreviewBadge")
        self.formula_preview_badge_lbl.setFont(theme.font(10, bold=True, ui=self._ui))
        self.formula_preview_badge_lbl.setStyleSheet(f"color: {self._c['muted']};")
        pv.addWidget(self.formula_preview_badge_lbl)
        self.formula_preview_stats_lbl = QLabel("最新 — · 区间 — ~ — · 有效点 — · 数据源 —\n（点击「校验」→「预览」查看最近 ≤80 点迷你折线）", pcard)
        self.formula_preview_stats_lbl.setObjectName("formulaPreviewStats")
        self.formula_preview_stats_lbl.setFont(theme.font(10, ui=self._ui))
        self.formula_preview_stats_lbl.setWordWrap(True)
        self.formula_preview_stats_lbl.setMinimumWidth(0)
        self.formula_preview_stats_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.formula_preview_stats_lbl.setStyleSheet(f"color: {self._c['muted']};")
        pv.addWidget(self.formula_preview_stats_lbl)
        pv.addStretch(1)
        ph.addLayout(pv, 1)
        lv.addWidget(pcard)

        # K 线原始数据卡片（8 张，真按钮）
        lv.addWidget(self._formula_section_label("K 线原始数据（点击卡片插入变量）", left))
        raw_grid = QGridLayout()
        raw_grid.setContentsMargins(0, 0, 0, 0)
        raw_grid.setHorizontalSpacing(5)
        raw_grid.setVerticalSpacing(4)
        self.formula_token_btns: Dict[str, QPushButton] = {}
        for i, (name, cn, desc) in enumerate(FORMULA_RAW_TOKENS):
            btn = QPushButton("%s  %s" % (name, cn), left)
            btn.setObjectName("formulaTokenBtn_%s" % name)
            btn.setProperty("formulaToken", name)
            btn.setProperty("compact", "true")
            btn.setFixedHeight(25)
            btn.setAutoDefault(False)
            btn.setToolTip("%s（%s）：%s；点击插入变量 %s" % (cn, name, desc, name))
            btn.clicked.connect(lambda _c=False, tok=name: self._insert_formula_atom(tok))
            raw_grid.addWidget(btn, i // 4, i % 4)
            raw_grid.setColumnStretch(i % 4, 1)
            self.formula_token_btns[name] = btn
        lv.addLayout(raw_grid)

        # 运算符
        orow = QHBoxLayout()
        orow.setSpacing(4)
        orow.addWidget(self._formula_section_label("运算符", left))
        self.formula_op_btns: Dict[str, QPushButton] = {}
        for i, (op, desc) in enumerate(FORMULA_OPERATORS):
            btn = QPushButton(op, left)
            btn.setObjectName("formulaOpBtn_%d" % i)
            btn.setProperty("formulaOperator", op)
            btn.setProperty("compact", "true")
            btn.setFixedSize(34, 25)
            btn.setAutoDefault(False)
            btn.setFont(theme.font(11, bold=True, ui=self._ui))
            btn.setToolTip("运算符「%s」（%s）；点击插入" % (op, desc))
            btn.clicked.connect(lambda _c=False, token=op: self._insert_formula_operator(token))
            orow.addWidget(btn)
            self.formula_op_btns[op] = btn
        orow.addStretch(1)
        lv.addLayout(orow)

        # 函数（v5.1：6 列网格，窄宽自动换行，不再横向裁切）
        lv.addWidget(self._formula_section_label("函数", left))
        fgrid = QGridLayout()
        fgrid.setContentsMargins(0, 0, 0, 0)
        fgrid.setHorizontalSpacing(3)
        fgrid.setVerticalSpacing(3)
        self.formula_fn_btns: Dict[str, QPushButton] = {}
        for i, (fn, template, desc) in enumerate(FORMULA_FUNCTION_TEMPLATES):
            btn = QPushButton(fn, left)
            btn.setObjectName("formulaFnBtn_%s" % fn)
            btn.setProperty("formulaFunction", fn)
            btn.setProperty("compact", "true")
            btn.setFixedHeight(25)
            btn.setMinimumWidth(36)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setAutoDefault(False)
            btn.setFont(theme.font(9, ui=self._ui))
            btn.setToolTip("%s；点击插入模板：%s" % (desc, template))
            btn.clicked.connect(lambda _c=False, key=fn: self._insert_formula_function(key))
            fgrid.addWidget(btn, i // 6, i % 6)
            fgrid.setColumnStretch(i % 6, 1)
            self.formula_fn_btns[fn] = btn
        lv.addLayout(fgrid)

        # 社区指标卡片
        chead = QHBoxLayout()
        chead.setSpacing(6)
        chead.addWidget(self._formula_section_label("社区指标（Pine/JSON；点击卡片插入 community(...) 调用）", left))
        chead.addStretch(1)
        self.formula_community_status_lbl = QLabel("正在加载社区指标…", left)
        self.formula_community_status_lbl.setObjectName("formulaMuted")
        chead.addWidget(self.formula_community_status_lbl)
        lv.addLayout(chead)
        self.formula_community_host = QWidget(left)
        self.formula_community_host.setObjectName("formulaCommunityHost")
        self.formula_community_grid = QGridLayout(self.formula_community_host)
        self.formula_community_grid.setContentsMargins(0, 0, 0, 0)
        self.formula_community_grid.setHorizontalSpacing(4)
        self.formula_community_grid.setVerticalSpacing(4)
        self.formula_community_btns: List[QPushButton] = []
        lv.addWidget(self.formula_community_host)
        lv.addStretch(1)

        left_scroll.setWidget(left)
        self.formula_splitter.addWidget(left_scroll)

        # 右侧：因子公式库
        right = QWidget(page)
        right.setObjectName("formulaLibColumn")
        right.setMinimumWidth(230)
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(5)
        rhead = QHBoxLayout()
        rhead.setSpacing(6)
        rtitle = QLabel("因子公式库", right)
        rtitle.setFont(theme.font(13, bold=True, ui=self._ui))
        rtitle.setStyleSheet(f"color: {self._c['text']};")
        rhead.addWidget(rtitle)
        self.formula_lib_count_lbl = QLabel("共 0 条", right)
        self.formula_lib_count_lbl.setObjectName("formulaMuted")
        rhead.addWidget(self.formula_lib_count_lbl)
        rhead.addStretch(1)
        self.formula_lib_refresh_btn = QPushButton("刷新", right)
        self.formula_lib_refresh_btn.setObjectName("formulaLibRefreshBtn")
        self.formula_lib_refresh_btn.setFixedHeight(25)
        self.formula_lib_refresh_btn.setAutoDefault(False)
        self.formula_lib_refresh_btn.clicked.connect(self._on_formula_lib_refresh_clicked)
        rhead.addWidget(self.formula_lib_refresh_btn)
        rv.addLayout(rhead)
        rhint = QLabel("单击「载入」填回编辑区（含名称/分类/说明）；「加入当前方案」会生成 formula 因子并保存方案；可复制/删除。与旧「因子库」独立。", right)
        rhint.setObjectName("formulaMuted")
        rhint.setWordWrap(True)
        rv.addWidget(rhint)
        self.formula_lib_error_lbl = QLabel("", right)
        self.formula_lib_error_lbl.setObjectName("formulaFeedback")
        self.formula_lib_error_lbl.setWordWrap(True)
        self.formula_lib_error_lbl.setFont(theme.font(10, ui=self._ui))
        self.formula_lib_error_lbl.setStyleSheet(f"color: {self._c['down']};")
        self.formula_lib_error_lbl.setVisible(False)
        rv.addWidget(self.formula_lib_error_lbl)
        self.formula_lib_scroll = QScrollArea(right)
        self.formula_lib_scroll.setObjectName("formulaLibScroll")
        self.formula_lib_scroll.setWidgetResizable(True)
        self.formula_lib_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.formula_lib_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.formula_lib_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.formula_lib_host = QWidget()
        self.formula_lib_host.setObjectName("formulaLibHost")
        self.formula_lib_layout = QVBoxLayout(self.formula_lib_host)
        self.formula_lib_layout.setContentsMargins(0, 0, 4, 0)
        self.formula_lib_layout.setSpacing(5)
        self.formula_lib_scroll.setWidget(self.formula_lib_host)
        rv.addWidget(self.formula_lib_scroll, 1)
        self.formula_library_hint_lbl = QLabel("公式库与旧因子库（factors.json）独立共存；删除公式库条目不影响方案中已加入的因子。", right)
        self.formula_library_hint_lbl.setObjectName("formulaMuted")
        self.formula_library_hint_lbl.setWordWrap(True)
        rv.addWidget(self.formula_library_hint_lbl)
        self.formula_splitter.addWidget(right)
        self.formula_splitter.setStretchFactor(0, 3)
        self.formula_splitter.setStretchFactor(1, 2)
        self.formula_splitter.setSizes([760, 470])
        return page

    # ---- 社区指标 / 公式插入 ----
    def _load_community_indicators(self, *, silent: bool = False) -> bool:
        if not hasattr(self, "formula_community_host"):
            return False
        fn = getattr(self.bridge, "community_indicators", None)
        if not callable(fn):
            self._community_indicators = []
            self._community_loaded = True
            self._community_error = "当前版本不支持社区指标（bridge.community_indicators 不可用）"
            self._render_community_indicators()
            return False
        try:
            resp = fn(include_code=False) or {}
            rows = resp.get("indicators") if isinstance(resp, dict) else None
            if rows is None and isinstance(resp, list):
                rows = resp
            if not isinstance(rows, list):
                raise ValueError("返回格式异常（缺 indicators 数组）")
            rows = [dict(x) for x in rows if isinstance(x, dict)]

            def _is_supertrend(x: Dict[str, Any]) -> bool:
                blob = (str(x.get("id") or "") + " " + str(x.get("name") or "")).lower()
                return "supertrend" in blob

            st = [x for x in rows if _is_supertrend(x)]
            rest = [x for x in rows if not _is_supertrend(x)]
            rsi_rows = [x for x in rest if "rsi" in (str(x.get("id") or "") + " " + str(x.get("name") or "")).lower()]
            picked: List[Dict[str, Any]] = list(st)
            if rsi_rows:
                picked.append(rsi_rows[0])
            picked_ids = {str(x.get("id") or "") for x in picked}
            for row in rest:
                if len(picked) >= 12:
                    break
                if str(row.get("id") or "") in picked_ids:
                    continue
                picked.append(row)
                picked_ids.add(str(row.get("id") or ""))
            self._community_indicators = picked[:12]
            self._community_loaded = True
            if self._community_indicators:
                self._community_error = ""
            else:
                self._community_error = "社区指标目录为空（后端社区模块尚未就绪或未发现指标）"
        except Exception as exc:
            msg, _info = error_text(exc)
            self._community_indicators = []
            self._community_loaded = True
            self._community_error = "读取社区指标失败：" + (msg or str(exc))
            self._render_community_indicators()
            if not silent:
                self._set_status(self._community_error, "error")
            return False
        self._render_community_indicators()
        return True

    @staticmethod
    def _format_formula_arg(value: Any) -> str:
        if isinstance(value, bool):
            return "True" if value else "False"
        if isinstance(value, (int, float)):
            if isinstance(value, float) and value.is_integer():
                return str(int(value))
            return str(value)
        if value is None:
            return "0"
        return json.dumps(str(value), ensure_ascii=False)

    def _community_call_template(self, ind: Dict[str, Any]) -> str:
        iid = str(ind.get("id") or "").strip()
        plots = ind.get("plot_names") or ind.get("outputs") or ["output"]
        if isinstance(plots, str):
            plots = [plots]
        plot_list = [str(p) for p in (plots or []) if str(p).strip()]
        output = plot_list[0] if plot_list else str(ind.get("name") or "output")
        args = [json.dumps(iid, ensure_ascii=False), json.dumps(output, ensure_ascii=False)]
        for spec in ind.get("inputs") or []:
            if not isinstance(spec, dict):
                continue
            default = spec.get("default")
            if default is None:
                t = str(spec.get("type") or "").lower()
                default = 0 if t in ("int", "float", "number", "double") else ""
            args.append(self._format_formula_arg(default))
        return "community(%s)" % ", ".join(args)

    def _render_community_indicators(self) -> None:
        grid = getattr(self, "formula_community_grid", None)
        if grid is None:
            return
        while grid.count():
            item = grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.formula_community_btns = []
        status = self.formula_community_status_lbl
        if self._community_error:
            status.setText(self._community_error if len(self._community_error) <= 42 else "社区指标暂不可用（点击此处或切换 Tab 重试）")
            status.setStyleSheet(f"color: {self._c['down']}; font-size: 10px;")
            status.setToolTip(self._community_error)
            return
        if not self._community_indicators:
            status.setText("暂无社区指标")
            status.setStyleSheet(f"color: {self._c['muted']}; font-size: 10px;")
            return
        status.setText("共 %d 个 · 点击插入调用模板" % len(self._community_indicators))
        status.setStyleSheet(f"color: {self._c['muted']}; font-size: 10px;")
        for idx, ind in enumerate(self._community_indicators):
            name = str(ind.get("name") or ind.get("id") or "指标")
            template = self._community_call_template(ind)
            inputs = ind.get("inputs") or []
            input_text = "、".join(
                "%s=%s" % (str(x.get("name") or "?"), x.get("default")) for x in inputs if isinstance(x, dict)
            ) or "无"
            cat = str(ind.get("category") or ind.get("kind") or "")
            desc = str(ind.get("description") or "").strip()
            tip = "社区指标：%s（Pine/JSON）\n%s\n分类：%s · 输入：%s\n点击插入：%s" % (name, desc or "（无说明）", cat or "未分类", input_text, template)
            btn = QPushButton(name, self.formula_community_host)
            btn.setObjectName("formulaCommunityBtn")
            btn.setProperty("communityId", str(ind.get("id") or ""))
            btn.setProperty("compact", "true")
            btn.setFixedHeight(24)
            btn.setMinimumWidth(80)
            btn.setAutoDefault(False)
            btn.setFont(theme.font(9, ui=self._ui))
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _c=False, i=idx: self._insert_community_indicator(i))
            grid.addWidget(btn, idx // 4, idx % 4)
            grid.setColumnStretch(idx % 4, 1)
            self.formula_community_btns.append(btn)

    def _insert_formula_raw(self, text: str) -> None:
        """在当前光标/选区插入公式片段（保留光标位置；简单智能空格）。"""
        edit = self.formula_edit
        cursor = edit.textCursor()
        if cursor.hasSelection():
            cursor.insertText(text)
        else:
            edit_text = edit.toPlainText()
            pos = cursor.position()
            before = edit_text[pos - 1] if pos > 0 else ""
            piece = text
            if piece and piece[0].isalnum() or piece.startswith("community"):
                if before and (before.isalnum() or before in "_)"):
                    piece = " " + piece
            cursor.insertText(piece)
        edit.setTextCursor(cursor)
        edit.setFocus()

    def _insert_formula_atom(self, name: str) -> None:
        self._insert_formula_raw(name)

    def _insert_formula_operator(self, op: str) -> None:
        if op in ("(", ")"):
            self._insert_formula_raw(op)
        else:
            self._insert_formula_raw(" %s " % op)

    def _insert_formula_function(self, fn: str) -> None:
        template = next((t for f, t, _d in FORMULA_FUNCTION_TEMPLATES if f == fn), fn + "()")
        self._insert_formula_raw(template)

    def _insert_community_indicator(self, index: int) -> None:
        if index < 0 or index >= len(self._community_indicators):
            return
        self._insert_formula_raw(self._community_call_template(self._community_indicators[index]))

    def _normalize_formula_input(self) -> str:
        return " ".join(str(self.formula_edit.toPlainText() or "").split())

    def _set_formula_page_msg(self, text: str, kind: str = "muted") -> None:
        lbl = getattr(self, "formula_page_msg_lbl", None)
        if lbl is None:
            return
        colors = {"error": self._c["down"], "success": self._c["up"], "info": self._c.get("accent", "#1F6FD6"), "warn": self._c["warning"], "muted": self._c["muted"]}
        lbl.setStyleSheet("color: %s; font-size: 10px;" % colors.get(kind, self._c["muted"]))
        lbl.setText(text)
        lbl.setToolTip(text)
        lbl.setVisible(bool(text))

    def _set_formula_feedback(self, text: str, kind: str = "muted") -> None:
        lbl = getattr(self, "formula_validation_lbl", None)
        if lbl is None:
            return
        colors = {"error": self._c["down"], "success": self._c["up"], "info": self._c.get("accent", "#1F6FD6"), "warn": self._c["warning"], "muted": self._c["muted"]}
        lbl.setStyleSheet("color: %s;" % colors.get(kind, self._c["muted"]))
        lbl.setText(text)
        lbl.setToolTip(text)

    def _clear_formula_preview(self, reason: str = "公式已修改，请重新校验/预览") -> None:
        self._formula_preview_values = []
        sp = getattr(self, "formula_sparkline", None)
        if sp is not None:
            sp.clear_values()
        badge = getattr(self, "formula_preview_badge_lbl", None)
        if badge is not None:
            badge.setText("待预览")
            badge.setStyleSheet("color: %s; font-weight: 700;" % self._c["muted"])
        stats = getattr(self, "formula_preview_stats_lbl", None)
        if stats is not None:
            stats.setStyleSheet("color: %s;" % self._c["muted"])
            stats.setText(reason + "\n最新 — · 区间 — ~ — · 有效点 — · 数据源 —")

    def _on_formula_text_changed(self) -> None:
        if getattr(self, "_formula_syncing", False):
            return
        if not hasattr(self, "formula_char_lbl"):
            return
        text = self._normalize_formula_input()
        n = len(text)
        self.formula_char_lbl.setText("%d / %d" % (n, CUSTOM_FORMULA_MAX_EXPR_LEN))
        self.formula_char_lbl.setStyleSheet("color: %s; font-size: 10px;" % (self._c["down"] if n > CUSTOM_FORMULA_MAX_EXPR_LEN else self._c["muted"]))
        self._formula_validation_state = "unknown"
        self._set_formula_feedback("公式已修改，请重新「校验」/「预览」（当前 %d / %d 字符）" % (n, CUSTOM_FORMULA_MAX_EXPR_LEN), "warn" if n > CUSTOM_FORMULA_MAX_EXPR_LEN else "muted")
        self._clear_formula_preview("公式已修改，预览已清空，请重新校验/预览")
        self._set_formula_page_msg("", "muted")

    def _on_formula_guide_clicked(self, *_args) -> None:
        candidates = [
            Path(FORMULA_GUIDE_REL),
            Path(__file__).resolve().parents[2] / FORMULA_GUIDE_REL,
            Path(__file__).resolve().parents[1] / FORMULA_GUIDE_REL,
        ]
        found = next((p for p in candidates if p.exists()), None)
        if found is not None:
            try:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(found.resolve())))
            except Exception:
                pass
            self._set_formula_page_msg("已打开编写指引：%s" % FORMULA_GUIDE_REL, "info")
            return
        self._set_formula_page_msg("编写指引位于 %s（当前目录未找到该文件，请查看 docs/ 或联系维护者）" % FORMULA_GUIDE_REL, "warn")
        QMessageBox.information(
            self,
            "编写指引",
            "编写指引：%s\n\n当前目录未找到该文件；请查看 docs/ 目录或联系维护者。\n支持 K 线变量 open/high/low/close/volume/hl2/hlc3/ohlc4、常用函数与 community(...) 调用。" % FORMULA_GUIDE_REL,
        )

    def _formula_errors_from(self, resp: Any, fallback: str = "") -> List[str]:
        errs: List[str] = []
        if isinstance(resp, dict):
            raw = resp.get("errors")
            if isinstance(raw, list):
                errs.extend(str(x) for x in raw if str(x or "").strip())
            elif isinstance(raw, str) and raw.strip():
                errs.append(raw.strip())
            for key in ("error", "message"):
                val = resp.get(key)
                if isinstance(val, str) and val.strip() and val.strip() not in errs:
                    errs.append(val.strip())
        elif isinstance(resp, str) and resp.strip():
            errs.append(resp.strip())
        if not errs and fallback:
            errs.append(fallback)
        return errs

    def _formula_precheck(self, formula: str) -> List[str]:
        errors: List[str] = []
        if not formula:
            errors.append("公式表达式不能为空")
        elif len(formula) > CUSTOM_FORMULA_MAX_EXPR_LEN:
            errors.append("公式表达式过长（上限 %d 字符，当前 %d）" % (CUSTOM_FORMULA_MAX_EXPR_LEN, len(formula)))
        return errors

    def _on_formula_clear_clicked(self, *_args) -> None:
        if getattr(self, "_busy", False):
            return
        self._formula_syncing = True
        try:
            self.formula_name_edit.clear()
            self.formula_category_edit.clear()
            self.formula_desc_edit.clear()
            self.formula_edit.clear()
        finally:
            self._formula_syncing = False
        self._formula_editing_id = None
        self._formula_pending_edit_index = None
        self._formula_pending_return_to_factors = False
        self._sync_formula_pending_edit_ui()
        self._formula_validation_state = "unknown"
        self.formula_char_lbl.setText("0 / %d" % CUSTOM_FORMULA_MAX_EXPR_LEN)
        self._set_formula_feedback("已清空：可编写新公式（将作为新建保存到因子公式库）", "muted")
        self._clear_formula_preview("已清空预览，请重新编写并校验/预览")
        self._set_formula_page_msg("已清空编辑区（新建公式；不影响因子公式库）", "info")
        self._clear_error()
        self._set_status("公式编辑区已清空（新建公式）", "info")
        self.formula_name_edit.setFocus()

    # ---- 公式校验 / 预览 / 保存 ----
    def _on_formula_validate_clicked(self, *_args) -> None:
        if getattr(self, "_busy", False):
            return
        formula = self._normalize_formula_input()
        errors = self._formula_precheck(formula)
        if errors:
            self._formula_validation_state = "invalid"
            self._set_formula_feedback("校验未通过：" + "；".join(errors), "error")
            self._clear_formula_preview("校验未通过，预览已清空")
            self._set_formula_page_msg("校验未通过：请检查公式", "error")
            self._set_status("公式校验未通过", "error")
            return
        validator = getattr(self.bridge, "validate_factor_formula", None)
        if not callable(validator):
            local = formula_client_errors(formula)
            if local:
                self._formula_validation_state = "invalid"
                self._set_formula_feedback("校验未通过：" + "；".join(local[:4]), "error")
                self._clear_formula_preview("校验未通过，预览已清空")
            else:
                self._formula_validation_state = "valid"
                self._set_formula_feedback("本地基础校验通过（当前版本不支持 bridge.validate_factor_formula，后端保存时复核）", "warn")
            return
        try:
            resp = validator({"formula": formula}) or {}
        except Exception as exc:
            msg, _info = error_text(exc)
            text = "校验失败：" + str(msg or exc)
            self._formula_validation_state = "invalid"
            self._set_formula_feedback(text[:240], "error")
            self._clear_formula_preview("校验失败，预览已清空")
            self._set_formula_page_msg(text[:240], "error")
            self._set_status("公式校验失败（后端异常）", "error")
            return
        if isinstance(resp, dict) and resp.get("ok") is True:
            self._formula_validation_state = "valid"
            norm = str(resp.get("formula") or formula).strip() or formula
            extra = "" if norm == formula else "（后端归一化：%s）" % norm[:80]
            self._set_formula_feedback("校验通过：公式合法（bridge.validate_factor_formula）%s；可点击「预览」" % extra, "success")
            self._set_formula_page_msg("校验通过：" + formula[:110] + ("…" if len(formula) > 110 else ""), "success")
            self._set_status("公式校验通过（%d 字符）" % len(formula), "success")
            return
        errs = self._formula_errors_from(resp, "校验未通过")
        self._formula_validation_state = "invalid"
        self._set_formula_feedback("校验未通过：" + "；".join(errs[:5]), "error")
        self._clear_formula_preview("校验未通过，预览已清空")
        self._set_formula_page_msg("校验未通过：" + "；".join(errs[:4]), "error")
        self._set_status("公式校验未通过：%s" % "；".join(errs[:2]), "error")

    def _on_formula_preview_clicked(self, *_args) -> None:
        if getattr(self, "_busy", False) or getattr(self, "_formula_preview_running", False):
            return
        formula = self._normalize_formula_input()
        errors = self._formula_precheck(formula)
        if errors:
            self._show_formula_preview_error("；".join(errors))
            return
        previewer = getattr(self.bridge, "preview_factor_formula", None)
        if not callable(previewer):
            self._show_formula_preview_error("当前版本不支持公式预览（bridge.preview_factor_formula 不可用）")
            return
        self._clear_error()
        symbols = self._draft.get("symbols") if isinstance(self._draft, dict) else None
        symbol = str(symbols[0]) if isinstance(symbols, list) and symbols else ""
        timeframe = str(self._draft.get("timeframe") or "") if isinstance(self._draft, dict) else ""
        payload: Dict[str, Any] = {"formula": formula, "bars": 300}
        if symbol:
            payload["symbol"] = symbol
        if timeframe:
            payload["timeframe"] = timeframe
        self._formula_preview_token += 1
        token = self._formula_preview_token
        self._formula_preview_running = True
        self._set_formula_feedback("正在异步校验并预览（当前标的 %s · %s · bars=300）…" % (symbol or "—", timeframe or "—"), "info")
        self._begin_busy("formula_preview")
        self.formula_preview_btn.setText("预览中…")

        def work() -> Dict[str, Any]:
            return previewer(dict(payload))

        def ok(resp: Any) -> None:
            if token != self._formula_preview_token:
                return
            self._formula_preview_running = False
            self.formula_preview_btn.setText("预览")
            self._end_busy()
            self._handle_formula_preview_response(resp, payload)

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._formula_preview_token:
                return
            self._formula_preview_running = False
            self.formula_preview_btn.setText("预览")
            self._end_busy()
            detail = str(message or "预览请求失败")
            self._show_formula_preview_error(detail)

        run_async(work, on_ok=ok, on_error=err, owner=self)

    @staticmethod
    def _formula_num(value: Any) -> str:
        if value is None:
            return "—"
        try:
            num = float(value)
        except (TypeError, ValueError):
            return str(value)
        if not math.isfinite(num):
            return "—"
        if abs(num - round(num)) < 1e-9:
            return str(int(round(num)))
        if abs(num) >= 1000000 or (abs(num) > 0 and abs(num) < 0.0001):
            return "%.4e" % num
        return ("%.4f" % num).rstrip("0").rstrip(".")

    def _show_formula_preview_error(self, detail: str) -> None:
        text = "预览失败：" + (detail or "未知错误")
        self._formula_preview_values = []
        self._formula_preview_running = False
        if hasattr(self, "formula_sparkline"):
            self.formula_sparkline.clear_values()
        if hasattr(self, "formula_preview_badge_lbl"):
            self.formula_preview_badge_lbl.setText("预览失败")
            self.formula_preview_badge_lbl.setStyleSheet("color: %s; font-weight: 700;" % self._c["down"])
        if hasattr(self, "formula_preview_stats_lbl"):
            self.formula_preview_stats_lbl.setStyleSheet("color: %s;" % self._c["down"])
            self.formula_preview_stats_lbl.setText(text[:240])
        self._formula_validation_state = "invalid"
        self._set_formula_feedback(text[:240], "error")
        self._set_formula_page_msg(text[:240], "error")
        self._set_status(text[:180], "error")

    def _handle_formula_preview_response(self, resp: Any, payload: Dict[str, Any]) -> None:
        if not isinstance(resp, dict):
            self._show_formula_preview_error("预览返回格式异常")
            return
        if resp.get("ok") is not True:
            errs = self._formula_errors_from(resp, "预览失败")
            self._show_formula_preview_error("；".join(errs[:3]))
            return
        raw_values = resp.get("values")
        if not isinstance(raw_values, list):
            raw_values = []
        values: List[Optional[float]] = []
        for item in raw_values:
            try:
                num = float(item)
                values.append(num if math.isfinite(num) else None)
            except (TypeError, ValueError):
                values.append(None)
        nums = [v for v in values if isinstance(v, (int, float))]
        latest = resp.get("latest")
        if latest is None and nums:
            latest = nums[-1]
        low = resp.get("min")
        high = resp.get("max")
        if low is None and nums:
            low = min(nums)
        if high is None and nums:
            high = max(nums)
        valid_count = resp.get("valid_count")
        if valid_count is None:
            valid_count = len(nums)
        bars_raw = resp.get("bars")
        try:
            bars = int(bars_raw) if bars_raw is not None else (len(values) + int(resp.get("offset") or 0))
        except (TypeError, ValueError):
            bars = len(values)
        warmup = resp.get("warmup")
        offset = resp.get("offset")
        symbol = str(resp.get("symbol") or payload.get("symbol") or "—")
        timeframe = str(resp.get("timeframe") or payload.get("timeframe") or "—")
        raw_source = resp.get("data_source")
        src_display = ""
        if isinstance(raw_source, dict):
            source = str(raw_source.get("id") or raw_source.get("source") or raw_source.get("name") or "").strip().lower()
            src_display = str(raw_source.get("display_name") or "").strip()
        else:
            source = str(raw_source or "").strip().lower()
        if source == "okx" or "okx" in source:
            source_label = "真实行情 · " + (src_display or "OKX")
            source_short = "okx"
            badge_color = self._c["up"]
        elif source == "synthetic" or "synthetic" in source or "合成" in source:
            source_label = "合成样例数据（无行情回退）"
            source_short = "synthetic"
            badge_color = self._c["warning"]
        else:
            source_label = source or "未知数据源"
            source_short = source or "unknown"
            badge_color = self._c["muted"]
        self._formula_preview_values = values
        self.formula_sparkline.set_values(values)
        self.formula_preview_badge_lbl.setText("预览成功 · 数据源：%s" % source_label)
        self.formula_preview_badge_lbl.setStyleSheet("color: %s; font-weight: 700;" % badge_color)
        lines = [
            "最新 %s · 区间 %s ~ %s · 有效点 %s" % (self._formula_num(latest), self._formula_num(low), self._formula_num(high), valid_count),
            "数据源：%s · %s · %s · %s 根" % (source_label, symbol, timeframe, bars),
        ]
        tail = "最近 %d 点" % len(values)
        if warmup is not None:
            tail += " · 预热 %s" % warmup
        if offset is not None:
            tail += " · offset %s" % offset
        lines.append(tail)
        if source == "synthetic":
            lines.append("（合成样例：后端未取到行情时回退，仅用于验证公式，不代表真实行情）")
        self.formula_preview_stats_lbl.setStyleSheet("color: %s;" % (self._c["warning"] if source == "synthetic" else self._c["text_secondary"]))
        self.formula_preview_stats_lbl.setText("\n".join(lines))
        self.formula_preview_stats_lbl.setToolTip("\n".join(lines))
        self._formula_validation_state = "valid"
        self._set_formula_feedback("预览成功：后端校验通过并返回 %s 个有效点（数据源：%s）；最新 %s" % (valid_count, source_label, self._formula_num(latest)), "success")
        self._set_formula_page_msg("预览成功：最新 %s · 区间 %s ~ %s · 数据源：%s" % (self._formula_num(latest), self._formula_num(low), self._formula_num(high), source_label), "success" if source == "okx" else "warn")
        self._set_status("公式预览完成：最新 %s，%s 个有效点，数据源：%s" % (self._formula_num(latest), valid_count, source_short), "success" if source == "okx" else "info")

    # ---- v5.1：添加/编辑因子 ↔ 因子公式页 双向联动 ----
    def _sync_formula_pending_edit_ui(self) -> None:
        btn = getattr(self, "formula_add_factor_btn", None)
        if btn is None:
            return
        factors = self._draft.get("factors") if isinstance(self._draft.get("factors"), list) else []
        idx = getattr(self, "_formula_pending_edit_index", None)
        is_edit = isinstance(idx, int) and 0 <= idx < len(factors) and isinstance(factors[idx], dict) and _is_formula_factor(factors[idx])
        btn.setText("更新当前因子" if is_edit else "保存并添加为因子")
        if is_edit:
            f = factors[idx]
            btn.setToolTip("校验当前公式并保存到公式库，然后更新当前方案中的因子「%s（id=%s）」并保存方案（保留 id / 启用状态 / 信号引用），完成后返回「因子定义」" % (f.get("name") or "", f.get("id") or ""))
        else:
            btn.setToolTip("校验当前公式并保存到因子公式库 → 作为 formula 因子加入当前方案（保留名称/说明）→ 自动保存方案并返回「因子定义」查看")

    def _open_formula_editor_from_factor_dialog(self, req: Dict[str, Any], *, edit_index: Optional[int] = None) -> None:
        """「添加/编辑因子」弹窗 →「在因子公式页中打开」：带入名称/公式/说明并联动当前因子。"""
        if getattr(self, "_busy", False):
            return
        self._clear_error()
        factors = self._draft.get("factors") if isinstance(self._draft.get("factors"), list) else []
        idx = edit_index if isinstance(edit_index, int) and 0 <= edit_index < len(factors) and isinstance(factors[edit_index], dict) else None
        name = str(req.get("name") or "")[:80]
        formula = " ".join(str(req.get("formula") or "").split())
        desc = str(req.get("description") or "")[:300]
        self._formula_editing_id = str(req.get("library_id") or "") or None
        self._formula_pending_edit_index = idx
        self._formula_pending_return_to_factors = True
        self.formula_name_edit.setText(name)
        self.formula_category_edit.setText("公式")
        self.formula_desc_edit.setText(desc)
        self.formula_edit.setPlainText(formula)
        self._formula_validation_state = "unknown"
        self.tabs.setCurrentIndex(self._formula_tab_index)
        try:
            if formula:
                _errs = formula_client_errors(formula)
                if _errs:
                    self._set_formula_feedback("已带入公式，但本地校验未通过：" + "；".join(_errs[:3]), "error")
                else:
                    self._set_formula_feedback("已带入公式并通过本地 DSL 校验；可继续校验/预览/保存并添加", "info")
            else:
                self._set_formula_feedback("已带入名称/说明，请填写公式或点选卡片", "muted")
        except Exception:
            pass
        self._sync_formula_pending_edit_ui()
        if idx is not None:
            old = factors[idx]
            msg = "已从「编辑因子」带入：%s（id=%s）；修改后点「更新当前因子」更新并保存方案（保留 id/启用状态/引用），也可先保存到公式库" % (old.get("name") or name or "因子", old.get("id") or "")
            self._set_status("在因子公式页编辑当前因子：%s（按钮「更新当前因子」）" % (old.get("name") or name), "info")
        else:
            msg = "已从「添加因子」带入：%s；可继续用 K 线卡片/社区指标/预览，完成后点「保存并添加为因子」（保存到公式库 + 加入方案 + 自动保存并返回因子定义）" % (name or "公式因子")
            self._set_status("在因子公式页添加新因子：%s" % (name or "公式因子"), "info")
        self._set_formula_page_msg(msg, "info")
        try:
            self.formula_edit.setFocus()
        except Exception:
            pass

    def _on_formula_editor_add_as_factor(self, *_args) -> None:
        """因子公式页：「保存并添加为因子」/「更新当前因子」。校验 → 存公式库 → 加入/更新方案 → 保存 → 返回因子定义。"""
        if getattr(self, "_busy", False):
            return
        self._clear_error()
        name = self.formula_name_edit.text().strip()
        formula = self._normalize_formula_input()
        desc = self.formula_desc_edit.text().strip()
        category = self.formula_category_edit.text().strip()
        errors: List[str] = []
        if not name:
            errors.append("因子名称不能为空（请先填写名称）")
        elif len(name) > 40:
            errors.append("因子名称不能超过 40 个字符（公式库上限；当前 %d）" % len(name))
        if not formula:
            errors.append("公式表达式不能为空")
        elif len(formula) > CUSTOM_FORMULA_MAX_EXPR_LEN:
            errors.append("公式表达式过长（上限 %d 字符，当前 %d）" % (CUSTOM_FORMULA_MAX_EXPR_LEN, len(formula)))
        if len(desc) > 300:
            errors.append("说明不能超过 300 个字符（当前 %d）" % len(desc))
        if len(category) > 20:
            errors.append("分类不能超过 20 个字符（当前 %d）" % len(category))
        if errors:
            text = "；".join(errors)
            self._set_formula_feedback("保存并添加失败：" + text, "error")
            self._set_formula_page_msg("保存并添加失败：" + text, "error")
            self._set_status("保存并添加为因子失败：请检查名称/公式", "error")
            return
        saver = getattr(self.bridge, "save_factor_formula", None)
        if not callable(saver):
            self._set_formula_page_msg("保存并添加失败：当前版本不支持因子公式库", "error")
            return
        payload: Dict[str, Any] = {"name": name, "formula": formula, "description": desc, "category": category or "公式"}
        if self._formula_editing_id:
            payload["id"] = self._formula_editing_id
        try:
            resp = saver(payload) or {}
        except Exception as exc:
            msg, _info = error_text(exc)
            text = str(msg or exc)
            self._set_formula_feedback("保存到公式库失败：" + text[:240], "error")
            self._set_formula_page_msg("保存并添加失败（公式库）：" + text[:240], "error")
            self._show_errors("保存到因子公式库失败", [text[:300]])
            self._set_status("保存并添加为因子失败：%s" % text[:120], "error")
            return
        if not isinstance(resp, dict) or resp.get("ok") is False:
            errs = self._formula_errors_from(resp, "保存失败")
            text = "；".join(errs[:4])
            self._set_formula_feedback("保存到公式库失败：" + text, "error")
            self._set_formula_page_msg("保存并添加失败（公式库）：" + text, "error")
            self._show_errors("保存到因子公式库失败", errs or ["保存失败"])
            return
        saved_entry = resp.get("formula") if isinstance(resp.get("formula"), dict) else None
        saved_id = str((saved_entry or {}).get("id") or self._formula_editing_id or "")
        if saved_id:
            self._formula_editing_id = saved_id
        self._load_formula_library(silent=True)
        entry = saved_entry or next((x for x in self._formula_library if str(x.get("id") or "") == saved_id), None)
        if not isinstance(entry, dict):
            self._set_formula_page_msg("保存并添加失败：公式已保存，但未找到公式库条目", "error")
            return
        self._set_formula_feedback("公式已保存到因子公式库；正在加入/更新当前方案…", "success")
        self._formula_pending_return_to_factors = True
        self._on_formula_lib_add_to_scheme(entry)

    def _on_formula_save_clicked(self, *_args) -> None:
        if getattr(self, "_busy", False):
            return
        self._clear_error()
        name = self.formula_name_edit.text().strip()
        formula = self._normalize_formula_input()
        desc = self.formula_desc_edit.text().strip()
        category = self.formula_category_edit.text().strip()
        errors: List[str] = []
        if not name:
            errors.append("因子名称不能为空（请先填写名称）")
        elif len(name) > 80:
            errors.append("因子名称不能超过 80 个字符")
        if not formula:
            errors.append("公式表达式不能为空")
        elif len(formula) > CUSTOM_FORMULA_MAX_EXPR_LEN:
            errors.append("公式表达式过长（上限 %d 字符，当前 %d）" % (CUSTOM_FORMULA_MAX_EXPR_LEN, len(formula)))
        if errors:
            self._set_formula_feedback("保存失败：" + "；".join(errors), "error")
            self._set_formula_page_msg("保存失败：" + "；".join(errors), "error")
            self._set_status("保存到因子公式库失败：请检查名称/公式", "error")
            return
        saver = getattr(self.bridge, "save_factor_formula", None)
        if not callable(saver):
            self._set_formula_page_msg("保存失败：当前版本不支持因子公式库（bridge.save_factor_formula 不可用）", "error")
            self._set_formula_feedback("保存失败：当前版本不支持因子公式库", "error")
            self._set_status("当前版本不支持因子公式库", "error")
            return
        existing = bool(self._formula_editing_id)
        payload: Dict[str, Any] = {"name": name, "formula": formula, "description": desc, "category": category}
        if self._formula_editing_id:
            payload["id"] = self._formula_editing_id
        try:
            resp = saver(payload) or {}
        except Exception as exc:
            msg, _info = error_text(exc)
            text = str(msg or exc)
            self._set_formula_feedback("保存失败：" + text[:240], "error")
            self._set_formula_page_msg("保存到因子公式库失败：" + text[:240], "error")
            self._show_errors("保存到因子公式库失败", [text[:300]])
            self._set_status("保存到因子公式库失败：%s" % text[:120], "error")
            return
        if not isinstance(resp, dict) or resp.get("ok") is False:
            errs = self._formula_errors_from(resp, "保存失败")
            text = "；".join(errs[:4])
            self._set_formula_feedback("保存失败：" + text, "error")
            self._set_formula_page_msg("保存到因子公式库失败：" + text, "error")
            self._show_errors("保存到因子公式库失败", errs or ["保存失败"])
            self._set_status("保存到因子公式库失败：%s" % text[:120], "error")
            return
        saved_entry = resp.get("formula") if isinstance(resp.get("formula"), dict) else None
        saved_id = str((saved_entry or {}).get("id") or self._formula_editing_id or "")
        if saved_id:
            self._formula_editing_id = saved_id
        created = resp.get("created")
        if created is None:
            created = not existing
        verb = "已保存到因子公式库" if created else "已更新因子公式库"
        msg = "%s：%s" % (verb, name)
        self._set_formula_feedback("公式已保存到因子公式库（可继续校验/预览）", "success")
        self._set_formula_page_msg(msg + ("（id=%s）" % saved_id if saved_id else ""), "success")
        self._set_status(msg + "（%s）" % time.strftime("%H:%M:%S"), "success")
        self._load_formula_library(silent=True)
        self._set_formula_page_msg(msg + ("（id=%s）" % saved_id if saved_id else "") + "；可在右侧公式库快捷载入/加入方案", "success")

    # ---- 因子公式库 ----
    def _load_formula_library(self, *, silent: bool = False) -> bool:
        if not hasattr(self, "formula_lib_layout"):
            return False
        lister = getattr(self.bridge, "list_factor_formulas", None)
        if not callable(lister):
            self._formula_library = []
            self._formula_library_loaded = True
            self._formula_library_error = "当前版本不支持因子公式库（bridge.list_factor_formulas 不可用）"
            self._render_formula_library()
            return False
        try:
            resp = lister() or {}
            rows = resp.get("formulas") if isinstance(resp, dict) else None
            if not isinstance(rows, list):
                raise ValueError("返回格式异常（缺 formulas 数组）")
            self._formula_library = [copy.deepcopy(x) for x in rows if isinstance(x, dict)]
            self._formula_library_loaded = True
            self._formula_library_error = ""
        except Exception as exc:
            msg, _info = error_text(exc)
            self._formula_library_error = "读取因子公式库失败：" + str(msg or exc)
            self._formula_library_loaded = True
            self._render_formula_library()
            if not silent:
                self._set_status(self._formula_library_error, "error")
            return False
        self._render_formula_library()
        if not silent:
            self._set_status("因子公式库已刷新：共 %d 条" % len(self._formula_library), "success")
        return True

    def _render_formula_library(self) -> None:
        layout = getattr(self, "formula_lib_layout", None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._formula_lib_cards = []
        err_lbl = getattr(self, "formula_lib_error_lbl", None)
        if err_lbl is not None:
            if self._formula_library_error:
                err_lbl.setText(self._formula_library_error)
                err_lbl.setVisible(True)
            else:
                err_lbl.setVisible(False)
                err_lbl.setText("")
        self.formula_lib_count_lbl.setText("共 %d 条" % len(self._formula_library))
        if not self._formula_library:
            empty = QLabel(
                "因子公式库还是空的。\n\n在左侧填写名称/公式，点击「保存到因子公式库」；保存后可在此「载入」快捷调用，或「加入当前方案」直接生成 formula 因子并保存方案。\n\n提示：来自 AI 生成或社区指标（community(...)）的公式也可保存到公式库。",
                self.formula_lib_host,
            )
            empty.setObjectName("formulaLibEmpty")
            empty.setWordWrap(True)
            empty.setFont(theme.font(10, ui=self._ui))
            empty.setStyleSheet("color: %s; padding: 10px;" % self._c["muted"])
            layout.addWidget(empty)
            layout.addStretch(1)
            return
        for entry in self._formula_library:
            card = FactorFormulaLibraryCard(
                entry,
                palette=self._c,
                ui=self._ui,
                on_load=self._on_formula_lib_load,
                on_add=self._on_formula_lib_add_to_scheme,
                on_delete=self._on_formula_lib_delete,
                on_copy=self._on_formula_lib_copy,
                parent=self.formula_lib_host,
            )
            layout.addWidget(card)
            self._formula_lib_cards.append(card)
        layout.addStretch(1)

    def _on_formula_lib_refresh_clicked(self, *_args) -> None:
        if getattr(self, "_busy", False):
            return
        self._load_formula_library()

    def _on_formula_lib_load(self, entry: Dict[str, Any]) -> None:
        if getattr(self, "_busy", False):
            return
        formula = " ".join(str(entry.get("formula") or "").split())
        self._formula_syncing = True
        try:
            self.formula_name_edit.setText(str(entry.get("name") or ""))
            self.formula_category_edit.setText(str(entry.get("category") or ""))
            self.formula_desc_edit.setText(str(entry.get("description") or ""))
            self.formula_name_edit.setCursorPosition(0)
            self.formula_category_edit.setCursorPosition(0)
            self.formula_desc_edit.setCursorPosition(0)
            self.formula_edit.setPlainText(formula)
        finally:
            self._formula_syncing = False
        self._formula_editing_id = str(entry.get("id") or "") or None
        self._formula_pending_edit_index = None
        self._formula_pending_return_to_factors = False
        self._sync_formula_pending_edit_ui()
        self._formula_validation_state = "unknown"
        self.formula_char_lbl.setText("%d / %d" % (len(formula), CUSTOM_FORMULA_MAX_EXPR_LEN))
        self._clear_formula_preview("已载入公式，请重新校验/预览")
        self._set_formula_feedback("已载入公式库条目「%s」；修改后保存将更新该条目（id=%s）" % (entry.get("name") or entry.get("id"), entry.get("id") or "—"), "info")
        self._set_formula_page_msg("已载入公式：%s（可修改后校验/预览；保存将更新原条目）" % (entry.get("name") or entry.get("id")), "info")
        self._clear_error()
        self._set_status("已载入因子公式：%s" % (entry.get("name") or entry.get("id")), "info")
        self.formula_edit.setFocus()
        try:
            self.formula_editor_scroll.verticalScrollBar().setValue(0)
        except Exception:
            pass

    def _on_formula_lib_copy(self, entry: Dict[str, Any]) -> None:
        formula = " ".join(str(entry.get("formula") or "").split())
        try:
            QApplication.clipboard().setText(formula)
        except Exception:
            pass
        msg = "已复制公式到剪贴板：%s" % (entry.get("name") or entry.get("id") or "")
        self._set_formula_page_msg(msg, "success")
        self._set_status(msg, "success")

    def _on_formula_lib_delete(self, entry: Dict[str, Any]) -> None:
        if getattr(self, "_busy", False):
            return
        name = str(entry.get("name") or entry.get("id") or "")
        fid = str(entry.get("id") or "")
        answer = QMessageBox.question(
            self,
            "删除因子公式",
            "确定从因子公式库删除「%s」吗？\n\n只删除公式库条目；不影响当前方案中已加入的因子，也不影响旧因子库。" % name,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        deleter = getattr(self.bridge, "delete_factor_formula", None)
        if not callable(deleter):
            msg = "当前版本不支持删除因子公式（bridge.delete_factor_formula 不可用）"
            self._set_formula_page_msg("删除失败：" + msg, "error")
            self._set_status(msg, "error")
            return
        try:
            resp = deleter({"id": fid}) or {}
        except Exception as exc:
            emsg, _info = error_text(exc)
            text = "删除因子公式库条目失败：" + str(emsg or exc)
            self._set_formula_page_msg(text[:240], "error")
            self._show_errors("删除因子公式库条目失败", [str(emsg or exc)[:300]])
            self._set_status(text[:160], "error")
            return
        if isinstance(resp, dict) and resp.get("ok") is False:
            errs = self._formula_errors_from(resp, "删除失败")
            self._set_formula_page_msg("删除因子公式库条目失败：" + "；".join(errs[:3]), "error")
            self._set_status("删除因子公式库条目失败", "error")
            return
        if self._formula_editing_id == fid:
            self._formula_editing_id = None
        self._load_formula_library(silent=True)
        msg = "已从因子公式库删除：%s" % name
        self._set_formula_page_msg(msg + "（不影响当前方案中已加入的因子）", "success")
        self._set_status(msg, "success")

    # ---- 公式库 → 加入当前方案（formula 因子 + save_scheme） ----
    def _unique_formula_factor_name(self, base: str) -> str:
        base = (base or "公式因子").strip() or "公式因子"
        base = base[:80]
        used = {str(f.get("name") or "") for f in (self._draft.get("factors") or []) if isinstance(f, dict)}
        if base not in used:
            return base
        for i in range(2, 100):
            suffix = "（%d）" % i
            candidate = base[: max(1, 80 - len(suffix))] + suffix
            if candidate not in used:
                return candidate
        return base[:72] + "_" + uuid.uuid4().hex[:6]

    def _formula_factor_id_for(self, entry: Dict[str, Any]) -> str:
        taken = {str(f.get("id") or "") for f in (self._draft.get("factors") or []) if isinstance(f, dict)}
        raw = str(entry.get("id") or entry.get("name") or "formula").strip().lower()
        raw = re.sub(r"[^a-z0-9_]+", "_", raw).strip("_")
        if not raw or not raw[0].isalpha():
            raw = "fl_" + raw
        if len(raw) < 2:
            raw = "fl_" + raw
        raw = raw[:32]
        return _unique_draft_factor_id(raw, taken)

    def _on_formula_lib_add_to_scheme(self, entry: Dict[str, Any]) -> None:
        if getattr(self, "_busy", False):
            return
        self._clear_error()
        name = str(entry.get("name") or "公式因子").strip() or "公式因子"
        formula = " ".join(str(entry.get("formula") or "").split())
        errors: List[str] = []
        if not formula:
            errors.append("公式库条目的公式为空")
        elif len(formula) > CUSTOM_FORMULA_MAX_EXPR_LEN:
            errors.append("公式过长（上限 %d 字符）" % CUSTOM_FORMULA_MAX_EXPR_LEN)
        if not errors:
            validator = getattr(self.bridge, "validate_factor_formula", None)
            if callable(validator):
                try:
                    vresp = validator({"formula": formula}) or {}
                except Exception as exc:
                    vmsg, _info = error_text(exc)
                    errors.append("公式校验异常：" + str(vmsg or exc))
                else:
                    if isinstance(vresp, dict) and vresp.get("ok") is not True:
                        errors.extend(self._formula_errors_from(vresp, "公式校验未通过"))
            if not errors:
                errors.extend(formula_client_errors(formula))
        if errors:
            text = "；".join(errors[:4])
            self._set_formula_page_msg("无法从因子公式库加入方案：" + text, "error")
            self._show_errors("无法从因子公式库加入当前方案", errors)
            self._set_status("无法从因子公式库加入方案：%s" % text[:120], "error")
            return
        factors = self._draft.get("factors")
        if not isinstance(factors, list):
            factors = []
            self._draft["factors"] = factors
        pending_idx = getattr(self, "_formula_pending_edit_index", None)
        pending_edit = (
            isinstance(pending_idx, int) and 0 <= pending_idx < len(factors)
            and isinstance(factors[pending_idx], dict) and _is_formula_factor(factors[pending_idx])
        )
        return_to_factors = bool(getattr(self, "_formula_pending_return_to_factors", False))
        if pending_edit:
            old = factors[pending_idx]
            fid = str(old.get("id") or "")
            fname = name or str(old.get("name") or fid or "公式因子")
            updated = dict(old)
            updated.update({
                "name": fname,
                "kind": "formula",
                "formula": formula,
                "description": str(entry.get("description") or ""),
                "source": "user",
                "enabled": bool(old.get("enabled", True)),
            })
            factors[pending_idx] = updated
            self._formula_pending_edit_index = None
            self._sync_formula_pending_edit_ui()
            self._after_structure_change()
            self._pending_formula_add = {"name": fname, "id": fid, "action": "edit", "return_to_factors": return_to_factors}
            self._set_formula_page_msg("已更新当前因子草稿：%s（id=%s），正在保存方案…" % (fname, fid), "info")
            self._start_save(False)
            if not self._busy:
                self._pending_formula_add = None
                self._set_formula_page_msg("已更新当前因子草稿：%s（id=%s），但方案未启动保存/未通过校验，见上方错误或提示" % (fname, fid), "warn")
            return
        fid = self._formula_factor_id_for(entry)
        fname = self._unique_formula_factor_name(name)
        factor: Dict[str, Any] = {
            "id": fid,
            "name": fname,
            "kind": "formula",
            "formula": formula,
            "description": str(entry.get("description") or ""),
            "enabled": True,
        }
        src = str(entry.get("source") or "").strip()
        factor["source"] = src if src in ("ai", "local-demo", "user") else "user"
        factors.append(factor)
        self._after_structure_change()
        self._pending_formula_add = {"name": fname, "id": fid, "action": "add", "return_to_factors": return_to_factors}
        self._set_formula_page_msg("已加入当前方案草稿：%s（id=%s），正在保存方案…" % (fname, fid), "info")
        self._start_save(False)
        if not self._busy:
            self._pending_formula_add = None
            tail = "（方案未启动保存/未通过校验，见上方错误或提示）"
            self._set_formula_page_msg("已加入当前方案草稿：%s（id=%s）%s" % (fname, fid, tail), "warn")

    # ------------------------------------------------------------------ 因子库（v4.2）
    def _load_factor_library(self, *, silent: bool = False) -> bool:
        if not hasattr(self, "library_layout"):
            return False
        lister = getattr(self.bridge, "list_factor_library", None)
        if not callable(lister):
            self._factor_library = []
            self._library_loaded = True
            self._library_error = "当前版本不支持本地因子库（bridge.list_factor_library 不可用）"
            self._render_factor_library()
            return False
        try:
            resp = lister() or {}
            rows = resp.get("factors") if isinstance(resp, dict) else None
            if not isinstance(rows, list):
                raise ValueError("因子库返回格式异常（缺少 factors 数组）")
            self._factor_library = [copy.deepcopy(x) for x in rows if isinstance(x, dict)]
            self._library_loaded = True
            self._library_error = ""
        except Exception as exc:
            msg, _info = error_text(exc)
            self._library_loaded = True
            self._library_error = "读取本地因子库失败：" + (msg or str(exc) or "未知错误")
            self._render_factor_library()
            if not silent:
                self._set_status(self._library_error, "error")
            return False
        self._render_factor_library()
        if not silent:
            self._set_status("因子库已刷新：共 %d 个已保存因子" % len(self._factor_library), "success")
        return True

    def _library_add_plan(self, entry: Any) -> Dict[str, Any]:
        factor = _library_entry_factor(entry)
        errs = _factor_definition_errors(factor)
        if errs:
            return {"action": "invalid", "errors": errs, "factor": factor}
        fid = str(factor.get("id") or "")
        existing = {
            str(f.get("id") or ""): f
            for f in (self._draft.get("factors") or [])
            if isinstance(f, dict) and f.get("id")
        }
        if fid in existing:
            if _factor_core_signature(existing[fid]) == _factor_core_signature(factor):
                return {"action": "same", "factor": factor, "id": fid}
            new_id = _unique_draft_factor_id(fid, list(existing.keys()))
            factor = copy.deepcopy(factor)
            factor["id"] = new_id
            return {"action": "conflict", "factor": factor, "original_id": fid, "new_id": new_id}
        return {"action": "new", "factor": factor, "id": fid}

    def _render_factor_library(self) -> None:
        if not hasattr(self, "library_layout"):
            return
        while self.library_layout.count():
            item = self.library_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._library_cards = []
        self._library_filtered = []
        query = self.library_search_edit.text().strip().lower()
        for entry in self._factor_library:
            if not isinstance(entry, dict):
                continue
            hay = " ".join(
                [
                    str(entry.get("name") or ""),
                    str(entry.get("id") or ""),
                    str(entry.get("formula") or ""),
                    str(entry.get("description") or ""),
                    str(entry.get("indicator") or ""),
                ]
            ).lower()
            if query and not all(tok in hay for tok in query.split()):
                continue
            self._library_filtered.append(entry)

        if self._library_error:
            self.library_load_lbl.setText(self._library_error + "（可点「刷新」重试；不影响当前方案编辑）")
            self.library_load_lbl.show()
        else:
            self.library_load_lbl.setText("")
            self.library_load_lbl.hide()

        self.library_empty_lbl: Optional[QLabel] = None
        if not self._library_filtered:
            if self._library_error:
                text = "因子库暂不可用：" + self._library_error
            elif not self._factor_library:
                text = (
                    "因子库还是空的。\n"
                    "• 使用「✨ AI 生成因子」生成成功后会自动保存到本地因子库；\n"
                    "• 或在「添加 / 编辑因子」时勾选「同时保存到本地因子库」；\n"
                    "• 也可点击右上「保存当前方案全部因子到库」。"
                )
            else:
                text = "没有匹配「%s」的因子。可清空搜索，或点「刷新」重新读取。" % self.library_search_edit.text().strip()
            empty = QLabel(text, self.library_host)
            empty.setObjectName("emptyHint")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setMinimumHeight(120)
            empty.setFont(theme.font(11, ui=self._ui))
            empty.setStyleSheet(
                f"color: {self._c['muted']}; font-size: 11px; border: 1px dashed {self._c['border']}; border-radius: 4px; padding: 12px;"
            )
            self.library_layout.addWidget(empty)
            self.library_empty_lbl = empty
        else:
            for entry in self._library_filtered:
                plan = self._library_add_plan(entry)
                card = FactorLibraryCard(
                    entry,
                    palette=self._c,
                    ui=self._ui,
                    in_scheme_same=(plan.get("action") == "same"),
                    conflict_new_id=(str(plan.get("new_id") or "") if plan.get("action") == "conflict" else ""),
                    on_add=self._on_library_add_factor,
                    on_edit=self._on_library_edit_factor,
                    on_delete=self._on_library_delete_factor,
                    parent=self.library_host,
                )
                self.library_layout.addWidget(card)
                self._library_cards.append(card)
        self.library_layout.addStretch(1)
        total = len(self._factor_library)
        shown = len(self._library_filtered)
        if self._library_error:
            self.library_count_lbl.setText("因子库不可用")
        elif query:
            self.library_count_lbl.setText("显示 %d / 共 %d 个已保存因子" % (shown, total))
        else:
            self.library_count_lbl.setText("共 %d 个已保存因子" % total)

    def _on_library_refresh_clicked(self, *_args) -> None:
        if self._busy:
            return
        self._load_factor_library()

    def _on_library_save_all_clicked(self, *_args) -> None:
        if self._busy:
            return
        saver = getattr(self.bridge, "save_factor_library", None)
        if not callable(saver):
            self._set_status("当前版本不支持本地因子库（bridge.save_factor_library 不可用）", "error")
            return
        factors = [f for f in (self._draft.get("factors") or []) if isinstance(f, dict)]
        ok_count = 0
        fails: List[str] = []
        for factor in factors:
            try:
                resp = saver({"factor": copy.deepcopy(factor)}) or {}
                if isinstance(resp, dict) and resp.get("ok") is False:
                    raise RuntimeError(str(resp.get("message") or resp.get("error") or "保存失败"))
                ok_count += 1
            except Exception as exc:
                msg, _info = error_text(exc)
                fails.append("%s：%s" % (factor.get("name") or factor.get("id"), msg or str(exc)))
        self._load_factor_library(silent=True)
        if fails:
            self._set_status(
                "已保存 %d 个因子到因子库，失败 %d 个：%s" % (ok_count, len(fails), "；".join(fails[:2])),
                "warn" if ok_count else "error",
            )
        elif ok_count:
            self._set_status("已保存 %d 个因子到因子库" % ok_count, "success")
        else:
            self._set_status("当前方案没有可保存的因子", "warn")

    def _on_library_add_factor(self, entry: Any) -> None:
        if self._busy:
            return
        plan = self._library_add_plan(entry)
        action = plan.get("action")
        name = str((plan.get("factor") or {}).get("name") or (entry or {}).get("name") or "未命名因子")
        if action == "same":
            self._set_status("该因子已在当前方案中（内容相同）：%s" % name, "info")
            return
        if action == "invalid":
            errs = [str(e) for e in (plan.get("errors") or ["因子定义非法"])]
            self._show_errors("无法从因子库添加因子", errs)
            self._set_status("无法从因子库添加因子：校验未通过", "error")
            return
        factor = copy.deepcopy(plan.get("factor") or {})
        if not isinstance(self._draft.get("factors"), list):
            self._draft["factors"] = []
        self._draft["factors"].append(factor)
        self._clear_error()
        self._after_structure_change()
        suffix = ""
        if action == "conflict":
            suffix = "（id 冲突，已改用 %s）" % plan.get("new_id")
        self._change_status("已从因子库添加：%s%s" % (name, suffix))

    def _on_library_delete_factor(self, entry: Any) -> None:
        if self._busy:
            return
        fid = str((entry or {}).get("id") or "")
        name = str((entry or {}).get("name") or fid or "未命名因子")
        if not fid:
            return
        answer = QMessageBox.question(
            self,
            "删除因子库条目",
            "确定从本地因子库删除「%s」（%s）吗？\n\n此操作只删除因子库条目，不影响当前方案中已加入的因子。" % (name, fid),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        deleter = getattr(self.bridge, "delete_factor_library", None)
        if not callable(deleter):
            self._show_errors("无法删除因子库条目", ["当前版本不支持本地因子库（bridge.delete_factor_library 不可用）"])
            self._set_status("当前版本不支持本地因子库", "error")
            return
        try:
            deleter({"id": fid})
        except Exception as exc:
            msg, _info = error_text(exc)
            self._show_errors("删除因子库条目失败", [msg or str(exc) or "未知错误"])
            self._set_status("删除因子库条目失败：" + (msg or str(exc) or "未知错误"), "error")
            return
        self._load_factor_library(silent=True)
        self._set_status("已从因子库删除：%s" % name, "success")

    def _on_library_edit_factor(self, entry: Any) -> None:
        if self._busy:
            return
        old_id = str((entry or {}).get("id") or "")
        factor = _library_entry_factor(entry)
        lib_ids = [str(x.get("id") or "") for x in self._factor_library if isinstance(x, dict) and x.get("id")]
        dlg = FactorEditDialog(
            self._indicators,
            lib_ids,
            factor=factor,
            parent=self,
            ui=self._ui,
            bridge=self.bridge,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        _formula_req = getattr(dlg, "formula_page_request", None)
        if isinstance(_formula_req, dict):
            self._open_formula_editor_from_factor_dialog(_formula_req, edit_index=None)
            return
        updated = dlg.factor()
        if not isinstance(updated, dict):
            return
        status = dlg.library_save_status() if hasattr(dlg, "library_save_status") else {}
        saved = bool(status.get("saved"))
        saver = getattr(self.bridge, "save_factor_library", None)
        if not saved:
            if not callable(saver):
                self._set_status("当前版本不支持本地因子库", "error")
                return
            try:
                resp = saver({"factor": copy.deepcopy(updated)}) or {}
                saved = not (isinstance(resp, dict) and resp.get("ok") is False)
            except Exception as exc:
                msg, _info = error_text(exc)
                self._show_errors("保存因子库条目失败", [msg or str(exc) or "未知错误"])
                self._set_status("保存因子库条目失败：" + (msg or str(exc) or "未知错误"), "error")
                return
        if saved and old_id and str(updated.get("id") or "") != old_id:
            deleter = getattr(self.bridge, "delete_factor_library", None)
            if callable(deleter):
                try:
                    deleter({"id": old_id})
                except Exception:
                    pass
        self._load_factor_library(silent=True)
        self._set_status("已更新因子库条目：%s" % (updated.get("name") or updated.get("id")), "success")

    def _factor_library_after_dialog(self, dlg: Any) -> str:
        """读取 FactorEditDialog 的存库结果：刷新库并返回状态栏后缀（失败只提示、不影响加入方案）。"""
        try:
            status = dlg.library_save_status() if hasattr(dlg, "library_save_status") else {}
        except Exception:
            status = {}
        if not isinstance(status, dict):
            status = {}
        if status.get("error") or status.get("saved") or status.get("auto_saved"):
            self._load_factor_library(silent=True)
        if status.get("error"):
            return "；⚠ 保存到因子库失败：%s" % status.get("error")
        if status.get("auto_saved"):
            return "；已自动保存到本地因子库"
        if status.get("saved"):
            return "；已保存到因子库"
        return ""

    def _build_meta_card(self) -> QFrame:
        c = self._c
        card = QFrame(self)
        card.setObjectName("studioMeta")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        row1.addWidget(self._field_label("方案名称"))
        self.name_edit = QLineEdit(card)
        self.name_edit.setPlaceholderText("例如：趋势共振")
        self.name_edit.setMaxLength(80)
        self.name_edit.setClearButtonEnabled(True)
        self.name_edit.setMinimumWidth(110)
        self.name_edit.setToolTip("方案名称（必填，最多 80 个字符）")
        self.name_edit.textChanged.connect(lambda text: self._on_meta_text("name", text))
        row1.addWidget(self.name_edit, 1)
        row1.addSpacing(2)
        row1.addWidget(self._field_label("ID"))
        self.id_edit = QLineEdit(card)
        self.id_edit.setObjectName("schemeIdEdit")
        self.id_edit.setFixedWidth(150)
        self.id_edit.setMaxLength(48)
        self.id_edit.setPlaceholderText("小写字母/数字/_/-")
        self.id_edit.textChanged.connect(lambda text: self._on_meta_text("id", text))
        row1.addWidget(self.id_edit)
        row1.addWidget(self._field_label("周期"))
        self.tf_combo = QComboBox(card)
        self.tf_combo.setFixedWidth(74)
        self.tf_combo.setToolTip("回测/实盘使用的 K 线周期")
        self.tf_combo.currentIndexChanged.connect(self._on_timeframe_changed)
        row1.addWidget(self.tf_combo)
        self.enabled_cb = QCheckBox("启用", card)
        self.enabled_cb.setFont(theme.font(11, ui=self._ui))
        self.enabled_cb.setToolTip("停用后该方案不参与策略运行；回测仍可手动运行")
        self.enabled_cb.toggled.connect(self._on_enabled_toggled)
        row1.addWidget(self.enabled_cb)
        row1.addStretch(1)
        v.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(self._field_label("描述"))
        self.desc_edit = QLineEdit(card)
        self.desc_edit.setPlaceholderText("一句话描述策略思路（可选）")
        self.desc_edit.setMaxLength(500)
        self.desc_edit.setClearButtonEnabled(True)
        self.desc_edit.textChanged.connect(lambda text: self._on_meta_text("description", text))
        row2.addWidget(self.desc_edit, 3)
        row2.addWidget(self._field_label("标签"))
        self.tags_edit = QLineEdit(card)
        self.tags_edit.setPlaceholderText("逗号分隔，例如：趋势, EMA, 量能")
        self.tags_edit.setClearButtonEnabled(True)
        self.tags_edit.setMinimumWidth(170)
        self.tags_edit.setToolTip("可选；用逗号分隔多个标签")
        self.tags_edit.textChanged.connect(lambda text: self._on_meta_text("tags", text))
        row2.addWidget(self.tags_edit, 2)
        v.addLayout(row2)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        row3.addWidget(self._field_label("标的"))
        self.symbols_host = QWidget(card)
        self.symbols_host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        row3.addWidget(self.symbols_host)
        self.extra_symbols_lbl = ElidedLabel("", card)
        self.extra_symbols_lbl.setFont(theme.font(10, ui=self._ui))
        self.extra_symbols_lbl.setStyleSheet(f"color: {c['warning']};")
        self.extra_symbols_lbl.setMaximumWidth(180)
        self.extra_symbols_lbl.hide()
        row3.addWidget(self.extra_symbols_lbl, 1)
        self.symbol_count_lbl = ElidedLabel("已选 0 / 6", card)
        self.symbol_count_lbl.setFont(theme.font(10, ui=self._ui))
        self.symbol_count_lbl.setStyleSheet(f"color: {c['muted']};")
        self.symbol_count_lbl.setMaximumWidth(180)
        row3.addWidget(self.symbol_count_lbl)
        v.addLayout(row3)
        return card

    def _fit_meta_controls(self) -> None:
        if not hasattr(self, "editor_area"):
            return
        narrow = self.editor_area.width() < 760
        self.id_edit.setFixedWidth(140 if narrow else 190)
        self.tf_combo.setFixedWidth(74 if narrow else 82)
        count = max(1, len(self._symbol_buttons))
        count_w = min(180, self.symbol_count_lbl.sizeHint().width())
        extra_w = min(120, self.extra_symbols_lbl.sizeHint().width()) if self.extra_symbols_lbl.isVisible() else 0
        available = self.editor_area.width() - 28 - 24 - 44 - count_w - extra_w - 18
        spacing = self.symbols_host.layout().spacing() if self.symbols_host.layout() is not None else 6
        width = max(48, min(88, (available - spacing * (count - 1)) // max(1, count)))
        for button in self._symbol_buttons.values():
            button.setFixedWidth(width)

    def _fit_tab_headers(self) -> None:
        if not hasattr(self, "editor_area") or not hasattr(self, "signal_head_hint"):
            return
        width = self.editor_area.width()
        self.signal_head_hint.setVisible(width >= 760)
        self.json_head_hint.setVisible(width >= 720)
        self.json_state_lbl.setVisible(width >= 620)

    def _build_factors_tab(self) -> QWidget:
        c = self._c
        page = QWidget()
        page.setObjectName("studioTabPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("因子定义", page)
        title.setFont(theme.font(13, bold=True, ui=self._ui))
        title.setStyleSheet(f"color: {c['text']};")
        head.addWidget(title)
        self.factor_stats_lbl = QLabel("", page)
        self.factor_stats_lbl.setFont(theme.font(10, ui=self._ui))
        self.factor_stats_lbl.setStyleSheet(f"color: {c['muted']};")
        self.factor_stats_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.factor_stats_lbl.setMinimumWidth(0)
        head.addWidget(self.factor_stats_lbl, 1)
        self.ai_generate_factor_btn = QPushButton("✨ AI 生成因子", page)
        self.ai_generate_factor_btn.setObjectName("studioAiGenerateFactorBtn")
        self.ai_generate_factor_btn.setProperty("variant", "primary")
        self.ai_generate_factor_btn.setFixedHeight(28)
        self.ai_generate_factor_btn.setAutoDefault(False)
        self.ai_generate_factor_btn.setToolTip(
            "用自然语言描述生成自定义公式因子（AI 生成 / 本地演示；仅填入添加因子对话框，确认后才加入草稿，不自动保存）"
        )
        self.ai_generate_factor_btn.clicked.connect(self._on_ai_generate_factor)
        head.addWidget(self.ai_generate_factor_btn)
        self.add_factor_btn = QPushButton("＋ 添加因子", page)
        self.add_factor_btn.setProperty("variant", "primary")
        self.add_factor_btn.setFixedHeight(28)
        self.add_factor_btn.setAutoDefault(False)
        self.add_factor_btn.setToolTip("添加一个指标因子并设置参数")
        self.add_factor_btn.clicked.connect(self._on_add_factor)
        head.addWidget(self.add_factor_btn)
        self.add_formula_factor_btn = QPushButton("＋ 公式因子", page)
        self.add_formula_factor_btn.setObjectName("addFormulaFactorBtn")
        self.add_formula_factor_btn.setFixedHeight(28)
        self.add_formula_factor_btn.setAutoDefault(False)
        self.add_formula_factor_btn.setToolTip("用因子公式页（K线卡片/社区指标/预览/公式库）添加 formula 因子")
        self.add_formula_factor_btn.clicked.connect(
            lambda _c=False: self._open_formula_editor_from_factor_dialog(
                {"name": "", "formula": "", "description": "", "category": "", "source": "user"}, edit_index=None
            )
        )
        head.addWidget(self.add_formula_factor_btn)
        lay.addLayout(head)

        self.factor_scroll = QScrollArea(page)
        self.factor_scroll.setWidgetResizable(True)
        self.factor_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.factor_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.factor_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.factor_host = QWidget()
        self.factor_host.setObjectName("factorHost")
        self.factor_layout = QVBoxLayout(self.factor_host)
        self.factor_layout.setContentsMargins(0, 0, 6, 0)
        self.factor_layout.setSpacing(6)
        self.factor_scroll.setWidget(self.factor_host)
        lay.addWidget(self.factor_scroll, 1)
        return page

    def _build_signals_tab(self) -> QWidget:
        c = self._c
        page = QWidget()
        page.setObjectName("studioTabPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("信号逻辑", page)
        title.setFont(theme.font(13, bold=True, ui=self._ui))
        title.setStyleSheet(f"color: {c['text']};")
        head.addWidget(title)
        self.signal_stats_lbl = QLabel("", page)
        self.signal_stats_lbl.setFont(theme.font(10, ui=self._ui))
        self.signal_stats_lbl.setStyleSheet(f"color: {c['muted']};")
        self.signal_stats_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.signal_stats_lbl.setMinimumWidth(0)
        head.addWidget(self.signal_stats_lbl, 1)
        hint = QLabel("组合方式 all / any  ·  至少配置一个入场信号", page)
        self.signal_head_hint = hint
        hint.setFont(theme.font(10, ui=self._ui))
        hint.setStyleSheet(f"color: {c['muted']};")
        head.addWidget(hint)
        self.graph_edit_btn = QPushButton("图形化编辑", page)
        self.graph_edit_btn.setFont(theme.font(10, ui=self._ui))
        self.graph_edit_btn.setFixedHeight(26)
        self.graph_edit_btn.setAutoDefault(False)
        self.graph_edit_btn.setToolTip("切换到「图形化关联」编辑器：拖因子/条件节点、编辑 ALL/ANY/NOT")
        self.graph_edit_btn.clicked.connect(self._on_open_graph_tab)
        head.addWidget(self.graph_edit_btn)
        lay.addLayout(head)

        self.signal_warning_lbl = QLabel("", page)
        self.signal_warning_lbl.setFont(theme.font(11, ui=self._ui))
        self.signal_warning_lbl.setStyleSheet(f"color: {c['warning']};")
        self.signal_warning_lbl.setWordWrap(True)
        self.signal_warning_lbl.hide()
        lay.addWidget(self.signal_warning_lbl)

        self.signal_scroll = QScrollArea(page)
        self.signal_scroll.setWidgetResizable(True)
        self.signal_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.signal_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.signal_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.signal_host = QWidget()
        self.signal_host.setObjectName("signalHost")
        self.signal_layout = QVBoxLayout(self.signal_host)
        self.signal_layout.setContentsMargins(0, 0, 6, 0)
        self.signal_layout.setSpacing(6)
        self.signal_scroll.setWidget(self.signal_host)
        lay.addWidget(self.signal_scroll, 1)
        return page

    def _build_json_tab(self) -> QWidget:
        c = self._c
        page = QWidget()
        page.setObjectName("studioTabPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("JSON 源码", page)
        title.setFont(theme.font(13, bold=True, ui=self._ui))
        title.setStyleSheet(f"color: {c['text']};")
        head.addWidget(title)
        hint = QLabel("完整方案 JSON · 支持嵌套 all / any / not 高级信号", page)
        self.json_head_hint = hint
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hint.setMinimumWidth(0)
        hint.setFont(theme.font(10, ui=self._ui))
        hint.setStyleSheet(f"color: {c['muted']};")
        head.addWidget(hint, 1)
        self.json_state_lbl = QLabel("已与草稿同步", page)
        self.json_state_lbl.setFont(theme.font(10, ui=self._ui))
        self.json_state_lbl.setStyleSheet(f"color: {c['muted']};")
        head.addWidget(self.json_state_lbl)
        self.json_format_btn = QPushButton("格式化", page)
        self.json_format_btn.setFixedHeight(28)
        self.json_format_btn.setAutoDefault(False)
        self.json_format_btn.setToolTip("按 2 空格缩进重新格式化当前 JSON（不改变草稿）")
        self.json_format_btn.clicked.connect(self._on_format_json_clicked)
        head.addWidget(self.json_format_btn)
        self.json_apply_btn = QPushButton("从源码应用到草稿", page)
        self.json_apply_btn.setProperty("variant", "primary")
        self.json_apply_btn.setFixedHeight(28)
        self.json_apply_btn.setAutoDefault(False)
        self.json_apply_btn.setToolTip("解析并基本校验后写回草稿（Ctrl+Enter）")
        self.json_apply_btn.clicked.connect(self._on_apply_json_clicked)
        head.addWidget(self.json_apply_btn)
        lay.addLayout(head)

        self.json_edit = JsonCodeEdit(c, page)
        self.json_edit.textChanged.connect(self._on_json_text_changed)
        lay.addWidget(self.json_edit, 1)
        self._json_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.json_edit)
        self._json_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._json_shortcut.activated.connect(self._on_apply_json_clicked)

        foot = QLabel("语法错误会标出行号 / 列号；语义校验在应用与保存时执行。高级嵌套逻辑可在此直接编辑并应用。", page)
        foot.setFont(theme.font(10, ui=self._ui))
        foot.setStyleSheet(f"color: {c['muted']};")
        foot.setWordWrap(True)
        lay.addWidget(foot)
        return page

    def _build_footer(self) -> QFrame:
        c = self._c
        footer = QFrame(self)
        footer.setObjectName("studioFooter")
        fv = QVBoxLayout(footer)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(0)
        self.busy_bar = QProgressBar(footer)
        self.busy_bar.setObjectName("studioBusy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedHeight(3)
        self.busy_bar.hide()
        fv.addWidget(self.busy_bar)
        fh = QHBoxLayout()
        fh.setContentsMargins(16, 8, 14, 8)
        fh.setSpacing(8)
        self.status_lbl = ElidedLabel("就绪", footer)
        self.status_lbl.setFont(theme.font(11, ui=self._ui))
        self.status_lbl.setStyleSheet(f"color: {c['muted']};")
        fh.addWidget(self.status_lbl, 1)
        self.save_btn = QPushButton("保存方案", footer)
        self.save_btn.setMinimumWidth(96)
        self.save_btn.setFixedHeight(30)
        self.save_btn.setAutoDefault(False)
        self.save_btn.setToolTip("校验并保存方案（Ctrl+S）")
        self.save_btn.clicked.connect(self._on_save_clicked)
        fh.addWidget(self.save_btn)
        self.save_backtest_btn = QPushButton("保存并回测", footer)
        self.save_backtest_btn.setProperty("variant", "primary")
        self.save_backtest_btn.setMinimumWidth(118)
        self.save_backtest_btn.setFixedHeight(30)
        self.save_backtest_btn.setAutoDefault(False)
        self.save_backtest_btn.setToolTip("保存 → 设为当前方案 → 切换回测模式 → 运行回测（异步）")
        self.save_backtest_btn.clicked.connect(self._on_save_and_backtest_clicked)
        fh.addWidget(self.save_backtest_btn)
        fv.addLayout(fh)
        self._save_shortcut = QShortcut(QKeySequence("Ctrl+S"), self)
        self._save_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._save_shortcut.activated.connect(self._on_save_clicked)
        return footer

    # ------------------------------------------------------------------ 启动加载
    def _load_indicators(self) -> None:
        try:
            rows = self.bridge.indicators() or []
        except Exception:
            rows = []
        self._indicators = [dict(item) for item in rows if isinstance(item, dict)]
        self._meta_by_id = {
            str(item.get("id")): item for item in self._indicators if item.get("id")
        }

    def _load_symbols(self) -> None:
        symbols: List[str] = []
        try:
            controller = self.bridge.controller
            getter = getattr(controller, "get_symbols", None)
            raw = getter() if callable(getter) else None
            rows = raw.get("symbols") if isinstance(raw, dict) else raw
            for row in rows or []:
                if isinstance(row, dict) and row.get("symbol"):
                    symbols.append(str(row["symbol"]))
                elif isinstance(row, str) and row.strip():
                    symbols.append(row.strip())
        except Exception:
            symbols = []
        if symbols:
            # 去重保序
            seen = set()
            self._known_symbols = [s for s in symbols if not (s in seen or seen.add(s))]
        else:
            self._known_symbols = list(_DEFAULT_SYMBOLS)

    def _build_symbol_chips(self) -> None:
        if not hasattr(self, "symbols_host"):
            return
        layout = self.symbols_host.layout()
        if layout is None:
            layout = QHBoxLayout(self.symbols_host)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4)
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._symbol_buttons = {}
        for symbol in self._known_symbols:
            parts = symbol.split("-")
            label = f"{parts[0]}/{parts[1]}" if len(parts) >= 2 else symbol
            btn = QPushButton(label, self.symbols_host)
            btn.setCheckable(True)
            btn.setProperty("variant", "tool")
            btn.setFont(theme.font(11, ui=self._ui))
            btn.setFixedHeight(27)
            btn.setFixedWidth(88)
            btn.setAutoDefault(False)
            btn.setToolTip(symbol)
            btn.clicked.connect(lambda checked, sym=symbol: self._on_symbol_toggled(sym, checked))
            layout.addWidget(btn)
            self._symbol_buttons[symbol] = btn
        layout.addStretch(1)

    def _fetch_library(self) -> None:
        try:
            raw = self.bridge.controller.list_schemes() or {}
        except Exception:
            raw = None
        if isinstance(raw, dict) and ("schemes" in raw or "active_scheme_id" in raw):
            schemes = raw.get("schemes") or []
            self._schemes = [dict(item) for item in schemes if isinstance(item, dict)]
            if "active_scheme_id" in raw:
                value = raw.get("active_scheme_id")
                self._active_scheme_id = str(value) if value else None
        elif isinstance(raw, list):
            self._schemes = [dict(item) for item in raw if isinstance(item, dict)]
        else:
            try:
                rows = self.bridge.schemes() or []
                self._schemes = [dict(item) for item in rows if isinstance(item, dict)]
            except Exception:
                pass

    def _bootstrap(self) -> None:
        self._load_indicators()
        self._load_symbols()
        self._build_symbol_chips()
        self._fetch_library()
        known = {str(s.get("id")) for s in self._schemes}
        target: Optional[str] = None
        if self._requested_id and self._requested_id in known:
            target = self._requested_id
        elif self._active_scheme_id and self._active_scheme_id in known:
            target = self._active_scheme_id
        elif self._schemes:
            target = str(self._schemes[0].get("id") or "") or None
        scheme: Optional[Dict[str, Any]] = None
        boot_error: Optional[str] = None
        if target:
            try:
                scheme = self.bridge.scheme(target)
            except Exception as exc:
                msg, _info = error_text(exc)
                boot_error = msg
        if isinstance(scheme, dict) and scheme:
            if not scheme.get("id"):
                scheme["id"] = target
            self._load_draft(scheme, is_new=False)
        else:
            self._load_draft(self._make_new_draft(), is_new=True)
        if boot_error:
            self._show_errors("无法打开方案「%s」" % target, [boot_error])
            self._set_status("方案载入失败，已创建新草稿", "error")
        else:
            self._set_status("就绪 · 方案库 %d 个方案" % len(self._schemes), "muted")
        self._load_factor_library(silent=True)
        self._load_formula_library(silent=True)
        self._load_community_indicators(silent=True)

    # ------------------------------------------------------------------ 草稿工具
    def _make_new_draft(self) -> Dict[str, Any]:
        used = {str(s.get("id")) for s in self._schemes}
        sid = "scheme_" + uuid.uuid4().hex[:6]
        while sid in used:
            sid = "scheme_" + uuid.uuid4().hex[:6]
        symbols = list(self._known_symbols[:4]) or list(_DEFAULT_SYMBOLS[:4])
        return {
            "schema_version": 1,
            "id": sid,
            "name": "未命名方案",
            "description": "自定义多因子信号方案。",
            "enabled": True,
            "timeframe": "5m",
            "symbols": symbols,
            "tags": [],
            "factors": [
                {
                    "id": "ema_fast",
                    "name": "快线 EMA(9)",
                    "kind": "builtin",
                    "indicator": "ema",
                    "params": {"period": 9, "source": "close"},
                    "enabled": True,
                },
                {
                    "id": "ema_slow",
                    "name": "慢线 EMA(21)",
                    "kind": "builtin",
                    "indicator": "ema",
                    "params": {"period": 21, "source": "close"},
                    "enabled": True,
                },
                {
                    "id": "rsi14",
                    "name": "RSI(14)",
                    "kind": "builtin",
                    "indicator": "rsi",
                    "params": {"period": 14, "source": "close"},
                    "enabled": True,
                },
            ],
            "signals": {
                "long_entry": {
                    "all": [
                        {"left": "ema_fast", "op": "cross_above", "right": {"factor": "ema_slow"}},
                        {"left": "rsi14", "op": ">=", "right": 50},
                    ]
                },
                "short_entry": {
                    "all": [
                        {"left": "ema_fast", "op": "cross_below", "right": {"factor": "ema_slow"}},
                        {"left": "rsi14", "op": "<=", "right": 50},
                    ]
                },
            },
        }

    def _new_draft_summary(self) -> Dict[str, Any]:
        draft = self._draft or {}
        factors = draft.get("factors") if isinstance(draft.get("factors"), list) else []
        return {
            "id": _DRAFT_KEY,
            "name": str(draft.get("name") or "未命名方案"),
            "timeframe": str(draft.get("timeframe") or "—"),
            "factor_count": len(factors),
            "enabled": bool(draft.get("enabled", True)),
            "latest_metrics": None,
        }

    def _load_draft(self, scheme: Dict[str, Any], *, is_new: bool = False) -> None:
        self._draft = copy.deepcopy(scheme) if isinstance(scheme, dict) else {}
        self._original = None if is_new else copy.deepcopy(self._draft)
        self._editing_id = None if is_new else str(self._draft.get("id") or "")
        self._is_new = bool(is_new)
        self._json_dirty = False
        self._clear_error()
        prev = self._syncing
        self._syncing = True
        try:
            self._sync_meta_ui()
            self._rebuild_factor_cards()
            self._rebuild_signal_cards()
            self._refresh_json(force=True)
        finally:
            self._syncing = prev
        self._update_header()
        self._refresh_library()
        self._update_dirty_ui()
        self._sync_graph_editor()
        self._render_factor_library()
        if self._strategy_lab_panel is not None:
            self._strategy_lab_panel.set_scheme(self._draft, self._editing_id)

    def _find_scheme(self, scheme_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if not scheme_id:
            return None
        for scheme in self._schemes:
            if str(scheme.get("id") or "") == str(scheme_id):
                return scheme
        return None

    def _is_dirty(self) -> bool:
        if self._is_new or self._original is None:
            return True
        return _normalized(self._draft) != _normalized(self._original)

    def _has_unsaved(self) -> bool:
        return self._is_dirty() or self._json_dirty

    # ------------------------------------------------------------------ 元信息同步与编辑
    def _sync_meta_ui(self) -> None:
        draft = self._draft if isinstance(self._draft, dict) else {}
        self.name_edit.blockSignals(True)
        self.id_edit.blockSignals(True)
        self.desc_edit.blockSignals(True)
        self.tags_edit.blockSignals(True)
        self.enabled_cb.blockSignals(True)
        self.tf_combo.blockSignals(True)
        try:
            self.name_edit.setText(str(draft.get("name") or ""))
            self.id_edit.setText(str(draft.get("id") or ""))
            self.desc_edit.setText(str(draft.get("description") or ""))
            tags = draft.get("tags") if isinstance(draft.get("tags"), list) else []
            self.tags_edit.setText(", ".join(str(tag) for tag in tags if isinstance(tag, str)))
            self.enabled_cb.setChecked(bool(draft.get("enabled", True)))
            # 周期
            tf = str(draft.get("timeframe") or "5m")
            self.tf_combo.clear()
            for item in TIMEFRAMES:
                self.tf_combo.addItem(item, item)
            if tf not in TIMEFRAMES:
                self.tf_combo.addItem(tf, tf)
            idx = self.tf_combo.findData(tf)
            if idx >= 0:
                self.tf_combo.setCurrentIndex(idx)
            # 标的 chips
            symbols = [str(s) for s in (draft.get("symbols") or []) if isinstance(s, str)]
            for symbol, btn in self._symbol_buttons.items():
                btn.blockSignals(True)
                btn.setChecked(symbol in symbols)
                btn.blockSignals(False)
            extras = [s for s in symbols if s not in self._symbol_buttons]
            if extras:
                self.extra_symbols_lbl.setFullText("另有自定义标的：" + ", ".join(extras))
                self.extra_symbols_lbl.show()
            else:
                self.extra_symbols_lbl.hide()
            self._update_symbol_count()
        finally:
            for widget in (self.name_edit, self.id_edit, self.desc_edit, self.tags_edit, self.enabled_cb, self.tf_combo):
                widget.blockSignals(False)
            # 已有方案 ID 只读
            locked = not self._is_new
            self.id_edit.setReadOnly(locked)
            self.id_edit.setProperty("locked", "true" if locked else "false")
            self.id_edit.setToolTip(
                "已有方案的 ID 不可修改；如需新 ID 请新建方案。"
                if locked
                else "小写字母/数字/下划线/连字符，2–48 位，以字母或数字开头"
            )
            _repolish(self.id_edit)

    def _update_symbol_count(self) -> None:
        symbols = [s for s in (self._draft.get("symbols") or []) if isinstance(s, str)]
        extras = [s for s in symbols if s not in self._symbol_buttons]
        text = f"已选 {len(symbols)} / {len(self._known_symbols)}"
        if extras:
            text += f"（含 {len(extras)} 个自定义）"
        color = self._c["down"] if not symbols else self._c["muted"]
        self.symbol_count_lbl.setFullText(text)
        self.symbol_count_lbl.setStyleSheet(f"color: {color}; font-size: 10px;")

    def _sync_draft_id(self, text: str) -> None:
        self._draft["id"] = text

    def _on_meta_text(self, kind: str, text: str) -> None:
        if self._syncing:
            return
        if kind == "name":
            self._draft["name"] = text
        elif kind == "id":
            self._draft["id"] = text
        elif kind == "description":
            self._draft["description"] = text
        elif kind == "tags":
            raw = text.replace("，", ",")
            tags: List[str] = []
            for part in raw.split(","):
                tag = part.strip()
                if tag and tag not in tags:
                    tags.append(tag)
            self._draft["tags"] = tags
        else:
            return
        self._after_draft_edit()

    def _on_timeframe_changed(self, _index: int) -> None:
        if self._syncing:
            return
        tf = str(self.tf_combo.currentData() or self.tf_combo.currentText() or "")
        if not tf or self._draft.get("timeframe") == tf:
            return
        self._draft["timeframe"] = tf
        self._after_draft_edit()
        self._update_draft_card()

    def _on_enabled_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self._draft["enabled"] = bool(checked)
        self._after_draft_edit()

    def _on_symbol_toggled(self, symbol: str, checked: bool) -> None:
        if self._syncing:
            return
        current = [str(s) for s in (self._draft.get("symbols") or []) if isinstance(s, str)]
        if checked:
            if symbol not in current:
                current.append(symbol)
        else:
            current = [s for s in current if s != symbol]
            if not current:
                btn = self._symbol_buttons.get(symbol)
                if btn is not None:
                    btn.blockSignals(True)
                    btn.setChecked(True)
                    btn.blockSignals(False)
                self._set_status("至少保留 1 个标的", "warn")
                return
        self._draft["symbols"] = current
        self._update_symbol_count()
        self._after_draft_edit()

    def _after_draft_edit(self) -> None:
        self._refresh_json()
        self._update_header()
        self._update_dirty_ui()
        self._update_stats_labels()
        self._sync_graph_editor()
        if self._is_dirty() or self._json_dirty:
            self._set_status("草稿已更新，尚未保存", "warn")
        else:
            self._set_status("草稿与已保存方案一致", "info")

    def _change_status(self, message: str) -> None:
        """结构编辑完成后的状态：仍 dirty 才提示「尚未保存」，净变更归零则提示一致。"""
        if self._is_dirty() or self._json_dirty:
            self._set_status(message + "，尚未保存", "warn")
        else:
            self._set_status(message + "（草稿已与方案库一致）", "info")

    def _update_draft_card(self) -> None:
        card = self._scheme_cards.get(_DRAFT_KEY)
        if card is not None:
            card.update_draft_summary(self._new_draft_summary())

    # ------------------------------------------------------------------ 因子卡片 / 信号卡片
    def _rebuild_factor_cards(self) -> None:
        scroll_value = 0
        try:
            scroll_value = self.factor_scroll.verticalScrollBar().value()
        except Exception:
            pass
        while self.factor_layout.count():
            item = self.factor_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._factor_cards = []
        factors = self._draft.get("factors") if isinstance(self._draft.get("factors"), list) else []
        signals = self._draft.get("signals")
        for index, factor in enumerate(factors):
            if not isinstance(factor, dict):
                continue
            meta = self._meta_by_id.get(str(factor.get("indicator") or ""))
            refs = _count_all_refs(signals, str(factor.get("id") or ""))
            card = FactorCard(index, factor, meta, refs, self._c, self._ui, self.factor_host)
            card.enabled_cb.toggled.connect(
                lambda checked, i=index: self._on_factor_enabled_toggled(i, checked)
            )
            card.edit_btn.clicked.connect(lambda _checked=False, i=index: self._on_edit_factor(i))
            card.delete_btn.clicked.connect(lambda _checked=False, i=index: self._on_delete_factor(i))
            self.factor_layout.addWidget(card)
            self._factor_cards.append(card)
        if not self._factor_cards:
            empty = QLabel("还没有因子 — 点击右上角「＋ 添加因子」开始构建策略。", self.factor_host)
            empty.setObjectName("emptyHint")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setMinimumHeight(110)
            empty.setStyleSheet(
                f"color: {self._c['muted']}; font-size: 11px; border: 1px dashed {self._c['border']}; border-radius: 4px;"
            )
            self.factor_layout.addWidget(empty)
        self.factor_layout.addStretch(1)
        self._update_stats_labels()
        if scroll_value:
            QTimer.singleShot(0, lambda: self.factor_scroll.verticalScrollBar().setValue(scroll_value))

    def _rebuild_signal_cards(self) -> None:
        scroll_value = 0
        try:
            scroll_value = self.signal_scroll.verticalScrollBar().value()
        except Exception:
            pass
        while self.signal_layout.count():
            item = self.signal_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._signal_cards = {}
        signals = self._draft.get("signals") if isinstance(self._draft.get("signals"), dict) else {}
        factors = [
            dict(item)
            for item in (self._draft.get("factors") or [])
            if isinstance(item, dict) and item.get("id")
        ]
        for key, title, desc, side in SIGNAL_GROUPS:
            condition = signals.get(key)
            card = SignalGroupCard(
                key,
                title,
                desc,
                side,
                condition,
                factors,
                self._c,
                self._ui,
                on_mode_changed=(lambda k=key: self._on_signal_mode_changed(k)),
                on_row_changed=(lambda k=key: self._on_condition_row_changed(k)),
                on_row_deleted=(lambda idx, k=key: self._on_condition_deleted(k, idx)),
                on_add=(lambda k=key: self._on_add_condition(k)),
                parent=self.signal_host,
            )
            self._signal_cards[key] = card
            self.signal_layout.addWidget(card)
        self.signal_layout.addStretch(1)
        unknown = [str(k) for k in signals.keys() if k not in ALL_SIGNAL_KEYS]
        if unknown:
            self.signal_warning_lbl.setText(
                "signals 含有未知信号键：" + ", ".join(unknown) + "。当前视觉页不会改写它们，请在 JSON 源码中处理。"
            )
            self.signal_warning_lbl.show()
        else:
            self.signal_warning_lbl.hide()
        self._advanced_groups = {
            key
            for key in ALL_SIGNAL_KEYS
            if key in signals and not _condition_is_simple(signals[key])
        }
        self._update_stats_labels()
        if scroll_value:
            QTimer.singleShot(0, lambda: self.signal_scroll.verticalScrollBar().setValue(scroll_value))

    def _update_stats_labels(self) -> None:
        try:
            factors = [f for f in (self._draft.get("factors") or []) if isinstance(f, dict)]
            enabled = sum(1 for f in factors if f.get("enabled", True) is not False)
            refs = sum(_count_all_refs(self._draft.get("signals"), str(f.get("id") or "")) for f in factors)
            self.factor_stats_lbl.setText(f"{len(factors)} 个因子 · {enabled} 个启用 · 条件引用 {refs} 处")
            signals = self._draft.get("signals") if isinstance(self._draft.get("signals"), dict) else {}
            leaves = 0
            advanced = 0
            present = 0
            for key in ALL_SIGNAL_KEYS:
                if key not in signals:
                    continue
                present += 1
                mode, items = _simple_parts(signals[key])
                if mode is not None:
                    leaves += len(items or [])
                else:
                    advanced += 1
            text = f"{present} 组信号"
            if leaves or advanced:
                text += f" · {leaves} 条条件"
            if advanced:
                text += f" · 高级嵌套 {advanced} 组"
            self.signal_stats_lbl.setText(text)
        except Exception:
            pass

    # ------------------------------------------------------------------ 因子操作
    def _factor_existing_ids(self) -> List[str]:
        return [str(f.get("id") or "") for f in (self._draft.get("factors") or []) if isinstance(f, dict)]

    def _after_structure_change(self) -> None:
        self._rebuild_factor_cards()
        self._rebuild_signal_cards()
        self._after_draft_edit()
        self._render_factor_library()

    # ------------------------------------------------------------------ 图形化关联 / 统一信号应用
    def _on_open_graph_tab(self, *_args) -> None:
        if getattr(self, "_graph_tab_index", -1) >= 0:
            self.tabs.setCurrentIndex(self._graph_tab_index)

    def _sync_graph_editor(self, select_key: Optional[str] = None) -> None:
        editor = getattr(self, "graph_editor", None)
        if editor is None:
            return
        try:
            editor.load_data(self._draft, self._indicators, select_key=select_key)
        except Exception:
            pass

    def _apply_signals(self, new_signals: Any, focus_key: str = "") -> None:
        """图形化编辑器的统一落盘入口：draft.signals → 刷新 JSON/信号卡/因子引用/统计/图谱。"""
        if self._busy:
            return
        if not isinstance(new_signals, dict):
            return
        self._draft["signals"] = copy.deepcopy(new_signals)
        self._after_draft_edit()
        self._rebuild_signal_cards()
        self._rebuild_factor_cards()
        self._refresh_json()
        self._update_stats_labels()
        self._sync_graph_editor(select_key=focus_key)
        self._change_status("已更新信号关联")

    def _on_add_factor(self, *_args) -> None:
        if self._busy:
            return
        dlg = FactorEditDialog(
            self._indicators,
            self._factor_existing_ids(),
            factor=None,
            parent=self,
            ui=self._ui,
            bridge=self.bridge,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        _formula_req = getattr(dlg, "formula_page_request", None)
        if isinstance(_formula_req, dict):
            self._open_formula_editor_from_factor_dialog(_formula_req, edit_index=None)
            return
        factor = dlg.factor()
        if not isinstance(factor, dict):
            return
        if not isinstance(self._draft.get("factors"), list):
            self._draft["factors"] = []
        self._draft["factors"].append(factor)
        self._clear_error()
        self._after_structure_change()
        lib_suffix = self._factor_library_after_dialog(dlg)
        if _is_formula_factor(factor):
            kind_label = "AI 生成" if _factor_source(factor) == "ai" else (
                "本地演示" if _factor_source(factor) in ("local-demo", "demo") else "自定义"
            )
            self._change_status("已添加%s公式因子「%s」%s" % (kind_label, factor.get("name") or factor.get("id"), lib_suffix))
        else:
            self._change_status("已添加因子「%s」%s" % (factor.get("name") or factor.get("id"), lib_suffix))

    def _on_ai_generate_factor(self, *_args) -> None:
        """因子定义 Tab 的「✨ AI 生成因子」入口：打开带 AI 区的 FactorEditDialog。"""
        if self._busy:
            return
        dlg = FactorEditDialog(
            self._indicators,
            self._factor_existing_ids(),
            factor=None,
            parent=self,
            ui=self._ui,
            bridge=self.bridge,
            ai_mode=True,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        _formula_req = getattr(dlg, "formula_page_request", None)
        if isinstance(_formula_req, dict):
            self._open_formula_editor_from_factor_dialog(_formula_req, edit_index=None)
            return
        factor = dlg.factor()
        if not isinstance(factor, dict):
            return
        if not isinstance(self._draft.get("factors"), list):
            self._draft["factors"] = []
        self._draft["factors"].append(factor)
        self._clear_error()
        self._after_structure_change()
        lib_suffix = self._factor_library_after_dialog(dlg)
        src = _factor_source(factor)
        label = "AI 生成" if src == "ai" else ("本地演示" if src in ("local-demo", "demo") else "自定义")
        self._change_status("已添加%s公式因子「%s」%s" % (label, factor.get("name") or factor.get("id"), lib_suffix))

    def _on_edit_factor(self, index: int) -> None:
        if self._busy:
            return
        factors = self._draft.get("factors") if isinstance(self._draft.get("factors"), list) else []
        if index < 0 or index >= len(factors) or not isinstance(factors[index], dict):
            return
        dlg = FactorEditDialog(
            self._indicators,
            self._factor_existing_ids(),
            factor=factors[index],
            parent=self,
            ui=self._ui,
            bridge=self.bridge,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        _formula_req = getattr(dlg, "formula_page_request", None)
        if isinstance(_formula_req, dict):
            self._open_formula_editor_from_factor_dialog(_formula_req, edit_index=index)
            return
        updated = dlg.factor()
        if not isinstance(updated, dict):
            return
        old_id = str(factors[index].get("id") or "")
        factors[index] = updated
        new_id = str(updated.get("id") or "")
        remapped = 0
        if old_id and new_id and old_id != new_id:
            signals = self._draft.get("signals")
            if isinstance(signals, dict):
                for key in list(signals.keys()):
                    condition = signals.get(key)
                    if isinstance(condition, dict):
                        remapped += _remap_factor_refs(condition, old_id, new_id)
        self._clear_error()
        self._after_structure_change()
        lib_suffix = self._factor_library_after_dialog(dlg)
        message = "已更新因子「%s」" % (updated.get("name") or new_id)
        if remapped:
            message += "，并同步 %d 处条件引用" % remapped
        self._change_status(message + lib_suffix)

    def _on_factor_enabled_toggled(self, index: int, checked: bool) -> None:
        if self._syncing:
            return
        factors = self._draft.get("factors") if isinstance(self._draft.get("factors"), list) else []
        if index < 0 or index >= len(factors) or not isinstance(factors[index], dict):
            return
        if bool(factors[index].get("enabled", True)) == bool(checked):
            return
        factors[index]["enabled"] = bool(checked)
        fid = str(factors[index].get("id") or "")
        refs = _count_all_refs(self._draft.get("signals"), fid)
        self._after_structure_change()
        message = ("已启用" if checked else "已禁用") + "因子「%s」" % (factors[index].get("name") or fid)
        if not checked and refs:
            message += "；仍有 %d 处条件引用它，保存前请修正" % refs
        self._change_status(message)

    def _on_delete_factor(self, index: int) -> None:
        if self._busy:
            return
        factors = self._draft.get("factors") if isinstance(self._draft.get("factors"), list) else []
        if index < 0 or index >= len(factors) or not isinstance(factors[index], dict):
            return
        if len(factors) <= 1:
            QMessageBox.information(
                self,
                "删除因子",
                "至少保留一个因子。请先添加新因子，再删除当前因子。",
            )
            return
        factor = factors[index]
        fid = str(factor.get("id") or "")
        name = str(factor.get("name") or fid or "未命名因子")
        refs = _count_all_refs(self._draft.get("signals"), fid)
        if refs:
            text = (
                "因子「%s」（%s）被 %d 个条件引用。\n\n"
                "删除因子后将自动清理这些条件；若清理后某组信号为空，该组信号也会被移除。\n\n"
                "是否继续？"
            ) % (name, fid or "无 ID", refs)
        else:
            text = "确定删除因子「%s」（%s）吗？" % (name, fid or "无 ID")
        answer = QMessageBox.question(
            self,
            "删除因子",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        del factors[index]
        signals = self._draft.get("signals")
        if isinstance(signals, dict) and fid:
            for key in list(signals.keys()):
                cleaned = _clean_factor_refs(signals[key], fid)
                if cleaned is None:
                    signals.pop(key, None)
                else:
                    signals[key] = cleaned
        self._clear_error()
        self._after_structure_change()
        message = "已删除因子「%s」" % name
        if refs:
            message += "，并清理 %d 处条件引用" % refs
        self._change_status(message)

    # ------------------------------------------------------------------ 信号操作
    def _on_signal_mode_changed(self, key: str) -> None:
        if self._syncing:
            return
        card = self._signal_cards.get(key)
        if card is None or card.advanced or card.mode_combo is None:
            return
        mode = str(card.mode_combo.currentData() or "all")
        signals = self._draft.get("signals")
        if not isinstance(signals, dict):
            signals = {}
            self._draft["signals"] = signals
        condition = signals.get(key)
        if not isinstance(condition, dict):
            return  # 尚未添加条件：组合方式仅在下次添加条件时生效
        old_mode, leaves = _simple_parts(condition)
        if old_mode is None:
            return
        if old_mode == mode:
            return
        signals[key] = {mode: list(leaves or [])}
        self._after_draft_edit()

    def _on_condition_row_changed(self, key: str) -> None:
        if self._syncing:
            return
        card = self._signal_cards.get(key)
        if card is None or card.advanced or card.mode_combo is None:
            return
        leaves = [row.to_leaf() for row in card.rows]
        mode = str(card.mode_combo.currentData() or "all")
        signals = self._draft.get("signals")
        if not isinstance(signals, dict):
            signals = {}
            self._draft["signals"] = signals
        signals[key] = {mode: leaves}
        # 引用关系可能随左/右因子更换而变化：同步因子卡片的「引用 N 处」
        self._rebuild_factor_cards()
        self._after_draft_edit()

    def _on_condition_deleted(self, key: str, index: int) -> None:
        if self._busy:
            return
        card = self._signal_cards.get(key)
        if card is None or card.advanced or card.mode_combo is None:
            return
        leaves = [row.to_leaf() for row in card.rows]
        if index < 0 or index >= len(leaves):
            return
        del leaves[index]
        mode = str(card.mode_combo.currentData() or "all")
        signals = self._draft.get("signals")
        if not isinstance(signals, dict):
            signals = {}
            self._draft["signals"] = signals
        if leaves:
            signals[key] = {mode: leaves}
        else:
            signals.pop(key, None)
        self._clear_error()
        self._rebuild_signal_cards()
        self._rebuild_factor_cards()
        self._after_draft_edit()
        self._change_status("已删除条件")

    def _on_add_condition(self, key: str) -> None:
        if self._busy:
            return
        factors = [
            f
            for f in (self._draft.get("factors") or [])
            if isinstance(f, dict) and f.get("id")
        ]
        if not factors:
            QMessageBox.information(self, "添加条件", "请先添加至少一个因子，再配置信号条件。")
            return
        signals = self._draft.get("signals")
        if not isinstance(signals, dict):
            signals = {}
            self._draft["signals"] = signals
        condition = signals.get(key)
        mode = "all"
        leaves: List[Dict[str, Any]] = []
        if condition is not None:
            parsed_mode, parsed_leaves = _simple_parts(condition)
            if parsed_mode is None:
                return
            mode = parsed_mode
            leaves = list(parsed_leaves or [])
        else:
            card = self._signal_cards.get(key)
            if card is not None and card.mode_combo is not None:
                mode = str(card.mode_combo.currentData() or "all")
        first = next((f for f in factors if f.get("enabled", True) is not False), factors[0])
        fid = str(first.get("id") or "")
        leaves.append({"left": fid, "op": ">", "right": 0.0})
        signals[key] = {mode: leaves}
        self._clear_error()
        self._rebuild_signal_cards()
        self._rebuild_factor_cards()
        self._after_draft_edit()
        self._change_status("已添加条件")

        def _reveal() -> None:
            card = self._signal_cards.get(key)
            if card is not None and card.rows:
                self.signal_scroll.ensureWidgetVisible(card.rows[-1], 0, 40)

        QTimer.singleShot(0, _reveal)

    # ------------------------------------------------------------------ JSON 源码
    def _refresh_json(self, force: bool = False) -> None:
        if not hasattr(self, "json_edit"):
            return
        if self._json_dirty and not force:
            self._update_json_state()
            return
        text = _pretty(self._draft)
        self._json_syncing = True
        try:
            self.json_edit.setPlainText(text)
            cursor = self.json_edit.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            self.json_edit.setTextCursor(cursor)
        finally:
            self._json_syncing = False
        self._json_dirty = False
        self._update_json_state()

    def _update_json_state(self) -> None:
        if not hasattr(self, "json_state_lbl"):
            return
        if self._json_dirty:
            self.json_state_lbl.setText("● 源码已修改，尚未应用")
            self.json_state_lbl.setStyleSheet(f"color: {self._c['warning']}; font-size: 10px;")
        else:
            self.json_state_lbl.setText("已与草稿同步")
            self.json_state_lbl.setStyleSheet(f"color: {self._c['muted']}; font-size: 10px;")

    def _on_json_text_changed(self) -> None:
        if self._json_syncing or self._syncing:
            return
        text = self.json_edit.toPlainText().strip()
        dirty = text != _pretty(self._draft).strip()
        if dirty != self._json_dirty:
            self._json_dirty = dirty
            self._update_json_state()
            self._update_dirty_ui()
            if dirty:
                self._set_status("JSON 源码已修改，尚未应用", "warn")

    def _on_tab_changed(self, index: int) -> None:
        if index == 2:
            self._update_json_state()
        elif index == getattr(self, "_graph_tab_index", -1):
            self._sync_graph_editor()
        elif index == getattr(self, "_library_tab_index", -1):
            self._load_factor_library(silent=True)
        elif index == getattr(self, "_formula_tab_index", -1):
            self._load_formula_library(silent=True)
            if not self._community_loaded or self._community_error:
                self._load_community_indicators(silent=True)
        elif index == getattr(self, "_strategy_lab_tab_index", -1):
            if self._json_dirty:
                if not self._resolve_pending_json():
                    self.tabs.setCurrentIndex(self._json_tab_index)
                    return
            if self._strategy_lab_panel is not None:
                self._strategy_lab_panel.set_scheme(self._prepare_snapshot(), self._editing_id)

    def _position_json_cursor(self, lineno: int, colno: int) -> None:
        try:
            block = self.json_edit.document().findBlockByNumber(max(0, int(lineno) - 1))
            if block.isValid():
                cursor = QTextCursor(block)
                cursor.setPosition(block.position() + max(0, int(colno) - 1))
                self.json_edit.setTextCursor(cursor)
                self.json_edit.ensureCursorVisible()
            self.json_edit.setFocus()
        except Exception:
            pass

    def _source_structure_errors(self, obj: Any) -> List[str]:
        """JSON 源码的基本结构校验（不替代后端语义校验）。"""
        import re as _re

        if not isinstance(obj, dict):
            return ["JSON 顶层必须是对象（{...}）"]
        errors: List[str] = []
        sid = obj.get("id")
        if not isinstance(sid, str) or not _re.match(SCHEME_ID_RE, sid.strip()):
            errors.append("id 非法：需为 2–48 位小写字母、数字、下划线或连字符，且以字母或数字开头")
        elif (not self._is_new) and self._editing_id and sid.strip() != self._editing_id:
            errors.append("已有方案的 ID 不可修改（当前为 %s）；如需新 ID 请新建方案" % self._editing_id)
        name = obj.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append("name 必须是非空字符串")
        elif len(name.strip()) > 80:
            errors.append("name 不能超过 80 个字符")
        tf = obj.get("timeframe")
        if tf not in TIMEFRAMES:
            errors.append("timeframe 非法：可选 " + " / ".join(TIMEFRAMES))
        syms = obj.get("symbols")
        if not isinstance(syms, list) or not syms:
            errors.append("symbols 必须是非空数组")
        elif any(not isinstance(s, str) or not s.strip() for s in syms):
            errors.append("symbols 的每一项都必须是非空字符串")
        tags = obj.get("tags")
        if tags is not None and (not isinstance(tags, list) or any(not isinstance(t, str) for t in tags)):
            errors.append("tags 必须是字符串数组")
        factors = obj.get("factors")
        if not isinstance(factors, list):
            errors.append("factors 必须是数组")
        else:
            for i, factor in enumerate(factors):
                if not isinstance(factor, dict):
                    errors.append("factors[%d] 必须是对象" % i)
                    continue
                if not isinstance(factor.get("id"), str) or not factor.get("id", "").strip():
                    errors.append("factors[%d].id 必须是非空字符串" % i)
                if not isinstance(factor.get("name"), str) or not factor.get("name", "").strip():
                    errors.append("factors[%d].name 必须是非空字符串" % i)
                if not isinstance(factor.get("indicator"), str) or not factor.get("indicator", "").strip():
                    errors.append("factors[%d].indicator 必须是非空字符串" % i)
                if "params" in factor and not isinstance(factor.get("params"), dict):
                    errors.append("factors[%d].params 必须是对象" % i)
                if "kind" in factor and not isinstance(factor.get("kind"), str):
                    errors.append("factors[%d].kind 必须是字符串" % i)
                if "enabled" in factor and not isinstance(factor.get("enabled"), bool):
                    errors.append("factors[%d].enabled 必须是布尔值" % i)
        signals = obj.get("signals")
        if not isinstance(signals, dict):
            errors.append("signals 必须是对象")
        else:
            for key, condition in signals.items():
                if not isinstance(condition, dict):
                    errors.append("signals.%s 必须是对象" % key)
        return errors

    def _on_apply_json_clicked(self, *_args) -> None:
        self._apply_json_from_editor()

    def _apply_json_from_editor(self) -> bool:
        if self._busy:
            return False
        self._clear_error()
        text = self.json_edit.toPlainText()
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            self._position_json_cursor(exc.lineno, exc.colno)
            self._show_error("JSON 语法错误（第 %d 行，第 %d 列）：%s" % (exc.lineno, exc.colno, exc.msg))
            self._set_status("JSON 解析失败，草稿未改变", "error")
            return False
        except Exception as exc:
            self._show_error("JSON 解析失败：%s" % exc)
            self._set_status("JSON 解析失败，草稿未改变", "error")
            return False
        errors = self._source_structure_errors(obj)
        if errors:
            self._show_errors("源码基础校验未通过，草稿未改变", errors)
            self._set_status("源码基础校验未通过，草稿保留原样", "error")
            return False

        self._draft = copy.deepcopy(obj)
        self._json_dirty = False
        prev = self._syncing
        self._syncing = True
        try:
            self._sync_meta_ui()
            self._rebuild_factor_cards()
            self._rebuild_signal_cards()
        finally:
            self._syncing = prev
        self._refresh_json(force=True)
        self._update_header()
        self._update_dirty_ui()
        self._update_stats_labels()
        self._sync_graph_editor()
        self._render_factor_library()

        # 基本应用成功后，立即做一次后端语义校验（仅提示，不阻止应用，便于高级编辑）
        try:
            result = self.bridge.validate_scheme(copy.deepcopy(self._draft)) or {}
        except Exception as exc:
            result = {"ok": False, "errors": [str(exc)]}
        errs = _extract_errors(result)
        if isinstance(result, dict):
            ok = result.get("ok")
            if ok is None:
                ok = result.get("valid")
            if ok is None:
                ok = not errs
            ok = bool(ok)
        else:
            ok = not errs
        if errs or not ok:
            self._show_errors("已从源码应用到草稿，但后端校验未通过（保存前请修正）", errs or ["方案校验未通过"])
            self._set_status("已应用到草稿，但后端校验未通过；草稿已保留", "warn")
        else:
            self._clear_error()
            self._set_status(
                "已从源码应用到草稿" + ("" if self._is_dirty() else "（与已保存方案一致）"),
                "success",
            )
        return True

    def _on_format_json_clicked(self, *_args) -> None:
        if self._busy:
            return
        text = self.json_edit.toPlainText()
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            self._position_json_cursor(exc.lineno, exc.colno)
            self._show_error("JSON 语法错误（第 %d 行，第 %d 列）：%s" % (exc.lineno, exc.colno, exc.msg))
            self._set_status("格式化失败：JSON 语法错误", "error")
            return
        pretty = _pretty(obj)
        self._json_syncing = True
        try:
            self.json_edit.setPlainText(pretty)
        finally:
            self._json_syncing = False
        self._json_dirty = pretty.strip() != _pretty(self._draft).strip()
        self._update_json_state()
        self._update_dirty_ui()
        self._set_status(
            "已格式化 JSON" + ("（尚未应用）" if self._json_dirty else ""),
            "info" if not self._json_dirty else "warn",
        )

    # ------------------------------------------------------------------ 方案库
    def _add_scheme_item(self, summary: Dict[str, Any], *, is_active: bool, is_draft: bool) -> None:
        sid = str(summary.get("id") or "")
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, sid)
        item.setSizeHint(QSize(250, 64))
        self.scheme_list.addItem(item)
        card = SchemeCard(
            summary,
            is_active=is_active,
            is_draft=is_draft,
            palette=self._c,
            ui=self._ui,
            parent=self.scheme_list,
        )
        self.scheme_list.setItemWidget(item, card)
        self._scheme_cards[sid] = card
        self._scheme_items[sid] = item

    def _refresh_library(
        self,
        schemes: Optional[List[Dict[str, Any]]] = None,
        active_id: Any = "__keep__",
    ) -> None:
        if isinstance(schemes, list):
            self._schemes = [dict(item) for item in schemes if isinstance(item, dict)]
        else:
            self._fetch_library()
        if active_id != "__keep__":
            self._active_scheme_id = str(active_id) if active_id else None
        prev = self._syncing
        self._syncing = True
        try:
            self.scheme_list.blockSignals(True)
            self.scheme_list.clear()
            self._scheme_cards = {}
            self._scheme_items = {}
            if self._is_new:
                self._add_scheme_item(self._new_draft_summary(), is_active=False, is_draft=True)
            ordered = sorted(
                self._schemes,
                key=lambda item: 0 if str(item.get("id")) == self._active_scheme_id else 1,
            )
            for scheme in ordered:
                sid = str(scheme.get("id") or "")
                if not sid:
                    continue
                self._add_scheme_item(
                    scheme,
                    is_active=sid == self._active_scheme_id,
                    is_draft=False,
                )
            current = _DRAFT_KEY if self._is_new else (self._editing_id or "")
            target_row = 0
            for i in range(self.scheme_list.count()):
                item = self.scheme_list.item(i)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == current:
                    target_row = i
                    break
            if self.scheme_list.count():
                self.scheme_list.setCurrentRow(target_row)
        finally:
            self.scheme_list.blockSignals(False)
            self._syncing = prev
        self._sync_scheme_cards()
        self.lib_count_lbl.setText(f"{len(self._schemes)} 个方案")
        self._update_header()
        self._update_actions_state()

    def _sync_scheme_cards(self) -> None:
        current = _DRAFT_KEY if self._is_new else (self._editing_id or "")
        for sid, card in self._scheme_cards.items():
            card.set_selected(sid == current)

    def _restore_library_selection(self) -> None:
        current = _DRAFT_KEY if self._is_new else (self._editing_id or "")
        prev = self._syncing
        self._syncing = True
        try:
            self.scheme_list.blockSignals(True)
            row = 0
            for i in range(self.scheme_list.count()):
                item = self.scheme_list.item(i)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == current:
                    row = i
                    break
            if self.scheme_list.count():
                self.scheme_list.setCurrentRow(row)
            self.scheme_list.blockSignals(False)
        finally:
            self._syncing = prev
        self._sync_scheme_cards()

    def _on_library_current_changed(self, current: Optional[QListWidgetItem], _previous=None) -> None:
        if self._syncing:
            self._sync_scheme_cards()
            return
        if self._busy:
            self._restore_library_selection()
            return
        if current is None:
            return
        sid = str(current.data(Qt.ItemDataRole.UserRole) or "")
        if sid == _DRAFT_KEY:
            self._sync_scheme_cards()
            return
        if (not self._is_new) and sid == self._editing_id:
            self._sync_scheme_cards()
            return
        if not self._confirm_discard("切换方案"):
            self._restore_library_selection()
            return
        # 延后到当前信号栈结束后再加载并重建列表，避免在 QListWidget 自身信号中 clear() 列表项。
        QTimer.singleShot(0, lambda target=sid: self._open_saved_scheme(target))

    def _open_saved_scheme(self, sid: str) -> bool:
        try:
            scheme = self.bridge.scheme(sid)
        except Exception as exc:
            msg, _info = error_text(exc)
            self._show_errors("无法打开方案", [msg])
            self._set_status("载入方案失败：" + msg, "error")
            self._restore_library_selection()
            return False
        if not isinstance(scheme, dict) or not scheme:
            self._show_errors("无法打开方案", ["后端返回的方案为空"])
            self._set_status("载入方案失败：方案内容为空", "error")
            self._restore_library_selection()
            return False
        self._load_draft(scheme, is_new=False)
        self._clear_error()
        self._set_status("已载入方案「%s」" % (scheme.get("name") or sid), "info")
        return True

    # ------------------------------------------------------------------ 状态 / 按钮
    def _set_status(self, text: str, tone: str = "info") -> None:
        color = {
            "info": self._c.get("text_secondary", "#465365"),
            "success": self._c.get("up", "#199C61"),
            "error": self._c.get("down", "#D94A4F"),
            "warn": self._c.get("warning", "#BE7A12"),
            "muted": self._c.get("muted", "#7B8797"),
        }.get(tone, self._c.get("text_secondary", "#465365"))
        if hasattr(self, "status_lbl"):
            self.status_lbl.setFullText(str(text))
            self.status_lbl.setStyleSheet(f"color: {color};")
            self.status_lbl.setToolTip(str(text))

    def _show_error(self, text: str) -> None:
        self.error_label.setText(str(text or "操作失败"))
        self.error_banner.show()

    def _show_errors(self, title: str, errors: Sequence[Any]) -> None:
        items = [str(item) for item in (errors or []) if str(item).strip()]
        if len(items) > _MAX_ERRORS:
            rest = len(items) - _MAX_ERRORS
            items = items[:_MAX_ERRORS] + ["…另有 %d 项错误" % rest]
        text = str(title or "操作失败")
        if items:
            text += "\n• " + "\n• ".join(items)
        self._show_error(text)

    def _clear_error(self, *_args) -> None:
        if hasattr(self, "error_banner") and self.error_banner.isVisible():
            self.error_label.setText("")
            self.error_banner.hide()

    def _focus_first_error(self, errors: Sequence[str]) -> None:
        if not errors:
            return
        first = str(errors[0])
        if "方案 ID" in first or "方案 id" in first:
            self.id_edit.setFocus()
            self.id_edit.selectAll()
        elif "名称" in first or "name" in first:
            self.name_edit.setFocus()
        elif "标的" in first or "symbols" in first:
            self.tabs.setCurrentIndex(0)
            for btn in self._symbol_buttons.values():
                if not btn.isChecked():
                    btn.setFocus()
                    break
        elif "因子" in first or "factor" in first:
            self.tabs.setCurrentIndex(0)
        elif "信号" in first or "入场" in first or "条件" in first:
            self.tabs.setCurrentIndex(1)

    def _update_header(self) -> None:
        active = self._find_scheme(self._active_scheme_id)
        if active is not None:
            full_name = str(active.get("name") or active.get("id") or "—")
            self.active_name_lbl.setProperty("fullText", full_name)
            self.active_name_lbl.setText(full_name)
            self.active_id_lbl.setText(str(active.get("id") or ""))
            self.active_dot.setStyleSheet(f"color: {self._c['accent']};")
        elif self._active_scheme_id:
            full_name = str(self._active_scheme_id)
            self.active_name_lbl.setProperty("fullText", full_name)
            self.active_name_lbl.setText(full_name)
            self.active_id_lbl.setText("")
            self.active_dot.setStyleSheet(f"color: {self._c['muted']};")
        else:
            self.active_name_lbl.setProperty("fullText", "未选择")
            self.active_name_lbl.setText("未选择")
            self.active_id_lbl.setText("")
            self.active_dot.setStyleSheet(f"color: {self._c['muted']};")
        if self._is_new:
            self.editing_badge.setText("正在编辑：新方案草稿（未保存）")
            self.editing_badge.show()
        elif self._editing_id and self._editing_id != self._active_scheme_id:
            self.editing_badge.setText("正在编辑：%s" % (self._draft.get("name") or self._editing_id))
            self.editing_badge.show()
        else:
            self.editing_badge.hide()
        self._fit_header()

    def _update_dirty_ui(self) -> None:
        dirty = self._is_dirty()
        c = self._c
        if self._is_new:
            self.draft_state_lbl.setText("● 新方案草稿 · 未保存")
            self.draft_state_lbl.setStyleSheet(f"color: {c['warning']};")
            self.draft_info_lbl.setFullText(
                "ID %s · 尚未写入方案库" % (self._draft.get("id") or "—")
            )
        elif dirty:
            self.draft_state_lbl.setText("● 有未保存的更改")
            self.draft_state_lbl.setStyleSheet(f"color: {c['warning']};")
            info = "ID %s" % (self._editing_id or "—")
            if self._json_dirty:
                info += " · 源码尚未应用"
            self.draft_info_lbl.setFullText(info)
        elif self._json_dirty:
            self.draft_state_lbl.setText("● JSON 源码尚未应用")
            self.draft_state_lbl.setStyleSheet(f"color: {c['warning']};")
            self.draft_info_lbl.setFullText("ID %s" % (self._editing_id or "—"))
        else:
            self.draft_state_lbl.setText("✓ 已保存 · 与方案库同步")
            self.draft_state_lbl.setStyleSheet(f"color: {c['up']};")
            info = "ID %s" % (self._editing_id or "—")
            if self._last_saved_at:
                info += " · 上次保存 %s" % self._last_saved_at
            self.draft_info_lbl.setFullText(info)
        self._update_draft_card()
        self._update_actions_state()

    def _update_actions_state(self) -> None:
        busy = self._busy
        editing_active = (
            (not self._is_new)
            and bool(self._editing_id)
            and self._editing_id == self._active_scheme_id
        )
        self.new_btn.setEnabled(not busy)
        self.import_btn.setEnabled(not busy)
        self.set_current_btn.setText("已是当前方案" if editing_active else "设为当前方案")
        self.set_current_btn.setEnabled((not busy) and not editing_active)
        self.export_btn.setEnabled((not busy) and not self._is_new)
        self.delete_btn.setEnabled((not busy) and not self._is_new)
        self.delete_btn.setToolTip(
            "当前激活方案 / 最后一个方案由后端保护，删除失败会在对话框内提示"
            if editing_active
            else "删除当前编辑的方案（需确认）"
        )
        self.save_btn.setEnabled(not busy)
        self.save_backtest_btn.setEnabled(not busy)
        self.header_close_btn.setEnabled(not busy)
        self.strategy_lab_btn.setEnabled(not busy)
        self.ai_optimize_btn.setEnabled(not busy)

    def _begin_busy(self, mode: str) -> None:
        self._busy = True
        self._busy_mode = mode
        self.busy_bar.show()
        for widget in (
            self.sidebar,
            self.editor_area,
            self.save_btn,
            self.save_backtest_btn,
            self.header_close_btn,
            self.strategy_lab_btn,
            self.ai_optimize_btn,
        ):
            widget.setEnabled(False)
        if mode == "save":
            self.save_btn.setText("保存中…")
        elif mode == "backtest":
            self.save_backtest_btn.setText("回测运行中…")
        messages = {
            "save": "正在校验并保存方案…",
            "backtest": "正在保存方案、切换回测模式并运行回测…",
            "formula_preview": "正在异步校验公式并预览（当前标的/周期，返回最近 ≤80 点）…",
            "select": "正在设为当前方案…",
            "delete": "正在删除方案…",
            "import": "正在导入方案…",
            "export": "正在导出方案…",
        }
        self._set_status(messages.get(mode, "处理中…"), "info")
        self._update_actions_state()

    def _end_busy(self) -> None:
        self._busy = False
        self._busy_mode = ""
        try:
            self.busy_bar.hide()
        except Exception:
            pass
        for widget in (
            self.sidebar,
            self.editor_area,
            self.save_btn,
            self.save_backtest_btn,
            self.header_close_btn,
            self.strategy_lab_btn,
            self.ai_optimize_btn,
        ):
            widget.setEnabled(True)
        self.save_btn.setText("保存方案")
        self.save_backtest_btn.setText("保存并回测")
        self._update_dirty_ui()

    # ------------------------------------------------------------------ 校验 / 保存
    def _client_errors(self, draft: Any) -> List[str]:
        import re as _re

        errors: List[str] = []
        if not isinstance(draft, dict):
            return ["方案草稿必须是对象"]
        sid = str(draft.get("id") or "").strip()
        if not _re.match(SCHEME_ID_RE, sid):
            errors.append("方案 ID 非法：需为 2–48 位小写字母、数字、下划线或连字符，且以字母或数字开头")
        elif self._is_new and sid in {str(s.get("id")) for s in self._schemes}:
            errors.append("方案 ID 已存在：%s。请更换 ID，或从方案库打开已有方案。" % sid)
        name = draft.get("name")
        name_text = name.strip() if isinstance(name, str) else ""
        if not name_text:
            errors.append("方案名称不能为空")
        elif len(name_text) > 80:
            errors.append("方案名称不能超过 80 个字符")
        tf = draft.get("timeframe")
        if tf not in TIMEFRAMES:
            errors.append("周期非法：可选 " + " / ".join(TIMEFRAMES))
        symbols = draft.get("symbols")
        if not isinstance(symbols, list) or not symbols:
            errors.append("至少选择 1 个标的")
        else:
            seen_syms = set()
            for sym in symbols:
                if not isinstance(sym, str) or not sym.strip():
                    errors.append("symbols 包含无效标的")
                    break
                if sym in seen_syms:
                    errors.append("标的重复：%s" % sym)
                    break
                seen_syms.add(sym)
        factors = draft.get("factors")
        if not isinstance(factors, list) or not factors:
            errors.append("至少保留 1 个因子")
        else:
            seen_ids = set()
            for index, factor in enumerate(factors):
                if not isinstance(factor, dict):
                    errors.append("第 %d 个因子必须是对象" % (index + 1))
                    continue
                fid = str(factor.get("id") or "")
                if not _re.match(FACTOR_ID_RE, fid):
                    errors.append(
                        "第 %d 个因子输出 ID 非法：%s（需小写字母开头，2–32 位小写字母/数字/下划线）"
                        % (index + 1, fid or "(空)")
                    )
                elif fid in seen_ids:
                    errors.append("因子 ID 重复：%s" % fid)
                seen_ids.add(fid)
                label = fid or ("#%d" % (index + 1))
                if not str(factor.get("name") or "").strip():
                    errors.append("因子 %s 显示名不能为空" % label)
                formula_factor = _is_formula_factor(factor)
                if formula_factor:
                    fkind = factor.get("kind")
                    if fkind not in (None, "", FORMULA_KIND):
                        errors.append("因子 %s 提供了 formula 但 kind=%r（应为 formula）" % (label, fkind))
                    if factor.get("indicator") not in (None, ""):
                        errors.append("因子 %s 是 formula 因子，不能同时包含 indicator" % label)
                    raw_params = factor.get("params")
                    if isinstance(raw_params, dict) and raw_params:
                        errors.append("因子 %s 是 formula 因子，params 必须为空或省略" % label)
                    elif raw_params is not None and not isinstance(raw_params, dict):
                        errors.append("因子 %s 的 params 必须为空对象或省略（formula 因子）" % label)
                    raw_formula = factor.get("formula")
                    if not isinstance(raw_formula, str) or not raw_formula.strip():
                        errors.append("因子 %s 缺少非空 formula 表达式" % label)
                    else:
                        for ferr in formula_client_errors(raw_formula):
                            errors.append("因子 %s 的 formula 非法：%s" % (label, ferr))
                elif not str(factor.get("indicator") or "").strip():
                    errors.append("因子 %s 未选择指标" % label)
        signals = draft.get("signals")
        if not isinstance(signals, dict):
            errors.append("signals 必须是对象")
        else:
            if not any(key in signals for key in ("long_entry", "short_entry")):
                errors.append("至少配置一个入场信号（多头入场或空头入场）")
            for key in ALL_SIGNAL_KEYS:
                if key not in signals:
                    continue
                condition = signals.get(key)
                if not isinstance(condition, dict) or not condition:
                    errors.append("信号「%s」的条件不能为空" % SIGNAL_LABELS.get(key, key))
                    continue
                mode, leaves = _simple_parts(condition)
                if mode is not None and not leaves:
                    errors.append("信号「%s」的条件不能为空" % SIGNAL_LABELS.get(key, key))
            for key, condition in signals.items():
                if key not in ALL_SIGNAL_KEYS and not isinstance(condition, dict):
                    errors.append("signals.%s 必须是对象" % key)
        return errors

    def _prepare_snapshot(self) -> Dict[str, Any]:
        snapshot = copy.deepcopy(self._draft)
        snapshot["id"] = str(snapshot.get("id") or "").strip()
        snapshot["name"] = str(snapshot.get("name") or "").strip()
        if isinstance(snapshot.get("description"), str):
            snapshot["description"] = snapshot["description"].strip()
        for factor in snapshot.get("factors") or []:
            if not isinstance(factor, dict):
                continue
            factor["id"] = str(factor.get("id") or "").strip()
            factor["name"] = str(factor.get("name") or "").strip()
            if _is_formula_factor(factor):
                factor["kind"] = FORMULA_KIND
                factor["formula"] = str(factor.get("formula") or "").strip()
                if isinstance(factor.get("description"), str):
                    factor["description"] = factor["description"].strip()
                factor.pop("indicator", None)
                raw_params = factor.get("params")
                if isinstance(raw_params, dict) and not raw_params:
                    factor.pop("params", None)
            else:
                factor["indicator"] = str(factor.get("indicator") or "").strip()
        return snapshot

    def _confirm_mode_switch(self) -> bool:
        try:
            snapshot = self.bridge.snapshot() or {}
        except Exception:
            return True
        if isinstance(snapshot, dict) and isinstance(snapshot.get("snapshot"), dict):
            snapshot = snapshot["snapshot"]
        if not isinstance(snapshot, dict):
            return True
        live = snapshot.get("live") if isinstance(snapshot.get("live"), dict) else {}
        armed = bool(live.get("armed"))
        auto = bool(live.get("auto_trading"))
        if str(snapshot.get("mode") or "") == "live" and (armed or auto):
            text = (
                "当前实盘已武装 / 自动交易正在运行。\n\n"
                "「保存并回测」会停止实盘引擎并切换到回测模式，实盘总开关与自动交易将复位关闭。\n"
                "是否继续？"
            )
            answer = QMessageBox.question(
                self,
                "切换到回测模式",
                text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            return answer == QMessageBox.StandardButton.Yes
        return True

    def _resolve_pending_json(self) -> bool:
        if not self._json_dirty:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("JSON 源码尚未应用")
        box.setText("JSON 源码有未应用的修改。")
        box.setInformativeText("保存前需要将这些修改应用到草稿，或忽略它们并使用当前表单草稿。")
        apply_btn = box.addButton("应用源码并继续", QMessageBox.ButtonRole.AcceptRole)
        ignore_btn = box.addButton("忽略源码修改", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(apply_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is apply_btn:
            return self._apply_json_from_editor()
        if clicked is ignore_btn:
            self._json_dirty = False
            self._refresh_json(force=True)
            self._update_dirty_ui()
            self._set_status("已忽略 JSON 源码中未应用的修改", "muted")
            return True
        return False

    # ------------------------------------------------------------------ 策略实验室
    def _strategy_lab_snapshot(self) -> Dict[str, Any]:
        return self._prepare_snapshot()

    def _on_strategy_lab_clicked(self, *_args) -> None:
        if self._busy:
            return
        if self._strategy_lab_panel is not None and self._strategy_lab_panel.is_running:
            QMessageBox.information(self, "策略实验室", "内嵌策略实验室正在执行任务，请先完成或取消后再打开独立窗口。")
            return
        if self._json_dirty and not self._resolve_pending_json():
            return
        snapshot = self._prepare_snapshot()
        dlg = StrategyLabDialog(
            self.bridge,
            snapshot,
            scheme_id=self._editing_id,
            parent=self,
            ui=self._ui,
        )
        dlg.schemeApplied.connect(self._apply_strategy_lab_scheme)
        dlg.exec()

    def _apply_strategy_lab_scheme(self, scheme: Any) -> bool:
        """应用实验室最佳参数/智能体建议到当前草稿；不自动保存或回测。"""
        if self._busy:
            return False
        if not isinstance(scheme, dict):
            self._show_errors("策略实验室结果无法应用", ["结果缺少方案对象"])
            return False
        merged = copy.deepcopy(scheme)
        merged["id"] = str(self._draft.get("id") or merged.get("id") or "")
        errors: List[str] = []
        for err in validate_proposal_scheme(merged) + self._client_errors(merged):
            text = str(err or "").strip()
            if text and text not in errors:
                errors.append(text)
        if errors:
            self._show_errors("策略实验室结果校验未通过，草稿未改变", errors)
            self._set_status("策略实验室结果校验未通过，草稿未改变", "error")
            return False
        self._draft = merged
        self._json_dirty = False
        prev = self._syncing
        self._syncing = True
        try:
            self._sync_meta_ui()
            self._rebuild_factor_cards()
            self._rebuild_signal_cards()
            self._refresh_json(force=True)
        finally:
            self._syncing = prev
        if self._strategy_lab_panel is not None:
            self._strategy_lab_panel.set_scheme(self._draft, self._editing_id)
        self._clear_error()
        self._update_header()
        self._update_dirty_ui()
        self._update_stats_labels()
        self._sync_graph_editor()
        self._render_factor_library()
        self._set_status("策略实验室最佳参数已应用到草稿，请检查后保存/回测", "warn")
        return True

    # ------------------------------------------------------------------ AI 优化（v4）
    def _on_ai_optimize_clicked(self, *_args) -> None:
        if self._busy:
            return
        if self._json_dirty and not self._resolve_pending_json():
            return
        try:
            snapshot = self._prepare_snapshot()
        except Exception as exc:
            self._show_errors("无法准备 AI 优化输入", [str(exc)])
            return
        scheme_id = None if self._is_new else self._editing_id
        dlg = AIOptimizeDialog(
            bridge=self.bridge,
            scheme=snapshot,
            scheme_id=scheme_id,
            is_new=self._is_new,
            parent=self,
            ui=self._ui,
        )
        try:
            dlg.exec()
        except Exception as exc:
            self._show_errors("AI 优化对话框异常", [str(exc)])
            return
        proposal = dlg.applied_proposal
        if isinstance(proposal, dict):
            self._apply_ai_proposal(proposal)

    def _apply_ai_proposal(self, proposal: Any) -> bool:
        """把 AI 优化提案合并进当前草稿（保留 id、不自动保存/回测）并刷新全部视图。"""
        if self._busy:
            return False
        if not isinstance(proposal, dict) or not isinstance(proposal.get("scheme"), dict):
            self._show_errors("AI 优化提案无法应用", ["提案缺少 scheme（拟议方案）"])
            self._set_status("AI 优化提案无法应用：缺少拟议方案", "error")
            return False
        merged = merge_proposal_scheme(self._draft, proposal.get("scheme"))
        if not isinstance(merged, dict):
            self._show_errors("AI 优化提案无法应用", ["拟议方案无法合并到当前草稿"])
            return False
        merged["id"] = str(self._draft.get("id") or merged.get("id") or "")
        errors: List[str] = []
        for err in validate_proposal_scheme(merged) + self._client_errors(merged):
            text = str(err or "").strip()
            if text and text not in errors:
                errors.append(text)
        if errors:
            self._show_errors("AI 优化提案校验未通过，草稿未改变", errors)
            self._set_status("AI 优化提案校验未通过，草稿未改变", "error")
            return False
        self._draft = merged
        self._json_dirty = False
        prev = self._syncing
        self._syncing = True
        try:
            self._sync_meta_ui()
            self._rebuild_factor_cards()
            self._rebuild_signal_cards()
            self._refresh_json(force=True)
        finally:
            self._syncing = prev
        self._clear_error()
        self._update_header()
        self._update_dirty_ui()
        self._update_stats_labels()
        self._sync_graph_editor()
        self._render_factor_library()
        self._set_status("AI 优化方案已应用到草稿，请检查后保存/回测", "warn")
        return True

    def _on_save_clicked(self, *_args) -> None:
        self._start_save(False)

    def _on_save_and_backtest_clicked(self, *_args) -> None:
        self._start_save(True)

    def _start_save(self, run_backtest: bool) -> None:
        if self._busy:
            return
        if run_backtest and not self._confirm_mode_switch():
            self._set_status("已取消：保持当前模式与草稿", "muted")
            return
        if not self._resolve_pending_json():
            return
        self._clear_error()
        errors = self._client_errors(self._draft)
        if errors:
            self._show_errors("无法保存：请先修正以下问题", errors)
            self._set_status("基础校验未通过，草稿保留未保存", "error")
            self._focus_first_error(errors)
            return
        snapshot = self._prepare_snapshot()
        self._begin_busy("backtest" if run_backtest else "save")
        bridge = self.bridge

        def work() -> Dict[str, Any]:
            try:
                validation = bridge.validate_scheme(copy.deepcopy(snapshot))
            except Exception as exc:
                msg, info = error_text(exc)
                return {"stage": "validate_exc", "message": msg, "info": info}
            errs = _extract_errors(validation)
            if isinstance(validation, dict):
                ok = validation.get("ok")
                if ok is None:
                    ok = validation.get("valid")
                if ok is None:
                    ok = not errs
                ok = bool(ok)
            else:
                ok = not errs
            if errs or not ok:
                return {"stage": "validate", "errors": errs or ["方案校验未通过"]}
            try:
                response = bridge.save_scheme(copy.deepcopy(snapshot))
            except Exception as exc:
                msg, info = error_text(exc)
                return {"stage": "save_exc", "message": msg, "info": info}
            return {"stage": "saved", "resp": response, "snapshot": snapshot}

        def ok(outcome: Dict[str, Any]) -> None:
            stage = outcome.get("stage")
            if stage == "validate":
                self._end_busy()
                self._show_errors("方案校验未通过，草稿未保存", outcome.get("errors") or [])
                self._set_status("后端校验未通过，草稿保留未保存", "error")
                self._focus_first_error(outcome.get("errors") or [])
                return
            if stage == "validate_exc":
                self._end_busy()
                self._show_errors(
                    "校验失败（草稿未保存）",
                    [outcome.get("message") or "校验异常"] + _errors_from_info(outcome.get("info")),
                )
                self._set_status("校验失败，草稿保留未保存", "error")
                return
            if stage == "save_exc":
                self._end_busy()
                self._show_errors(
                    "保存失败",
                    [outcome.get("message") or "保存失败"] + _errors_from_info(outcome.get("info")),
                )
                self._set_status("保存失败，草稿保留未保存", "error")
                return
            self._handle_saved(outcome.get("resp") or {}, outcome.get("snapshot") or snapshot, run_backtest)

        def err(message: str, info: Dict[str, Any]) -> None:
            self._end_busy()
            self._show_errors("保存失败", [message] + _errors_from_info(info))
            self._set_status("保存失败：" + str(message), "error")

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _handle_saved(self, resp: Dict[str, Any], snapshot: Dict[str, Any], run_backtest: bool) -> None:
        saved = resp.get("scheme") if isinstance(resp, dict) else None
        if not isinstance(saved, dict):
            saved = snapshot
        before_active = self._active_scheme_id
        was_new = self._is_new
        sid = str(saved.get("id") or snapshot.get("id") or "")
        self._draft = copy.deepcopy(saved)
        self._original = copy.deepcopy(saved)
        self._editing_id = sid
        self._is_new = False
        self._json_dirty = False
        self._last_saved_at = time.strftime("%H:%M:%S")
        if isinstance(resp, dict) and resp.get("active_scheme_id") is not None:
            self._active_scheme_id = str(resp.get("active_scheme_id") or "") or None
        prev = self._syncing
        self._syncing = True
        try:
            self._sync_meta_ui()
            self._rebuild_factor_cards()
            self._rebuild_signal_cards()
            self._refresh_json(force=True)
        finally:
            self._syncing = prev
        new_schemes = resp.get("schemes") if isinstance(resp, dict) and isinstance(resp.get("schemes"), list) else None
        active_for_refresh = resp.get("active_scheme_id", "__keep__") if isinstance(resp, dict) else "__keep__"
        self._refresh_library(schemes=new_schemes, active_id=active_for_refresh)
        self._clear_error()
        self._update_dirty_ui()
        self._sync_graph_editor()
        self._render_factor_library()
        self._set_status("方案已保存 · " + self._last_saved_at, "success")
        pending_formula_add = self._pending_formula_add
        if isinstance(pending_formula_add, dict):
            self._pending_formula_add = None
            added_name = str(pending_formula_add.get("name") or "")
            added_id = str(pending_formula_add.get("id") or "")
            action = str(pending_formula_add.get("action") or "add")
            if action == "edit":
                msg = "已更新当前因子并保存：%s（id=%s）" % (added_name, added_id)
                self._set_formula_page_msg(msg + "；id/启用状态/信号引用已保留，可在因子定义查看", "success")
            else:
                msg = "已加入当前方案并保存：%s（id=%s）" % (added_name, added_id)
                self._set_formula_page_msg(msg + "；可在因子定义/信号/图形中引用该 formula 因子", "success")
            self._set_status(msg, "success")
            if pending_formula_add.get("return_to_factors"):
                self._formula_pending_return_to_factors = False
                try:
                    self.tabs.setCurrentIndex(0)
                except Exception:
                    pass
        self.saved.emit(sid)
        need_select = bool(run_backtest) or was_new or (sid == before_active)
        if not need_select:
            self._end_busy()
            return
        self._activate_and_maybe_backtest(sid, run_backtest)

    def _activate_and_maybe_backtest(self, sid: str, run_backtest: bool) -> None:
        bridge = self.bridge

        def work() -> Any:
            return bridge.select_scheme(sid)

        def ok(resp: Any) -> None:
            active = sid
            if isinstance(resp, dict) and resp.get("active_scheme_id"):
                active = str(resp.get("active_scheme_id"))
            self._active_scheme_id = active
            schemes = resp.get("schemes") if isinstance(resp, dict) and isinstance(resp.get("schemes"), list) else None
            self._refresh_library(schemes=schemes, active_id=active)
            self._clear_error()
            self.activated.emit(sid)
            if run_backtest:
                self._set_status("已设为当前方案，正在切换到回测模式并运行回测…", "info")
                self._run_after_save(sid)
            else:
                name = str(self._draft.get("name") or sid)
                self._set_status(
                    "已保存并设为当前方案：%s · %s" % (name, self._last_saved_at or ""),
                    "success",
                )
                self._end_busy()

        def err(message: str, info: Dict[str, Any]) -> None:
            self._end_busy()
            self._show_errors("方案已保存，但设为当前方案失败", [message] + _errors_from_info(info))
            self._set_status("方案已保存，但设为当前方案失败", "error")

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _run_after_save(self, sid: str) -> None:
        bridge = self.bridge
        payload = {
            "scheme_id": sid,
            "symbols": list(self._draft.get("symbols") or []),
            "timeframe": self._draft.get("timeframe"),
        }

        def mode_work() -> Any:
            return bridge.set_mode("backtest")

        def mode_ok(_resp: Any) -> None:
            self._set_status("已切换到回测模式，正在运行回测…", "info")

            def bt_work() -> Any:
                return bridge.run_backtest(dict(payload))

            def bt_ok(result: Any) -> None:
                self._end_busy()
                self._clear_error()
                self._set_status("回测完成 · 已切换到回测模式", "success")
                self._allow_close = True
                self.backtested.emit(result if isinstance(result, dict) else {}, sid)
                self.accept()

            def bt_err(message: str, info: Dict[str, Any]) -> None:
                self._end_busy()
                self._show_errors(
                    "方案已保存并切换到回测模式，但回测执行失败",
                    [message] + _errors_from_info(info),
                )
                self._set_status("回测失败：方案已保存，当前处于回测模式；请修正后重试", "error")

            run_async(bt_work, on_ok=bt_ok, on_error=bt_err, owner=self)

        def mode_err(message: str, info: Dict[str, Any]) -> None:
            self._end_busy()
            self._show_errors(
                "方案已保存并设为当前，但切换到回测模式失败",
                [message] + _errors_from_info(info),
            )
            self._set_status("切换到回测模式失败；方案已保存", "error")

        run_async(mode_work, on_ok=mode_ok, on_error=mode_err, owner=self)

    # ------------------------------------------------------------------ 设为当前 / 删除 / 导入 / 导出 / 新建
    def _on_set_current_clicked(self, *_args) -> None:
        if self._busy:
            return
        if self._is_new:
            QMessageBox.information(self, "设为当前方案", "新建方案尚未保存，请先点击「保存方案」。")
            return
        if self._is_dirty() or self._json_dirty:
            QMessageBox.information(
                self,
                "设为当前方案",
                "当前草稿有未保存的修改。\n请先点击「保存方案」，再设为当前方案。",
            )
            return
        sid = self._editing_id
        if not sid or sid == self._active_scheme_id:
            return
        bridge = self.bridge
        self._begin_busy("select")

        def work() -> Any:
            return bridge.select_scheme(sid)

        def ok(resp: Any) -> None:
            active = sid
            if isinstance(resp, dict) and resp.get("active_scheme_id"):
                active = str(resp.get("active_scheme_id"))
            self._active_scheme_id = active
            schemes = resp.get("schemes") if isinstance(resp, dict) and isinstance(resp.get("schemes"), list) else None
            self._refresh_library(schemes=schemes, active_id=active)
            self._clear_error()
            self.activated.emit(sid)
            self._set_status("已设为当前方案：%s" % (self._draft.get("name") or sid), "success")
            self._end_busy()

        def err(message: str, info: Dict[str, Any]) -> None:
            self._end_busy()
            self._show_errors("设为当前方案失败", [message] + _errors_from_info(info))
            self._set_status("设为当前方案失败：" + str(message), "error")

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _on_delete_clicked(self, *_args) -> None:
        if self._busy:
            return
        if self._is_new:
            QMessageBox.information(self, "删除方案", "新建草稿尚未保存，无需删除。可切换方案或关闭对话框放弃。")
            return
        sid = self._editing_id
        if not sid:
            return
        name = str(self._draft.get("name") or sid)
        answer = QMessageBox.question(
            self,
            "删除方案",
            "确定删除方案「%s」（%s）吗？\n此操作不可撤销。" % (name, sid),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        bridge = self.bridge
        self._begin_busy("delete")

        def work() -> Any:
            return bridge.delete_scheme(sid)

        def ok(_resp: Any) -> None:
            self._end_busy()
            self._fetch_library()
            ids = [str(s.get("id")) for s in self._schemes]
            target: Optional[str] = None
            if self._active_scheme_id and self._active_scheme_id in ids:
                target = self._active_scheme_id
            elif ids:
                target = ids[0]
            scheme: Optional[Dict[str, Any]] = None
            if target:
                try:
                    scheme = self.bridge.scheme(target)
                except Exception:
                    scheme = None
            self._clear_error()
            if isinstance(scheme, dict) and scheme:
                self._load_draft(scheme, is_new=False)
            else:
                self._load_draft(self._make_new_draft(), is_new=True)
            self._set_status("已删除方案「%s」" % name, "success")

        def err(message: str, info: Dict[str, Any]) -> None:
            self._end_busy()
            self._show_errors("无法删除方案", [message] + _errors_from_info(info))
            self._set_status("删除失败：" + str(message), "error")
            self._restore_library_selection()

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _default_dir(self) -> str:
        if self._last_dir:
            return self._last_dir
        paths = getattr(self.bridge, "paths", None)
        exports = getattr(paths, "exports_dir", None) if paths is not None else None
        if exports is None:
            try:
                exports = Path(self.bridge.data_dir()) / "exports"
            except Exception:
                exports = Path.cwd() / "exports"
        try:
            Path(exports).mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return str(exports)

    def _on_export_clicked(self, *_args) -> None:
        if self._busy:
            return
        if self._is_new or self._is_dirty() or self._json_dirty:
            QMessageBox.information(
                self,
                "导出方案",
                "请先保存当前方案，再导出已保存的版本。",
            )
            return
        sid = self._editing_id
        if not sid:
            return
        default_path = str(Path(self._default_dir()) / f"{sid}.tradingflow.json")
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "导出方案",
            default_path,
            "TradingFlow 方案 (*.tradingflow.json);;JSON 文件 (*.json);;所有文件 (*)",
        )
        if not path:
            return
        path = str(path)
        if not path.lower().endswith(".json"):
            path += ".tradingflow.json"
        self._last_dir = str(Path(path).parent)
        bridge = self.bridge
        self._begin_busy("export")

        def work() -> Dict[str, Any]:
            wrapper = bridge.export_scheme(sid)
            if not isinstance(wrapper, dict):
                raise RuntimeError("导出结果格式异常")
            if not isinstance(wrapper.get("scheme"), dict):
                wrapper = {
                    "format": "tradingflow.scheme.v1",
                    "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "scheme": wrapper,
                }
            text = json.dumps(wrapper, ensure_ascii=False, indent=2) + "\n"
            Path(path).write_text(text, encoding="utf-8")
            return {"path": path, "scheme_id": sid}

        def ok(result: Dict[str, Any]) -> None:
            self._end_busy()
            self._clear_error()
            self._set_status("已导出：" + str(result.get("path") or path), "success")

        def err(message: str, info: Dict[str, Any]) -> None:
            self._end_busy()
            self._show_errors("导出失败", [message] + _errors_from_info(info))
            self._set_status("导出失败：" + str(message), "error")

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _on_import_clicked(self, *_args) -> None:
        if self._busy:
            return
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "导入方案",
            self._default_dir(),
            "TradingFlow 方案 (*.tradingflow.json *.json);;所有文件 (*)",
        )
        if not path:
            return
        path = str(path)
        self._last_dir = str(Path(path).parent)
        try:
            raw_text = Path(path).read_text(encoding="utf-8-sig")
        except Exception as exc:
            self._show_errors("导入失败：无法读取文件", [str(exc)])
            self._set_status("导入失败：无法读取文件", "error")
            return
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            self._show_errors(
                "导入失败：JSON 解析错误",
                ["第 %d 行第 %d 列：%s" % (exc.lineno, exc.colno, exc.msg)],
            )
            self._set_status("导入失败：文件不是合法 JSON", "error")
            return
        except Exception as exc:
            self._show_errors("导入失败：无法解析文件", [str(exc)])
            self._set_status("导入失败：无法解析文件", "error")
            return
        if not isinstance(payload, dict):
            self._show_errors("导入失败", ["文件顶层必须是 JSON 对象"])
            self._set_status("导入失败：文件格式不正确", "error")
            return
        if "scheme" in payload and not isinstance(payload.get("scheme"), dict):
            self._show_errors("导入失败", ["wrapper 中的 scheme 必须是对象"])
            self._set_status("导入失败：文件格式不正确", "error")
            return
        self._start_import(payload, overwrite=False)

    def _start_import(self, payload: Dict[str, Any], overwrite: bool) -> None:
        if self._busy:
            return
        bridge = self.bridge
        self._begin_busy("import")

        def work() -> Any:
            return bridge.import_scheme(copy.deepcopy(payload), overwrite=bool(overwrite))

        def ok(resp: Any) -> None:
            self._end_busy()
            self._clear_error()
            data = resp if isinstance(resp, dict) else {}
            scheme = data.get("scheme") if isinstance(data.get("scheme"), dict) else None
            sid = str(data.get("id") or ((scheme or {}).get("id") or ""))
            if data.get("active_scheme_id") is not None:
                self._active_scheme_id = str(data.get("active_scheme_id") or "") or None
            if scheme is None and sid:
                try:
                    scheme = self.bridge.scheme(sid)
                except Exception:
                    scheme = None
            if isinstance(scheme, dict) and scheme:
                self._load_draft(scheme, is_new=False)
            else:
                self._refresh_library()
            name = str((scheme or {}).get("name") or sid or "方案")
            suffix = "（覆盖已有方案）" if data.get("overwritten") else ""
            self._set_status("已导入方案「%s」%s" % (name, suffix), "success")

        def err(message: str, info: Dict[str, Any]) -> None:
            self._end_busy()
            code = info.get("code") if isinstance(info, dict) else None
            if code == "SCHEME_EXISTS":
                details = info.get("details") if isinstance(info.get("details"), dict) else {}
                sid = str(details.get("scheme_id") or "?")
                answer = QMessageBox.question(
                    self,
                    "方案已存在",
                    "方案 ID「%s」已存在于方案库。\n\n是否覆盖已有方案？覆盖后原方案内容将被替换。" % sid,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer == QMessageBox.StandardButton.Yes:
                    self._start_import(payload, overwrite=True)
                else:
                    self._set_status("已取消导入（方案已存在）", "muted")
                return
            self._show_errors("导入失败", [message] + _errors_from_info(info))
            self._set_status("导入失败：" + str(message), "error")

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _on_new_clicked(self, *_args) -> None:
        if self._busy:
            return
        if not self._confirm_discard("新建方案"):
            return
        self._load_draft(self._make_new_draft(), is_new=True)
        self.tabs.setCurrentIndex(0)
        self._set_status("已创建新方案草稿；保存后写入方案库", "info")
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    # ------------------------------------------------------------------ 关闭 / 退出保护
    def _confirm_discard(self, action_label: str) -> bool:
        if not self._has_unsaved():
            return True
        text = "当前草稿有未保存的修改。\n确定放弃这些修改并%s吗？" % action_label
        answer = QMessageBox.question(
            self,
            "未保存的修改",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _on_close_clicked(self, *_args) -> None:
        if self._busy:
            return
        self.close()

    def reject(self) -> None:
        if self._busy:
            return
        if self._allow_close or self._confirm_discard("关闭"):
            self._allow_close = True
            super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._busy:
            event.ignore()
            return
        if self._allow_close or self._confirm_discard("关闭"):
            self._allow_close = True
            if self._strategy_lab_panel is not None:
                self._strategy_lab_panel.shutdown()
            event.accept()
        else:
            event.ignore()
