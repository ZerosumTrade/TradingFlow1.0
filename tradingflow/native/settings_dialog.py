"""原生终端设置对话框：图表 / 交易 / 交易所 API / 智能体 API / 数据与路径 / 热键 / 风险 / 关于。

从 ``dialogs.py`` 拆出；仅依赖 ``dialog_common``、``risk_settings`` 与业务模块，
不反向导入 ``dialogs``，避免循环依赖。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .bridge import error_text, run_async
from ..risk import OKX_ORDER_LIMITS, RISK_PARAM_SPECS
from .dialog_common import (
    ConfirmDialog,
    _dialog_geometry,
    _dialog_style,
    _footer_row,
    _header,
    _info_grid,
    _notice,
    _set_error_label,
)
from .risk_settings import RiskSlider
from .theme import font
from .widgets import (
    BrandMark,
    env_state,
    fmt_num,
    hline,
    make_badge,
    make_button,
    make_label,
    palette,
    repolish,
    shorten,
    to_float,
)


# ---------------------------------------------------------------------------
# 设置
# ---------------------------------------------------------------------------
HOTKEY_META: List[Tuple[str, str, str]] = [
    ("reset_view", "重置图表视图", "恢复默认缩放、平移与纵向偏移，回到最新行情"),
    ("refresh", "刷新数据", "刷新快照、K 线、当前 dock 页与自选缩略图"),
    ("open_studio", "打开策略工坊", "编辑因子、信号逻辑、方案并保存/回测"),
    ("toggle_depth", "切换深度图", "在主图 K 线与实时深度图之间切换"),
    ("open_settings", "打开设置", "图表、交易、热键、数据路径与风险配置"),
    ("help", "打开帮助", "快捷键、使用提示与风险提示"),
]


class SettingsDialog(QDialog):
    """设置：图表叠加 / 交易 / 交易所 API / 智能体 API / 数据与路径 / 热键 / 风险 / 关于。"""

    saved = Signal(dict)
    exitRequested = Signal()
    riskReset = Signal(dict)
    riskSaved = Signal(dict)
    exchangeSaved = Signal(dict)
    aiSaved = Signal(dict)

    def __init__(
        self,
        bridge: Any,
        ui: Optional[Dict[str, Any]] = None,
        bootstrap: Optional[Dict[str, Any]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
        initial_page: int = 0,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = dict(ui or {})
        self._boot = bootstrap or {}
        self._snap = snapshot or {}
        self._busy = False
        self._risk_busy = False
        self._ex_busy = False
        self._ai_busy = False
        self._ex_load_error = ""
        self._ai_load_error = ""
        self._ui_saved = False
        self._reset_payload: Optional[Dict[str, Any]] = None
        self._ex_settings: Dict[str, Any] = self._read_exchange_settings()
        self._ai_settings: Dict[str, Any] = self._read_ai_settings()
        # ---- v5.2 可编辑风控设置（后端为权威；支持热更新 + 锁定）
        self._risk_saving = False
        self._risk_syncing = False
        self._risk_locked = False
        self._risk_settings: Dict[str, Any] = {}
        self._risk_specs: List[Dict[str, Any]] = [dict(x) for x in RISK_PARAM_SPECS]
        self._risk_okx: Dict[str, Any] = dict(OKX_ORDER_LIMITS)
        self._risk_controls: Dict[str, Dict[str, Any]] = {}
        self._risk_load_error = ""
        self._init_risk_settings_data()
        p = palette(self._ui)
        self._p = p

        self.setWindowTitle("设置")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        width, height, min_w, min_h = _dialog_geometry(860, 640, 820, 560)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self.setStyleSheet(
            _dialog_style(
                self._ui,
                """
QListWidget { background: %(panel_alt)s; border: 1px solid %(border_light)s; border-radius: 3px; padding: 4px; outline: 0; }
QListWidget::item { padding: 9px 10px; border-radius: 3px; color: %(text_secondary)s; }
QListWidget::item:hover { background: %(hover)s; }
QListWidget::item:selected { background: %(accent_soft)s; color: %(accent)s; font-weight: 700; }
QScrollArea { background: transparent; border: none; }
QTextBrowser { background: %(panel)s; border: none; }
""" % p,
            )
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(11)
        root.addWidget(_header("设置", "MT5 Light 终端配置：修改后即时应用到主图，并保存至本地 UI 配置。", None, self._ui))
        body = QHBoxLayout()
        body.setSpacing(14)
        self.nav = QListWidget()
        self.nav.setFixedWidth(152)
        self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for title in ("图表", "交易", "交易所 API", "智能体 API", "数据与路径", "热键", "风险提示", "关于"):
            item = QListWidgetItem(title)
            self.nav.addItem(item)
        self.nav.setCurrentRow(0)
        body.addWidget(self.nav, 0)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._wrap_page(self._build_chart_page()))
        self.stack.addWidget(self._wrap_page(self._build_trade_page()))
        self.stack.addWidget(self._wrap_page(self._build_exchange_page()))
        self.stack.addWidget(self._wrap_page(self._build_ai_page()))
        self.stack.addWidget(self._wrap_page(self._build_data_page()))
        self.stack.addWidget(self._wrap_page(self._build_hotkeys_page()))
        self.stack.addWidget(self._wrap_page(self._build_risk_page()))
        self.stack.addWidget(self._wrap_page(self._build_about_page()))
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        try:
            self.nav.setCurrentRow(max(0, min(self.stack.count() - 1, int(initial_page or 0))))
        except Exception:
            pass
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        self.error_label = make_label("", "down", size=11, wrap=True, selectable=True, ui=self._ui)
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)
        root.addWidget(hline(self))
        self.exit_btn = make_button("退出程序", variant="danger", tooltip="停止引擎并退出 TradingFlow")
        self.exit_btn.clicked.connect(self._on_exit)
        row = _footer_row(left=self.exit_btn)
        self.cancel_btn = make_button("取消")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = make_button("保存并应用", variant="primary", min_height=30)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        root.addLayout(row)

    # ------------------------------------------------------------------ 页面容器
    def _wrap_page(self, page: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sa.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sa.setWidget(page)
        return sa

    @staticmethod
    def _section(title: str, desc: str = "", ui: Optional[Dict[str, Any]] = None) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(make_label(title, "h2", size=12, bold=True, ui=ui))
        if desc:
            desc_lb = make_label(desc, "muted", size=10, ui=ui)
            desc_lb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            desc_lb.setMinimumWidth(0)
            desc_lb.setToolTip(desc)
            head.addWidget(desc_lb, 1)
        head.addStretch(1)
        lay.addLayout(head)
        return w

    def _card(self) -> QFrame:
        f = QFrame()
        f.setProperty("role", "card")
        return f

    # ------------------------------------------------------------------ 图表
    def _build_chart_page(self) -> QWidget:
        cfg = self._ui.get("chart") if isinstance(self._ui.get("chart"), dict) else {}
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(12)
        lay.addWidget(self._section("主图叠加", "即时应用到主图，无需重启", self._ui))

        card = self._card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 11, 14, 12)
        cl.setSpacing(9)
        self.show_ma_cb = QCheckBox("均线 MA（%s）" % " / ".join(str(x) for x in (cfg.get("ma_periods") or [5, 10, 20])))
        self.show_volume_cb = QCheckBox("成交量副图")
        self.volume_overlay_cb = QCheckBox("成交量叠加主图（50% 不透明）")
        self.show_grid_cb = QCheckBox("浅灰虚线网格")
        self.fullscreen_reminder_cb = QCheckBox("进入全屏模式时显示 F2 操作提醒")
        self.show_ma_cb.setChecked(bool(cfg.get("show_ma", True)))
        self.show_volume_cb.setChecked(bool(cfg.get("show_volume", True)))
        self.volume_overlay_cb.setChecked(bool(cfg.get("volume_overlay", False)))
        self.show_grid_cb.setChecked(bool(cfg.get("show_grid", True)))
        self.fullscreen_reminder_cb.setChecked(bool(cfg.get("fullscreen_reminder", True)))
        for cb in (self.show_ma_cb, self.show_volume_cb, self.volume_overlay_cb, self.show_grid_cb, self.fullscreen_reminder_cb):
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cl.addWidget(cb)
        cl.addWidget(hline(card))
        cl.addWidget(
            make_label(
                    "滚轮：缩放时间跨度　·　价格轴上滚轮：调 K 线高度　·　Shift+滚轮：调蜡烛实体宽度　·　拖拽：平移时间与价格　·　双击或 R：重置视图",
                "muted",
                size=10,
                wrap=True,
                ui=self._ui,
            )
        )
        lay.addWidget(card)

        card2 = self._card()
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(14, 11, 14, 12)
        c2.setSpacing(6)
        c2.addWidget(make_label("图表显示约定", "secondary", size=11, bold=True, ui=self._ui))
        c2.addWidget(
            make_label(
                "白色画布 + 浅灰虚线网格，绿涨红跌，实时最新价线与回测标记。深度图模式使用 OKX 实时盘口 / PAPER 模拟盘口 / 回测合成盘口，并在图内标注来源。",
                "muted",
                size=10,
                wrap=True,
                ui=self._ui,
            )
        )
        c2.addWidget(
            make_label(
                "指标与价格范围：点击 K 线画布右上角「⚙ 指标」按钮，设置 MA / EMA / BOLL 主图叠加与副图 MACD（默认）/ RSI / KDJ / ATR 参数，以及价格范围（锁定初始区间（推荐）/ 全部数据固定 / 可见范围（旧行为））。"
                "指标全部基于 K 线本地计算（OKX 公共 API 仅提供 OHLCV；不请求第三方指标）。鼠标悬停 K 线时左上角显示 OHLC；未完成 K 线不显示收盘价（标注「未完成 / 形成中」）。",
                "muted",
                size=10,
                wrap=True,
                ui=self._ui,
            )
        )
        c2.addWidget(
            make_label(
                "自定义指标中心：指标设置 →「✨ 自定义指标中心…」（或「🌐 社区指标库…」「</> Pine / JSON 自定义…」）。"
                "支持 Pine Script v6（含 UDT / 数组 / 用户函数 / 循环 / switch / 图表绘图对象：标签 / 方框 / 线段 / 表格 / 背景色 / 形状标记）、JSON 公式、社区指标库（搜索/分类/代码预览/一键加入）与 AI 自定义指标（AI 生成需先在 设置 → 智能体 API 配置 AI API Key；"
                "未配置时也可用「本地演示生成（非 AI）」或本地示例（非 AI 生成）体验）。"
                "编写指引：docs/CUSTOM_INDICATORS_GUIDE.md。自定义指标仅用于显示 / 研究参考，不参与策略、回测或下单。",
                "muted",
                size=10,
                wrap=True,
                ui=self._ui,
            )
        )
        c2.addWidget(make_label("默认周期：%s　·　历史 K 线：%s 根" % (cfg.get("default_timeframe", "15m"), cfg.get("history_bars", 420)), "muted", size=10, ui=self._ui))
        lay.addWidget(card2)
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------ 交易
    def _build_trade_page(self) -> QWidget:
        cfg = self._ui.get("order") if isinstance(self._ui.get("order"), dict) else {}
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(12)
        lay.addWidget(self._section("下单安全", "所有开仓与平仓委托均强制二次确认", self._ui))

        card = self._card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 11, 14, 12)
        cl.setSpacing(8)
        self.confirm_cb = QCheckBox("下单前二次确认（强制开启，不可关闭）")
        self.confirm_cb.setChecked(True)
        self.confirm_cb.setEnabled(False)
        cl.addWidget(self.confirm_cb)
        cl.addWidget(
            make_label(
                "安全约束：每笔市价/限价、开仓/平仓委托都会弹出确认框，展示方向、手数、价格、预估名义/保证金/手续费与交易环境；真实资金环境以红色警告标识。",
                "muted",
                size=10,
                wrap=True,
                ui=self._ui,
            )
        )
        lay.addWidget(card)

        card2 = self._card()
        form = QFormLayout(card2)
        form.setContentsMargins(14, 11, 14, 12)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.default_lots_spin = QDoubleSpinBox()
        self.default_lots_spin.setRange(0.01, 10000.0)
        self.default_lots_spin.setDecimals(2)
        self.default_lots_spin.setSingleStep(0.01)
        self.default_lots_spin.setValue(float(to_float(cfg.get("default_lots"), 1.0) or 1.0))
        self.default_lots_spin.setFixedWidth(120)
        self.default_lots_spin.setToolTip("新开下单票的默认手数（仍会按品种 min_lots / lot_step / max_lots 校正）")
        form.addRow("默认手数（手）", self.default_lots_spin)
        self.default_type_combo = QComboBox()
        self.default_type_combo.addItem("市价单", "market")
        self.default_type_combo.addItem("限价单", "limit")
        idx = self.default_type_combo.findData(str(cfg.get("default_order_type") or "market"))
        self.default_type_combo.setCurrentIndex(max(0, idx))
        self.default_type_combo.setFixedWidth(140)
        form.addRow("默认订单类型", self.default_type_combo)
        quick = cfg.get("quick_lots") or [0.5, 1, 2, 5]
        form.addRow("快捷手数", make_label(" / ".join(str(x) for x in quick), "secondary", size=11, mono=True, ui=self._ui))
        lay.addWidget(card2)

        lay.addWidget(
            _notice(
                "实盘总开关未武装（未 armed）时：开仓按钮禁用，平仓仍可提交（需二次确认）。切回测模式会解除武装并停止自动交易，已有持仓不受影响；切回实盘后总开关恒为关闭。",
                "info",
                title="交易闸门提示",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------ 交易所 API
    def _read_exchange_settings(self) -> Dict[str, Any]:
        defaults: Dict[str, Any] = {
            "adapter": "paper",
            "environment": "simulated",
            "base_url": "",
            "api_key_masked": "",
            "has_api_key": False,
            "has_api_secret": False,
            "has_passphrase": False,
            "configured": False,
            "note": "",
        }
        try:
            raw = self.bridge.exchange_settings()
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if v is not None:
                        defaults[k] = v
        except Exception as exc:
            try:
                self._ex_load_error = str(exc)
            except Exception:
                pass
        defaults["adapter"] = "okx" if str(defaults.get("adapter") or "paper").lower() == "okx" else "paper"
        ev = str(defaults.get("environment") or "").lower()
        defaults["environment"] = "live" if ev == "live" else ("simulated" if defaults["adapter"] == "paper" else "demo")
        return defaults

    def _read_ai_settings(self) -> Dict[str, Any]:
        defaults: Dict[str, Any] = {
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "has_api_key": False,
            "api_key_masked": "",
            "configured": False,
            "timeout_sec": 30.0,
            "temperature": 0.3,
        }
        try:
            raw = self.bridge.ai_settings()
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if v is not None:
                        defaults[k] = v
        except Exception as exc:
            try:
                self._ai_load_error = str(exc)
            except Exception:
                pass
        defaults["base_url"] = str(defaults.get("base_url") or "https://api.deepseek.com/v1")
        defaults["model"] = str(defaults.get("model") or "deepseek-chat")
        return defaults

    @staticmethod
    def _secret_placeholder(has: bool, masked: str, field_label: str) -> str:
        if has:
            m = str(masked or "").strip()
            return ("已保存（%s）· 留空保留" % m) if m else "已保存 · 留空保留（不回显明文）"
        return "未保存 · 输入 %s" % field_label

    @staticmethod
    def _secret_edit(ui: Optional[Dict[str, Any]], *, has: bool, masked: str, field_label: str) -> QLineEdit:
        e = QLineEdit()
        e.setEchoMode(QLineEdit.EchoMode.Password)
        e.setClearButtonEnabled(True)
        e.setFont(font(11, False, True, ui))
        e.setMaxLength(512)
        e.setPlaceholderText(SettingsDialog._secret_placeholder(has, masked, field_label))
        e.setToolTip("留空 = 保留已保存的值；输入 = 保存时覆盖。明文不回显、不写入日志、不进入发布包。")
        return e

    def _set_ex_status(self, text: str, role: str = "muted") -> None:
        try:
            self.ex_status_label.setText(str(text or ""))
            self.ex_status_label.setProperty("role", role)
            repolish(self.ex_status_label)
            self.ex_status_label.setVisible(bool(text))
        except Exception:
            pass

    def _exchange_summary(self) -> str:
        s = self._ex_settings or {}
        adapter = str(s.get("adapter") or "paper")
        ev = str(s.get("environment") or "").lower()
        if adapter == "okx":
            env_txt = "真实盘 live（真实资金）" if ev == "live" else "模拟盘 demo"
            key_txt = ("API Key 已保存（%s）" % s.get("api_key_masked")) if s.get("has_api_key") and s.get("api_key_masked") else ("API Key 已保存" if s.get("has_api_key") else "未配置 API Key")
            cfg = "已配置" if s.get("configured") else "未完整配置"
            text = "当前生效：OKX · %s · %s · %s" % (env_txt, cfg, key_txt)
        else:
            text = "当前生效：Paper 模拟（内置纸面撮合，不连接真实交易所，无需 API 凭证）"
        if self._ex_load_error:
            text += " ｜ 读取当前设置失败：%s" % shorten(self._ex_load_error, 60)
        return text

    def _refresh_ex_placeholders(self) -> None:
        s = self._ex_settings or {}
        if hasattr(self, "ex_key_edit"):
            self.ex_key_edit.setPlaceholderText(
                self._secret_placeholder(bool(s.get("has_api_key")), str(s.get("api_key_masked") or ""), "API Key")
            )
            self.ex_secret_edit.setPlaceholderText(
                "已保存 · 留空保留（不回显明文）" if s.get("has_api_secret") else "未保存 · 输入 API Secret"
            )
            self.ex_pass_edit.setPlaceholderText(
                "已保存 · 留空保留（不回显明文）" if s.get("has_passphrase") else "未保存 · 输入 Passphrase"
            )

    def _sync_ex_controls_from_settings(self, reset_inputs: bool = False) -> None:
        s = self._ex_settings or {}
        if not hasattr(self, "ex_adapter_combo"):
            return
        for combo, key, fallback in (
            (self.ex_adapter_combo, "adapter", "paper"),
            (self.ex_env_combo, "environment", "demo" if s.get("adapter") == "okx" else "demo"),
        ):
            combo.blockSignals(True)
            if key == "environment":
                want = "live" if str(s.get("environment") or "").lower() == "live" else "demo"
            else:
                want = str(s.get("adapter") or fallback)
            idx = combo.findData(want)
            combo.setCurrentIndex(max(0, idx))
            combo.blockSignals(False)
        self.ex_base_edit.setText(str(s.get("base_url") or ""))
        self.ex_base_edit.setCursorPosition(0)
        if reset_inputs:
            for e in (self.ex_key_edit, self.ex_secret_edit, self.ex_pass_edit):
                e.clear()
        self._refresh_ex_placeholders()
        self._on_ex_adapter_changed()
        self.ex_cfg_label.setText(self._exchange_summary())
        self.ex_cfg_label.setProperty("role", "down" if self._ex_load_error else "muted")
        repolish(self.ex_cfg_label)

    def _on_ex_adapter_changed(self, *_args: Any) -> None:
        if not hasattr(self, "ex_env_combo"):
            return
        adapter = str(self.ex_adapter_combo.currentData() or "paper")
        self.ex_env_combo.setEnabled(adapter == "okx" and not self._ex_busy)
        if adapter != "okx":
            idx = self.ex_env_combo.findData("demo")
            if idx >= 0:
                self.ex_env_combo.blockSignals(True)
                self.ex_env_combo.setCurrentIndex(idx)
                self.ex_env_combo.blockSignals(False)
        if hasattr(self, "ex_okx_hint"):
            self.ex_okx_hint.setVisible(adapter == "okx")

    def _build_exchange_page(self) -> QWidget:
        s = self._ex_settings or {}
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(11)
        lay.addWidget(self._section("交易所 API 接入", "OKX 私有交易需要 API Key / Secret / Passphrase；Paper 无需凭证", self._ui))
        card = self._card()
        form = QFormLayout(card)
        form.setContentsMargins(14, 11, 14, 12)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        self.ex_adapter_combo = QComboBox()
        self.ex_adapter_combo.addItem("Paper 模拟（内置纸面撮合，无需 API）", "paper")
        self.ex_adapter_combo.addItem("OKX（公共行情 + 私有交易）", "okx")
        self.ex_adapter_combo.setCurrentIndex(max(0, self.ex_adapter_combo.findData(str(s.get("adapter") or "paper"))))
        self.ex_adapter_combo.currentIndexChanged.connect(self._on_ex_adapter_changed)
        form.addRow("交易适配器", self.ex_adapter_combo)

        self.ex_env_combo = QComboBox()
        self.ex_env_combo.addItem("模拟盘 demo（x-simulated-trading）", "demo")
        self.ex_env_combo.addItem("真实盘 live（真实资金）", "live")
        want_env = "live" if str(s.get("environment") or "").lower() == "live" else "demo"
        self.ex_env_combo.setCurrentIndex(max(0, self.ex_env_combo.findData(want_env)))
        form.addRow("OKX 环境", self.ex_env_combo)

        self.ex_base_edit = QLineEdit(str(s.get("base_url") or ""))
        self.ex_base_edit.setReadOnly(True)
        self.ex_base_edit.setFont(font(10, False, True, self._ui))
        self.ex_base_edit.setCursorPosition(0)
        self.ex_base_edit.setPlaceholderText("保存后由后端按 adapter / environment 决定")
        self.ex_base_edit.setToolTip("只读：Base URL 由后端按 adapter / environment 自动选择并显示")
        self.ex_base_edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        form.addRow("Base URL（只读）", self.ex_base_edit)

        self.ex_key_edit = self._secret_edit(self._ui, has=bool(s.get("has_api_key")), masked=str(s.get("api_key_masked") or ""), field_label="API Key")
        self.ex_secret_edit = self._secret_edit(self._ui, has=bool(s.get("has_api_secret")), masked="", field_label="API Secret")
        self.ex_pass_edit = self._secret_edit(self._ui, has=bool(s.get("has_passphrase")), masked="", field_label="Passphrase")
        form.addRow("API Key", self.ex_key_edit)
        form.addRow("API Secret", self.ex_secret_edit)
        form.addRow("Passphrase", self.ex_pass_edit)
        lay.addWidget(card)

        self.ex_cfg_label = make_label(self._exchange_summary(), "muted", size=10, wrap=True, ui=self._ui)
        lay.addWidget(self.ex_cfg_label)

        brow = QHBoxLayout()
        brow.setSpacing(8)
        self.ex_test_btn = make_button("测试连接", tooltip="异步调用 test_exchange_connection（不会保存设置；不清空输入）", min_height=28)
        self.ex_test_btn.clicked.connect(self._on_test_exchange)
        self.ex_save_btn = make_button("保存并应用", variant="primary", tooltip="保存到本机 secrets.local.json；live 下会重启实盘引擎并解除武装", min_height=30)
        self.ex_save_btn.clicked.connect(self._on_save_exchange)
        brow.addWidget(self.ex_test_btn)
        brow.addWidget(self.ex_save_btn)
        brow.addStretch(1)
        lay.addLayout(brow)

        self.ex_status_label = make_label("", "muted", size=10, wrap=True, selectable=True, ui=self._ui)
        self.ex_status_label.setVisible(False)
        lay.addWidget(self.ex_status_label)

        self.ex_okx_hint = _notice(
            "OKX 接入：请先在 OKX 创建 API Key（勾选「读取」+「交易」权限）；模拟盘请用 demo Key 并选择 demo，真实盘请用 live Key 并选择 live。Base URL 由后端按环境自动选择。提示：系统环境变量优先于本机保存的凭证。",
            "warning",
            title="OKX API 准备",
            ui=self._ui,
        )
        lay.addWidget(self.ex_okx_hint)
        lay.addWidget(
            _notice(
                "凭证只保存在本机 data/config/secrets.local.json 的 okx_demo / okx_live 段；不回显明文、不写入运行日志、不进入源码包 / 发布包。Paper 模拟盘无需任何凭证。",
                "info",
                title="凭证安全",
                ui=self._ui,
            )
        )
        lay.addWidget(
            _notice(
                "切换适配器或环境、或在 OKX 下更新凭证后保存：若当前为实盘模式，实盘引擎将按新配置重启 → 实盘总开关解除武装（未武装）、自动交易停止；已有持仓不受影响。若当前为回测模式，仅保存配置，切回实盘模式后生效。",
                "warning",
                title="保存并应用的影响",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        self._refresh_ex_placeholders()
        self._on_ex_adapter_changed()
        return page

    def _exchange_payload(self) -> Dict[str, Any]:
        adapter = str(self.ex_adapter_combo.currentData() or "paper")
        if adapter == "okx":
            env = str(self.ex_env_combo.currentData() or "demo")
        else:
            env = "simulated"
        payload: Dict[str, Any] = {"adapter": adapter, "environment": env}
        for name, edit in (("api_key", self.ex_key_edit), ("api_secret", self.ex_secret_edit), ("passphrase", self.ex_pass_edit)):
            val = edit.text().strip()
            if val:
                payload[name] = val
        return payload

    def _set_ex_busy(self, busy: bool, mode: str = "") -> None:
        self._ex_busy = bool(busy)
        for w in (self.ex_adapter_combo, self.ex_key_edit, self.ex_secret_edit, self.ex_pass_edit, self.ex_test_btn, self.ex_save_btn):
            w.setEnabled(not busy)
        adapter = str(self.ex_adapter_combo.currentData() or "paper")
        self.ex_env_combo.setEnabled((not busy) and adapter == "okx")
        self.ex_test_btn.setText("测试中…" if busy and mode == "test" else "测试连接")
        self.ex_save_btn.setText("保存中…" if busy and mode == "save" else "保存并应用")

    def _on_test_exchange(self) -> None:
        if self._ex_busy:
            return
        payload = self._exchange_payload()
        self._set_ex_busy(True, "test")
        self._set_ex_status("正在测试连接…（不会保存设置、不清空输入）", "muted")
        run_async(
            lambda: self.bridge.test_exchange_connection(payload),
            on_ok=self._on_ex_test_ok,
            on_error=self._on_ex_test_err,
            owner=self,
        )

    def _on_ex_test_ok(self, result: Any) -> None:
        self._set_ex_busy(False)
        r = result if isinstance(result, dict) else {}
        ok = bool(r.get("ok"))
        msg = str(r.get("message") or ("连接成功" if ok else "连接失败"))
        lat = to_float(r.get("latency_ms"))
        tail = (" · %.0f ms" % lat) if lat is not None else ""
        self._set_ex_status(("连接成功：" if ok else "连接失败：") + msg + tail, "up" if ok else "down")

    def _on_ex_test_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_ex_busy(False)
        self._set_ex_status("连接测试失败：%s" % (message or "请稍后重试"), "down")

    def _on_save_exchange(self) -> None:
        if self._ex_busy:
            return
        payload = self._exchange_payload()
        adapter = str(payload.get("adapter") or "paper")
        env = str(payload.get("environment") or ("demo" if adapter == "okx" else "simulated"))
        if adapter == "okx":
            s = self._ex_settings or {}
            missing = []
            if not s.get("has_api_key") and not self.ex_key_edit.text().strip():
                missing.append("API Key")
            if not s.get("has_api_secret") and not self.ex_secret_edit.text().strip():
                missing.append("API Secret")
            if not s.get("has_passphrase") and not self.ex_pass_edit.text().strip():
                missing.append("Passphrase")
            if missing:
                self._set_ex_status("请填写：%s（OKX 私有交易需要完整凭证；Paper 无需凭证）。" % " / ".join(missing), "down")
                return
        cur_adapter = str((self._ex_settings or {}).get("adapter") or "paper")
        cur_env = "live" if str((self._ex_settings or {}).get("environment") or "").lower() == "live" else ("demo" if cur_adapter == "okx" else "simulated")
        route_changed = (adapter != cur_adapter) or (env != cur_env)
        entered = any(e.text().strip() for e in (self.ex_key_edit, self.ex_secret_edit, self.ex_pass_edit))
        need_confirm = route_changed or (adapter == "okx" and entered)
        if need_confirm:
            if adapter == "okx":
                target = "OKX · %s" % ("真实盘 live（真实资金）" if env == "live" else "模拟盘 demo")
            else:
                target = "Paper 模拟盘"
            msg = (
                "保存并应用交易所 API 设置？\n\n目标环境：%s\n\n"
                "· 若当前为实盘模式：实盘引擎将按新配置重启，实盘总开关解除武装（未武装）、自动交易停止；已有持仓不受影响。\n"
                "· 若当前为回测模式：仅保存配置，切回实盘模式后生效。\n"
                "· API 凭证只写入本机 secrets.local.json，不写日志、不回显明文。\n\n确认继续？"
            ) % target
            cdlg = ConfirmDialog(
                self,
                title="保存并应用交易所 API 设置",
                message=msg,
                ok_text="保存并应用",
                cancel_text="取消",
                danger=True,
                ui=self._ui,
            )
            if cdlg.exec() != QDialog.DialogCode.Accepted:
                return
        self._ex_last_payload = dict(payload)
        self._set_ex_busy(True, "save")
        self._set_ex_status("正在保存并应用…（实盘模式下会重启引擎并解除武装）", "muted")
        run_async(
            lambda: self.bridge.save_exchange_settings(payload),
            on_ok=self._on_ex_saved,
            on_error=self._on_ex_saved_err,
            owner=self,
        )

    def _on_ex_saved(self, result: Any) -> None:
        self._set_ex_busy(False)
        r = result if isinstance(result, dict) else {}
        if not r or r.get("ok") is False:
            msg = str(r.get("message") or r.get("error") or "保存交易所 API 设置失败")
            self._set_ex_status("保存失败：%s" % msg, "down")
            return
        payload = getattr(self, "_ex_last_payload", {}) or {}
        merged = dict(self._ex_settings or {})
        merged["adapter"] = str(payload.get("adapter") or merged.get("adapter") or "paper")
        merged["environment"] = str(payload.get("environment") or merged.get("environment") or ("demo" if merged["adapter"] == "okx" else "simulated"))
        settings = r.get("settings")
        if isinstance(settings, dict):
            merged.update({k: v for k, v in settings.items() if v is not None})
        self._ex_settings = merged
        self._sync_ex_controls_from_settings(reset_inputs=True)
        applied = bool(r.get("applied"))
        eng_err = r.get("engine_error")
        if eng_err:
            self._set_ex_status("配置已保存，但实盘引擎启动失败：%s。请检查 API 凭证 / 网络 / 适配器后重试。" % shorten(str(eng_err), 140), "down")
        elif applied:
            self._set_ex_status("已保存并应用：实盘引擎已按新配置重启，实盘总开关已解除武装（未武装）。", "up")
        elif str((self._snap or {}).get("mode") or "live") == "backtest":
            self._set_ex_status("已保存；当前为回测模式，切回实盘模式后生效。", "up")
        else:
            self._set_ex_status("已保存。", "up")
        self.exchangeSaved.emit(dict(r))

    def _on_ex_saved_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_ex_busy(False)
        self._set_ex_status("保存失败：%s" % (message or "请稍后重试"), "down")

    # ------------------------------------------------------------------ 智能体 API
    def _set_ai_status(self, text: str, role: str = "muted") -> None:
        try:
            self.ai_status_label.setText(str(text or ""))
            self.ai_status_label.setProperty("role", role)
            repolish(self.ai_status_label)
            self.ai_status_label.setVisible(bool(text))
        except Exception:
            pass

    def _ai_summary(self) -> str:
        s = self._ai_settings or {}
        if s.get("has_api_key"):
            state = "已配置 · 模型 %s" % (s.get("model") or "—")
        else:
            state = "未配置 API Key（回测报告 AI 分析不可用）"
        url = str(s.get("base_url") or "")
        text = "当前状态：%s" % state
        if url:
            text += " ｜ Base URL：%s" % url
        if self._ai_load_error:
            text += " ｜ 读取失败：%s" % shorten(self._ai_load_error, 60)
        return text

    def _refresh_ai_placeholders(self) -> None:
        s = self._ai_settings or {}
        if hasattr(self, "ai_key_edit"):
            self.ai_key_edit.setPlaceholderText(
                self._secret_placeholder(bool(s.get("has_api_key")), str(s.get("api_key_masked") or ""), "API Key")
            )

    def _sync_ai_controls_from_settings(self, reset_inputs: bool = False) -> None:
        s = self._ai_settings or {}
        if not hasattr(self, "ai_base_edit"):
            return
        self.ai_base_edit.setText(str(s.get("base_url") or "https://api.deepseek.com/v1"))
        self.ai_model_edit.setText(str(s.get("model") or "deepseek-chat"))
        try:
            self.ai_timeout_spin.setValue(float(to_float(s.get("timeout_sec"), 30.0) or 30.0))
            self.ai_temp_spin.setValue(float(to_float(s.get("temperature"), 0.3) or 0.3))
        except Exception:
            pass
        if reset_inputs:
            self.ai_key_edit.clear()
        self._refresh_ai_placeholders()
        self.ai_cfg_label.setText(self._ai_summary())
        self.ai_cfg_label.setProperty("role", "down" if self._ai_load_error else "muted")
        repolish(self.ai_cfg_label)

    def _build_ai_page(self) -> QWidget:
        s = self._ai_settings or {}
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(11)
        lay.addWidget(self._section("智能体 API（OpenAI 兼容）", "用于「回测报告 → AI 分析」；调用 /chat/completions", self._ui))
        card = self._card()
        form = QFormLayout(card)
        form.setContentsMargins(14, 11, 14, 12)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        self.ai_base_edit = QLineEdit(str(s.get("base_url") or "https://api.deepseek.com/v1"))
        self.ai_base_edit.setPlaceholderText("https://api.deepseek.com/v1")
        self.ai_base_edit.setFont(font(11, False, True, self._ui))
        self.ai_base_edit.setToolTip("OpenAI 兼容服务 Base URL（默认 DeepSeek：https://api.deepseek.com/v1）")
        form.addRow("Base URL", self.ai_base_edit)
        self.ai_model_edit = QLineEdit(str(s.get("model") or "deepseek-chat"))
        self.ai_model_edit.setPlaceholderText("deepseek-chat")
        self.ai_model_edit.setFont(font(11, False, True, self._ui))
        self.ai_model_edit.setToolTip("OpenAI 兼容模型名，例如 deepseek-chat")
        form.addRow("Model", self.ai_model_edit)
        self.ai_key_edit = self._secret_edit(self._ui, has=bool(s.get("has_api_key")), masked=str(s.get("api_key_masked") or ""), field_label="API Key")
        form.addRow("API Key", self.ai_key_edit)
        self.ai_timeout_spin = QDoubleSpinBox()
        self.ai_timeout_spin.setRange(5.0, 300.0)
        self.ai_timeout_spin.setDecimals(0)
        self.ai_timeout_spin.setSingleStep(5.0)
        self.ai_timeout_spin.setSuffix(" 秒")
        self.ai_timeout_spin.setValue(float(to_float(s.get("timeout_sec"), 30.0) or 30.0))
        self.ai_timeout_spin.setFixedWidth(110)
        self.ai_timeout_spin.setToolTip("AI 请求超时时间（5–300 秒）")
        form.addRow("超时", self.ai_timeout_spin)
        self.ai_temp_spin = QDoubleSpinBox()
        self.ai_temp_spin.setRange(0.0, 2.0)
        self.ai_temp_spin.setDecimals(1)
        self.ai_temp_spin.setSingleStep(0.1)
        self.ai_temp_spin.setValue(float(to_float(s.get("temperature"), 0.3) or 0.3))
        self.ai_temp_spin.setFixedWidth(110)
        self.ai_temp_spin.setToolTip("采样温度（0–2，越低越稳定；可选项）")
        form.addRow("温度（可选）", self.ai_temp_spin)
        lay.addWidget(card)

        self.ai_cfg_label = make_label(self._ai_summary(), "muted", size=10, wrap=True, ui=self._ui)
        lay.addWidget(self.ai_cfg_label)

        brow = QHBoxLayout()
        brow.setSpacing(8)
        self.ai_test_btn = make_button("测试连接", tooltip="异步调用 test_ai_connection（不保存、不清空输入）", min_height=28)
        self.ai_test_btn.clicked.connect(self._on_test_ai)
        self.ai_save_btn = make_button("保存", variant="primary", tooltip="保存到本机 data/config/ai.local.json", min_height=30)
        self.ai_save_btn.clicked.connect(self._on_save_ai)
        brow.addWidget(self.ai_test_btn)
        brow.addWidget(self.ai_save_btn)
        brow.addStretch(1)
        lay.addLayout(brow)

        self.ai_status_label = make_label("", "muted", size=10, wrap=True, selectable=True, ui=self._ui)
        self.ai_status_label.setVisible(False)
        lay.addWidget(self.ai_status_label)

        lay.addWidget(
            _notice(
                "Base URL 指向 OpenAI 兼容服务（默认 DeepSeek：https://api.deepseek.com/v1），请求路径为 /chat/completions。未配置 API Key 时，回测报告的 AI 分析会提示先到「智能体 API」页设置。",
                "info",
                title="用途",
                ui=self._ui,
            )
        )
        lay.addWidget(
            _notice(
                "API Key 只保存在本机 data/config/ai.local.json；不回显明文、不写入运行日志、不进入源码包 / 发布包。测试连接不会清空已输入内容，也不会保存设置。",
                "warning",
                title="凭证安全",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        self._refresh_ai_placeholders()
        return page

    def _ai_payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "base_url": self.ai_base_edit.text().strip(),
            "model": self.ai_model_edit.text().strip(),
            "timeout_sec": float(self.ai_timeout_spin.value()),
            "temperature": round(float(self.ai_temp_spin.value()), 2),
        }
        key = self.ai_key_edit.text().strip()
        if key:
            payload["api_key"] = key
        return payload

    def _validate_ai_form(self) -> Optional[Dict[str, Any]]:
        payload = self._ai_payload()
        base = str(payload.get("base_url") or "")
        if not (base.startswith("http://") or base.startswith("https://")):
            self._set_ai_status("Base URL 需以 http:// 或 https:// 开头（例如 https://api.deepseek.com/v1）。", "down")
            return None
        if not payload.get("model"):
            self._set_ai_status("请填写模型名（例如 deepseek-chat）。", "down")
            return None
        return payload

    def _set_ai_busy(self, busy: bool, mode: str = "") -> None:
        self._ai_busy = bool(busy)
        for w in (self.ai_base_edit, self.ai_model_edit, self.ai_key_edit, self.ai_timeout_spin, self.ai_temp_spin, self.ai_test_btn, self.ai_save_btn):
            w.setEnabled(not busy)
        self.ai_test_btn.setText("测试中…" if busy and mode == "test" else "测试连接")
        self.ai_save_btn.setText("保存中…" if busy and mode == "save" else "保存")

    def _on_test_ai(self) -> None:
        if self._ai_busy:
            return
        payload = self._validate_ai_form()
        if payload is None:
            return
        self._set_ai_busy(True, "test")
        self._set_ai_status("正在测试智能体 API 连接…（不会保存设置、不清空输入）", "muted")
        run_async(
            lambda: self.bridge.test_ai_connection(payload),
            on_ok=self._on_ai_test_ok,
            on_error=self._on_ai_test_err,
            owner=self,
        )

    def _on_ai_test_ok(self, result: Any) -> None:
        self._set_ai_busy(False)
        r = result if isinstance(result, dict) else {}
        ok = bool(r.get("ok"))
        msg = str(r.get("message") or ("连接成功" if ok else "连接失败"))
        lat = to_float(r.get("latency_ms"))
        model = str(r.get("model") or "")
        tail = ""
        if lat is not None:
            tail += " · %.0f ms" % lat
        if model:
            tail += " · 模型 %s" % model
        self._set_ai_status(("连接成功：" if ok else "连接失败：") + msg + tail, "up" if ok else "down")

    def _on_ai_test_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_ai_busy(False)
        self._set_ai_status("连接测试失败：%s" % (message or "请稍后重试"), "down")

    def _on_save_ai(self) -> None:
        if self._ai_busy:
            return
        payload = self._validate_ai_form()
        if payload is None:
            return
        self._ai_last_payload = dict(payload)
        self._set_ai_busy(True, "save")
        self._set_ai_status("正在保存智能体 API 设置…", "muted")
        run_async(
            lambda: self.bridge.save_ai_settings(payload),
            on_ok=self._on_ai_saved,
            on_error=self._on_ai_saved_err,
            owner=self,
        )

    def _on_ai_saved(self, result: Any) -> None:
        self._set_ai_busy(False)
        r = result if isinstance(result, dict) else {}
        if not r or r.get("ok") is False:
            msg = str(r.get("message") or r.get("error") or "保存智能体 API 设置失败")
            self._set_ai_status("保存失败：%s" % msg, "down")
            return
        settings = r.get("settings")
        if isinstance(settings, dict):
            merged = dict(self._ai_settings or {})
            merged.update({k: v for k, v in settings.items() if v is not None})
            self._ai_settings = merged
        else:
            p = getattr(self, "_ai_last_payload", {}) or {}
            merged = dict(self._ai_settings or {})
            merged.update({k: v for k, v in p.items() if k != "api_key"})
            if p.get("api_key"):
                merged["has_api_key"] = True
            self._ai_settings = merged
        self._sync_ai_controls_from_settings(reset_inputs=True)
        if self._ai_settings.get("has_api_key"):
            self._set_ai_status("智能体 API 设置已保存；回测报告可使用 AI 分析。", "up")
        else:
            self._set_ai_status("已保存；尚未配置 API Key，回测报告 AI 分析仍不可用。", "warn")
        self.aiSaved.emit(dict(r))

    def _on_ai_saved_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_ai_busy(False)
        self._set_ai_status("保存失败：%s" % (message or "请稍后重试"), "down")

    # ------------------------------------------------------------------ 数据与路径
    def _build_data_page(self) -> QWidget:
        boots = self._boot or {}
        paths = boots.get("paths") if isinstance(boots.get("paths"), dict) else {}
        try:
            if not paths:
                paths = self.bridge.paths_public()
        except Exception:
            paths = {}
        ds = boots.get("data_source") if isinstance(boots.get("data_source"), dict) else {}
        ds_id = str(ds.get("active") or "synthetic")
        ds_rows = boots.get("data_sources") if isinstance(boots.get("data_sources"), list) else []
        ds_row = next((r for r in ds_rows if isinstance(r, dict) and str(r.get("source_id") or r.get("id")) == ds_id), {})
        ds_name = str(ds_row.get("display_name") or ds_id)
        ds_desc = str(ds_row.get("description") or "")
        env = env_state(self._snap, boots)
        live = boots.get("live") if isinstance(boots.get("live"), dict) else {}

        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(12)
        lay.addWidget(self._section("数据路径", "本机数据目录（只读）", self._ui))
        card = self._card()
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 11, 14, 12)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self._path_edits: List[QLineEdit] = []
        for r, (cap, key) in enumerate((("数据目录", "data_dir"), ("配置目录", "config_dir"), ("日志目录", "logs_dir"))):
            path = str(paths.get(key) or "")
            grid.addWidget(make_label(cap, "muted", size=10, ui=self._ui), r, 0)
            edit = QLineEdit(path)
            edit.setReadOnly(True)
            edit.setFont(font(10, False, True, self._ui))
            edit.setCursorPosition(0)
            edit.setToolTip(path)
            self._path_edits.append(edit)
            grid.addWidget(edit, r, 1)
            btn = make_button("打开", variant="tool", tooltip="在文件管理器中打开目录")
            btn.clicked.connect(lambda _checked=False, pth=path: self._open_dir(pth))
            grid.addWidget(btn, r, 2)
        grid.setColumnStretch(1, 1)
        lay.addWidget(card)

        lay.addWidget(self._section("数据源与交易环境", "在配置文件中修改，重启后生效", self._ui))
        info = _info_grid(
            [
                ("行情数据源", "%s（%s）" % (ds_name, ds_id), False),
                ("数据属性", "合成研究行情 · 仅用于演示与回测研究" if ds.get("is_demo") else "本地 / 外部行情数据源", False),
                ("交易适配器", "%s（%s）" % (env.get("adapter_name"), str(env.get("adapter_id") or "").upper()), False),
                ("当前环境", str(env.get("label") or "—"), False),
                ("实盘确认短语", str(live.get("confirm_phrase") or "ARM LIVE TRADING"), True),
                ("真实资金闸门", ("%s=%s" % (live.get("real_money_env_var") or "TRADINGFLOW_LIVE_CONFIRM", live.get("real_money_env_value") or "YES")), True),
            ],
            self._ui,
        )
        lay.addWidget(info)
        if ds_desc:
            lay.addWidget(make_label("数据源说明：" + ds_desc, "muted", size=10, wrap=True, ui=self._ui))
        lay.addWidget(
            _notice(
                "数据源与适配器分别由 config/data_sources.json、config/exchanges.json、config/live.json 控制；真实资金需同步设置环境变量闸门。",
                "info",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        return page

    def _open_dir(self, path: str) -> None:
        try:
            if path:
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception:
            pass

    # ------------------------------------------------------------------ 热键
    def _build_hotkeys_page(self) -> QWidget:
        hk = self._ui.get("hotkeys") if isinstance(self._ui.get("hotkeys"), dict) else {}
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(12)
        lay.addWidget(self._section("快捷键", "来自 ui.hotkeys；只读展示", self._ui))
        card = self._card()
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 10, 14, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.addWidget(make_label("按键", "eyebrow", size=9, ui=self._ui), 0, 0)
        grid.addWidget(make_label("功能", "eyebrow", size=9, ui=self._ui), 0, 1)
        grid.addWidget(make_label("说明", "eyebrow", size=9, ui=self._ui), 0, 2)
        rows: List[Tuple[str, str, str]] = list(HOTKEY_META)
        known = {k for k, _, _ in HOTKEY_META}
        for k in hk:
            if k not in known:
                rows.append((k, k, ""))
        seen_help = 0
        for r, (key, name, desc) in enumerate(rows, start=1):
            key_text = str(hk.get(key) or "—")
            cap = make_badge(key_text, "badge-blue")
            cap.setFont(font(11, True, True, self._ui))
            cap.setMinimumWidth(48)
            grid.addWidget(cap, r, 0)
            grid.addWidget(make_label(name, "secondary", size=11, bold=True, ui=self._ui), r, 1)
            grid.addWidget(make_label(desc, "muted", size=10, wrap=True, ui=self._ui), r, 2)
            seen_help = r
        grid.setColumnStretch(2, 1)
        lay.addWidget(card)
        lay.addWidget(
            _notice(
                "热键仅在主窗口且焦点不在输入框时生效；模态对话框打开期间不会触发。如需修改，请编辑 config/ui.json → hotkeys 后重启程序。F1 帮助、F5 刷新等系统键亦可在对应当前焦点下使用。",
                "info",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------ v5.2 风控设置（可编辑 / 图形滑块 / 滚轮 / 锁定）
    def _init_risk_settings_data(self) -> None:
        """加载风控设置（后端为权威；bridge 不可用时回退 bootstrap/默认值）。"""
        specs: List[Dict[str, Any]] = [dict(x) for x in RISK_PARAM_SPECS]
        settings: Dict[str, Any] = {}
        locked = False
        okx: Dict[str, Any] = dict(OKX_ORDER_LIMITS)
        err = ""
        getter = getattr(self.bridge, "get_risk_settings", None)
        if callable(getter):
            try:
                data = getter() or {}
                if isinstance(data, dict) and data.get("ok") is not False:
                    raw_specs = data.get("specs")
                    if isinstance(raw_specs, list) and raw_specs:
                        specs = [dict(s) for s in raw_specs if isinstance(s, dict) and s.get("key")]
                    if isinstance(data.get("settings"), dict):
                        settings = dict(data["settings"])
                    if isinstance(data.get("lock_limits"), dict):
                        pass
                    if isinstance(data.get("okx_limits"), dict):
                        okx = dict(data["okx_limits"])
                    locked = bool(data.get("locked", settings.get("locked", False)))
                else:
                    err = "读取风控设置失败，已显示本地默认值"
            except Exception as exc:
                msg, _info = error_text(exc)
                err = "读取风控设置失败：%s" % (msg or str(exc))
        defaults = {str(s["key"]): s.get("default") for s in specs}
        boot = self._boot.get("risk") if isinstance(self._boot.get("risk"), dict) else {}
        merged: Dict[str, Any] = dict(defaults)
        for k in defaults:
            if k in boot:
                merged[k] = boot[k]
            if k in settings:
                merged[k] = settings[k]
        merged["locked"] = bool(locked if settings or callable(getter) else boot.get("locked", locked))
        self._risk_specs = specs
        self._risk_settings = merged
        self._risk_locked = bool(merged.get("locked", False))
        self._risk_okx = okx
        self._risk_load_error = err

    def _risk_spec_map(self) -> Dict[str, Dict[str, Any]]:
        return {str(s.get("key")): s for s in self._risk_specs if isinstance(s, dict)}

    @staticmethod
    def _risk_bound_text(v: Any, unit: str = "") -> str:
        try:
            f = float(v)
            text = str(int(f)) if f.is_integer() else ("%g" % f)
        except (TypeError, ValueError):
            text = str(v)
        return (text + (" " + unit if unit else "")).strip()

    def _build_risk_settings_page(self) -> QWidget:
        c = self._p
        lay = QVBoxLayout()
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(9)
        lay.addWidget(self._section("风控参数", "v5.2 可编辑：修改后保存即热更新到实盘/回测引擎；锁定后所有参数不可调整。", self._ui))

        # ---- 锁定 / 保存控制条
        lock_card = self._card()
        lh = QHBoxLayout(lock_card)
        lh.setContentsMargins(12, 8, 10, 8)
        lh.setSpacing(8)
        self.risk_lock_state_label = make_label("", "up", size=11, bold=True, ui=self._ui)
        self.risk_lock_state_label.setMinimumWidth(96)
        self.risk_lock_state_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lh.addWidget(self.risk_lock_state_label)
        lock_hint = make_label("滑块可拖动 / 滚轮 / 直接输入；保存后即时生效。", "muted", size=10, wrap=True, ui=self._ui)
        lock_hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lh.addWidget(lock_hint, 1)
        self.risk_lock_btn = make_button("锁定风控", variant="tool", tooltip="风控锁定后所有风险参数不可调整（保存到 config/risk.json，重启仍保持）；再次点击并确认可解除。")
        self.risk_lock_btn.setObjectName("riskLockBtn")
        self.risk_lock_btn.setFixedHeight(28)
        self.risk_lock_btn.setAutoDefault(False)
        self.risk_lock_btn.clicked.connect(self._on_risk_lock_clicked)
        lh.addWidget(self.risk_lock_btn)
        self.risk_save_btn = make_button("保存风控参数", variant="primary", tooltip="校验并保存全部风控参数（写 config/risk.json），并即时热更新实盘 RiskManager 与后续回测；锁定状态下禁用。")
        self.risk_save_btn.setObjectName("riskSaveBtn")
        self.risk_save_btn.setFixedHeight(28)
        self.risk_save_btn.setAutoDefault(False)
        self.risk_save_btn.clicked.connect(self._on_risk_save_clicked)
        lh.addWidget(self.risk_save_btn)
        lay.addWidget(lock_card)

        self.risk_locked_notice = _notice(
            "风控已锁定：全部风险参数不可调整。点击「解除锁定」并确认后才能修改；解除熔断/重置风控状态仍可用。",
            "warning", title="风控已锁定", ui=self._ui,
        )
        self.risk_locked_notice.setVisible(bool(self._risk_locked))
        lay.addWidget(self.risk_locked_notice)

        if self._risk_load_error:
            lay.addWidget(_notice(self._risk_load_error + "；保存前请确认后端可用。", "warning", ui=self._ui))

        # ---- OKX 限速依据 + 每秒/每分钟频率
        okx_sec = int(self._risk_okx.get("single_order_per_second", 30) or 30)
        okx_note = (
            "OKX API v5 下单限额（以官方文档为准）：单笔下单 60 次/2 秒（≈%d 次/秒，按 User ID + 标的）；"
            "批量下单 300 单/2 秒；子账户 1000 订单请求/2 秒；跟单带单标的 4 次/2 秒。"
            "本应用「每秒下单上限」是账户级本地保护阈值（跨标的 1 秒滑窗），硬上限 %d 次/秒、推荐 %d 次/秒（80%% 安全余量）；"
            "它用于在触发交易所限速前主动拒单，不替代 OKX 限速或子账户/跟单规则。"
            % (okx_sec, int(self._risk_okx.get("hard_cap_per_second", 30) or 30), int(self._risk_okx.get("recommended_per_second", 24) or 24))
        )
        lay.addWidget(_notice(okx_note, "info", title="OKX API 下单限速依据（单笔 60 次/2 秒 = 30 次/秒）", ui=self._ui))
        lay.addWidget(_notice(
            "每次下单仓位用于自动交易的开仓：固定手数 / 固定名义 / 可用保证金% / 账户权益%，并受「最大可用仓位百分比」"
            "（本单名义 ≤ 可用资金 × 杠杆 × 百分比，即单笔最多占用可用购买力的比例）约束；手动下单仍以交易面板手数为准，但同样受该百分比与名义上限强制校验。\n"
            "API 下单模式均已接入自动交易：市价 / 限价（自动开仓可选；自动平仓、止损止盈始终市价以确保离场）；"
            "持仓模式 net（单向）/ long_short（双向）自动识别并均支持；保证金模式 cross（全仓）。"
            "自动限价开仓为带滑点保护的可成交限价：开多=标记价×(1+滑点%)、开空=标记价×(1−滑点%)。",
            "info", title="每次下单仓位 · API 下单模式", ui=self._ui,
        ))
        group_titles = {
            "sizing": "每次下单仓位与订单模式",
            "rate": "下单频率与 OKX 限速",
            "notional": "仓位与名义限额",
            "drawdown": "回撤与熔断",
            "stop": "止损与止盈",
        }
        for group in ("sizing", "rate", "notional", "drawdown", "stop"):
            group_specs = [s for s in self._risk_specs if str(s.get("group") or "") == group]
            if not group_specs:
                continue
            if group != "rate":
                lay.addWidget(self._section(group_titles.get(group, group), "", self._ui))
            for spec in group_specs:
                w = self._build_risk_param_widget(spec)
                if w is not None:
                    lay.addWidget(w)

        # ---- 当前状态 / 解除熔断 / 消息（保留 v4.x 既有属性与 T7 行为）
        rs = self._snap.get("risk") if isinstance(self._snap.get("risk"), dict) else {}
        halted = bool(rs.get("halted"))
        state_text = "熔断中（%s）" % (rs.get("halt_reason") or rs.get("halt_code") or "风控触发") if halted else "正常"
        self.risk_state_label = make_label("当前风控状态：%s" % state_text, "down" if halted else "up", size=11, bold=True, ui=self._ui)
        lay.addWidget(self.risk_state_label)
        drow = _footer_row()
        self.reset_risk_btn = make_button("解除熔断 / 重置风控状态", variant="danger")
        self.reset_risk_btn.setToolTip("调用后端 reset_risk；会解除熔断并清零回撤计数、连续亏损计数与订单计数，不会平仓或修改风控参数（锁定状态下仍可用）")
        self.reset_risk_btn.clicked.connect(self._on_reset_risk)
        drow.addWidget(self.reset_risk_btn)
        self.risk_msg_label = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        drow.addWidget(self.risk_msg_label, 1)
        lay.addLayout(drow)
        lay.addWidget(_notice(
            "风控参数只影响新委托与后续计算：修改后不会自动平仓/改单，也不会追溯修改已有回测结果。"
            "本地阈值不是收益保证；请结合 OKX 实际限额、子账户/跟单规则和自身风险承受能力设置。",
            "warning", title="风险提示", ui=self._ui,
        ))
        lay.addStretch(1)
        self._apply_risk_controls_enabled()
        return lay

    def _build_risk_param_widget(self, spec: Dict[str, Any]) -> Optional[QWidget]:
        key = str(spec.get("key") or "")
        if not key:
            return None
        kind = str(spec.get("kind") or "float")
        cur = self._risk_settings.get(key, spec.get("default"))
        row = QWidget()
        row.setObjectName("riskRow_" + key)
        v = QVBoxLayout(row)
        v.setContentsMargins(2, 1, 2, 7)
        v.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        label = QLabel(str(spec.get("label") or key))
        label.setFont(font(11, True, False, self._ui))
        label.setStyleSheet("color: %s;" % self._p.get("text", "#1D2633"))
        top.addWidget(label)
        unit = str(spec.get("unit") or "")
        if kind not in ("bool", "enum"):
            rng = "%s–%s" % (
                self._risk_bound_text(spec.get("min"), ""),
                self._risk_bound_text(spec.get("max"), unit),
            )
            rl = make_label(rng, "muted", size=9, ui=self._ui)
            top.addWidget(rl)
        top.addStretch(1)

        if kind == "enum":
            combo = QComboBox()
            combo.setObjectName("riskChoice_" + key)
            combo.setMinimumWidth(230)
            combo.setFixedHeight(30)
            combo.setFont(font(10, False, False, self._ui))
            combo.setCursor(Qt.CursorShape.PointingHandCursor)
            for opt in (spec.get("options") or []):
                if isinstance(opt, dict):
                    combo.addItem(str(opt.get("label") or opt.get("value") or ""), str(opt.get("value") or ""))
            sel = combo.findData(str(cur))
            combo.setCurrentIndex(max(0, sel))
            combo.setToolTip("%s：%s" % (str(spec.get("label") or key), str(spec.get("desc") or "")))
            combo.currentIndexChanged.connect(lambda _idx, k=key: self._on_risk_choice_changed(k))
            top.addWidget(combo)
            v.addLayout(top)
            desc = make_label(str(spec.get("desc") or ""), "muted", size=10, wrap=True, ui=self._ui)
            v.addWidget(desc)
            self._risk_controls[key] = {"spec": spec, "kind": "enum", "combo": combo, "row": row}
            return row

        if kind == "bool":
            cb = QCheckBox("已启用")
            cb.setObjectName("riskBool_" + key)
            cb.setFont(font(11, True, False, self._ui))
            cb.setStyleSheet("color: %s;" % self._p.get("text", "#1D2633"))
            cb.setChecked(bool(cur))
            cb.setCursor(Qt.CursorShape.PointingHandCursor)
            cb.toggled.connect(lambda checked, k=key: self._on_risk_bool_changed(k, checked))
            top.addWidget(cb)
            v.addLayout(top)
            desc = make_label(str(spec.get("desc") or ""), "muted", size=10, wrap=True, ui=self._ui)
            v.addWidget(desc)
            self._risk_controls[key] = {"spec": spec, "kind": "bool", "check": cb, "row": row}
            return row

        if kind == "int":
            spin: Any = QSpinBox()
            spin.setRange(int(spec.get("min", 0)), int(spec.get("max", 100)))
            spin.setSingleStep(max(1, int(round(float(spec.get("step", 1) or 1)))))
            spin.setValue(int(round(float(cur))))
            decimals = 0
        else:
            spin = QDoubleSpinBox()
            spin.setRange(float(spec.get("min", 0.0)), float(spec.get("max", 100.0)))
            stp = float(spec.get("step", 1.0) or 1.0)
            spin.setSingleStep(stp)
            dec = 0 if float(stp).is_integer() else min(2, len(("%g" % stp).split(".")[-1]))
            decimals = dec
            spin.setDecimals(dec)
            spin.setValue(float(cur))
        spin.setObjectName("riskSpin_" + key)
        spin.setSuffix(" " + unit if unit else "")
        spin.setFixedWidth(132)
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        spin.setKeyboardTracking(False)
        spin.setFont(font(10, False, False, self._ui))
        spin.valueChanged.connect(lambda val, k=key: self._on_risk_spin_changed(k, val))
        top.addWidget(spin)
        v.addLayout(top)

        slider = RiskSlider(
            float(spec.get("min", 0.0)), float(spec.get("max", 100.0)), float(cur),
            float(spec.get("step", 1.0) or 1.0), decimals=decimals,
            zones=spec.get("zones"), markers=spec.get("markers"),
            palette=self._p, parent=row,
        )
        slider.setObjectName("riskSlider_" + key)
        slider.setAccessibleName(str(spec.get("label") or key))
        slider.setToolTip("%s：%s\n范围 %s；可用鼠标滚轮 / 拖动滑块 / 右侧数字输入调整。" % (
            str(spec.get("label") or key), str(spec.get("desc") or ""),
            self._risk_bound_text(spec.get("min"), "") + "–" + self._risk_bound_text(spec.get("max"), unit),
        ))
        slider.valueChanged.connect(lambda val, k=key: self._on_risk_slider_changed(k, val))
        v.addWidget(slider)

        hint = str(spec.get("desc") or "") + "（滚轮 / 拖动 / 输入可调）"
        if key == "max_orders_per_second":
            hint = ("OKX 单笔下单 60 次/2 秒 ≈ 30 次/秒（单标的）；本地账户级阈值：1–30，推荐 24（80% 余量）。"
                    "达到阈值后新开仓单会被风控拒绝（RISK_RATE_LIMIT）。滚轮 / 拖动 / 输入可调。")
        desc = make_label(hint, "muted", size=10, wrap=True, ui=self._ui)
        v.addWidget(desc)
        dep = "stop_loss_enabled" if key == "stop_loss_pct" else ("take_profit_enabled" if key == "take_profit_pct" else "")
        self._risk_controls[key] = {"spec": spec, "kind": kind, "spin": spin, "slider": slider, "row": row, "depends_on": dep}
        return row

    def _on_risk_slider_changed(self, key: str, value: Any) -> None:
        if self._risk_syncing or self._risk_locked:
            return
        ent = self._risk_controls.get(key)
        if not ent or ent.get("kind") == "bool":
            return
        self._risk_syncing = True
        try:
            ent["spin"].setValue(float(value))
        finally:
            self._risk_syncing = False
        spec = ent["spec"]
        self._risk_settings[key] = int(round(float(value))) if spec.get("kind") == "int" else round(float(value), 6)

    def _on_risk_spin_changed(self, key: str, value: Any) -> None:
        if self._risk_syncing or self._risk_locked:
            return
        ent = self._risk_controls.get(key)
        if not ent or ent.get("kind") == "bool":
            return
        self._risk_syncing = True
        try:
            ent["slider"].setValue(float(value))
        finally:
            self._risk_syncing = False
        spec = ent["spec"]
        self._risk_settings[key] = int(round(float(value))) if spec.get("kind") == "int" else round(float(value), 6)

    def _on_risk_bool_changed(self, key: str, checked: bool) -> None:
        if self._risk_syncing or self._risk_locked:
            return
        self._risk_settings[key] = bool(checked)
        self._apply_risk_controls_enabled()

    def _on_risk_choice_changed(self, key: str, _index: Optional[int] = None) -> None:
        """v5.2 第 9 轮：枚举型风控参数（仓位模式 / 自动订单类型）选择变更。"""
        if self._risk_syncing or self._risk_locked:
            return
        ent = self._risk_controls.get(key)
        if not ent or ent.get("kind") != "enum":
            return
        try:
            self._risk_settings[key] = str(ent["combo"].currentData())
        except Exception:
            pass
        self._apply_risk_controls_enabled()

    def _collect_risk_params(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for spec in self._risk_specs:
            key = str(spec.get("key") or "")
            ent = self._risk_controls.get(key)
            if not key or not ent:
                continue
            if ent.get("kind") == "enum":
                out[key] = str(ent["combo"].currentData())
            elif ent.get("kind") == "bool":
                out[key] = bool(ent["check"].isChecked())
            elif spec.get("kind") == "int":
                out[key] = int(round(float(ent["spin"].value())))
            else:
                out[key] = round(float(ent["spin"].value()), 6)
        return out

    def _apply_risk_controls_enabled(self) -> None:
        locked = bool(self._risk_locked)
        saving = bool(self._risk_saving)
        for key, ent in self._risk_controls.items():
            kind = ent.get("kind")
            if kind == "bool":
                ent["check"].setEnabled((not locked) and (not saving))
                continue
            if kind == "enum":
                ent["combo"].setEnabled((not locked) and (not saving))
                continue
            enabled = (not locked) and (not saving)
            dep = str(ent.get("depends_on") or "")
            if dep and not bool(self._risk_settings.get(dep, True)):
                enabled = False
            # 仓位模式 / 自动订单类型联动：仅当前模式对应的数值项可编辑
            _mode_deps = {
                "order_size_lots": ("order_size_mode", "lots"),
                "order_size_notional": ("order_size_mode", "notional"),
                "order_size_available_pct": ("order_size_mode", "available_pct"),
                "order_size_equity_pct": ("order_size_mode", "equity_pct"),
                "auto_limit_offset_pct": ("auto_order_type", "limit"),
            }
            _md = _mode_deps.get(key)
            if _md and str(self._risk_settings.get(_md[0]) or "") != _md[1]:
                enabled = False
            ent["spin"].setEnabled(enabled)
            ent["slider"].setEnabled(enabled)
        try:
            self.risk_save_btn.setEnabled((not locked) and (not saving))
            self.risk_save_btn.setText("保存中…" if saving else "保存风控参数")
            self.risk_lock_btn.setEnabled(not saving)
            self.risk_lock_btn.setText("解除锁定" if locked else "锁定风控")
            self.risk_lock_btn.setProperty("variant", "danger" if locked else "tool")
            repolish(self.risk_lock_btn)
            self.risk_lock_state_label.setText("● 风控已锁定 · 参数不可调整" if locked else "○ 风控可调整")
            self.risk_lock_state_label.setStyleSheet("color: %s;" % self._p.get("down" if locked else "up", "#D94A4F"))
            self.risk_locked_notice.setVisible(locked)
            self.reset_risk_btn.setEnabled(True)
        except Exception:
            pass

    def _apply_risk_settings_to_controls(self) -> None:
        self._risk_syncing = True
        try:
            for key, ent in self._risk_controls.items():
                val = self._risk_settings.get(key)
                if ent.get("kind") == "enum":
                    try:
                        idx = ent["combo"].findData(str(val))
                        if idx >= 0:
                            ent["combo"].setCurrentIndex(idx)
                    except Exception:
                        pass
                elif ent.get("kind") == "bool":
                    ent["check"].setChecked(bool(val))
                elif val is not None:
                    try:
                        ent["spin"].setValue(float(val) if ent["spec"].get("kind") != "int" else int(round(float(val))))
                        ent["slider"].setValue(float(val))
                    except Exception:
                        pass
        finally:
            self._risk_syncing = False
        self._apply_risk_controls_enabled()

    def _apply_risk_saved_response(self, resp: Any, *, emit: bool = False) -> None:
        if not isinstance(resp, dict):
            return
        settings = resp.get("settings") if isinstance(resp.get("settings"), dict) else {}
        for spec in self._risk_specs:
            k = str(spec.get("key") or "")
            if k and k in settings:
                self._risk_settings[k] = settings[k]
        locked_now = resp.get("locked")
        if locked_now is None:
            locked_now = settings.get("locked", self._risk_locked)
        self._risk_locked = bool(locked_now)
        self._risk_settings["locked"] = self._risk_locked
        self._apply_risk_settings_to_controls()
        try:
            br = self._boot.setdefault("risk", {})
            if isinstance(br, dict):
                for k, val in self._risk_settings.items():
                    if k != "locked":
                        br[k] = val
                br["locked"] = self._risk_locked
        except Exception:
            pass
        if emit:
            try:
                self.riskSaved.emit(resp)
            except Exception:
                pass

    def _set_risk_msg(self, text: str, role: str = "muted") -> None:
        try:
            self.risk_msg_label.setText(str(text or ""))
            self.risk_msg_label.setProperty("role", role)
            repolish(self.risk_msg_label)
        except Exception:
            pass

    def _set_risk_busy(self, busy: bool, text: str = "") -> None:
        self._risk_saving = bool(busy)
        self._apply_risk_controls_enabled()
        if text:
            self._set_risk_msg(text, "muted")

    def _on_risk_save_clicked(self) -> None:
        if self._risk_saving:
            return
        if self._risk_locked:
            self._set_risk_msg("风控已锁定：无法修改参数；请先解除锁定。", "down")
            return
        updater = getattr(self.bridge, "update_risk_settings", None)
        if not callable(updater):
            self._set_risk_msg("当前版本不支持风控设置更新。", "down")
            return
        params = self._collect_risk_params()
        _set_error_label(self.error_label, "")
        self._set_risk_busy(True, "正在校验并保存风控参数…")
        run_async(lambda: updater({"params": params}), on_ok=self._on_risk_save_ok, on_error=self._on_risk_action_err, owner=self)

    def _on_risk_save_ok(self, resp: Any) -> None:
        self._risk_saving = False
        _set_error_label(self.error_label, "")
        self._apply_risk_saved_response(resp, emit=True)
        self._apply_risk_controls_enabled()
        live_ok = bool(resp.get("applied_live")) if isinstance(resp, dict) else False
        bt_ok = bool(resp.get("applied_backtest")) if isinstance(resp, dict) else False
        if live_ok and bt_ok:
            msg = "风控参数已保存并即时生效（实盘/回测引擎已同步）。"
        elif live_ok:
            msg = "风控参数已保存并即时生效（实盘引擎已更新；回测将使用新参数）。"
        elif bt_ok:
            msg = "风控参数已保存（回测引擎已同步；实盘引擎启动/切回后使用新参数）。"
        else:
            msg = "风控参数已保存；下次启动/切换引擎后生效。"
        self._set_risk_msg(msg, "up")

    def _on_risk_action_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._risk_saving = False
        self._apply_risk_controls_enabled()
        text = str(message or "操作失败")
        self._set_risk_msg(("保存失败：" if "保存" in text or "校验" in text else "操作失败：") + text, "down")
        try:
            _set_error_label(self.error_label, text)
        except Exception:
            pass

    def _on_risk_lock_clicked(self) -> None:
        if self._risk_saving:
            return
        _set_error_label(self.error_label, "")
        setter = getattr(self.bridge, "set_risk_lock", None)
        if not callable(setter):
            self._set_risk_msg("当前版本不支持风控锁定。", "down")
            return
        if self._risk_locked:
            dlg = ConfirmDialog(
                self,
                title="解除风控锁定",
                message="确认解除风控锁定？\n\n解锁后可调整全部风险参数；修改并保存后立即生效。解锁不会改变当前风控限额。",
                ok_text="确认解锁", cancel_text="取消", danger=False, ui=self._ui,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            self._set_risk_busy(True, "正在解除风控锁定…")
            run_async(lambda: setter({"locked": False}), on_ok=self._on_risk_lock_ok, on_error=self._on_risk_action_err, owner=self)
            return
        # 锁定前先保存当前参数（若校验失败则不锁定）
        updater = getattr(self.bridge, "update_risk_settings", None)
        params = self._collect_risk_params()
        self._set_risk_busy(True, "正在保存并锁定风控…")

        def work() -> Any:
            if callable(updater):
                updater({"params": params})
            return setter({"locked": True})

        run_async(work, on_ok=self._on_risk_lock_ok, on_error=self._on_risk_action_err, owner=self)

    def _on_risk_lock_ok(self, resp: Any) -> None:
        self._risk_saving = False
        _set_error_label(self.error_label, "")
        self._apply_risk_saved_response(resp, emit=True)
        self._apply_risk_controls_enabled()
        self._set_risk_msg(
            "风控已锁定：全部风险参数不可调整（当前参数已保存，重启后仍锁定）。" if self._risk_locked
            else "风控已解除锁定：可调整风险参数。",
            "down" if self._risk_locked else "up",
        )

    def _build_risk_page(self) -> QWidget:
        page = QWidget()
        lay = self._build_risk_settings_page()
        page.setLayout(lay)
        return page

    # ------------------------------------------------------------------ 风险
    def _build_risk_page_legacy(self) -> QWidget:
        rcfg = self._boot.get("risk") if isinstance(self._boot.get("risk"), dict) else {}
        rs = self._snap.get("risk") if isinstance(self._snap.get("risk"), dict) else {}
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(12)
        lay.addWidget(self._section("风控参数", "来自 config/risk.json（只读）", self._ui))
        items = [
            ("最大单笔名义", "%s USDT" % fmt_num(rcfg.get("max_order_notional"), 0), True),
            ("最大持仓名义", "%s USDT" % fmt_num(rcfg.get("max_position_notional"), 0), True),
            ("最大回撤", "%s%%" % fmt_num(rcfg.get("max_drawdown_pct"), 1), True),
            ("连续亏损熔断", "%s 笔" % fmt_num(rcfg.get("max_consecutive_losses"), 0), True),
            ("止损 / 止盈", ("%s%% / %s%%" % (fmt_num(rcfg.get("stop_loss_pct"), 1), fmt_num(rcfg.get("take_profit_pct"), 1))) if rcfg.get("stop_loss_enabled") else "未启用", True),
            ("单分钟订单上限", "%s 笔" % fmt_num(rcfg.get("max_orders_per_minute"), 0), True),
            ("价格偏离上限", "%s%%" % fmt_num(rcfg.get("max_price_deviation_pct"), 1), True),
            ("最小下单名义", "%s USDT" % fmt_num(rcfg.get("min_order_notional"), 2), True),
        ]
        lay.addWidget(_info_grid(items, self._ui))
        halted = bool(rs.get("halted"))
        state_text = "熔断中（%s）" % (rs.get("halt_reason") or rs.get("halt_code") or "风控触发") if halted else "正常"
        self.risk_state_label = make_label("当前风控状态：%s" % state_text, "down" if halted else "up", size=11, bold=True, ui=self._ui)
        lay.addWidget(self.risk_state_label)
        drow = _footer_row()
        self.reset_risk_btn = make_button("解除熔断 / 重置风控状态", variant="danger")
        self.reset_risk_btn.setToolTip("调用后端 reset_risk；会解除熔断并清零风控计数，不会平仓或修改风控配置")
        self.reset_risk_btn.clicked.connect(self._on_reset_risk)
        drow.addWidget(self.reset_risk_btn)
        self.risk_msg_label = make_label("", "muted", size=10, wrap=True, ui=self._ui)
        drow.addWidget(self.risk_msg_label, 1)
        lay.addLayout(drow)
        lay.addWidget(
            _notice(
                "风险提示：本软件仅用于量化研究与技术演示，不构成任何投资建议。回测收益不代表未来表现；PAPER 模拟盘不涉及真实资金；OKX 实盘通道尚未完成真网验收，真实资金交易前请自行完成网关联调、额度核对与风险评估。",
                "warning",
                title="风险声明",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------ 关于
    def _build_about_page(self) -> QWidget:
        app = self._boot.get("app") if isinstance(self._boot.get("app"), dict) else {}
        version = str(app.get("version") or self._boot.get("version") or "—")
        try:
            from ..version import RELEASE_NAME as _release_name
        except Exception:
            _release_name = ""
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 8, 8)
        lay.setSpacing(12)
        card = self._card()
        h = QHBoxLayout(card)
        h.setContentsMargins(16, 14, 16, 14)
        h.setSpacing(12)
        mark = BrandMark(46, self._ui)
        h.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(make_label("TradingFlow · 量化终端", "h1", size=18, bold=True, ui=self._ui))
        _ver_text = "版本 %s" % version
        if _release_name:
            _ver_text += "（发行迭代 %s）" % _release_name
        col.addWidget(make_label("原生 Qt 桌面交易终端 · 本地运行 · " + _ver_text, "secondary", size=11, ui=self._ui))
        col.addWidget(
            make_label(
                "白色 MT5 风格终端：自选与收藏分组、K 线与实时深度图、模拟/受控实盘下单、持仓委托、策略工坊、回测报告与运行日志。",
                "muted",
                size=10,
                wrap=True,
                ui=self._ui,
            )
        )
        h.addLayout(col, 1)
        lay.addWidget(card)

        try:
            import PySide6

            qt_ver = getattr(PySide6, "__version__", "—")
        except Exception:
            qt_ver = "—"
        items = [
            ("应用版本", version, True),
            ("发行迭代", _release_name or "—", True),
            ("界面框架", "PySide6 / Qt %s" % qt_ver, False),
            ("运行模式", str(self._snap.get("mode") or self._boot.get("mode") or "—"), False),
            ("当前方案", str(self._snap.get("active_scheme_name") or (self._boot.get("active_scheme") or {}).get("name") or "—"), False),
            ("数据目录", str((self._boot.get("paths") or {}).get("data_dir") or ""), True),
            ("风险声明", "仅供研究，不构成投资建议", False),
        ]
        lay.addWidget(_info_grid(items, self._ui))
        lay.addWidget(
            _notice(
                "本终端为本地原生界面，不加载任何远程网页或远端界面资源；行情、回测、方案与交易全部通过本机进程内的控制器与适配器完成。OKX 实盘尚未完成真网验收；真实资金必须满足环境变量闸门并输入确认短语。",
                "info",
                ui=self._ui,
            )
        )
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------ 保存 / 退出 / 风控重置
    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.save_btn.setEnabled(not busy)
        self.save_btn.setText("保存中…" if busy else "保存并应用")
        self.cancel_btn.setEnabled(not busy)

    def build_patch(self) -> Dict[str, Any]:
        return {
            "chart": {
                "show_ma": bool(self.show_ma_cb.isChecked()),
                "show_volume": bool(self.show_volume_cb.isChecked()),
                "volume_overlay": bool(self.volume_overlay_cb.isChecked()),
                "show_grid": bool(self.show_grid_cb.isChecked()),
                "fullscreen_reminder": bool(self.fullscreen_reminder_cb.isChecked()),
            },
            "order": {
                "confirm_orders": True,
                "default_lots": round(float(self.default_lots_spin.value()), 4),
                "default_order_type": str(self.default_type_combo.currentData() or "market"),
            },
        }

    def _on_save(self) -> None:
        if self._busy:
            return
        _set_error_label(self.error_label, "")
        patch = self.build_patch()
        # v5.2：主「保存并应用」同时保存风控设置（未锁定且有风控页/后端支持时）；
        # 若风控校验失败则整体不保存并显示错误，避免“UI 已保存但风控没生效”的错觉。
        risk_params: Optional[Dict[str, Any]] = None
        if (not self._risk_locked) and callable(getattr(self.bridge, "update_risk_settings", None)):
            try:
                risk_params = self._collect_risk_params()
            except Exception:
                risk_params = None
        self._set_busy(True)

        def work() -> Any:
            risk_res = None
            if risk_params is not None:
                risk_res = self.bridge.update_risk_settings({"params": risk_params})
            ui_res = self.bridge.update_ui(patch)
            return {"ui": ui_res, "risk": risk_res}

        run_async(work, on_ok=self._on_saved, on_error=self._on_save_err, owner=self)

    def _on_saved(self, result: Any) -> None:
        self._set_busy(False)
        risk_res = None
        if isinstance(result, dict) and "ui" in result:
            ui_saved = result.get("ui")
            risk_res = result.get("risk")
        else:
            ui_saved = result.get("ui", result) if isinstance(result, dict) else result
        if not isinstance(ui_saved, dict):
            ui_saved = self._ui
        if isinstance(risk_res, dict):
            try:
                self._apply_risk_saved_response(risk_res, emit=True)
            except Exception:
                pass
        self._ui_saved = True
        self.saved.emit(ui_saved)
        self.accept()

    def _on_save_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_busy(False)
        _set_error_label(self.error_label, str(message or "保存设置失败"))

    def _on_exit(self) -> None:
        dlg = ConfirmDialog(
            self,
            title="退出 TradingFlow",
            message="确认退出程序？\n\n将停止实盘引擎与后台任务并关闭窗口；已有持仓不会被自动平仓，也不会自动撤销挂单（模拟盘状态保存在本次进程内）。",
            ok_text="确认退出",
            cancel_text="取消",
            danger=True,
            ui=self._ui,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.exitRequested.emit()
            self.accept()

    def _on_reset_risk(self) -> None:
        if self._risk_busy:
            return
        dlg = ConfirmDialog(
            self,
            title="解除熔断 / 重置风控状态",
            message="确认重置风控状态？\n\n将解除熔断并清零回撤计数、连续亏损计数与单分钟订单计数；不会平仓，也不会修改 config/risk.json 中的限额配置。",
            ok_text="确认重置",
            cancel_text="取消",
            danger=True,
            ui=self._ui,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._risk_busy = True
        self.reset_risk_btn.setEnabled(False)
        self.risk_msg_label.setText("正在重置风控状态…")
        self.risk_msg_label.setProperty("role", "muted")
        repolish(self.risk_msg_label)
        run_async(lambda: self.bridge.reset_risk(), on_ok=self._on_risk_ok, on_error=self._on_risk_err, owner=self)

    def _on_risk_ok(self, result: Any) -> None:
        self._risk_busy = False
        self.reset_risk_btn.setEnabled(True)
        self._reset_payload = result if isinstance(result, dict) else {"risk": {}}
        risk = self._reset_payload.get("risk") if isinstance(self._reset_payload.get("risk"), dict) else {}
        halted = bool(risk.get("halted"))
        self.risk_state_label.setText("当前风控状态：%s" % ("熔断中" if halted else "正常"))
        self.risk_state_label.setProperty("role", "down" if halted else "up")
        repolish(self.risk_state_label)
        self.risk_msg_label.setText("风控状态已重置。" if not halted else "已提交重置，但风控仍处于熔断状态，请查看运行日志。")
        self.risk_msg_label.setProperty("role", "up" if not halted else "down")
        repolish(self.risk_msg_label)
        self.riskReset.emit(self._reset_payload)

    def _on_risk_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._risk_busy = False
        self.reset_risk_btn.setEnabled(True)
        self.risk_msg_label.setText("重置失败：%s" % message)
        self.risk_msg_label.setProperty("role", "down")
        repolish(self.risk_msg_label)

    def reject(self) -> None:  # noqa: D401
        if self._busy:
            return
        super().reject()


__all__ = [
    "HOTKEY_META",
    "SettingsDialog",
]
