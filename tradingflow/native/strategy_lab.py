"""原生「策略实验室」：参数寻优、前向验证、组合回测与逐笔/订单流回放。

所有后端寻优/回测调用均通过 ``run_async`` 执行；本模块只负责 Qt 展示、纯 UI 回放、
最佳参数应用和组合 JSON 导出。类名/对象名保持稳定，便于原生自动化测试与截图。
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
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
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .ai_errors import (
    UNCONFIGURED_TEXT as _UNCONFIGURED_TEXT,
    ai_error_code as _ai_error_code,
    ai_error_text as _ai_error_text,
    ai_is_unconfigured as _ai_is_unconfigured,
    redact_sensitive as _redact_sensitive,
)
from .bridge import error_text, run_async
from .strategy_search import (
    MAX_SEARCH_VALUES as _MAX_SEARCH_VALUES,
    estimate_combination_count,
    expand_search_space_values as _expand_values,
    extract_search_space,
    factor_search_space_map,
    finite_number as _number,
)
from ..timeframes import TF_MS, align_time

# 兼容回导：保留历史 strategy_lab 模块级名字（含私有 helper），面板实现位于独立模块。
from . import strategy_lab_panel as _strategy_lab_panel
from .strategy_lab_helpers import (
    _MAX_REPLAY_EVENTS,
    _METRICS,
    _OBJECTIVES,
    _SOURCES,
    _TIMEFRAMES,
    _canonical_hash,
    _compact_json,
    _dict,
    _dialog_geometry,
    _escape,
    _expand_synthetic_ohlcv,
    _flatten_params,
    _fmt,
    _fmt_time,
    _leg_key,
    _local_trials,
    _metric_rows,
    _metrics_dict,
    _response_error,
    _set_table,
    apply_best_to_scheme,
)
from .strategy_lab_panel import StrategyLabPanel

__all__ = ["StrategyLabPanel", "StrategyLabDialog", "AIAutoOptimizeDialog", "extract_search_space", "apply_best_to_scheme"]


class StrategyLabDialog(QDialog):
    """独立策略实验室窗口。"""

    schemeApplied = Signal(object)

    def __init__(self, bridge: Any, scheme: Optional[Dict[str, Any]] = None, *, scheme_id: Optional[str] = None, parent: Optional[QWidget] = None, ui: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(parent)
        self.setObjectName("strategyLabDialog")
        self.setWindowTitle("策略实验室 · TradingFlow")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        width, height, min_w, min_h = _dialog_geometry(1240, 780, 980, 520)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.panel = StrategyLabPanel(bridge, scheme, scheme_id=scheme_id, parent=self, ui=ui)
        self.panel.schemeApplied.connect(self.schemeApplied.emit)
        layout.addWidget(self.panel, 1)
        footer = QFrame(self)
        footer.setObjectName("strategyLabDialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 6, 12, 6)
        footer_layout.addStretch(1)
        self.close_btn = QPushButton("关闭", footer)
        self.close_btn.setObjectName("strategyLabCloseBtn")
        self.close_btn.clicked.connect(self.close)
        footer_layout.addWidget(self.close_btn)
        layout.addWidget(footer)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.panel.shutdown()
        super().closeEvent(event)


class AIAutoOptimizeDialog(QDialog):
    """本地候选 vs 智能体建议的自动对照寻优对话框。"""

    bestApplied = Signal(object)

    def __init__(
        self,
        *,
        bridge: Any,
        scheme: Dict[str, Any],
        scheme_id: Optional[str] = None,
        search_space: Optional[List[Dict[str, Any]]] = None,
        objective: str = "total_return_pct",
        max_trials: int = 50,
        timeframe: str = "15m",
        bars: int = 1200,
        source: Optional[str] = None,
        parent: Optional[QWidget] = None,
        ui: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("aiAutoOptimizeDialog")
        self.setWindowTitle("AI 自动对照寻优 · 策略工坊")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._bridge = bridge
        self._ui = ui or {}
        self._c = theme.palette(self._ui)
        self._scheme = copy.deepcopy(scheme) if isinstance(scheme, dict) else {}
        self._scheme_id = str(scheme_id or self._scheme.get("id") or "") or None
        self._search_space = copy.deepcopy(search_space or [])
        self._objective = str(objective or "total_return_pct")
        self._max_trials = max(1, min(200, int(max_trials)))
        self._timeframe = str(timeframe or "15m")
        self._bars = int(bars)
        self._source = source
        self._running = False
        self._token = 0
        self._result: Dict[str, Any] = {}
        self._applied_scheme: Optional[Dict[str, Any]] = None
        self._ai_configured: Optional[bool] = None
        try:
            getter = getattr(bridge, "ai_settings", None)
            if callable(getter):
                settings = getter() or {}
                if isinstance(settings, dict) and "configured" in settings:
                    self._ai_configured = bool(settings.get("configured"))
        except Exception:
            self._ai_configured = None
        width, height, min_w, min_h = _dialog_geometry(1120, 760, 900, 500)
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self._build_ui()
        self.setStyleSheet(self._build_qss())
        self._update_buttons()
        if self._ai_configured is False:
            self.unconfigured_label.setText(_UNCONFIGURED_TEXT + "。可先运行「仅本地寻优」查看候选，或配置 AI 后再试。")
            self.unconfigured_label.show()

    @property
    def applied_scheme(self) -> Optional[Dict[str, Any]]:
        return self._applied_scheme

    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QDialog#aiAutoOptimizeDialog {{ background: {c['bg']}; }}
        QFrame#aiAutoHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QFrame#aiAutoFooter {{ background: {c['toolbar']}; border: none; border-top: 1px solid {c['toolbar_border']}; }}
        QLabel#aiAutoTitle {{ font-size: 19px; font-weight: 700; color: {c['text']}; }}
        QLabel#aiAutoEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QLabel#aiAutoSection {{ font-size: 12px; font-weight: 700; color: {c['text']}; }}
        QLabel#aiAutoHint {{ color: {c['muted']}; font-size: 10px; }}
        QLabel#aiAutoSummary {{ color: {c['text_secondary']}; font-size: 11px; }}
        QFrame#aiAutoCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#aiAutoWarn {{ background: #FFF4DE; border: 1px solid #E8CC96; border-radius: 4px; }}
        QLabel#aiAutoWarnText {{ color: {c['warning']}; font-size: 11px; }}
        QFrame#aiAutoError {{ background: {c['down_soft']}; border: 1px solid #F1C2C4; border-radius: 4px; }}
        QLabel#aiAutoErrorText {{ color: {c['down']}; font-size: 11px; }}
        QProgressBar#aiAutoBusy {{ background: {c['border_light']}; border: none; min-height: 3px; max-height: 3px; }}
        QProgressBar#aiAutoBusy::chunk {{ background: {c['accent']}; }}
        QScrollArea#aiAutoScroll {{ background: transparent; border: none; }}
        """

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        header = QFrame(self)
        header.setObjectName("aiAutoHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(18, 10, 18, 9)
        eyebrow = QLabel("AI AUTO OPTIMIZE · LOCAL vs AGENT", header)
        eyebrow.setObjectName("aiAutoEyebrow")
        title = QLabel("AI 自动对照寻优", header)
        title.setObjectName("aiAutoTitle")
        title.setFont(theme.font(19, bold=True, ui=self._ui))
        header_layout.addWidget(eyebrow)
        header_layout.addWidget(title)
        self.meta_label = QLabel("", header)
        self.meta_label.setObjectName("aiAutoHint")
        self.meta_label.setWordWrap(True)
        self.meta_label.setText("方案 %s · 目标 %s · 最多 %d 次试验 · %s · %d 根" % (self._scheme.get("name") or self._scheme.get("id") or "—", self._objective, self._max_trials, self._timeframe, self._bars))
        header_layout.addWidget(self.meta_label)
        root.addWidget(header)

        scroll = QScrollArea(self)
        scroll.setObjectName("aiAutoScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("aiAutoContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(8)
        self.unconfigured_label = QLabel("", content)
        self.unconfigured_label.setObjectName("aiAutoWarnText")
        self.unconfigured_label.setWordWrap(True)
        self.unconfigured_label.hide()
        layout.addWidget(self.unconfigured_label)
        self.error_banner = QFrame(content)
        self.error_banner.setObjectName("aiAutoError")
        error_layout = QHBoxLayout(self.error_banner)
        self.error_label = QLabel("", self.error_banner)
        self.error_label.setObjectName("aiAutoErrorText")
        self.error_label.setWordWrap(True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        error_layout.addWidget(self.error_label, 1)
        self.error_banner.hide()
        layout.addWidget(self.error_banner)

        input_card = QFrame(content)
        input_card.setObjectName("aiAutoCard")
        input_layout = QVBoxLayout(input_card)
        input_layout.setContentsMargins(10, 8, 10, 8)
        input_layout.addWidget(QLabel("智能体优化目标（可选）", input_card))
        self.instruction_edit = QPlainTextEdit(input_card)
        self.instruction_edit.setObjectName("aiAutoInstructionEdit")
        self.instruction_edit.setPlaceholderText("例如：在样本外保持正收益，优先降低回撤与过拟合…")
        self.instruction_edit.setFixedHeight(64)
        input_layout.addWidget(self.instruction_edit)
        layout.addWidget(input_card)

        local_card = QFrame(content)
        local_card.setObjectName("aiAutoCard")
        local_layout = QVBoxLayout(local_card)
        local_layout.setContentsMargins(10, 8, 10, 8)
        local_layout.addWidget(QLabel("本地候选 Top", local_card))
        self.local_top_table = QTableWidget(local_card)
        self.local_top_table.setObjectName("aiAutoLocalTopTable")
        self.local_top_table.setColumnCount(7)
        self.local_top_table.setHorizontalHeaderLabels(["#", "参数", "收益%", "回撤%", "Sharpe", "盈利因子", "交易数"])
        self.local_top_table.verticalHeader().setVisible(False)
        self.local_top_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.local_top_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.local_top_table.setAlternatingRowColors(True)
        self.local_top_table.setMinimumHeight(120)
        self.local_top_table.setMaximumHeight(240)
        local_layout.addWidget(self.local_top_table)
        layout.addWidget(local_card)

        ai_card = QFrame(content)
        ai_card.setObjectName("aiAutoCard")
        ai_layout = QVBoxLayout(ai_card)
        ai_layout.setContentsMargins(10, 8, 10, 8)
        ai_layout.addWidget(QLabel("智能体建议", ai_card))
        self.ai_summary_label = QLabel("尚未获得智能体建议。", ai_card)
        self.ai_summary_label.setObjectName("aiAutoSummary")
        self.ai_summary_label.setWordWrap(True)
        self.ai_summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ai_layout.addWidget(self.ai_summary_label)
        self.ai_params_label = QLabel("", ai_card)
        self.ai_params_label.setObjectName("aiAutoHint")
        self.ai_params_label.setWordWrap(True)
        self.ai_params_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ai_layout.addWidget(self.ai_params_label)
        self.ai_warnings_label = QLabel("", ai_card)
        self.ai_warnings_label.setObjectName("aiAutoWarnText")
        self.ai_warnings_label.setWordWrap(True)
        ai_layout.addWidget(self.ai_warnings_label)
        layout.addWidget(ai_card)

        compare_card = QFrame(content)
        compare_card.setObjectName("aiAutoCard")
        compare_layout = QVBoxLayout(compare_card)
        compare_layout.setContentsMargins(10, 8, 10, 8)
        compare_layout.addWidget(QLabel("对照指标", compare_card))
        self.comparison_table = QTableWidget(compare_card)
        self.comparison_table.setObjectName("aiAutoComparisonTable")
        self.comparison_table.setColumnCount(4)
        self.comparison_table.setHorizontalHeaderLabels(["指标", "本地最佳", "智能体结果", "最终最佳"])
        self.comparison_table.verticalHeader().setVisible(False)
        self.comparison_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.comparison_table.setAlternatingRowColors(True)
        self.comparison_table.setMinimumHeight(150)
        compare_layout.addWidget(self.comparison_table)
        layout.addWidget(compare_card)
        layout.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        footer = QFrame(self)
        footer.setObjectName("aiAutoFooter")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(0)
        self.busy_bar = QProgressBar(footer)
        self.busy_bar.setObjectName("aiAutoBusy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedHeight(3)
        self.busy_bar.hide()
        footer_layout.addWidget(self.busy_bar)
        row = QHBoxLayout()
        row.setContentsMargins(16, 7, 16, 7)
        row.setSpacing(8)
        self.status_label = QLabel("本地寻优与 AI 建议只生成候选，不自动保存或下单。", footer)
        self.status_label.setObjectName("aiAutoHint")
        self.status_label.setWordWrap(True)
        row.addWidget(self.status_label, 1)
        self.local_only_btn = QPushButton("仅运行本地寻优", footer)
        self.local_only_btn.setObjectName("aiAutoLocalOnlyBtn")
        self.local_only_btn.clicked.connect(lambda: self._start(local_only=True))
        row.addWidget(self.local_only_btn)
        self.cancel_btn = QPushButton("取消", footer)
        self.cancel_btn.setObjectName("aiAutoCancelBtn")
        self.cancel_btn.clicked.connect(self._on_cancel)
        row.addWidget(self.cancel_btn)
        self.apply_btn = QPushButton("应用最佳", footer)
        self.apply_btn.setObjectName("aiAutoApplyBestBtn")
        self.apply_btn.setProperty("variant", "primary")
        self.apply_btn.clicked.connect(self._on_apply)
        row.addWidget(self.apply_btn)
        self.start_btn = QPushButton("开始 AI 对照寻优", footer)
        self.start_btn.setObjectName("aiAutoStartBtn")
        self.start_btn.setProperty("variant", "primary")
        self.start_btn.clicked.connect(lambda: self._start(local_only=False))
        row.addWidget(self.start_btn)
        footer_layout.addLayout(row)
        root.addWidget(footer)

    def _payload(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"scheme": copy.deepcopy(self._scheme), "search_space": copy.deepcopy(self._search_space), "objective": self._objective, "max_trials": self._max_trials, "timeframe": self._timeframe, "bars": self._bars, "instruction": self.instruction_edit.toPlainText().strip()[:500], "rounds": 2}
        if self._scheme_id:
            payload["scheme_id"] = self._scheme_id
        if self._source:
            payload["source"] = self._source
        return payload

    def _start(self, *, local_only: bool) -> None:
        if self._running:
            return
        method_name = "optimize_strategy" if local_only else "ai_auto_optimize_strategy"
        method = getattr(self._bridge, method_name, None)
        if not callable(method):
            self._show_error("当前版本不支持此能力（bridge.%s 不可用）" % method_name)
            return
        payload = self._payload()
        if local_only:
            payload.pop("instruction", None)
            payload.pop("rounds", None)
            payload["forward"] = False
        self._running = True
        self._token += 1
        token = self._token
        self._clear_error()
        self._update_buttons()
        self.status_label.setText("正在后台运行本地寻优…" if local_only else "正在后台运行本地寻优并请求智能体建议…")

        def work() -> Any:
            return method(copy.deepcopy(payload))

        def ok(response: Any) -> None:
            if token != self._token:
                return
            self._running = False
            self._update_buttons()
            error = _response_error(response)
            if error:
                info: Dict[str, Any] = {}
                if isinstance(response, dict):
                    raw_error = response.get("error")
                    if isinstance(raw_error, dict):
                        info = {"code": raw_error.get("code") or "", "details": raw_error.get("details") or {}}
                    elif response.get("code"):
                        info = {"code": response.get("code")}
                self._handle_error(error, info)
                return
            if not isinstance(response, dict):
                self._handle_error("后端返回格式异常（非对象）", {})
                return
            if local_only:
                response = dict(response)
                response["local_best"] = response.get("best")
                response["local_trials"] = response.get("trials")
                response["_local_only"] = True
            self._result = response
            self._render_result(response)

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._token:
                return
            self._running = False
            self._update_buttons()
            self._handle_error(message, info)

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _handle_error(self, message: Any, info: Any) -> None:
        info = info if isinstance(info, dict) else {}
        if _ai_is_unconfigured(message, info) or _ai_error_code(info).upper() == "AI_NOT_CONFIGURED":
            self._ai_configured = False
            self.unconfigured_label.setText(_UNCONFIGURED_TEXT + "。可先运行「仅本地寻优」查看候选，或配置 AI 后再试。")
            self.unconfigured_label.show()
            self._show_error(_UNCONFIGURED_TEXT)
            return
        self._show_error(_redact_sensitive(_ai_error_text(message, info) or str(message)))

    def _render_result(self, result: Dict[str, Any]) -> None:
        trials = _local_trials(result)
        rows: List[List[Any]] = []
        for index, trial in enumerate(trials[:10], start=1):
            metrics = _metrics_dict(trial)
            rows.append([index, _compact_json(trial.get("params") or {}, 380), _fmt(metrics.get("total_return_pct")), _fmt(metrics.get("max_drawdown_pct")), _fmt(metrics.get("sharpe")), _fmt(metrics.get("profit_factor")), _fmt(metrics.get("total_trades"))])
        _set_table(self.local_top_table, ["#", "参数", "收益%", "回撤%", "Sharpe", "盈利因子", "交易数"], rows, [40, 300, 75, 75, 75, 85, 65])
        proposal = _dict(result.get("ai_proposal"))
        ai_result = _dict(result.get("ai_result"))
        if proposal:
            summary = str(proposal.get("summary") or proposal.get("rationale") or "智能体已返回建议。")
            self.ai_summary_label.setText(_redact_sensitive(summary))
            proposed_scheme = proposal.get("scheme")
            if isinstance(proposed_scheme, dict):
                params = {str(factor.get("id") or ""): factor.get("params") or {} for factor in (proposed_scheme.get("factors") or []) if isinstance(factor, dict)}
            else:
                params = proposal.get("params") or {}
            self.ai_params_label.setText("建议参数：" + _compact_json(params, 1200))
            warnings = proposal.get("warnings")
            if isinstance(warnings, list) and warnings:
                self.ai_warnings_label.setText(" · ".join(str(item) for item in warnings[:5]))
        elif result.get("_local_only"):
            self.ai_summary_label.setText("本次仅运行本地寻优，未调用智能体。")
        local_best = _dict(result.get("local_best"))
        best = _dict(result.get("best")) or _dict(ai_result.get("best")) or local_best
        local_metrics = _metrics_dict(local_best)
        ai_metrics = _metrics_dict(_dict(ai_result.get("best")) or ai_result) or _metrics_dict(proposal)
        best_metrics = _metrics_dict(best)
        compare_rows = [[label, _fmt(local_metrics.get(key), suffix), _fmt(ai_metrics.get(key), suffix), _fmt(best_metrics.get(key), suffix)] for key, label, suffix in _METRICS]
        _set_table(self.comparison_table, ["指标", "本地最佳", "智能体结果", "最终最佳"], compare_rows, [150, 130, 130, 130])
        model = str(result.get("model") or "—")
        elapsed = result.get("elapsed_ms")
        self.status_label.setText("对照寻优完成 · 模型 %s · 耗时 %s ms；可应用最终最佳候选。" % (model, _fmt(elapsed)))
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.busy_bar.setVisible(self._running)
        self.start_btn.setEnabled(not self._running)
        self.local_only_btn.setEnabled(not self._running)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("取消并关闭" if self._running else "关闭")
        self.instruction_edit.setReadOnly(self._running)
        best = _dict(self._result.get("best")) or _dict(_dict(self._result.get("ai_result")).get("best")) or _dict(self._result.get("local_best"))
        self.apply_btn.setEnabled((not self._running) and bool(best))

    def _show_error(self, text: str) -> None:
        self.error_label.setText(str(text))
        self.error_banner.show()
        self.status_label.setText(str(text))

    def _clear_error(self) -> None:
        self.error_label.setText("")
        self.error_banner.hide()

    def _on_apply(self) -> None:
        best = _dict(self._result.get("best")) or _dict(_dict(self._result.get("ai_result")).get("best")) or _dict(self._result.get("local_best"))
        scheme = apply_best_to_scheme(self._scheme, best)
        if scheme is None:
            self._show_error("最终最佳候选缺少可应用的 params / scheme")
            return
        self._applied_scheme = scheme
        self.bestApplied.emit(copy.deepcopy(scheme))
        self.accept()

    def _on_cancel(self) -> None:
        self._token += 1
        self._running = False
        self.reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._token += 1
        self._running = False
        super().closeEvent(event)


# 将保留在本模块的 AI 自动对照寻优对话框注册给独立面板模块，避免新模块反向导入。
_strategy_lab_panel._AI_AUTO_OPTIMIZE_DIALOG = AIAutoOptimizeDialog
