"""原生终端对话框：实盘武装、自动交易、下单确认、收藏管理、设置、帮助与通用确认/错误。

全部使用 ``NativeBridge`` 异步调用真实后端；任何成功/失败都以后端返回为准，
不做乐观状态变更。字体、颜色均来自 ``theme.palette(ui)``。
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .bridge import run_async
from ..risk import describe_order_sizing
from .dialog_common import (
    ConfirmDialog,
    _dialog_geometry,
    _dialog_style,
    _footer_row,
    _header,
    _info_grid,
    _notice,
    _scroll_dialog_content,
    _set_error_label,
    _soft,
    confirm,
)
from .settings_dialog import HOTKEY_META, SettingsDialog
from .theme import font
from .widgets import (
    action_label,
    clear_layout,
    display_symbol,
    env_state,
    fmt_lots,
    fmt_num,
    fmt_price,
    hline,
    make_badge,
    make_button,
    make_label,
    palette,
    repolish,
    to_float,
)


# ---------------------------------------------------------------------------
# 通用：错误
# ---------------------------------------------------------------------------
class ErrorDialog(QDialog):
    def __init__(self, parent: Optional[QWidget] = None, *, title: str = "操作失败", message: str = "", ui: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self.setWindowTitle(str(title))
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(480)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        root.addWidget(_header(title, "", "danger", self._ui))
        body = QLabel(str(message or "操作失败，请查看运行日志。"))
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setFont(font(11, False, False, self._ui))
        p = palette(self._ui)
        body.setStyleSheet("color: %s; background: transparent;" % p["text"])
        if len(str(message or "")) > 260:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setMaximumHeight(230)
            scroll.setStyleSheet(
                "QScrollArea { background: %s; border: 1px solid %s; border-radius: 3px; }"
                " QScrollArea > QWidget > QWidget { background: transparent; }" % (p["panel_alt"], p["border_light"])
            )
            inner = QWidget()
            inlay = QVBoxLayout(inner)
            inlay.setContentsMargins(10, 8, 10, 8)
            inlay.addWidget(body)
            scroll.setWidget(inner)
            root.addWidget(scroll)
        else:
            root.addWidget(body)
        row = _footer_row()
        self.ok_btn = make_button("知道了", variant="primary")
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self.accept)
        row.addWidget(self.ok_btn)
        root.addLayout(row)


def show_error(parent: Optional[QWidget], title: str, message: str, *, ui: Optional[Dict[str, Any]] = None) -> None:
    """统一错误对话框（长错误可滚动）。"""
    dlg = ErrorDialog(parent, title=title, message=message, ui=ui)
    dlg.exec()


# ---------------------------------------------------------------------------
# 实盘总开关 / 自动交易
# ---------------------------------------------------------------------------
class ArmDialog(QDialog):
    """开启实盘总开关：环境摘要 + 真实资金红框 + 环境闸门 + 完全匹配确认短语。"""

    armed = Signal(object)

    def __init__(
        self,
        bridge: Any,
        ui: Optional[Dict[str, Any]] = None,
        bootstrap: Optional[Dict[str, Any]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._boot = bootstrap or {}
        self._snap = snapshot or {}
        p = palette(self._ui)
        self._busy = False
        self.result_payload: Optional[Dict[str, Any]] = None

        live = self._boot.get("live") if isinstance(self._boot.get("live"), dict) else {}
        adapter = self._snap.get("adapter") if isinstance(self._snap.get("adapter"), dict) else {}
        self.is_real_money = bool(adapter.get("is_real_money", live.get("is_real_money", False)))
        self.adapter_id = str(adapter.get("adapter_id") or live.get("adapter") or "paper").lower()
        self.gate_ok = bool(live.get("env_gate_ok", True))
        self.env_var = str(live.get("real_money_env_var") or "TRADINGFLOW_LIVE_CONFIRM")
        self.env_value = str(live.get("real_money_env_value") or "YES")
        self.confirm_phrase = str(live.get("confirm_phrase") or "ARM LIVE TRADING")
        self.mode = str(self._snap.get("mode") or self._boot.get("mode") or "live")
        self._env = env_state(self._snap, self._boot)

        self.setWindowTitle("开启实盘总开关")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        width, height, min_w, min_h = _dialog_geometry(720, 760, 600, 440)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(11)
        root.addWidget(
            _header(
                "开启实盘总开关",
                "开启后可手动开仓；自动交易仍需单独确认。关闭总开关会同时停止自动交易。",
                "warning",
                self._ui,
            )
        )

        # 环境摘要
        acct = self._snap.get("account") if isinstance(self._snap.get("account"), dict) else {}
        equity = fmt_num(acct.get("equity"), 2) if acct else "—"
        scheme = self._snap.get("active_scheme_name") or ((self._boot.get("active_scheme") or {}).get("name")) or "—"
        risk = self._snap.get("risk") if isinstance(self._snap.get("risk"), dict) else {}
        limits = risk.get("limits") if isinstance(risk.get("limits"), dict) else {}
        rcfg = self._boot.get("risk") if isinstance(self._boot.get("risk"), dict) else {}

        def _lim(key: str, default: str = "—") -> str:
            v = limits.get(key, rcfg.get(key))
            return fmt_num(v, 0) if v is not None else default

        adapter_name = str(adapter.get("display_name") or self._env.get("adapter_name") or self.adapter_id)
        env_text = "%s · %s" % (self.adapter_id.upper(), "真实资金" if self.is_real_money else "模拟盘")
        grid = _info_grid(
            [
                ("交易适配器", "%s（%s）" % (adapter_name, self.adapter_id.upper()), False),
                ("当前环境", env_text, False),
                ("账户权益", ("%s USDT" % equity) if acct else "—", True),
                ("当前方案", str(scheme), False),
                ("单笔最大名义", "%s USDT" % _lim("max_order_notional"), True),
                ("最大持仓名义", "%s USDT" % _lim("max_position_notional"), True),
                ("最大回撤上限", "%s%%" % fmt_num(rcfg.get("max_drawdown_pct", limits.get("max_drawdown_pct", 18.0)), 1), True),
                ("自动交易", "默认关闭（需再次确认）", False),
            ],
            self._ui,
        )
        root.addWidget(grid)

        if self.is_real_money:
            root.addWidget(
                _notice(
                    "真实资金警告：当前为 OKX 实盘环境。开启总开关后，手动开仓将直接使用真实资金成交，可能造成实际资金损失；请再次核对适配器、账户与额度。",
                    "danger",
                    title="真实资金 · 请谨慎操作",
                    ui=self._ui,
                )
            )
        else:
            root.addWidget(
                _notice(
                    "PAPER 模拟盘：使用模拟账户与合成行情，不涉及真实资金。开启后允许在模拟环境开仓。",
                    "info",
                    title="模拟盘 · 不涉及真实资金",
                    ui=self._ui,
                )
            )

        self.gate_block = False
        if self.is_real_money and not self.gate_ok:
            self.gate_block = True
            root.addWidget(
                _notice(
                    "真实资金环境闸门未满足：请先在系统环境变量中设置 %s=%s，并重启程序后再开启实盘总开关。当前禁止提交。"
                    % (self.env_var, self.env_value),
                    "warning",
                    title="真实资金环境闸门未满足",
                    ui=self._ui,
                )
            )
        elif self.is_real_money and self.gate_ok:
            root.addWidget(
                _notice(
                    "真实资金环境闸门已满足（%s=%s）。" % (self.env_var, self.env_value),
                    "success",
                    title="环境闸门已通过",
                    ui=self._ui,
                )
            )

        if self.mode != "live":
            self.gate_block = True
            root.addWidget(_notice("当前为回测模式，实盘总开关不可用；请先切换到实盘模式。", "warning", ui=self._ui))

        # 确认短语
        phrase_card = QFrame()
        phrase_card.setProperty("role", "card")
        pl = QHBoxLayout(phrase_card)
        pl.setContentsMargins(12, 8, 12, 8)
        pl.setSpacing(8)
        pl.addWidget(make_label("确认短语", "muted", size=10, ui=self._ui))
        phrase_label = make_label(self.confirm_phrase, "accent", size=15, bold=True, mono=True, selectable=True, ui=self._ui)
        pl.addWidget(phrase_label, 1)
        copy_btn = make_button("复制", variant="ghost", tooltip="复制确认短语")
        copy_btn.clicked.connect(self._copy_phrase)
        pl.addWidget(copy_btn)
        root.addWidget(phrase_card)

        row_in = QHBoxLayout()
        row_in.setSpacing(8)
        row_in.addWidget(make_label("输入短语", "muted", size=10, ui=self._ui))
        self.phrase_edit = QLineEdit(self)
        self.phrase_edit.setPlaceholderText("在此逐字输入上方确认短语（完全一致才可提交）")
        self.phrase_edit.setFont(font(13, False, True, self._ui))
        self.phrase_edit.setClearButtonEnabled(True)
        self.phrase_edit.setAccessibleName("实盘确认短语")
        self.phrase_edit.textChanged.connect(self._on_phrase_changed)
        row_in.addWidget(self.phrase_edit, 1)
        root.addLayout(row_in)

        self.hint_label = make_label("需完全匹配（区分大小写与空格）", "muted", size=10, ui=self._ui)
        root.addWidget(self.hint_label)

        self.error_label = make_label("", "down", size=11, wrap=True, selectable=True, ui=self._ui)
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)

        root.addWidget(hline(self))
        row = _footer_row()
        self.cancel_btn = make_button("取消")
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = make_button("确认开启实盘总开关", variant="sell" if self.is_real_money else "primary", min_height=30)
        self.confirm_btn.setDefault(True)
        self.confirm_btn.setEnabled(False)
        self.confirm_btn.clicked.connect(self._submit)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.confirm_btn)
        root.addLayout(row)

        self.phrase_edit.setEnabled(not self.gate_block)
        if self.gate_block:
            self.phrase_edit.setPlaceholderText("环境闸门未满足，暂不可开启")
        self._on_phrase_changed("")
        self.content_scroll = _scroll_dialog_content(root, object_name="armDialogScroll")

    # ------------------------------------------------------------------
    def _copy_phrase(self) -> None:
        from PySide6.QtWidgets import QApplication

        try:
            QApplication.clipboard().setText(self.confirm_phrase)
        except Exception:
            pass

    def _on_phrase_changed(self, text: str) -> None:
        matched = str(text) == self.confirm_phrase
        try:
            self.phrase_edit.setProperty("matched", "true" if matched else "false")
            repolish(self.phrase_edit)
        except Exception:
            pass
        if matched:
            self.hint_label.setText("短语匹配，可确认开启；请输入后点击下方按钮。")
            self.hint_label.setProperty("role", "up")
        else:
            self.hint_label.setText("需完全匹配（区分大小写与空格）")
            self.hint_label.setProperty("role", "muted")
        repolish(self.hint_label)
        self.confirm_btn.setEnabled(bool(matched) and not self.gate_block and not self._busy)

    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.phrase_edit.setEnabled(not busy and not self.gate_block)
        self.cancel_btn.setEnabled(not busy)
        self.confirm_btn.setEnabled((not busy) and (not self.gate_block) and self.phrase_edit.text() == self.confirm_phrase)
        self.confirm_btn.setText("正在开启…" if busy else "确认开启实盘总开关")

    def _submit(self) -> None:
        if self._busy or self.gate_block:
            return
        phrase = self.phrase_edit.text()
        if phrase != self.confirm_phrase:
            _set_error_label(self.error_label, "确认短语不正确，未提交；请完全匹配上方短语。")
            return
        _set_error_label(self.error_label, "")
        self._set_busy(True)
        run_async(
            lambda: self.bridge.live_master(True, phrase),
            on_ok=self._on_ok,
            on_error=self._on_err,
            owner=self,
        )

    def _on_ok(self, result: Any) -> None:
        self._set_busy(False)
        if not isinstance(result, dict):
            _set_error_label(self.error_label, "后端返回异常：未确认实盘总开关状态。")
            return
        live = result.get("live") if isinstance(result.get("live"), dict) else {}
        if not live.get("armed"):
            _set_error_label(self.error_label, "实盘总开关未能开启，请查看运行日志或稍后重试。")
            return
        self.result_payload = result
        self.armed.emit(result)
        self.accept()

    def _on_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_busy(False)
        _set_error_label(self.error_label, str(message or "开启实盘总开关失败"))
        code = (info or {}).get("code")
        if code == "LIVE_ENV_GATE":
            self.hint_label.setText("环境闸门未满足：请设置环境变量并重启程序。")
            self.hint_label.setProperty("role", "down")
            repolish(self.hint_label)

    def reject(self) -> None:  # noqa: D401
        if self._busy:
            return
        super().reject()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self._busy:
            event.ignore()
            return
        super().closeEvent(event)


class AutoTradeDialog(QDialog):
    """开启自动交易前的确认说明（当前方案 / 手数 / 监控标的 / 反手 / 风控）。"""

    enabled = Signal(object)

    def __init__(
        self,
        bridge: Any,
        ui: Optional[Dict[str, Any]] = None,
        bootstrap: Optional[Dict[str, Any]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._boot = bootstrap or {}
        self._snap = snapshot or {}
        p = palette(self._ui)
        self._busy = False
        self.result_payload: Optional[Dict[str, Any]] = None

        live_cfg = self._boot.get("live") if isinstance(self._boot.get("live"), dict) else {}
        strategy_cfg = live_cfg.get("strategy") if isinstance(live_cfg.get("strategy"), dict) else {}
        scheme = self._boot.get("active_scheme") if isinstance(self._boot.get("active_scheme"), dict) else {}
        symbols = scheme.get("symbols") or []
        meta_by_sym = {}
        for row in self._boot.get("symbols") or []:
            if isinstance(row, dict) and row.get("symbol"):
                meta_by_sym[row["symbol"]] = row
        display_names = [display_symbol(s, meta_by_sym.get(s)) for s in symbols] or ["—"]
        self._env = env_state(self._snap, self._boot)
        self.is_real_money = bool(self._env.get("is_real_money"))
        mode = str(self._snap.get("mode") or self._boot.get("mode") or "live")
        armed = bool((self._snap.get("live") or {}).get("armed", False))
        self.can_enable = mode == "live" and armed
        risk_cfg = self._boot.get("risk") if isinstance(self._boot.get("risk"), dict) else {}

        self.setWindowTitle("开启自动交易")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        width, height, min_w, min_h = _dialog_geometry(720, 740, 600, 440)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(11)
        root.addWidget(
            _header(
                "开启自动交易",
                "策略线程将按当前方案信号自动提交委托；请确认监控标的、手数与风控。",
                "warning",
                self._ui,
            )
        )
        # v5.2 第 9 轮：展示风控页「每次下单仓位」的有效设置（旧配置无 order_size_lots 时回退 signal_order_lots）
        _sizing_cfg = dict(risk_cfg)
        _sizing_cfg.setdefault("order_size_lots", strategy_cfg.get("signal_order_lots", 1.0))
        _max_avail_pct = risk_cfg.get("max_available_position_pct", 100.0)
        _auto_type = "限价（滑点保护 %s%%）" % fmt_num(risk_cfg.get("auto_limit_offset_pct", 0.05), 2) if str(risk_cfg.get("auto_order_type") or "market") == "limit" else "市价"
        grid = _info_grid(
            [
                ("当前方案", str(scheme.get("name") or self._snap.get("active_scheme_name") or "—"), False),
                ("每次下单仓位", describe_order_sizing(_sizing_cfg), True),
                ("最大可用仓位", "%s%%（可用资金 × 杠杆）" % fmt_num(_max_avail_pct, 0), True),
                ("自动交易订单类型", _auto_type, True),
                ("监控标的", "、".join(display_names), False),
                ("允许反手", "允许（可能自动平仓并反向开仓）" if strategy_cfg.get("allow_reversal", True) else "禁止", False),
                ("单笔最大名义", "%s USDT" % fmt_num(risk_cfg.get("max_order_notional"), 0), True),
                ("最大持仓名义", "%s USDT" % fmt_num(risk_cfg.get("max_position_notional"), 0), True),
                ("最大回撤上限", "%s%%" % fmt_num(risk_cfg.get("max_drawdown_pct"), 1), True),
                ("最大连续亏损", "%s 笔后熔断" % fmt_num(risk_cfg.get("max_consecutive_losses"), 0), True),
            ],
            self._ui,
        )
        root.addWidget(grid)
        root.addWidget(
            _notice(
                "开启后，当前方案在每个监控标的上的入场/出场/反手信号都会自动下单。实盘总开关关闭、切回测模式或风控熔断时会停止自动下单；已有持仓不会因此被自动平仓。",
                "warning",
                title="自动交易说明",
                ui=self._ui,
            )
        )
        if self.is_real_money:
            root.addWidget(
                _notice(
                    "真实资金：自动交易将使用 OKX 实盘账户与真实资金下单，请确认策略、手数与限额后再开启。",
                    "danger",
                    title="真实资金 · 自动交易",
                    ui=self._ui,
                )
            )
        if not self.can_enable:
            root.addWidget(
                _notice(
                    "当前未满足开启条件：需要处于实盘模式且已开启实盘总开关（armed）。",
                    "warning",
                    ui=self._ui,
                )
            )
        self.error_label = make_label("", "down", size=11, wrap=True, selectable=True, ui=self._ui)
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)
        root.addWidget(hline(self))
        row = _footer_row()
        self.cancel_btn = make_button("取消")
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = make_button("确认开启自动交易", variant="sell" if self.is_real_money else "primary", min_height=30)
        self.confirm_btn.setDefault(True)
        self.confirm_btn.setEnabled(self.can_enable)
        self.confirm_btn.clicked.connect(self._submit)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.confirm_btn)
        root.addLayout(row)
        self.content_scroll = _scroll_dialog_content(root, object_name="autoTradeDialogScroll")

    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.cancel_btn.setEnabled(not busy)
        self.confirm_btn.setEnabled((not busy) and self.can_enable)
        self.confirm_btn.setText("正在开启…" if busy else "确认开启自动交易")

    def _submit(self) -> None:
        if self._busy or not self.can_enable:
            return
        _set_error_label(self.error_label, "")
        self._set_busy(True)
        run_async(lambda: self.bridge.live_auto(True), on_ok=self._on_ok, on_error=self._on_err, owner=self)

    def _on_ok(self, result: Any) -> None:
        self._set_busy(False)
        live = result.get("live") if isinstance(result, dict) and isinstance(result.get("live"), dict) else {}
        if not live.get("auto_trading"):
            _set_error_label(self.error_label, "自动交易未能开启，请查看运行日志或稍后重试。")
            return
        self.result_payload = result
        self.enabled.emit(result)
        self.accept()

    def _on_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_busy(False)
        _set_error_label(self.error_label, str(message or "开启自动交易失败"))

    def reject(self) -> None:  # noqa: D401
        if self._busy:
            return
        super().reject()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self._busy:
            event.ignore()
            return
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# 下单二次确认
# ---------------------------------------------------------------------------
class OrderConfirmDialog(QDialog):
    """所有手动下单（开仓与平仓）都必须经过的二次确认框。"""

    submitted = Signal(object)

    def __init__(
        self,
        bridge: Any,
        spec: Dict[str, Any],
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self.spec: Dict[str, Any] = dict(spec or {})
        p = palette(self._ui)
        self._busy = False
        self.order_result: Optional[Dict[str, Any]] = None
        self.result_payload: Optional[Dict[str, Any]] = None

        self.symbol = str(self.spec.get("symbol") or "")
        self.action = str(self.spec.get("action") or "open_long")
        self.order_type = str(self.spec.get("order_type") or "market")
        self.lots = float(to_float(self.spec.get("lots"), 0.0) or 0.0)
        self.price = to_float(self.spec.get("price"))
        self.is_close = bool(self.spec.get("is_close")) or self.action in ("close_long", "close_short")
        self.is_real_money = bool(self.spec.get("is_real_money"))
        self._action_label = action_label(self.action)
        is_buy_side = self.action in ("open_long", "close_short")
        self._side_tone = "buy" if is_buy_side else "sell"

        # 组装真实下单 payload（市价单不传 price；平仓由后端按持仓全量处理）
        payload: Dict[str, Any] = {
            "symbol": self.symbol,
            "action": self.action,
            "order_type": self.order_type,
            "lots": round(self.lots, 10),
            "confirm": True,
        }
        if self.order_type == "limit":
            if self.price is None or self.price <= 0:
                raise ValueError("限价单必须提供大于 0 的价格")
            payload["price"] = float(self.price)
        self.payload = payload

        self.setWindowTitle("确认下单 · %s" % self._action_label)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        width, height, min_w, min_h = _dialog_geometry(680, 720, 560, 420)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(11)
        root.addWidget(
            _header(
                "确认下单 · %s" % self._action_label,
                "请核对委托信息；确认后提交至后端，仍需通过实盘总开关与风控校验。",
                self._side_tone,
                self._ui,
            )
        )

        # 环境 / 真实资金警示
        env_label = str(self.spec.get("env_label") or "—")
        env_badge = make_badge(env_label, "badge-red" if self.is_real_money else ("badge-blue" if not self.spec.get("mode") == "backtest" else "badge"))
        badge_row = QHBoxLayout()
        badge_row.setContentsMargins(0, 0, 0, 0)
        badge_row.setSpacing(6)
        badge_row.addWidget(make_label("交易环境", "muted", size=10, ui=self._ui))
        badge_row.addWidget(env_badge)
        if self.spec.get("scheme_name"):
            badge_row.addSpacing(8)
            badge_row.addWidget(make_label("当前方案：%s" % self.spec.get("scheme_name"), "muted", size=10, ui=self._ui))
        badge_row.addStretch(1)
        root.addLayout(badge_row)

        if self.is_real_money:
            root.addWidget(
                _notice(
                    "真实资金警告：本委托将提交至 OKX 实盘环境并使用真实资金；成交后不可撤销，请再次确认标的、方向、手数与价格。",
                    "danger",
                    title="真实资金交易",
                    ui=self._ui,
                )
            )
        elif self.spec.get("mode") == "backtest":
            root.addWidget(_notice("回测模式不产生实盘委托；若看到此提示请取消。", "warning", ui=self._ui))
        elif str(self.spec.get("adapter_id") or "").lower() == "okx":
            root.addWidget(_notice("OKX 模拟盘：使用交易所模拟交易环境，不涉及真实资金。", "info", ui=self._ui))
        else:
            root.addWidget(_notice("PAPER 模拟盘：本委托仅计入模拟账户，不涉及真实资金。", "info", ui=self._ui))

        # 委托摘要卡
        card = QFrame()
        card.setProperty("role", "card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(13, 10, 13, 11)
        cl.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(7)
        sym_lb = make_label(display_symbol(self.symbol, self.spec), "h2", size=15, bold=True, mono=True, ui=self._ui)
        top.addWidget(sym_lb)
        top.addWidget(make_badge("永续", "badge"))
        top.addStretch(1)
        dir_badge = make_badge(self._action_label, "badge-green" if is_buy_side else "badge-red")
        dir_badge.setFont(font(11, True, False, self._ui))
        top.addWidget(dir_badge)
        cl.addLayout(top)
        cl.addWidget(hline(card))

        prec = int(self.spec.get("price_precision") or 2)
        ref_price = to_float(self.spec.get("ref_price"))
        if self.order_type == "limit":
            price_text = "%s USDT" % fmt_price(self.price, prec)
        else:
            price_text = "市价"
        items = [
            ("订单类型", "限价单" if self.order_type == "limit" else "市价单", False),
            ("手数", "%s 手" % fmt_lots(self.lots), True),
            ("委托价格", price_text, self.order_type == "limit"),
            ("参考价格", ("%s USDT" % fmt_price(ref_price, prec)) if ref_price else "—", True),
            ("预估名义价值", "%s USDT" % fmt_num(self.spec.get("notional"), 2), True),
            ("预估保证金", ("—（平仓释放）" if self.is_close else "%s USDT" % fmt_num(self.spec.get("margin"), 2)), not self.is_close),
            ("预估手续费", "%s USDT" % fmt_num(self.spec.get("fee"), 4), True),
            ("杠杆", "%s×" % fmt_num(self.spec.get("leverage"), 1), True),
        ]
        g = QGridLayout()
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(18)
        g.setVerticalSpacing(7)
        for i, (cap, val, mono) in enumerate(items):
            r, c = divmod(i, 2)
            cell = QVBoxLayout()
            cell.setContentsMargins(0, 0, 0, 0)
            cell.setSpacing(0)
            cell.addWidget(make_label(cap, "muted", size=9, ui=self._ui))
            cell.addWidget(make_label(val, "secondary", size=12, bold=True, mono=mono, ui=self._ui))
            g.addLayout(cell, r, c)
            g.setColumnStretch(c, 1)
        cl.addLayout(g)
        root.addWidget(card)

        if self.is_close:
            pos_lots = to_float(self.spec.get("position_lots"))
            root.addWidget(
                _notice(
                    "平仓委托：将按当前持仓全量平仓（%s 手），成交后释放对应保证金；平仓在未武装时也允许提交。"
                    % fmt_lots(pos_lots if pos_lots is not None else self.lots),
                    "info",
                    ui=self._ui,
                )
            )
        note = make_label(
            "手续费、保证金为估算值，实际以成交回报与账户为准；市价单可能产生滑点。提交后由后端再次执行风控校验。",
            "muted",
            size=10,
            wrap=True,
            ui=self._ui,
        )
        root.addWidget(note)

        self.error_label = make_label("", "down", size=11, wrap=True, selectable=True, ui=self._ui)
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)
        root.addWidget(hline(self))
        row = _footer_row()
        self.cancel_btn = make_button("取消")
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn = make_button("确认提交 · %s" % self._action_label, variant=self._side_tone, min_height=32)
        self.confirm_btn.setDefault(True)
        self.confirm_btn.clicked.connect(self._submit)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.confirm_btn)
        root.addLayout(row)
        self.content_scroll = _scroll_dialog_content(root, object_name="orderConfirmDialogScroll")

    # ------------------------------------------------------------------
    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.cancel_btn.setEnabled(not busy)
        self.confirm_btn.setEnabled(not busy)
        self.confirm_btn.setText("提交中…" if busy else "确认提交 · %s" % self._action_label)

    def _submit(self) -> None:
        if self._busy:
            return
        _set_error_label(self.error_label, "")
        self._set_busy(True)
        run_async(lambda: self.bridge.manual_order(dict(self.payload)), on_ok=self._on_ok, on_error=self._on_err, owner=self)

    def _on_ok(self, result: Any) -> None:
        self._set_busy(False)
        order: Optional[Dict[str, Any]] = None
        if isinstance(result, dict):
            order = result.get("order") if isinstance(result.get("order"), dict) else None
            if order is None and result.get("id"):
                order = result
        if order is None:
            _set_error_label(self.error_label, "后端未返回委托结果，请刷新账户与委托后确认是否已提交。")
            return
        self.order_result = order
        self.result_payload = result if isinstance(result, dict) else {"order": order}
        self.submitted.emit(self.result_payload)
        self.accept()

    def _on_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_busy(False)
        _set_error_label(self.error_label, str(message or "下单失败，请稍后重试"))

    def reject(self) -> None:  # noqa: D401
        if self._busy:
            return
        super().reject()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        if self._busy:
            event.ignore()
            return
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# 收藏管理
# ---------------------------------------------------------------------------
class FavoritesDialog(QDialog):
    """收藏分组与标的归属管理：增删改分组、星标、分配、保存并持久化。"""

    saved = Signal(dict)

    def __init__(
        self,
        bridge: Any,
        favorites: Optional[Dict[str, Any]] = None,
        symbols: Optional[Sequence[Dict[str, Any]]] = None,
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._busy = False
        self.result_data: Optional[Dict[str, Any]] = None
        self._symbols: List[Dict[str, Any]] = list(symbols or [])
        if not self._symbols:
            try:
                self._symbols = list((bridge.bootstrap() or {}).get("symbols") or [])
            except Exception:
                self._symbols = []
        fav = favorites if isinstance(favorites, dict) else {}
        self._groups: List[Dict[str, str]] = []
        for row in fav.get("groups") or []:
            if isinstance(row, dict) and row.get("id") and row.get("name"):
                self._groups.append({"id": str(row["id"]), "name": str(row["name"])})
        self._items: Dict[str, str] = {}
        for sym, gid in (fav.get("items") or {}).items():
            if gid is not None:
                self._items[str(sym)] = str(gid)

        self._star_buttons: Dict[str, QPushButton] = {}
        self._combos: Dict[str, QComboBox] = {}
        self._row_widgets: Dict[str, QWidget] = {}

        p = palette(self._ui)
        self.setWindowTitle("收藏管理")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        width, height, min_w, min_h = _dialog_geometry(800, 580, 760, 500)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self.setStyleSheet(
            _dialog_style(
                self._ui,
                """
QListWidget { background: %(panel)s; border: 1px solid %(border_light)s; border-radius: 3px; padding: 3px; outline: 0; }
QListWidget::item { padding: 7px 8px; border-radius: 3px; color: %(text)s; }
QListWidget::item:hover { background: %(hover)s; }
QListWidget::item:selected { background: %(accent_soft)s; color: %(accent)s; font-weight: 600; }
QScrollArea { background: transparent; border: none; }
""" % p,
            )
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(11)
        root.addWidget(
            _header(
                "收藏管理",
                "维护收藏分组与标的归属；保存后写入收藏配置并立即刷新左侧「行情观察」筛选。",
                None,
                self._ui,
            )
        )
        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._build_groups_card(), 0)
        body.addWidget(self._build_symbols_card(), 1)
        root.addLayout(body, 1)

        self.error_label = make_label("", "down", size=11, wrap=True, selectable=True, ui=self._ui)
        self.error_label.setVisible(False)
        root.addWidget(self.error_label)
        root.addWidget(hline(self))
        hint = make_label("保存后立即生效；分组删除会先确认。", "muted", size=10, ui=self._ui)
        row = _footer_row(left=hint)
        self.cancel_btn = make_button("取消")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = make_button("保存收藏", variant="primary", min_height=30)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.save_btn)
        root.addLayout(row)
        self._refresh_groups()
        self._refresh_rows()

    # ------------------------------------------------------------------ 布局
    def _build_groups_card(self) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        card.setFixedWidth(262)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 11)
        lay.setSpacing(7)
        head = QHBoxLayout()
        head.addWidget(make_label("收藏分组", "h2", size=12, bold=True, ui=self._ui))
        self.group_count_label = make_label("", "muted", size=10, ui=self._ui)
        head.addStretch(1)
        head.addWidget(self.group_count_label)
        lay.addLayout(head)
        lay.addWidget(make_label("选择分组后可重命名或删除；删除时成员移到首个剩余分组。", "muted", size=10, wrap=True, ui=self._ui))
        self.group_list = QListWidget()
        self.group_list.setMinimumHeight(150)
        self.group_list.setToolTip("收藏分组；选择后可在下方编辑名称")
        self.group_list.currentItemChanged.connect(self._on_group_selected)
        lay.addWidget(self.group_list, 1)
        self.group_name_edit = QLineEdit()
        self.group_name_edit.setPlaceholderText("分组名称（1–24 字）")
        self.group_name_edit.setMaxLength(24)
        self.group_name_edit.setClearButtonEnabled(True)
        self.group_name_edit.returnPressed.connect(self._on_add_group)
        lay.addWidget(self.group_name_edit)
        self.group_error = make_label("", "down", size=10, wrap=True, ui=self._ui)
        self.group_error.setVisible(False)
        lay.addWidget(self.group_error)
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.add_group_btn = make_button("添加分组", variant="primary")
        self.add_group_btn.clicked.connect(self._on_add_group)
        row1.addWidget(self.add_group_btn)
        self.rename_group_btn = make_button("重命名所选")
        self.rename_group_btn.clicked.connect(self._on_rename_group)
        row1.addWidget(self.rename_group_btn)
        lay.addLayout(row1)
        self.delete_group_btn = make_button("删除所选分组", variant="danger")
        self.delete_group_btn.clicked.connect(self._on_delete_group)
        lay.addWidget(self.delete_group_btn)
        return card

    def _build_symbols_card(self) -> QFrame:
        card = QFrame()
        card.setProperty("role", "card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 11)
        lay.setSpacing(7)
        head = QHBoxLayout()
        head.addWidget(make_label("标的与分组", "h2", size=12, bold=True, ui=self._ui))
        head.addStretch(1)
        self.fav_count_label = make_label("", "muted", size=10, ui=self._ui)
        head.addWidget(self.fav_count_label)
        lay.addLayout(head)
        lay.addWidget(make_label("点击 ★ 收藏 / 取消收藏，并在下拉框中选择分组；未收藏的标的不参与分组。", "muted", size=10, wrap=True, ui=self._ui))
        self.rows_scroll = QScrollArea()
        self.rows_scroll.setWidgetResizable(True)
        self.rows_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.rows_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.rows_layout = QVBoxLayout(inner)
        self.rows_layout.setContentsMargins(0, 2, 2, 2)
        self.rows_layout.setSpacing(4)
        self.rows_layout.addStretch(1)
        self.rows_scroll.setWidget(inner)
        lay.addWidget(self.rows_scroll, 1)
        return card

    # ------------------------------------------------------------------ 分组
    def _refresh_groups(self) -> None:
        selected = self._current_group_id()
        self.group_list.blockSignals(True)
        self.group_list.clear()
        for g in self._groups:
            n = sum(1 for s, gid in self._items.items() if gid == g["id"])
            item = QListWidgetItem("%s   ·  %d" % (g["name"], n))
            item.setData(Qt.ItemDataRole.UserRole, g["id"])
            self.group_list.addItem(item)
        self.group_list.blockSignals(False)
        self.group_count_label.setText("%d 个分组" % len(self._groups))
        target = -1
        for i, g in enumerate(self._groups):
            if g["id"] == selected:
                target = i
                break
        if target < 0 and self._groups:
            target = 0
        if target >= 0:
            self.group_list.blockSignals(True)
            self.group_list.setCurrentRow(target)
            self.group_list.blockSignals(False)
            self._fill_name_edit()
        else:
            self.group_name_edit.clear()
        self._update_save_enabled()

    def _current_group_id(self) -> Optional[str]:
        item = self.group_list.currentItem() if hasattr(self, "group_list") else None
        if item is None:
            return None
        gid = item.data(Qt.ItemDataRole.UserRole)
        return str(gid) if gid else None

    def _fill_name_edit(self) -> None:
        gid = self._current_group_id()
        for g in self._groups:
            if g["id"] == gid:
                self.group_name_edit.setText(g["name"])
                return

    def _on_group_selected(self, current: Any, previous: Any) -> None:
        self.group_error.setVisible(False)
        if current is not None:
            self._fill_name_edit()

    def _set_group_error(self, text: str) -> None:
        self.group_error.setText(str(text or ""))
        self.group_error.setVisible(bool(text))

    def _validate_name(self, name: str, *, exclude_gid: Optional[str] = None) -> str:
        n = str(name or "").strip()
        if not n:
            raise ValueError("请输入分组名称。")
        if len(n) > 24:
            raise ValueError("分组名称不能超过 24 个字。")
        for g in self._groups:
            if g["id"] != exclude_gid and g["name"] == n:
                raise ValueError("已存在同名分组「%s」，请换一个名称。" % n)
        return n

    def _new_gid(self) -> str:
        existing = {g["id"] for g in self._groups}
        for _ in range(20):
            gid = "g_" + uuid.uuid4().hex[:8]
            if gid not in existing:
                return gid
        return "g_" + uuid.uuid4().hex[:12]

    def _on_add_group(self) -> None:
        self._set_group_error("")
        try:
            name = self._validate_name(self.group_name_edit.text())
        except ValueError as exc:
            self._set_group_error(str(exc))
            return
        gid = self._new_gid()
        self._groups.append({"id": gid, "name": name})
        self.group_name_edit.clear()
        self._rebuild_row_combos(select_gid=gid)
        self._refresh_groups()
        # 选中新建分组
        for i in range(self.group_list.count()):
            it = self.group_list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == gid:
                self.group_list.setCurrentRow(i)
                break
        self.group_name_edit.clear()

    def _on_rename_group(self) -> None:
        self._set_group_error("")
        gid = self._current_group_id()
        if gid is None:
            self._set_group_error("请先在左侧选择要重命名的分组。")
            return
        try:
            name = self._validate_name(self.group_name_edit.text(), exclude_gid=gid)
        except ValueError as exc:
            self._set_group_error(str(exc))
            return
        for g in self._groups:
            if g["id"] == gid:
                g["name"] = name
                break
        self._rebuild_row_combos(select_gid=gid)
        self._refresh_groups()
        self.group_name_edit.setText(name)

    def _on_delete_group(self) -> None:
        self._set_group_error("")
        gid = self._current_group_id()
        if gid is None:
            self._set_group_error("请先在左侧选择要删除的分组。")
            return
        group = next((g for g in self._groups if g["id"] == gid), None)
        if group is None:
            return
        members = [s for s, g in self._items.items() if g == gid]
        remaining = [g for g in self._groups if g["id"] != gid]
        if remaining:
            target = remaining[0]
            message = (
                "确认删除分组「%s」？\n\n该分组下的 %d 个标的将移动到首个剩余分组「%s」；其他分组不受影响。"
                % (group["name"], len(members), target["name"])
            )
        else:
            target = None
            message = (
                "确认删除最后一个分组「%s」？\n\n该分组下的 %d 个标的将取消收藏（不再属于任何分组）。"
                % (group["name"], len(members))
            )
        dlg = ConfirmDialog(
            self,
            title="删除收藏分组",
            message=message,
            ok_text="删除分组",
            cancel_text="取消",
            danger=True,
            ui=self._ui,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._remove_group(gid, target["id"] if target else None)

    def _remove_group(self, gid: str, target_gid: Optional[str]) -> None:
        self._groups = [g for g in self._groups if g["id"] != gid]
        for sym in list(self._items.keys()):
            if self._items[sym] == gid:
                if target_gid:
                    self._items[sym] = target_gid
                else:
                    self._items.pop(sym, None)
        self._rebuild_row_combos()
        self._refresh_groups()
        self._refresh_rows()

    # ------------------------------------------------------------------ 标的行
    def _rebuild_row_combos(self, select_gid: Optional[str] = None) -> None:
        for sym, combo in self._combos.items():
            current = select_gid or (self._items.get(sym) or combo.currentData())
            combo.blockSignals(True)
            combo.clear()
            for g in self._groups:
                combo.addItem(g["name"], g["id"])
            if self._items.get(sym) in {g["id"] for g in self._groups}:
                idx = combo.findData(self._items[sym])
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            elif current is not None:
                idx = combo.findData(current)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            combo.blockSignals(False)
            combo.setEnabled(bool(self._star_buttons.get(sym) and self._star_buttons[sym].isChecked()) and bool(self._groups))

    def _refresh_rows(self) -> None:
        # 首次建行；之后只同步状态
        if not self._star_buttons:
            clear_layout(self.rows_layout)
            for meta in self._symbols:
                sym = str(meta.get("symbol") or "")
                if not sym:
                    continue
                row = QFrame()
                row.setObjectName("favSymbolRow")
                row.setStyleSheet(
                    "QFrame#favSymbolRow { background: %s; border: 1px solid %s; border-radius: 3px; }"
                    % (palette(self._ui)["panel"], palette(self._ui)["border_light"])
                )
                h = QHBoxLayout(row)
                h.setContentsMargins(6, 6, 8, 6)
                h.setSpacing(7)
                star = QPushButton("☆")
                star.setProperty("variant", "star")
                star.setCheckable(True)
                star.setCursor(Qt.CursorShape.PointingHandCursor)
                star.setFixedWidth(28)
                star.setToolTip("点击收藏 / 取消收藏")
                star.setAccessibleName("收藏 %s" % display_symbol(sym, meta))
                h.addWidget(star)
                col = QVBoxLayout()
                col.setContentsMargins(0, 0, 0, 0)
                col.setSpacing(0)
                col.addWidget(make_label(display_symbol(sym, meta), "secondary", size=12, bold=True, mono=True, ui=self._ui))
                nm = str(meta.get("name") or "")
                col.addWidget(make_label(("%s · 永续" % nm) if nm else "永续", "muted", size=9, ui=self._ui))
                h.addLayout(col)
                h.addStretch(1)
                combo = QComboBox()
                combo.setMinimumWidth(128)
                combo.setToolTip("选择收藏分组")
                h.addWidget(combo)
                self._star_buttons[sym] = star
                self._combos[sym] = combo
                self._row_widgets[sym] = row
                self.rows_layout.addWidget(row)
                star.toggled.connect(lambda checked, s=sym: self._on_star_toggled(s, checked))
                combo.currentIndexChanged.connect(lambda _idx, s=sym: self._on_combo_changed(s))
            self.rows_layout.addStretch(1)
        # 同步显示
        for sym, star in self._star_buttons.items():
            starred = sym in self._items and self._items[sym] in {g["id"] for g in self._groups}
            if not starred and sym in self._items:
                # 指向已不存在分组的条目：自动取消收藏，保证保存合法
                self._items.pop(sym, None)
            star.blockSignals(True)
            star.setChecked(starred)
            star.setText("★" if starred else "☆")
            star.blockSignals(False)
        self._rebuild_row_combos()
        for sym, combo in self._combos.items():
            starred = sym in self._items
            gid = self._items.get(sym)
            if starred:
                idx = combo.findData(gid)
                if idx >= 0:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(idx)
                    combo.blockSignals(False)
            combo.setEnabled(starred and bool(self._groups))
        self.fav_count_label.setText("%d / %d 已收藏" % (len(self._items), len(self._symbols)))
        # 更新分组计数
        if self._groups:
            selected = self._current_group_id()
            self.group_list.blockSignals(True)
            for i, g in enumerate(self._groups):
                it = self.group_list.item(i)
                if it is not None:
                    it.setText("%s   ·  %d" % (g["name"], sum(1 for s, gid in self._items.items() if gid == g["id"])))
            self.group_list.blockSignals(False)
            self._refresh_groups()

    def _on_star_toggled(self, symbol: str, checked: bool) -> None:
        star = self._star_buttons.get(symbol)
        combo = self._combos.get(symbol)
        if star is None or combo is None:
            return
        self._set_group_error("")
        if checked:
            if not self._groups:
                star.blockSignals(True)
                star.setChecked(False)
                star.setText("☆")
                star.blockSignals(False)
                self._set_group_error("请先在左侧添加至少一个收藏分组，再收藏标的。")
                return
            gid = combo.currentData() or self._groups[0]["id"]
            self._items[symbol] = str(gid)
            star.setText("★")
            combo.setEnabled(True)
            idx = combo.findData(gid)
            if idx >= 0:
                combo.blockSignals(True)
                combo.setCurrentIndex(idx)
                combo.blockSignals(False)
        else:
            self._items.pop(symbol, None)
            combo.setEnabled(False)
            star.setText("☆")
        self._refresh_counts_only()

    def _on_combo_changed(self, symbol: str) -> None:
        combo = self._combos.get(symbol)
        star = self._star_buttons.get(symbol)
        if combo is None or star is None:
            return
        if star.isChecked() and combo.currentData():
            self._items[symbol] = str(combo.currentData())
            self._refresh_counts_only()

    def _refresh_counts_only(self) -> None:
        if not self._groups:
            self.fav_count_label.setText("%d / %d 已收藏" % (len(self._items), len(self._symbols)))
            return
        for i, g in enumerate(self._groups):
            it = self.group_list.item(i)
            if it is not None:
                it.setText("%s   ·  %d" % (g["name"], sum(1 for s, gid in self._items.items() if gid == g["id"])))
        self.fav_count_label.setText("%d / %d 已收藏" % (len(self._items), len(self._symbols)))
        self._update_save_enabled()

    def _update_save_enabled(self) -> None:
        if hasattr(self, "save_btn"):
            self.save_btn.setEnabled(not self._busy)

    # ------------------------------------------------------------------ 保存
    def build_favorites(self) -> Dict[str, Any]:
        valid = {g["id"] for g in self._groups}
        items = {s: g for s, g in self._items.items() if g in valid and s in {str(m.get("symbol")) for m in self._symbols}}
        return {"groups": [{"id": g["id"], "name": g["name"]} for g in self._groups], "items": items}

    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.save_btn.setEnabled(not busy)
        self.save_btn.setText("保存中…" if busy else "保存收藏")
        self.cancel_btn.setEnabled(not busy)

    def _on_save(self) -> None:
        if self._busy:
            return
        _set_error_label(self.error_label, "")
        data = self.build_favorites()
        self._set_busy(True)
        run_async(
            lambda: self.bridge.update_favorites(data),
            on_ok=self._on_saved,
            on_error=self._on_save_err,
            owner=self,
        )

    def _on_saved(self, result: Any) -> None:
        self._set_busy(False)
        saved = result.get("favorites", result) if isinstance(result, dict) else result
        if not isinstance(saved, dict):
            saved = self.build_favorites()
        self.result_data = saved
        self.saved.emit(saved)
        self.accept()

    def _on_save_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._set_busy(False)
        _set_error_label(self.error_label, str(message or "保存收藏失败"))

    def reject(self) -> None:  # noqa: D401
        if self._busy:
            return
        super().reject()


# ---------------------------------------------------------------------------
# 帮助
# ---------------------------------------------------------------------------
class HelpDialog(QDialog):
    """快捷键 / 使用提示 / 风险提示。"""

    _TEMPLATE = """<html><head><meta charset="utf-8"><style>
body { color: __TEXT__; font-family: '__FONT__'; font-size: 13px; line-height: 1.55; }
h2 { color: __TEXT__; font-size: 15px; font-weight: 700; margin: 16px 0 6px 0; }
h3 { color: __ACCENT__; font-size: 13px; font-weight: 700; margin: 12px 0 4px 0; }
p { margin: 4px 0 8px 0; color: __SECONDARY__; }
.muted { color: __MUTED__; font-size: 12px; }
table { border-collapse: collapse; margin: 4px 0 10px 0; }
td { padding: 4px 16px 4px 0; vertical-align: top; color: __SECONDARY__; }
.key { color: __ACCENT__; font-family: 'Bahnschrift', 'Consolas', monospace; font-weight: 700; font-size: 13px; }
.warn { background-color: __WARN_BG__; border: 1px solid __WARN_BORDER__; padding: 10px 12px; color: __TEXT__; }
.tip { background-color: __INFO_BG__; border: 1px solid __INFO_BORDER__; padding: 10px 12px; color: __TEXT__; }
li { margin: 3px 0; color: __SECONDARY__; }
b { color: __TEXT__; }
</style></head><body>
<h2>快速上手</h2>
<ol>
<li><b>看行情</b>：左侧「行情观察」选择标的（搜索 / 全部 / ★ 收藏 / 分组筛选）；中间主图支持连续缩放与拖拽。</li>
<li><b>看图</b>：滚轮缩放时间跨度，<b>鼠标移到右侧价格轴上滚轮连续调 K 线高度（Y 轴比例）</b>，Shift+滚轮调整蜡烛实体宽度，左键拖拽同时平移时间与价格；双击或 R 重置；D 在主图与实时深度图之间切换。</li>
<li><b>指标与价格范围</b>：点击主图工具条最右的「⚙ 指标」按钮打开指标设置：主图 MA / EMA / BOLL 叠加、副图 MACD（默认）/ RSI / KDJ / ATR / 无、以及价格范围（默认「锁定初始区间（推荐）」；另有「全部数据固定」与「可见范围（旧行为）」）。参数校验通过后点「应用」保存到 ui.chart 并即时重绘。</li>
<li><b>模拟交易</b>：默认 PAPER 模拟盘。点击顶部「实盘总开关」，输入确认短语完成武装；武装后「买入开多 / 卖出开空」可用，每笔委托都会弹出二次确认框；平仓不要求武装，但仍需确认。</li>
<li><b>自动交易</b>：仅在实盘模式且已武装时可开启；开启前会展示当前方案、手数、监控标的、反手与风控摘要。关闭总开关会同时关闭自动交易。</li>
<li><b>策略与回测</b>：底部「策略因子」查看当前方案因子矩阵、信号逻辑与最新信号；「策略工坊」(G) 编辑因子/条件并保存回测；「回测报告」查看权益曲线与交易明细。</li>
<li><b>图标盘中</b>：底部「深度盘口」显示 16 档买卖盘与逐笔成交，并明确标注真实（OKX）/ 模拟（PAPER 重建）/ 回测合成来源。</li>
<li><b>其它</b>：收藏管理维护分组与星标；设置 (S) 配置图表叠加、默认手数、订单类型并查看数据路径与热键；运行日志支持类别筛选。</li>
</ol>
<h2>快捷键（来自 ui.hotkeys）</h2>
<table>__HOTKEYS__</table>
<p class="muted">输入框聚焦或模态对话框打开时，单键热键不会触发，避免误操作。</p>
<h2>图表指标与悬停</h2>
<ul>
<li><b>本地计算</b>：MA / EMA / BOLL / MACD / RSI / KDJ / ATR / CCI / Williams %R / ROC / MFI / OBV / ADX / TRIX / AO 均基于 K 线本地计算；OKX 公共 API 只提供 OHLCV，不请求任何第三方指标服务。</li>
<li><b>⚙ 指标</b>：位于 K 线画布右上角（1366 / 1180 窗口下仍可见）。主图可叠加 MA（默认 5/10/20）、EMA（默认 12/26 关）、BOLL（默认 20×2.0 关）；副图默认 MACD 12/26/9，可切 RSI 14、KDJ 9/3/3、ATR 14、v5 新增 CCI(20) / Williams %R(14) / ROC(12) / MFI(14) / OBV / ADX(14) / TRIX(12) / 动量震荡 AO(5,34)（新副图使用标准默认参数、无额外控件）或关闭。周期支持逗号 / 空格分隔（1–8 个，2–200 整数）；MACD 慢线必须大于快线。</li>
<li><b>价格范围</b>：默认「锁定初始区间（推荐）」——按打开 / 重置时的默认可见窗口锁定价格范围（上下留 8% 边距），平移 / 时间缩放不会改变 K 线纵向高度比例；「全部数据固定」使用全部已加载 K 线的最高 / 最低价固定范围（历史极值会压缩近端 K 线）；「可见范围（旧行为）」才会随可见 K 线重算。</li>
<li><b>悬停 OHLC</b>：鼠标移到 K 线时，左上角显示该 K 线的开 / 高 / 低 / 收（OHLC）与时间；<b>未完成 K 线不显示收盘价</b>（显示「未完成 / 形成中」），避免把未收盘价当作收盘价。</li>
<li><b>自定义指标中心（AI 自定义指标 / Pine Script v6 / JSON / 社区指标库）</b>：指标设置 →「✨ 自定义指标中心…」，或直达「🌐 社区指标库…」「</> Pine / JSON 自定义…」。社区指标库支持搜索、分类筛选、代码/参数预览、复制代码与「加入图表」（source=community，重复添加自动追加 id 后缀）；Pine Script v6 / JSON 编辑器支持模板、校验（显示 errors / name / kind / plots / 绘图）、从 .pine/.json 文件导入（JSON 支持单个或 {indicators:[...]} 批量）、校验通过后「加入图表」（source=user）；Pine 完整语法支持 UDT / 数组 / 用户函数 / 循环 / switch 与图表绘图对象（标签 / 方框 / 线段 / 表格 / 背景色 / 形状标记，仅 overlay 主图叠加）；AI 自定义指标保留自然语言 + 本地示例/演示，并新增输出格式 自动 / Pine Script v6 / JSON 公式。已添加列表保留启用 / 停用 / 删除并显示 engine 与来源徽标，立即保存到 ui.chart.custom_indicators 并重绘。</li>
<li><b>自定义指标编写指引</b>：见 docs/CUSTOM_INDICATORS_GUIDE.md（Pine Script v6 完整语法：UDT / 数组 / 用户函数 / 循环 / switch / 图表绘图对象——标签 / 方框 / 线段 / 表格 / 背景色 / 形状标记；JSON 公式、社区指标库格式、因子公式与限制）；编辑器「编写指引」按钮会提示该路径。公式/脚本在本地计算，仅用于显示 / 研究参考，不参与策略、回测或下单；AI 生成需先到 设置 → 智能体 API 配置 AI API Key，未配置时可用「本地演示生成（非 AI）」或本地示例（非 AI 生成）体验。</li>
</ul>
<h2>实盘安全闸门</h2>
<ul>
<li><b>实盘总开关</b>：只有实盘模式可开启；必须逐字输入确认短语 <span class="key">__PHRASE__</span>（完全匹配）。</li>
<li><b>真实资金</b>：仅当交易适配器为真实资金（OKX live）时显示红色警告；此时还必须满足环境变量闸门 <span class="key">__ENV__</span>，否则禁止提交。</li>
<li><b>模式切换</b>：切回测模式前会确认，实盘引擎停止、自动交易与总开关解除；已有持仓不受影响。切回实盘后总开关恒为关闭。</li>
<li><b>风控</b>：单笔/持仓名义、最大回撤、连续亏损、单分钟订单数、价格偏离等由后端风控实时校验；熔断后可在设置 → 风险提示中解除。</li>
<li><b>杠杆选择</b>：点击下单票的杠杆徽标（如「杠杆 3× · 最大 100×」）打开悬浮弹层：快捷倍数 / 自定义整数（1–最大杠杆）。仅 OKX 实盘账户可调整（cross，多空同时生效，需交易权限的 API Key）；Paper 模拟盘固定 5×，回测不适用。只读 / 无交易权限的 Key 设置失败时，弹层保持打开并内联提示「修改杠杆需要交易权限的 API Key」，不会假装成功。</li>
</ul>
<h2>风险提示</h2>
<div class="warn">
<p style="margin:0"><b>本软件仅用于量化研究与技术演示，不构成任何投资建议。</b> 回测收益不代表未来表现；历史数据可能不完整或含合成数据。PAPER 模拟盘不涉及真实资金。OKX 实盘通道尚未完成真网验收，真实资金交易前请自行完成网关联调、额度核对与风险评估；由此产生的任何损失由使用者自行承担。</p>
</div>
<p class="muted">数据与配置保存在本机数据目录；终端不加载任何远程页面。当前数据源：__SOURCE__；交易环境：__ENV_LABEL__。</p>
</body></html>"""

    def __init__(
        self,
        ui: Optional[Dict[str, Any]] = None,
        bootstrap: Optional[Dict[str, Any]] = None,
        snapshot: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._boot = bootstrap or {}
        p = palette(self._ui)
        hk = self._ui.get("hotkeys") if isinstance(self._ui.get("hotkeys"), dict) else {}
        hk_rows = []
        for key, name, desc in HOTKEY_META:
            kt = str(hk.get(key) or "—")
            hk_rows.append(
                "<tr><td><span class='key'>%s</span></td><td><b>%s</b></td><td class='muted'>%s</td></tr>"
                % (self._esc(kt), self._esc(name), self._esc(desc))
            )
        for key, val in hk.items():
            if key not in {k for k, _, _ in HOTKEY_META}:
                hk_rows.append(
                    "<tr><td><span class='key'>%s</span></td><td><b>%s</b></td><td class='muted'>%s</td></tr>"
                    % (self._esc(str(val)), self._esc(str(key)), "自定义热键")
                )
        live = self._boot.get("live") if isinstance(self._boot.get("live"), dict) else {}
        env = env_state(snapshot or {}, self._boot)
        ds = self._boot.get("data_source") if isinstance(self._boot.get("data_source"), dict) else {}
        source = "合成研究行情" if ds.get("is_demo", True) else str(ds.get("active") or "—")
        env_line = "%s=%s" % (live.get("real_money_env_var") or "TRADINGFLOW_LIVE_CONFIRM", live.get("real_money_env_value") or "YES")
        html = (
            self._TEMPLATE.replace("__TEXT__", p["text"])
            .replace("__SECONDARY__", p["text_secondary"])
            .replace("__MUTED__", p["muted"])
            .replace("__ACCENT__", p["accent"])
            .replace("__FONT__", p["font_ui"])
            .replace("__WARN_BG__", p["down_soft"] if False else _soft(p["warning"], 28))
            .replace("__WARN_BORDER__", _soft(p["warning"], 150))
            .replace("__INFO_BG__", p["accent_soft"])
            .replace("__INFO_BORDER__", _soft(p["accent"], 110))
            .replace("__HOTKEYS__", "".join(hk_rows))
            .replace("__PHRASE__", self._esc(str(live.get("confirm_phrase") or "ARM LIVE TRADING")))
            .replace("__ENV__", self._esc(env_line))
            .replace("__SOURCE__", self._esc(source))
            .replace("__ENV_LABEL__", self._esc(str(env.get("label") or "—")))
        )

        self.setWindowTitle("帮助与快捷键")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        width, height, min_w, min_h = _dialog_geometry(760, 660, 700, 480)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self.setStyleSheet(_dialog_style(self._ui))
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(11)
        root.addWidget(_header("帮助与快捷键", "操盘流程、风控闸门与风险提示；快捷键以当前 ui.hotkeys 配置为准。", "info", self._ui))
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setReadOnly(True)
        self.browser.setHtml(html)
        self.browser.setStyleSheet(
            "QTextBrowser { background: %s; border: 1px solid %s; border-radius: 3px; padding: 4px 10px; }"
            % (p["panel"], p["border_light"])
        )
        root.addWidget(self.browser, 1)
        row = _footer_row()
        self.close_btn = make_button("关闭", variant="primary")
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.accept)
        row.addWidget(self.close_btn)
        root.addLayout(row)

    @staticmethod
    def _esc(text: str) -> str:
        return (
            str(text)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )


__all__ = [
    "ConfirmDialog",
    "ErrorDialog",
    "ArmDialog",
    "AutoTradeDialog",
    "OrderConfirmDialog",
    "FavoritesDialog",
    "SettingsDialog",
    "HelpDialog",
    "confirm",
    "show_error",
    "HOTKEY_META",
]
