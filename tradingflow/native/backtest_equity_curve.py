"""权益曲线自绘控件（从 backtest_view 拆分；只依赖 helpers 与主题）。"""
from __future__ import annotations

import bisect
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import theme
from .backtest_view_helpers import (
    _finite_or_none,
    _fmt_money,
    _fmt_price,
    _fmt_time,
    _num,
    _qcolor,
)

# ---------------------------------------------------------------------------
# 权益曲线（自绘）
# ---------------------------------------------------------------------------
class EquityCurveWidget(QWidget):
    """MT5 Light 风格权益曲线：白底虚线网格、蓝色权益+渐变面积、基准、回撤与 hover。"""

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._c = theme.palette(self._ui)
        self._result: Optional[Dict[str, Any]] = None
        self._times: List[float] = []
        self._equities: List[float] = []
        self._benchmarks: List[Optional[float]] = []
        self._drawdowns: List[float] = []
        self._peaks: List[float] = []
        self._initial = 0.0
        self._max_dd_metric = 0.0
        self._dd_peak_idx = -1
        self._dd_trough_idx = -1
        self._hover_idx = -1
        self._plot_rect = QRectF()
        self._y_min = 0.0
        self._y_max = 0.0
        self._paint_error = ""
        # v5.2：多/空开平点 + 曲线上方多空持仓线段（仅绘制，不改结果数据）
        self._trade_events: List[Dict[str, Any]] = []
        self._lane_rect = QRectF()
        self._trade_marks: List[Dict[str, Any]] = []
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(208)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName("权益曲线")
        self.setToolTip("蓝线=策略权益；上方色带=多/空持仓区间（绿=多、红=空）；▲/▼=入场、◆=离场；悬停查看事件。")

    # ------------------------------------------------------------------ 数据
    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(820, 240)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(360, 208)

    def clear(self) -> None:
        self.set_result(None)

    def has_data(self) -> bool:
        return bool(self._times)

    def set_result(self, result: Optional[Dict[str, Any]]) -> None:
        """载入完整回测结果（读取 equity_curve / metrics）；None 表示空态。"""
        self._result = result if isinstance(result, dict) else None
        self._times = []
        self._equities = []
        self._benchmarks = []
        self._drawdowns = []
        self._peaks = []
        self._initial = 0.0
        self._max_dd_metric = 0.0
        self._dd_peak_idx = -1
        self._dd_trough_idx = -1
        self._hover_idx = -1
        self._trade_events = []
        self._lane_rect = QRectF()
        self._trade_marks = []
        curve = (self._result or {}).get("equity_curve")
        metrics = (self._result or {}).get("metrics")
        metrics = metrics if isinstance(metrics, dict) else {}
        rows: List[Tuple[float, float, Optional[float], Optional[float]]] = []
        if isinstance(curve, list):
            for item in curve:
                if not isinstance(item, dict):
                    continue
                stamp = _finite_or_none(item.get("time", item.get("t")))
                equity = _finite_or_none(item.get("equity"))
                if stamp is None or equity is None:
                    continue
                bench = _finite_or_none(item.get("benchmark"))
                dd = _finite_or_none(item.get("drawdown_pct"))
                rows.append((stamp, equity, bench, dd))
        rows.sort(key=lambda row: row[0])
        if rows:
            self._times = [row[0] for row in rows]
            self._equities = [row[1] for row in rows]
            self._benchmarks = [row[2] for row in rows]
            initial = _finite_or_none(metrics.get("initial_balance"))
            if initial is None:
                cfg = (self._result or {}).get("config")
                initial = _finite_or_none((cfg or {}).get("initial_balance")) if isinstance(cfg, dict) else None
            self._initial = initial if initial is not None else self._equities[0]
            self._max_dd_metric = abs(_num(metrics.get("max_drawdown_pct"), 0.0))
            # 逐点峰值 / 回撤
            peak = self._equities[0]
            peak_idx = 0
            worst = 0.0
            self._peaks = []
            self._drawdowns = []
            for idx, equity in enumerate(self._equities):
                if equity > peak:
                    peak = equity
                    peak_idx = idx
                self._peaks.append(peak)
                dd_pct = ((peak - equity) / peak * 100.0) if peak > 0 else 0.0
                self._drawdowns.append(max(0.0, dd_pct))
                if dd_pct > worst:
                    worst = dd_pct
                    self._dd_peak_idx = peak_idx
                    self._dd_trough_idx = idx
            if worst <= 0:
                self._dd_peak_idx = -1
                self._dd_trough_idx = -1
            if self._max_dd_metric <= 0:
                self._max_dd_metric = worst
            # v5.2：解析 trades → 多/空入场、离场事件（供曲线标记 + 上方持仓线段）
            raw_trades = (self._result or {}).get("trades")
            if isinstance(raw_trades, list):
                t_lo, t_hi = self._times[0], self._times[-1]
                for item in raw_trades:
                    if not isinstance(item, dict):
                        continue
                    side_raw = str(item.get("side") or item.get("direction") or item.get("position_side") or "").strip().lower()
                    if side_raw in ("long", "buy", "多", "open_long", "close_long"):
                        side = "long"
                    elif side_raw in ("short", "sell", "空", "open_short", "close_short"):
                        side = "short"
                    else:
                        continue
                    entry_time = _finite_or_none(item.get("entry_time", item.get("entry_ts")))
                    exit_time = _finite_or_none(item.get("exit_time", item.get("exit_ts")))
                    if entry_time is None or exit_time is None:
                        continue
                    if exit_time < entry_time:
                        entry_time, exit_time = exit_time, entry_time
                    if exit_time < t_lo or entry_time > t_hi:
                        continue
                    self._trade_events.append({
                        "side": side,
                        "entry_time": float(entry_time),
                        "exit_time": float(exit_time),
                        "entry_price": _finite_or_none(item.get("entry_price")),
                        "exit_price": _finite_or_none(item.get("exit_price")),
                        "pnl": _finite_or_none(item.get("pnl")),
                        "symbol": str(item.get("symbol") or ""),
                    })
                self._trade_events.sort(key=lambda e: (e["entry_time"], e["exit_time"]))
                self._trade_events = self._trade_events[:800]
        self.update()

    # ------------------------------------------------------------------ 几何辅助
    def _x_positions(self, plot: QRectF) -> List[float]:
        count = len(self._times)
        if count <= 0:
            return []
        if count == 1:
            return [plot.left() + plot.width() * 0.5]
        t0 = self._times[0]
        t1 = self._times[-1]
        if t1 > t0:
            span = t1 - t0
            return [plot.left() + (stamp - t0) / span * plot.width() for stamp in self._times]
        step = plot.width() / float(count - 1)
        return [plot.left() + idx * step for idx in range(count)]

    @staticmethod
    def _nice_step(span: float) -> float:
        if span <= 0 or not math.isfinite(span):
            return 1.0
        raw = span / 4.0
        magnitude = 10.0 ** math.floor(math.log10(raw))
        norm = raw / magnitude
        if norm <= 1.0:
            step = 1.0
        elif norm <= 2.0:
            step = 2.0
        elif norm <= 2.5:
            step = 2.5
        elif norm <= 5.0:
            step = 5.0
        else:
            step = 10.0
        return step * magnitude

    @staticmethod
    def _fmt_axis(value: float) -> str:
        absolute = abs(value)
        if absolute >= 1_000_000:
            return f"{value / 1_000_000:.1f}M".replace(".0M", "M")
        if absolute >= 1_000:
            return f"{value / 1_000:.1f}K".replace(".0K", "K")
        if absolute >= 10:
            return f"{value:,.0f}"
        return f"{value:.2f}".rstrip("0").rstrip(".")

    def _time_fmt(self) -> str:
        if len(self._times) < 2:
            return "%m-%d %H:%M"
        span = self._times[-1] - self._times[0]
        if span <= 48 * 3600 * 1000:
            return "%m-%d %H:%M"
        if span <= 45 * 86400 * 1000:
            return "%m-%d %H:%M"
        if span <= 420 * 86400 * 1000:
            return "%m-%d"
        return "%Y-%m"

    # ------------------------------------------------------------------ 事件
    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if not self._times or self._plot_rect.isEmpty():
            self._set_hover(-1)
            return
        point = event.position()
        plot = self._plot_rect
        if not plot.contains(point):
            self._set_hover(-1)
            return
        if self._times[-1] > self._times[0]:
            target = self._times[0] + (point.x() - plot.left()) / max(plot.width(), 1.0) * (
                self._times[-1] - self._times[0]
            )
            idx = bisect.bisect_left(self._times, target)
            candidates = [candidate for candidate in (idx - 1, idx) if 0 <= candidate < len(self._times)]
            if candidates:
                idx = min(candidates, key=lambda i: abs(self._times[i] - target))
            else:
                idx = len(self._times) - 1
        else:
            frac = (point.x() - plot.left()) / max(plot.width(), 1.0)
            idx = int(round(max(0.0, min(1.0, frac)) * (len(self._times) - 1)))
        self._set_hover(idx)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._set_hover(-1)
        super().leaveEvent(event)

    def _set_hover(self, idx: int) -> None:
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        """稳健包装：任何绘制异常都结束 QPainter 并退化为可读提示，避免 active painter 崩溃。"""
        painter = QPainter(self)
        try:
            self._paint_equity(painter, event)
            self._paint_error = ""
        except Exception as exc:
            self._paint_error = "%s: %s" % (type(exc).__name__, exc)
            try:
                c = self._c
                painter.setPen(QColor(c.get("down", "#D94A4F")))
                painter.setFont(theme.font(11, ui=self._ui))
                painter.drawText(
                    self.rect().adjusted(16, 16, -16, -16),
                    int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                    "权益曲线绘制异常：%s" % self._paint_error,
                )
            except Exception:
                pass
        finally:
            try:
                painter.end()
            except Exception:
                pass

    def _paint_equity(self, painter: QPainter, event: Any) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        c = self._c
        painter.fillRect(self.rect(), QColor(c.get("chart_bg", "#FFFFFF")))
        if not self._equities:
            self._plot_rect = QRectF()
            self._paint_empty(painter)
            return

        width = float(self.width())
        height = float(self.height())
        has_trades = bool(self._trade_events)
        lane_h = 25.0 if has_trades else 0.0
        plot_top = 30.0 + (lane_h + 5.0 if has_trades else 0.0)
        plot = QRectF(64.0, plot_top, max(40.0, width - 64.0 - 18.0), max(40.0, height - plot_top - 30.0))
        self._plot_rect = plot
        self._lane_rect = QRectF(plot.left(), 30.0, plot.width(), lane_h) if has_trades else QRectF()
        self._trade_marks = []

        xs = self._x_positions(plot)
        # ---- Y 轴范围
        values: List[float] = list(self._equities)
        values.extend(item for item in self._benchmarks if item is not None)
        if self._initial > 0:
            values.append(self._initial)
        low, high = min(values), max(values)
        if high - low < 1e-9:
            padding = max(abs(high) * 0.01, 1.0)
            low -= padding
            high += padding
        else:
            padding = (high - low) * 0.08
            low -= padding
            high += padding
        step = self._nice_step(high - low)
        y_min = math.floor(low / step) * step
        y_max = math.ceil(high / step) * step
        if y_max <= y_min:
            y_max = y_min + step
        self._y_min = float(y_min)
        self._y_max = float(y_max)
        ticks: List[float] = []
        tick = y_min
        guard = 0
        while tick <= y_max + step * 0.25 and guard < 12:
            ticks.append(tick)
            tick += step
            guard += 1

        def y_of(value: float) -> float:
            return plot.bottom() - (value - y_min) / (y_max - y_min) * plot.height()

        ys = [y_of(value) for value in self._equities]

        # ---- 网格
        grid_pen = QPen(_qcolor(c.get("chart_grid", "#D2D8E0"), 150), 1.0)
        grid_pen.setStyle(Qt.PenStyle.CustomDashLine)
        grid_pen.setDashPattern([3.0, 4.0])
        axis_font = theme.font(10, mono=True, ui=self._ui)
        label_color = QColor(c.get("chart_axis", "#697588"))
        painter.setFont(axis_font)
        fm = QFontMetrics(axis_font)
        for value in ticks:
            y = y_of(value)
            if y < plot.top() - 0.5 or y > plot.bottom() + 0.5:
                continue
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(label_color)
            painter.drawText(
                QRectF(4.0, y - 9.0, plot.left() - 12.0, 18.0),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                self._fmt_axis(value),
            )

        # X 轴刻度（时间）
        n_xticks = 5 if plot.width() >= 560 else 4
        x_fmt = self._time_fmt()
        t0, t1 = self._times[0], self._times[-1]
        for k in range(n_xticks):
            frac = k / float(n_xticks - 1) if n_xticks > 1 else 0.0
            x = plot.left() + frac * plot.width()
            if k not in (0, n_xticks - 1):
                v_pen = QPen(_qcolor(c.get("chart_grid", "#D2D8E0"), 80), 1.0)
                v_pen.setStyle(Qt.PenStyle.CustomDashLine)
                v_pen.setDashPattern([2.0, 5.0])
                painter.setPen(v_pen)
                painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            stamp = t0 + frac * (t1 - t0) if t1 > t0 else None
            text = _fmt_time(stamp, x_fmt) if stamp is not None else ""
            if not text:
                continue
            painter.setPen(label_color)
            text_width = fm.horizontalAdvance(text)
            if k == 0:
                tx = plot.left()
                align = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            elif k == n_xticks - 1:
                tx = plot.right() - text_width
                align = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            else:
                tx = x - text_width / 2.0
                align = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            painter.drawText(QRectF(tx, plot.bottom() + 7.0, text_width + 4.0, 16.0), align, text)

        # 轴线（浅）
        axis_pen = QPen(_qcolor(c.get("chart_axis", "#697588"), 90), 1.0)
        painter.setPen(axis_pen)
        painter.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))
        painter.drawLine(QPointF(plot.left(), plot.top()), QPointF(plot.left(), plot.bottom()))

        # ---- v5.2 多/空持仓线段（原曲线上方独立事件带；不压曲线/不压副图）
        if has_trades:
            self._paint_trade_lane(painter, plot)

        # ---- 初始资金基准线
        if self._initial > 0:
            y_init = y_of(self._initial)
            if plot.top() - 1 <= y_init <= plot.bottom() + 1:
                init_pen = QPen(_qcolor(c.get("chart_grid", "#D2D8E0"), 220), 1.0)
                init_pen.setStyle(Qt.PenStyle.CustomDashLine)
                init_pen.setDashPattern([2.0, 4.0])
                painter.setPen(init_pen)
                painter.drawLine(QPointF(plot.left(), y_init), QPointF(plot.right(), y_init))

        # ---- 基准线（灰虚线）
        has_benchmark = any(item is not None for item in self._benchmarks)
        if has_benchmark:
            bench_pen = QPen(_qcolor(c.get("muted", "#7B8797"), 230), 1.25)
            bench_pen.setStyle(Qt.PenStyle.CustomDashLine)
            bench_pen.setDashPattern([5.0, 4.0])
            bench_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(bench_pen)
            path = QPainterPath()
            started = False
            for i, bench in enumerate(self._benchmarks):
                if bench is None:
                    started = False
                    continue
                point = QPointF(xs[i], y_of(bench))
                if not started:
                    path.moveTo(point)
                    started = True
                else:
                    path.lineTo(point)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        # ---- 权益面积（淡蓝竖向渐变）
        area = QPainterPath()
        area.moveTo(xs[0], plot.bottom())
        for i, y in enumerate(ys):
            area.lineTo(xs[i], y)
        area.lineTo(xs[-1], plot.bottom())
        area.closeSubpath()
        gradient = QLinearGradient(0.0, plot.top(), 0.0, plot.bottom())
        accent = c.get("accent", "#1F6FD6")
        gradient.setColorAt(0.0, _qcolor(accent, 76))
        gradient.setColorAt(0.55, _qcolor(accent, 28))
        gradient.setColorAt(1.0, _qcolor(accent, 4))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawPath(area)

        # ---- 回撤区域（水下部分，淡红填充）
        down = c.get("down", "#D94A4F")
        i = 0
        n = len(self._equities)
        while i < n:
            if self._equities[i] < self._peaks[i] - 1e-9:
                j = i
                while j < n and self._equities[j] < self._peaks[j] - 1e-9:
                    j += 1
                if j > i:
                    region = QPainterPath()
                    region.moveTo(xs[i], y_of(self._equities[i]))
                    for k in range(i + 1, j):
                        region.lineTo(xs[k], y_of(self._equities[k]))
                    for k in range(j - 1, i - 1, -1):
                        region.lineTo(xs[k], y_of(self._peaks[k]))
                    region.closeSubpath()
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(_qcolor(down, 26))
                    painter.drawPath(region)
                i = j
            else:
                i += 1

        # ---- 权益曲线
        line = QPainterPath()
        line.moveTo(xs[0], ys[0])
        for idx in range(1, n):
            line.lineTo(xs[idx], ys[idx])
        line_pen = QPen(QColor(accent), 2.0)
        line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        line_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(line_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line)

        # 末端圆点
        painter.setPen(QPen(QColor(c.get("panel", "#FFFFFF")), 1.6))
        painter.setBrush(QColor(accent))
        painter.drawEllipse(QPointF(xs[-1], ys[-1]), 3.6, 3.6)

        # ---- 最大回撤标注
        if (
            self._dd_trough_idx >= 0
            and self._dd_peak_idx >= 0
            and self._max_dd_metric > 0.0001
        ):
            tx = xs[self._dd_trough_idx]
            ty = ys[self._dd_trough_idx]
            mark_pen = QPen(_qcolor(down, 105), 1.0)
            mark_pen.setStyle(Qt.PenStyle.CustomDashLine)
            mark_pen.setDashPattern([3.0, 4.0])
            painter.setPen(mark_pen)
            painter.drawLine(QPointF(tx, plot.top() + 2.0), QPointF(tx, plot.bottom() - 1.0))
            painter.setPen(QPen(QColor(c.get("panel", "#FFFFFF")), 1.4))
            painter.setBrush(_qcolor(down, 235))
            painter.drawEllipse(QPointF(tx, ty), 3.2, 3.2)

            badge_font = theme.font(10, ui=self._ui)
            painter.setFont(badge_font)
            bfm = QFontMetrics(badge_font)
            badge_text = f"最大回撤 -{self._max_dd_metric:.2f}%"
            bw = bfm.horizontalAdvance(badge_text) + 18.0
            bh = 21.0
            bx = min(max(tx + 8.0, plot.left() + 3.0), plot.right() - bw - 3.0)
            if ty + 12.0 + bh <= plot.bottom() - 3.0:
                by = ty + 12.0
            else:
                by = ty - 12.0 - bh
            by = min(max(by, plot.top() + 3.0), plot.bottom() - bh - 3.0)
            pill = QRectF(bx, by, bw, bh)
            painter.setPen(QPen(_qcolor("#E7B6B8"), 1.0))
            painter.setBrush(_qcolor(c.get("down_soft", "#FDECEC"), 245))
            painter.drawRoundedRect(pill, 3.0, 3.0)
            painter.setPen(QColor(down))
            painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), badge_text)

        # ---- v5.2 多/空入场、离场点（画在权益曲线上；▲多开/▼空开、◆平仓）
        if has_trades:
            self._paint_trade_markers(painter, plot, y_min, y_max)

        # ---- 图例
        self._paint_legend(painter, plot, has_benchmark)

        # ---- 鼠标 hover 十字光标 + 浮层
        if 0 <= self._hover_idx < n:
            self._paint_hover(painter, plot, xs, ys)

    # ------------------------------------------------------------------ v5.2 多/空开平事件绘制
    def _trade_x_for(self, plot: QRectF, stamp: float) -> float:
        t0, t1 = self._times[0], self._times[-1]
        if t1 > t0:
            ratio = (float(stamp) - t0) / (t1 - t0)
        else:
            ratio = 0.5
        ratio = max(0.0, min(1.0, ratio))
        return plot.left() + ratio * plot.width()

    def _trade_equity_y_for(self, plot: QRectF, y_min: float, y_max: float, stamp: float) -> float:
        times, eqs = self._times, self._equities
        if not times:
            return plot.bottom()
        stamp = float(stamp)
        if stamp <= times[0]:
            ev = eqs[0]
        elif stamp >= times[-1]:
            ev = eqs[-1]
        else:
            idx = bisect.bisect_left(times, stamp)
            if idx <= 0:
                ev = eqs[0]
            elif idx >= len(times):
                ev = eqs[-1]
            else:
                t0, t1 = times[idx - 1], times[idx]
                e0, e1 = eqs[idx - 1], eqs[idx]
                if t1 > t0:
                    ratio = max(0.0, min(1.0, (stamp - t0) / (t1 - t0)))
                    ev = e0 + (e1 - e0) * ratio
                else:
                    ev = e1
        span = y_max - y_min
        if span <= 0:
            return plot.bottom()
        return plot.bottom() - (ev - y_min) / span * plot.height()

    def _trade_events_at_idx(self, idx: int) -> List[Tuple[str, Dict[str, Any]]]:
        """悬停 index 对应的开/平事件（时间戳与权益点一致；可能同 bar 多事件）。"""
        out: List[Tuple[str, Dict[str, Any]]] = []
        if not (0 <= idx < len(self._times)):
            return out
        stamp = self._times[idx]
        for ev in self._trade_events:
            if abs(ev["entry_time"] - stamp) < 1e-6:
                out.append(("entry", ev))
            if abs(ev["exit_time"] - stamp) < 1e-6:
                out.append(("exit", ev))
        return out

    def _paint_trade_lane(self, painter: QPainter, plot: QRectF) -> None:
        """权益曲线上方的多/空持仓线段：上排绿=多，下排红=空；端点竖线=开/平。"""
        lane = self._lane_rect
        if lane.isEmpty() or not self._trade_events:
            return
        c = self._c
        long_col = QColor(c.get("up", "#199C61"))
        short_col = QColor(c.get("down", "#D94A4F"))
        painter.save()
        painter.setPen(QPen(_qcolor(c.get("chart_grid", "#D2D8E0"), 150), 1.0))
        painter.setBrush(_qcolor(c.get("panel_alt", "#F4F6F9"), 210))
        painter.drawRoundedRect(QRectF(lane.left() - 2.0, lane.top() - 1.0, lane.width() + 4.0, lane.height() + 2.0), 4.0, 4.0)
        rows = {"long": lane.top() + 7.5, "short": lane.top() + 17.5}
        # 左侧行标：多（绿）/ 空（红）——位于 y 轴标签区上方空白，不占绘图区
        try:
            lf = theme.font(10, bold=True, ui=self._ui)
            painter.setFont(lf)
            for side, label, col in (("long", "多", long_col), ("short", "空", short_col)):
                painter.setPen(col)
                painter.drawText(
                    QRectF(max(2.0, plot.left() - 34.0), rows[side] - 8.0, 26.0, 16.0),
                    int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), label,
                )
        except Exception:
            pass
        t_lo, t_hi = self._times[0], self._times[-1]
        for ev in self._trade_events:
            side = ev["side"]
            col = long_col if side == "long" else short_col
            y = rows.get(side, rows["long"])
            x0 = self._trade_x_for(plot, max(t_lo, ev["entry_time"]))
            x1 = self._trade_x_for(plot, min(t_hi, ev["exit_time"]))
            if x1 - x0 < 2.0:
                x1 = min(plot.right(), x0 + 2.0)
            seg_pen = QPen(QColor(col.red(), col.green(), col.blue(), 225), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(seg_pen)
            painter.drawLine(QPointF(x0, y), QPointF(x1, y))
            cap_pen = QPen(QColor(col.red(), col.green(), col.blue(), 245), 1.4)
            painter.setPen(cap_pen)
            painter.drawLine(QPointF(x0, y - 3.9), QPointF(x0, y + 3.9))
            painter.drawLine(QPointF(x1, y - 3.9), QPointF(x1, y + 3.9))
        painter.restore()

    def _paint_trade_markers(self, painter: QPainter, plot: QRectF, y_min: float, y_max: float) -> None:
        """权益曲线上的多/空开平点：▲ 多开 / ▼ 空开 / ◆ 离场（同色系 + 白描边）。"""
        if not self._trade_events:
            self._trade_marks = []
            return
        c = self._c
        long_col = QColor(c.get("up", "#199C61"))
        short_col = QColor(c.get("down", "#D94A4F"))
        white = QColor(c.get("panel", "#FFFFFF"))
        marks: List[Dict[str, Any]] = []
        for ev in self._trade_events:
            side = ev["side"]
            col = long_col if side == "long" else short_col
            for kind, stamp in (("entry", ev["entry_time"]), ("exit", ev["exit_time"])):
                x = self._trade_x_for(plot, stamp)
                y = self._trade_equity_y_for(plot, y_min, y_max, stamp)
                y = max(plot.top() + 3.0, min(plot.bottom() - 3.0, y))
                path = QPainterPath()
                if kind == "entry":
                    r = 5.8
                    if side == "long":
                        path.moveTo(x, y - r)
                        path.lineTo(x - r * 0.92, y + r * 0.72)
                        path.lineTo(x + r * 0.92, y + r * 0.72)
                    else:
                        path.moveTo(x, y + r)
                        path.lineTo(x - r * 0.92, y - r * 0.72)
                        path.lineTo(x + r * 0.92, y - r * 0.72)
                    path.closeSubpath()
                else:
                    r = 5.2
                    path.moveTo(x, y - r)
                    path.lineTo(x + r, y)
                    path.lineTo(x, y + r)
                    path.lineTo(x - r, y)
                    path.closeSubpath()
                painter.setPen(QPen(white, 1.5))
                painter.setBrush(QColor(col.red(), col.green(), col.blue(), 238))
                painter.drawPath(path)
                if kind == "exit":
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(white.red(), white.green(), white.blue(), 235))
                    painter.drawEllipse(QPointF(x, y), 1.5, 1.5)
                marks.append({
                    "side": side, "kind": kind, "x": float(x), "y": float(y),
                    "shape": "triangle" if kind == "entry" else "diamond",
                })
        self._trade_marks = marks

    def _paint_legend(self, painter: QPainter, plot: QRectF, has_benchmark: bool) -> None:
        c = self._c
        font = theme.font(10, ui=self._ui)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        items: List[Tuple[str, str]] = [("equity", "策略权益")]
        if has_benchmark:
            items.append(("benchmark", "基准"))
        if self._dd_trough_idx >= 0:
            items.append(("drawdown", "回撤"))
        if self._initial > 0:
            items.append(("initial", "初始资金"))
        if self._trade_events:
            small_legend = float(self.width()) < 760.0
            items.append(("trade_long", "多 ▲◆" if small_legend else "多(上) ▲◆"))
            items.append(("trade_short", "空 ▼◆" if small_legend else "空(下) ▼◆"))
        x = plot.left()
        y = 15.0
        for kind, label in items:
            if kind in ("trade_long", "trade_short"):
                need = 21.0 + metrics.horizontalAdvance(label) + 16.0
                if x + need > float(self.width()) - 6.0:
                    break
            if kind == "equity":
                painter.setPen(QPen(QColor(c.get("accent", "#1F6FD6")), 2.0))
                painter.drawLine(QPointF(x, y), QPointF(x + 16.0, y))
                painter.setBrush(QColor(c.get("accent", "#1F6FD6")))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(x + 8.0, y), 2.4, 2.4)
            elif kind == "benchmark":
                pen = QPen(_qcolor(c.get("muted", "#7B8797")), 1.25)
                pen.setStyle(Qt.PenStyle.CustomDashLine)
                pen.setDashPattern([4.0, 3.0])
                painter.setPen(pen)
                painter.drawLine(QPointF(x, y), QPointF(x + 16.0, y))
            elif kind == "drawdown":
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(_qcolor(c.get("down", "#D94A4F"), 45))
                painter.drawRoundedRect(QRectF(x + 1.0, y - 5.0, 14.0, 10.0), 2.0, 2.0)
            elif kind == "initial":
                pen = QPen(_qcolor(c.get("chart_grid", "#D2D8E0"), 240), 1.0)
                pen.setStyle(Qt.PenStyle.CustomDashLine)
                pen.setDashPattern([2.0, 3.0])
                painter.setPen(pen)
                painter.drawLine(QPointF(x, y), QPointF(x + 16.0, y))
            elif kind in ("trade_long", "trade_short"):
                col = QColor(c.get("up", "#199C61")) if kind == "trade_long" else QColor(c.get("down", "#D94A4F"))
                painter.setPen(QPen(col, 2.4))
                painter.drawLine(QPointF(x, y), QPointF(x + 16.0, y))
                tri = QPainterPath()
                cx = x + 8.0
                if kind == "trade_long":
                    tri.moveTo(cx, y - 5.0); tri.lineTo(cx - 4.2, y + 2.5); tri.lineTo(cx + 4.2, y + 2.5)
                else:
                    tri.moveTo(cx, y + 5.0); tri.lineTo(cx - 4.2, y - 2.5); tri.lineTo(cx + 4.2, y - 2.5)
                tri.closeSubpath()
                painter.setPen(QPen(QColor(c.get("panel", "#FFFFFF")), 1.0))
                painter.setBrush(col)
                painter.drawPath(tri)
            painter.setPen(QColor(c.get("text_secondary", "#465365")))
            painter.drawText(
                QRectF(x + 21.0, y - 8.0, metrics.horizontalAdvance(label) + 4.0, 16.0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                label,
            )
            x += 21.0 + metrics.horizontalAdvance(label) + 16.0

    def _paint_hover(self, painter: QPainter, plot: QRectF, xs: Sequence[float], ys: Sequence[float]) -> None:
        c = self._c
        idx = self._hover_idx
        px, py = xs[idx], ys[idx]
        cross = _qcolor(c.get("chart_crosshair", "#7D8899"), 150)
        pen = QPen(cross, 1.0)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([3.0, 3.0])
        painter.setPen(pen)
        painter.drawLine(QPointF(px, plot.top()), QPointF(px, plot.bottom()))
        painter.drawLine(QPointF(plot.left(), py), QPointF(plot.right(), py))

        # 高亮点
        painter.setPen(QPen(QColor(c.get("panel", "#FFFFFF")), 1.6))
        painter.setBrush(QColor(c.get("accent", "#1F6FD6")))
        painter.drawEllipse(QPointF(px, py), 4.2, 4.2)
        bench = self._benchmarks[idx] if idx < len(self._benchmarks) else None
        if bench is not None:
            by = plot.bottom() - (bench - self._y_min) / (self._y_max - self._y_min) * plot.height()
            painter.setPen(QPen(QColor(c.get("panel", "#FFFFFF")), 1.2))
            painter.setBrush(_qcolor(c.get("muted", "#7B8797"), 235))
            painter.drawEllipse(QPointF(px, by), 3.0, 3.0)

        time_text = _fmt_time(self._times[idx], "%Y-%m-%d %H:%M")
        rows: List[Tuple[str, str, str]] = [
            ("权益", _fmt_money(self._equities[idx]), c.get("text", "#1D2633")),
            ("回撤", f"-{self._drawdowns[idx]:.2f}%", c.get("down", "#D94A4F") if self._drawdowns[idx] > 0 else c.get("text_secondary", "#465365")),
        ]
        if bench is not None:
            rows.append(("基准", _fmt_money(bench), c.get("muted", "#7B8797")))
        # v5.2：悬停到开/平 bar 时，在浮层显示对应多空事件（入场价 / 离场盈亏）
        for kind, ev in self._trade_events_at_idx(idx):
            side_cn = "多" if ev["side"] == "long" else "空"
            col = c.get("up", "#199C61") if ev["side"] == "long" else c.get("down", "#D94A4F")
            if kind == "entry":
                p_txt = _fmt_price(ev["entry_price"]) if ev.get("entry_price") is not None else "—"
                rows.append(("事件", "%s开 @ %s" % (side_cn, p_txt), col))
            else:
                pnl = ev.get("pnl")
                pnl_txt = ("%+.2f USDT" % pnl) if pnl is not None else ""
                rows.append(("事件", ("%s平 %s" % (side_cn, pnl_txt)).strip(), col))
        ui_font = theme.font(10, ui=self._ui)
        bold_font = theme.font(10, bold=True, ui=self._ui)
        mono_font = theme.font(10, mono=True, ui=self._ui)
        fm_ui = QFontMetrics(ui_font)
        fm_mono = QFontMetrics(mono_font)
        fm_bold = QFontMetrics(bold_font)
        pad = 9.0
        line_h = 17.0
        row_gap = 2.0
        box_w = max(
            fm_bold.horizontalAdvance(time_text) + 2 * pad,
            max(fm_ui.horizontalAdvance(label) + 18.0 + fm_mono.horizontalAdvance(value) + 2 * pad for label, value, _ in rows),
        )
        box_h = pad + 16.0 + 5.0 + len(rows) * (line_h + row_gap) + pad - row_gap
        bx = px + 14.0
        if bx + box_w > plot.right() - 3.0:
            bx = px - 14.0 - box_w
        bx = min(max(bx, plot.left() + 3.0), max(plot.left() + 3.0, plot.right() - box_w - 3.0))
        by = py - box_h - 12.0
        if by < plot.top() + 3.0:
            by = py + 14.0
        by = min(max(by, plot.top() + 3.0), max(plot.top() + 3.0, plot.bottom() - box_h - 3.0))

        box = QRectF(bx, by, box_w, box_h)
        painter.setPen(QPen(_qcolor(c.get("border", "#C7D0DB")), 1.0))
        painter.setBrush(_qcolor(c.get("panel", "#FFFFFF"), 248))
        painter.drawRoundedRect(box, 4.0, 4.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_qcolor(c.get("accent", "#1F6FD6"), 255))
        painter.drawRoundedRect(QRectF(bx, by, 3.0, box_h), 1.5, 1.5)

        cy = by + pad
        painter.setFont(bold_font)
        painter.setPen(QColor(c.get("text", "#1D2633")))
        painter.drawText(QRectF(bx + pad + 4.0, cy, box_w - 2 * pad, 16.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), time_text)
        cy += 16.0 + 5.0
        for label, value, color in rows:
            painter.setFont(ui_font)
            painter.setPen(QColor(c.get("muted", "#7B8797")))
            painter.drawText(QRectF(bx + pad + 4.0, cy, box_w - 2 * pad, line_h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)
            painter.setFont(mono_font)
            painter.setPen(QColor(color))
            painter.drawText(QRectF(bx + pad + 4.0, cy, box_w - 2 * pad - 4.0, line_h), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), value)
            cy += line_h + row_gap

    def _paint_empty(self, painter: QPainter) -> None:
        c = self._c
        width = float(self.width())
        height = float(self.height())
        cx = width / 2.0
        cy = height / 2.0 - 14.0
        # 小图标：淡蓝圆 + 上升折线
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.get("accent_soft", "#E4EFFF")))
        painter.drawEllipse(QPointF(cx, cy - 6.0), 27.0, 27.0)
        pen = QPen(QColor(c.get("accent", "#1F6FD6")), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        path = QPainterPath()
        path.moveTo(cx - 14.0, cy + 4.0)
        path.lineTo(cx - 6.0, cy - 3.0)
        path.lineTo(cx, cy + 1.0)
        path.lineTo(cx + 5.0, cy - 10.0)
        path.lineTo(cx + 14.0, cy - 13.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(QColor(c.get("text_secondary", "#465365")))
        painter.setFont(theme.font(13, bold=True, ui=self._ui))
        painter.drawText(QRectF(0.0, cy + 28.0, width, 22.0), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop), "暂无权益曲线")
        painter.setPen(QColor(c.get("muted", "#7B8797")))
        painter.setFont(theme.font(10, ui=self._ui))
        painter.drawText(
            QRectF(0.0, cy + 52.0, width, 20.0),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
            "运行回测后，这里将展示账户权益、基准与回撤走势",
        )
