"""风控设置图形化控件（v5.2）：带分区/阈值标记的滑块，支持鼠标滚轮、拖动与键盘调整。

- 用于「设置 → 风险提示」页的各数值风控参数；每秒下单上限额外绘制 OKX 单标的下单极限
  与推荐安全阈值（24/30 次/秒），并显示于滑块上。
- 滚轮：向上 +step，向下 -step（锁定/禁用时忽略）；拖动/键盘同样生效。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

__all__ = ["RiskSlider"]


def _mix(a: str, b: str, t: float) -> QColor:
    """颜色插值（十六进制字符串或 QColor）。"""
    ca, cb = QColor(a), QColor(b)
    t = max(0.0, min(1.0, float(t)))
    return QColor(
        int(ca.red() + (cb.red() - ca.red()) * t),
        int(ca.green() + (cb.green() - ca.green()) * t),
        int(ca.blue() + (cb.blue() - ca.blue()) * t),
        int(ca.alpha() + (cb.alpha() - ca.alpha()) * t),
    )


class RiskSlider(QWidget):
    """风控数值滑块：分区色带 + OKX/推荐阈值标记 + 滚轮/拖动/键盘。"""

    valueChanged = Signal(float)

    def __init__(
        self,
        minimum: float = 0.0,
        maximum: float = 100.0,
        value: float = 0.0,
        step: float = 1.0,
        *,
        decimals: int = 0,
        zones: Optional[List[Dict[str, Any]]] = None,
        markers: Optional[List[Dict[str, Any]]] = None,
        palette: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._min = float(minimum)
        self._max = float(maximum) if float(maximum) > float(minimum) else float(minimum) + 1.0
        self._step = max(abs(float(step)), 1e-9)
        self._decimals = int(decimals)
        self._value = self._clamp(float(value))
        self._zones = list(zones or [])
        self._markers = list(markers or [])
        self._p = dict(palette or {})
        self._dragging = False
        self.setObjectName("riskSlider")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(44)
        self.setMaximumHeight(48)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("风控滑块")
        try:
            self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        except Exception:
            pass

    # ------------------------------------------------------------------ 数值
    def minimum(self) -> float:
        return self._min

    def maximum(self) -> float:
        return self._max

    def step(self) -> float:
        return self._step

    def value(self) -> float:
        return self._value

    def _clamp(self, v: float) -> float:
        return max(self._min, min(self._max, float(v)))

    def _quantize(self, v: float) -> float:
        v = self._clamp(v)
        n = round((v - self._min) / self._step)
        q = self._min + n * self._step
        q = max(self._min, min(self._max, q))
        return round(q, self._decimals + 2)

    def setValue(self, v: Any, *, emit: bool = False, quantize: bool = False) -> None:
        try:
            fv = float(v)
        except (TypeError, ValueError):
            return
        nv = self._quantize(fv) if quantize else self._clamp(fv)
        if abs(nv - self._value) < 1e-12:
            return
        self._value = nv
        self.update()
        if emit:
            try:
                self.valueChanged.emit(float(self._value))
            except Exception:
                pass

    # ------------------------------------------------------------------ 坐标
    def _track_rect(self) -> QRectF:
        if self._markers:
            top, bottom = 19.0, 30.0
        else:
            top, bottom = 14.0, 26.0
        return QRectF(8.0, top, max(10.0, self.width() - 16.0), bottom - top)

    def _x_for(self, value: float) -> float:
        tr = self._track_rect()
        ratio = (self._clamp(value) - self._min) / (self._max - self._min)
        return tr.left() + tr.width() * ratio

    def _value_at(self, x: float) -> float:
        tr = self._track_rect()
        ratio = (float(x) - tr.left()) / max(1.0, tr.width())
        ratio = max(0.0, min(1.0, ratio))
        return self._quantize(self._min + ratio * (self._max - self._min))

    # ------------------------------------------------------------------ 绘制
    def _colors(self) -> Dict[str, QColor]:
        p = self._p
        accent = QColor(str(p.get("accent", "#1F6FD6")))
        safe = QColor(str(p.get("up", "#199C61")))
        warn = QColor(str(p.get("warning", "#BE7A12")))
        danger = QColor(str(p.get("down", "#D94A4F")))
        track = QColor(str(p.get("border_light", "#DCE2E9")))
        text = QColor(str(p.get("text", "#1D2633")))
        muted = QColor(str(p.get("muted", "#7B8797")))
        panel = QColor(str(p.get("panel", "#FFFFFF")))
        return {"accent": accent, "safe": safe, "warn": warn, "danger": danger,
                "track": track, "text": text, "muted": muted, "panel": panel}

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        try:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            c = self._colors()
            enabled = self.isEnabled()
            tr = self._track_rect()
            r = tr.height() / 2.0
            # 底轨
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c["track"])
            p.drawRoundedRect(tr, r, r)

            # 分区色带（safe/warn/danger）
            clip = QPainterPath()
            clip.addRoundedRect(tr, r, r)
            p.save()
            p.setClipPath(clip)
            if self._zones:
                for z in self._zones:
                    try:
                        lo = max(self._min, float(z.get("from", self._min)))
                        hi = min(self._max, float(z.get("to", self._max)))
                    except (TypeError, ValueError):
                        continue
                    if hi <= lo:
                        continue
                    role = str(z.get("role") or "safe")
                    col = c.get(role, c["accent"])
                    if not enabled:
                        col = _mix(col, c["muted"], 0.55)
                    p.setBrush(QColor(col.red(), col.green(), col.blue(), 65 if enabled else 38))
                    p.drawRect(QRectF(self._x_for(lo), tr.top(), self._x_for(hi) - self._x_for(lo), tr.height()))
            else:
                col = c["accent"] if enabled else c["muted"]
                p.setBrush(QColor(col.red(), col.green(), col.blue(), 55))
                p.drawRect(QRectF(tr.left(), tr.top(), self._x_for(self._value) - tr.left(), tr.height()))
            # 已选进度（细条，不遮分区色）
            p.setBrush(QColor((c["accent"] if enabled else c["muted"]).red(),
                              (c["accent"] if enabled else c["muted"]).green(),
                              (c["accent"] if enabled else c["muted"]).blue(), 130))
            p.drawRect(QRectF(tr.left(), tr.top(), max(0.0, self._x_for(self._value) - tr.left()), tr.height()))
            p.restore()

            # 阈值标记线/标签
            for mk in self._markers:
                try:
                    mv = float(mk.get("value"))
                except (TypeError, ValueError):
                    continue
                if mv < self._min or mv > self._max:
                    continue
                mx = self._x_for(mv)
                role = str(mk.get("role") or "warn")
                mc = c.get(role, c["warn"])
                if not enabled:
                    mc = _mix(mc, c["muted"], 0.5)
                pen = QPen(mc, 1.6, Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.drawLine(QPointF(mx, tr.bottom() + 2.0), QPointF(mx, tr.bottom() + 7.0))
                lbl = str(mk.get("label") or "")
                if lbl:
                    f = QFont(self.font())
                    f.setPointSizeF(7.6)
                    f.setBold(True)
                    p.setFont(f)
                    p.setPen(QPen(mc))
                    fm = p.fontMetrics()
                    tw = fm.horizontalAdvance(lbl)
                    tx = mx - tw / 2.0
                    tx = max(2.0, min(self.width() - tw - 7.0, tx))
                    p.drawText(QPointF(tx, 12.5), lbl)

            # 刻度点（不超过 16 个）
            n_ticks = int(round((self._max - self._min) / self._step)) + 1
            stride = max(1, int(n_ticks // 15))
            p.setPen(QPen(_mix(c["muted"], c["panel"], 0.3), 1.0))
            for i in range(0, n_ticks, stride):
                tv = self._min + i * self._step
                if i == 0 or i >= n_ticks - 1:
                    continue
                tx = self._x_for(tv)
                p.drawLine(QPointF(tx, tr.bottom() + 2.0), QPointF(tx, tr.bottom() + 4.0))

            # 当前滑块圆钮
            knob_x = self._x_for(self._value)
            knob_y = tr.center().y()
            kr = 8.0 if enabled else 7.0
            p.setPen(QPen(c["accent"] if enabled else c["muted"], 2.0))
            p.setBrush(c["panel"])
            p.drawEllipse(QPointF(knob_x, knob_y), kr, kr)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c["accent"] if enabled else c["muted"])
            p.drawEllipse(QPointF(knob_x, knob_y), 3.0, 3.0)

            # 焦点框
            if self.hasFocus() and enabled:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(c["accent"].red(), c["accent"].green(), c["accent"].blue(), 110), 1.0))
                p.drawRoundedRect(QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 5.0, 5.0)
            p.end()
        except Exception:
            pass

    # ------------------------------------------------------------------ 交互
    def _set_from_x(self, x: float) -> None:
        if not self.isEnabled():
            return
        nv = self._value_at(x)
        if abs(nv - self._value) > 1e-12:
            self._value = nv
            self.update()
            self.valueChanged.emit(float(self._value))

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if not self.isEnabled():
            return super().mousePressEvent(event)
        try:
            if event.button() == Qt.MouseButton.LeftButton:
                self._dragging = True
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                self._set_from_x(event.position().x())
                event.accept()
                return
        except Exception:
            pass
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        if self._dragging and self.isEnabled():
            try:
                self._set_from_x(event.position().x())
                event.accept()
                return
            except Exception:
                pass
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            try:
                event.accept()
            except Exception:
                pass
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: Any) -> None:  # noqa: N802
        """滚轮调节：每格 ±step；锁定（disabled）时不吃滚轮，让页面正常滚动。"""
        try:
            if not self.isEnabled():
                event.ignore()
                return
            dy = event.angleDelta().y()
            if dy == 0:
                dx = event.angleDelta().x()
                dy = dx
            if dy == 0:
                event.ignore()
                return
            delta = self._step if dy > 0 else -self._step
            nv = self._quantize(self._value + delta)
            event.accept()
            if abs(nv - self._value) > 1e-12:
                self._value = nv
                self.update()
                self.valueChanged.emit(float(self._value))
            return
        except Exception:
            try:
                event.ignore()
            except Exception:
                pass

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        if not self.isEnabled():
            return super().keyPressEvent(event)
        key = event.key()
        delta = 0.0
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            delta = -self._step
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            delta = self._step
        elif key == Qt.Key.Key_PageDown:
            delta = -self._step * 5
        elif key == Qt.Key.Key_PageUp:
            delta = self._step * 5
        elif key == Qt.Key.Key_Home:
            delta = self._min - self._value
        elif key == Qt.Key.Key_End:
            delta = self._max - self._value
        if delta != 0.0:
            nv = self._quantize(self._value + delta)
            if abs(nv - self._value) > 1e-12:
                self._value = nv
                self.update()
                self.valueChanged.emit(float(self._value))
            try:
                event.accept()
            except Exception:
                pass
            return
        super().keyPressEvent(event)

    def sizeHint(self) -> Any:  # noqa: N802
        from PySide6.QtCore import QSize
        return QSize(260, 46)
