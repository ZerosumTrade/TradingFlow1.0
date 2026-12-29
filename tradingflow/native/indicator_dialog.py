"""指标设置对话框（shell v3）：主图 MA / EMA / BOLL、副图 MACD / RSI / KDJ / ATR、价格范围。

* 白底 MT5 风格，QDialog 约 620×640，内容可滚动；
* 打开时读取当前 ``ui.chart``；应用时校验参数 → 合并完整 chart 配置 →
  ``bridge.update_ui({"chart": chart_cfg})`` → ``chart.apply_ui_config(new_ui)``；
* 失败（校验/后端）用红色错误条提示，不关闭、不丢输入；
* 指标全部基于 K 线本地计算（OKX 公共 API 只提供 OHLCV；不请求第三方指标）。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .dialogs import _dialog_style, _footer_row, _header, _notice
from .widgets import hline, make_button, make_label, palette, repolish, to_float

# 内置默认值（“恢复默认”重置到这些值；仍需点应用才写入）
INDICATOR_DEFAULTS: Dict[str, Any] = {
    "show_ma": True,
    "ma_periods": [5, 10, 20],
    "show_ema": False,
    "ema_periods": [12, 26],
    "show_boll": False,
    "boll_period": 20,
    "boll_mult": 2.0,
    "sub_indicator": "macd",
    "rsi_period": 14,
    "macd_fast": 12,
    "macd_slow": 26,
    "macd_signal": 9,
    "kdj_period": 9,
    "kdj_k_period": 3,
    "kdj_d_period": 3,
    "atr_period": 14,
    "price_range_mode": "locked",
}

SUB_LABELS: Dict[str, str] = {
    "macd": "MACD",
    "rsi": "RSI",
    "kdj": "KDJ",
    "atr": "ATR",
    "cci": "CCI",
    "williams_r": "Williams %R",
    "roc": "ROC",
    "mfi": "MFI",
    "obv": "OBV",
    "adx": "ADX",
    "trix": "TRIX",
    "ao": "动量震荡 AO",
    "none": "无（仅主图叠加）",
}
SUB_ORDER = ("macd", "rsi", "kdj", "atr", "cci", "williams_r", "roc", "mfi", "obv", "adx", "trix", "ao", "none")

# v5.0：新增内置副图（无额外参数控件，固定标准默认参数；与 chart 最终 id 一致）
SUB_DEFAULTS_TEXT: Dict[str, str] = {
    "cci": "CCI(20)：顺势指标，默认周期 20；超买 +100 / 超卖 −100",
    "williams_r": "Williams %R(14)：默认周期 14；0 ~ −100（−20 / −80 超买超卖）",
    "roc": "ROC(12)：价格变动率（%），默认周期 12；0 轴上下",
    "mfi": "MFI(14)：资金流量指标，默认周期 14；0–100（20 / 80 超买超卖）",
    "obv": "OBV：能量潮（成交量累积），无参数",
    "adx": "ADX(14)：平均趋向指数，默认周期 14；趋势强度（≥25 较强）",
    "trix": "TRIX(12)：三重指数平滑变动率（%），默认周期 12；0 轴上下",
    "ao": "动量震荡 AO(5, 34)：Awesome Oscillator，默认 fast=5 / slow=34；0 轴上下",
}
SUB_SUMMARY_TEXT: Dict[str, str] = {
    "cci": "副图 CCI(20)",
    "williams_r": "副图 Williams %R(14)",
    "roc": "副图 ROC(12)",
    "mfi": "副图 MFI(14)",
    "obv": "副图 OBV",
    "adx": "副图 ADX(14)",
    "trix": "副图 TRIX(12)",
    "ao": "副图 动量震荡 AO(5,34)",
}

RANGE_LABELS: Dict[str, str] = {
    "locked": "锁定初始区间（推荐）",
    "all": "全部数据固定",
    "visible": "可见范围（旧行为）",
}

# 颜色示意（与图表指标默认配色顺序保持一致：蓝 / 橙 / 紫 / 青 / 玫红 / 绿 / 金 / 灰）
MA_COLORS: Tuple[Tuple[str, str], ...] = (
    ("蓝", "#1F6FD6"),
    ("橙", "#D98A1C"),
    ("紫", "#8C5BD6"),
    ("青", "#0891B2"),
    ("玫红", "#E11D48"),
    ("绿", "#16A34A"),
    ("金", "#B45309"),
    ("灰", "#64748B"),
)

MA_HINT = "1–8 个周期，2–200 整数；用逗号或空格分隔，如 5,10,20"
EMA_HINT = "1–8 个周期，2–200 整数；用逗号或空格分隔，如 12,26"
RANGE_HINTS: Dict[str, str] = {
    "locked": "锁定初始区间：按打开 / 重置时的默认可见窗口 K 线（含上下影线）锁定价格范围并留 8% 上下边距；平移 / 时间缩放不会改变 K 线纵向高度比例（推荐）。",
    "all": "全部数据固定：使用全部已加载 K 线（含上下影线）的最高 / 最低价作为固定价格范围；平移 / 时间缩放不会改变 K 线纵向高度比例，但历史极值会压缩近端 K 线。",
    "visible": "可见范围：只按当前可见 K 线重新计算价格范围（旧行为）；平移 / 时间缩放会改变 K 线纵向比例。",
}


def _parse_periods(text: str, label: str, example: str = "5,10,20") -> Tuple[Optional[List[int]], str]:
    """解析周期输入：逗号/空格（含全角）分隔，1–8 个互异整数，范围 2–200。"""
    raw = str(text or "").strip()
    if not raw:
        return None, "%s 周期不能为空（示例：%s）" % (label, example)
    parts = [p for p in re.split(r"[,，、;；\s]+", raw) if p]
    if not parts:
        return None, "%s 周期不能为空（示例：%s）" % (label, example)
    if len(parts) > 8:
        return None, "%s 最多 8 个周期（当前输入 %d 个）" % (label, len(parts))
    vals: List[int] = []
    for tok in parts:
        if not re.fullmatch(r"\d+", tok):
            return None, "%s 周期必须是整数：%r（示例：%s）" % (label, tok, example)
        v = int(tok)
        if v < 2 or v > 200:
            return None, "%s 周期 %d 超出范围（2–200）" % (label, v)
        if v not in vals:
            vals.append(v)
    if not vals:
        return None, "%s 周期不能为空（示例：%s）" % (label, example)
    return vals, ""


def _periods_text(value: Any, fallback: Tuple[int, ...]) -> str:
    if isinstance(value, (list, tuple)):
        nums: List[str] = []
        for item in value:
            try:
                nums.append(str(int(float(item))))
            except Exception:
                continue
        if nums:
            return ", ".join(nums[:8])
    elif value is not None and str(value).strip():
        return str(value)
    return ", ".join(str(x) for x in fallback)


def _clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        v = int(float(value))
    except Exception:
        return default
    return max(lo, min(hi, v))


def _clamp_float(value: Any, lo: float, hi: float, default: float) -> float:
    v = to_float(value, default)
    if v is None:
        return default
    return max(lo, min(hi, float(v)))


class IndicatorSettingsDialog(QDialog):
    """指标设置：校验 → 保存 ui.chart → 即时重绘；不关闭不丢输入。"""

    applied = Signal(dict)

    def __init__(
        self,
        bridge: Any,
        ui: Optional[Dict[str, Any]] = None,
        chart: Any = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._bridge = bridge
        self._ui: Dict[str, Any] = dict(ui or {})
        self._chart = chart
        self._busy = False
        self._apply_count = 0
        self._build_ui()
        self._load_controls(self._chart_cfg())
        self._sync_ai_custom_summary()

    # ------------------------------------------------------------------ 构建
    def _chart_cfg(self) -> Dict[str, Any]:
        cfg = self._ui.get("chart")
        return dict(cfg) if isinstance(cfg, dict) else {}

    def _card(self) -> QFrame:
        p = palette(self._ui)
        card = QFrame()
        card.setObjectName("indCard")
        card.setStyleSheet(
            "QFrame#indCard { background: %s; border: 1px solid %s; border-radius: 5px; }"
            % (p.get("panel", "#FFFFFF"), p.get("border_light", "#E1E6EC"))
        )
        return card

    def _section(self, title: str, desc: str = "") -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 0, 2, 0)
        v.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(make_label(title, "secondary", size=12, bold=True, ui=self._ui))
        row.addStretch(1)
        v.addLayout(row)
        if desc:
            v.addWidget(make_label(desc, "muted", size=10, wrap=True, ui=self._ui))
        return w

    @staticmethod
    def _spin(lo: int, hi: int, value: int, *, width: int = 78, suffix: str = "", tip: str = "") -> QSpinBox:
        sp = QSpinBox()
        sp.setRange(int(lo), int(hi))
        sp.setValue(int(value))
        sp.setFixedWidth(width)
        sp.setAlignment(Qt.AlignmentFlag.AlignRight)
        if suffix:
            sp.setSuffix(suffix)
        if tip:
            sp.setToolTip(tip)
        return sp

    def _build_ui(self) -> None:
        self.setWindowTitle("指标设置")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumSize(580, 560)
        self.resize(620, 640)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 14)
        root.setSpacing(8)
        root.addWidget(
            _header(
                "指标设置",
                "指标基于 K 线本地计算（OKX 公共 API 提供 OHLCV；不请求第三方指标）",
                "info",
                self._ui,
            )
        )
        scroll = QScrollArea()
        scroll.setObjectName("indScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea#indScroll { border: none; background: transparent; }")
        page = QWidget()
        page.setObjectName("indPage")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 10, 8)
        lay.setSpacing(12)

        # ---- 主图叠加
        lay.addWidget(self._section("主图叠加", "MA / EMA / BOLL 与 K 线绘制在同一主图；启用后即时生效（保存于 config/ui.json）"))
        card = self._card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 11, 14, 12)
        cl.setSpacing(7)

        # MA
        row = QHBoxLayout()
        row.setSpacing(8)
        self.ma_cb = QCheckBox("MA 均线")
        self.ma_cb.setObjectName("indMaCb")
        self.ma_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ma_edit = QLineEdit()
        self.ma_edit.setObjectName("indMaEdit")
        self.ma_edit.setFixedWidth(176)
        self.ma_edit.setPlaceholderText("5, 10, 20")
        self.ma_edit.setToolTip(MA_HINT)
        self.ma_edit.setFont(_theme_mono(self._ui))
        row.addWidget(self.ma_cb)
        row.addSpacing(14)
        row.addWidget(make_label("周期", "muted", size=10, ui=self._ui))
        row.addWidget(self.ma_edit)
        row.addWidget(make_label("如 5,10,20（逗号 / 空格）", "muted", size=9, ui=self._ui))
        row.addStretch(1)
        cl.addLayout(row)
        self.ma_swatch = make_label("", "muted", size=9, ui=self._ui)
        self.ma_swatch.setTextFormat(Qt.TextFormat.RichText)
        self.ma_swatch.setToolTip("均线颜色按周期顺序分配（最多 8 条），仅作示意；以图表实际绘制为准")
        cl.addWidget(self.ma_swatch)

        cl.addWidget(hline(card))

        # EMA
        row = QHBoxLayout()
        row.setSpacing(8)
        self.ema_cb = QCheckBox("EMA 指数均线")
        self.ema_cb.setObjectName("indEmaCb")
        self.ema_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ema_edit = QLineEdit()
        self.ema_edit.setObjectName("indEmaEdit")
        self.ema_edit.setFixedWidth(176)
        self.ema_edit.setPlaceholderText("12, 26")
        self.ema_edit.setToolTip(EMA_HINT)
        self.ema_edit.setFont(_theme_mono(self._ui))
        row.addWidget(self.ema_cb)
        row.addSpacing(14)
        row.addWidget(make_label("周期", "muted", size=10, ui=self._ui))
        row.addWidget(self.ema_edit)
        row.addWidget(make_label("如 12,26（逗号 / 空格）", "muted", size=9, ui=self._ui))
        row.addStretch(1)
        cl.addLayout(row)
        self.ema_swatch = make_label("", "muted", size=9, ui=self._ui)
        self.ema_swatch.setTextFormat(Qt.TextFormat.RichText)
        self.ema_swatch.setToolTip("EMA 颜色按周期顺序分配（最多 8 条），仅作示意")
        cl.addWidget(self.ema_swatch)

        cl.addWidget(hline(card))

        # BOLL
        row = QHBoxLayout()
        row.setSpacing(8)
        self.boll_cb = QCheckBox("BOLL 布林带")
        self.boll_cb.setObjectName("indBollCb")
        self.boll_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self.boll_period_spin = self._spin(5, 100, 20, width=76, suffix=" 周期", tip="BOLL 周期（5–100）")
        self.boll_mult_spin = QDoubleSpinBox()
        self.boll_mult_spin.setRange(0.5, 4.0)
        self.boll_mult_spin.setDecimals(1)
        self.boll_mult_spin.setSingleStep(0.1)
        self.boll_mult_spin.setValue(2.0)
        self.boll_mult_spin.setFixedWidth(96)
        self.boll_mult_spin.setSuffix(" 倍")
        self.boll_mult_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.boll_mult_spin.setToolTip("标准差倍数（0.5–4.0，步进 0.1）")
        row.addWidget(self.boll_cb)
        row.addSpacing(14)
        row.addWidget(make_label("周期", "muted", size=10, ui=self._ui))
        row.addWidget(self.boll_period_spin)
        row.addSpacing(6)
        row.addWidget(make_label("标准差倍数", "muted", size=10, ui=self._ui))
        row.addWidget(self.boll_mult_spin)
        row.addStretch(1)
        cl.addLayout(row)
        self.boll_swatch = make_label("", "muted", size=9, ui=self._ui)
        self.boll_swatch.setTextFormat(Qt.TextFormat.RichText)
        self.boll_swatch.setToolTip("BOLL 上轨 / 中轨 / 下轨颜色示意，以图表实际绘制为准")
        cl.addWidget(self.boll_swatch)
        lay.addWidget(card)

        # ---- 副图指标
        lay.addWidget(self._section("副图指标", "主图下方显示一个副图（默认 MACD）；参数按所选指标显示"))
        card2 = self._card()
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(14, 11, 14, 12)
        c2.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(make_label("副图指标", "secondary", size=11, ui=self._ui))
        self.sub_combo = QComboBox()
        self.sub_combo.setObjectName("indSubCombo")
        for key in SUB_ORDER:
            self.sub_combo.addItem(SUB_LABELS[key], key)
        self.sub_combo.setFixedWidth(190)
        self.sub_combo.setToolTip("选择副图指标：MACD / RSI / KDJ / ATR / 无")
        row.addWidget(self.sub_combo)
        row.addWidget(make_label("默认 MACD；切换后仅显示对应参数", "muted", size=9, ui=self._ui))
        row.addStretch(1)
        c2.addLayout(row)

        self.sub_stack = QStackedWidget()
        self.sub_stack.setObjectName("indSubStack")
        self.sub_stack.setMinimumHeight(74)

        # MACD page
        mp = QWidget()
        mg = QGridLayout(mp)
        mg.setContentsMargins(0, 2, 0, 0)
        mg.setHorizontalSpacing(8)
        mg.setVerticalSpacing(6)
        self.macd_fast_spin = self._spin(2, 100, 12, width=74, tip="MACD 快线周期（2–100）")
        self.macd_slow_spin = self._spin(3, 200, 26, width=74, tip="MACD 慢线周期（3–200，必须大于快线）")
        self.macd_signal_spin = self._spin(2, 50, 9, width=74, tip="MACD 信号线周期（2–50）")
        mg.addWidget(make_label("快线", "muted", size=10, ui=self._ui), 0, 0)
        mg.addWidget(self.macd_fast_spin, 0, 1)
        mg.addWidget(make_label("慢线", "muted", size=10, ui=self._ui), 0, 2)
        mg.addWidget(self.macd_slow_spin, 0, 3)
        mg.addWidget(make_label("信号线", "muted", size=10, ui=self._ui), 0, 4)
        mg.addWidget(self.macd_signal_spin, 0, 5)
        mg.addWidget(make_label("默认 12 / 26 / 9；要求 慢线 > 快线", "muted", size=9, ui=self._ui), 1, 0, 1, 6)
        mg.setColumnStretch(6, 1)
        self.sub_stack.addWidget(mp)  # 0 MACD

        # RSI page
        rp = QWidget()
        rl = QHBoxLayout(rp)
        rl.setContentsMargins(0, 2, 0, 0)
        rl.setSpacing(8)
        rl.addWidget(make_label("RSI 周期", "muted", size=10, ui=self._ui))
        self.rsi_period_spin = self._spin(2, 100, 14, width=74, tip="RSI 周期（2–100）")
        rl.addWidget(self.rsi_period_spin)
        rl.addWidget(make_label("默认 14；Wilder 平滑，本地计算", "muted", size=9, ui=self._ui))
        rl.addStretch(1)
        self.sub_stack.addWidget(rp)  # 1 RSI

        # KDJ page
        kp = QWidget()
        kg = QGridLayout(kp)
        kg.setContentsMargins(0, 2, 0, 0)
        kg.setHorizontalSpacing(8)
        kg.setVerticalSpacing(6)
        self.kdj_period_spin = self._spin(2, 100, 9, width=74, tip="KDJ RSV 周期（2–100）")
        self.kdj_k_spin = self._spin(2, 100, 3, width=74, tip="KDJ K 平滑周期（2–100）")
        self.kdj_d_spin = self._spin(2, 100, 3, width=74, tip="KDJ D 平滑周期（2–100）")
        kg.addWidget(make_label("RSV 周期", "muted", size=10, ui=self._ui), 0, 0)
        kg.addWidget(self.kdj_period_spin, 0, 1)
        kg.addWidget(make_label("K 平滑", "muted", size=10, ui=self._ui), 0, 2)
        kg.addWidget(self.kdj_k_spin, 0, 3)
        kg.addWidget(make_label("D 平滑", "muted", size=10, ui=self._ui), 0, 4)
        kg.addWidget(self.kdj_d_spin, 0, 5)
        kg.addWidget(make_label("默认 9 / 3 / 3；J = 3K − 2D", "muted", size=9, ui=self._ui), 1, 0, 1, 6)
        kg.setColumnStretch(6, 1)
        self.sub_stack.addWidget(kp)  # 2 KDJ

        # ATR page
        ap = QWidget()
        al = QHBoxLayout(ap)
        al.setContentsMargins(0, 2, 0, 0)
        al.setSpacing(8)
        al.addWidget(make_label("ATR 周期", "muted", size=10, ui=self._ui))
        self.atr_period_spin = self._spin(2, 100, 14, width=74, tip="ATR 周期（2–100）")
        al.addWidget(self.atr_period_spin)
        al.addWidget(make_label("默认 14；真实波幅均值，本地计算", "muted", size=9, ui=self._ui))
        al.addStretch(1)
        self.sub_stack.addWidget(ap)  # 3 ATR

        # v5.0：新增内置副图（固定标准参数，无额外控件）
        for _sub_key in ("cci", "williams_r", "roc", "mfi", "obv", "adx", "trix", "ao"):
            _sp = QWidget()
            _sl = QHBoxLayout(_sp)
            _sl.setContentsMargins(0, 2, 0, 0)
            _sl.setSpacing(8)
            _sl.addWidget(make_label(SUB_DEFAULTS_TEXT.get(_sub_key, SUB_LABELS.get(_sub_key, _sub_key)), "muted", size=10, wrap=True, ui=self._ui))
            _sl.addStretch(1)
            self.sub_stack.addWidget(_sp)

        # none page
        np_ = QWidget()
        nl = QHBoxLayout(np_)
        nl.setContentsMargins(0, 2, 0, 0)
        nl.addWidget(make_label("不显示副图指标，仅保留主图叠加与成交量/网格。", "muted", size=10, ui=self._ui))
        nl.addStretch(1)
        self.sub_stack.addWidget(np_)  # 4 none
        c2.addWidget(self.sub_stack)
        lay.addWidget(card2)

        # ---- 自定义指标中心（v5.0：AI + Pine/JSON + 社区指标库）
        lay.addWidget(
            self._section(
                "自定义指标",
                "Pine Script v6 / JSON 公式 / 社区指标库 / AI 生成；仅用于显示 / 研究参考，不参与策略",
            )
        )
        card_ai = self._card()
        cai = QVBoxLayout(card_ai)
        cai.setContentsMargins(14, 10, 14, 11)
        cai.setSpacing(6)
        ai_row = QHBoxLayout()
        ai_row.setSpacing(8)
        self.ai_custom_btn = make_button(
            "✨ 自定义指标中心…",
            variant="primary",
            tooltip="打开自定义指标中心：AI 生成 / 社区指标库 / Pine Script v6 与 JSON 公式编辑器 / 已添加列表",
            min_height=30,
        )
        self.ai_custom_btn.setObjectName("aiCustomIndicatorBtn")
        self.ai_custom_btn.clicked.connect(self._open_ai_custom_indicator)
        ai_row.addWidget(self.ai_custom_btn)
        self.community_btn = make_button(
            "🌐 社区指标库…",
            variant="tool",
            tooltip="打开社区指标库：搜索 / 分类 / 代码预览，一键加入图表（Pine Script v6 / JSON 公式）",
            min_height=30,
        )
        self.community_btn.setObjectName("communityIndicatorsBtn")
        self.community_btn.clicked.connect(lambda: self._open_ai_custom_indicator("community"))
        ai_row.addWidget(self.community_btn)
        self.pine_editor_btn = make_button(
            "</> Pine / JSON 自定义…",
            variant="tool",
            tooltip="打开 Pine Script v6 / JSON 公式编辑器：模板、校验、从文件导入、加入图表",
            min_height=30,
        )
        self.pine_editor_btn.setObjectName("pineJsonEditorBtn")
        self.pine_editor_btn.clicked.connect(lambda: self._open_ai_custom_indicator("editor"))
        ai_row.addWidget(self.pine_editor_btn)
        ai_row.addStretch(1)
        cai.addLayout(ai_row)
        self.ai_custom_summary = make_label("已添加 0（0 启用）", "muted", size=10, wrap=True, ui=self._ui)
        cai.addWidget(self.ai_custom_summary)
        cai.addWidget(
            make_label(
                "支持 Pine Script v6（含 UDT / 数组 / 用户函数 / 循环 / switch / 图表绘图对象：标签 / 方框 / 线段 / 表格 / 背景色 / 形状标记）、JSON 公式、社区指标库与 AI 生成；也可使用本地示例（非 AI 生成）体验。"
                "AI 生成需在 设置 → 智能体 API 配置 AI API Key；未配置时可用本地演示 / 本地示例（均非 AI 生成）。"
                "编写指引：docs/CUSTOM_INDICATORS_GUIDE.md（帮助 → 自定义指标）。"
                "自定义指标仅用于显示 / 研究参考，不参与策略、回测或下单。",
                "muted",
                size=10,
                wrap=True,
                ui=self._ui,
            )
        )
        lay.addWidget(card_ai)

        # ---- 价格范围
        lay.addWidget(self._section("价格范围（Y 轴）", "决定 K 线纵向高度的计算方式；与指标叠加互不影响"))
        card3 = self._card()
        c3 = QVBoxLayout(card3)
        c3.setContentsMargins(14, 11, 14, 12)
        c3.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(make_label("价格范围", "secondary", size=11, ui=self._ui))
        self.range_combo = QComboBox()
        self.range_combo.setObjectName("indRangeCombo")
        for key in ("locked", "all", "visible"):
            self.range_combo.addItem(RANGE_LABELS[key], key)
        self.range_combo.setMinimumWidth(360)
        self.range_combo.setToolTip("锁定初始区间（推荐）：按默认可见窗口锁定价格范围，平移/时间缩放不改变 K 线纵向比例；另有 全部数据固定 / 可见范围（旧行为）")
        row.addWidget(self.range_combo)
        row.addStretch(1)
        c3.addLayout(row)
        self.range_hint = make_label(RANGE_HINTS["locked"], "muted", size=10, wrap=True, ui=self._ui)
        c3.addWidget(self.range_hint)
        lay.addWidget(card3)

        lay.addWidget(
            _notice(
                "指标基于 K 线本地计算（OKX 公共 API 提供 OHLCV；不请求第三方指标）。"
                "应用后写入 config/ui.json 的 chart 段并即时重绘；再次打开本窗口会读取已保存的实际值。",
                "info",
                title="计算与保存",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        scroll.setWidget(page)
        root.addWidget(scroll, 1)

        self.error_label = QLabel("")
        self.error_label.setObjectName("indicatorError")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error_label.setStyleSheet(
            "QLabel#indicatorError { color: #B91C1C; background: #FDECEC; border: 1px solid #F3B4B4;"
            " border-radius: 3px; padding: 6px 8px; font-size: 10px; }"
        )
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)
        self.status_label = make_label("", "up", size=10, wrap=True, selectable=True, ui=self._ui)
        self.status_label.setObjectName("indicatorStatus")
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)

        bottom = _footer_row()
        self.reset_btn = make_button("恢复默认", tooltip="把指标控件重置为内置默认值（需点击「应用」才会写入）")
        self.reset_btn.setObjectName("indResetBtn")
        self.reset_btn.clicked.connect(self._on_reset)
        bottom.addWidget(self.reset_btn)
        bottom.addStretch(1)
        self.cancel_btn = make_button("取消")
        self.cancel_btn.setObjectName("indCancelBtn")
        self.cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(self.cancel_btn)
        self.apply_btn = make_button("应用", tooltip="校验 → 保存 ui.chart → 即时重绘（窗口保持打开）")
        self.apply_btn.setObjectName("indApplyBtn")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.clicked.connect(lambda: self._on_apply(close=False))
        bottom.addWidget(self.apply_btn)
        self.apply_close_btn = make_button("应用并关闭", variant="primary", tooltip="应用并保存指标设置后关闭")
        self.apply_close_btn.setObjectName("indApplyCloseBtn")
        self.apply_close_btn.setDefault(True)
        self.apply_close_btn.clicked.connect(lambda: self._on_apply(close=True))
        bottom.addWidget(self.apply_close_btn)
        root.addLayout(bottom)

        # 信号
        for cb, edit in ((self.ma_cb, self.ma_edit), (self.ema_cb, self.ema_edit)):
            cb.toggled.connect(self._sync_enabled)
            edit.textChanged.connect(self._refresh_swatches)
            edit.textEdited.connect(self._clear_feedback)
        self.boll_cb.toggled.connect(self._sync_enabled)
        self.boll_period_spin.valueChanged.connect(self._refresh_swatches)
        self.boll_mult_spin.valueChanged.connect(self._refresh_swatches)
        self.sub_combo.currentIndexChanged.connect(self._on_sub_changed)
        self.range_combo.currentIndexChanged.connect(self._on_range_changed)
        self.range_combo.currentIndexChanged.connect(self._clear_feedback)
        for sp in (self.macd_fast_spin, self.macd_slow_spin, self.macd_signal_spin, self.rsi_period_spin, self.kdj_period_spin, self.kdj_k_spin, self.kdj_d_spin, self.atr_period_spin):
            sp.valueChanged.connect(self._clear_feedback)

    # ------------------------------------------------------------------ 状态 / 装载
    def _sync_enabled(self, *_args: Any) -> None:
        self.ma_edit.setEnabled(self.ma_cb.isChecked())
        self.ema_edit.setEnabled(self.ema_cb.isChecked())
        self.boll_period_spin.setEnabled(self.boll_cb.isChecked())
        self.boll_mult_spin.setEnabled(self.boll_cb.isChecked())
        self._refresh_swatches()

    def _refresh_swatches(self, *_args: Any) -> None:
        def chip(idx: int, label: str) -> str:
            name, color = MA_COLORS[idx % len(MA_COLORS)]
            return "<span style='color:%s'>●</span> <span style='color:%s'>%s</span>" % (color, color, label)

        for label_name, cb, edit, sw in (
            ("MA", self.ma_cb, self.ma_edit, self.ma_swatch),
            ("EMA", self.ema_cb, self.ema_edit, self.ema_swatch),
        ):
            vals, err = _parse_periods(edit.text(), label_name)
            if err:
                sw.setText("颜色顺序示意：" + "　".join(chip(i, name) for i, (name, _c) in enumerate(MA_COLORS[:4])))
            else:
                parts = [chip(i, "%s %d" % (label_name, v)) for i, v in enumerate(vals)]
                sw.setText("颜色示意：" + "　".join(parts) + ("　（已关闭）" if not cb.isChecked() else ""))
        self.boll_swatch.setText(
            "颜色示意：<span style='color:#8B5CF6'>● 上轨</span>　<span style='color:#F59E0B'>● 中轨</span>　"
            "<span style='color:#8B5CF6'>● 下轨</span>（虚线）" + ("　（已关闭）" if not self.boll_cb.isChecked() else "")
        )

    def _on_sub_changed(self, *_args: Any) -> None:
        key = str(self.sub_combo.currentData() or "macd")
        idx = SUB_ORDER.index(key) if key in SUB_ORDER else 0
        self.sub_stack.setCurrentIndex(idx)

    def _on_range_changed(self, *_args: Any) -> None:
        key = str(self.range_combo.currentData() or "all")
        self.range_hint.setText(RANGE_HINTS.get(key, RANGE_HINTS["locked"]))

    def _load_controls(self, cfg: Dict[str, Any]) -> None:
        d = INDICATOR_DEFAULTS
        self.ma_cb.setChecked(bool(cfg.get("show_ma", d["show_ma"])))
        self.ma_edit.setText(_periods_text(cfg.get("ma_periods"), tuple(d["ma_periods"])))
        self.ema_cb.setChecked(bool(cfg.get("show_ema", d["show_ema"])))
        self.ema_edit.setText(_periods_text(cfg.get("ema_periods"), tuple(d["ema_periods"])))
        self.boll_cb.setChecked(bool(cfg.get("show_boll", d["show_boll"])))
        self.boll_period_spin.setValue(_clamp_int(cfg.get("boll_period"), 5, 100, int(d["boll_period"])))
        self.boll_mult_spin.setValue(_clamp_float(cfg.get("boll_mult"), 0.5, 4.0, float(d["boll_mult"])))
        sub = str(cfg.get("sub_indicator") or d["sub_indicator"]).lower()
        if sub not in SUB_ORDER:
            sub = str(d["sub_indicator"])
        self.sub_combo.setCurrentIndex(max(0, self.sub_combo.findData(sub)))
        self.rsi_period_spin.setValue(_clamp_int(cfg.get("rsi_period"), 2, 100, int(d["rsi_period"])))
        self.macd_fast_spin.setValue(_clamp_int(cfg.get("macd_fast"), 2, 100, int(d["macd_fast"])))
        self.macd_slow_spin.setValue(_clamp_int(cfg.get("macd_slow"), 3, 200, int(d["macd_slow"])))
        self.macd_signal_spin.setValue(_clamp_int(cfg.get("macd_signal"), 2, 50, int(d["macd_signal"])))
        self.kdj_period_spin.setValue(_clamp_int(cfg.get("kdj_period"), 2, 100, int(d["kdj_period"])))
        self.kdj_k_spin.setValue(_clamp_int(cfg.get("kdj_k_period"), 2, 100, int(d["kdj_k_period"])))
        self.kdj_d_spin.setValue(_clamp_int(cfg.get("kdj_d_period"), 2, 100, int(d["kdj_d_period"])))
        self.atr_period_spin.setValue(_clamp_int(cfg.get("atr_period"), 2, 100, int(d["atr_period"])))
        rng = str(cfg.get("price_range_mode") or d["price_range_mode"]).lower()
        self.range_combo.setCurrentIndex(max(0, self.range_combo.findData(rng if rng in ("locked", "all", "visible") else "locked")))
        self._on_sub_changed()
        self._on_range_changed()
        self._sync_enabled()

    # ------------------------------------------------------------------ 校验 / 应用
    def build_patch(self) -> Tuple[Optional[Dict[str, Any]], str]:
        """校验控件并生成 chart patch；非法返回 (None, 错误文案)。"""
        ma, err = _parse_periods(self.ma_edit.text(), "MA")
        if err:
            return None, err
        ema, err = _parse_periods(self.ema_edit.text(), "EMA", "12,26")
        if err:
            return None, err
        sub = str(self.sub_combo.currentData() or "macd")
        if sub not in SUB_ORDER:
            return None, "副图指标选择无效：%r" % sub
        fast = int(self.macd_fast_spin.value())
        slow = int(self.macd_slow_spin.value())
        if not (slow > fast):
            return None, "MACD 慢线周期需大于快线周期（当前 快线=%d，慢线=%d）" % (fast, slow)
        rng = str(self.range_combo.currentData() or "locked")
        if rng not in ("locked", "all", "visible"):
            return None, "价格范围选择无效：%r" % rng
        patch: Dict[str, Any] = {
            "show_ma": bool(self.ma_cb.isChecked()),
            "ma_periods": list(ma),
            "show_ema": bool(self.ema_cb.isChecked()),
            "ema_periods": list(ema),
            "show_boll": bool(self.boll_cb.isChecked()),
            "boll_period": int(self.boll_period_spin.value()),
            "boll_mult": round(float(self.boll_mult_spin.value()), 1),
            "sub_indicator": sub,
            "rsi_period": int(self.rsi_period_spin.value()),
            "macd_fast": fast,
            "macd_slow": slow,
            "macd_signal": int(self.macd_signal_spin.value()),
            "kdj_period": int(self.kdj_period_spin.value()),
            "kdj_k_period": int(self.kdj_k_spin.value()),
            "kdj_d_period": int(self.kdj_d_spin.value()),
            "atr_period": int(self.atr_period_spin.value()),
            "price_range_mode": rng,
        }
        return patch, ""

    def _set_error(self, message: str) -> None:
        self.error_label.setText(str(message or ""))
        self.error_label.setVisible(bool(message))
        if message:
            self.status_label.setVisible(False)

    def _set_status(self, message: str, tone: str = "up") -> None:
        self.status_label.setText(str(message or ""))
        try:
            self.status_label.setProperty("role", tone)
            repolish(self.status_label)
        except Exception:
            pass
        self.status_label.setVisible(bool(message))

    def _clear_feedback(self, *_args: Any) -> None:
        if self.error_label.isVisible():
            self.error_label.setVisible(False)
            self.error_label.setText("")

    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        for b in (self.apply_btn, self.apply_close_btn, self.reset_btn, self.cancel_btn):
            b.setEnabled(not busy)
        self.apply_btn.setText("应用中…" if busy else "应用")
        self.apply_close_btn.setText("应用中…" if busy else "应用并关闭")

    def _summary_from_patch(self, patch: Dict[str, Any]) -> str:
        parts = []
        parts.append(("MA %s" % "/".join(str(x) for x in patch["ma_periods"])) if patch["show_ma"] else "MA 关闭")
        parts.append(("EMA %s" % "/".join(str(x) for x in patch["ema_periods"])) if patch["show_ema"] else "EMA 关闭")
        parts.append(("BOLL %d×%.1f" % (patch["boll_period"], patch["boll_mult"])) if patch["show_boll"] else "BOLL 关闭")
        sub = patch["sub_indicator"]
        if sub == "macd":
            parts.append("副图 MACD %d/%d/%d" % (patch["macd_fast"], patch["macd_slow"], patch["macd_signal"]))
        elif sub == "rsi":
            parts.append("副图 RSI %d" % patch["rsi_period"])
        elif sub == "kdj":
            parts.append("副图 KDJ %d/%d/%d" % (patch["kdj_period"], patch["kdj_k_period"], patch["kdj_d_period"]))
        elif sub == "atr":
            parts.append("副图 ATR %d" % patch["atr_period"])
        elif sub in SUB_SUMMARY_TEXT:
            parts.append(SUB_SUMMARY_TEXT[sub])
        else:
            parts.append("副图 无")
        parts.append(
            {
                "locked": "价格范围 锁定初始区间",
                "all": "价格范围 全部数据固定",
                "visible": "价格范围 可见范围",
            }.get(str(patch["price_range_mode"]), "价格范围 锁定初始区间")
        )
        return " · ".join(parts)

    def summary(self) -> str:
        patch, err = self.build_patch()
        if patch is None:
            return err
        return self._summary_from_patch(patch)

    def _on_apply(self, close: bool = False) -> bool:
        if self._busy:
            return False
        self._clear_feedback()
        patch, err = self.build_patch()
        if patch is None:
            self._set_error(err)
            return False
        old_chart = dict(self._ui.get("chart") or {})
        chart_cfg = dict(old_chart)
        chart_cfg.update(patch)
        new_ui: Dict[str, Any]
        self._set_busy(True)
        try:
            try:
                raw = self.bridge.update_ui({"chart": chart_cfg})
            except Exception as exc:
                self._set_error("保存失败：%s（设置未写入，请检查后重试）" % (str(exc) or "未知错误"))
                return False
            if isinstance(raw, dict) and raw:
                merged = dict(self._ui)
                merged.update(raw)
                ch = dict(merged.get("chart") or {})
                ch.update(chart_cfg)
                merged["chart"] = ch
                new_ui = merged
            else:
                new_ui = dict(self._ui)
                new_ui["chart"] = chart_cfg
            self._ui = dict(new_ui)
            self._set_error("")
            if self._chart is not None:
                try:
                    self._chart.apply_ui_config(self._ui)
                except Exception as exc:
                    self._set_error("已保存，但应用到图表失败：%s" % (str(exc) or "未知错误"))
                    try:
                        self.applied.emit(dict(self._ui))
                    except Exception:
                        pass
                    return False
            self._apply_count += 1
            self._set_status("已应用并保存：" + self._summary_from_patch(patch), "up")
            try:
                self.applied.emit(dict(self._ui))
            except Exception:
                pass
            if close:
                self.accept()
            return True
        finally:
            self._set_busy(False)

    # ------------------------------------------------------------------ AI 自定义指标（v4）
    def _custom_specs(self) -> List[Dict[str, Any]]:
        ch = self._ui.get("chart") if isinstance(self._ui.get("chart"), dict) else {}
        arr = ch.get("custom_indicators") if isinstance(ch.get("custom_indicators"), list) else []
        return [s for s in arr if isinstance(s, dict)]

    def _sync_ai_custom_summary(self) -> None:
        if not hasattr(self, "ai_custom_summary"):
            return
        specs = self._custom_specs()
        n = len(specs)
        enabled_n = sum(1 for s in specs if bool(s.get("enabled", True)))
        if n:
            text = "已添加 %d（%d 启用）" % (n, enabled_n)
            names = "、".join(str(s.get("name") or s.get("id") or "未命名") for s in specs[:6])
            tip = "已添加 %d（%d 启用）：%s%s\n点击按钮打开自定义指标中心（社区指标库 / Pine · JSON 编辑器 / AI 生成 / 启用停用删除）" % (
                n,
                enabled_n,
                names,
                "…" if n > 6 else "",
            )
        else:
            text = "尚未添加自定义指标（社区 / Pine · JSON / AI 生成 / 本地示例均可）"
            tip = "点击「✨ 自定义指标中心…」打开社区指标库、Pine Script v6 / JSON 编辑器，或用自然语言 AI 生成；仅用于显示 / 研究参考，不参与策略"
        self.ai_custom_summary.setText(text)
        self.ai_custom_summary.setToolTip(tip)
        if hasattr(self, "ai_custom_btn"):
            self.ai_custom_btn.setToolTip(
                "打开自定义指标中心：社区指标库 / Pine Script v6 · JSON 编辑器 / AI 生成 / 本地示例（非 AI）。\n" + tip
            )

    def _open_ai_custom_indicator(self, tab: Any = "ai") -> None:
        if self._busy:
            return
        if not isinstance(tab, str) or tab not in ("ai", "community", "editor"):
            tab = "ai"
        try:
            from .ai_indicator_dialog import AICustomIndicatorDialog
        except Exception as exc:
            self._set_error("无法加载自定义指标中心：%s" % exc)
            return
        try:
            try:
                dlg = AICustomIndicatorDialog(self._bridge, self._ui, self._chart, self, start_tab=tab)
            except TypeError:
                dlg = AICustomIndicatorDialog(self._bridge, self._ui, self._chart, self)
        except Exception as exc:
            self._set_error("无法打开自定义指标中心：%s" % exc)
            return
        try:
            dlg.changed.connect(self._on_ai_custom_changed)
        except Exception:
            pass
        try:
            dlg.exec()
        finally:
            try:
                if isinstance(dlg._ui, dict):
                    self._ui = dict(dlg._ui)
                self._sync_ai_custom_summary()
                # 即使 AI 对话框内没有发生变化，也 emit 一次保证主窗 ui 不落后（幂等）
                self.applied.emit(dict(self._ui))
            except Exception:
                pass

    def _on_ai_custom_changed(self, new_ui: Any) -> None:
        if isinstance(new_ui, dict) and new_ui:
            self._ui = dict(new_ui)
        self._sync_ai_custom_summary()
        try:
            self.applied.emit(dict(self._ui))
        except Exception:
            pass

    def _on_reset(self) -> None:
        self._clear_feedback()
        self._load_controls(dict(INDICATOR_DEFAULTS))
        self._set_error("")
        self._set_status("已恢复内置默认值（MA 5/10/20 · EMA 12/26 关闭 · BOLL 20×2.0 关闭 · 副图 MACD · 价格范围 锁定初始区间）；点击「应用」或「应用并关闭」后才会写入。", "muted")

    def accept(self) -> None:  # noqa: D401
        super().accept()


def _theme_mono(ui: Optional[Dict[str, Any]]):
    from .theme import font

    return font(11, False, True, ui)


__all__ = ["IndicatorSettingsDialog", "INDICATOR_DEFAULTS", "SUB_LABELS", "RANGE_LABELS"]
