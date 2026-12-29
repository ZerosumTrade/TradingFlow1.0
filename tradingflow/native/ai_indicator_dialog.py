"""AI 自定义指标对话框（shell v4）。

* 已添加列表：启用 / 停用 / 删除（立即写 ui.chart.custom_indicators → 持久化 → chart.apply_ui_config）；
* 自然语言描述 → AI 生成（异步，不阻塞 UI）→ 校验 / 预览 → 添加到图表；
* 未配置 AI Key 时给出「设置 → 智能体 API」指引，并提供 **本地示例（非 AI 生成）** 快捷添加与
  **本地演示生成（非 AI）**（payload.demo=True），方便无 Key 体验；
* 自定义指标仅用于显示 / 研究参考，不参与策略。表达式仅展示，不在 UI 解析（由后端 custom_formula 计算）。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .bridge import run_async
from .dialogs import _dialog_style, _footer_row, _header, _notice
from .widgets import (
    clear_layout,
    hline,
    make_badge,
    make_button,
    make_label,
    palette,
    repolish,
    set_badge,
    shorten,
    to_float,
)

try:  # 真实校验/归一化（trading-api 已落盘；失败时退化为 UI 基础校验）
    from ..indicators.custom_formula import (  # type: ignore
        normalize_custom_indicator as _backend_normalize,
        validate_custom_indicator as _backend_validate,
    )
except Exception:  # pragma: no cover - 兼容未安装/导入失败
    _backend_normalize = None  # type: ignore[assignment]
    _backend_validate = None  # type: ignore[assignment]


# 兼容回导：保留历史 ai_indicator_dialog 模块级名字（含私有 helper），实现位于独立模块。
from .ai_indicator_helpers import (
    KIND_LABELS,
    _DRAWING_KIND_LABELS,
    _safe_id_text,
    basic_validate_spec,
    community_to_custom_spec,
    editor_drawing_summary,
    local_pine_validate,
    sanitize_error,
    spec_engine,
    unique_indicator_id,
)

LOCAL_EXAMPLES: List[Dict[str, Any]] = [
    {
        "key": "ema9",
        "label": "EMA9 示例（主图）",
        "name": "EMA9 示例",
        "description": "本地示例（非 AI 生成）：主图叠加 EMA(9)。",
        "kind": "overlay",
        "formulas": [{"name": "EMA9", "expr": "ema(close,9)"}],
    },
    {
        "key": "dev20",
        "label": "偏离度% 示例（副图）",
        "name": "偏离度%",
        "description": "本地示例（非 AI 生成）：(收盘价 − MA20) / MA20 × 100，副图显示。",
        "kind": "oscillator",
        "formulas": [{"name": "DEV20", "expr": "(close-ma(close,20))/ma(close,20)*100"}],
    },
    {
        "key": "rsi14",
        "label": "RSI14 示例（副图）",
        "name": "RSI14 示例",
        "description": "本地示例（非 AI 生成）：RSI(14)，副图显示。",
        "kind": "oscillator",
        "formulas": [{"name": "RSI14", "expr": "rsi(close,14)"}],
    },
]

DESC_EXAMPLES: List[str] = [
    "用一条线显示 EMA(9) 与 EMA(21) 的差值占收盘价的百分比，副图显示",
    "在主图叠加 60 日均线和 20 日均线",
    "RSI(14) 的 5 日平滑线，副图显示",
]

# ---- v5.0：Pine Script v6 模板 / JSON 示例 / 社区分类（社区真实数据由 bridge.community_indicators 提供）
COMMUNITY_CATEGORIES: List[str] = ["全部", "趋势", "动量", "波动", "量价", "通道", "复合"]

PINE_TEMPLATES: List[Dict[str, Any]] = [
    {
        "key": "supertrend",
        "label": "SuperTrend ATR（主图）",
        "name": "SuperTrend ATR",
        "kind": "overlay",
        "description": "SuperTrend ATR：ATR(10) × 3.0 跟踪止损线，多头绿 / 空头红；主图叠加。",
        "code": (
            "//@version=6\n"
            "indicator(\"SuperTrend ATR\", overlay=true)\n"
            "atrLen = input.int(10, \"ATR 周期\", minval=1, maxval=100)\n"
            "mult = input.float(3.0, \"ATR 倍数\", minval=0.1, maxval=10.0, step=0.1)\n"
            "mid = (high + low) / 2\n"
            "atr = ta.atr(atrLen)\n"
            "var float upperBand = na\n"
            "var float lowerBand = na\n"
            "var int trend = -1\n"
            "basicUpper = mid + mult * atr\n"
            "basicLower = mid - mult * atr\n"
            "upperBand := basicUpper < upperBand[1] or close[1] > upperBand[1] ? basicUpper : upperBand[1]\n"
            "lowerBand := basicLower > lowerBand[1] or close[1] < lowerBand[1] ? basicLower : lowerBand[1]\n"
            "if not na(atr) and na(upperBand[1])\n"
            "    upperBand := basicUpper\n"
            "    lowerBand := basicLower\n"
            "trend := close > upperBand ? 1 : close < lowerBand ? -1 : trend\n"
            "supertrend = trend == 1 ? lowerBand : upperBand\n"
            "plot(supertrend, title=\"SuperTrend\", color=color.green, linewidth=2)\n"
        ),
    },
    {
        "key": "ema_cross",
        "label": "EMA 金叉（主图）",
        "name": "EMA 金叉",
        "kind": "overlay",
        "description": "EMA9 / EMA21 双线，金叉与死叉观察。",
        "code": (
            "//@version=6\n"
            "indicator(\"EMA Cross\", overlay=true)\n"
            "fast = ta.ema(close, 9)\n"
            "slow = ta.ema(close, 21)\n"
            "plot(fast, title=\"EMA9\", color=color.blue)\n"
            "plot(slow, title=\"EMA21\", color=color.orange)\n"
        ),
    },
    {
        "key": "rsi14",
        "label": "RSI(14)（副图）",
        "name": "RSI 14",
        "kind": "oscillator",
        "description": "RSI(14) 相对强弱指标，副图显示。",
        "code": (
            "//@version=6\n"
            "indicator(\"RSI 14\", overlay=false)\n"
            "plot(ta.rsi(close, 14), title=\"RSI14\", color=color.blue)\n"
        ),
    },
]

JSON_TEMPLATE: Dict[str, Any] = {
    "name": "EMA 双线差（JSON）",
    "kind": "oscillator",
    "description": "JSON 公式示例：EMA9 − EMA21 差值，副图显示。",
    "formulas": [
        {"name": "EMA9", "expr": "ema(close,9)"},
        {"name": "EMA21", "expr": "ema(close,21)"},
        {"name": "DIFF", "expr": "ema(close,9)-ema(close,21)"},
    ],
}

LOCAL_EXAMPLES.append(
    {
        "key": "supertrend_pine",
        "label": "SuperTrend（Pine 示例）",
        "name": "SuperTrend ATR 示例",
        "description": "本地示例（非 AI 生成）：Pine Script v6 SuperTrend ATR，主图叠加。",
        "kind": "overlay",
        "engine": "pine",
        "pine_code": PINE_TEMPLATES[0]["code"],
    }
)

_ERROR_GUIDES: Dict[str, str] = {
    "AI_TIMEOUT": "AI 生成超时，请稍后重试（或简化描述后再试）。",
    "AI_REQUEST_FAILED": "AI 请求失败，请检查网络或 设置 → 智能体 API 后重试。",
    "AI_INVALID_RESPONSE": "AI 返回格式异常，请调整描述后重试。",
    "AI_INVALID_INDICATOR": "AI 生成的指标未通过校验，请尝试更明确的描述（如“主图叠加 MA5 和 MA20”）。",
}


class AICustomIndicatorDialog(QDialog):
    """AI 自定义指标：自然语言生成 + 本地示例/演示 + 列表管理 + 持久化。"""

    changed = Signal(dict)  # 每次 custom_indicators 变更后发出（完整新 ui）
    applied = Signal(dict)  # 同 changed（便于父对话框/主窗直接连接）

    def __init__(
        self,
        bridge: Any,
        ui: Optional[Dict[str, Any]] = None,
        chart: Any = None,
        parent: Optional[QWidget] = None,
        start_tab: str = "ai",
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._bridge = bridge
        self._ui: Dict[str, Any] = dict(ui or {})
        self._chart = chart
        self._closing = False
        self._busy = False
        self._gen_token = 0
        self._preview_spec: Optional[Dict[str, Any]] = None
        self._preview_raw: Dict[str, Any] = {}
        self._preview_demo = False
        self._preview_warnings: List[str] = []
        self._added_preview_id: Optional[str] = None
        self._last_gen_mode = "ai"
        self._last_gen_desc = ""
        self._last_gen_name = ""
        self.last_payload: Optional[Dict[str, Any]] = None
        self._items: Dict[str, Dict[str, Any]] = {}
        self._start_tab = start_tab if start_tab in ("ai", "community", "editor") else "ai"
        self._community_items: List[Dict[str, Any]] = []
        self._community_filtered: List[Dict[str, Any]] = []
        self._community_loaded = False
        self._community_loading = False
        self._community_sel: Optional[Dict[str, Any]] = None
        self._editor_spec: Optional[Dict[str, Any]] = None
        self._editor_valid = False
        self._editor_mode = "pine"
        self._editor_batch: List[Dict[str, Any]] = []
        self.enabled_checks: Dict[str, QCheckBox] = {}
        self.delete_buttons: Dict[str, QPushButton] = {}
        self.example_buttons: List[QPushButton] = []
        self.desc_example_buttons: List[QPushButton] = []
        self._ai_configured: Optional[bool] = self._read_ai_configured()
        self._ai_model: str = self._read_ai_model()
        self._build_ui()
        try:
            self.tabs.currentChanged.connect(self._on_center_tab_changed)
        except Exception:
            pass
        self.select_tab(self._start_tab)
        self._refresh_ai_hint()
        self._refresh_list()
        self._set_busy(False)

    # ------------------------------------------------------------------ 基础
    def _ai_cfg(self) -> Dict[str, Any]:
        cfg = self._ui.get("chart")
        return cfg if isinstance(cfg, dict) else {}

    def _read_ai_configured(self) -> Optional[bool]:
        try:
            st = self._bridge.ai_settings()
            if isinstance(st, dict) and ("has_api_key" in st or "configured" in st):
                return bool(st.get("has_api_key") or st.get("configured"))
        except Exception:
            pass
        return None

    def _read_ai_model(self) -> str:
        try:
            st = self._bridge.ai_settings()
            if isinstance(st, dict):
                return str(st.get("model") or "")
        except Exception:
            pass
        return ""

    def _current_specs(self) -> List[Dict[str, Any]]:
        arr = self._ai_cfg().get("custom_indicators")
        if not isinstance(arr, list):
            return []
        return [copy.deepcopy(s) for s in arr if isinstance(s, dict)]

    def current_ui(self) -> Dict[str, Any]:
        return copy.deepcopy(self._ui)

    # ------------------------------------------------------------------ 构建 UI
    def _card(self) -> QFrame:
        p = palette(self._ui)
        card = QFrame()
        card.setObjectName("aiCard")
        card.setStyleSheet(
            "QFrame#aiCard { background: %s; border: 1px solid %s; border-radius: 5px; }"
            % (p.get("panel", "#FFFFFF"), p.get("border_light", "#E1E6EC"))
        )
        return card

    def _section(self, title: str, desc: str = "") -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 0, 2, 0)
        v.setSpacing(2)
        v.addWidget(make_label(title, "secondary", size=12, bold=True, ui=self._ui))
        if desc:
            dl = make_label(desc, "muted", size=10, wrap=True, ui=self._ui)
            dl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            v.addWidget(dl)
        return w

    def _build_ui(self) -> None:
        self.setWindowTitle("自定义指标")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(780, 600)
        self.resize(1000, 780)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 10)
        root.setSpacing(7)
        root.addWidget(
            _header(
                "自定义指标",
                "Pine Script v6 / JSON 公式 / 社区指标库 / AI 生成；仅用于显示 / 研究参考，不参与策略。",
                "info",
                self._ui,
            )
        )
        scroll = QScrollArea()
        scroll.setObjectName("aiIndScroll")
        self._scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea#aiIndScroll { border: none; background: transparent; }")
        page = QWidget()
        page.setObjectName("aiIndPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 10, 8)
        lay.setSpacing(12)

        # ---- 已添加列表
        self.count_label = make_label("已添加 0 个自定义指标（0 个启用）", "muted", size=10, ui=self._ui)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(make_label("已添加的自定义指标", "secondary", size=12, bold=True, ui=self._ui))
        title_row.addWidget(self.count_label)
        title_row.addStretch(1)
        lay.addLayout(title_row)
        card_list = self._card()
        cl = QVBoxLayout(card_list)
        cl.setContentsMargins(12, 9, 12, 9)
        cl.setSpacing(6)
        self.empty_list_label = make_label(
            "尚未添加自定义指标。可在下方描述指标由 AI 生成，或使用本地示例 / 本地演示生成（非 AI）。",
            "muted",
            size=10,
            wrap=True,
            ui=self._ui,
        )
        cl.addWidget(self.empty_list_label)
        self.list_layout = QVBoxLayout()
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(6)
        cl.addLayout(self.list_layout)
        lay.addWidget(card_list)

        # ---- 生成表单
        lay.addWidget(self._section("描述并生成", "示例描述可直接点击填入；名称可选（留空由 AI 命名）"))
        card_form = self._card()
        cf = QVBoxLayout(card_form)
        cf.setContentsMargins(14, 10, 14, 11)
        cf.setSpacing(7)
        self.ai_hint_label = make_label("AI 配置状态检查中…", "muted", size=10, wrap=True, ui=self._ui)
        self.ai_hint_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cf.addWidget(self.ai_hint_label)
        self.description_edit = QPlainTextEdit()
        self.description_edit.setObjectName("aiIndicatorDescription")
        self.description_edit.setPlaceholderText(
            "例如：用一条线显示 EMA(9) 与 EMA(21) 的差值占收盘价的百分比，副图显示\n"
            "或：在主图叠加 60 日均线和 20 日均线\n或：RSI(14) 的 5 日平滑线，副图显示"
        )
        self.description_edit.setFixedHeight(86)
        self.description_edit.setToolTip("用自然语言描述你想要的指标（基于 K 线 OHLCV；仅显示/研究参考，不参与策略）")
        cf.addWidget(self.description_edit)
        ex_row = QHBoxLayout()
        ex_row.setSpacing(5)
        ex_row.addWidget(make_label("填入示例：", "muted", size=9, ui=self._ui))
        for i, d in enumerate(DESC_EXAMPLES):
            b = make_button(
                "示例 %d" % (i + 1),
                variant="link",
                tooltip=d,
                min_height=20,
            )
            b.setObjectName("aiDescExampleBtn%d" % i)
            b.setFont(_theme.font(9, False, False, self._ui))
            b.clicked.connect(lambda _=False, idx=i: self._on_desc_example(idx))
            ex_row.addWidget(b)
            self.desc_example_buttons.append(b)
        ex_row.addStretch(1)
        cf.addLayout(ex_row)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_row.addWidget(make_label("名称（可选）", "muted", size=10, ui=self._ui))
        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("aiIndicatorNameEdit")
        self.name_edit.setPlaceholderText("可选：自定义指标名称（留空由 AI 命名；最多 24 字）")
        self.name_edit.setMaxLength(24)
        self.name_edit.setFixedWidth(320)
        name_row.addWidget(self.name_edit)
        name_row.addStretch(1)
        cf.addLayout(name_row)
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(8)
        fmt_row.addWidget(make_label("输出格式", "muted", size=10, ui=self._ui))
        self.format_combo = QComboBox()
        self.format_combo.setObjectName("aiFormatCombo")
        self.format_combo.addItem("自动（推荐）", "auto")
        self.format_combo.addItem("Pine Script v6", "pine")
        self.format_combo.addItem("JSON 公式", "json")
        self.format_combo.setFixedWidth(190)
        self.format_combo.setToolTip("AI 生成输出格式：自动由 AI 选择 / Pine Script v6 / JSON 公式；结果仍会经后端校验")
        fmt_row.addWidget(self.format_combo)
        fmt_row.addWidget(make_label("自动：由 AI 按描述选择 Pine 或 JSON；生成后先校验再预览", "muted", size=9, ui=self._ui))
        fmt_row.addStretch(1)
        cf.addLayout(fmt_row)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.generate_btn = make_button(
            "AI 生成",
            variant="primary",
            tooltip="调用已配置的 AI（设置 → 智能体 API）在后台生成自定义指标；不会阻塞界面",
            min_height=32,
        )
        self.generate_btn.setObjectName("aiIndicatorGenerateBtn")
        self.generate_btn.clicked.connect(lambda: self._on_generate(demo=False))
        row_hint = QHBoxLayout()
        row_hint.setSpacing(6)
        row_hint.addWidget(self.generate_btn)
        self.demo_btn = make_button(
            "本地演示生成（非 AI）",
            tooltip="无需 AI API Key：本地规则生成演示指标（非真实 AI 模型），仅用于体验；可添加到图表",
            min_height=30,
        )
        self.demo_btn.setObjectName("aiIndicatorDemoBtn")
        self.demo_btn.clicked.connect(lambda: self._on_generate(demo=True))
        row_hint.addWidget(self.demo_btn)
        btn_row.addLayout(row_hint)
        btn_row.addStretch(1)
        cf.addLayout(btn_row)
        form_hint = make_label(
                "AI 生成需在 设置 → 智能体 API 配置 AI API Key；未配置时仍可用「本地演示生成（非 AI）」或下方本地示例。"
                "示例 / 本地演示均非 AI 生成，仅用于验证图表与持久化。",
                "muted",
                size=9,
                wrap=True,
                ui=self._ui,
            )
        form_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        cf.addWidget(form_hint)
        lay.addWidget(card_form)

        # ---- 预览（生成成功后显示）
        self.preview_frame = QFrame()
        self.preview_frame.setObjectName("aiPreviewFrame")
        pv = palette(self._ui)
        self.preview_frame.setStyleSheet(
            "QFrame#aiPreviewFrame { background: %s; border: 1px solid %s; border-radius: 5px; }"
            % (pvs_get(pv, "panel_alt"), _soft_hex(pv.get("accent", "#1F6FD6"), 140))
        )
        pl = QVBoxLayout(self.preview_frame)
        pl.setContentsMargins(14, 10, 14, 11)
        pl.setSpacing(6)
        ph = QHBoxLayout()
        ph.setSpacing(6)
        ph.addWidget(make_label("生成预览", "secondary", size=12, bold=True, ui=self._ui))
        self.preview_badge = make_badge("预览", "badge")
        ph.addWidget(self.preview_badge)
        ph.addStretch(1)
        pl.addLayout(ph)
        self.preview_meta_label = make_label("", "muted", size=9, mono=True, wrap=True, ui=self._ui)
        self.preview_meta_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pl.addWidget(self.preview_meta_label)
        self.preview_name = make_label("—", "secondary", size=13, bold=True, ui=self._ui)
        pl.addWidget(self.preview_name)
        kr = QHBoxLayout()
        kr.setSpacing(6)
        self.preview_kind = make_badge("主图叠加", "badge-blue")
        kr.addWidget(self.preview_kind)
        self.preview_engine_badge = make_badge("JSON 公式", "badge")
        kr.addWidget(self.preview_engine_badge)
        self.preview_source_label = make_label("", "muted", size=9, ui=self._ui)
        kr.addWidget(self.preview_source_label)
        kr.addStretch(1)
        pl.addLayout(kr)
        self.preview_desc = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        self.preview_desc.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        pl.addWidget(self.preview_desc)
        self.preview_formulas_host = QWidget()
        self.preview_formulas_layout = QVBoxLayout(self.preview_formulas_host)
        self.preview_formulas_layout.setContentsMargins(0, 2, 0, 2)
        self.preview_formulas_layout.setSpacing(3)
        pl.addWidget(self.preview_formulas_host)
        self.preview_formulas_text = ""
        self.preview_warnings_label = make_label("", "warning", size=9, wrap=True, ui=self._ui)
        self.preview_warnings_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.preview_warnings_label.setStyleSheet(
            "color: #945C00; background: #FFF7E6; border: 1px solid #F1D39A; border-radius: 3px; padding: 4px 7px;"
        )
        self.preview_warnings_label.setVisible(False)
        pl.addWidget(self.preview_warnings_label)
        pr = QHBoxLayout()
        pr.setSpacing(8)
        self.add_btn = make_button("添加到图表", variant="primary", tooltip="把预览的指标加入图表并保存到 ui.chart.custom_indicators", min_height=30)
        self.add_btn.setObjectName("aiIndicatorAddBtn")
        self.add_btn.clicked.connect(self._on_add_preview)
        self.add_btn.setEnabled(False)
        pr.addWidget(self.add_btn)
        self.regen_btn = make_button("重新生成", tooltip="按当前描述重新生成（AI 未配置时将再次提示；本地演示则重复本地演示）", min_height=28)
        self.regen_btn.setObjectName("aiIndicatorRegenBtn")
        self.regen_btn.clicked.connect(self._on_regenerate)
        pr.addWidget(self.regen_btn)
        self.cancel_preview_btn = make_button("取消", tooltip="取消当前预览（不添加指标；对话框保持打开）", min_height=28)
        self.cancel_preview_btn.setObjectName("aiIndicatorCancelPreviewBtn")
        self.cancel_preview_btn.clicked.connect(self._on_cancel_preview)
        pr.addWidget(self.cancel_preview_btn)
        pr.addStretch(1)
        pl.addLayout(pr)
        self.preview_frame.setVisible(False)
        lay.addWidget(self.preview_frame)

        # ---- 本地示例
        lay.addWidget(self._section("本地示例（非 AI 生成）", "无需 AI Key：点击直接加入自定义指标列表，可用于验证图表与持久化"))
        card_ex = self._card()
        ce = QVBoxLayout(card_ex)
        ce.setContentsMargins(14, 10, 14, 11)
        ce.setSpacing(6)
        exb = QHBoxLayout()
        exb.setSpacing(6)
        for i, ex in enumerate(LOCAL_EXAMPLES):
            if ex.get("engine") == "pine":
                _tip = "本地示例（非 AI 生成）：Pine Script v6 · %s（%s）" % (ex.get("name"), KIND_LABELS.get(ex.get("kind"), ""))
            else:
                _tip = "本地示例（非 AI 生成）：%s = %s（%s）" % (ex["formulas"][0]["name"], ex["formulas"][0]["expr"], KIND_LABELS[ex["kind"]])
            b = make_button(
                "＋ " + ex["label"],
                variant="tool",
                tooltip=_tip,
                min_height=28,
            )
            b.setObjectName("aiExampleBtn%d" % i)
            b.setFont(_theme.font(10, False, False, self._ui))
            b.clicked.connect(lambda _=False, idx=i: self._on_add_example(idx))
            exb.addWidget(b)
            self.example_buttons.append(b)
        exb.addStretch(1)
        ce.addLayout(exb)
        ce.addWidget(
            make_label(
                "以上为本地示例（非 AI 生成），使用固定公式；添加后可在上方列表启用/停用/删除，关闭对话框后仍生效。",
                "muted",
                size=9,
                wrap=True,
                ui=self._ui,
            )
        )
        lay.addWidget(card_ex)

        lay.addWidget(
            _notice(
                "自定义指标基于 K 线 OHLCV 本地计算（OKX 公共 API 只提供 OHLCV）；AI 仅根据自然语言生成表达式，不接触账户 / 密钥 / 交易。"
                "指标仅用于显示 / 研究参考，不参与策略、回测或下单。",
                "info",
                title="说明",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        scroll.setWidget(page)
        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("indicatorCenterTabs")
        self.tabs.setDocumentMode(True)
        ai_page = QWidget()
        ai_lay = QVBoxLayout(ai_page)
        ai_lay.setContentsMargins(0, 4, 0, 0)
        ai_lay.setSpacing(6)
        ai_lay.addWidget(scroll, 1)
        self.tabs.addTab(ai_page, "AI 生成 / 已添加")
        self._build_community_tab(self.tabs)
        self._build_editor_tab(self.tabs)
        root.addWidget(self.tabs, 1)

        self.error_label = QLabel("")
        self.error_label.setObjectName("aiIndicatorError")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_label.setStyleSheet(
            "QLabel#aiIndicatorError { color: #B91C1C; background: #FDECEC; border: 1px solid #F3B4B4;"
            " border-radius: 3px; padding: 6px 8px; font-size: 10px; }"
        )
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)
        self.status_label = make_label("", "up", size=10, wrap=True, selectable=True, ui=self._ui)
        self.status_label.setObjectName("aiIndicatorStatus")
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)

        bottom = _footer_row()
        bottom.addStretch(1)
        self.close_btn = make_button("关闭", tooltip="关闭 AI 自定义指标对话框（已执行的操作立即生效）")
        self.close_btn.setObjectName("aiIndicatorCloseBtn")
        self.close_btn.clicked.connect(self.reject)
        bottom.addWidget(self.close_btn)
        root.addLayout(bottom)

    # ------------------------------------------------------------------ 提示 / 状态
    def _refresh_ai_hint(self) -> None:
        if not hasattr(self, "ai_hint_label"):
            return
        if self._ai_configured is True:
            model = (" · 模型 %s" % self._ai_model) if self._ai_model else ""
            self.ai_hint_label.setText("AI API：已配置%s。生成在后台进行，不会阻塞界面。" % model)
            self.ai_hint_label.setProperty("role", "muted")
        elif self._ai_configured is False:
            self.ai_hint_label.setText(
                "AI API：未配置 —— 请到 设置 → 智能体 API 配置 AI API Key；"
                "也可点击「本地演示生成（非 AI）」或下方本地示例先体验。"
            )
            self.ai_hint_label.setProperty("role", "warn")
        else:
            self.ai_hint_label.setText(
                "AI API：配置状态未知；若生成提示未配置，请到 设置 → 智能体 API 配置 AI API Key。"
            )
            self.ai_hint_label.setProperty("role", "muted")
        try:
            repolish(self.ai_hint_label)
        except Exception:
            pass

    def _set_error(self, message: str) -> None:
        self.error_label.setText(str(message or ""))
        self.error_label.setVisible(bool(message))
        if message:
            self.status_label.setVisible(False)

    def _set_status(self, message: str, role: str = "up") -> None:
        self.status_label.setText(str(message or ""))
        try:
            self.status_label.setProperty("role", role)
            repolish(self.status_label)
        except Exception:
            pass
        self.status_label.setVisible(bool(message))
        if message:
            self.error_label.setVisible(False)
            self.error_label.setText("")

    def _show_not_configured(self) -> None:
        self._ai_configured = False
        self._refresh_ai_hint()
        self._set_error(
            "未配置 AI API Key：请到 设置 → 智能体 API 配置 AI API Key。"
            "也可点击「本地演示生成（非 AI）」或直接添加下方本地示例体验（均非 AI 生成）。"
        )
        try:
            self.demo_btn.setFocus()
        except Exception:
            pass

    # ------------------------------------------------------------------ 已添加列表
    def _source_label(self, spec: Dict[str, Any]) -> Tuple[str, str]:
        src = str(spec.get("source") or "").lower()
        desc = str(spec.get("description") or "")
        if src == "community":
            return "社区", "badge-green"
        if src == "ai":
            return "AI 生成", "badge-blue"
        if "本地示例" in desc or "示例" in str(spec.get("name") or ""):
            return "本地示例（非 AI 生成）", "badge-warn"
        return "用户自定义", "badge"

    def _refresh_list(self) -> None:
        if not hasattr(self, "list_layout"):
            return
        specs = self._current_specs()
        enabled_n = sum(1 for s in specs if bool(s.get("enabled", True)))
        self.count_label.setText("已添加 %d（%d 启用）" % (len(specs), enabled_n))
        self._items = {}
        self.enabled_checks = {}
        self.delete_buttons = {}
        clear_layout(self.list_layout)
        self.empty_list_label.setVisible(not specs)
        if not specs:
            self.list_layout.addStretch(1)
            return
        p = palette(self._ui)
        for spec in specs:
            sid = str(spec.get("id") or "")
            row = QFrame()
            row.setObjectName("aiIndRow")
            row.setStyleSheet(
                "QFrame#aiIndRow { background: %s; border: 1px solid %s; border-radius: 4px; }"
                % (p.get("panel_alt", "#F7F9FB"), p.get("border_light", "#E1E6EC"))
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(9, 6, 7, 6)
            rl.setSpacing(7)
            body = QVBoxLayout()
            body.setSpacing(1)
            top = QHBoxLayout()
            top.setSpacing(5)
            name = str(spec.get("name") or sid or "—")
            nl = make_label(shorten(name, 20), "secondary", size=11, bold=True, ui=self._ui)
            nl.setToolTip(name)
            top.addWidget(nl)
            kind = str(spec.get("kind") or "").lower()
            top.addWidget(make_badge(KIND_LABELS.get(kind, kind or "—"), "badge-blue" if kind == "overlay" else "badge-green"))
            src_txt, src_role = self._source_label(spec)
            top.addWidget(make_badge(src_txt, src_role))
            eng_l = spec_engine(spec)
            if eng_l == "pine" or spec.get("engine"):
                top.addWidget(make_badge("Pine Script v6" if eng_l == "pine" else "JSON 公式", "badge-blue" if eng_l == "pine" else "badge"))
            top.addStretch(1)
            body.addLayout(top)
            formulas = spec.get("formulas") if isinstance(spec.get("formulas"), list) else []
            if eng_l == "pine":
                _code = str(spec.get("pine_code") or "")
                ftxt = "Pine Script v6 · %d 行 · %s" % (len(_code.splitlines()), shorten(_code.splitlines()[0] if _code.splitlines() else "", 70))
            else:
                ftxt = "　·　".join(
                    "%s = %s" % (str(f.get("name") or "?"), str(f.get("expr") or "")) for f in formulas if isinstance(f, dict)
                )
            fl = make_label(shorten(ftxt, 110) or "（无公式）", "muted", size=9, mono=True, ui=self._ui)
            fl.setToolTip(ftxt)
            fl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            body.addWidget(fl)
            desc = str(spec.get("description") or "").strip()
            if desc:
                dl = make_label(shorten(desc, 90), "muted", size=9, ui=self._ui)
                dl.setToolTip(desc)
                dl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                body.addWidget(dl)
            rl.addLayout(body, 1)
            cb = QCheckBox("启用")
            cb.setObjectName("aiIndicatorEnabledCb")
            cb.setChecked(bool(spec.get("enabled", True)))
            cb.setToolTip("启用 / 停用该自定义指标（立即保存并重绘图表）")
            cb.toggled.connect(lambda checked, s=sid: self._on_toggle(s, checked))
            rl.addWidget(cb)
            db = make_button("×", variant="tool", tooltip="删除此自定义指标（立即保存并重绘图表）")
            db.setObjectName("aiIndicatorDeleteBtn")
            db.setFixedSize(24, 24)
            db.setFont(_theme.font(12, True, False, self._ui))
            db.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            db.clicked.connect(lambda _=False, s=sid: self._on_delete(s))
            rl.addWidget(db)
            self.list_layout.addWidget(row)
            self._items[sid] = {"spec": copy.deepcopy(spec), "row": row, "enabled_cb": cb, "delete_btn": db}
            self.enabled_checks[sid] = cb
            self.delete_buttons[sid] = db
        self.list_layout.addStretch(1)

    # ------------------------------------------------------------------ 持久化
    def _persist_list(self, new_specs: List[Dict[str, Any]], success_msg: str = "") -> bool:
        specs = [copy.deepcopy(s) for s in (new_specs or []) if isinstance(s, dict)]
        try:
            raw = self._bridge.update_ui({"chart": {"custom_indicators": copy.deepcopy(specs)}})
        except Exception as exc:
            self._refresh_list()  # 回滚视觉（checkbox 等）到实际 ui
            self._set_error("保存失败：%s（自定义指标未更改）" % sanitize_error(str(exc) or "写入失败"))
            return False
        merged: Dict[str, Any]
        if isinstance(raw, dict) and raw:
            merged = dict(self._ui)
            merged.update(raw)
            ch = dict(merged.get("chart") or {})
            ch["custom_indicators"] = copy.deepcopy(specs)
            merged["chart"] = ch
        else:
            merged = dict(self._ui)
            ch = dict(merged.get("chart") or {})
            ch["custom_indicators"] = copy.deepcopy(specs)
            merged["chart"] = ch
        self._ui = merged
        try:
            if self._chart is not None:
                self._chart.apply_ui_config(self._ui)
        except Exception as exc:
            self._set_error("已保存，但应用到图表失败：%s" % sanitize_error(str(exc) or "重绘失败"))
            self._refresh_list()
            try:
                self.changed.emit(copy.deepcopy(self._ui))
                self.applied.emit(copy.deepcopy(self._ui))
            except Exception:
                pass
            return False
        self._refresh_list()
        if success_msg:
            self._set_status(success_msg, "up")
        try:
            self.changed.emit(copy.deepcopy(self._ui))
            self.applied.emit(copy.deepcopy(self._ui))
        except Exception:
            pass
        return True

    # ------------------------------------------------------------------ 列表操作
    def _on_toggle(self, sid: str, checked: bool) -> None:
        specs = self._current_specs()
        target = None
        for s in specs:
            if str(s.get("id") or "") == sid:
                s["enabled"] = bool(checked)
                target = s
                break
        if target is None:
            self._refresh_list()
            return
        name = str(target.get("name") or sid)
        ok = self._persist_list(specs, "已%s自定义指标：%s" % ("启用" if checked else "停用", name))
        if not ok:
            self._refresh_list()

    def _on_delete(self, sid: str) -> None:
        specs = self._current_specs()
        victim = next((s for s in specs if str(s.get("id") or "") == sid), None)
        remaining = [s for s in specs if str(s.get("id") or "") != sid]
        name = str((victim or {}).get("name") or sid)
        ok = self._persist_list(remaining, "已删除自定义指标：%s" % name)
        if not ok:
            self._refresh_list()

    def _on_add_example(self, idx: int) -> None:
        if self._busy:
            return
        if idx < 0 or idx >= len(LOCAL_EXAMPLES):
            return
        ex = LOCAL_EXAMPLES[idx]
        raw_spec = {
            "name": str(ex["name"]),
            "description": str(ex["description"]),
            "kind": str(ex["kind"]),
            "enabled": True,
            "source": "user",
        }
        if ex.get("engine") == "pine":
            raw_spec["engine"] = "pine"
            raw_spec["pine_code"] = str(ex.get("pine_code") or "")
        else:
            raw_spec["formulas"] = copy.deepcopy(ex["formulas"])
        norm, err = self._normalize_spec(raw_spec)
        if norm is None:
            self._set_error("本地示例校验失败：%s" % (err or "请稍后重试"))
            return
        norm["source"] = "user"
        norm["enabled"] = True
        specs = self._current_specs()
        existing_ids = [str(s.get("id") or "") for s in specs]
        ex_id = str(norm.get("id") or "")
        # 本地示例按 id/名称判重：已存在则不重复添加
        dup = next(
            (s for s in specs if (str(s.get("name") or "") == str(norm.get("name") or "") and str(s.get("description") or "") == str(norm.get("description") or ""))),
            None,
        )
        if dup is not None:
            self._set_status("该本地示例（非 AI 生成）已在列表中：%s" % str(norm.get("name") or ""), "muted")
            return
        norm["id"] = unique_indicator_id(ex_id, existing_ids)
        if not norm.get("created_at_ms"):
            norm["created_at_ms"] = int(time.time() * 1000)
        specs.append(norm)
        self._persist_list(specs, "已添加本地示例（非 AI 生成）：%s（%s%s），可添加到图表验证。" % (str(norm.get("name") or ""), KIND_LABELS.get(str(norm.get("kind") or ""), "指标"), "，Pine Script v6" if spec_engine(norm) == "pine" else ""))

    def _on_desc_example(self, idx: int) -> None:
        if 0 <= idx < len(DESC_EXAMPLES):
            self.description_edit.setPlainText(DESC_EXAMPLES[idx])
            self._clear_feedback()
            try:
                self.description_edit.setFocus()
            except Exception:
                pass

    def _clear_feedback(self, *_args: Any) -> None:
        if self.error_label.isVisible():
            self.error_label.setVisible(False)
            self.error_label.setText("")

    # ------------------------------------------------------------------ 生成
    def _normalize_spec(self, spec: Any) -> Tuple[Optional[Dict[str, Any]], str]:
        if not isinstance(spec, dict):
            return None, "返回格式无效（缺少 indicator 对象）"
        out = copy.deepcopy(spec)
        eng = spec_engine(out)
        if eng == "pine":
            name = str(out.get("name") or "").strip()
            kind = str(out.get("kind") or "").strip().lower()
            code = str(out.get("pine_code") or out.get("code") or "").strip()
            if not name:
                return None, "生成结果缺少指标名称"
            if kind not in KIND_LABELS:
                return None, "生成结果的类别无效（仅支持 overlay 主图叠加 / oscillator 副图）"
            if not code:
                return None, "Pine Script 代码为空"
            out["engine"] = "pine"
            out["kind"] = kind
            out["pine_code"] = code
            validate = getattr(self._bridge, "validate_custom_indicator", None)
            if callable(validate):
                try:
                    r = validate({"engine": "pine", "name": name, "kind": kind, "pine_code": code, "description": str(out.get("description") or "")})
                except Exception as exc:
                    return None, sanitize_error(str(exc))
                if isinstance(r, dict):
                    if r.get("ok") is False:
                        errs = r.get("errors") if isinstance(r.get("errors"), list) else []
                        if not errs:
                            errs = [r.get("message") or "Pine 校验未通过"]
                        if any("formulas 必须为数组" in str(x) for x in errs):
                            lok, lind, lerrs = local_pine_validate(out)
                            if lok and isinstance(lind, dict):
                                merged = dict(out); merged.update(lind); merged["engine"] = "pine"
                                return merged, ""
                            return None, "；".join(str(x) for x in lerrs)[:260]
                        return None, "；".join(str(x) for x in errs)[:260]
                    ind = r.get("indicator")
                    if isinstance(ind, dict):
                        merged = dict(out)
                        merged.update(ind)
                        out = merged
                    out["engine"] = "pine"
                    out["pine_code"] = str(out.get("pine_code") or code)
                    return out, ""
            if _backend_validate is not None:
                try:
                    vok, verrs = _backend_validate(out)
                    if vok:
                        return out, ""
                    return None, "；".join(str(x) for x in (verrs or []))[:240] or "Pine 校验未通过"
                except Exception as exc:
                    return None, sanitize_error(str(exc))
            lok, lind, lerrs = local_pine_validate(out)
            if lok and isinstance(lind, dict):
                merged = dict(out); merged.update(lind); merged["engine"] = "pine"
                return merged, ""
            return None, "；".join(str(x) for x in lerrs)[:240] or "当前版本未提供 Pine 校验接口（validate_custom_indicator），无法校验"
        ok, err = basic_validate_spec(out)
        if not ok:
            return None, err
        if out.get("engine"):
            out["engine"] = str(out.get("engine"))
        if _backend_validate is not None:
            try:
                vok, verrs = _backend_validate(out)
                if not vok:
                    return None, "；".join(str(x) for x in (verrs or []))[:180] or "公式校验未通过"
            except Exception as exc:
                return None, sanitize_error(str(exc))
        if _backend_normalize is not None:
            try:
                out = dict(_backend_normalize(out))
            except Exception as exc:
                return None, sanitize_error(str(exc))
        return out, ""

    def _set_busy(self, busy: bool, demo: bool = False) -> None:
        self._busy = bool(busy)
        if hasattr(self, "generate_btn"):
            self.generate_btn.setEnabled(not busy)
            self.demo_btn.setEnabled(not busy)
            self.regen_btn.setEnabled(not busy)
            self.generate_btn.setText("AI 生成中…" if (busy and not demo) else "AI 生成")
            self.demo_btn.setText("本地演示生成中…" if (busy and demo) else "本地演示生成（非 AI）")
        self._sync_add_btn()

    def _sync_add_btn(self) -> None:
        if not hasattr(self, "add_btn"):
            return
        has = isinstance(self._preview_spec, dict)
        added = bool(self._added_preview_id) and has and str(self._preview_spec.get("id") or "") == str(self._added_preview_id)
        self.add_btn.setEnabled(bool(has and not self._busy and not added))
        self.add_btn.setText("已添加" if added else "添加到图表")
        self.regen_btn.setEnabled(bool(self._preview_spec is not None and not self._busy) or not self._busy)
        self.cancel_preview_btn.setEnabled(not self._busy)

    def _on_generate(self, demo: bool = False) -> None:
        if self._closing or self._busy:
            return
        desc = self.description_edit.toPlainText().strip()
        if not desc:
            self._set_error("请先描述你的指标（例如：在主图叠加 60 日均线和 20 日均线）。")
            try:
                self.description_edit.setFocus()
            except Exception:
                pass
            return
        if len(desc) > 1000:
            self._set_error("描述过长（最多 1000 字），请精简后重试。")
            return
        if not demo and self._ai_configured is False:
            # 用户可能刚在 设置 → 智能体 API 配好 Key：每次点击都重新确认一次状态
            self._ai_configured = self._read_ai_configured()
            self._refresh_ai_hint()
            if self._ai_configured is False:
                self._show_not_configured()
                return
        name = self.name_edit.text().strip()[:24]
        payload: Dict[str, Any] = {"description": desc}
        if name:
            payload["name"] = name
        try:
            payload["format"] = str(self.format_combo.currentData() or "auto")
        except Exception:
            payload["format"] = "auto"
        if demo:
            payload["demo"] = True
        self.last_payload = dict(payload)
        self._last_gen_mode = "demo" if demo else "ai"
        self._last_gen_desc = desc
        self._last_gen_name = name
        self._gen_token += 1
        token = self._gen_token
        self._set_error("")
        self._set_busy(True, demo=demo)
        if demo:
            self._set_status("本地演示生成中…（非 AI，使用本地规则生成示例指标）", "muted")
        else:
            self._set_status("AI 生成中…（后台请求，不会阻塞界面）", "muted")

        def _ok(result: Any) -> None:
            self._on_gen_ok(result, demo, token)

        def _err(message: str, info: Optional[Dict[str, Any]] = None) -> None:
            self._on_gen_err(message, info or {}, token, demo)

        try:
            run_async(lambda p=payload: self._bridge.ai_generate_indicator(p), on_ok=_ok, on_error=_err, owner=self)
        except Exception as exc:
            self._on_gen_err(str(exc), {}, token, demo)

    def _on_regenerate(self) -> None:
        if self._closing or self._busy:
            return
        if not self.description_edit.toPlainText().strip() and self._last_gen_desc:
            self.description_edit.setPlainText(self._last_gen_desc)
        self._on_generate(demo=(self._last_gen_mode == "demo"))

    def _on_gen_ok(self, result: Any, demo: bool, token: int) -> None:
        if self._closing or token != self._gen_token:
            return
        self._set_busy(False)
        if not isinstance(result, dict):
            self._clear_preview()
            self._set_error("生成结果格式异常（未返回对象），请重试。")
            return
        if result.get("ok") is False:
            self._on_gen_err(result.get("message") or "AI 生成失败", {"code": result.get("code") or ""}, token, demo)
            return
        spec = result.get("indicator")
        if not isinstance(spec, dict):
            spec = result.get("spec")
        norm, err = self._normalize_spec(spec)
        if norm is None:
            self._clear_preview()
            self._set_error("生成的指标未通过校验：%s" % (err or "格式无效"))
            return
        is_demo = bool(demo or result.get("demo"))
        norm["source"] = "ai"
        if not norm.get("enabled"):
            norm["enabled"] = True
        self._preview_spec = norm
        self._preview_raw = dict(result)
        self._preview_demo = is_demo
        self._added_preview_id = None
        warnings = result.get("warnings") if isinstance(result.get("warnings"), list) else []
        self._preview_warnings = [str(w) for w in warnings if str(w).strip()]
        if is_demo:
            demo_note = "本地演示生成（非真实 AI 模型）—— 仅用于体验，不代表 AI 模型输出"
            if demo_note not in self._preview_warnings:
                self._preview_warnings.insert(0, demo_note)
        self._populate_preview(norm, result, is_demo)
        self._sync_add_btn()
        self._set_status(
            ("本地演示已生成：%s（非 AI 生成；可添加到图表或重新生成）" if is_demo else "AI 生成完成：%s，请检查预览后点击「添加到图表」")
            % str(norm.get("name") or ""),
            "up",
        )

    def _on_gen_err(self, message: str, info: Optional[Dict[str, Any]] = None, token: int = -1, demo: bool = False) -> None:
        if self._closing or (token >= 0 and token != self._gen_token):
            return
        self._set_busy(False)
        raw = str(message or "")
        info = info or {}
        code = str(info.get("code") or "").strip()
        if not code:
            m = re.search(r"\b(AI_[A-Z_]+)\b", raw)
            if m:
                code = m.group(1)
        if code == "AI_NOT_CONFIGURED" or (not code and "未配置" in raw and ("AI" in raw or "API" in raw)):
            self._show_not_configured()
            return
        detail = sanitize_error(raw)
        if code in _ERROR_GUIDES:
            msg = _ERROR_GUIDES[code]
            if detail and detail not in msg:
                msg += "（%s）" % detail
        else:
            msg = "生成失败：" + (detail or "请稍后重试")
        self._set_error(msg)

    # ------------------------------------------------------------------ 预览 / 添加
    def _clear_preview(self) -> None:
        self._preview_spec = None
        self._preview_raw = {}
        self._preview_demo = False
        self._preview_warnings = []
        self._added_preview_id = None
        if hasattr(self, "preview_frame"):
            self.preview_frame.setVisible(False)
        self._sync_add_btn()

    def _populate_preview(self, spec: Dict[str, Any], result: Dict[str, Any], is_demo: bool) -> None:
        self.preview_name.setText(str(spec.get("name") or "—"))
        kind = str(spec.get("kind") or "").lower()
        set_badge(self.preview_kind, KIND_LABELS.get(kind, kind or "—"), "badge-blue" if kind == "overlay" else "badge-green")
        eng = spec_engine(spec)
        try:
            set_badge(self.preview_engine_badge, "Pine Script v6" if eng == "pine" else "JSON 公式", "badge-blue" if eng == "pine" else "badge")
        except Exception:
            pass
        if is_demo:
            set_badge(self.preview_badge, "本地演示生成（非真实 AI 模型）", "badge-warn")
            self.preview_source_label.setText("非 AI 生成 · 本地规则演示（仅用于体验）")
        else:
            set_badge(self.preview_badge, "AI 生成", "badge-blue")
            self.preview_source_label.setText("AI 生成 · 仅用于显示 / 研究参考，不参与策略")
        desc = str(spec.get("description") or "").strip()
        self.preview_desc.setText(desc or "（无说明）")
        clear_layout(self.preview_formulas_layout)
        lines: List[str] = []
        if eng == "pine":
            code = str(spec.get("pine_code") or "")
            code_view = QPlainTextEdit()
            code_view.setObjectName("aiPreviewPineCode")
            code_view.setReadOnly(True)
            code_view.setPlainText(code)
            code_view.setFont(_theme.font(10, mono=True))
            code_view.setMaximumHeight(180)
            code_view.setStyleSheet("QPlainTextEdit { background: #F7F9FB; border: 1px solid #E1E6EC; border-radius: 3px; padding: 4px; }")
            self.preview_formulas_layout.addWidget(code_view)
            lines.append(code)
            try:
                self.preview_formulas_text = code
            except Exception:
                pass
        else:
            formulas = spec.get("formulas") if isinstance(spec.get("formulas"), list) else []
            for i, f in enumerate(formulas):
                if not isinstance(f, dict):
                    continue
                fname = str(f.get("name") or "F%d" % (i + 1))
                expr = str(f.get("expr") or "")
                color = str(f.get("color") or "").strip()
                dot = ('<span style="color:%s">●</span> ' % color) if color else ""
                lat = make_label("%s<b>%s</b> = <span style='font-family:Consolas,monospace'>%s</span>" % (dot, fname, expr), "secondary", size=10, wrap=True, selectable=True, ui=self._ui)
                lat.setTextFormat(Qt.TextFormat.RichText)
                lat.setToolTip("%s = %s" % (fname, expr))
                lat.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                self.preview_formulas_layout.addWidget(lat)
                lines.append("%s = %s" % (fname, expr))
        self.preview_formulas_text = "\n".join(lines)
        warns = list(self._preview_warnings)
        if warns:
            self.preview_warnings_label.setText("⚠ " + "\n⚠ ".join(warns))
            self.preview_warnings_label.setVisible(True)
        else:
            self.preview_warnings_label.setVisible(False)
        model = str(result.get("model") or ("local-demo" if is_demo else ""))
        elapsed = to_float(result.get("elapsed_ms"))
        parts: List[str] = []
        if is_demo:
            parts.append("本地演示 · 非真实 AI 模型")
            if model:
                parts.append("model=%s" % model)
        else:
            if model:
                parts.append("模型 %s" % model)
        if elapsed is not None:
            parts.append("用时 %.0f ms" % elapsed)
        generated = str(result.get("generated_at") or "")
        self.preview_meta_label.setText(" · ".join(parts))
        self.preview_meta_label.setToolTip(("生成时间 %s" % generated) if generated else "")
        self.preview_frame.setVisible(True)
        try:
            QTimer.singleShot(30, lambda: self._scroll.ensureWidgetVisible(self.preview_frame))
        except Exception:
            pass

    def _on_cancel_preview(self) -> None:
        if self._busy:
            return
        self._clear_preview()
        self._set_status("已取消当前预览（未添加指标）。", "muted")

    def _on_add_preview(self) -> None:
        if self._busy or self._closing:
            return
        if not isinstance(self._preview_spec, dict):
            self._set_error("没有可添加的预览，请先生成指标。")
            return
        norm, err = self._normalize_spec(copy.deepcopy(self._preview_spec))
        if norm is None:
            self._set_error("预览指标校验失败：%s" % (err or "格式无效"))
            return
        norm["enabled"] = True
        norm["source"] = "ai"
        specs = self._current_specs()
        existing_ids = [str(s.get("id") or "") for s in specs]
        old_id = str(norm.get("id") or "")
        new_id = unique_indicator_id(old_id, existing_ids)
        norm["id"] = new_id
        if not norm.get("created_at_ms"):
            norm["created_at_ms"] = int(time.time() * 1000)
        specs.append(norm)
        kind = str(norm.get("kind") or "").lower()
        ok = self._persist_list(
            specs,
            "已添加到图表：%s（%s，%s）；已保存到 ui.chart.custom_indicators。可继续添加或关闭。"
            % (str(norm.get("name") or ""), KIND_LABELS.get(kind, kind), "本地演示（非 AI）" if self._preview_demo else "AI 生成"),
        )
        if not ok:
            return
        self._preview_spec = copy.deepcopy(norm)
        self._added_preview_id = new_id
        self._sync_add_btn()
        self._set_status(
            "已添加到图表：%s（%s%s）。可在上方列表启用 / 停用 / 删除；关闭对话框后仍生效。"
            % (str(norm.get("name") or ""), KIND_LABELS.get(kind, kind), "，本地演示（非 AI）" if self._preview_demo else "，AI 生成"),
            "up",
        )

    # ------------------------------------------------------------------ v5.0 指标中心：标签页 / 社区指标库 / Pine·JSON 编辑器
    def select_tab(self, key: str) -> None:
        idx = {"ai": 0, "community": 1, "editor": 2}.get(str(key or "ai"), 0)
        try:
            self.tabs.setCurrentIndex(idx)
        except Exception:
            pass
        if idx == 1:
            self._load_community()

    def _on_center_tab_changed(self, index: int) -> None:
        if index == 1:
            self._load_community()

    def _set_community_error(self, message: str) -> None:
        try:
            self.community_error_label.setText(str(message or ""))
            self.community_error_label.setVisible(bool(message))
        except Exception:
            pass

    def _load_community(self, force: bool = False) -> None:
        if self._community_loading:
            return
        if self._community_loaded and not force:
            self._apply_community_filter()
            return
        getter = getattr(self._bridge, "community_indicators", None)
        if not callable(getter):
            self._community_loaded = True
            self._community_items = []
            self._set_community_error("社区指标库暂不可用：当前版本未提供 community_indicators 接口。")
            try:
                self.community_status_label.setText("社区指标库不可用")
            except Exception:
                pass
            self._apply_community_filter()
            return
        self._community_loading = True
        self._set_community_error("")
        try:
            self.community_status_label.setText("正在加载社区指标库…")
        except Exception:
            pass

        def ok(res: Any) -> None:
            self._on_community_loaded(res)

        def err(message: str, info: Optional[Dict[str, Any]] = None) -> None:
            self._community_loading = False
            self._set_community_error("社区指标库加载失败：" + sanitize_error(message))
            try:
                self.community_status_label.setText("加载失败，可点击刷新重试")
            except Exception:
                pass

        try:
            run_async(lambda: getter(include_code=True), on_ok=ok, on_error=err, owner=self)
        except Exception as exc:
            self._community_loading = False
            self._set_community_error("社区指标库加载失败：" + sanitize_error(str(exc)))

    def _on_community_loaded(self, res: Any) -> None:
        self._community_loading = False
        self._community_loaded = True
        items: List[Dict[str, Any]] = []
        if isinstance(res, dict) and res.get("ok") is False:
            self._set_community_error("社区指标库加载失败：" + sanitize_error(res.get("message") or res.get("error") or "接口返回失败"))
        elif isinstance(res, dict):
            raw = res.get("indicators")
            if isinstance(raw, list):
                items = [copy.deepcopy(x) for x in raw if isinstance(x, dict)]
        elif isinstance(res, list):
            items = [copy.deepcopy(x) for x in res if isinstance(x, dict)]
        self._community_items = items
        if not (isinstance(res, dict) and res.get("ok") is False):
            try:
                if items:
                    self._set_community_error("")
                    self.community_status_label.setText("已加载 %d 条社区指标 · 搜索/分类筛选 · 加入图表（source=community）" % len(items))
                else:
                    self.community_status_label.setText("暂无社区指标")
            except Exception:
                pass
        # 若社区 SuperTrend 提供真实可校验 Pine 代码，用作编辑器 SuperTrend 模板（避免手写语法偏差）
        try:
            st = next((x for x in items if "supertrend" in (str(x.get("name") or "") + " " + str(x.get("id") or "")).lower() and str(x.get("pine_code") or "").strip()), None)
            if st is not None:
                self._supertrend_real_code = str(st.get("pine_code") or "")
                if getattr(self, "_editor_mode", "pine") == "pine":
                    cur = self._editor_code_edit.toPlainText().strip()
                    old_codes = [str(t.get("code") or "").strip() for t in PINE_TEMPLATES]
                    if cur in old_codes:
                        self._editor_code_edit.setPlainText(self._supertrend_real_code)
        except Exception:
            pass
        self._apply_community_filter()
        for b in ("community_add_btn", "community_copy_btn", "community_refresh_btn"):
            try:
                getattr(self, b).setEnabled(True)
            except Exception:
                pass

    def _apply_community_filter(self) -> None:
        if not hasattr(self, "community_list"):
            return
        text = self.community_search_edit.text().strip().lower()
        cat = str(self.community_category_combo.currentData() or "全部")
        out: List[Dict[str, Any]] = []
        for e in self._community_items:
            if cat and cat != "全部" and str(e.get("category") or "") != cat:
                continue
            if text:
                hay = " ".join([str(e.get("name") or ""), str(e.get("description") or ""), str(e.get("category") or ""), " ".join(str(t) for t in (e.get("tags") or [])), str(e.get("id") or ""), str(e.get("author") or "")]).lower()
                if text not in hay:
                    continue
            out.append(e)
        self._community_filtered = out
        self.community_list.blockSignals(True)
        self.community_list.clear()
        for e in out:
            eng = spec_engine(e)
            kind = str(e.get("kind") or "").lower()
            item = QListWidgetItem("%s  ·  %s  ·  %s  ·  %s" % (
                str(e.get("name") or e.get("id") or "—"),
                str(e.get("category") or "未分类"),
                "Pine" if eng == "pine" else "JSON",
                "主图" if kind == "overlay" else "副图",
            ))
            item.setData(Qt.ItemDataRole.UserRole, e)
            self.community_list.addItem(item)
        self.community_list.blockSignals(False)
        self.community_count_label.setText("共 %d 条（显示 %d 条）" % (len(self._community_items), len(out)) if self._community_items else "暂无社区指标")
        if out:
            self.community_list.setCurrentRow(0)
            self._on_community_selected(0)
        else:
            self._community_sel = None
            self._render_community_detail(None)

    def _render_community_detail(self, e: Optional[Dict[str, Any]]) -> None:
        self._community_sel = e
        try:
            if not isinstance(e, dict):
                self.community_detail_title.setText("请选择左侧社区指标")
                self.community_detail_meta.setText("")
                self.community_detail_desc.setText("搜索 / 分类筛选后选择指标查看说明、参数与代码预览。")
                self.community_detail_tags.setText("")
                self.community_inputs_label.setText("")
                self.community_code_edit.setPlainText("")
                self.community_add_btn.setEnabled(False)
                self.community_copy_btn.setEnabled(False)
                return
            eng = spec_engine(e)
            self.community_detail_title.setText(str(e.get("name") or e.get("id") or "—"))
            meta = [str(e.get("category") or "未分类"), "Pine Script v6" if eng == "pine" else "JSON 公式", "主图叠加" if str(e.get("kind") or "").lower() == "overlay" else "副图"]
            if e.get("author"):
                meta.append("作者 %s" % e.get("author"))
            if e.get("version"):
                meta.append("v%s" % e.get("version"))
            if e.get("source"):
                meta.append("来源 %s" % e.get("source"))
            self.community_detail_meta.setText(" · ".join(meta))
            desc = str(e.get("description") or "").strip()
            self.community_detail_desc.setText(desc or "（暂无说明）")
            tags = e.get("tags") if isinstance(e.get("tags"), list) else []
            self.community_detail_tags.setText(("标签：" + "  ".join("#" + str(t) for t in tags)) if tags else "")
            ins = e.get("inputs")
            if isinstance(ins, dict):
                ins_rows = [{"name": k, "default": v} for k, v in ins.items()]
            elif isinstance(ins, list):
                ins_rows = [x for x in ins if isinstance(x, dict)]
            else:
                ins_rows = []
            if ins_rows:
                txt = "  ·  ".join(
                    "%s = %s%s" % (
                        str(r.get("name") or r.get("title") or "?"),
                        str(r.get("default") if r.get("default") is not None else (r.get("value") if r.get("value") is not None else "—")),
                        ("（%s）" % r.get("type")) if r.get("type") else "",
                    ) for r in ins_rows[:15]
                )
            else:
                txt = "无额外输入参数（使用标准默认）"
            self.community_inputs_label.setText("输入参数（只读）：" + txt)
            if eng == "pine":
                code = str(e.get("pine_code") or e.get("code") or "")
            else:
                code = json.dumps({"name": e.get("name"), "kind": e.get("kind"), "formulas": e.get("formulas") or []}, ensure_ascii=False, indent=2)
            self.community_code_edit.setPlainText(code)
            self.community_add_btn.setEnabled(True)
            self.community_copy_btn.setEnabled(bool(code))
        except Exception:
            pass

    def _on_community_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._community_filtered):
            self._render_community_detail(None)
            return
        self._render_community_detail(self._community_filtered[row])

    def _on_community_copy(self) -> None:
        e = self._community_sel
        if not isinstance(e, dict):
            return
        code = self.community_code_edit.toPlainText()
        try:
            QApplication.clipboard().setText(code)
            self._set_status("已复制社区指标代码：%s（%d 字符）" % (str(e.get("name") or ""), len(code)), "up")
        except Exception as exc:
            self._set_error("复制失败：%s" % sanitize_error(str(exc)))

    def _validate_with_bridge(self, payload: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], List[str]]:
        validate = getattr(self._bridge, "validate_custom_indicator", None)
        if not callable(validate):
            if str(payload.get("engine") or "") == "pine":
                return local_pine_validate(payload)
            return False, None, ["当前版本未提供自定义指标校验接口（validate_custom_indicator）"]
        try:
            res = validate(copy.deepcopy(payload))
        except Exception as exc:
            return False, None, [sanitize_error(str(exc))]
        if not isinstance(res, dict):
            return False, None, ["校验返回格式异常"]
        errs = res.get("errors") if isinstance(res.get("errors"), list) else []
        errs = [str(x) for x in errs if str(x).strip()]
        if res.get("ok"):
            ind = res.get("indicator")
            return True, (copy.deepcopy(ind) if isinstance(ind, dict) else copy.deepcopy(payload)), errs
        if str(payload.get("engine") or "") == "pine" and any("formulas 必须为数组" in str(x) for x in errs):
            # 兼容 controller 尚未按 engine 路由到 pine_engine 的短暂窗口：用同仓库 pine_engine 兜底校验
            lok, lind, lerrs = local_pine_validate(payload)
            if lok:
                return True, lind, []
            return False, None, lerrs
        if not errs:
            errs = [str(res.get("message") or res.get("error") or "校验未通过")]
        return False, None, errs

    def _append_spec_unique(self, norm: Dict[str, Any], existing: List[Dict[str, Any]]) -> Dict[str, Any]:
        out = copy.deepcopy(norm)
        ids = [str(s.get("id") or "") for s in existing]
        names = {str(s.get("name") or "") for s in existing}
        base_id = str(out.get("id") or out.get("community_id") or "custom")
        out["id"] = unique_indicator_id(base_id, ids)
        nm = str(out.get("name") or out["id"])
        if nm in names:
            i = 2
            while ("%s (%d)" % (nm, i)) in names:
                i += 1
            out["name"] = "%s (%d)" % (nm, i)
        if not out.get("created_at_ms"):
            out["created_at_ms"] = int(time.time() * 1000)
        out["enabled"] = True
        return out

    def _on_community_add(self) -> None:
        if self._busy:
            return
        e = self._community_sel
        if not isinstance(e, dict):
            self._set_error("请先在社区指标库中选择一个指标。")
            return
        eng = spec_engine(e)
        payload: Dict[str, Any] = {"engine": eng, "name": str(e.get("name") or e.get("id") or "社区指标"), "kind": str(e.get("kind") or ("overlay" if eng == "pine" else "oscillator")), "description": str(e.get("description") or "")}
        if eng == "pine":
            payload["pine_code"] = str(e.get("pine_code") or e.get("code") or "")
        else:
            payload["formulas"] = copy.deepcopy(e.get("formulas") or [])
        ok_v, ind, errs = self._validate_with_bridge(payload)
        if not ok_v or not isinstance(ind, dict):
            self._set_error("社区指标校验失败：%s" % ("；".join(errs)[:260] or "格式无效"))
            return
        # 合并社区元数据 + 后端归一化 spec
        merged = dict(payload)
        merged.update(ind)
        merged["engine"] = eng
        spec = community_to_custom_spec(merged, [str(s.get("id") or "") for s in self._current_specs()])
        for k in ("author", "version", "tags", "category", "community_id"):
            if e.get(k) is not None and not spec.get(k):
                spec[k] = copy.deepcopy(e.get(k))
        spec["community_id"] = str(e.get("id") or e.get("community_id") or spec.get("community_id") or "")
        specs = self._current_specs()
        existing_comm = [str(s.get("community_id") or "") for s in specs if str(s.get("community_id") or "")]
        spec = self._append_spec_unique(spec, specs)
        specs.append(spec)
        dup_note = "（同一社区指标已存在，已自动追加后缀）" if spec["community_id"] in existing_comm else ""
        okp = self._persist_list(specs, "已加入图表：%s（社区 · %s · id=%s）%s" % (str(spec.get("name") or ""), "Pine Script v6" if eng == "pine" else "JSON 公式", str(spec.get("id") or ""), dup_note))
        if okp:
            self._set_status("已从社区加入图表：%s（%s，id=%s）%s；可在「AI 生成 / 已添加」列表启用/停用/删除。" % (str(spec.get("name") or ""), "Pine Script v6" if eng == "pine" else "JSON 公式", str(spec.get("id") or ""), dup_note), "up")

    # ---- 编辑器
    def _build_editor_tab(self, tabs: QTabWidget) -> None:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(4, 8, 4, 4)
        v.setSpacing(7)
        row = QHBoxLayout()
        row.setSpacing(7)
        row.addWidget(make_label("子模式", "muted", size=10, ui=self._ui))
        self.editor_mode_combo = QComboBox()
        self.editor_mode_combo.setObjectName("editorModeCombo")
        self.editor_mode_combo.addItem("Pine Script v6", "pine")
        self.editor_mode_combo.addItem("JSON 指标", "json")
        self.editor_mode_combo.setFixedWidth(142)
        row.addWidget(self.editor_mode_combo)
        row.addWidget(make_label("模板", "muted", size=10, ui=self._ui))
        self.editor_template_combo = QComboBox()
        self.editor_template_combo.setObjectName("editorTemplateCombo")
        self.editor_template_combo.setFixedWidth(210)
        row.addWidget(self.editor_template_combo)
        row.addStretch(1)
        self.editor_guide_btn = make_button("编写指引", variant="tool", tooltip="打开/查看编写指引：docs/CUSTOM_INDICATORS_GUIDE.md（Pine Script v6 完整语法：UDT / 数组 / 用户函数 / 循环 / switch / 图表绘图对象——标签 / 方框 / 线段 / 表格 / 背景色 / 形状标记；JSON / 社区指标库 / 因子公式）", min_height=26)
        self.editor_guide_btn.setObjectName("editorGuideBtn")
        self.editor_guide_btn.clicked.connect(self._on_editor_guide)
        row.addWidget(self.editor_guide_btn)
        v.addLayout(row)
        meta_row = QHBoxLayout()
        meta_row.setSpacing(7)
        meta_row.addWidget(make_label("名称", "muted", size=10, ui=self._ui))
        self.editor_name_edit = QLineEdit()
        self.editor_name_edit.setObjectName("editorNameEdit")
        self.editor_name_edit.setPlaceholderText("指标名称（最多 40 字）")
        self.editor_name_edit.setMaxLength(40)
        self.editor_name_edit.setFixedWidth(230)
        meta_row.addWidget(self.editor_name_edit)
        meta_row.addWidget(make_label("类型", "muted", size=10, ui=self._ui))
        self.editor_kind_combo = QComboBox()
        self.editor_kind_combo.setObjectName("editorKindCombo")
        self.editor_kind_combo.addItem("主图叠加 overlay", "overlay")
        self.editor_kind_combo.addItem("副图 oscillator", "oscillator")
        self.editor_kind_combo.setFixedWidth(170)
        meta_row.addWidget(self.editor_kind_combo)
        meta_row.addWidget(make_label("名称/ID 重复时自动追加后缀；source=user", "muted", size=9, ui=self._ui))
        meta_row.addStretch(1)
        v.addLayout(meta_row)
        self.editor_code_edit = QPlainTextEdit()
        self.editor_code_edit.setObjectName("editorCodeEdit")
        self.editor_code_edit.setFont(_theme.font(11, mono=True))
        self.editor_code_edit.setMinimumHeight(260)
        self.editor_code_edit.setTabChangesFocus(False)
        self.editor_code_edit.setPlaceholderText("Pine Script v6 代码（//@version=6 …）或 JSON 公式规格…")
        v.addWidget(self.editor_code_edit, 1)
        self.editor_guide_label = make_label("编写指引：docs/CUSTOM_INDICATORS_GUIDE.md — Pine Script v6（含 UDT / 数组 / 用户函数 / 循环 / switch / 图表绘图对象：标签 / 方框 / 线段 / 表格 / 背景色 / 形状标记）/ JSON 公式 / 社区指标库 / 因子公式；不参与策略、回测或下单。", "muted", size=9, wrap=True, ui=self._ui)
        self.editor_guide_label.setObjectName("editorGuideLabel")
        v.addWidget(self.editor_guide_label)
        self.editor_errors_label = QLabel("")
        self.editor_errors_label.setObjectName("editorErrorsLabel")
        self.editor_errors_label.setWordWrap(True)
        self.editor_errors_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.editor_errors_label.setStyleSheet("QLabel#editorErrorsLabel { color: #B91C1C; background: #FDECEC; border: 1px solid #F3B4B4; border-radius: 3px; padding: 6px 8px; font-size: 10px; }")
        self.editor_errors_label.setVisible(False)
        v.addWidget(self.editor_errors_label)
        self.editor_result_label = make_label("尚未校验", "muted", size=10, wrap=True, selectable=True, ui=self._ui)
        self.editor_result_label.setObjectName("editorResultLabel")
        v.addWidget(self.editor_result_label)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(7)
        self.editor_validate_btn = make_button("校验", variant="primary", tooltip="调用后端 validate_custom_indicator 校验当前 Pine / JSON 代码", min_height=30)
        self.editor_validate_btn.setObjectName("editorValidateBtn")
        self.editor_validate_btn.clicked.connect(self._on_editor_validate)
        btn_row.addWidget(self.editor_validate_btn)
        self.editor_import_btn = make_button("从文件导入…", variant="tool", tooltip="导入 .pine / .json（单个 spec 或 {indicators:[...]} 批量）", min_height=30)
        self.editor_import_btn.setObjectName("editorImportBtn")
        self.editor_import_btn.clicked.connect(self._on_editor_import)
        btn_row.addWidget(self.editor_import_btn)
        self.editor_import_all_cb = QCheckBox("批量 JSON 校验通过后自动加入")
        self.editor_import_all_cb.setObjectName("editorImportAllCb")
        self.editor_import_all_cb.setChecked(True)
        btn_row.addWidget(self.editor_import_all_cb)
        self.editor_add_btn = make_button("加入图表", variant="primary", tooltip="校验通过后把指标加入图表并保存（source=user；名称/ID 自动去重）", min_height=30)
        self.editor_add_btn.setObjectName("editorAddBtn")
        self.editor_add_btn.setEnabled(False)
        self.editor_add_btn.clicked.connect(self._on_editor_add)
        btn_row.addWidget(self.editor_add_btn)
        btn_row.addStretch(1)
        v.addLayout(btn_row)
        tabs.addTab(page, "Pine / JSON 编辑器")
        self.editor_mode_combo.currentIndexChanged.connect(self._on_editor_mode_changed)
        self.editor_template_combo.currentIndexChanged.connect(self._on_editor_template_changed)
        self._populate_editor_templates("pine")
        self._on_editor_template_changed(0)

    def _populate_editor_templates(self, mode: str) -> None:
        self.editor_template_combo.blockSignals(True)
        self.editor_template_combo.clear()
        if mode == "pine":
            for t in PINE_TEMPLATES:
                self.editor_template_combo.addItem(str(t.get("label") or t.get("key")), str(t.get("key")))
        else:
            self.editor_template_combo.addItem("EMA 双线差（JSON 示例）", "json_ema_diff")
        self.editor_template_combo.blockSignals(False)

    def _on_editor_mode_changed(self, *_args: Any) -> None:
        mode = str(self.editor_mode_combo.currentData() or "pine")
        self._editor_mode = mode
        self._populate_editor_templates(mode)
        self._on_editor_template_changed(0)
        self._editor_spec = None
        self._editor_valid = False
        self.editor_add_btn.setEnabled(False)
        self.editor_result_label.setText("尚未校验")
        self.editor_errors_label.setVisible(False)

    def _on_editor_template_changed(self, _idx: int = 0) -> None:
        mode = str(self.editor_mode_combo.currentData() or "pine")
        key = str(self.editor_template_combo.currentData() or "")
        if mode == "pine":
            t = next((x for x in PINE_TEMPLATES if x.get("key") == key), PINE_TEMPLATES[0])
            code = str(t.get("code") or "")
            if key == "supertrend" and getattr(self, "_supertrend_real_code", ""):
                code = str(self._supertrend_real_code)
            self.editor_code_edit.setPlainText(code)
            self.editor_name_edit.setText(str(t.get("name") or ""))
            self.editor_kind_combo.setCurrentIndex(max(0, self.editor_kind_combo.findData(str(t.get("kind") or "overlay"))))
        else:
            self.editor_code_edit.setPlainText(json.dumps(JSON_TEMPLATE, ensure_ascii=False, indent=2))
            self.editor_name_edit.setText(str(JSON_TEMPLATE.get("name") or ""))
            self.editor_kind_combo.setCurrentIndex(max(0, self.editor_kind_combo.findData(str(JSON_TEMPLATE.get("kind") or "oscillator"))))
        self._editor_spec = None
        self._editor_valid = False
        try:
            self.editor_add_btn.setEnabled(False)
            self.editor_errors_label.setVisible(False)
            self.editor_result_label.setText("尚未校验")
        except Exception:
            pass

    def _editor_build_payload(self) -> Tuple[Optional[Dict[str, Any]], str]:
        mode = str(self.editor_mode_combo.currentData() or "pine")
        name = self.editor_name_edit.text().strip()
        kind = str(self.editor_kind_combo.currentData() or "overlay")
        text = self.editor_code_edit.toPlainText().strip()
        if mode == "pine":
            if not name:
                return None, "请填写指标名称"
            if not text:
                return None, "Pine Script 代码不能为空"
            return {"engine": "pine", "name": name, "kind": kind, "pine_code": text, "description": "用户 Pine Script v6 自定义指标"}, ""
        try:
            obj = json.loads(text)
        except Exception as exc:
            return None, "JSON 解析失败：%s" % str(exc)[:160]
        if isinstance(obj, dict) and "indicators" in obj:
            return {"__batch__": obj.get("indicators")}, ""
        if not isinstance(obj, dict):
            return None, "JSON 必须为单个指标对象（或 {indicators:[...]} 批量）"
        spec = copy.deepcopy(obj)
        if name and not spec.get("name"):
            spec["name"] = name
        if not spec.get("kind"):
            spec["kind"] = kind
        spec.setdefault("engine", "formula")
        return spec, ""

    def _on_editor_validate(self) -> bool:
        payload, perr = self._editor_build_payload()
        self.editor_errors_label.setVisible(False)
        self._editor_valid = False
        self.editor_add_btn.setEnabled(False)
        if payload is None:
            self.editor_errors_label.setText("校验失败：" + perr)
            self.editor_errors_label.setVisible(True)
            self.editor_result_label.setText("未通过：" + perr)
            return False
        if "__batch__" in payload:
            return self._validate_editor_batch(payload.get("__batch__") or [], add=False)
        ok_v, ind, errs = self._validate_with_bridge(payload)
        if not ok_v or not isinstance(ind, dict):
            self._editor_spec = None
            self.editor_errors_label.setText("校验失败：\n" + "\n".join("• " + e for e in (errs or ["校验未通过"])))
            self.editor_errors_label.setVisible(True)
            self.editor_result_label.setText("校验失败：%s" % ("；".join(errs)[:180] or "格式无效"))
            return False
        merged = dict(payload)
        merged.update(ind)
        eng = str(payload.get("engine") or "formula")
        merged["engine"] = "pine" if eng == "pine" else "formula"
        self._editor_spec = merged
        self._editor_valid = True
        self.editor_add_btn.setEnabled(True)
        plots = merged.get("plot_names") if isinstance(merged.get("plot_names"), list) else []
        if not plots:
            if eng == "pine":
                plots = re.findall(r'plot\s*\([^)]*title\s*=\s*"([^"]+)"', str(merged.get("pine_code") or ""))[:6]
                if not plots and isinstance(merged.get("formulas"), list):
                    plots = [str(f.get("name")) for f in merged.get("formulas") or [] if isinstance(f, dict) and f.get("name")][:6]
            else:
                plots = [str(f.get("name") or "F%d" % (i + 1)) for i, f in enumerate(merged.get("formulas") or []) if isinstance(f, dict)][:6]
        nm = str(merged.get("name") or payload.get("name") or "—")
        kd = str(merged.get("kind") or "overlay")
        has_drawings, drawing_kinds = editor_drawing_summary(merged)
        if plots:
            out_desc = "plots：" + " / ".join(str(x) for x in plots)
        elif eng == "pine" and not has_drawings:
            out_desc = "plots：—（绘图指标）"
        else:
            out_desc = "plots：—"
        if has_drawings:
            out_desc += " · 绘图：" + ("/".join(drawing_kinds) if drawing_kinds else "图表绘图对象")
        self.editor_result_label.setText("校验通过 · 识别：%s · %s · %s · %s" % (nm, "Pine Script v6" if eng == "pine" else "JSON 公式", "主图叠加" if kd == "overlay" else "副图", out_desc))
        self._set_status("校验通过：%s（%s）；可点击「加入图表」。" % (nm, "Pine Script v6" if eng == "pine" else "JSON 公式"), "up")
        return True

    def _validate_editor_batch(self, specs: Any, add: bool = True) -> bool:
        if not isinstance(specs, list) or not specs:
            self.editor_errors_label.setText("批量 JSON 校验失败：indicators 为空")
            self.editor_errors_label.setVisible(True)
            return False
        valid: List[Dict[str, Any]] = []
        errs: List[str] = []
        for i, raw in enumerate(specs):
            if not isinstance(raw, dict):
                errs.append("第 %d 项不是对象" % (i + 1)); continue
            payload = copy.deepcopy(raw)
            payload.setdefault("engine", "formula")
            ok_v, ind, es = self._validate_with_bridge(payload)
            if ok_v and isinstance(ind, dict):
                m = dict(payload); m.update(ind); m["engine"] = "formula" if str(payload.get("engine")) != "pine" else "pine"
                valid.append(m)
            else:
                errs.append("第 %d 项 %s：%s" % (i + 1, str(raw.get("name") or ""), "；".join(es)[:160]))
        self._editor_batch = valid
        if valid:
            first = valid[0]
            self.editor_mode_combo.setCurrentIndex(max(0, self.editor_mode_combo.findData("json")))
            self.editor_code_edit.setPlainText(json.dumps({k: first.get(k) for k in ("name", "kind", "description", "formulas") if first.get(k) is not None}, ensure_ascii=False, indent=2))
            self.editor_name_edit.setText(str(first.get("name") or ""))
            self.editor_kind_combo.setCurrentIndex(max(0, self.editor_kind_combo.findData(str(first.get("kind") or "overlay"))))
            self._editor_spec = first
            self._editor_valid = True
            self.editor_add_btn.setEnabled(True)
            self.editor_result_label.setText("批量校验：共 %d 项 · 通过 %d · 失败 %d；首个通过：%s" % (len(specs), len(valid), len(errs), str(first.get("name") or "")))
        if errs:
            self.editor_errors_label.setText("批量校验失败项：\n" + "\n".join("• " + e for e in errs[:10]))
            self.editor_errors_label.setVisible(True)
        else:
            self.editor_errors_label.setVisible(False)
        added_n = 0
        if add and valid and (not hasattr(self, "editor_import_all_cb") or self.editor_import_all_cb.isChecked()):
            for spec in valid:
                if self._add_editor_spec(spec, silent=True):
                    added_n += 1
            self._set_status("批量校验：共 %d 项，通过 %d，已加入图表 %d%s。" % (len(specs), len(valid), added_n, ("，失败 %d" % len(errs)) if errs else ""), "up" if not errs else "warn")
        return not errs

    def _add_editor_spec(self, norm: Dict[str, Any], silent: bool = False) -> bool:
        specs = self._current_specs()
        spec = copy.deepcopy(norm)
        spec["source"] = "user"
        spec["enabled"] = True
        spec = self._append_spec_unique(spec, specs)
        specs.append(spec)
        okp = self._persist_list(specs, "" if silent else "已加入图表：%s（%s，id=%s；source=user）" % (str(spec.get("name") or ""), "Pine Script v6" if spec_engine(spec) == "pine" else "JSON 公式", str(spec.get("id") or "")))
        if okp and not silent:
            self._set_status("已加入图表：%s（%s，id=%s）；可在「AI 生成 / 已添加」列表启用/停用/删除。" % (str(spec.get("name") or ""), "Pine Script v6" if spec_engine(spec) == "pine" else "JSON 公式", str(spec.get("id") or "")), "up")
            self.editor_add_btn.setEnabled(False)
            self.editor_add_btn.setText("已加入")
            QTimer.singleShot(600, lambda: self.editor_add_btn.setText("加入图表"))
        return okp

    def _on_editor_add(self) -> None:
        if self._busy:
            return
        if not self._editor_valid or not isinstance(self._editor_spec, dict):
            self._set_error("请先点击「校验」，校验通过后再加入图表。")
            return
        self._add_editor_spec(copy.deepcopy(self._editor_spec))

    def _on_editor_guide(self) -> None:
        msg = "编写指引：docs/CUSTOM_INDICATORS_GUIDE.md — Pine Script v6（含 UDT / 数组 / 用户函数 / 循环 / switch / 图表绘图对象：标签 / 方框 / 线段 / 表格 / 背景色 / 形状标记）、JSON 公式、社区指标库、因子公式；指标仅用于显示/研究，不参与策略、回测或下单。"
        self.editor_guide_label.setText(msg)
        self._set_status(msg, "muted")
        try:
            self.editor_guide_label.setToolTip(msg)
        except Exception:
            pass

    def _on_editor_import(self) -> None:
        path, _f = QFileDialog.getOpenFileName(self, "从文件导入自定义指标", "", "指标文件 (*.pine *.json *.txt);;所有文件 (*)")
        if path:
            self._import_editor_file(path)

    def _import_editor_file(self, path: str) -> Dict[str, Any]:
        """从 .pine / .json 导入（测试可直接调用）：返回 {ok, count, valid, added, errors}。"""
        p = Path(str(path))
        try:
            text = p.read_text(encoding="utf-8-sig")
        except Exception as exc:
            self._set_error("读取文件失败：%s" % sanitize_error(str(exc)))
            return {"ok": False, "error": "read_failed"}
        suffix = p.suffix.lower()
        if suffix == ".pine" or (suffix != ".json" and not text.lstrip().startswith(("{", "["))):
            self.editor_mode_combo.setCurrentIndex(max(0, self.editor_mode_combo.findData("pine")))
            self.editor_code_edit.setPlainText(text)
            self.editor_name_edit.setText(p.stem[:40])
            self.editor_kind_combo.setCurrentIndex(max(0, self.editor_kind_combo.findData("overlay")))
            ok = self._on_editor_validate()
            return {"ok": bool(ok), "mode": "pine", "valid": 1 if ok else 0, "added": 0, "errors": [] if ok else [self.editor_result_label.text()]}
        try:
            obj = json.loads(text)
        except Exception as exc:
            self._set_error("JSON 文件解析失败：%s" % sanitize_error(str(exc)))
            return {"ok": False, "error": "json_parse_failed", "mode": "json"}
        if isinstance(obj, dict) and isinstance(obj.get("indicators"), list):
            self.editor_mode_combo.setCurrentIndex(max(0, self.editor_mode_combo.findData("json")))
            self.editor_code_edit.setPlainText(text)
            n_before = len(self._current_specs())
            ok = self._validate_editor_batch(obj.get("indicators"), add=True)
            added = len(self._current_specs()) - n_before
            return {"ok": bool(ok), "mode": "json_batch", "count": len(obj.get("indicators") or []), "valid": len(self._editor_batch), "added": added, "errors": []}
        if isinstance(obj, dict):
            self.editor_mode_combo.setCurrentIndex(max(0, self.editor_mode_combo.findData("json")))
            self.editor_code_edit.setPlainText(json.dumps(obj, ensure_ascii=False, indent=2))
            self.editor_name_edit.setText(str(obj.get("name") or p.stem[:40]))
            self.editor_kind_combo.setCurrentIndex(max(0, self.editor_kind_combo.findData(str(obj.get("kind") or "oscillator"))))
            ok = self._on_editor_validate()
            return {"ok": bool(ok), "mode": "json", "valid": 1 if ok else 0, "added": 0, "errors": [] if ok else [self.editor_result_label.text()]}
        self._set_error("JSON 文件必须为对象或 {indicators:[...]}")
        return {"ok": False, "error": "invalid_json_shape", "mode": "json"}

    def _build_community_tab(self, tabs: QTabWidget) -> None:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(4, 8, 4, 4)
        v.setSpacing(7)
        top = QHBoxLayout()
        top.setSpacing(7)
        top.addWidget(make_label("搜索", "muted", size=10, ui=self._ui))
        self.community_search_edit = QLineEdit()
        self.community_search_edit.setObjectName("communitySearchEdit")
        self.community_search_edit.setPlaceholderText("搜索名称 / 简介 / 标签（如 SuperTrend、RSI、波动）")
        self.community_search_edit.setFixedWidth(300)
        self.community_search_edit.textChanged.connect(self._apply_community_filter)
        top.addWidget(self.community_search_edit)
        top.addWidget(make_label("分类", "muted", size=10, ui=self._ui))
        self.community_category_combo = QComboBox()
        self.community_category_combo.setObjectName("communityCategoryCombo")
        for c in COMMUNITY_CATEGORIES:
            self.community_category_combo.addItem(c, c)
        self.community_category_combo.setFixedWidth(110)
        self.community_category_combo.currentIndexChanged.connect(self._apply_community_filter)
        top.addWidget(self.community_category_combo)
        self.community_count_label = make_label("尚未加载", "muted", size=9, ui=self._ui)
        top.addWidget(self.community_count_label)
        top.addStretch(1)
        self.community_refresh_btn = make_button("刷新", variant="tool", tooltip="重新读取社区指标库", min_height=26)
        self.community_refresh_btn.setObjectName("communityRefreshBtn")
        self.community_refresh_btn.clicked.connect(lambda: self._load_community(force=True))
        top.addWidget(self.community_refresh_btn)
        v.addLayout(top)
        self.community_error_label = QLabel("")
        self.community_error_label.setObjectName("communityErrorLabel")
        self.community_error_label.setWordWrap(True)
        self.community_error_label.setStyleSheet("QLabel#communityErrorLabel { color: #B91C1C; background: #FDECEC; border: 1px solid #F3B4B4; border-radius: 3px; padding: 5px 7px; font-size: 10px; }")
        self.community_error_label.setVisible(False)
        v.addWidget(self.community_error_label)
        body = QHBoxLayout()
        body.setSpacing(10)
        self.community_list = QListWidget()
        self.community_list.setObjectName("communityList")
        self.community_list.setFixedWidth(330)
        self.community_list.setMinimumHeight(360)
        self.community_list.setStyleSheet("QListWidget#communityList { background: #FFFFFF; border: 1px solid #E1E6EC; border-radius: 4px; padding: 3px; } QListWidget#communityList::item { padding: 5px 4px; } QListWidget#communityList::item:selected { background: #E8F2FE; color: #1D2633; }")
        self.community_list.currentRowChanged.connect(self._on_community_selected)
        body.addWidget(self.community_list)
        right = QVBoxLayout()
        right.setSpacing(4)
        self.community_detail_title = make_label("请选择左侧社区指标", "secondary", size=13, bold=True, wrap=True, ui=self._ui)
        self.community_detail_title.setObjectName("communityDetailTitle")
        right.addWidget(self.community_detail_title)
        self.community_detail_meta = make_label("", "muted", size=9, wrap=True, ui=self._ui)
        self.community_detail_meta.setObjectName("communityDetailMeta")
        right.addWidget(self.community_detail_meta)
        self.community_detail_desc = make_label("", "secondary", size=10, wrap=True, ui=self._ui)
        self.community_detail_desc.setObjectName("communityDetailDesc")
        right.addWidget(self.community_detail_desc)
        self.community_detail_tags = make_label("", "muted", size=9, wrap=True, ui=self._ui)
        self.community_detail_tags.setObjectName("communityDetailTags")
        right.addWidget(self.community_detail_tags)
        self.community_inputs_label = make_label("", "muted", size=9, wrap=True, ui=self._ui)
        self.community_inputs_label.setObjectName("communityInputsLabel")
        right.addWidget(self.community_inputs_label)
        self.community_code_edit = QPlainTextEdit()
        self.community_code_edit.setObjectName("communityCodePreview")
        self.community_code_edit.setReadOnly(True)
        self.community_code_edit.setFont(_theme.font(10, mono=True))
        self.community_code_edit.setMinimumHeight(210)
        self.community_code_edit.setStyleSheet("QPlainTextEdit#communityCodePreview { background: #F7F9FB; border: 1px solid #E1E6EC; border-radius: 3px; padding: 4px; }")
        right.addWidget(self.community_code_edit, 1)
        brow = QHBoxLayout()
        brow.setSpacing(7)
        self.community_add_btn = make_button("加入图表", variant="primary", tooltip="校验通过后把社区指标加入图表（source=community；ID 冲突自动后缀）", min_height=30)
        self.community_add_btn.setObjectName("communityAddBtn")
        self.community_add_btn.setEnabled(False)
        self.community_add_btn.clicked.connect(self._on_community_add)
        brow.addWidget(self.community_add_btn)
        self.community_copy_btn = make_button("复制代码", variant="tool", tooltip="复制当前社区指标代码（Pine / JSON）", min_height=30)
        self.community_copy_btn.setObjectName("communityCopyBtn")
        self.community_copy_btn.setEnabled(False)
        self.community_copy_btn.clicked.connect(self._on_community_copy)
        brow.addWidget(self.community_copy_btn)
        self.community_status_label = make_label("社区指标库：等待加载", "muted", size=9, wrap=True, ui=self._ui)
        self.community_status_label.setObjectName("communityStatusLabel")
        brow.addWidget(self.community_status_label, 1)
        right.addLayout(brow)
        body.addLayout(right, 1)
        v.addLayout(body, 1)
        tabs.addTab(page, "社区指标库")
        self.community_status_label.setText("社区指标库：等待加载")

    # ------------------------------------------------------------------ 关闭安全
    def reject(self) -> None:  # noqa: D401
        self._closing = True
        self._gen_token += 1
        super().reject()

    def accept(self) -> None:  # noqa: D401
        self._closing = True
        self._gen_token += 1
        super().accept()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._closing = True
        self._gen_token += 1
        try:
            super().closeEvent(event)
        except Exception:
            try:
                event.accept()
            except Exception:
                pass


def pvs_get(p: Dict[str, Any], key: str, default: str = "") -> str:
    try:
        return str(p.get(key) or default)
    except Exception:
        return default


def _soft_hex(color: Any, alpha: int) -> str:
    """十六进制 #RRGGBB → rgba()（QSS 用）；非法则返回原值。"""
    try:
        c = str(color).strip()
        if c.startswith("#") and len(c) == 7:
            r = int(c[1:3], 16); g = int(c[3:5], 16); b = int(c[5:7], 16)
            return "rgba(%d, %d, %d, %d)" % (r, g, b, alpha)
    except Exception:
        pass
    return str(color)


__all__ = [
    "AICustomIndicatorDialog",
    "LOCAL_EXAMPLES",
    "DESC_EXAMPLES",
    "basic_validate_spec",
    "sanitize_error",
    "unique_indicator_id",
]
