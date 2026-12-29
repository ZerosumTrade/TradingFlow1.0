"""策略工坊「添加 / 编辑因子」对话框。

从 ``studio.py`` 拆分而来；仅依赖 ``studio_helpers``、共享 UI 服务与 Qt，
不导入 ``studio.py``。"""

from __future__ import annotations

import copy
import json
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import theme
from ..indicators.custom_formula import CUSTOM_FORMULA_MAX_EXPR_LEN
from .ai_errors import (
    UNCONFIGURED_TEXT as FACTOR_AI_UNCONFIGURED_TEXT,
    ai_elapsed_text as _ai_elapsed_text,
    ai_error_code as _ai_error_code,
    ai_generated_at_text as _ai_generated_at_text,
    ai_is_unconfigured as _ai_is_unconfigured,
    redact_sensitive as _redact_sensitive,
)
from .bridge import error_text, run_async
from .strategy_search import (
    build_search_space_entry,
    factor_search_space_map as _factor_search_space_map,
    finite_number,
)
from .studio_ai import formula_client_errors
from .studio_helpers import (
    FACTOR_ID_RE,
    FORMULA_AI_EXAMPLES,
    FORMULA_KIND,
    FORMULA_RAW_TOKENS,
    _dialog_geometry,
    _factor_source,
    _fmt_param,
    _formula_text,
    _friendly_factor_ai_error,
    _is_formula_factor,
    _repolish,
)


class FactorEditDialog(QDialog):
    """添加 / 编辑因子：显示名、唯一输出 ID、指标选择与按 schema 渲染的参数表单。"""

    def __init__(
        self,
        indicators: Sequence[Dict[str, Any]],
        existing_ids: Iterable[str],
        factor: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
        ui: Optional[Dict[str, Any]] = None,
        bridge: Any = None,
        ai_mode: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("factorEditDialog")
        self._bridge = bridge
        self._ai_mode = bool(ai_mode)
        self.setWindowTitle("策略工坊 · 因子编辑器")
        self.setModal(True)
        self._ui = ui or {}
        self._c = theme.palette(self._ui)
        rows: List[Dict[str, Any]] = [dict(item) for item in (indicators or []) if isinstance(item, dict)]
        rows.sort(key=lambda item: 0 if item.get("kind") == "builtin" else 1)
        self._indicators: List[Dict[str, Any]] = rows
        self._meta_by_id: Dict[str, Dict[str, Any]] = {
            str(item.get("id")): item for item in rows if item.get("id")
        }
        self._existing_id_list: List[str] = [str(item) for item in (existing_ids or []) if str(item)]
        self._existing_ids = set(self._existing_id_list)
        self._original: Optional[Dict[str, Any]] = copy.deepcopy(factor) if isinstance(factor, dict) else None
        self._original_id = str(self._original.get("id") or "") if self._original else ""
        self._is_edit = self._original is not None
        self._original_is_formula = bool(self._original and _is_formula_factor(self._original))
        self._search_space = _factor_search_space_map(self._original)
        self._result_factor: Optional[Dict[str, Any]] = None
        self._param_rows: List[Dict[str, Any]] = []
        self._syncing = True
        # ---- AI 生成因子（v4.1）状态
        self._ai_running = False
        self._ai_token = 0
        self._ai_error_is_unconfigured = False
        self._ai_source_override: Optional[str] = None
        self._ai_last_demo = False
        self._ai_last_request_demo = False
        self._ai_library_saved = False
        self._library_save_attempted = False
        self._library_saved = False
        self._library_save_error = ""
        self._ai_configured: Optional[bool] = None
        self._demo_available = False
        self._ai_description_syncing = False
        # v5.1：与「因子公式」页联动（在公式页打开 / 保存公式库 / 社区指标 / K线卡片）
        self._formula_page_request: Optional[Dict[str, Any]] = None
        self._fe_formula_community_entries: List[Dict[str, Any]] = []
        self._fe_saved_formula_id: str = ""
        try:
            getter = getattr(bridge, "ai_settings", None)
            if callable(getter):
                settings = getter() or {}
                if isinstance(settings, dict) and "configured" in settings:
                    self._ai_configured = bool(settings.get("configured"))
        except Exception:
            self._ai_configured = None
        self._demo_available = self._ai_configured is False

        width, height, min_w, min_h = _dialog_geometry(880, 860, 640, 500)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self._build_ui()
        self.setStyleSheet(self._build_qss())
        self._populate_initial()
        self._syncing = False
        self._update_ai_controls()
        self._apply_mode_visibility()
        self._fe_refresh_formula_community_combo()
        if self._ai_mode:
            QTimer.singleShot(0, lambda: self.ai_description_edit.setFocus())

    # ------------------------------------------------------------------ 样式 / UI
    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QDialog#factorEditDialog {{ background: {c['bg']}; }}
        QFrame#feHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QFrame#feFooter {{ background: {c['toolbar']}; border: none; border-top: 1px solid {c['toolbar_border']}; }}
        QLabel#feEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QLabel#feTitle {{ font-size: 18px; font-weight: 700; color: {c['text']}; }}
        QFrame#feCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#feParams {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 3px; }}
        QFrame#feError {{ background: {c['down_soft']}; border: 1px solid #F1C2C4; border-radius: 4px; }}
        QLabel#feErrorText {{ color: {c['down']}; }}
        QLabel#feHint {{ color: {c['muted']}; font-size: 10px; }}
        QLabel#feField {{ color: {c['text_secondary']}; font-size: 12px; }}
        QLabel#feDesc {{ color: {c['text_secondary']}; font-size: 11px; }}
        QFrame#feAiCard {{ background: #F5F9FF; border: 1px solid #C9DDF6; border-radius: 5px; }}
        QLabel#feAiTitle {{ color: {c['accent']}; font-size: 12px; font-weight: 700; }}
        QFrame#feAiResult {{ background: #FFFFFF; border: 1px solid #C9DDF6; border-radius: 4px; }}
        QFrame#feAiResult[demo="true"] {{ background: #FFF8E8; border: 1px solid #E8CC96; }}
        QLabel#feAiResultTitle {{ color: {c['accent']}; font-size: 12px; font-weight: 700; }}
        QFrame#feAiError {{ background: {c['down_soft']}; border: 1px solid #F1C2C4; border-radius: 4px; }}
        QLabel#feAiErrorText {{ color: {c['down']}; font-size: 11px; }}
        QLabel#feAiWarn {{ color: {c['warning']}; font-size: 10px; }}
        QLabel#feAiMeta {{ color: {c['muted']}; font-size: 10px; }}
        QPushButton#feExampleBtn {{ text-align: left; padding: 3px 8px; font-size: 10px; }}
        QPlainTextEdit#factorFormulaEdit {{ background: {c['panel_alt']}; border: 1px solid {c['border']}; border-radius: 3px; font-family: "{c['font_mono']}"; font-size: 11px; }}
        QPlainTextEdit#factorAiFormulaPreview {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 3px; font-family: "{c['font_mono']}"; font-size: 10px; }}
        QLabel#feFormulaFeedback {{ font-size: 10px; }}
        """

    def _build_ui(self) -> None:
        c = self._c
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("feHeader")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 10, 12, 10)
        hl.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eyebrow = QLabel("AI FACTOR GENERATOR" if self._ai_mode else "FACTOR DEFINITION", header)
        eyebrow.setObjectName("feEyebrow")
        title = QLabel("AI 生成因子" if self._ai_mode else ("编辑因子" if self._is_edit else "添加因子"), header)
        title.setObjectName("feTitle")
        title.setFont(theme.font(18, bold=True, ui=self._ui))
        self.title_label = title
        titles.addWidget(eyebrow)
        titles.addWidget(title)
        hl.addLayout(titles)
        hl.addStretch(1)
        close_btn = QPushButton("×", header)
        close_btn.setProperty("variant", "close-btn")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip("取消")
        close_btn.clicked.connect(self.reject)
        self.header_close_btn = close_btn
        hl.addWidget(close_btn)
        root.addWidget(header)

        body = QWidget(self)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(16, 12, 16, 10)
        bl.setSpacing(8)

        self.error_banner = QFrame(body)
        self.error_banner.setObjectName("feError")
        eb = QHBoxLayout(self.error_banner)
        eb.setContentsMargins(10, 6, 8, 6)
        self.error_label = QLabel("", self.error_banner)
        self.error_label.setObjectName("feErrorText")
        self.error_label.setWordWrap(True)
        self.error_label.setFont(theme.font(11))
        eb.addWidget(self.error_label, 1)
        self.error_banner.hide()
        bl.addWidget(self.error_banner)

        self.ai_card = self._build_ai_section(body)
        bl.addWidget(self.ai_card)

        card = QFrame(body)
        card.setObjectName("feCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 12)
        cl.setSpacing(8)

        # 显示名
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel("显示名", card)
        lbl.setObjectName("feField")
        lbl.setFixedWidth(78)
        row.addWidget(lbl)
        self.name_edit = QLineEdit(card)
        self.name_edit.setPlaceholderText("例如：快线 EMA(9)")
        self.name_edit.setMaxLength(80)
        self.name_edit.setClearButtonEnabled(True)
        row.addWidget(self.name_edit, 1)
        cl.addLayout(row)

        # 输出变量 ID
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel("输出变量 ID", card)
        lbl.setObjectName("feField")
        lbl.setFixedWidth(78)
        row.addWidget(lbl)
        self.id_edit = QLineEdit(card)
        self.id_edit.setPlaceholderText("如 ema_fast（小写字母开头，2–32 位）")
        self.id_edit.setMaxLength(32)
        row.addWidget(self.id_edit, 1)
        cl.addLayout(row)
        self.id_hint = QLabel("小写字母开头，仅含小写字母、数字、下划线；在方案内唯一。条件引用会随 ID 重命名自动同步。", card)
        self.id_hint.setObjectName("feHint")
        self.id_hint.setWordWrap(True)
        self.id_hint.setContentsMargins(86, 0, 0, 0)
        cl.addWidget(self.id_hint)

        # 因子类型：指标因子 / 自定义公式（DSL）
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel("因子类型", card)
        lbl.setObjectName("feField")
        lbl.setFixedWidth(78)
        row.addWidget(lbl)
        self.mode_combo = QComboBox(card)
        self.mode_combo.setObjectName("factorModeCombo")
        self.mode_combo.addItem("指标因子（内置 / 外部）", "indicator")
        self.mode_combo.addItem("自定义公式（DSL）  ·  可 AI 生成", "formula")
        self.mode_combo.setToolTip("指标因子沿用内置/外部指标与参数表单；自定义公式使用安全表达式 DSL（AI 生成亦为此模式）")
        row.addWidget(self.mode_combo, 1)
        cl.addLayout(row)

        # 指标
        self.indicator_row_widget = QWidget(card)
        row = QHBoxLayout(self.indicator_row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        lbl = QLabel("指标", card)
        lbl.setObjectName("feField")
        lbl.setFixedWidth(78)
        row.addWidget(lbl)
        self.indicator_field_label = lbl
        self.indicator_combo = QComboBox(card)
        self.indicator_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.addWidget(self.indicator_combo, 1)
        cl.addWidget(self.indicator_row_widget)
        self.indicator_desc = QLabel("", card)
        self.indicator_desc.setObjectName("feDesc")
        self.indicator_desc.setWordWrap(True)
        self.indicator_desc.setContentsMargins(86, 0, 0, 0)
        self.indicator_desc.setMinimumHeight(30)
        cl.addWidget(self.indicator_desc)

        # 参数区
        self.params_host = QFrame(card)
        self.params_host.setObjectName("feParams")
        self.params_form = QFormLayout(self.params_host)
        self.params_form.setContentsMargins(12, 10, 12, 10)
        self.params_form.setHorizontalSpacing(12)
        self.params_form.setVerticalSpacing(7)
        self.params_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        cl.addWidget(self.params_host)

        # 自定义公式（DSL）编辑区（仅 formula 模式显示）
        self.formula_host = self._build_formula_section(card)
        cl.addWidget(self.formula_host)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addSpacing(78 + 8)
        self.enabled_cb = QCheckBox("启用该因子", card)
        self.enabled_cb.setChecked(True)
        self.enabled_cb.setToolTip("禁用后不参与指标计算；若信号条件引用已禁用的因子，保存时会被后端校验拒绝")
        row.addWidget(self.enabled_cb)
        row.addSpacing(14)
        self.save_to_library_cb = QCheckBox("同时保存到本地因子库", card)
        self.save_to_library_cb.setObjectName("factorSaveToLibraryCb")
        self.save_to_library_cb.setChecked(True)
        self.save_to_library_cb.setFont(theme.font(11, ui=self._ui))
        self.save_to_library_cb.setToolTip(
            "确定时把该因子 Upsert 到本地因子库（AI 生成成功时已自动入库；此处可取消/再次保存最新修改）；保存失败不会阻止加入方案，仅在状态栏提示"
        )
        row.addWidget(self.save_to_library_cb)
        row.addStretch(1)
        cl.addLayout(row)

        bl.addWidget(card)
        bl.addStretch(1)
        self.body_scroll = QScrollArea(self)
        self.body_scroll.setObjectName("feScroll")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; } "
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        self.body_scroll.setWidget(body)
        root.addWidget(self.body_scroll, 1)

        footer = QFrame(self)
        footer.setObjectName("feFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(18, 8, 14, 8)
        fl.setSpacing(8)
        hint = QLabel("确定后写入草稿；「保存方案」时由后端做最终校验。", footer)
        hint.setObjectName("feHint")
        fl.addWidget(hint, 1)
        self.cancel_btn = QPushButton("取消", footer)
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self.reject)
        fl.addWidget(self.cancel_btn)
        self.ok_btn = QPushButton("保存修改" if self._is_edit else "添加因子", footer)
        self.ok_btn.setProperty("variant", "primary")
        self.ok_btn.setAutoDefault(True)
        self.ok_btn.setDefault(True)
        self.ok_btn.setMinimumWidth(96)
        self.ok_btn.clicked.connect(self._on_accept)
        fl.addWidget(self.ok_btn)
        root.addWidget(footer)

        self.name_edit.textChanged.connect(self._clear_error)
        self.id_edit.textChanged.connect(self._clear_error)
        self.indicator_combo.currentIndexChanged.connect(self._on_indicator_changed)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        self.formula_edit.textChanged.connect(self._on_formula_changed)

    def _build_ai_section(self, parent: QWidget) -> QFrame:
        """顶部 AI 生成因子区：描述 + 可选名称 + 示例 + 生成/本地演示 + 结果预览。"""
        c = self._c
        card = QFrame(parent)
        card.setObjectName("feAiCard")
        v = QVBoxLayout(card)
        v.setContentsMargins(12, 9, 12, 9)
        v.setSpacing(5)

        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel("✨ AI 生成因子", card)
        title.setObjectName("feAiTitle")
        title.setFont(theme.font(12, bold=True, ui=self._ui))
        head.addWidget(title)
        badge = QLabel("自定义公式 DSL · 不自动保存", card)
        badge.setProperty("role", "badge-blue")
        badge.setFont(theme.font(9, bold=True, ui=self._ui))
        head.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        hint = QLabel("描述 → AI 生成 → 预览/修改 → 点击下方确定写入草稿", card)
        hint.setObjectName("feHint")
        head.addWidget(hint)
        v.addLayout(head)

        desc_lbl = QLabel("因子描述（4–500 字）", card)
        desc_lbl.setObjectName("feField")
        v.addWidget(desc_lbl)
        self.ai_description_edit = QPlainTextEdit(card)
        self.ai_description_edit.setObjectName("factorAiDescriptionEdit")
        self.ai_description_edit.setPlaceholderText(
            "描述你想要的因子，例如：\n"
            "· 9/21 EMA 差值占收盘价的百分比，用于捕捉动能\n"
            "· 14日 RSI 与 5日均线差值的动量因子\n"
            "· ATR(14) 占收盘价的百分比，衡量波动率\n"
            "· 量价配合：涨跌幅 × 成交量相对20日均量"
        )
        self.ai_description_edit.setFixedHeight(76)
        self.ai_description_edit.setFont(theme.font(11, ui=self._ui))
        self.ai_description_edit.setTabChangesFocus(True)
        self.ai_description_edit.textChanged.connect(self._on_ai_description_changed)
        v.addWidget(self.ai_description_edit)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.ai_char_lbl = QLabel("0 / 500", card)
        self.ai_char_lbl.setObjectName("feHint")
        row.addWidget(self.ai_char_lbl)
        row.addStretch(1)
        name_lbl = QLabel("名称（可选，≤24 字）", card)
        name_lbl.setObjectName("feHint")
        row.addWidget(name_lbl)
        self.ai_name_edit = QLineEdit(card)
        self.ai_name_edit.setObjectName("factorAiNameEdit")
        self.ai_name_edit.setPlaceholderText("例如：动量差（留空则由 AI 命名）")
        self.ai_name_edit.setMaxLength(24)
        self.ai_name_edit.setClearButtonEnabled(True)
        self.ai_name_edit.setFixedWidth(210)
        row.addWidget(self.ai_name_edit)
        v.addLayout(row)

        ex_lbl = QLabel("点击示例填入描述：", card)
        ex_lbl.setObjectName("feHint")
        v.addWidget(ex_lbl)
        self.ai_example_btns: List[QPushButton] = []
        for idx, (tag, text) in enumerate(FORMULA_AI_EXAMPLES, start=1):
            btn = QPushButton("%d. [%s] %s" % (idx, tag, text), card)
            btn.setObjectName("feExampleBtn%d" % idx)
            btn.setProperty("variant", "tool")
            btn.setAutoDefault(False)
            btn.setFont(theme.font(10, ui=self._ui))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip("点击把这条示例填入上方描述")
            btn.clicked.connect(lambda _checked=False, t=text: self._set_ai_example(t))
            self.ai_example_btns.append(btn)
            v.addWidget(btn)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.ai_generate_btn = QPushButton("AI 生成因子", card)
        self.ai_generate_btn.setObjectName("factorAiGenerateBtn")
        self.ai_generate_btn.setProperty("variant", "primary")
        self.ai_generate_btn.setFixedHeight(28)
        self.ai_generate_btn.setAutoDefault(False)
        self.ai_generate_btn.setToolTip("调用智能体 API 把描述生成为自定义公式因子（仅填入下方表单，不自动加入方案）")
        self.ai_generate_btn.clicked.connect(self._on_ai_generate_clicked)
        btn_row.addWidget(self.ai_generate_btn)
        self.ai_demo_btn = QPushButton("本地演示生成（非 AI）", card)
        self.ai_demo_btn.setObjectName("factorAiDemoBtn")
        self.ai_demo_btn.setAutoDefault(False)
        self.ai_demo_btn.setToolTip("不调用 AI；用本地确定性规则生成一份带「本地演示生成（非真实 AI 模型）」标注的公式示例，可预览/修改")
        self.ai_demo_btn.clicked.connect(self._on_ai_demo_clicked)
        btn_row.addWidget(self.ai_demo_btn)
        btn_row.addStretch(1)
        self.ai_status_lbl = QLabel("", card)
        self.ai_status_lbl.setObjectName("feHint")
        self.ai_status_lbl.setWordWrap(True)
        btn_row.addWidget(self.ai_status_lbl, 1)
        v.addLayout(btn_row)

        self.ai_busy_bar = QProgressBar(card)
        self.ai_busy_bar.setRange(0, 0)
        self.ai_busy_bar.setTextVisible(False)
        self.ai_busy_bar.setFixedHeight(3)
        self.ai_busy_bar.hide()
        v.addWidget(self.ai_busy_bar)

        self.ai_error_banner = QFrame(card)
        self.ai_error_banner.setObjectName("feAiError")
        ael = QHBoxLayout(self.ai_error_banner)
        ael.setContentsMargins(9, 6, 9, 6)
        self.ai_error_label = QLabel("", self.ai_error_banner)
        self.ai_error_label.setObjectName("feAiErrorText")
        self.ai_error_label.setWordWrap(True)
        self.ai_error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.ai_error_label.setFont(theme.font(11, ui=self._ui))
        ael.addWidget(self.ai_error_label, 1)
        self.ai_error_banner.hide()
        v.addWidget(self.ai_error_banner)

        self.ai_result_frame = QFrame(card)
        self.ai_result_frame.setObjectName("feAiResult")
        self.ai_result_frame.setProperty("demo", "false")
        rl = QVBoxLayout(self.ai_result_frame)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(3)
        self.ai_result_title = QLabel("", self.ai_result_frame)
        self.ai_result_title.setObjectName("feAiResultTitle")
        self.ai_result_title.setWordWrap(True)
        self.ai_result_title.setFont(theme.font(12, bold=True, ui=self._ui))
        rl.addWidget(self.ai_result_title)
        self.ai_result_meta = QLabel("", self.ai_result_frame)
        self.ai_result_meta.setObjectName("feAiMeta")
        self.ai_result_meta.setWordWrap(True)
        rl.addWidget(self.ai_result_meta)
        self.ai_rationale_label = QLabel("", self.ai_result_frame)
        self.ai_rationale_label.setWordWrap(True)
        self.ai_rationale_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.ai_rationale_label.setFont(theme.font(11, ui=self._ui))
        self.ai_rationale_label.setStyleSheet(f"color: {c['text']};")
        rl.addWidget(self.ai_rationale_label)
        self.ai_warnings_label = QLabel("", self.ai_result_frame)
        self.ai_warnings_label.setObjectName("feAiWarn")
        self.ai_warnings_label.setWordWrap(True)
        self.ai_warnings_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rl.addWidget(self.ai_warnings_label)
        prev_lbl = QLabel("公式预览（只读；确定前可在下方公式框修改）", self.ai_result_frame)
        prev_lbl.setObjectName("feHint")
        rl.addWidget(prev_lbl)
        self.ai_formula_preview = QPlainTextEdit(self.ai_result_frame)
        self.ai_formula_preview.setObjectName("factorAiFormulaPreview")
        self.ai_formula_preview.setReadOnly(True)
        self.ai_formula_preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.ai_formula_preview.setFont(theme.font(10, mono=True, ui=self._ui))
        self.ai_formula_preview.setFixedHeight(54)
        rl.addWidget(self.ai_formula_preview)
        self.ai_result_frame.hide()
        v.addWidget(self.ai_result_frame)
        self.ai_library_lbl = QLabel("", card)
        self.ai_library_lbl.setObjectName("feAiLibrary")
        self.ai_library_lbl.setWordWrap(True)
        self.ai_library_lbl.setFont(theme.font(10, bold=True, ui=self._ui))
        self.ai_library_lbl.setStyleSheet(f"color: {c['up']};")
        self.ai_library_lbl.hide()
        v.addWidget(self.ai_library_lbl)
        return card

    def _build_formula_section(self, parent: QWidget) -> QWidget:
        """自定义公式编辑区（仅 formula 模式显示）：公式 + DSL 说明 + 说明字段。"""
        host = QWidget(parent)
        host.setObjectName("feFormulaHost")
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(6)
        lbl = QLabel("公式（custom_formula DSL）", host)
        lbl.setObjectName("feField")
        head.addWidget(lbl)
        head.addStretch(1)
        self.formula_lib_combo = QComboBox(host)
        self.formula_lib_combo.setObjectName("factorFormulaLibCombo")
        self.formula_lib_combo.setFixedWidth(190)
        self.formula_lib_combo.setFont(theme.font(10, ui=self._ui))
        self.formula_lib_combo.setToolTip("从「因子公式」页保存的公式库快捷载入（填入公式框；可再修改）")
        self.formula_lib_combo.addItem("从公式库载入…", "")
        self.formula_lib_combo.setEnabled(False)
        self.formula_lib_combo.activated.connect(self._on_formula_lib_combo_selected)
        head.addWidget(self.formula_lib_combo)
        cap = QLabel("单行表达式 · ≤%d 字符" % CUSTOM_FORMULA_MAX_EXPR_LEN, host)
        cap.setObjectName("feHint")
        head.addWidget(cap)
        v.addLayout(head)
        self.formula_edit = QPlainTextEdit(host)
        self.formula_edit.setObjectName("factorFormulaEdit")
        self.formula_edit.setPlaceholderText("例如：(ema(close, 9) - ema(close, 21)) / close * 100")
        self.formula_edit.setFixedHeight(66)
        self.formula_edit.setFont(theme.font(11, mono=True, ui=self._ui))
        self.formula_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.formula_edit.setTabChangesFocus(True)
        v.addWidget(self.formula_edit)

        # v5.1：与「因子公式」页同款能力（K 线原始数据卡 / 社区指标 / 公式库 / 打开完整公式页）
        qraw = QHBoxLayout()
        qraw.setSpacing(4)
        qlbl = QLabel("K线数据", host)
        qlbl.setObjectName("feField")
        qlbl.setFixedWidth(78)
        qraw.addWidget(qlbl)
        for key, label, desc in FORMULA_RAW_TOKENS:
            rb = QPushButton(key, host)
            rb.setObjectName("feFormulaRawBtn_%s" % key)
            rb.setProperty("feFormulaRaw", key)
            rb.setFixedHeight(24)
            rb.setMinimumWidth(44)
            rb.setAutoDefault(False)
            rb.setFont(theme.font(9, ui=self._ui))
            rb.setToolTip("%s（%s）：%s（点击插入到公式光标处）" % (label, key, desc))
            rb.clicked.connect(lambda _c=False, k=key: self._fe_insert_formula(k))
            qraw.addWidget(rb)
        qraw.addStretch(1)
        v.addLayout(qraw)
        qrow = QHBoxLayout()
        qrow.setSpacing(5)
        qclbl = QLabel("社区指标", host)
        qclbl.setObjectName("feField")
        qclbl.setFixedWidth(78)
        qrow.addWidget(qclbl)
        self.fe_formula_community_combo = QComboBox(host)
        self.fe_formula_community_combo.setObjectName("feFormulaCommunityCombo")
        self.fe_formula_community_combo.setMinimumWidth(180)
        self.fe_formula_community_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.fe_formula_community_combo.setFont(theme.font(10, ui=self._ui))
        self.fe_formula_community_combo.addItem("插入社区指标（id / 输出 / 默认参数）…", "")
        self.fe_formula_community_combo.setToolTip("与「因子公式」页同一个社区指标库：选择即插入 community(\"id\", \"输出\", 输入...) 模板，可再修改参数")
        self.fe_formula_community_combo.activated.connect(self._on_fe_community_selected)
        qrow.addWidget(self.fe_formula_community_combo, 1)
        self.fe_formula_save_lib_btn = QPushButton("保存到公式库", host)
        self.fe_formula_save_lib_btn.setObjectName("feFormulaSaveLibBtn")
        self.fe_formula_save_lib_btn.setFixedHeight(25)
        self.fe_formula_save_lib_btn.setAutoDefault(False)
        self.fe_formula_save_lib_btn.setToolTip("把当前公式 + 显示名 + 说明保存到「因子公式」页的公式库（data/factor_library/formulas.json），之后可在两处快捷载入")
        self.fe_formula_save_lib_btn.clicked.connect(self._fe_save_formula_to_library)
        qrow.addWidget(self.fe_formula_save_lib_btn)
        self.fe_formula_open_btn = QPushButton("在因子公式页中打开…", host)
        self.fe_formula_open_btn.setObjectName("feFormulaOpenPageBtn")
        self.fe_formula_open_btn.setFixedHeight(25)
        self.fe_formula_open_btn.setAutoDefault(False)
        self.fe_formula_open_btn.setToolTip("关闭此对话框，把名称/公式/说明带入「因子公式」页：可用完整 K 线卡片、社区指标卡、真实行情预览、公式库，并在那里「保存并添加为因子」或更新当前因子")
        self.fe_formula_open_btn.clicked.connect(self._open_in_formula_page)
        qrow.addWidget(self.fe_formula_open_btn)
        v.addLayout(qrow)

        self.formula_valid_lbl = QLabel("公式为空（请输入表达式，或先用上方 AI 生成）", host)
        self.formula_valid_lbl.setObjectName("feFormulaFeedback")
        self.formula_valid_lbl.setWordWrap(True)
        self.formula_valid_lbl.setFont(theme.font(10, ui=self._ui))
        self.formula_valid_lbl.setStyleSheet(f"color: {self._c['muted']};")
        v.addWidget(self.formula_valid_lbl)
        hint = QLabel(
            "变量：open / high / low / close / volume / hl2 / hlc3 / ohlc4；函数：ma、ema、rsi、atr、std、highest、lowest、abs、max、min、ref"
            "（周期 n 为整数字面量）；运算：+ - * / %、比较 > >= < <= == !=（输出 1.0/0.0，任一操作数缺失→None）、一元 ±、括号；"
            "社区：community(\"指标id\", \"输出名\", 输入默认值...)（与「因子公式」页同一社区库）。"
            "支持单个比较；不支持逻辑 and/or/not、链式比较、三元、赋值、属性、下标。公式库/完整卡片/真实预览可点「在因子公式页中打开…」。",
            host,
        )
        hint.setObjectName("feHint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        desc_widget = QWidget(host)
        self.formula_desc_widget = desc_widget
        dh = QHBoxLayout(desc_widget)
        dh.setContentsMargins(0, 0, 0, 0)
        dh.setSpacing(8)
        dlbl = QLabel("因子说明", desc_widget)
        dlbl.setObjectName("feField")
        dlbl.setFixedWidth(78)
        dh.addWidget(dlbl)
        self.factor_desc_edit = QLineEdit(desc_widget)
        self.factor_desc_edit.setObjectName("factorFormulaDescriptionEdit")
        self.factor_desc_edit.setPlaceholderText("可选；AI 生成时会填入返回的 description（≤500 字）")
        self.factor_desc_edit.setMaxLength(500)
        dh.addWidget(self.factor_desc_edit, 1)
        v.addWidget(desc_widget)
        return host

    def _refresh_formula_lib_combo(self) -> None:
        """从 bridge.list_factor_formulas() 刷新快捷载入下拉（无库时禁用并提示）。"""
        self._formula_lib_entries: List[Dict[str, Any]] = []
        combo = getattr(self, "formula_lib_combo", None)
        if combo is None:
            return
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("从公式库载入…", "")
        lister = getattr(self._bridge, "list_factor_formulas", None) if self._bridge is not None else None
        rows: List[Dict[str, Any]] = []
        if callable(lister):
            try:
                resp = lister() or {}
                raw = resp.get("formulas") if isinstance(resp, dict) else None
                if isinstance(raw, list):
                    rows = [dict(x) for x in raw if isinstance(x, dict)]
            except Exception:
                rows = []
        self._formula_lib_entries = rows
        try:
            combo.setProperty("loadedFormulaId", "")
        except Exception:
            pass
        for entry in rows:
            name = str(entry.get("name") or entry.get("id") or "未命名公式")
            combo.addItem(name, str(entry.get("id") or ""))
        if not rows:
            combo.setToolTip("公式库为空或当前版本不支持；请先到「因子公式」页保存公式")
            combo.setEnabled(False)
            combo.setItemText(0, "从公式库载入…（空）" if callable(lister) else "从公式库载入…（不可用）")
        else:
            combo.setToolTip("从因子公式库载入公式到公式框（%d 条；名称：%s）" % (len(rows), "、".join(str(x.get("name") or x.get("id")) for x in rows[:5])))
            combo.setEnabled(True)
        combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def _on_formula_lib_combo_selected(self, index: int) -> None:
        entries = getattr(self, "_formula_lib_entries", [])
        if not entries or index <= 0 or index - 1 >= len(entries):
            return
        entry = entries[index - 1]
        formula = str(entry.get("formula") or "").strip()
        if not formula:
            return
        self._syncing = True
        try:
            self.mode_combo.setCurrentIndex(self.mode_combo.findData("formula"))
            self.formula_edit.setPlainText(formula)
        finally:
            self._syncing = False
        self._apply_mode_visibility()
        self._clear_error()
        self._update_formula_feedback()
        self._fe_saved_formula_id = str(entry.get("id") or "")
        try:
            self.formula_lib_combo.setProperty("loadedFormulaId", str(entry.get("id") or ""))
        except Exception:
            pass
        self.formula_lib_combo.setCurrentIndex(0)
        self.formula_lib_combo.setToolTip("已载入公式库条目：%s（可修改后确定）" % (entry.get("name") or entry.get("id")))

    # ------------------------------------------------------------------ v5.1 与「因子公式」页联动
    def _fe_insert_formula(self, text: str) -> None:
        if not hasattr(self, "formula_edit"):
            return
        cursor = self.formula_edit.textCursor()
        cursor.insertText(str(text))
        self.formula_edit.setTextCursor(cursor)
        self.formula_edit.setFocus()
        self._on_formula_changed()

    def _fe_refresh_formula_community_combo(self) -> None:
        combo = getattr(self, "fe_formula_community_combo", None)
        if combo is None:
            return
        entries: List[Dict[str, Any]] = []
        lister = getattr(self._bridge, "community_indicators", None) if self._bridge is not None else None
        if callable(lister):
            try:
                resp = lister(include_code=False) or {}
                raw = resp.get("indicators") if isinstance(resp, dict) else resp
                if isinstance(raw, list):
                    entries = [dict(x) for x in raw if isinstance(x, dict)]
            except Exception:
                entries = []
        self._fe_formula_community_entries = entries
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem("插入社区指标（id / 输出 / 默认参数）…" if entries else "社区指标库为空/不可用", "")
            for ind in entries:
                iid = str(ind.get("id") or "")
                if not iid:
                    continue
                nm = str(ind.get("name") or iid)
                eng = str(ind.get("engine") or "")
                combo.addItem("%s · %s%s" % (nm, iid, (" [%s]" % eng) if eng else ""), iid)
            combo.setEnabled(bool(entries))
            combo.setCurrentIndex(0)
        finally:
            combo.blockSignals(False)

    @staticmethod
    def _fe_community_call_template(ind: Dict[str, Any]) -> str:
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
            if isinstance(default, bool):
                args.append("True" if default else "False")
            elif isinstance(default, (int, float)):
                if isinstance(default, float) and default.is_integer():
                    args.append(str(int(default)))
                else:
                    args.append(str(default))
            elif default is None:
                args.append("0")
            else:
                args.append(json.dumps(str(default), ensure_ascii=False))
        return "community(%s)" % ", ".join(args)

    def _on_fe_community_selected(self, index: int) -> None:
        entries = getattr(self, "_fe_formula_community_entries", [])
        combo = getattr(self, "fe_formula_community_combo", None)
        if combo is not None:
            combo.setCurrentIndex(0)
        if index <= 0 or index - 1 >= len(entries):
            return
        ind = entries[index - 1]
        try:
            template = self._fe_community_call_template(ind)
        except Exception:
            return
        self._fe_insert_formula(template)

    def _fe_save_formula_to_library(self) -> None:
        formula = " ".join(self.formula_edit.toPlainText().split())
        if not formula:
            self.formula_valid_lbl.setText("公式为空，无法保存到公式库")
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['down']};")
            return
        errs = formula_client_errors(formula)
        if errs:
            self.formula_valid_lbl.setText("公式校验未通过：" + "；".join(errs[:4]))
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['down']};")
            return
        saver = getattr(self._bridge, "save_factor_formula", None) if self._bridge is not None else None
        if not callable(saver):
            self.formula_valid_lbl.setText("当前版本不支持因子公式库（bridge.save_factor_formula 不可用）")
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['down']};")
            return
        name = (self.name_edit.text().strip() or "因子公式")[:40]
        desc = (self.factor_desc_edit.text().strip() or "")[:300]
        payload: Dict[str, Any] = {"name": name, "formula": formula, "description": desc, "category": "用户公式"}
        # 若编辑的是公式库条目，则更新该条目而非重复新增
        editing_id = str(getattr(self, "_fe_saved_formula_id", "") or "")
        if editing_id:
            payload["id"] = editing_id
        try:
            resp = saver(payload)
        except Exception as exc:
            msg, _info = error_text(exc)
            self.formula_valid_lbl.setText("保存到公式库失败：" + str(msg or exc or "未知错误"))
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['down']};")
            return
        if isinstance(resp, dict) and resp.get("ok") is False:
            self.formula_valid_lbl.setText("保存到公式库失败：" + str(resp.get("message") or resp.get("error") or "校验未通过"))
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['down']};")
            return
        self._refresh_formula_lib_combo()
        try:
            self.formula_lib_combo.setProperty("loadedFormulaId", "")
        except Exception:
            pass
        fobj = resp.get("formula") if isinstance(resp, dict) else None
        fname = str((fobj or {}).get("name") or name) if isinstance(fobj, dict) else name
        if isinstance(fobj, dict) and fobj.get("id"):
            self._fe_saved_formula_id = str(fobj.get("id") or "")
            try:
                self.formula_lib_combo.setProperty("loadedFormulaId", self._fe_saved_formula_id)
            except Exception:
                pass
        self.formula_valid_lbl.setText("已保存到因子公式库：%s（可在本对话框「从公式库载入」或「因子公式」页使用）" % fname)
        self.formula_valid_lbl.setStyleSheet(f"color: {self._c['up']};")

    @property
    def formula_page_request(self) -> Optional[Dict[str, Any]]:
        """v5.1：在「因子公式页中打开…」时返回给 FactorStudioDialog 的请求（名称/公式/说明/库 id）。"""
        return self._formula_page_request

    def _open_in_formula_page(self) -> None:
        """关闭添加/编辑因子弹窗，把当前内容带入「因子公式」页（完整卡片/预览/公式库/保存并添加）。"""
        formula = " ".join(self.formula_edit.toPlainText().split())
        src = "user"
        try:
            f = self.factor()
            if isinstance(f, dict):
                src = _factor_source(f) or "user"
        except Exception:
            pass
        self._formula_page_request = {
            "name": self.name_edit.text().strip(),
            "formula": formula,
            "description": self.factor_desc_edit.text().strip(),
            "category": "",
            "source": src,
            "library_id": self._fe_saved_formula_id or "",
        }
        self.accept()

    # ------------------------------------------------------------------ 初始化
    def _populate_initial(self) -> None:
        self._syncing = True
        try:
            self._fill_indicator_combo()
            original = self._original or {}
            self.mode_combo.blockSignals(True)
            mode_idx = self.mode_combo.findData("formula" if self._original_is_formula else "indicator")
            self.mode_combo.setCurrentIndex(mode_idx if mode_idx >= 0 else 0)
            self.mode_combo.blockSignals(False)
            self.name_edit.setText(str(original.get("name") or ""))
            self.id_edit.setText(str(original.get("id") or ""))
            self.enabled_cb.setChecked(bool(original.get("enabled", True)))
            if self._original_is_formula:
                self.formula_edit.setPlainText(_formula_text(original))
                self.factor_desc_edit.setText(str(original.get("description") or ""))
            indicator_id = str(original.get("indicator") or "")
            if not self._is_edit:
                n = 1
                while f"factor_{n}" in self._existing_ids:
                    n += 1
                self.name_edit.setText(f"新因子 {n}")
                self.id_edit.setText(f"factor_{n}")
                if not indicator_id:
                    if "ema" in self._meta_by_id:
                        indicator_id = "ema"
                    elif self._indicators:
                        indicator_id = str(self._indicators[0].get("id") or "")
                    else:
                        indicator_id = ""
            self._select_indicator(indicator_id)
            self._update_indicator_desc()
            if self._is_edit:
                self._rebuild_params(indicator_id, values=original.get("params") if isinstance(original.get("params"), dict) else None, use_defaults=False)
            else:
                self._rebuild_params(indicator_id, values=None, use_defaults=True)
            self._apply_mode_visibility()
            self._update_formula_feedback()
            self._refresh_formula_lib_combo()
        finally:
            self._syncing = False

    def _fill_indicator_combo(self) -> None:
        self.indicator_combo.blockSignals(True)
        self.indicator_combo.clear()
        for meta in self._indicators:
            ind_id = str(meta.get("id") or "")
            kind = "内置" if meta.get("kind") == "builtin" else ("外部" if meta.get("kind") == "external" else "指标")
            name = str(meta.get("name") or ind_id)
            self.indicator_combo.addItem(f"[{kind}]  {name}  ·  {ind_id}", ind_id)
            self.indicator_combo.setItemData(
                self.indicator_combo.count() - 1,
                str(meta.get("description") or ""),
                Qt.ItemDataRole.ToolTipRole,
            )
        if not self._indicators:
            self.indicator_combo.addItem("（无可用指标，请检查指标配置）", "")
        self.indicator_combo.blockSignals(False)

    def _select_indicator(self, indicator_id: str) -> None:
        self.indicator_combo.blockSignals(True)
        try:
            idx = self.indicator_combo.findData(indicator_id)
            if idx < 0 and indicator_id:
                self.indicator_combo.addItem(f"[未知]  {indicator_id}（指标不存在，请重新选择）", indicator_id)
                idx = self.indicator_combo.count() - 1
            if idx < 0 and self.indicator_combo.count():
                idx = 0
            if idx >= 0:
                self.indicator_combo.setCurrentIndex(idx)
        finally:
            self.indicator_combo.blockSignals(False)

    def _current_indicator(self) -> str:
        data = self.indicator_combo.currentData()
        return str(data or "")

    def _meta(self, indicator_id: str) -> Optional[Dict[str, Any]]:
        return self._meta_by_id.get(str(indicator_id or ""))

    def _update_indicator_desc(self) -> None:
        meta = self._meta(self._current_indicator())
        if meta is None:
            if self._current_indicator():
                self.indicator_desc.setText("未知指标：%s。无法编辑参数，请重新选择有效指标。" % self._current_indicator())
            else:
                self.indicator_desc.setText("暂无可选指标。")
            return
        desc = str(meta.get("description") or "").strip() or "（该指标暂无说明）"
        self.indicator_desc.setText(desc)

    # ------------------------------------------------------------------ 参数表单
    def _clear_params_form(self) -> None:
        while self.params_form.count():
            item = self.params_form.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._param_rows = []

    def _rebuild_params(
        self,
        indicator_id: str,
        *,
        values: Optional[Dict[str, Any]] = None,
        use_defaults: bool = True,
    ) -> None:
        self._clear_params_form()
        meta = self._meta(indicator_id)
        if meta is None:
            hint = QLabel("未知指标无法渲染参数，请选择有效指标。" if indicator_id else "请选择指标。", self.params_host)
            hint.setObjectName("feHint")
            hint.setWordWrap(True)
            self.params_form.addRow(hint)
            return
        specs = [spec for spec in (meta.get("params") or []) if isinstance(spec, dict) and spec.get("name")]
        if not specs:
            hint = QLabel("该指标无需参数。", self.params_host)
            hint.setObjectName("feHint")
            self.params_form.addRow(hint)
            return
        source = {} if use_defaults or not isinstance(values, dict) else values
        for spec in specs:
            name = str(spec["name"])
            ptype = str(spec.get("type") or "float")
            label = str(spec.get("label") or name)
            field_label = QLabel(f"{label}（{name}）" if label != name else name, self.params_host)
            field_label.setObjectName("feField")
            field_label.setToolTip(str(spec.get("description") or label))
            raw_value = source.get(name, spec.get("default"))
            widget, hint_text, decimals = self._make_param_widget(ptype, spec, raw_value)
            widget.setObjectName("factorParam_%s" % re.sub(r"[^A-Za-z0-9_]", "_", name))
            field = QWidget(self.params_host)
            field_layout = QVBoxLayout(field)
            field_layout.setContentsMargins(0, 0, 0, 0)
            field_layout.setSpacing(3)
            fh = QHBoxLayout()
            fh.setSpacing(8)
            fh.addWidget(widget, 1)
            if hint_text:
                hint = QLabel(hint_text, field)
                hint.setObjectName("feHint")
                fh.addWidget(hint, 0)
            field_layout.addLayout(fh)
            row: Dict[str, Any] = {"name": name, "type": ptype, "widget": widget, "spec": spec, "decimals": decimals}
            if ptype in ("int", "float", "number", "double"):
                saved = self._search_space.get(name) or {}
                raw_saved_values = saved.get("values")
                saved_values = (
                    [num for num in (finite_number(item) for item in raw_saved_values) if num is not None]
                    if isinstance(raw_saved_values, (list, tuple))
                    else []
                )
                saved_min = saved.get("min", saved_values[0] if saved_values else None)
                saved_max = saved.get("max", saved_values[-1] if saved_values else None)
                saved_step = saved.get("step")
                if saved_step is None and len(saved_values) > 1:
                    saved_step = saved_values[1] - saved_values[0]
                defaults = (
                    saved_min if saved_min is not None else spec.get("min"),
                    saved_max if saved_max is not None else spec.get("max"),
                    saved_step if saved_step is not None else spec.get("step", 1 if ptype == "int" else 0.1),
                )
                search_row = QHBoxLayout()
                search_row.setSpacing(5)
                for caption, key, default, width in (
                    ("最小", "min", defaults[0], 66),
                    ("最大", "max", defaults[1], 66),
                    ("步长", "step", defaults[2], 58),
                ):
                    cap = QLabel(caption, field)
                    cap.setObjectName("feHint")
                    search_row.addWidget(cap)
                    edit = QLineEdit(field)
                    edit.setObjectName("factorParam_%s_%sEdit" % (re.sub(r"[^A-Za-z0-9_]", "_", name), key.title()))
                    edit.setMinimumWidth(48)
                    edit.setFixedWidth(width)
                    edit.setAlignment(Qt.AlignmentFlag.AlignRight)
                    edit.setPlaceholderText("必填" if key in ("min", "max") else ">0")
                    edit.setText("" if default is None else _fmt_param(default))
                    edit.setToolTip("%s 的寻优空间%s；勾选「加入寻优空间」后生效（单参数最多 100 个候选）" % (name, caption))
                    search_row.addWidget(edit)
                    row["%s_edit" % key] = edit
                search_cb = QCheckBox("加入寻优空间", field)
                search_cb.setObjectName("factorParam_%s_SearchCb" % re.sub(r"[^A-Za-z0-9_]", "_", name))
                search_cb.setChecked(bool(saved))
                search_cb.setToolTip("保存到 factor.search_space；策略实验室将按 min / max / step 展开候选值")
                search_row.addWidget(search_cb)
                search_row.addStretch(1)
                row["search_cb"] = search_cb
                field_layout.addLayout(search_row)
            self.params_form.addRow(field_label, field)
            self._param_rows.append(row)

    def _make_param_widget(self, ptype: str, spec: Dict[str, Any], value: Any) -> Tuple[QWidget, str, int]:
        name = str(spec.get("name") or "")
        if ptype == "select":
            combo = QComboBox(self.params_host)
            options = spec.get("options") or []
            allowed: List[Any] = []
            for option in options:
                if isinstance(option, dict):
                    opt_value = option.get("value")
                    opt_label = str(option.get("label") or opt_value if option.get("label") is not None else opt_value)
                    if opt_label == str(opt_value):
                        opt_label = str(opt_value)
                    else:
                        opt_label = f"{opt_label}  ({opt_value})"
                else:
                    opt_value = option
                    opt_label = str(option)
                allowed.append(opt_value)
                combo.addItem(opt_label, opt_value)
            if value is not None and value not in allowed:
                combo.addItem(f"{value}（未知选项）", value)
            idx = combo.findData(value)
            if idx < 0 and value is None and combo.count():
                idx = 0
            if idx >= 0:
                combo.setCurrentIndex(idx)
            return combo, "", 0
        if ptype == "int":
            spin = QSpinBox(self.params_host)
            lo = spec.get("min")
            hi = spec.get("max")
            low = -1_000_000_000 if lo is None else int(lo)
            high = 1_000_000_000 if hi is None else int(hi)
            if low > high:
                low, high = high, low
            spin.setRange(low, high)
            try:
                step = int(spec.get("step") or 1)
            except (TypeError, ValueError):
                step = 1
            spin.setSingleStep(max(1, step))
            default = spec.get("default", low)
            try:
                number = int(default if value is None else value)
            except (TypeError, ValueError):
                number = low
            spin.setValue(max(low, min(high, number)))
            spin.setAlignment(Qt.AlignmentFlag.AlignRight)
            hint = ""
            if lo is not None or hi is not None:
                hint = f"{lo if lo is not None else '−∞'} – {hi if hi is not None else '+∞'}"
            spin.setToolTip(f"{name}: {hint or '整数'}（步长 {max(1, step)}）")
            return spin, hint, 0
        # float（默认）
        spin = QDoubleSpinBox(self.params_host)
        lo = spec.get("min")
        hi = spec.get("max")
        low = -1e12 if lo is None else float(lo)
        high = 1e12 if hi is None else float(hi)
        if low > high:
            low, high = high, low
        try:
            step = float(spec.get("step") or 0.1)
        except (TypeError, ValueError):
            step = 0.1
        if step <= 0:
            step = 0.1
        absolute = abs(step)
        if absolute >= 0.1:
            decimals = 2
        elif absolute >= 0.01:
            decimals = 3
        else:
            decimals = 4
        spin.setDecimals(decimals)
        spin.setRange(low, high)
        spin.setSingleStep(step)
        try:
            default = float(spec.get("default", 0.0))
        except (TypeError, ValueError):
            default = 0.0
        try:
            number = float(default if value is None else value)
        except (TypeError, ValueError):
            number = default
        if not math.isfinite(number):
            number = default
        spin.setValue(max(low, min(high, number)))
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        hint = ""
        if lo is not None or hi is not None:
            hint = f"{lo if lo is not None else '−∞'} – {hi if hi is not None else '+∞'}"
        spin.setToolTip(f"{name}: {hint or '数字'}（步长 {step:g}）")
        return spin, hint, decimals

    def _on_indicator_changed(self, _index: int) -> None:
        if self._syncing:
            return
        indicator_id = self._current_indicator()
        self._update_indicator_desc()
        self._rebuild_params(indicator_id, values=None, use_defaults=True)
        self._clear_error()

    # ------------------------------------------------------------------ AI 生成 / formula 模式（v4.1）
    def _is_formula_mode(self) -> bool:
        return str(self.mode_combo.currentData() or "indicator") == FORMULA_KIND

    def _on_mode_changed(self, _index: int) -> None:
        if self._syncing:
            return
        self._clear_error()
        self._apply_mode_visibility()
        self._update_formula_feedback()

    def _apply_mode_visibility(self) -> None:
        formula = self._is_formula_mode()
        for widget in (
            getattr(self, "indicator_row_widget", None),
            getattr(self, "indicator_desc", None),
            getattr(self, "params_host", None),
        ):
            if widget is not None:
                widget.setVisible(not formula)
        host = getattr(self, "formula_host", None)
        if host is not None:
            host.setVisible(formula)

    def _on_formula_changed(self) -> None:
        if self._syncing:
            return
        self._clear_error()
        self._update_formula_feedback()

    def _update_formula_feedback(self) -> None:
        if not hasattr(self, "formula_valid_lbl"):
            return
        text = self.formula_edit.toPlainText().strip()
        if not text:
            self.formula_valid_lbl.setText("公式为空（请输入表达式，或先用上方 AI 生成）")
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['muted']};")
            return
        errs = formula_client_errors(text)
        if errs:
            self.formula_valid_lbl.setText("公式校验未通过：" + "；".join(errs[:4]))
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['down']};")
        else:
            self.formula_valid_lbl.setText("公式通过本地 DSL 校验（保存时后端仍会复核；输出长度与 K 线对齐）")
            self.formula_valid_lbl.setStyleSheet(f"color: {self._c['up']};")

    def _set_ai_example(self, text: str) -> None:
        self._ai_description_syncing = True
        try:
            self.ai_description_edit.setPlainText(str(text or ""))
            cursor = self.ai_description_edit.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.ai_description_edit.setTextCursor(cursor)
        finally:
            self._ai_description_syncing = False
        self._on_ai_description_changed()
        self.ai_description_edit.setFocus()

    def _on_ai_description_changed(self) -> None:
        if self._ai_description_syncing:
            return
        text = self.ai_description_edit.toPlainText()
        if len(text) > 500:
            self._ai_description_syncing = True
            try:
                cursor = self.ai_description_edit.textCursor()
                pos = min(cursor.position(), 500)
                self.ai_description_edit.setPlainText(text[:500])
                cursor = self.ai_description_edit.textCursor()
                cursor.setPosition(pos)
                self.ai_description_edit.setTextCursor(cursor)
            finally:
                self._ai_description_syncing = False
            text = text[:500]
        self.ai_char_lbl.setText("%d / 500" % len(text))
        self._clear_error()

    def _update_ai_controls(self) -> None:
        if not hasattr(self, "ai_generate_btn"):
            return
        running = self._ai_running
        self.ai_busy_bar.setVisible(running)
        self.ai_generate_btn.setEnabled(not running)
        self.ai_generate_btn.setText("AI 生成中…" if running else "AI 生成因子")
        self.ai_demo_btn.setVisible(bool(self._demo_available))
        self.ai_demo_btn.setEnabled(not running)
        self.ai_description_edit.setReadOnly(running)
        self.ai_name_edit.setEnabled(not running)
        for btn in self.ai_example_btns:
            btn.setEnabled(not running)
        self.cancel_btn.setEnabled(not running)
        self.ok_btn.setEnabled(not running)
        self.header_close_btn.setEnabled(not running)
        if running:
            self.ai_status_lbl.setText(
                "本地演示规则正在生成公式…（不调用 AI 模型）"
                if getattr(self, "_ai_last_request_demo", False)
                else "AI 正在生成公式因子…（不自动加入方案）"
            )
        else:
            cur = self.ai_status_lbl.text()
            if cur.startswith("AI 正在") or cur.startswith("本地演示规则正在"):
                self.ai_status_lbl.setText("")

    def _show_ai_error(self, text: str, *, unconfigured: bool = False, hide_result: bool = True) -> None:
        self.ai_error_label.setText(str(text or "AI 生成失败"))
        self.ai_error_banner.show()
        self.ai_library_lbl.hide()
        if unconfigured:
            self._demo_available = True
        if hide_result:
            self.ai_result_frame.hide()
        self._update_ai_controls()

    def _clear_ai_error(self, *_args) -> None:
        if self.ai_error_banner.isVisible():
            self.ai_error_label.setText("")
            self.ai_error_banner.hide()
        self._ai_error_is_unconfigured = False

    def _on_ai_generate_clicked(self, *_args) -> None:
        self._start_ai_generate(False)

    def _on_ai_demo_clicked(self, *_args) -> None:
        self._start_ai_generate(True)

    def _factor_ai_payload(self, demo: bool) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "description": self.ai_description_edit.toPlainText().strip()[:500],
            "existing_factor_ids": list(self._existing_id_list),
        }
        name = self.ai_name_edit.text().strip()
        if name:
            payload["name"] = name[:24]
        if demo:
            payload["demo"] = True
        return payload

    def _start_ai_generate(self, demo: bool = False) -> None:
        if self._ai_running:
            return
        if self._is_formula_mode() and not self._ai_running:
            pass
        desc = self.ai_description_edit.toPlainText().strip()
        if len(desc) < 4:
            self._show_ai_error("请先填写因子描述（4–500 字），再生成公式因子。")
            self.ai_description_edit.setFocus()
            return
        if len(desc) > 500:
            desc = desc[:500]
        bridge = self._bridge
        optimize = getattr(bridge, "ai_generate_factor", None) if bridge is not None else None
        if not callable(optimize):
            self._show_ai_error("当前版本不支持 AI 生成因子（bridge.ai_generate_factor 不可用）。请更新版本后重试。")
            return
        self._clear_ai_error()
        payload = self._factor_ai_payload(demo)
        self._ai_last_request_demo = bool(demo)
        self._ai_running = True
        self._ai_token += 1
        token = self._ai_token
        self._update_ai_controls()

        def work() -> Any:
            return optimize(payload)

        def ok(resp: Any) -> None:
            if token != self._ai_token:
                return
            self._ai_running = False
            self._update_ai_controls()
            self._handle_ai_response(resp, demo)

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._ai_token:
                return
            self._ai_running = False
            self._update_ai_controls()
            self._handle_ai_error(message, info if isinstance(info, dict) else {}, demo)

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _handle_ai_error(self, message: Any, info: Any, demo: bool) -> None:
        info = info if isinstance(info, dict) else {}
        unconfigured = _ai_is_unconfigured(message, info) or _ai_error_code(info).upper() == "AI_NOT_CONFIGURED"
        if unconfigured:
            self._demo_available = True
            text = (
                FACTOR_AI_UNCONFIGURED_TEXT
                + "。\n\n请前往「设置 → 智能体 API」填写 Base URL / Model / API Key 并测试连接后再试；"
                "也可以先点击「本地演示生成（非 AI）」预览一个带「本地演示生成（非真实 AI 模型）」标注的公式示例。"
            )
            self._show_ai_error(text, unconfigured=True)
            self._update_ai_controls()
            self.ai_status_lbl.setText("尚未配置智能体 API：可配置后重试，或使用本地演示生成（非 AI）。")
            return
        friendly = _friendly_factor_ai_error(message, info)
        code = _ai_error_code(info)
        suffix = ("（错误码：%s）" % _redact_sensitive(code)) if code else ""
        self._show_ai_error(
            "%s%s\n\n当前表单未改变；可调整描述后重试%s。"
            % (friendly, suffix, "，或使用本地演示生成（非 AI）" if self._demo_available else "")
        )
        self.ai_status_lbl.setText("AI 生成失败：" + friendly)

    def _unique_ai_id(self, raw_id: str, name: str) -> Tuple[str, str]:
        raw = str(raw_id or "").strip()
        others = set(self._existing_id_list)
        if self._is_edit and self._original_id:
            others.discard(self._original_id)

        def _norm(text: Any) -> str:
            t = re.sub(r"[^a-z0-9_]+", "_", str(text or "").strip().lower()).strip("_")
            if t and not t[0].isalpha():
                t = "ai_" + t
            if len(t) == 1:
                t += "_f"
            t = t[:32].rstrip("_")
            return t if re.match(FACTOR_ID_RE, t) else ""

        if raw and re.match(FACTOR_ID_RE, raw):
            candidate = raw
        else:
            candidate = _norm(name) or _norm(raw) or ""
            if not candidate:
                i = 1
                while True:
                    trial = "ai_factor" if i == 1 else "ai_factor_%d" % i
                    if trial not in others:
                        candidate = trial
                        break
                    i += 1
        base = candidate
        suffix = 2
        while candidate in others:
            tail = "_%d" % suffix
            candidate = (base[: max(2, 32 - len(tail))] + tail)[:32]
            suffix += 1
        note = ""
        if raw and candidate != raw:
            if re.match(FACTOR_ID_RE, raw):
                note = "ID %s 已存在，已自动改为 %s" % (raw, candidate)
            else:
                note = "AI 返回的 ID 非法，已自动改为 %s" % candidate
        elif not raw:
            note = "AI 未提供 ID，已自动生成 %s" % candidate
        return candidate, note

    def _handle_ai_response(self, resp: Any, demo_requested: bool) -> None:
        self._ai_library_saved = False
        self.ai_library_lbl.hide()
        self.ai_library_lbl.setText("")
        if not isinstance(resp, dict):
            self._handle_ai_error("AI 返回的因子格式异常（非对象）。", {"code": "AI_INVALID_RESPONSE"}, demo_requested)
            return
        if resp.get("ok") is False:
            info = {
                "code": resp.get("code") or resp.get("error_code") or resp.get("error") or "",
                "details": resp.get("details") if isinstance(resp.get("details"), dict) else {},
            }
            self._handle_ai_error(resp.get("message") or resp.get("error") or "AI 生成因子失败。", info, demo_requested)
            return
        factor = resp.get("factor")
        if not isinstance(factor, dict):
            self._handle_ai_error("AI 返回的因子格式异常（缺少 factor）。可重试。", {"code": "AI_INVALID_RESPONSE"}, demo_requested)
            return
        formula_text = factor.get("formula")
        if not isinstance(formula_text, str) or not formula_text.strip():
            self._handle_ai_error("AI 返回的因子缺少 formula 表达式，未填入。可重试。", {"code": "AI_INVALID_FACTOR"}, demo_requested)
            return
        kind = factor.get("kind")
        if kind not in (None, "", FORMULA_KIND) or factor.get("indicator") not in (None, ""):
            self._handle_ai_error(
                "AI 返回的不是 formula 因子（kind=%r）；未填入，请重试。" % (kind,),
                {"code": "AI_INVALID_FACTOR"},
                demo_requested,
            )
            return
        formula_text = formula_text.strip()
        model = str(resp.get("model") or factor.get("model") or "")
        is_demo = (
            bool(demo_requested)
            or bool(resp.get("demo"))
            or model.strip().lower() == "local-demo"
            or str(factor.get("source") or "").strip().lower() in ("local-demo", "demo")
        )
        name = str(factor.get("name") or "").strip() or self.ai_name_edit.text().strip() or "AI 生成因子"
        name = name[:80]
        desc = str(factor.get("description") or "").strip()[:500]
        fid, id_note = self._unique_ai_id(str(factor.get("id") or "").strip(), name)
        formula_errors = formula_client_errors(formula_text)
        self._syncing = True
        try:
            idx = self.mode_combo.findData(FORMULA_KIND)
            self.mode_combo.setCurrentIndex(idx if idx >= 0 else 1)
            self.name_edit.setText(name)
            self.id_edit.setText(fid)
            self.enabled_cb.setChecked(True)
            self.formula_edit.setPlainText(formula_text)
            self.factor_desc_edit.setText(desc)
        finally:
            self._syncing = False
        self._apply_mode_visibility()
        self._update_formula_feedback()
        self._ai_source_override = "local-demo" if is_demo else "ai"
        self._ai_last_demo = bool(is_demo)
        c = self._c
        if is_demo:
            title = "本地演示生成（非真实 AI 模型）"
        elif any(tag in model.lower() for tag in ("mock", "demo", "演示", "验收")):
            title = "AI 生成成功 · 演示/模拟数据（非真实模型调用）"
        else:
            title = "AI 生成成功（已填入公式，可修改后确定）"
        if formula_errors:
            title += " · 本地校验未通过"
        self.ai_result_title.setText(title)
        self.ai_result_title.setStyleSheet(f"color: {c['warning'] if (is_demo or formula_errors) else c['accent']};")
        self.ai_result_frame.setProperty("demo", "true" if is_demo else "false")
        _repolish(self.ai_result_frame)
        elapsed = _ai_elapsed_text(resp.get("elapsed_ms"))
        generated = _ai_generated_at_text(resp.get("generated_at"))
        meta = "模型：%s  ·  耗时：%s  ·  生成时间：%s" % (model or "—", elapsed, generated)
        if id_note:
            meta += "  ·  " + id_note
        if is_demo:
            meta += "  ·  本地演示（非真实 AI）"
        library_saved = resp.get("library_saved") is True
        self._ai_library_saved = bool(library_saved)
        if library_saved:
            meta += "  ·  已自动保存到本地因子库"
            self.ai_library_lbl.setText(
                "已自动保存到本地因子库（AI 生成成功后自动入库；确定时会按下方勾选 Upsert 最新修改）"
            )
            self.ai_library_lbl.show()
        else:
            self.ai_library_lbl.hide()
        self.ai_result_meta.setText(meta)
        rationale = str(resp.get("rationale") or factor.get("rationale") or "").strip()
        self.ai_rationale_label.setText("生成思路：" + (rationale or "（AI 未提供生成理由）"))
        warnings = [str(w).strip() for w in (resp.get("warnings") or []) if str(w).strip()]
        if is_demo and not any(("本地演示" in w) or ("非真实" in w) for w in warnings):
            warnings.insert(0, "本地演示生成（非真实 AI 模型）：由本地确定性规则生成，仅用于预览或手工起点。")
        if formula_errors:
            warnings.append("本地 DSL 校验未通过：" + "；".join(formula_errors[:4]))
        if warnings:
            self.ai_warnings_label.setText("\n".join("• " + w for w in warnings))
            self.ai_warnings_label.show()
        else:
            self.ai_warnings_label.setText("")
            self.ai_warnings_label.hide()
        self.ai_formula_preview.setPlainText(formula_text)
        self.ai_result_frame.show()
        if formula_errors:
            self._show_ai_error(
                "AI 返回的公式未通过本地 DSL 校验：\n• "
                + "\n• ".join(formula_errors[:6])
                + "\n已填入下方公式框，请手动修正后再点击「%s」。" % self.ok_btn.text(),
                hide_result=False,
            )
        else:
            self._clear_ai_error()
        self._update_ai_controls()
        if formula_errors:
            self.ai_status_lbl.setText("AI 已填入公式，但未通过本地校验；请手动修正后再确定。")
        elif is_demo:
            self.ai_status_lbl.setText("本地演示生成完成（非真实 AI 模型）；已填入公式，可修改后确定。")
        else:
            self.ai_status_lbl.setText("AI 生成完成；已填入公式 / 名称 / ID / 说明，可修改后点击确定。")
        if self._ai_library_saved and not formula_errors:
            self.ai_status_lbl.setText(self.ai_status_lbl.text() + " 已自动保存到本地因子库。")
        QTimer.singleShot(0, lambda: self.body_scroll.ensureWidgetVisible(self.ai_result_frame, 0, 24))

    def _save_result_to_library(self) -> None:
        """确定时按勾选 Upsert 到本地因子库；任何失败只记录，不阻止加入方案。"""
        self._library_save_attempted = False
        self._library_saved = False
        self._library_save_error = ""
        if not hasattr(self, "save_to_library_cb") or not self.save_to_library_cb.isChecked():
            return
        bridge = self._bridge
        saver = getattr(bridge, "save_factor_library", None) if bridge is not None else None
        if not callable(saver) or self._result_factor is None:
            return
        self._library_save_attempted = True
        try:
            resp = saver({"factor": copy.deepcopy(self._result_factor)}) or {}
            if isinstance(resp, dict) and resp.get("ok") is False:
                self._library_save_error = str(resp.get("message") or resp.get("error") or "保存失败")
            else:
                self._library_saved = True
        except Exception as exc:
            msg, _info = error_text(exc)
            self._library_save_error = _redact_sensitive(msg or str(exc) or "保存到本地因子库失败")

    def library_save_status(self) -> Dict[str, Any]:
        """供父对话框读取：本次确定是否尝试/成功保存到因子库，以及 AI 是否已自动入库。"""
        return {
            "attempted": bool(self._library_save_attempted),
            "saved": bool(self._library_saved),
            "error": self._library_save_error,
            "auto_saved": bool(self._ai_library_saved),
            "checked": bool(self.save_to_library_cb.isChecked()) if hasattr(self, "save_to_library_cb") else False,
        }

    # ------------------------------------------------------------------ 校验 / 提交
    def _show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_banner.show()

    def _clear_error(self, *_args) -> None:
        if self.error_banner.isVisible():
            self.error_label.setText("")
            self.error_banner.hide()

    def _read_params(self) -> Dict[str, Any]:
        params: Dict[str, Any] = {}
        for row in self._param_rows:
            ptype = row["type"]
            widget = row["widget"]
            name = row["name"]
            if ptype == "select":
                value = widget.currentData()
                params[name] = value
            elif ptype == "int":
                params[name] = int(widget.value())
            else:
                decimals = int(row.get("decimals") or 4)
                params[name] = round(float(widget.value()), decimals)
        return params

    def _read_search_space(self) -> Tuple[List[Dict[str, Any]], List[str]]:
        """读取数值参数的寻优空间；返回 (entries, errors)。"""
        entries: List[Dict[str, Any]] = []
        errors: List[str] = []
        for row in self._param_rows:
            checkbox = row.get("search_cb")
            if checkbox is None or not checkbox.isChecked():
                continue
            name = str(row.get("name") or "")
            integer = row.get("type") == "int"
            try:
                entry = build_search_space_entry(
                    name,
                    row["min_edit"].text().strip(),
                    row["max_edit"].text().strip(),
                    row["step_edit"].text().strip(),
                    integer=integer,
                )
            except ValueError as exc:
                errors.append("参数 %s：%s" % (name, exc))
                continue
            entries.append(entry)
        return entries, errors

    def _on_accept(self) -> None:
        if self._ai_running:
            self.ai_status_lbl.setText("AI 正在生成公式，请等待完成后再操作（不自动加入方案）。")
            return
        self._clear_error()
        errors: List[str] = []
        name = self.name_edit.text().strip()
        fid = self.id_edit.text().strip()
        focus: Optional[QWidget] = None
        if not name:
            errors.append("显示名不能为空")
            focus = focus or self.name_edit
        elif len(name) > 80:
            errors.append("显示名不能超过 80 个字符")
            focus = focus or self.name_edit
        if not fid:
            errors.append("输出变量 ID 不能为空")
            focus = focus or self.id_edit
        elif not __import__("re").match(FACTOR_ID_RE, fid):
            errors.append("输出变量 ID 非法：需以小写字母开头，2–32 位，仅含小写字母、数字、下划线")
            focus = focus or self.id_edit
        else:
            others = set(self._existing_ids)
            if self._original_id:
                others.discard(self._original_id)
            if fid in others:
                errors.append("输出变量 ID 已存在：%s。请更换唯一 ID。" % fid)
                focus = focus or self.id_edit

        formula_mode = self._is_formula_mode()
        indicator_id = self._current_indicator()
        meta: Optional[Dict[str, Any]] = None
        params: Dict[str, Any] = {}
        search_space: List[Dict[str, Any]] = []
        formula_text = ""
        if formula_mode:
            formula_text = self.formula_edit.toPlainText().strip()
            ferrs = formula_client_errors(formula_text)
            if ferrs:
                for err in ferrs[:6]:
                    errors.append("公式非法：" + err)
                focus = focus or self.formula_edit
        else:
            meta = self._meta(indicator_id)
            if meta is None:
                errors.append("请选择有效的指标（当前：%s）" % (indicator_id or "未选择"))
                focus = focus or self.indicator_combo
            params = self._read_params() if meta is not None else {}
            search_space, search_errors = self._read_search_space()
            errors.extend(search_errors)
            if indicator_id == "macd_hist":
                try:
                    if float(params.get("fast", 0)) >= float(params.get("slow", 0)):
                        errors.append("MACD 参数非法：快线周期 fast 必须小于慢线周期 slow")
                except (TypeError, ValueError):
                    pass

        if errors:
            self._show_error("无法保存因子：\n• " + "\n• ".join(errors))
            if focus is not None:
                focus.setFocus()
            return

        factor: Dict[str, Any] = {}
        if self._original is not None:
            factor.update(copy.deepcopy(self._original))
        factor["id"] = fid
        factor["name"] = name
        ordered: Dict[str, Any] = {}
        if formula_mode:
            # formula 因子：不得含 indicator / params；source 保留 AI / 本地演示 / 用户来源
            factor.pop("indicator", None)
            factor.pop("params", None)
            factor.pop("search_space", None)
            factor["kind"] = FORMULA_KIND
            factor["formula"] = formula_text
            desc = self.factor_desc_edit.text().strip()[:500]
            if desc:
                factor["description"] = desc
            else:
                factor.pop("description", None)
            source = self._ai_source_override
            if not source and self._original_is_formula:
                source = str(self._original.get("source") or "").strip()
            if not source:
                source = "user"
            factor["source"] = source
            factor["enabled"] = bool(self.enabled_cb.isChecked())
            for key in ("id", "name", "kind", "formula", "description", "enabled", "source"):
                if key in factor:
                    ordered[key] = factor[key]
            for key, value in factor.items():
                if key not in ordered:
                    ordered[key] = value
        else:
            if self._original_is_formula:
                factor.pop("formula", None)
                factor.pop("description", None)
                factor.pop("source", None)
            if meta is not None:
                factor["kind"] = str(meta.get("kind") or "builtin")
                factor["indicator"] = indicator_id
            factor["params"] = params
            if search_space:
                factor["search_space"] = search_space
            else:
                factor.pop("search_space", None)
            factor["enabled"] = bool(self.enabled_cb.isChecked())
            for key in ("id", "name", "kind", "indicator", "params", "enabled"):
                if key in factor:
                    ordered[key] = factor[key]
            for key, value in factor.items():
                if key not in ordered:
                    ordered[key] = value
        self._result_factor = ordered
        self._save_result_to_library()
        self.accept()

    def reject(self) -> None:  # noqa: D401 - QDialog override
        if self._ai_running:
            self.ai_status_lbl.setText("AI 正在生成公式，请等待完成后再关闭（不会自动加入方案）。")
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._ai_running:
            event.ignore()
            self.ai_status_lbl.setText("AI 正在生成公式，请等待完成后再关闭（不会自动加入方案）。")
            return
        event.accept()

    # ------------------------------------------------------------------ 对外
    def factor(self) -> Optional[Dict[str, Any]]:
        return self._result_factor

    def renamed_from(self) -> Optional[str]:
        """编辑时若修改了 ID，返回旧 ID；否则 None。"""
        if not self._is_edit or not self._result_factor:
            return None
        new_id = str(self._result_factor.get("id") or "")
        if new_id != self._original_id:
            return self._original_id
        return None
