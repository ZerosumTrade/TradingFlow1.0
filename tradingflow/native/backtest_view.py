"""原生「回测报告」：指标卡、QPainter 权益曲线、交易明细与异步重跑。

设计要点
========
* 完全基于 Qt Widgets + ``NativeBridge``，不依赖 Web / 浏览器；MT5 Light 白底浅灰风格。
* ``BacktestTab.refresh()`` / ``run_backtest()`` 全部走 ``run_async``，主线程不阻塞。
* 回测模式切换由外层（主窗 / 策略工坊）负责；本页只做“运行 + 展示”，不会自动 ``set_mode``。
* ``EquityCurveWidget`` 自绘：白底、浅灰虚线网格、蓝色权益曲线 + 淡蓝渐变面积、
  灰色虚线基准、回撤区域与最大回撤标注、鼠标 hover 十字光标与数据浮层。

拆分说明
========
* 纯 helper / 常量在 ``backtest_view_helpers``，权益曲线在 ``backtest_equity_curve``，
  AI 分析对话框在 ``backtest_ai_dialogs``；本模块保留 ``BacktestTab`` / ``MetricCard`` /
  ``_EmptyChartArt``，并回导被移动的公开类与历史 helper 名字以保持兼容。
"""
from __future__ import annotations

import html
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QDateTime, QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCalendarWidget,
    QComboBox,
    QDateTimeEdit,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme
# 兼容回导：保留历史 backtest_view 模块级名字（含测试依赖的 _redact_sensitive / _sanitize_ai_markdown）
from .ai_errors import (
    AI_ERROR_DEFAULTS as _AI_ERROR_DEFAULTS,
    AI_UNAVAILABLE_TEXT as _AI_UNAVAILABLE_TEXT,
    AI_UNCONFIGURED_TEXT as _AI_UNCONFIGURED_TEXT,
    ai_elapsed_text as _ai_elapsed_text,
    ai_error_code as _ai_error_code,
    ai_error_text as _ai_error_text,
    ai_generated_at_text as _ai_generated_at_text,
    ai_is_unconfigured as _ai_is_unconfigured,
    ai_report_filename as _ai_report_filename,
    ai_usage_text as _ai_usage_text,
    redact_sensitive as _redact_sensitive,
    safe_filename_part as _safe_filename_part,
    sanitize_ai_markdown as _sanitize_ai_markdown,
)
from .backtest_ai_dialogs import AIAnalysisDialog, AIAnalysisErrorDialog
from .backtest_equity_curve import EquityCurveWidget
from .backtest_view_helpers import (
    BT_RANGE_CUSTOM_TIME,
    BT_RANGE_CUSTOM_TIME_LABEL,
    BT_RANGE_DEFAULT_BARS,
    BT_RANGE_MAX_BARS,
    BT_RANGE_MAX_LABEL,
    BT_RANGE_MAX_PRESET,
    BT_RANGE_MIN_BARS,
    BT_RANGE_PRESETS,
    BT_RANGE_STEP,
    BT_RANGE_TF_MINUTES,
    BT_SOURCE_OKX_DISPLAY,
    BT_SOURCE_SYNTHETIC_DISPLAY,
    BT_TIME_FMT,
    _BT_MIN_ANNUALIZE_SPAN_MS,
    _BT_YEAR_MS,
    _EXIT_REASON_CN,
    _bt_align_now,
    _bt_annualized_return,
    _bt_clamp_bars,
    _bt_fetch_source,
    _bt_fmt_duration,
    _bt_last_closed_open_ms,
    _bt_long_short_stats,
    _bt_match_preset_days,
    _bt_normalize_source_info,
    _bt_period_days,
    _bt_period_text,
    _bt_preset_bars,
    _bt_profit_text,
    _bt_range_closed_bars,
    _bt_range_estimate,
    _bt_result_source_info,
    _bt_result_span_ms,
    _bt_shared_annualized,
    _bt_shared_long_short_stats,
    _bt_shared_period_days,
    _bt_source_display,
    _bt_source_fallback,
    _bt_tf_minutes,
    _bt_total_return_pct,
    _compose_error,
    _exit_reason_label,
    _finite_or_none,
    _fmt_money,
    _fmt_pct,
    _fmt_price,
    _fmt_time,
    _num,
    _parse_time_ms,
    _qcolor,
    _result_cache_key,
    _short_symbol,
)
from .bridge import error_text, run_async

__all__ = [
    "EquityCurveWidget",
    "BacktestTab",
    "MetricCard",
    "AIAnalysisDialog",
    "AIAnalysisErrorDialog",
]


# ---------------------------------------------------------------------------
# 指标卡
# ---------------------------------------------------------------------------
class MetricCard(QFrame):
    """顶部指标卡：小标题 + 等宽大数字 + 说明。"""

    def __init__(self, title: str, palette: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("btMetric")
        self._c = palette
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(1)
        self.title_label = QLabel(title, self)
        self.title_label.setFont(theme.font(11, ui=None))
        self.title_label.setStyleSheet(f"color: {palette.get('muted', '#7B8797')};")
        self.value_label = QLabel("—", self)
        self.value_label.setFont(theme.font(20, bold=True, mono=True))
        self.value_label.setStyleSheet(f"color: {palette.get('text', '#1D2633')};")
        self.sub_label = QLabel("", self)
        self.sub_label.setFont(theme.font(10))
        self.sub_label.setStyleSheet(f"color: {palette.get('muted', '#7B8797')};")
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.sub_label)
        self.setMinimumHeight(70)
        self.setMinimumWidth(112)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: str, color: Optional[str] = None, sub: Optional[str] = None) -> None:
        self.value_label.setText(value)
        self.value_label.setStyleSheet(f"color: {color or self._c.get('text', '#1D2633')};")
        if sub is not None:
            self.sub_label.setText(sub)


# ---------------------------------------------------------------------------
# 回测报告页
# ---------------------------------------------------------------------------
class BacktestTab(QWidget):
    """原生回测报告页：异步加载最新结果 / 历史结果 / 运行回测，更新指标、曲线与交易表。"""

    resultReady = Signal(object)  # 最新回测结果（仅 run_backtest 成功时发）
    backtestStarted = Signal(str)  # 可选：开始运行（scheme_id）
    backtestFinished = Signal(bool, str)  # 可选：结束（ok, scheme_id）

    # 交易表列：最小宽度 / 额外空间权重（窗口变宽时按比例铺满，避免「退出原因」被拉得过大）
    _TRADE_MIN_WIDTHS: Tuple[int, ...] = (42, 88, 52, 138, 92, 138, 92, 64, 102, 78, 82, 142, 68)
    _TRADE_WEIGHTS: Tuple[float, ...] = (0.7, 1.7, 0.9, 2.3, 1.6, 2.3, 1.6, 1.0, 1.9, 1.4, 1.4, 2.6, 1.2)

    def __init__(self, bridge: Any, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui: Dict[str, Any] = {}
        try:
            self._ui = bridge.get_ui() or {}
        except Exception:
            self._ui = {}
        self._c = theme.palette(self._ui)

        self._result: Optional[Dict[str, Any]] = None
        self._scheme: Optional[Dict[str, Any]] = None
        self._active_id: Optional[str] = None
        self._history: List[Dict[str, Any]] = []
        self._running = False
        self._busy_refresh = False
        self._refresh_token = 0
        self._run_token = 0
        self._pending_refresh = False
        self._populating_history = False
        self._history_loading = False
        self._metric_cols = 12
        self._metric_cards: List[MetricCard] = []
        # ---- v4.2 回测范围（时间范围预设 / 自定义 K 线数量 / 预计区间）
        self._bt_cfg = self._read_bt_cfg()
        self._default_bars = _bt_clamp_bars(self._bt_cfg.get("bars", BT_RANGE_DEFAULT_BARS))
        self._default_tf = str(self._bt_cfg.get("default_timeframe") or "15m").strip().lower() or "15m"
        self._range_tf = self._default_tf
        self._range_bars = self._default_bars
        self._range_preset_days = 0
        self._range_ready = False
        self._range_updating = False
        self._range_custom_time = False
        # ---- v5.0 本地 K 线数据准备状态
        self._local_busy = False
        self._local_ready = False
        self._local_text = "本地数据：未准备（首次运行将先下载所需K线到本地）"
        # ---- v4.3 回测数据源状态（OKX 实盘行情同步 / 合成演示回退）
        self._bt_source_info: Dict[str, Any] = _bt_source_fallback("init")
        self._bt_source_view: Dict[str, Any] = {}

        # ---- AI 分析状态（v2）：按 result_id 缓存；异步请求防重入；错误按 result_id 记忆
        self._ai_running = False
        self._ai_target_id: Optional[str] = None
        self._ai_token = 0
        self._ai_analysis: Dict[str, Dict[str, Any]] = {}
        self._ai_error_id: Optional[str] = None
        self._ai_error_kind: str = ""
        self._ai_dialog: Optional[AIAnalysisDialog] = None
        self._ai_last_dialog: Optional[AIAnalysisDialog] = None
        self._ai_error_dialog: Optional[AIAnalysisErrorDialog] = None

        self.setObjectName("btRoot")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(self._build_qss())
        self._build_ui()
        # 懒加载场景下由外部调用 refresh()；单独打开时也自动拉取一次（幂等，旧请求按 token 丢弃）。
        QTimer.singleShot(0, self.refresh)

    # ------------------------------------------------------------------ 样式
    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QWidget#btRoot {{ background: {c['bg']}; }}
        QFrame#btHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QLabel#btTitle {{ font-size: 19px; font-weight: 700; color: {c['text']}; }}
        QLabel#btEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QFrame#btCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#btMetric {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#btMetric:hover {{ border-color: {c['border']}; }}
        QFrame#btBanner {{ background: {c['down_soft']}; border: 1px solid #F1C2C4; border-radius: 4px; }}
        QLabel#btBannerText {{ color: {c['down']}; }}
        QFrame#btDemoNote {{ background: #FFF8E8; border: 1px solid #F0D9A8; border-radius: 3px; }}
        QLabel#btDemoNoteText {{ color: {c['warning']}; font-size: 11px; }}
        QFrame#btEmptyCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 5px; }}
        QLabel#btInfo {{ color: {c['text_secondary']}; font-size: 11px; }}
        QPushButton#btRunBtn {{ min-width: 92px; }}
        QPushButton#btAiBtn {{ background: {c['accent_soft']}; color: {c['accent']}; border: 1px solid #B9D4F8; font-weight: 600; min-width: 82px; }}
        QPushButton#btAiBtn:hover {{ background: #D7E8FF; border-color: {c['accent']}; }}
        QPushButton#btAiBtn:pressed {{ background: #C9E0FF; }}
        QPushButton#btAiBtn:disabled {{ background: #F4F6F8; color: #A6AFBB; border-color: #DCE2E9; font-weight: 400; }}
        QLabel#btAiState {{ color: {c['muted']}; font-size: 10px; }}
  QLabel#btRangeLabel {{ color: {c['text_secondary']}; font-size: 10px; font-weight: 600; }}
  QLabel#btRangeHint {{ color: {c['text_secondary']}; font-size: 11px; font-weight: 500; }}
        QPushButton#btRangeDefaultBtn {{ background: {c['panel']}; color: {c['text_secondary']}; border: 1px solid {c['border_light']};
            border-radius: 3px; padding: 3px 8px; font-size: 10px; min-height: 20px; }}
  QPushButton#btRangeDefaultBtn:hover {{ border-color: {c['accent']}; color: {c['accent']}; }}
  QPushButton#btRangeDefaultBtn:disabled {{ color: {c['muted']}; }}
  QDateTimeEdit#btRangeStart, QDateTimeEdit#btRangeEnd {{ background: {c['panel']}; color: {c['text']}; border: 1px solid {c['border']}; border-radius: 3px; padding: 2px 6px; font-size: 11px; min-height: 22px; selection-background-color: {c['accent']}; selection-color: #FFFFFF; }}
  QDateTimeEdit#btRangeStart:disabled, QDateTimeEdit#btRangeEnd:disabled {{ background: {c['panel_alt']}; color: {c['muted']}; }}
  QDateTimeEdit#btRangeStart::drop-down, QDateTimeEdit#btRangeEnd::drop-down {{ border: none; width: 18px; }}
  QPushButton#btDownloadBtn {{ background: {c['panel']}; color: {c['text_secondary']}; border: 1px solid {c['border_light']}; border-radius: 3px; padding: 3px 8px; font-size: 10px; }}
  QPushButton#btDownloadBtn:hover {{ border-color: {c['accent']}; color: {c['accent']}; }}
  QPushButton#btDownloadBtn:disabled {{ color: {c['muted']}; }}
  QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {c['panel']}; }}
  QCalendarWidget QAbstractItemView:enabled {{ background: {c['panel']}; color: {c['text']}; selection-background-color: {c['accent']}; selection-color: #FFFFFF; }}
  QCalendarWidget QToolButton {{ color: {c['text']}; background: transparent; }}
        """

    # ------------------------------------------------------------------ v4.2 回测范围
    def _read_bt_cfg(self) -> Dict[str, Any]:
        candidates: List[Any] = []
        try:
            candidates.append(self.bridge.controller.config.backtest())
        except Exception:
            pass
        try:
            cfg_obj = getattr(self.bridge, "config", None)
            if cfg_obj is not None and hasattr(cfg_obj, "backtest"):
                candidates.append(cfg_obj.backtest())
        except Exception:
            pass
        try:
            bs = self.bridge.bootstrap()
            if isinstance(bs, dict) and isinstance(bs.get("backtest"), dict):
                candidates.append(bs.get("backtest"))
        except Exception:
            pass
        for c in candidates:
            if isinstance(c, dict) and c:
                return dict(c)
        return {}

    def _current_range_timeframe(self) -> str:
        tf = ""
        if isinstance(self._scheme, dict):
            tf = str(self._scheme.get("timeframe") or "").strip().lower()
        if not tf and isinstance(self._result, dict):
            tf = str(self._result.get("timeframe") or "").strip().lower()
        return tf or str(self._default_tf or "15m").strip().lower() or "15m"

    def _init_range_controls(self, tf: str) -> None:
        tf = str(tf or self._default_tf or "15m").strip().lower() or "15m"
        bars = _bt_clamp_bars(self._default_bars)
        days = _bt_match_preset_days(bars, tf)
        self._range_tf = tf
        self._range_bars = bars
        self._range_preset_days = int(days)
        self._range_custom_time = False
        self._range_ready = True
        self._set_range_controls(days=days, bars=bars)
        self._update_range_controls_enabled()

    def _is_custom_time(self) -> bool:
        return bool(getattr(self, "_range_custom_time", False))

    def _set_pickers_from_bars(self, bars: int) -> None:
        """把开始/结束时间选择器同步为「最近 bars 根」对应的已收盘区间（仅展示；非自定义模式）。"""
        if not hasattr(self, "range_start_edit"):
            return
        tf = str(self._range_tf or self._current_range_timeframe() or "15m").strip().lower() or "15m"
        tf_ms = _bt_tf_minutes(tf) * 60000
        end = _bt_last_closed_open_ms(tf)
        start = end - (max(1, int(bars)) - 1) * tf_ms
        self._range_updating = True
        try:
            self.range_start_edit.blockSignals(True)
            self.range_end_edit.blockSignals(True)
            self.range_start_edit.setDateTime(QDateTime.fromMSecsSinceEpoch(int(start)))
            self.range_end_edit.setDateTime(QDateTime.fromMSecsSinceEpoch(int(end)))
            self.range_start_edit.blockSignals(False)
            self.range_end_edit.blockSignals(False)
        finally:
            self._range_updating = False

    def _custom_time_bounds_ms(self) -> Tuple[int, int]:
        if not hasattr(self, "range_start_edit"):
            return 0, 0
        try:
            start = int(self.range_start_edit.dateTime().toMSecsSinceEpoch())
            end = int(self.range_end_edit.dateTime().toMSecsSinceEpoch())
            return start, end
        except Exception:
            return 0, 0

    def _custom_time_bars(self) -> int:
        start, end = self._custom_time_bounds_ms()
        tf = str(self._range_tf or self._current_range_timeframe() or "15m").strip().lower() or "15m"
        return _bt_range_closed_bars(start, end, tf)

    def _set_range_controls(self, days: int, bars: int) -> None:
        if not hasattr(self, "range_combo"):
            return
        self._range_updating = True
        try:
            self.range_combo.blockSignals(True)
            idx = self.range_combo.findData(int(days))
            if idx < 0:
                idx = self.range_combo.findData(0)
            self.range_combo.setCurrentIndex(max(0, idx))
            self.range_combo.blockSignals(False)
            self.bars_spin.blockSignals(True)
            self.bars_spin.setValue(int(_bt_clamp_bars(bars)))
            self.bars_spin.blockSignals(False)
        finally:
            self._range_updating = False
        self._range_custom_time = int(days) == BT_RANGE_CUSTOM_TIME
        if not self._range_custom_time:
            self._set_pickers_from_bars(int(_bt_clamp_bars(bars)))
        self._update_range_hint()
        self._update_range_controls_enabled()

    def _update_range_controls_enabled(self) -> None:
        if not hasattr(self, "range_combo"):
            return
        en = not bool(self._running)
        busy = en and not bool(getattr(self, "_local_busy", False))
        for w in (self.range_title_label, self.range_combo, self.range_bars_label, self.range_default_btn):
            try:
                w.setEnabled(busy)
            except Exception:
                pass
        try:
            self.bars_spin.setEnabled(bool(busy) and not self._is_custom_time())
        except Exception:
            pass
        for w in (getattr(self, "range_start_edit", None), getattr(self, "range_end_edit", None)):
            if w is not None:
                try:
                    # 日期时间始终可编辑（运行/同步中禁用）：直接改日期会自动切到「自定义时间区间」
                    w.setEnabled(bool(busy))
                except Exception:
                    pass
        for w in (getattr(self, "bt_download_btn", None),):
            if w is not None:
                try:
                    w.setEnabled(bool(busy))
                except Exception:
                    pass
        self.range_title_label.setToolTip("选择下次回测使用的 K 线时间范围；历史结果的实际区间见报告「区间」")
        if hasattr(self, "range_default_btn"):
            self.range_default_btn.setToolTip("恢复配置默认回测 K 线数量（%d 根）" % self._default_bars)

    def _update_range_hint(self) -> None:
        if not hasattr(self, "range_hint"):
            return
        tf = str(self._range_tf or self._current_range_timeframe() or "15m").strip().lower() or "15m"
        try:
            bars = int(self.bars_spin.value()) if hasattr(self, "bars_spin") else int(self._range_bars)
        except Exception:
            bars = int(self._range_bars or self._default_bars)
        bars = _bt_clamp_bars(bars)
        tf_min = _bt_tf_minutes(tf)
        if self._is_custom_time():
            start_ms, end_ms = self._custom_time_bounds_ms()
            actual = _bt_range_closed_bars(start_ms, end_ms, tf)
            try:
                self._range_bars = int(actual)
                self._range_updating = True
                self.bars_spin.blockSignals(True)
                self.bars_spin.setValue(int(_bt_clamp_bars(actual)))
                self.bars_spin.blockSignals(False)
            except Exception:
                pass
            finally:
                self._range_updating = False
            if start_ms and end_ms:
                start_txt = _fmt_time(start_ms, "%Y-%m-%d %H:%M")
                end_txt = _fmt_time(end_ms, "%Y-%m-%d %H:%M")
            else:
                start_txt = end_txt = "—"
            warn = ""
            if actual < 10:
                warn = "  ⚠ 区间内已收盘 K 线不足 10 根，请扩大区间"
            elif actual > 16000:
                warn = "  ⚠ 区间内已收盘 K 线约 %d 根，超过回测上限 16000 根，请缩短区间或增大周期" % actual
            text = "预计下次回测：自定义时间区间 %s → %s · 已收盘约 %d 根（自动剔除未完成K线）%s" % (
                start_txt, end_txt, int(actual), warn,
            )
            self.range_hint.setText(text)
            tip = (
                "自定义时间区间：按当前选择的开始/结束时间（本地时区）回测；结束时间若落在未收盘 bar 内，"
                "回测会自动剔除最新未完成 K 线，仅使用已收盘 K 线；区间内已收盘根数需在 10–16000 根之间。\n"
                "首次运行/下载会先把所需 K 线补齐到本地 data/klines_cache，再只读本地数据回测。"
            )
            self.range_hint.setToolTip(tip)
            return
        est = _bt_range_estimate(tf, bars)
        clamp_txt = ""
        clamp_note = ""
        if self._range_preset_days == BT_RANGE_MAX_PRESET:
            clamp_txt = "（最大）"
            clamp_note = "当前为「%s」快捷项：使用允许的最大 %d 根 K 线。" % (BT_RANGE_MAX_LABEL, BT_RANGE_MAX_BARS)
        elif self._range_preset_days > 0:
            raw = float(self._range_preset_days) * 24.0 * 60.0 / float(tf_min)
            if raw > BT_RANGE_MAX_BARS + 1e-9:
                clamp_txt = "（上限）"
                clamp_note = "所选的最近 %d 天按 %s 周期约需 %d 根，已按上限 %d 根截断。" % (self._range_preset_days, tf, int(round(raw)), BT_RANGE_MAX_BARS)
            elif raw < BT_RANGE_MIN_BARS - 1e-9:
                clamp_txt = "（下限）"
                clamp_note = "所选的最近 %d 天按 %s 周期仅约 %d 根，已按下限 %d 根补足。" % (self._range_preset_days, tf, max(1, int(round(raw))), BT_RANGE_MIN_BARS)
        prefix = "预计下次回测："
        text = "%s%s × %d 根 ≈ %s%s · %s → %s · 已收盘（自动剔除未完成K线） · 历史结果见报告「区间」" % (
            prefix,
            tf,
            bars,
            est["duration_text"],
            clamp_txt,
            est["start_text"],
            est["end_text"],
        )
        self.range_hint.setText(text)
        tip = (
            "预计下次回测范围（当前选择，尚未运行；历史结果的实际 K 线区间与根数请查看报告头部「区间」）。\n"
            "按 %s 周期 × %d 根估算时长 = %s；时间以当前本地时间对齐周期边界，实际以回测结果为准。"
            % (tf, bars, est["duration_text"])
        )
        if self._range_preset_days == BT_RANGE_MAX_PRESET:
            tip += "\n当前为「%s」快捷项：直接使用允许的最大 %d 根 K 线。" % (BT_RANGE_MAX_LABEL, BT_RANGE_MAX_BARS)
        elif self._range_preset_days > 0:
            tip += "\n当前为时间范围预设「最近 %d 天」。" % self._range_preset_days
        else:
            tip += "\n当前为自定义 K 线数量（手动输入或默认配置）。"
        if clamp_note:
            tip += "\n" + clamp_note
        tip += "\n回测仅使用已收盘 K 线：自动剔除最新未完成 K 线；首次运行会先把所需 K 线下载到本地 cache 再读取本地回测。"
        self.range_hint.setToolTip(tip)

    def _on_range_preset_changed(self, index: Optional[int] = None) -> None:
        if getattr(self, "_range_updating", False) or not getattr(self, "_range_ready", False):
            return
        try:
            days = int(self.range_combo.currentData() or 0)
        except Exception:
            days = 0
        self._range_preset_days = days
        tf = str(self._range_tf or self._current_range_timeframe()).strip().lower() or "15m"
        if days == BT_RANGE_CUSTOM_TIME:
            self._range_custom_time = True
            self._range_bars = self._custom_time_bars()
            self._update_range_controls_enabled()
            self._update_range_hint()
            return
        self._range_custom_time = False
        if days != 0:
            bars = _bt_preset_bars(days, tf)
            self._range_bars = bars
            self._range_updating = True
            try:
                self.bars_spin.blockSignals(True)
                self.bars_spin.setValue(bars)
                self.bars_spin.blockSignals(False)
            finally:
                self._range_updating = False
        else:
            self._range_bars = int(self.bars_spin.value())
        self._set_pickers_from_bars(int(self._range_bars))
        self._update_range_controls_enabled()
        self._update_range_hint()

    def _on_bars_spin_changed(self, value: Any) -> None:
        if getattr(self, "_range_updating", False) or not getattr(self, "_range_ready", False):
            return
        self._range_preset_days = 0
        self._range_bars = int(value)
        # 手动改 K 线数量 → 自动切「自定义 K 线数量」
        try:
            idx = self.range_combo.findData(0)
            if idx >= 0 and self.range_combo.currentIndex() != idx:
                self.range_combo.blockSignals(True)
                self.range_combo.setCurrentIndex(idx)
                self.range_combo.blockSignals(False)
        except Exception:
            pass
        if not self._is_custom_time():
            self._set_pickers_from_bars(int(self._range_bars))
        self._update_range_hint()

    def _on_range_default_clicked(self) -> None:
        if self._running:
            return
        tf = str(self._range_tf or self._current_range_timeframe()).strip().lower() or "15m"
        bars = _bt_clamp_bars(self._default_bars)
        days = _bt_match_preset_days(bars, tf)
        self._range_bars = bars
        self._range_preset_days = int(days)
        self._range_custom_time = False
        self._set_range_controls(days=days, bars=bars)

    def _sync_range_for_timeframe(self, tf: str) -> None:
        """按当前方案周期同步范围：预设 → 重算 bars；自定义/默认 → 保持数值；不重置用户选择。"""
        tf = str(tf or self._default_tf or "15m").strip().lower() or "15m"
        if not getattr(self, "_range_ready", False):
            self._init_range_controls(tf)
            return
        if tf == self._range_tf:
            self._update_range_hint()
            return
        self._range_tf = tf
        if self._is_custom_time():
            self._range_bars = self._custom_time_bars()
            try:
                self._range_updating = True
                self.bars_spin.blockSignals(True)
                self.bars_spin.setValue(int(_bt_clamp_bars(self._range_bars)))
                self.bars_spin.blockSignals(False)
            except Exception:
                pass
            finally:
                self._range_updating = False
            self._update_range_hint()
            return
        if self._range_preset_days != 0:
            bars = _bt_preset_bars(self._range_preset_days, tf)
            self._range_bars = bars
            self._range_updating = True
            try:
                self.bars_spin.blockSignals(True)
                self.bars_spin.setValue(bars)
                self.bars_spin.blockSignals(False)
            finally:
                self._range_updating = False
        else:
            # 自定义 K 线数量：保持数值（即便方案周期变化）
            self._range_bars = int(self.bars_spin.value())
            try:
                idx = self.range_combo.findData(0)
                if idx >= 0 and self.range_combo.currentIndex() != idx:
                    self.range_combo.blockSignals(True)
                    self.range_combo.setCurrentIndex(idx)
                    self.range_combo.blockSignals(False)
            except Exception:
                pass
        self._set_pickers_from_bars(int(self._range_bars))
        self._update_range_hint()

    def _on_custom_time_changed(self, *_args) -> None:
        if getattr(self, "_range_updating", False) or not getattr(self, "_range_ready", False):
            return
        if not self.range_start_edit.isEnabled():
            return
        self._range_preset_days = BT_RANGE_CUSTOM_TIME
        self._range_custom_time = True
        try:
            idx = self.range_combo.findData(BT_RANGE_CUSTOM_TIME)
            if idx >= 0 and self.range_combo.currentIndex() != idx:
                self.range_combo.blockSignals(True)
                self.range_combo.setCurrentIndex(idx)
                self.range_combo.blockSignals(False)
        except Exception:
            pass
        self._range_bars = self._custom_time_bars()
        self._local_ready = False
        self._set_local_status("本地数据：范围已变化，运行/同步时自动按时间戳补齐")
        self._update_range_controls_enabled()
        self._update_range_hint()

    # ------------------------------------------------------------------ UI
    def _style_time_picker(self, edit: QDateTimeEdit) -> None:
        """v5.0：时间区间输入框 + 悬浮日历弹窗显式浅色高对比样式（不依赖系统深色控件）。"""
        c = self._c
        try:
            edit.setStyleSheet(
                "QDateTimeEdit {{ background-color: {panel}; color: {text}; border: 1px solid {border}; "
                "border-radius: 4px; padding: 3px 22px 3px 8px; font-size: 11px; font-weight: 600; "
                "min-height: 22px; selection-background-color: {accent}; selection-color: #FFFFFF; }}"
                "QDateTimeEdit:focus {{ border: 1px solid {accent}; }}"
                "QDateTimeEdit:disabled {{ background-color: {alt}; color: {muted}; }}"
                "QDateTimeEdit::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; "
                "width: 20px; border: none; }}"
                .format(
                    panel=c.get("panel", "#FFFFFF"), text=c.get("text", "#1D2633"),
                    border=c.get("border", "#C7D0DB"), accent=c.get("accent", "#1F6FD6"),
                    alt=c.get("panel_alt", "#F3F6FA"), muted=c.get("muted", "#7B8797"),
                )
            )
            edit.setToolTip(edit.toolTip() + "\n点击右侧/日历可打开悬浮日历选择日期。")
        except Exception:
            pass
        try:
            cal = edit.calendarWidget()
            if cal is None:
                return
            try:
                # 悬浮日历固定足够宽高 + 10 号字体：中文星期/日期不再被省略成 "..."
                cal.setFixedSize(330, 320)
                cal.setFont(theme.font(10))
            except Exception:
                pass
            try:
                cal.setGridVisible(True)
            except Exception:
                pass
            try:
                cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
            except Exception:
                pass
            cal.setStyleSheet(
                "QCalendarWidget {{ background-color: {panel}; color: {text}; }}"
                "QCalendarWidget QWidget {{ background-color: {panel}; color: {text}; }}"
                "QCalendarWidget QWidget#qt_calendar_navigationbar {{ background-color: {alt}; "
                "border-bottom: 1px solid {border}; }}"
                "QCalendarWidget QToolButton {{ color: {text}; background-color: transparent; border: none; "
                "border-radius: 4px; padding: 4px 8px; font-weight: 600; }}"
                "QCalendarWidget QToolButton:hover {{ background-color: {hover}; }}"
                "QCalendarWidget QToolButton::menu-indicator {{ image: none; }}"
                "QCalendarWidget QMenu {{ background-color: {panel}; color: {text}; border: 1px solid {border}; }}"
                "QCalendarWidget QSpinBox {{ background-color: {panel}; color: {text}; border: 1px solid {border}; "
                "selection-background-color: {accent}; selection-color: #FFFFFF; }}"
                "QCalendarWidget QAbstractItemView:enabled {{ background-color: {panel}; color: {text}; "
                "selection-background-color: {accent}; selection-color: #FFFFFF; outline: 0; }}"
                "QCalendarWidget QAbstractItemView:disabled {{ color: {muted}; }}"
                .format(
                    panel=c.get("panel", "#FFFFFF"), text=c.get("text", "#1D2633"),
                    alt=c.get("panel_alt", "#F3F6FA"), border=c.get("border", "#C7D0DB"),
                    accent=c.get("accent", "#1F6FD6"), muted=c.get("muted", "#7B8797"),
                    hover=c.get("hover", "#EAF1FB"),
                )
            )
        except Exception:
            pass

    def _build_ui(self) -> None:
        c = self._c
        # v5.2：整个回测页（头部 + 报告内容）使用同一个纵向滚动范围。
        # 之前只滚动报告正文，头部在窗口/停靠区变矮时会被压缩/裁切，看起来像“强制缩放”；
        # 现在自然高度全部保留在 scroll_host 中，整页沿 Y 轴滚动；宽度不足时允许横向滚动兜底，
        # 不再把内容强制压扁或裁掉右侧。
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.page_scroll = QScrollArea(self)
        self.page_scroll.setObjectName("btPageScroll")
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.page_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.page_scroll.setStyleSheet(
            "QScrollArea#btPageScroll { background: transparent; border: none; } "
            "QScrollArea#btPageScroll > QWidget > QWidget { background: transparent; }"
        )
        self.report_scroll = self.page_scroll  # v5.2 兼容别名：滚动范围现在覆盖整个回测页（整个 Y 轴）
        self.page_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.scroll_host = QWidget(self)
        self.scroll_host.setObjectName("btScrollHost")
        self.scroll_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        root = QVBoxLayout(self.scroll_host)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---- 顶栏
        header = QFrame(self)
        header.setObjectName("btHeader")
        hlay = QVBoxLayout(header)
        hlay.setContentsMargins(18, 9, 18, 9)
        hlay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eyebrow = QLabel("BACKTEST REPORT", header)
        eyebrow.setObjectName("btEyebrow")
        eyebrow.setFont(theme.font(9, bold=True))
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = QLabel("回测报告", header)
        title.setObjectName("btTitle")
        title.setFont(theme.font(19, bold=True))
        self.research_badge = QLabel("回测研究", header)
        self.research_badge.setProperty("role", "badge-blue")
        self.research_badge.setToolTip("回测结果仅用于策略研究，不构成任何投资建议")
        title_row.addWidget(title)
        title_row.addWidget(self.research_badge)
        title_row.addStretch(1)
        titles.addWidget(eyebrow)
        titles.addLayout(title_row)
        top.addLayout(titles)
        top.addStretch(1)

        self.history_label = QLabel("历史结果", header)
        self.history_label.setProperty("role", "secondary")
        self.history_label.setFont(theme.font(11))
        top.addWidget(self.history_label)
        self.history_combo = QComboBox(header)
        self.history_combo.setFixedWidth(196)
        self.history_combo.setToolTip("切换查看当前方案的历史回测结果")
        self.history_combo.currentIndexChanged.connect(self._on_history_changed)
        top.addWidget(self.history_combo)
        self.ai_state_lbl = QLabel("", header)
        self.ai_state_lbl.setObjectName("btAiState")
        self.ai_state_lbl.setFont(theme.font(10))
        self.ai_state_lbl.hide()
        top.addWidget(self.ai_state_lbl)
        self.ai_btn = QPushButton("AI 分析", header)
        self.ai_btn.setObjectName("btAiBtn")
        self.ai_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ai_btn.setToolTip("调用智能体 API 为当前回测结果生成中文分析报告（异步，不阻塞界面）")
        self.ai_btn.clicked.connect(self._on_ai_analysis_clicked)
        self.ai_btn.setEnabled(False)
        top.addWidget(self.ai_btn)
        self.run_btn = QPushButton("运行回测", header)
        self.run_btn.setObjectName("btRunBtn")
        self.run_btn.setProperty("variant", "primary")
        self.run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_btn.setToolTip("按当前方案配置异步运行一次回测（不会切换运行模式）")
        self.run_btn.clicked.connect(self._on_run_clicked)
        top.addWidget(self.run_btn)
        hlay.addLayout(top)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        self.meta_label = QLabel("正在加载当前方案…", header)
        self.meta_label.setFont(theme.font(11))
        self.meta_label.setStyleSheet(f"color: {c['text_secondary']};")
        self.meta_label.setTextFormat(Qt.TextFormat.RichText)
        self.meta_label.setWordWrap(True)
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        meta_row.addWidget(self.meta_label, 1)
        self.demo_badge = QLabel("合成演示", header)
        self.demo_badge.setProperty("role", "badge-warn")
        self.demo_badge.setToolTip("本结果基于内置合成行情（synthetic），仅用于演示与功能验证，不代表真实市场表现")
        self.demo_badge.hide()
        meta_row.addWidget(self.demo_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        hlay.addLayout(meta_row)
        self.header_frame = header

        # ---- v4.3 回测数据源状态（只读；OKX 实盘同步绿色 / 合成演示警告；历史结果按该结果 source 更新）
        source_row = QHBoxLayout()
        source_row.setSpacing(6)
        self.bt_data_source_label = QLabel("回测数据源：—", header)
        self.bt_data_source_label.setObjectName("btDataSourceLabel")
        self.bt_data_source_label.setFont(theme.font(10, bold=True))
        self.bt_data_source_label.setTextFormat(Qt.TextFormat.PlainText)
        self.bt_data_source_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bt_data_source_label.setMinimumWidth(0)
        source_row.addWidget(self.bt_data_source_label, 1)
        self.bt_live_sync_badge = QLabel("● 同步实盘", header)
        self.bt_live_sync_badge.setObjectName("btLiveSyncBadge")
        self.bt_live_sync_badge.setFont(theme.font(9, bold=True))
        self.bt_live_sync_badge.hide()
        source_row.addWidget(self.bt_live_sync_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        hlay.addLayout(source_row)

        # ---- v4.2 回测范围：时间范围预设 + K 线数量（可自定义）+ 预计区间提示（单独一行，不挤原头部）
        range_row = QHBoxLayout()
        range_row.setSpacing(6)
        self.range_title_label = QLabel("回测范围", header)
        self.range_title_label.setObjectName("btRangeLabel")
        self.range_title_label.setFont(theme.font(10, bold=True))
        self.range_title_label.setToolTip("选择下次回测使用的 K 线时间范围；历史结果的实际区间见报告「区间」")
        range_row.addWidget(self.range_title_label)
        self.range_combo = QComboBox(header)
        self.range_combo.setObjectName("btRangeCombo")
        self.range_combo.setFixedWidth(178)
        self.range_combo.setToolTip("时间范围：按当前方案周期换算 K 线数量；也可选「自定义 K 线数量」")
        for days, label in BT_RANGE_PRESETS:
            self.range_combo.addItem(label, int(days))
        self.range_combo.addItem(BT_RANGE_MAX_LABEL, BT_RANGE_MAX_PRESET)
        self.range_combo.addItem(BT_RANGE_CUSTOM_TIME_LABEL, BT_RANGE_CUSTOM_TIME)
        self.range_combo.addItem("自定义 K 线数量", 0)
        self.range_combo.currentIndexChanged.connect(self._on_range_preset_changed)
        range_row.addWidget(self.range_combo)
        self.range_bars_label = QLabel("K线数量", header)
        self.range_bars_label.setObjectName("btRangeLabel")
        self.range_bars_label.setFont(theme.font(10, bold=True))
        range_row.addWidget(self.range_bars_label)
        self.bars_spin = QSpinBox(header)
        self.bars_spin.setObjectName("btBarsSpin")
        self.bars_spin.setRange(BT_RANGE_MIN_BARS, BT_RANGE_MAX_BARS)
        self.bars_spin.setSingleStep(BT_RANGE_STEP)
        self.bars_spin.setSuffix(" 根")
        self.bars_spin.setFixedWidth(96)
        self.bars_spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.bars_spin.setKeyboardTracking(False)
        self.bars_spin.setToolTip("回测 K 线数量（50–16000 根，步进 100）；修改后自动切到「自定义 K 线数量」")
        self.bars_spin.valueChanged.connect(self._on_bars_spin_changed)
        range_row.addWidget(self.bars_spin)
        self.range_default_btn = QPushButton("默认", header)
        self.range_default_btn.setObjectName("btRangeDefaultBtn")
        self.range_default_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.range_default_btn.setToolTip("恢复配置默认回测 K 线数量（%d 根）" % self._default_bars)
        self.range_default_btn.clicked.connect(self._on_range_default_clicked)
        range_row.addWidget(self.range_default_btn)
        range_row.addStretch(1)
        hlay.addLayout(range_row)

        # ---- v5.0 时间区间可选（自定义开始/结束）+ 本地 K 线数据准备（先下载到本地再回测）
        time_row = QHBoxLayout()
        time_row.setSpacing(6)
        self.bt_time_label = QLabel("时间区间", header)
        self.bt_time_label.setObjectName("btRangeLabel")
        self.bt_time_label.setFont(theme.font(10, bold=True))
        self.bt_time_label.setToolTip("选择「自定义时间区间」后可设置开始/结束时间；回测仅使用已收盘 K 线，自动剔除最新未完成 K 线")
        time_row.addWidget(self.bt_time_label)
        self.range_start_edit = QDateTimeEdit(header)
        self.range_start_edit.setObjectName("btRangeStart")
        self.range_start_edit.setDisplayFormat(BT_TIME_FMT)
        self.range_start_edit.setCalendarPopup(True)
        self.range_start_edit.setFixedWidth(158)
        self.range_start_edit.setToolTip("回测开始时间（本地时区）；修改日期会自动切到「自定义时间区间」")
        self.range_start_edit.setDateTime(QDateTime.currentDateTime())
        self.range_start_edit.dateTimeChanged.connect(self._on_custom_time_changed)
        time_row.addWidget(self.range_start_edit)
        arrow = QLabel("→", header)
        arrow.setFont(theme.font(10))
        arrow.setStyleSheet(f"color: {self._c.get('muted', '#7B8797')};")
        time_row.addWidget(arrow)
        self.range_end_edit = QDateTimeEdit(header)
        self.range_end_edit.setObjectName("btRangeEnd")
        self.range_end_edit.setDisplayFormat(BT_TIME_FMT)
        self.range_end_edit.setCalendarPopup(True)
        self.range_end_edit.setFixedWidth(158)
        self.range_end_edit.setToolTip("回测结束时间（本地时区）；修改日期会自动切到「自定义时间区间」；若含未完成 K 线会自动剔除")
        self.range_end_edit.setDateTime(QDateTime.currentDateTime())
        self.range_end_edit.dateTimeChanged.connect(self._on_custom_time_changed)
        time_row.addWidget(self.range_end_edit)
        self._style_time_picker(self.range_start_edit)
        self._style_time_picker(self.range_end_edit)
        self.bt_download_btn = QPushButton("下载/同步数据", header)
        self.bt_download_btn.setObjectName("btDownloadBtn")
        self.bt_download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bt_download_btn.setFixedHeight(26)
        self.bt_download_btn.setToolTip("先把回测所需 K 线下载/补齐到本地 data/klines_cache（按时间戳只补缺失），再只读本地数据回测；已有缓存则无需重复下载")
        self.bt_download_btn.clicked.connect(self._on_download_clicked)
        time_row.addWidget(self.bt_download_btn)
        self.bt_local_data_label = QLabel(self._local_text, header)
        self.bt_local_data_label.setObjectName("btLocalDataLabel")
        self.bt_local_data_label.setFont(theme.font(10))
        self.bt_local_data_label.setStyleSheet(f"color: {self._c.get('muted', '#7B8797')};")
        self.bt_local_data_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bt_local_data_label.setMinimumWidth(0)
        self.bt_local_data_label.setToolTip("回测数据本地优先：先下载/同步所需 K 线到 data/klines_cache，再只读本地缓存运行回测；按时间戳增量更新。")
        time_row.addWidget(self.bt_local_data_label, 1)
        hlay.addLayout(time_row)
        self.range_hint = QLabel("", header)
        self.range_hint.setObjectName("btRangeHint")
        self.range_hint.setFont(theme.font(10))
        self.range_hint.setWordWrap(True)
        self.range_hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.range_hint.setTextFormat(Qt.TextFormat.PlainText)
        hlay.addWidget(self.range_hint)
        root.addWidget(header)

        self.busy_bar = QProgressBar(self)
        self.busy_bar.setObjectName("btBusy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedHeight(3)
        self.busy_bar.setStyleSheet(
            f"QProgressBar#btBusy {{ background: {c['border_light']}; border: none; height: 3px; }}"
            f"QProgressBar#btBusy::chunk {{ background: {c['accent']}; }}"
        )
        self.busy_bar.hide()
        root.addWidget(self.busy_bar)

        # ---- 错误条
        self.banner = QFrame(self)
        self.banner.setObjectName("btBanner")
        blay = QHBoxLayout(self.banner)
        blay.setContentsMargins(12, 7, 6, 7)
        blay.setSpacing(6)
        self.banner_label = QLabel("", self.banner)
        self.banner_label.setObjectName("btBannerText")
        self.banner_label.setWordWrap(True)
        self.banner_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.banner_label.setFont(theme.font(11))
        blay.addWidget(self.banner_label, 1)
        banner_close = QPushButton("×", self.banner)
        banner_close.setProperty("variant", "close-btn")
        banner_close.setFixedSize(24, 24)
        banner_close.setToolTip("关闭错误提示")
        banner_close.clicked.connect(self._clear_error)
        blay.addWidget(banner_close, 0, Qt.AlignmentFlag.AlignTop)
        self.banner.hide()
        banner_wrap = QVBoxLayout()
        banner_wrap.setContentsMargins(18, 8, 18, 0)
        banner_wrap.addWidget(self.banner)
        root.addLayout(banner_wrap)

        # ---- 主体：空态 / 报告
        self.stack = QStackedWidget(self)
        self.stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self.empty_page = self._build_empty_page()
        self.stack.addWidget(self.empty_page)
        self.report_page = QWidget(self)
        self.report_page.setObjectName("btReportPage")
        report_layout = QVBoxLayout(self.report_page)
        report_layout.setContentsMargins(0, 0, 0, 0)
        report_layout.setSpacing(0)
        self.report_content = self._build_report_content()
        report_layout.addWidget(self.report_content)
        self.stack.addWidget(self.report_page)
        root.addWidget(self.stack, 1)
        self.page_scroll.setWidget(self.scroll_host)
        outer.addWidget(self.page_scroll, 1)

        self._relayout_metrics(12, force=True)
        self._init_range_controls(self._current_range_timeframe())
        self._render_source_status()
        self._update_busy_ui()
        self._show_empty(
            "正在加载回测结果…",
            "正在读取当前方案的最新回测结果与历史记录。",
            loading=True,
        )

    def _build_empty_page(self) -> QWidget:
        c = self._c
        page = QWidget(self)
        page.setObjectName("btEmptyPage")
        v = QVBoxLayout(page)
        v.setContentsMargins(24, 24, 24, 24)
        v.setSpacing(0)
        v.addStretch(1)
        card = QFrame(page)
        card.setObjectName("btEmptyCard")
        card.setMaximumWidth(620)
        card.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(34, 28, 34, 28)
        cl.setSpacing(8)

        art = _EmptyChartArt(c, card)
        cl.addWidget(art, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty_title = QLabel("暂无回测结果", card)
        self.empty_title.setFont(theme.font(16, bold=True))
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title.setStyleSheet(f"color: {c['text']};")
        cl.addWidget(self.empty_title)
        self.empty_desc = QLabel("", card)
        self.empty_desc.setFont(theme.font(11))
        self.empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_desc.setWordWrap(True)
        self.empty_desc.setStyleSheet(f"color: {c['text_secondary']};")
        self.empty_desc.setMinimumWidth(440)
        cl.addWidget(self.empty_desc)
        cl.addSpacing(8)
        self.empty_run_btn = QPushButton("运行回测", card)
        self.empty_run_btn.setProperty("variant", "primary")
        self.empty_run_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_run_btn.setMinimumWidth(120)
        self.empty_run_btn.setFixedHeight(32)
        self.empty_run_btn.clicked.connect(self._on_run_clicked)
        cl.addWidget(self.empty_run_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        cl.addSpacing(2)
        self.empty_hint = QLabel("回测结果仅用于策略研究，不构成投资建议", card)
        self.empty_hint.setFont(theme.font(10))
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setStyleSheet(f"color: {c['muted']};")
        cl.addWidget(self.empty_hint)

        wrap = QHBoxLayout()
        wrap.addStretch(1)
        wrap.addWidget(card)
        wrap.addStretch(1)
        v.addLayout(wrap)
        v.addStretch(1)
        return page

    def _build_report_content(self) -> QWidget:
        c = self._c
        content = QWidget()
        content.setObjectName("btContent")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        content.setStyleSheet(f"QWidget#btContent {{ background: {c['bg']}; }}")
        v = QVBoxLayout(content)
        v.setContentsMargins(18, 10, 18, 14)
        v.setSpacing(8)

        # 演示数据提示条
        self.demo_note = QFrame(content)
        self.demo_note.setObjectName("btDemoNote")
        note_lay = QHBoxLayout(self.demo_note)
        note_lay.setContentsMargins(10, 5, 10, 5)
        note_lay.setSpacing(6)
        self.demo_note_label = QLabel("", self.demo_note)
        self.demo_note_label.setObjectName("btDemoNoteText")
        self.demo_note_label.setFont(theme.font(11))
        self.demo_note_label.setWordWrap(True)
        note_lay.addWidget(self.demo_note_label, 1)
        self.demo_note.hide()
        v.addWidget(self.demo_note)

        # 指标卡网格
        self.metrics_host = QWidget(content)
        self.metrics_host.setObjectName("btMetricsHost")
        self.metrics_grid = QGridLayout(self.metrics_host)
        self.metrics_grid.setContentsMargins(0, 0, 0, 0)
        self.metrics_grid.setHorizontalSpacing(8)
        self.metrics_grid.setVerticalSpacing(8)
        specs = [
            ("total_return", "累计收益"),
            ("annualized_return", "年化收益"),
            ("long_profit", "多仓盈利"),
            ("short_profit", "空仓盈利"),
            ("max_drawdown", "最大回撤"),
            ("sharpe", "夏普比率"),
            ("win_rate", "胜率"),
            ("profit_factor", "利润因子"),
            ("total_trades", "交易次数"),
            ("net_profit", "净利润"),
            ("final_equity", "最终权益"),
            ("total_fees", "手续费"),
        ]
        tips = {
            "annualized_return": "按回测区间几何年化（365 天/年）：((期末权益/初始权益)^(365/区间天数)-1)×100%；区间越短越不稳定；不足 1 天不年化；期末≤0 为 -100%。",
            "long_profit": "多仓（long）已实现净盈亏：多头平仓盈亏合计（pnl 已扣手续费）。下方显示多单笔数与胜率。",
            "short_profit": "空仓 = 空头持仓（short）的已实现净盈亏，不是无持仓；空头平仓盈亏合计（pnl 已扣手续费）。下方显示空头持仓笔数与胜率。",
            "total_fees": "手续费合计（total_fees）：已扣手续费，含在净利中（交易成本）。",
        }
        for key, title in specs:
            card = MetricCard(title, c, self.metrics_host)
            card.setToolTip(tips.get(key, title))
            self._metric_cards.append(card)
            self._metric_keys = getattr(self, "_metric_keys", [])
            self._metric_keys.append(key)
        v.addWidget(self.metrics_host)

        # 权益曲线卡
        chart_card = QFrame(content)
        chart_card.setObjectName("btCard")
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(14, 10, 14, 8)
        cl.setSpacing(4)
        chart_head = QHBoxLayout()
        chart_head.setSpacing(8)
        chart_title = QLabel("权益曲线", chart_card)
        chart_title.setFont(theme.font(13, bold=True))
        chart_title.setStyleSheet(f"color: {c['text']};")
        chart_head.addWidget(chart_title)
        chart_sub = QLabel("策略权益 · 等权买入持有基准 · 回撤区间", chart_card)
        chart_sub.setFont(theme.font(10))
        chart_sub.setStyleSheet(f"color: {c['muted']};")
        chart_head.addWidget(chart_sub)
        chart_head.addStretch(1)
        self.curve_dd_label = QLabel("", chart_card)
        self.curve_dd_label.setFont(theme.font(10))
        self.curve_dd_label.setStyleSheet(f"color: {c['muted']};")
        chart_head.addWidget(self.curve_dd_label)
        cl.addLayout(chart_head)
        self.equity_widget = EquityCurveWidget(self._ui, chart_card)
        self.curve = self.equity_widget  # 兼容别名
        cl.addWidget(self.equity_widget, 1)
        self.info_label = QLabel("", chart_card)
        self.info_label.setObjectName("btInfo")
        self.info_label.setFont(theme.font(11))
        self.info_label.setTextFormat(Qt.TextFormat.RichText)
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet(f"color: {c['text_secondary']};")
        cl.addWidget(self.info_label)
        v.addWidget(chart_card, 1)

        # 交易明细卡
        trades_card = QFrame(content)
        trades_card.setObjectName("btCard")
        tl = QVBoxLayout(trades_card)
        tl.setContentsMargins(14, 10, 14, 10)
        tl.setSpacing(6)
        thead = QHBoxLayout()
        thead.setSpacing(8)
        ttitle = QLabel("交易明细", trades_card)
        ttitle.setFont(theme.font(13, bold=True))
        ttitle.setStyleSheet(f"color: {c['text']};")
        thead.addWidget(ttitle)
        self.trades_note = QLabel("", trades_card)
        self.trades_note.setFont(theme.font(10))
        self.trades_note.setStyleSheet(f"color: {c['muted']};")
        thead.addWidget(self.trades_note)
        thead.addStretch(1)
        exit_hint = QLabel("净盈亏 = 已扣手续费后的平仓盈亏", trades_card)
        exit_hint.setFont(theme.font(10))
        exit_hint.setStyleSheet(f"color: {c['muted']};")
        thead.addWidget(exit_hint)
        tl.addLayout(thead)

        self.trades_stack = QStackedWidget(trades_card)
        self.trades_stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self.trades_empty = QLabel("暂无交易记录", trades_card)
        self.trades_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.trades_empty.setFont(theme.font(12))
        self.trades_empty.setStyleSheet(f"color: {c['muted']};")
        self.trades_empty.setMinimumHeight(160)
        self.trades_stack.addWidget(self.trades_empty)

        self.trades_table = QTableWidget(trades_card)
        self.trades_table.setColumnCount(13)
        self.trades_table.setHorizontalHeaderLabels(
            [
                "#",
                "标的",
                "方向",
                "开仓时间",
                "开仓价",
                "平仓时间",
                "平仓价",
                "手数",
                "净盈亏",
                "盈亏%",
                "手续费",
                "退出原因",
                "持仓",
            ]
        )
        self.trades_table.verticalHeader().setVisible(False)
        self.trades_table.verticalHeader().setDefaultSectionSize(28)
        self.trades_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.trades_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.trades_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.trades_table.setAlternatingRowColors(True)
        self.trades_table.setShowGrid(False)
        self.trades_table.setWordWrap(False)
        self.trades_table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.trades_table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.trades_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.trades_table.setMinimumHeight(196)
        self.trades_table.setMaximumHeight(300)
        self.trades_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.trades_table.setStyleSheet("QTableWidget { border: 1px solid %s; }" % c["border_light"])
        header_view = self.trades_table.horizontalHeader()
        header_view.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header_view.setStretchLastSection(False)
        header_view.setHighlightSections(False)
        header_view.setMinimumSectionSize(34)
        header_view.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col, w in enumerate(self._TRADE_MIN_WIDTHS):
            header_view.resizeSection(col, w)
        header_align = {
            0: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            2: int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
            4: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            6: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            7: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            8: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            9: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            10: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
            12: int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
        }
        for col, alignment in header_align.items():
            header_item = self.trades_table.horizontalHeaderItem(col)
            if header_item is not None:
                header_item.setTextAlignment(alignment)
        self.trades_table.setRowCount(0)
        self.trades_stack.addWidget(self.trades_table)
        self.trades_stack.setCurrentIndex(0)
        tl.addWidget(self.trades_stack, 1)
        v.addWidget(trades_card, 0)

        return content

    # ------------------------------------------------------------------ 属性 / 公共接口
    def current_result(self) -> Optional[Dict[str, Any]]:
        """最近展示的 result dict；尚无结果返回 None。"""
        return self._result

    def is_loading(self) -> bool:
        return bool(self._running or self._busy_refresh)

    # ------------------------------------------------------------------ 刷新 / 历史
    def _next_refresh_token(self) -> int:
        self._refresh_token += 1
        return self._refresh_token

    def refresh(self) -> None:
        """按当前 active scheme 异步重载最新回测结果（旧请求结果会被丢弃）。"""
        if self._running:
            self._pending_refresh = True
            return
        token = self._next_refresh_token()
        self._busy_refresh = True
        self._update_busy_ui()
        if self._result is None:
            self._show_empty(
                "正在加载回测结果…",
                "正在读取当前方案的最新回测结果与历史记录。",
                loading=True,
            )

        bridge = self.bridge
        controller = bridge.controller

        def work() -> Dict[str, Any]:
            listing = controller.list_schemes() or {}
            active_id = listing.get("active_scheme_id")
            scheme = None
            if active_id:
                scheme = bridge.scheme(active_id)
            latest = bridge.latest_result(active_id) if active_id else None
            history: List[Dict[str, Any]] = []
            if active_id:
                try:
                    raw = controller.list_results(active_id) or {}
                    history = list(raw.get("results") or [])
                except Exception:
                    history = []
            source_info = _bt_fetch_source(bridge)
            return {"active_id": active_id, "scheme": scheme, "result": latest, "history": history, "source": source_info}

        def ok(bundle: Dict[str, Any]) -> None:
            if token != self._refresh_token:
                return
            self._busy_refresh = False
            self._clear_error()
            self._apply_bundle(bundle)
            self._update_busy_ui()

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._refresh_token:
                return
            self._busy_refresh = False
            self._show_error(_compose_error(message, info))
            self._active_id = None
            self._scheme = None
            self._result = None
            self._history = []
            self._bt_source_info = _bt_source_fallback("refresh_error")
            self._populate_history()
            self._update_header()
            self._show_empty(
                "回测数据加载失败",
                "无法读取当前方案或最新回测结果。\n" + str(message or ""),
                button_text="重试",
                is_error=True,
            )
            self._update_busy_ui()

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _apply_bundle(self, bundle: Dict[str, Any]) -> None:
        active_id = bundle.get("active_id")
        scheme = bundle.get("scheme") if isinstance(bundle.get("scheme"), dict) else None
        result = bundle.get("result") if isinstance(bundle.get("result"), dict) else None
        src_info = bundle.get("source")
        self._bt_source_info = _bt_normalize_source_info(src_info) if isinstance(src_info, dict) else _bt_source_fallback("missing")
        self._active_id = active_id
        self._scheme = scheme
        self._history = [row for row in (bundle.get("history") or []) if isinstance(row, dict)]
        self._result = result
        self._populate_history()
        self._update_header()
        if result is not None:
            self._render_result(result, scroll_top=True)
            self._clear_error()
        else:
            self._render_no_result(scheme)
        self._update_busy_ui()

    def _populate_history(self) -> None:
        combo = self.history_combo
        self._populating_history = True
        combo.blockSignals(True)
        try:
            combo.clear()
            rows = self._history
            if not rows:
                combo.addItem("暂无历史结果", "")
                combo.setEnabled(False)
            else:
                for idx, row in enumerate(rows):
                    stamp = _parse_time_ms(row.get("created_at_ms") or row.get("created_at"))
                    metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
                    ret = _finite_or_none(metrics.get("total_return_pct"))
                    when = _fmt_time(stamp, "%m-%d %H:%M") if stamp is not None else "—"
                    ret_text = f"{ret:+.2f}%" if ret is not None else ""
                    prefix = "最新 · " if idx == 0 else ""
                    label = f"{prefix}{when}  {ret_text}".strip()
                    rid = str(row.get("result_id") or "")
                    combo.addItem(label, rid)
                    combo.setItemData(
                        combo.count() - 1,
                        f"结果 {rid}\n时间 {_fmt_time(stamp, '%Y-%m-%d %H:%M:%S')}\n交易 {row.get('trade_count', '—')} 笔",
                        Qt.ItemDataRole.ToolTipRole,
                    )
                combo.setEnabled(not self._running)
                combo.setCurrentIndex(0)
        finally:
            combo.blockSignals(False)
            self._populating_history = False

    def _select_history_by_id(self, result_id: Optional[str]) -> None:
        if not result_id:
            return
        combo = self.history_combo
        self._populating_history = True
        combo.blockSignals(True)
        try:
            for idx in range(combo.count()):
                if combo.itemData(idx) == result_id:
                    combo.setCurrentIndex(idx)
                    break
        finally:
            combo.blockSignals(False)
            self._populating_history = False

    def _on_history_changed(self, index: int) -> None:
        if self._populating_history or self._history_loading or self._running:
            return
        rid = self.history_combo.itemData(index)
        if not rid:
            return
        if self._result is not None and self._result.get("result_id") == rid:
            return
        self._load_history_result(str(rid))

    def _load_history_result(self, result_id: str) -> None:
        if self._running or self._history_loading:
            return
        if not self._active_id:
            return
        token = self._next_refresh_token()
        self._history_loading = True
        self._busy_refresh = True
        self._update_busy_ui()
        bridge = self.bridge
        controller = bridge.controller
        scheme_id = self._active_id

        def work() -> Dict[str, Any]:
            raw = controller.get_result(result_id, scheme_id)
            # controller.get_result 返回 {"scheme_id": ..., "result": {...}}；兼容直接返回 result 的实现
            if isinstance(raw, dict) and "result" in raw:
                result = raw.get("result")
            else:
                result = raw
            if not isinstance(result, dict) or not (
                result.get("metrics") or result.get("equity_curve") or result.get("result_id")
            ):
                raise RuntimeError("历史回测结果不存在或已被清理")
            return {"result": result}

        def ok(bundle: Dict[str, Any]) -> None:
            if token != self._refresh_token:
                return
            self._history_loading = False
            self._busy_refresh = False
            self._clear_error()
            result = bundle.get("result") or {}
            self._result = result
            self._populate_history()
            self._select_history_by_id(str(result.get("result_id") or result_id))
            self._update_header()
            self._render_result(result, scroll_top=True)
            self._update_busy_ui()

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._refresh_token:
                return
            self._history_loading = False
            self._busy_refresh = False
            self._show_error("历史结果加载失败：" + _compose_error(message, info))
            self._populate_history()
            if self._result is not None:
                self._select_history_by_id(str(self._result.get("result_id") or ""))
            self._update_busy_ui()

        run_async(work, on_ok=ok, on_error=err, owner=self)

    # ------------------------------------------------------------------ 运行回测
    def _on_run_clicked(self) -> None:
        self.run_backtest(None)

    def run_backtest(self, scheme_id: Optional[str] = None) -> None:
        """异步运行回测（不切换模式、不切换方案）；成功后刷新并发出 resultReady。"""
        if self._running:
            return
        controller = self.bridge.controller
        target = str(scheme_id or "").strip()
        if not target:
            target = str(getattr(controller, "active_scheme_id", "") or "").strip()
        if not target:
            try:
                target = str((controller.list_schemes() or {}).get("active_scheme_id") or "").strip()
            except Exception:
                target = ""
        if not target:
            self._show_error("没有可回测的方案，请先在策略工坊中选择或创建一个方案。")
            self._show_empty(
                "没有可回测的方案",
                "请先在策略工坊中创建或设为当前方案，然后再运行回测。",
                button_text="运行回测",
                is_error=False,
            )
            return

        # v5.0：自定义时间区间优先（回测仅用已收盘 K 线，自动剔除未完成K线）；否则读取 K 线数量
        if self._is_custom_time():
            tf_now = str(self._current_range_timeframe() or "15m").strip().lower() or "15m"
            start_ms, end_ms = self._custom_time_bounds_ms()
            actual = _bt_range_closed_bars(start_ms, end_ms, tf_now)
            if actual < 10:
                self._show_error("所选时间区间内已收盘 K 线约 %d 根（至少 10 根），请扩大时间区间或选择更小周期。" % actual)
                return
            if actual > 16000:
                self._show_error("所选时间区间内已收盘 K 线约 %d 根，超过回测上限 16000 根，请缩短区间或增大周期。" % actual)
                return
            chosen_bars = int(actual)
        else:
            try:
                chosen_bars = _bt_clamp_bars(self.bars_spin.value())
            except Exception:
                chosen_bars = _bt_clamp_bars(self._range_bars)
        self._range_bars = chosen_bars
        # v4.3：本次回测数据源（get_backtest_source 优先；缺失/异常则交由后端默认）
        run_source_info = _bt_fetch_source(self.bridge)

        # 使尚未返回的 refresh 请求失效
        self._refresh_token += 1
        self._busy_refresh = False
        self._history_loading = False
        self._running = True
        self._run_token += 1
        token = self._run_token
        self._pending_refresh = False
        self._clear_error()
        self._set_local_status("本地数据：正在下载/同步并校验所需K线…（随后只读本地 cache 回测）", tone="warn")
        self._update_busy_ui()
        self.backtestStarted.emit(target)

        bridge = self.bridge

        def work() -> Dict[str, Any]:
            scheme = bridge.scheme(target)
            if not isinstance(scheme, dict) or not scheme:
                raise RuntimeError("无法读取方案：%s" % target)
            payload = self._build_backtest_payload(target, scheme, int(chosen_bars), run_source_info)
            # v5.0：先把所需 K 线下载/补齐到本地 cache（按时间戳增量），再只读本地数据回测
            prep: Any = None
            prep_fn = getattr(bridge, "prepare_backtest_data", None)
            if callable(prep_fn) and str(payload.get("data_mode") or "") == "local":
                prep = prep_fn(dict(payload))
                if isinstance(prep, dict) and (prep.get("ok") is False or prep.get("ready") is False):
                    errors = list(prep.get("errors") or [])
                    raise RuntimeError("本地数据准备失败" + ("：" + "；".join(str(e) for e in errors[:3]) if errors else ""))
            result = bridge.run_backtest(payload)
            if not isinstance(result, dict):
                raise RuntimeError("回测返回结果格式异常")
            try:
                active_after = (controller.list_schemes() or {}).get("active_scheme_id")
            except Exception:
                active_after = self._active_id
            history: List[Dict[str, Any]] = []
            try:
                history = list((controller.list_results(target) or {}).get("results") or [])
            except Exception:
                history = []
            return {
                "scheme": scheme,
                "result": result,
                "history": history,
                "active_after": active_after,
                "source": run_source_info,
                "prep": prep,
            }

        def ok(bundle: Dict[str, Any]) -> None:
            nonlocal token
            if token != self._run_token:
                return
            self._running = False
            result = bundle.get("result") or {}
            scheme = bundle.get("scheme") or {}
            self._result = result
            self._scheme = scheme
            self._bt_source_info = _bt_normalize_source_info(bundle.get("source")) if isinstance(bundle.get("source"), dict) else _bt_source_fallback("missing")
            if bundle.get("active_after"):
                self._active_id = bundle.get("active_after")
            self._history = [row for row in (bundle.get("history") or []) if isinstance(row, dict)]
            self._populate_history()
            self._select_history_by_id(str(result.get("result_id") or ""))
            self._update_header()
            self._render_result(result, scroll_top=True)
            self._clear_error()
            prep = bundle.get("prep")
            if isinstance(prep, dict):
                self._apply_prepare_result(prep)
            else:
                self._local_ready = True
                self._set_local_status("本地数据：回测完成（本地读取）", tone="ok")
            self._update_busy_ui()
            self.backtestFinished.emit(True, target)
            self.resultReady.emit(result)
            if self._pending_refresh:
                self._pending_refresh = False
                self.refresh()

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._run_token:
                return
            self._running = False
            if self._local_ready:
                self._set_local_status("本地数据：回测失败（本地数据状态可能已就绪，见上方错误）", tone="warn")
            text = "回测运行失败：" + _compose_error(message, info)
            self._show_error(text)
            if self._result is None:
                self._show_empty(
                    "回测运行失败",
                    str(message or "回测执行失败，请查看运行日志。"),
                    button_text="重试",
                    is_error=True,
                )
            self._update_busy_ui()
            self.backtestFinished.emit(False, target)
            if self._pending_refresh:
                self._pending_refresh = False
                self.refresh()

        run_async(work, on_ok=ok, on_error=err, owner=self)

    # ------------------------------------------------------------------ 加载结果渲染
    def _render_no_result(self, scheme: Optional[Dict[str, Any]]) -> None:
        if scheme:
            name = str(scheme.get("name") or scheme.get("id") or "当前方案")
            self._show_empty(
                "暂无回测结果",
                "方案「%s」尚未运行回测。点击下方按钮运行一次，即可查看收益、回撤、权益曲线与逐笔交易。" % name,
                button_text="运行回测",
                is_error=False,
            )
        else:
            self._show_empty(
                "尚未选择策略方案",
                "当前没有激活的方案。请先在策略工坊中创建或启用一个方案，再运行回测。",
                button_text="运行回测",
                is_error=False,
            )

    def _show_empty(
        self,
        title: str,
        desc: str,
        button_text: str = "运行回测",
        *,
        loading: bool = False,
        is_error: bool = False,
    ) -> None:
        c = self._c
        self.empty_title.setText(title)
        self.empty_desc.setText(desc)
        self.empty_title.setStyleSheet(f"color: {c['down'] if is_error else c['text']};")
        self.empty_run_btn.setText("重试" if is_error and not loading else (button_text or "运行回测"))
        self.empty_run_btn.setVisible(not loading)
        self.empty_run_btn.setEnabled(not loading and not self._running)
        self.empty_hint.setVisible(not loading)
        try:
            self.report_page.setVisible(False)
            self.report_page.setMaximumHeight(0)
        except Exception:
            pass
        self.stack.setCurrentIndex(0)
        try:
            self.page_scroll.verticalScrollBar().setValue(0)
        except Exception:
            pass
        self._update_ai_ui()

    def _show_error(self, text: str) -> None:
        self.banner_label.setText(str(text or "操作失败"))
        self.banner.show()

    def _clear_error(self) -> None:
        self.banner_label.setText("")
        self.banner.hide()

    # ------------------------------------------------------------------ v4.3 数据源状态文案
    def _render_source_status(self) -> None:
        """只读数据源状态：优先当前展示结果的 source（含历史切换）；无结果时用 get_backtest_source()。"""
        if not hasattr(self, "bt_data_source_label"):
            return
        c = self._c
        result = self._result if isinstance(self._result, dict) else None
        from_result = result is not None
        if from_result:
            state = _bt_result_source_info(result)
        else:
            state = _bt_normalize_source_info(self._bt_source_info)
            if not state.get("ok"):
                state = _bt_source_fallback(str(state.get("error") or "fallback"))
        self._bt_source_view = dict(state)
        is_demo = bool(state.get("is_demo"))
        live = bool(state.get("live_sync")) and not is_demo
        display = BT_SOURCE_SYNTHETIC_DISPLAY if is_demo else str(state.get("display_name") or "—")
        cfg = _bt_normalize_source_info(self._bt_source_info) if isinstance(self._bt_source_info, dict) else _bt_source_fallback("init")
        label = self.bt_data_source_label
        badge = self.bt_live_sync_badge
        green = c.get("up", "#199C61")
        warning = c.get("warning", "#BE7A12")
        secondary = c.get("text_secondary", "#4B5563")
        label.setText("回测数据源：%s" % display)
        label.setProperty("sourceState", "live" if live else ("demo" if is_demo else "other"))
        label.setToolTip("")
        badge.setToolTip("")
        if live:
            label.setStyleSheet(
                "QLabel#btDataSourceLabel { color: %s; font-size: 10px; font-weight: 700; background: transparent; border: none; }" % green
            )
            badge.setText("● 同步实盘")
            badge.setStyleSheet(
                "QLabel#btLiveSyncBadge { color: %s; background: %s; border: 1px solid %s; border-radius: 3px;"
                " padding: 1px 6px; font-size: 9px; font-weight: 700; }" % (green, c.get("up_soft", "#EAF7EF"), c.get("up_border", "#B7E2C7"))
            )
            badge.show()
            tip = "回测与图表自动读取 OKX 公共行情，已收盘 K 线；无需手动导入。"
            if from_result:
                tip += " 当前显示的是所选结果的实盘行情数据源。"
                if cfg.get("ok") and not cfg.get("live_sync") and cfg.get("source") != state.get("source"):
                    tip += " 下次回测数据源：%s。" % cfg.get("display_name", "—")
            label.setToolTip(tip)
            badge.setToolTip(tip)
            return
        badge.hide()
        if is_demo:
            label.setStyleSheet(
                "QLabel#btDataSourceLabel { color: %s; font-size: 10px; font-weight: 700; background: #FFF8E8;"
                " border: 1px solid #F0D9A8; border-radius: 3px; padding: 1px 6px; }" % warning
            )
            if from_result:
                tip = "当前显示的是合成演示行情（synthetic）生成的历史回测结果，仅用于演示与功能验证，不代表真实市场表现。"
                if cfg.get("ok"):
                    tip += " 下次回测数据源：%s。" % cfg.get("display_name", "—")
            elif state.get("error") in ("missing", "exception", "invalid", "missing_source"):
                tip = "未获取到回测数据源配置（get_backtest_source），已回退为合成演示数据（仅用于功能验证，不代表真实市场表现）。"
            else:
                tip = "当前为合成演示行情（synthetic），仅用于演示与功能验证，不代表真实市场表现。"
            label.setToolTip(tip)
            badge.setToolTip("")
            return
        label.setStyleSheet(
            "QLabel#btDataSourceLabel { color: %s; font-size: 10px; font-weight: 600; background: transparent; border: none; }" % secondary
        )
        tip = "回测数据源：%s。" % display
        if from_result and cfg.get("ok") and cfg.get("source") != state.get("source"):
            tip += " 下次回测数据源：%s。" % cfg.get("display_name", "—")
        label.setToolTip(tip)

    def _update_header(self) -> None:
        c = self._c
        result = self._result if isinstance(self._result, dict) else None
        scheme = self._scheme if isinstance(self._scheme, dict) else None
        # v4.2：先同步回测范围（预设随方案周期重算；自定义保持数值；历史/刷新不重置）
        try:
            self._sync_range_for_timeframe(self._current_range_timeframe())
        except Exception:
            pass
        try:
            self._render_source_status()
        except Exception:
            pass
        if result is not None:
            scheme_name = str(result.get("scheme_name") or (scheme or {}).get("name") or "—")
            scheme_id = str(result.get("scheme_id") or (scheme or {}).get("id") or "")
            timeframe = str(result.get("timeframe") or (scheme or {}).get("timeframe") or "—")
            symbols = result.get("symbols") or (scheme or {}).get("symbols") or []
            curve = result.get("equity_curve") or []
            start_ms = curve[0].get("time") if curve and isinstance(curve[0], dict) else None
            end_ms = curve[-1].get("time") if curve and isinstance(curve[-1], dict) else None
            sinfo = _bt_result_source_info(result)
            source_raw = str(result.get("source") or "")
            source_display = str(sinfo.get("display_name") or "—")
            is_demo = bool(sinfo.get("is_demo"))
            live_sync = bool(sinfo.get("live_sync")) and not is_demo
        elif scheme is not None:
            scheme_name = str(scheme.get("name") or scheme.get("id") or "—")
            scheme_id = str(scheme.get("id") or "")
            timeframe = str(scheme.get("timeframe") or "—")
            symbols = scheme.get("symbols") or []
            start_ms = end_ms = None
            source_raw = ""
            source_display = ""
            is_demo = False
            live_sync = False
        else:
            self.meta_label.setText("尚未选择策略方案")
            self.demo_badge.hide()
            self.demo_badge.setText("")
            self.demo_badge.setToolTip("")
            self.demo_note.hide()
            self.demo_note_label.setText("")
            return

        muted = c.get("muted", "#7B8797")
        text_color = c.get("text", "#1D2633")
        sep = f"<span style='color:{c.get('border', '#C7D0DB')}'>  ·  </span>"
        parts = [
            f"<span style='color:{muted}'>方案</span> <b style='color:{text_color}'>{html.escape(scheme_name)}</b>"
            + (f" <span style='color:{muted}; font-family:{c.get('font_mono')};'>{html.escape(scheme_id)}</span>" if scheme_id else ""),
            f"<span style='color:{muted}'>周期</span> <b style='color:{text_color}'>{html.escape(timeframe)}</b>",
        ]
        result_bars: Optional[int] = None
        if result is not None:
            try:
                result_bars = int(round(float(result.get("bars"))))
            except Exception:
                result_bars = None
        if start_ms is not None and end_ms is not None:
            span_text = f"{_fmt_time(start_ms, '%m-%d %H:%M')} → {_fmt_time(end_ms, '%m-%d %H:%M')}"
            if result_bars is not None:
                span_text += " · %d 根" % result_bars
            parts.append(f"<span style='color:{muted}'>区间</span> <span style='color:{text_color}'>{html.escape(span_text)}</span>")
        elif result_bars is not None:
            parts.append(f"<span style='color:{muted}'>K线</span> <span style='color:{text_color}'>{result_bars} 根</span>")
        if isinstance(symbols, list) and symbols:
            sym_short = " / ".join(_short_symbol(item).split("/")[0] for item in symbols[:6])
            parts.append(f"<span style='color:{muted}'>标的</span> <span style='color:{text_color}'>{html.escape(sym_short)}</span>")
        if result is not None:
            if is_demo:
                parts.append(f"<span style='color:{c.get('warning', '#BE7A12')}'><b>数据源 合成演示数据</b> ({html.escape(source_raw or 'synthetic')}, 仅功能验证)</span>")
            elif live_sync:
                parts.append(
                    f"<span style='color:{muted}'>数据来源</span> <b style='color:{c.get('up', '#199C61')}'>{html.escape(source_display)}</b>"
                    f" <span style='color:{muted}'>（已收盘 K 线 · 同步实盘）</span>"
                )
            else:
                parts.append(f"<span style='color:{muted}'>数据来源</span> <span style='color:{text_color}'>{html.escape(source_display)}</span>")
            metrics = result.get("metrics") or {}
            bench = _finite_or_none(metrics.get("benchmark_return_pct"))
            if bench is not None:
                bcolor = c.get("up", "#199C61") if bench > 0 else (c.get("down", "#D94A4F") if bench < 0 else text_color)
                parts.append(f"<span style='color:{muted}'>基准收益</span> <b style='color:{bcolor}'>{bench:+.2f}%</b>")
        self.meta_label.setText(sep.join(parts))
        self.demo_badge.setVisible(bool(is_demo and result is not None))
        # 合成演示提示条（仅报告页）
        if result is not None and is_demo:
            self.demo_badge.setText("合成演示")
            self.demo_badge.setToolTip("本结果基于内置合成行情（synthetic），仅用于演示与功能验证，不代表真实市场表现")
            self.demo_note_label.setText(
                "合成演示数据 · 本报告基于内置合成行情（synthetic）生成，仅用于功能验证，不代表真实市场表现，不构成投资建议。"
            )
            self.demo_note.show()
        else:
            self.demo_badge.setText("")
            self.demo_badge.setToolTip("")
            self.demo_note_label.setText("")
            self.demo_note.hide()

    def _update_busy_ui(self) -> None:
        busy = bool(self._running or self._busy_refresh or self._local_busy)
        self.busy_bar.setVisible(busy)
        if self._local_busy and not self._running:
            self.run_btn.setText("本地数据同步中…")
            self.run_btn.setEnabled(False)
        elif self._running:
            self.run_btn.setText("回测运行中…")
            self.run_btn.setEnabled(False)
        else:
            self.run_btn.setText("运行回测")
            self.run_btn.setEnabled(True)
        if hasattr(self, "bt_download_btn"):
            try:
                self.bt_download_btn.setText("同步中…" if self._local_busy else "下载/同步数据")
                self.bt_download_btn.setEnabled(not busy)
            except Exception:
                pass
        self.history_combo.setEnabled((not self._running) and (not self._history_loading) and bool(self._history))
        self.history_label.setEnabled(not self._running)
        if not self._running:
            if self._result is None:
                self.empty_run_btn.setEnabled(not busy)
                if busy:
                    self.empty_run_btn.setEnabled(False)
            else:
                self.empty_run_btn.setEnabled(True)
        else:
            self.empty_run_btn.setEnabled(False)
        if self._busy_refresh and self._running:
            self.run_btn.setText("回测运行中…")
        self._update_range_controls_enabled()
        self._update_ai_ui()

    # ------------------------------------------------------------------ v5.0 本地数据 / 时间区间
    def _set_local_status(self, text: str, *, tone: str = "muted") -> None:
        self._local_text = str(text or "")
        if not hasattr(self, "bt_local_data_label"):
            return
        colors = {
            "muted": self._c.get("muted", "#7B8797"),
            "ok": self._c.get("up", "#199C61"),
            "warn": self._c.get("warning", "#BE7A12"),
            "error": self._c.get("down", "#D94A4F"),
        }
        try:
            self.bt_local_data_label.setText(self._local_text)
            self.bt_local_data_label.setStyleSheet(f"color: {colors.get(tone, colors['muted'])};")
            self.bt_local_data_label.setToolTip(self._local_text + "\n本地缓存目录：data/klines_cache（按 source/symbol/timeframe 存储；按时间戳增量同步）")
        except Exception:
            pass

    def _build_backtest_payload(self, target: str, scheme: Dict[str, Any], bars: int, run_source_info: Dict[str, Any]) -> Dict[str, Any]:
        tf = str(scheme.get("timeframe") or self._current_range_timeframe() or "15m").strip().lower() or "15m"
        payload: Dict[str, Any] = {
            "scheme_id": target,
            "timeframe": tf,
        }
        # 本地优先（data_mode=local）仅适用于 OKX 公共行情本地缓存；合成数据源保持原路径。
        src = str(run_source_info.get("source") or "").strip().lower()
        if src == "okx" or not src:
            payload["data_mode"] = "local"
        if self._is_custom_time():
            start_ms, end_ms = self._custom_time_bounds_ms()
            actual = _bt_range_closed_bars(start_ms, end_ms, tf)
            if actual < 10:
                raise ValueError("所选时间区间内已收盘 K 线约 %d 根（至少 10 根），请扩大时间区间或选择更小周期" % actual)
            if actual > 16000:
                raise ValueError("所选时间区间内已收盘 K 线约 %d 根，超过回测上限 16000 根，请缩短区间或增大周期" % actual)
            payload["start_ms"] = int(start_ms)
            payload["end_ms"] = int(end_ms)
        else:
            payload["bars"] = int(bars)
        symbols = scheme.get("symbols")
        if isinstance(symbols, list) and symbols:
            payload["symbols"] = list(symbols)
        if run_source_info.get("ok") and run_source_info.get("source"):
            payload["source"] = str(run_source_info.get("source"))
        return payload

    def _apply_prepare_result(self, prep: Any) -> None:
        if not isinstance(prep, dict) or prep.get("ok") is False or prep.get("ready") is False:
            errors = []
            if isinstance(prep, dict):
                errors = list(prep.get("errors") or [])
            self._set_local_status("本地数据：准备未完成" + ("：" + "；".join(str(e) for e in errors[:2]) if errors else ""), tone="warn")
            return
        total = int(prep.get("total_bars") or prep.get("bars") or 0)
        downloaded = int(prep.get("downloaded_bars") or 0)
        n_sym = len(prep.get("per_symbol") or []) or len(prep.get("symbols") or [])
        when = time.strftime("%H:%M:%S")
        extra = ("本次下载 %d 根" % downloaded) if downloaded > 0 else "缓存命中/仅按时间戳补新"
        self._local_ready = True
        self._set_local_status(
            "本地数据：已就绪 · %d 个标的 / %d 根 · %s · 同步 %s（本地 cache）" % (n_sym, total, extra, when),
            tone="ok",
        )

    def _on_download_clicked(self, *_args) -> None:
        """仅下载/同步本地 K 线数据（不运行回测）；已有缓存按时间戳只补缺失。"""
        if self._running or self._local_busy:
            return
        bridge = self.bridge
        controller = getattr(bridge, "controller", None)
        target = str(getattr(controller, "active_scheme_id", "") or "").strip()
        if not target:
            try:
                target = str((controller.list_schemes() or {}).get("active_scheme_id") or "").strip()
            except Exception:
                target = ""
        if not target and isinstance(self._scheme, dict):
            target = str(self._scheme.get("id") or "").strip()
        if not target:
            self._show_error("没有可回测的方案，无法准备本地数据。")
            return
        try:
            chosen = int(self.bars_spin.value()) if not self._is_custom_time() else int(self._range_bars)
        except Exception:
            chosen = int(self._default_bars)
        prep_fn = getattr(bridge, "prepare_backtest_data", None)
        if not callable(prep_fn):
            self._show_error("当前版本缺少本地数据准备接口（prepare_backtest_data）")
            return
        run_source_info = _bt_fetch_source(bridge)
        if str(run_source_info.get("source") or "").strip().lower() not in ("", "okx"):
            self._show_error("当前回测数据源不是 OKX 公共行情，无法使用本地 K 线缓存；请切换数据源或使用合成数据直接回测。")
            return

        def work() -> Dict[str, Any]:
            scheme = bridge.scheme(target)
            if not isinstance(scheme, dict) or not scheme:
                raise RuntimeError("无法读取方案：%s" % target)
            payload = self._build_backtest_payload(target, scheme, chosen, run_source_info)
            prep = prep_fn(payload)
            if not isinstance(prep, dict):
                raise RuntimeError("本地数据准备返回格式异常")
            return prep

        self._local_busy = True
        self._clear_error()
        self._set_local_status("本地数据：正在下载/同步所需K线到本地 cache…", tone="warn")
        self._update_busy_ui()
        self._update_range_controls_enabled()

        def ok(prep: Any) -> None:
            self._local_busy = False
            self._apply_prepare_result(prep)
            self._clear_error()
            self._update_busy_ui()
            self._update_range_controls_enabled()

        def err(message: str, info: Dict[str, Any]) -> None:
            self._local_busy = False
            self._set_local_status("本地数据：下载/同步失败（见上方错误）", tone="error")
            self._show_error("本地数据下载/同步失败：" + _compose_error(message, info))
            self._update_busy_ui()
            self._update_range_controls_enabled()

        run_async(work, on_ok=ok, on_error=err, owner=self)

    # ------------------------------------------------------------------ AI 分析（v2）
    def _ai_parent(self) -> QWidget:
        try:
            window = self.window()
            if isinstance(window, QWidget):
                return window
        except Exception:
            pass
        return self

    def _ai_default_dir(self) -> str:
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

    def _ai_current_key(self) -> str:
        return _result_cache_key(self._result)

    def _update_ai_ui(self) -> None:
        """统一维护 AI 按钮可用性 / 文案 / 状态标签 / tooltip（不改动回测或历史状态）。"""
        if not hasattr(self, "ai_btn") or not hasattr(self, "ai_state_lbl"):
            return
        has_result = isinstance(self._result, dict) and bool(self._result)
        rid = self._ai_current_key()
        running = bool(self._ai_running)
        self.ai_btn.setText("AI 分析中…" if running else "AI 分析")
        enabled = bool(has_result and (not running) and (not self._running) and (not self._busy_refresh))
        self.ai_btn.setEnabled(enabled)

        state_text = ""
        tone = "muted"
        if running and self._ai_target_id == rid:
            state_text, tone = "正在生成分析…", "accent"
        elif has_result and rid and rid in self._ai_analysis:
            state_text, tone = "已有分析缓存", "muted"
        elif has_result and rid and rid == self._ai_error_id:
            if self._ai_error_kind == "unconfigured":
                state_text, tone = "尚未配置智能体 API", "warn"
            else:
                state_text, tone = "AI 分析失败，可重试", "error"
        self.ai_state_lbl.setText(state_text)
        self.ai_state_lbl.setVisible(bool(state_text))
        c = self._c
        color = {
            "accent": c.get("accent", "#1F6FD6"),
            "warn": c.get("warning", "#BE7A12"),
            "error": c.get("down", "#D94A4F"),
            "muted": c.get("muted", "#7B8797"),
        }.get(tone, c.get("muted", "#7B8797"))
        self.ai_state_lbl.setStyleSheet(f"color: {color}; font-size: 10px;")

        if not has_result:
            tip = "当前没有回测结果；运行回测后可生成 AI 分析报告。"
        elif running:
            tip = "AI 分析生成中（后台异步，不阻塞界面）；完成后将弹出分析报告。"
        elif rid in self._ai_analysis:
            tip = "当前结果已有 AI 分析缓存；点击直接查看（重新运行回测可生成新的 result_id 与最新分析）。"
        elif rid == self._ai_error_id and self._ai_error_kind == "unconfigured":
            tip = "尚未配置智能体 API：请到 设置 → 智能体 API 填写 Base URL / Model / API Key 并测试连接后重试。"
        elif rid == self._ai_error_id:
            tip = "上次 AI 分析失败；点击可再次尝试（也可稍后重试）。"
        else:
            tip = "调用智能体 API 为当前回测结果生成中文分析报告（异步，不阻塞界面）。"
        self.ai_btn.setToolTip(tip)

    def _on_ai_analysis_clicked(self, *_args) -> None:
        if self._ai_running or self._running:
            return
        result = self._result if isinstance(self._result, dict) else None
        if not result:
            return
        rid = _result_cache_key(result)
        cached = self._ai_analysis.get(rid) if rid else None
        if isinstance(cached, dict) and str(cached.get("analysis") or "").strip():
            if self._ai_error_id == rid:
                self._ai_error_id = None
                self._ai_error_kind = ""
            self._update_ai_ui()
            self._show_ai_analysis_dialog(result, cached, cached=True)
            return
        self._start_ai_analysis(result)

    def _store_ai_analysis(self, rid: str, data: Dict[str, Any]) -> None:
        if not rid:
            return
        self._ai_analysis[rid] = data
        # 限制内存中的缓存数量（按插入顺序淘汰最旧）
        while len(self._ai_analysis) > 16:
            try:
                self._ai_analysis.pop(next(iter(self._ai_analysis)))
            except Exception:
                break

    def _start_ai_analysis(self, result: Dict[str, Any]) -> None:
        """异步调用 bridge.analyze_backtest(result)；不阻塞 UI，防重复点击。"""
        if self._ai_running or self._running:
            return
        if not isinstance(result, dict) or not result:
            return
        rid = _result_cache_key(result)
        self._ai_running = True
        self._ai_target_id = rid
        self._ai_error_id = None
        self._ai_error_kind = ""
        self._ai_token += 1
        token = self._ai_token
        self._update_ai_ui()

        analyze = getattr(self.bridge, "analyze_backtest", None)
        if not callable(analyze):
            self._ai_running = False
            self._ai_target_id = None
            self._handle_ai_failure(
                _AI_UNAVAILABLE_TEXT,
                {"code": "AI_NOT_AVAILABLE"},
                result,
            )
            return

        ai_result = dict(result)
        try:
            sinfo = _bt_result_source_info(result)
            if not str(ai_result.get("source_display_name") or "").strip():
                ai_result["source_display_name"] = str(sinfo.get("display_name") or "")
            if ai_result.get("source_is_demo") is None:
                ai_result["source_is_demo"] = bool(sinfo.get("is_demo"))
        except Exception:
            pass

        def work() -> Any:
            return analyze(ai_result)

        def ok(payload: Any) -> None:
            if token != self._ai_token:
                return
            self._ai_running = False
            self._ai_target_id = None
            if not isinstance(payload, dict):
                self._handle_ai_failure(
                    "AI 分析返回格式异常，请稍后重试。",
                    {"code": "AI_REQUEST_FAILED"},
                    result,
                )
                return
            if payload.get("ok") is False:
                info: Dict[str, Any] = {
                    "code": payload.get("code") or payload.get("error_code") or payload.get("error") or "",
                    "details": payload.get("details") if isinstance(payload.get("details"), dict) else {},
                }
                self._handle_ai_failure(
                    payload.get("message") or payload.get("error") or "AI 分析请求失败，请稍后重试。",
                    info,
                    result,
                )
                return
            analysis = payload.get("analysis")
            if not isinstance(analysis, str) or not analysis.strip():
                self._handle_ai_failure(
                    "AI 返回的分析内容为空，请稍后重试。",
                    {"code": "AI_EMPTY"},
                    result,
                )
                return
            data = dict(payload)
            data["analysis"] = analysis
            self._store_ai_analysis(rid, data)
            self._ai_error_id = None
            self._ai_error_kind = ""
            self._update_ai_ui()
            if rid and self._ai_current_key() == rid:
                self._show_ai_analysis_dialog(result, data, cached=False)

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._ai_token:
                return
            self._ai_running = False
            self._ai_target_id = None
            self._handle_ai_failure(message, info or {}, result)

        run_async(work, on_ok=ok, on_error=err, owner=self)

    def _handle_ai_failure(self, message: Any, info: Any, result: Dict[str, Any]) -> None:
        rid = _result_cache_key(result)
        info_dict = info if isinstance(info, dict) else {}
        self._ai_error_id = rid or None
        if _ai_is_unconfigured(message, info_dict):
            self._ai_error_kind = "unconfigured"
            self._update_ai_ui()
            self._show_unconfigured_dialog()
            return
        self._ai_error_kind = "error"
        self._update_ai_ui()
        text = _ai_error_text(message, info_dict)
        code = _ai_error_code(info_dict)
        can_retry = bool(
            self._result is not None
            and self._ai_current_key() == rid
            and (not self._running)
        )
        self._show_ai_error_dialog(text, code, allow_retry=can_retry, result=result)

    def _show_unconfigured_dialog(self) -> None:
        dlg = AIAnalysisErrorDialog(
            kind="unconfigured",
            parent=self._ai_parent(),
            ui=self._ui,
        )
        self._ai_error_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._ai_error_dialog = None
        self._update_ai_ui()

    def _show_ai_error_dialog(
        self,
        message: str,
        code: str,
        *,
        allow_retry: bool,
        result: Dict[str, Any],
    ) -> None:
        dlg = AIAnalysisErrorDialog(
            kind="error",
            message=message,
            code=code,
            allow_retry=allow_retry,
            parent=self._ai_parent(),
            ui=self._ui,
        )
        self._ai_error_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._ai_error_dialog = None
        retry = bool(dlg.retry_requested)
        self._update_ai_ui()
        if retry and self._result is not None and self._ai_current_key() == _result_cache_key(result) and not self._running:
            QTimer.singleShot(0, lambda res=result: self._start_ai_analysis(res))

    def _show_ai_analysis_dialog(self, result: Dict[str, Any], data: Dict[str, Any], *, cached: bool = False) -> None:
        try:
            dlg = AIAnalysisDialog(
                data,
                result=result,
                scheme=self._scheme,
                ui=self._ui,
                parent=self._ai_parent(),
                cached=cached,
                default_dir=self._ai_default_dir(),
            )
        except Exception as exc:
            self._handle_ai_failure(
                "无法展示 AI 分析报告：%s" % exc,
                {"code": "AI_RENDER_FAILED"},
                result,
            )
            return
        self._ai_dialog = dlg
        self._ai_last_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._ai_dialog = None
        self._update_ai_ui()

    # ------------------------------------------------------------------ 主渲染
    def _render_result(self, result: Dict[str, Any], *, scroll_top: bool = False) -> None:
        self._result = result
        metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
        self._update_metrics(metrics, result)
        self.equity_widget.set_result(result)
        self._render_trades(result)
        self._update_info(result, metrics)
        try:
            self.report_page.setMaximumHeight(16777215)
            self.report_page.setVisible(True)
        except Exception:
            pass
        self.stack.setCurrentIndex(1)
        self._update_ai_ui()
        QTimer.singleShot(0, self._fit_trade_columns)
        if scroll_top:
            self.page_scroll.verticalScrollBar().setValue(0)

    def _update_metrics(self, m: Dict[str, Any], result: Optional[Dict[str, Any]] = None) -> None:
        c = self._c
        up = c.get("up", "#199C61")
        down = c.get("down", "#D94A4F")
        text = c.get("text", "#1D2633")

        total_return = _finite_or_none(m.get("total_return_pct"))
        net_profit = _finite_or_none(m.get("net_profit"))
        max_dd = abs(_num(m.get("max_drawdown_pct"), 0.0))
        sharpe = _finite_or_none(m.get("sharpe"))
        win_rate = _finite_or_none(m.get("win_rate_pct"))
        profit_factor = _finite_or_none(m.get("profit_factor"))
        total_trades = int(_num(m.get("total_trades"), 0))
        initial = _finite_or_none(m.get("initial_balance"))
        final_equity = _finite_or_none(m.get("final_equity"))
        wins = int(_num(m.get("winning_trades"), 0))
        losses = int(_num(m.get("losing_trades"), 0))
        long_trades = int(_num(m.get("long_trades"), 0))
        short_trades = int(_num(m.get("short_trades"), 0))
        fees = _finite_or_none(m.get("total_fees"))
        res = result if isinstance(result, dict) else {"metrics": m}
        ann = _bt_annualized_return(res, m)
        period_days = _bt_period_days(res, m)
        lstats = _bt_long_short_stats(res, m)
        long_profit = _finite_or_none(lstats.get("long_profit"))
        short_profit = _finite_or_none(lstats.get("short_profit"))
        long_trades_n = int(_num(lstats.get("long_trades"), 0))
        short_trades_n = int(_num(lstats.get("short_trades"), 0))
        long_win_rate = _finite_or_none(lstats.get("long_win_rate_pct"))
        short_win_rate = _finite_or_none(lstats.get("short_win_rate_pct"))

        def tone(value: Optional[float]) -> str:
            if value is None or abs(value) < 1e-12:
                return text
            return up if value > 0 else down

        if total_return is None:
            self._metric_cards[0].set_value("—", text, "净盈亏 —")
        else:
            self._metric_cards[0].set_value(
                f"{total_return:+.2f}%",
                tone(total_return),
                ("净盈亏 " + _fmt_money(net_profit, signed=True) + " USDT") if net_profit is not None else "较初始资金",
            )

        # 年化收益（按回测区间几何年化，365 天/年；不足 1 天不年化）
        if ann is None:
            ann_sub = "区间不足 1 天" if (period_days is not None and period_days < 1.0) else "无法年化（区间/资金不足）"
            self._metric_cards[1].set_value("—", text, ann_sub)
        else:
            ann_sub = "按 365 天/年" + ((" · " + _bt_period_text(period_days)) if period_days is not None else "")
            self._metric_cards[1].set_value(f"{ann:+.2f}%", tone(ann), ann_sub)

        # 多仓（long）已实现净盈亏
        if long_trades_n <= 0:
            self._metric_cards[2].set_value("0.00", text, "无多仓交易")
        else:
            lp = long_profit if long_profit is not None else 0.0
            lwr = long_win_rate if long_win_rate is not None else 0.0
            self._metric_cards[2].set_value(_bt_profit_text(lp), tone(lp), "多单 %d 笔 · 胜率 %.2f%%" % (long_trades_n, lwr))

        # 空仓 = 空头持仓（short）已实现净盈亏（不是无持仓）
        if short_trades_n <= 0:
            self._metric_cards[3].set_value("0.00", text, "无空仓交易")
        else:
            sp = short_profit if short_profit is not None else 0.0
            swr = short_win_rate if short_win_rate is not None else 0.0
            self._metric_cards[3].set_value(_bt_profit_text(sp), tone(sp), "空头持仓 %d 笔 · 胜率 %.2f%%" % (short_trades_n, swr))

        self._metric_cards[4].set_value(
            f"-{max_dd:.2f}%" if max_dd > 0 else "0.00%",
            down if max_dd > 0 else text,
            "峰值至谷底 · 含盘中回撤" if max_dd > 0 else "无回撤",
        )

        self._metric_cards[5].set_value(
            f"{sharpe:.2f}" if sharpe is not None else "—",
            text,
            "按周期收益率年化",
        )

        self._metric_cards[6].set_value(
            f"{win_rate:.2f}%" if win_rate is not None else "—",
            up if (win_rate or 0) >= 50 and total_trades > 0 else text,
            f"盈 {wins} · 亏 {losses}",
        )

        if total_trades <= 0:
            pf_text = "—"
            pf_sub = "暂无成交"
        elif profit_factor is None:
            pf_text = "—"
            pf_sub = "总盈利 / 总亏损"
        elif profit_factor >= 999.0:
            pf_text = "∞"
            pf_sub = "无亏损交易"
        else:
            pf_text = f"{profit_factor:.2f}"
            pf_sub = "总盈利 / 总亏损"
        self._metric_cards[7].set_value(pf_text, up if profit_factor is not None and profit_factor >= 1 and total_trades > 0 else text, pf_sub)

        self._metric_cards[8].set_value(
            f"{total_trades}",
            text,
            f"多 {long_trades} · 空 {short_trades}",
        )

        if net_profit is None:
            self._metric_cards[9].set_value("—", text, "已扣手续费")
        else:
            self._metric_cards[9].set_value(
                _fmt_money(net_profit, signed=True),
                tone(net_profit),
                ("已扣手续费 " + _fmt_money(fees)) if fees is not None else "已扣手续费",
            )

        if final_equity is None:
            self._metric_cards[10].set_value("—", text, "USDT")
        else:
            self._metric_cards[10].set_value(
                _fmt_money(final_equity),
                text,
                ("初始 " + _fmt_money(initial) + " USDT") if initial is not None else "USDT",
            )

        if fees is None:
            self._metric_cards[11].set_value("—", text, "交易成本")
        else:
            self._metric_cards[11].set_value(_fmt_money(fees), text, "已扣手续费 · 含在净利中")

    def _render_trades(self, result: Dict[str, Any]) -> None:
        c = self._c
        up = c.get("up", "#199C61")
        down = c.get("down", "#D94A4F")
        muted = c.get("muted", "#7B8797")
        text = c.get("text", "#1D2633")
        accent = c.get("accent", "#1F6FD6")
        raw_trades = result.get("trades")
        trades = [item for item in (raw_trades or []) if isinstance(item, dict)] if isinstance(raw_trades, list) else []
        trades.sort(
            key=lambda t: (
                int(_num(t.get("exit_time"), 0)),
                str(t.get("id") or ""),
            )
        )
        total = len(trades)
        cap = 500
        displayed = trades[-cap:] if total > cap else trades
        long_count = sum(1 for t in trades if t.get("side") == "long")
        short_count = sum(1 for t in trades if t.get("side") == "short")
        note = f"共 {total} 笔 · 多 {long_count} / 空 {short_count} · 按平仓时间排序"
        if total > cap:
            note += f" · 显示最近 {cap} 笔"
        self.trades_note.setText(note)

        ui_font = theme.font(11)
        mono_font = theme.font(11, mono=True)
        bold_mono = theme.font(11, bold=True, mono=True)
        num_align = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        center_align = int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        left_align = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        table = self.trades_table
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        try:
            table.clearContents()
            table.setRowCount(len(displayed))
            for row_idx, trade in enumerate(displayed):
                sequence = total - len(displayed) + row_idx + 1
                side = str(trade.get("side") or "")
                pnl = _finite_or_none(trade.get("pnl"))
                pnl_pct = _finite_or_none(trade.get("pnl_pct"))
                fees = _finite_or_none(trade.get("fees"))
                reason_raw = str(trade.get("exit_reason") or "—")
                cells: List[Tuple[str, int, Optional[str], bool]] = [
                    (f"{sequence}", num_align, muted, False),
                    (_short_symbol(trade.get("symbol")), left_align, text, False),
                    ("多" if side == "long" else ("空" if side == "short" else (side or "—")), center_align, up if side == "long" else (down if side == "short" else text), True),
                    (_fmt_time(trade.get("entry_time"), "%Y-%m-%d %H:%M"), left_align, text, False),
                    (_fmt_price(trade.get("entry_price")), num_align, text, True),
                    (_fmt_time(trade.get("exit_time"), "%Y-%m-%d %H:%M"), left_align, text, False),
                    (_fmt_price(trade.get("exit_price")), num_align, text, True),
                    (f"{_num(trade.get('lots')):.4f}".rstrip("0").rstrip("."), num_align, text, True),
                    (_fmt_money(pnl, signed=True) if pnl is not None else "—", num_align, up if (pnl or 0) > 0 else (down if (pnl or 0) < 0 else text), True),
                    (f"{pnl_pct:+.2f}%" if pnl_pct is not None else "—", num_align, up if (pnl_pct or 0) > 0 else (down if (pnl_pct or 0) < 0 else text), True),
                    (_fmt_money(fees) if fees is not None else "—", num_align, muted, True),
                    (_exit_reason_label(reason_raw), left_align, text, False),
                    (f"{int(_num(trade.get('bars_held'), 0))} bars", num_align, text, True),
                ]
                for col, (value, align, color, use_mono) in enumerate(cells):
                    item = QTableWidgetItem(value)
                    item.setTextAlignment(align)
                    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                    item.setFont(bold_mono if (col == 8 and (pnl or 0) != 0) else (mono_font if use_mono else ui_font))
                    item.setForeground(QColor(color or text))
                    if col == 1:
                        item.setToolTip(str(trade.get("symbol") or ""))
                    elif col == 11:
                        item.setToolTip(reason_raw)
                    elif col == 2:
                        item.setToolTip({"long": "多头", "short": "空头"}.get(side, side))
                    elif col == 7:
                        item.setToolTip(f"数量 qty = {_num(trade.get('qty')):.8g}")
                    elif col == 8:
                        item.setToolTip(
                            "毛盈亏 %s · 手续费 %s" % (_fmt_money(trade.get("gross_pnl"), signed=True), _fmt_money(fees))
                        )
                    table.setItem(row_idx, col, item)
            table.setRowCount(len(displayed))
        finally:
            table.blockSignals(False)
            table.setUpdatesEnabled(True)

        if displayed:
            self.trades_stack.setCurrentIndex(1)
            self.trades_table.scrollToTop()
        else:
            self.trades_empty.setText("暂无交易记录 — 当前回测没有产生任何成交（信号未触发或全部被风控拦截）。")
            self.trades_stack.setCurrentIndex(0)

    def _update_info(self, result: Dict[str, Any], metrics: Dict[str, Any]) -> None:
        c = self._c
        muted = c.get("muted", "#7B8797")
        text = c.get("text", "#1D2633")
        up = c.get("up", "#199C61")
        down = c.get("down", "#D94A4F")
        accent = c.get("accent", "#1F6FD6")
        sep = f"<span style='color:{c.get('border', '#C7D0DB')}'>   |   </span>"
        parts: List[str] = []
        initial = _finite_or_none(metrics.get("initial_balance"))
        final = _finite_or_none(metrics.get("final_equity"))
        fees = _finite_or_none(metrics.get("total_fees"))
        bench = _finite_or_none(metrics.get("benchmark_return_pct"))
        trades = int(_num(metrics.get("total_trades"), 0))
        if initial is not None:
            parts.append(f"<span style='color:{muted}'>初始权益</span> <b style='color:{text}'>{_fmt_money(initial)}</b>")
        if final is not None:
            parts.append(f"<span style='color:{muted}'>最终权益</span> <b style='color:{text}'>{_fmt_money(final)}</b>")
        ann = _bt_annualized_return(result, metrics)
        if ann is not None:
            acolor = up if ann > 0 else (down if ann < 0 else text)
            parts.append(f"<span style='color:{muted}'>年化收益</span> <b style='color:{acolor}'>{ann:+.2f}%</b>")
        lstats = _bt_long_short_stats(result, metrics)
        lp = _finite_or_none(lstats.get("long_profit")) or 0.0
        sp = _finite_or_none(lstats.get("short_profit")) or 0.0
        lp_color = up if lp > 0 else (down if lp < 0 else text)
        sp_color = up if sp > 0 else (down if sp < 0 else text)
        parts.append(f"<span style='color:{muted}'>多仓盈利</span> <b style='color:{lp_color}'>{_bt_profit_text(lp)}</b>")
        parts.append(f"<span style='color:{muted}'>空仓盈利</span> <b style='color:{sp_color}'>{_bt_profit_text(sp)}</b>")
        if bench is not None:
            bcolor = up if bench > 0 else (down if bench < 0 else text)
            parts.append(f"<span style='color:{muted}'>基准收益</span> <b style='color:{bcolor}'>{bench:+.2f}%</b>")
        if fees is not None:
            parts.append(f"<span style='color:{muted}'>手续费</span> <span style='color:{text}'>{_fmt_money(fees)}</span>")
        try:
            excluded_unfinished = int(result.get("excluded_unfinished_bars") or 0)
        except (TypeError, ValueError):
            excluded_unfinished = 0
        if excluded_unfinished > 0:
            parts.append(
                f"<span style='color:{c.get('warning', '#BE7A12')}'>已剔除未完成 K 线 {excluded_unfinished} 根（回测仅用已收盘）</span>"
            )
        sinfo = _bt_result_source_info(result)
        source_raw = str(result.get("source") or "")
        source_display = str(sinfo.get("display_name") or "—")
        if sinfo.get("is_demo"):
            parts.append(f"<span style='color:{c.get('warning', '#BE7A12')}'>数据源 合成演示数据 ({html.escape(source_raw or 'synthetic')})</span>")
        elif sinfo.get("live_sync"):
            parts.append(f"<span style='color:{muted}'>数据源</span> <span style='color:{up}; font-weight:600'>{html.escape(source_display)}</span>")
        else:
            parts.append(f"<span style='color:{muted}'>数据源</span> <span style='color:{text}'>{html.escape(source_display)}</span>")
        parts.append(f"<span style='color:{muted}'>成交 {trades} 笔</span>")
        warnings = result.get("warnings")
        if isinstance(warnings, list) and warnings:
            parts.append(f"<span style='color:{c.get('warning', '#BE7A12')}'>警告 {len(warnings)} 条（悬停查看）</span>")
        self.info_label.setText(sep.join(parts))
        warn_tip = ""
        if isinstance(warnings, list) and warnings:
            lines = []
            for item in warnings[:8]:
                if isinstance(item, dict):
                    lines.append(str(item.get("message") or item.get("msg") or item))
                else:
                    lines.append(str(item))
            warn_tip = "\n".join(lines)
        self.info_label.setToolTip(warn_tip)
        # 图表卡右侧小摘要
        if bench is not None:
            self.curve_dd_label.setText(f"基准 {bench:+.2f}%  ·  初始 {self.equity_widget._fmt_axis(initial or 0)}")
        else:
            self.curve_dd_label.setText("")

    # ------------------------------------------------------------------ 响应式指标网格
    def _relayout_metrics(self, cols: int, force: bool = False) -> None:
        if not force and cols == self._metric_cols:
            return
        self._metric_cols = cols
        grid = self.metrics_grid
        for card in self._metric_cards:
            grid.removeWidget(card)
        for i in range(max(12, cols)):
            grid.setColumnStretch(i, 1 if i < cols else 0)
        for idx, card in enumerate(self._metric_cards):
            grid.addWidget(card, idx // cols, idx % cols)
        self.metrics_host.updateGeometry()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        # 用页面自身宽度（scroll viewport 在首次布局前可能仍是 100×30，不能作为阈值依据）；
        # 外层滚动条只占 ~10px，对 900/560 两档响应式阈值无影响。
        width = max(self.width() - 36, 1)
        if width >= 900:
            cols = 6
        elif width >= 560:
            cols = 4
        else:
            cols = 2
        self._relayout_metrics(cols)
        compact = self.width() < 900
        self.history_label.setVisible(not compact)
        self.ai_state_lbl.setVisible(not compact and bool(self.ai_state_lbl.text()))
        self.history_combo.setFixedWidth(150 if compact else 196)
        self.research_badge.setVisible(self.width() >= 520)
        QTimer.singleShot(0, self._fit_trade_columns)

    def _fit_trade_columns(self) -> None:
        """按当前视口宽度，按权重把额外空间分配给 13 列（列宽自然铺满，无横向滚动条）。"""
        try:
            table = self.trades_table
            available = int(table.viewport().width())
            if available < 120:
                return
            minimums = list(self._TRADE_MIN_WIDTHS)
            total_min = sum(minimums)
            if available <= total_min:
                widths = minimums
            else:
                extra = available - total_min
                total_weight = sum(self._TRADE_WEIGHTS) or 1.0
                widths = [
                    int(round(base + extra * weight / total_weight))
                    for base, weight in zip(minimums, self._TRADE_WEIGHTS)
                ]
                remainder = available - sum(widths)
                widths[11] += remainder
            header = table.horizontalHeader()
            for col, width in enumerate(widths):
                header.resizeSection(col, max(34, int(width)))
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 空态装饰图案
# ---------------------------------------------------------------------------
class _EmptyChartArt(QWidget):
    """空态页顶部的小型图表装饰（QPainter 自绘，保持白底 MT5 风格）。"""

    def __init__(self, palette: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._c = palette
        self.setFixedSize(88, 74)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self._c
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.get("accent_soft", "#E4EFFF")))
        painter.drawEllipse(QRectF(12, 2, 64, 64))
        accent = QColor(c.get("accent", "#1F6FD6"))
        grid_pen = QPen(QColor(c.get("accent", "#1F6FD6")), 1.0)
        grid_pen.setColor(_qcolor(c.get("accent", "#1F6FD6"), 60))
        painter.setPen(grid_pen)
        for x in (27, 44, 61):
            painter.drawLine(QPointF(x, 18), QPointF(x, 52))
        for y in (26, 36, 46):
            painter.drawLine(QPointF(22, y), QPointF(66, y))
        line_pen = QPen(accent, 2.4)
        line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        line_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(line_pen)
        path = QPainterPath()
        path.moveTo(23, 45)
        path.lineTo(33, 38)
        path.lineTo(42, 42)
        path.lineTo(51, 28)
        path.lineTo(65, 22)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(QPen(QColor(c.get("panel", "#FFFFFF")), 1.4))
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(65, 22), 3.2, 3.2)
        painter.end()
