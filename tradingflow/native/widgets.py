"""原生终端可复用的小控件、格式化工具与主题辅助。

本模块不依赖业务控制器，只依赖 ``theme``（MT5 Light 调色板）与 Qt。
所有自绘控件均在 ``paintEvent`` 内从 ``theme.palette(ui)`` 取色，
避免在业务界面中散落硬编码颜色。
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme


# ---------------------------------------------------------------------------
# 主题 / 小工具
# ---------------------------------------------------------------------------
def palette(ui: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _theme.palette(ui)


def repolish(widget: QWidget) -> None:
    """动态修改对象属性（role/variant）后刷新 QSS。"""
    try:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()
    except Exception:
        pass


def qcolor(value: Any, alpha: Optional[int] = None) -> QColor:
    c = QColor(str(value))
    if alpha is not None:
        c.setAlpha(max(0, min(255, int(alpha))))
    return c


def make_button(
    text: str = "",
    *,
    variant: Optional[str] = None,
    object_name: Optional[str] = None,
    tooltip: Optional[str] = None,
    parent: Optional[QWidget] = None,
    checkable: bool = False,
    min_height: Optional[int] = None,
) -> QPushButton:
    b = QPushButton(text, parent)
    if variant:
        b.setProperty("variant", variant)
    if object_name:
        b.setObjectName(object_name)
    if tooltip:
        b.setToolTip(tooltip)
    if checkable:
        b.setCheckable(True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if min_height is not None:
        b.setMinimumHeight(int(min_height))
    return b


def make_label(
    text: str = "",
    role: Optional[str] = None,
    *,
    size: Optional[int] = None,
    bold: bool = False,
    mono: bool = False,
    wrap: bool = False,
    selectable: bool = False,
    ui: Optional[Dict[str, Any]] = None,
    parent: Optional[QWidget] = None,
    align: Optional[Qt.AlignmentFlag] = None,
) -> QLabel:
    lb = QLabel(text, parent)
    if role:
        lb.setProperty("role", role)
    if size is not None or bold or mono:
        lb.setFont(_theme.font(size or (11 if mono else 12), bold, mono, ui))
    if wrap:
        lb.setWordWrap(True)
    if selectable:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if align is not None:
        lb.setAlignment(align)
    lb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    return lb


def set_role(label: QLabel, role: Optional[str]) -> None:
    old = label.property("role")
    if old == role:
        return
    label.setProperty("role", role or "")
    repolish(label)


def set_badge(label: QLabel, text: str, kind: str = "badge") -> None:
    label.setText(text)
    set_role(label, kind or "badge")


def make_badge(
    text: str = "",
    kind: str = "badge",
    *,
    ui: Optional[Dict[str, Any]] = None,
    parent: Optional[QWidget] = None,
    mono: bool = False,
) -> QLabel:
    lb = QLabel(text, parent)
    lb.setProperty("role", kind or "badge")
    if mono:
        lb.setFont(_theme.font(10, True, True, ui))
    lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lb.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return lb


def hline(parent: Optional[QWidget] = None) -> QFrame:
    f = QFrame(parent)
    f.setProperty("role", "separator")
    f.setFixedHeight(1)
    f.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return f


def vline(parent: Optional[QWidget] = None) -> QFrame:
    f = QFrame(parent)
    f.setProperty("role", "vsep")
    f.setFixedWidth(1)
    f.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    return f


def clear_layout(layout: Any) -> None:
    """递归移除布局内控件（用于动态列表重建）。"""
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            try:
                w.setParent(None)
                w.deleteLater()
            except Exception:
                pass
            continue
        child = item.layout()
        if child is not None:
            clear_layout(child)


# ---------------------------------------------------------------------------
# 格式化
# ---------------------------------------------------------------------------
def to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        if value is None or isinstance(value, bool):
            return default
        out = float(value)
        if not math.isfinite(out):
            return default
        return out
    except (TypeError, ValueError):
        return default


def fmt_num(value: Any, decimals: int = 2, *, sign: bool = False, default: str = "—") -> str:
    v = to_float(value)
    if v is None:
        return default
    dec = max(0, int(decimals))
    spec = ("+" if sign else "") + ",." + str(dec) + "f"
    return format(v, spec)


def fmt_price(value: Any, precision: int = 2, *, default: str = "—") -> str:
    v = to_float(value)
    if v is None:
        return default
    dec = max(0, min(8, int(precision)))
    return format(v, ",." + str(dec) + "f")


def fmt_signed(value: Any, decimals: int = 2, *, default: str = "—") -> str:
    return fmt_num(value, decimals, sign=True, default=default)


def fmt_pct(value: Any, decimals: int = 2, *, sign: bool = True, default: str = "—") -> str:
    v = to_float(value)
    if v is None:
        return default
    dec = max(0, int(decimals))
    tmpl = ("%+." if sign else "%.") + str(dec) + "f%%"
    return tmpl % v


def fmt_lots(value: Any) -> str:
    v = to_float(value)
    if v is None:
        return "—"
    dec = 2
    if abs(v - round(v)) > 1e-9:
        dec = 3
    return ("%." + str(dec) + "f") % v


def fmt_time(ms: Any, *, seconds: bool = True) -> str:
    v = to_float(ms)
    if v is None or v <= 0:
        return "—"
    try:
        dt = datetime.fromtimestamp(v / 1000.0 if v > 1e11 else v)
        return dt.strftime("%H:%M:%S" if seconds else "%H:%M")
    except (ValueError, OSError, OverflowError):
        return "—"


def fmt_datetime(ms: Any) -> str:
    v = to_float(ms)
    if v is None or v <= 0:
        return "—"
    try:
        dt = datetime.fromtimestamp(v / 1000.0 if v > 1e11 else v)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OSError, OverflowError):
        return "—"


def fmt_log_time(row: Dict[str, Any]) -> str:
    ms = row.get("ts_ms")
    if ms:
        return fmt_datetime(ms)[11:]
    ts = str(row.get("ts") or "")
    if len(ts) >= 19:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            return dt.astimezone().strftime("%H:%M:%S")
        except Exception:
            return ts[11:19]
    return "—"


def display_symbol(symbol: Any, meta: Optional[Dict[str, Any]] = None) -> str:
    s = str(symbol or "")
    if isinstance(meta, dict) and meta.get("display"):
        return str(meta["display"])
    if s.endswith("-USDT-SWAP"):
        return s[: -len("-USDT-SWAP")] + "/USDT"
    if s.endswith("-USDT"):
        return s[: -len("-USDT")] + "/USDT"
    return s.replace("-", "/") if s else "—"


def symbol_name(meta: Optional[Dict[str, Any]], symbol: str = "") -> str:
    if isinstance(meta, dict) and meta.get("name"):
        return str(meta["name"])
    if symbol:
        return symbol
    return ""


def shorten(text: Any, limit: int = 80) -> str:
    s = str(text or "").replace("\n", " ").strip()
    if len(s) <= limit:
        return s
    return s[: max(0, limit - 1)] + "…"


# 动作 / 信号 / 日志 的展示映射
ACTION_LABELS: Dict[str, str] = {
    "open_long": "买入开多",
    "open_short": "卖出开空",
    "close_long": "平多",
    "close_short": "平空",
    "BUY": "买入开多",
    "SELL": "卖出开空",
    "EXIT_LONG": "平多",
    "EXIT_SHORT": "平空",
    "HOLD": "观望",
}

SIGNAL_LABELS: Dict[str, str] = {
    "BUY": "买入开多",
    "SELL": "卖出开空",
    "EXIT_LONG": "平多",
    "EXIT_SHORT": "平空",
    "HOLD": "观望",
}


def action_label(action: Any) -> str:
    a = str(action or "").strip()
    return ACTION_LABELS.get(a, a or "—")


def signal_tone(action: Any) -> str:
    a = str(action or "").upper()
    if a in ("BUY", "LONG_ENTRY", "open_long"):
        return "up"
    if a in ("SELL", "SHORT_ENTRY", "open_short"):
        return "down"
    if a in ("EXIT_LONG", "EXIT_SHORT"):
        return "warn"
    return "muted"


CATEGORY_META: Dict[str, Tuple[str, str]] = {
    "signals": ("信号", "badge-blue"),
    "orders": ("订单", "badge-green"),
    "risk": ("风控", "badge-warn"),
    "factors": ("因子", "badge-blue"),
    "system": ("系统", "badge"),
    "backtest": ("回测", "badge-blue"),
    "market": ("行情", "badge"),
    "errors": ("错误", "badge-red"),
}

LEVEL_LABELS: Dict[str, str] = {
    "INFO": "INFO",
    "DEBUG": "DEBUG",
    "WARNING": "WARN",
    "WARN": "WARN",
    "ERROR": "ERROR",
    "CRITICAL": "ERROR",
}


def category_label(cat: Any) -> str:
    return CATEGORY_META.get(str(cat or "").lower(), (str(cat or "—"), "badge"))[0]


def category_role(cat: Any) -> str:
    return CATEGORY_META.get(str(cat or "").lower(), (str(cat or "—"), "badge"))[1]


INST_TYPE_LABELS: Dict[str, str] = {"SWAP": "永续", "SPOT": "现货", "FUTURES": "交割"}


def inst_type_code(meta: Optional[Dict[str, Any]]) -> str:
    """合约/现货类型：SWAP 永续 / SPOT 现货 / FUTURES 交割（旧 symbols.json 无字段时按代码推断）。"""
    m = meta if isinstance(meta, dict) else {}
    code = str(m.get("inst_type") or "").strip().upper()
    if code in INST_TYPE_LABELS:
        return code
    sym = str(m.get("symbol") or "")
    if sym.endswith("-SWAP"):
        return "SWAP"
    if "XPERP" in sym or "_UM_" in sym:
        return "FUTURES"
    return "SWAP" if sym else "SWAP"


def inst_type_label(meta: Optional[Dict[str, Any]]) -> str:
    m = meta if isinstance(meta, dict) else {}
    label = str(m.get("type_label") or "").strip()
    if label:
        return label
    return INST_TYPE_LABELS.get(inst_type_code(m), "永续")


def inst_type_role(meta: Optional[Dict[str, Any]]) -> str:
    """类型徽标配色：永续=蓝、现货=绿、交割=橙。"""
    return {"SWAP": "badge-blue", "SPOT": "badge-green", "FUTURES": "badge-warn"}.get(inst_type_code(meta), "badge")


def is_tradable_meta(meta: Optional[Dict[str, Any]]) -> bool:
    """是否允许下单：仅 USDT 线性永续可交易；旧 6 标的（无 tradable 字段）按 USDT 永续兼容。"""
    m = meta if isinstance(meta, dict) else {}
    if "tradable" in m:
        return bool(m.get("tradable"))
    sym = str(m.get("symbol") or "")
    if not sym:
        return False
    code = inst_type_code(m)
    return code == "SWAP" and sym.endswith("-USDT-SWAP")


def market_status(meta: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """返回 (交易状态文案, 徽标 role)。"""
    m = meta if isinstance(meta, dict) else {}
    if is_tradable_meta(m):
        return "可交易", "badge-green"
    if inst_type_code(m) == "SWAP":
        return "反向·仅行情", "badge-warn"
    return "仅行情", "badge"


def market_status_note(meta: Optional[Dict[str, Any]]) -> str:
    m = meta if isinstance(meta, dict) else {}
    if is_tradable_meta(m):
        return "USDT 线性永续 · 可交易"
    if inst_type_code(m) == "SWAP":
        return "仅行情 · 反向/非 USDT 永续"
    return "仅行情 · %s" % inst_type_label(m)


def env_state(
    snapshot: Optional[Dict[str, Any]] = None,
    bootstrap: Optional[Dict[str, Any]] = None,
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    """统一推导当前环境：模式 / 适配器 / 真实资金 / 文案 / 色点。

    主窗、工具栏、下单票、确认框都使用同一份推导，避免标签不一致。
    """
    snap = snapshot if isinstance(snapshot, dict) else {}
    boot = bootstrap if isinstance(bootstrap, dict) else {}
    mode_v = str(mode or snap.get("mode") or boot.get("mode") or "live")
    adapter = snap.get("adapter") if isinstance(snap.get("adapter"), dict) else {}
    live = boot.get("live") if isinstance(boot.get("live"), dict) else {}
    adapter_id = str(adapter.get("adapter_id") or live.get("adapter") or "paper").lower()
    is_real = bool(adapter.get("is_real_money", live.get("is_real_money", False)))
    is_sim = bool(adapter.get("is_simulated", live.get("is_simulated", True)))
    error = adapter.get("error") or snap.get("last_error")
    out: Dict[str, Any] = {
        "mode": mode_v,
        "adapter_id": adapter_id,
        "adapter_name": str(adapter.get("display_name") or ("PAPER 模拟交易所" if adapter_id == "paper" else adapter_id.upper())),
        "is_real_money": is_real,
        "is_simulated": is_sim,
        "connected": bool(adapter.get("connected", False)),
        "error": error,
    }
    if mode_v == "backtest":
        bt_src = boot.get("backtest_source") if isinstance(boot.get("backtest_source"), dict) else {}
        bt_live = bool(bt_src.get("live_sync") or bt_src.get("source") == "okx")
        if bt_live:
            out.update(
                {
                    "label": "回测模式 · OKX 实盘同步",
                    "short": "回测 · OKX",
                    "chart_source": "OKX 实盘同步",
                    "badge": "badge",
                    "dot": "#7B8797",
                    "tone": "muted",
                    "datalabel": "OKX 同步回测数据",
                    "is_real_money": False,
                    "backtest_live_sync": True,
                    "backtest_source": "okx",
                }
            )
            return out
        out.update(
            {
                "label": "回测模式 · 合成研究",
                "short": "回测 · 合成",
                "chart_source": "回测 · 合成",
                "badge": "badge",
                "dot": "#7B8797",
                "tone": "muted",
                "datalabel": "回测合成数据",
                "is_real_money": False,
                "backtest_live_sync": False,
                "backtest_source": "synthetic",
            }
        )
        return out
    if adapter_id == "okx":
        env_short = "实盘" if is_real else "模拟盘"
        out.update(
            {
                "label": "OKX · %s" % env_short,
                "short": "OKX %s" % env_short,
                "chart_source": "OKX · %s" % env_short,
                "badge": "badge-red" if is_real else "badge-blue",
                "dot": ("#D94A4F" if is_real else "#1F6FD6") if not error else "#BE7A12",
                "tone": "down" if is_real else "accent",
                "datalabel": "OKX 实时行情",
            }
        )
    else:
        out.update(
            {
                "label": "PAPER · 模拟盘",
                "short": "PAPER 模拟",
                "chart_source": "PAPER 模拟",
                "badge": "badge-blue",
                "dot": "#1F6FD6" if not error else "#BE7A12",
                "tone": "accent",
                "datalabel": "Paper 模拟撮合",
            }
        )
    return out


def env_from_bootstrap(bootstrap: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """在尚未拿到 snapshot 时，用 bootstrap.live 推导环境标签。"""
    boot = bootstrap if isinstance(bootstrap, dict) else {}
    live = boot.get("live") if isinstance(boot.get("live"), dict) else {}
    pseudo = {
        "mode": boot.get("mode") or "live",
        "adapter": {
            "adapter_id": live.get("adapter") or "paper",
            "environment": live.get("environment"),
            "is_real_money": live.get("is_real_money", False),
            "is_simulated": live.get("is_simulated", True),
            "connected": False,
        },
    }
    return env_state(pseudo, boot)


# ---------------------------------------------------------------------------
# 自绘控件
# ---------------------------------------------------------------------------
class Sparkline(QWidget):
    """自选行内的迷你走势：58×24，涨用 up 色、跌用 down 色，含淡色面积。"""

    def __init__(self, width: int = 58, height: int = 24, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._closes: List[float] = []
        self._tone = "muted"
        self.setFixedSize(width, height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self.update()

    def set_data(self, closes: Optional[Sequence[Any]], *, up: Optional[bool] = None, change_pct: Optional[float] = None) -> None:
        vals: List[float] = []
        for v in closes or []:
            f = to_float(v)
            if f is not None:
                vals.append(f)
        self._closes = vals
        if up is None:
            if change_pct is not None:
                up = float(change_pct) >= 0
            elif len(vals) >= 2:
                up = vals[-1] >= vals[0]
            else:
                up = None
        self._tone = "up" if up is True else ("down" if up is False else "muted")
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = palette(self._ui)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.0, 3.0, -1.0, -3.0)
        color = qcolor(p.get(self._tone, p["muted"]))
        vals = self._closes
        if len(vals) < 2 or rect.width() <= 2 or rect.height() <= 2:
            pen = QPen(qcolor(p["border"]), 1.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(rect.left(), rect.center().y()), QPointF(rect.right(), rect.center().y()))
            painter.end()
            return
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-12:
            hi = lo + 1.0
        path = QPainterPath()
        pts: List[QPointF] = []
        n = len(vals)
        for i, v in enumerate(vals):
            x = rect.left() + rect.width() * (i / float(n - 1))
            y = rect.bottom() - rect.height() * ((v - lo) / (hi - lo))
            pts.append(QPointF(x, y))
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        # 淡色面积
        area = QPainterPath(path)
        area.lineTo(QPointF(rect.right(), rect.bottom()))
        area.lineTo(QPointF(rect.left(), rect.bottom()))
        area.closeSubpath()
        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0.0, qcolor(color, 52))
        grad.setColorAt(1.0, qcolor(color, 4))
        painter.fillPath(area, QBrush(grad))
        pen = QPen(color, 1.55)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPath(path)
        # 末端点
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(pts[-1], 1.9, 1.9)
        painter.end()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(58, 24)


class ToggleSwitch(QAbstractButton):
    """轻量开关：40×22，选中蓝色、禁用灰色，键盘可操作。"""

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self.setCheckable(True)
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = palette(self._ui)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        radius = rect.height() / 2.0
        checked = self.isChecked()
        enabled = self.isEnabled()
        if checked and enabled:
            track = qcolor(p["accent"])
        elif checked and not enabled:
            track = qcolor(p["accent"], 110)
        elif not enabled:
            track = qcolor(p["border_light"])
        else:
            track = qcolor(p["border"])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, radius, radius)
        knob_r = radius - 2.4
        cx = rect.right() - radius if checked else rect.left() + radius
        cy = rect.center().y()
        knob = qcolor(p["panel"]) if enabled else qcolor(p["window"])
        painter.setBrush(knob)
        painter.drawEllipse(QPointF(cx, cy), knob_r, knob_r)
        if self.hasFocus():
            painter.setPen(QPen(qcolor(p["accent"], 120), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-1.0, -1.0, 1.0, 1.0), radius + 1.0, radius + 1.0)
        painter.end()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(40, 22)


class Segmented(QWidget):
    """互斥分段按钮组（mode / 周期 / 视图 / 订单类型）。"""

    changed = Signal(str)

    def __init__(
        self,
        items: Sequence[Tuple[str, str]],
        *,
        variant: str = "segment",
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
        spacing: int = 0,
        object_name: Optional[str] = None,
        tooltips: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._variant = variant
        self._value: Optional[str] = None
        if object_name:
            self.setObjectName(object_name)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(spacing))
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons: Dict[str, QPushButton] = {}
        self._order: List[str] = []
        for key, text in items:
            btn = QPushButton(str(text), self)
            btn.setCheckable(True)
            btn.setProperty("variant", variant)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if tooltips and key in tooltips:
                btn.setToolTip(tooltips[key])
            btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self._group.addButton(btn)
            self.buttons[key] = btn
            self._order.append(key)
            lay.addWidget(btn)
            btn.clicked.connect(lambda checked=False, k=key: self._on_clicked(k))
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def _on_clicked(self, key: str) -> None:
        if key == self._value:
            # 已选中项再次点击保持选中（exclusive group 下自动如此，无需发信号）
            return
        self._value = key
        self.changed.emit(key)

    def value(self) -> Optional[str]:
        return self._value

    def set_value(self, key: Optional[str], *, emit: bool = False) -> None:
        if key not in self.buttons:
            return
        changed = key != self._value
        self._value = key
        btn = self.buttons[key]
        btn.blockSignals(True)
        btn.setChecked(True)
        btn.blockSignals(False)
        if emit and changed:
            self.changed.emit(str(key))

    def set_item_enabled(self, key: str, enabled: bool) -> None:
        btn = self.buttons.get(key)
        if btn is not None:
            btn.setEnabled(bool(enabled))

    def set_item_text(self, key: str, text: str) -> None:
        btn = self.buttons.get(key)
        if btn is not None:
            btn.setText(str(text))

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}


class StatusDot(QWidget):
    """连接状态小圆点（带淡色光晕）。"""

    def __init__(self, color: str = "#1F6FD6", size: int = 8, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self._size = max(4, int(size))
        self.setFixedSize(self._size + 6, self._size + 6)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_color(self, color: Any) -> None:
        c = QColor(str(color))
        if c.isValid() and c != self._color:
            self._color = c
            self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        halo = QColor(self._color)
        halo.setAlpha(46)
        painter.setBrush(halo)
        painter.drawEllipse(c.center(), self._size / 2.0 + 2.5, self._size / 2.0 + 2.5)
        painter.setBrush(self._color)
        painter.drawEllipse(c.center(), self._size / 2.0, self._size / 2.0)
        painter.end()


class BrandMark(QWidget):
    """品牌星标：圆角蓝底 + 四芒星，自绘（不依赖图片资源）。"""

    def __init__(self, size: int = 30, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._size = int(size)
        self.setFixedSize(self._size, self._size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = palette(self._ui)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0.0, qcolor(p["accent"]))
        grad.setColorAt(1.0, qcolor(p["accent_hover"]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(r, r.width() * 0.26, r.width() * 0.26)
        # 四芒星
        cx, cy = r.center().x(), r.center().y()
        outer = r.width() * 0.31
        inner = outer * 0.30
        star = QPainterPath()
        pts: List[Tuple[float, float]] = []
        for i in range(8):
            ang = -math.pi / 2.0 + i * (math.pi / 4.0)
            rad = outer if i % 2 == 0 else inner
            pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
        star.moveTo(*pts[0])
        for x, y in pts[1:]:
            star.lineTo(x, y)
        star.closeSubpath()
        painter.setBrush(qcolor(p["panel"]))
        painter.drawPath(star)
        # 右下小星点
        painter.setBrush(qcolor(p["panel"], 200))
        painter.drawEllipse(QPointF(cx + outer * 0.84, cy + outer * 0.76), 1.25, 1.25)
        painter.end()


class EmptyState(QWidget):
    """列表空态：淡色菱形 + 标题 + 提示。"""

    def __init__(
        self,
        title: str = "",
        hint: str = "",
        *,
        glyph: str = "◇",
        compact: bool = False,
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._compact = bool(compact)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10 if compact else 20, 14, 10 if compact else 20)
        lay.setSpacing(4)
        lay.addStretch(1)
        self._glyph = QLabel(glyph, self)
        self._glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._glyph.setFont(_theme.font(18 if compact else 24, False, False, self._ui))
        self._glyph.setStyleSheet("color: %s; background: transparent;" % self._ui.get("_muted", "#7B8797"))
        self._title = QLabel(title, self)
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        self._title.setFont(_theme.font(11 if compact else 12, True, False, self._ui))
        self._title.setProperty("role", "secondary")
        self._hint = QLabel(hint, self)
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setFont(_theme.font(10, False, False, self._ui))
        self._hint.setProperty("role", "muted")
        self._hint.setVisible(bool(hint))
        lay.addWidget(self._glyph)
        lay.addWidget(self._title)
        lay.addWidget(self._hint)
        lay.addStretch(1)
        self._apply_colors()

    def _apply_colors(self) -> None:
        p = palette(self._ui)
        self._glyph.setStyleSheet("color: %s; background: transparent;" % p["muted"])

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self._apply_colors()

    def set_text(self, title: Optional[str] = None, hint: Optional[str] = None, glyph: Optional[str] = None) -> None:
        if title is not None:
            self._title.setText(str(title))
        if hint is not None:
            self._hint.setText(str(hint))
            self._hint.setVisible(bool(hint))
        if glyph is not None:
            self._glyph.setText(str(glyph))


class ToastOverlay(QFrame):
    """右下角轻量 Toast：自动消失、不阻塞、不抢鼠标。"""

    _ICONS = {"success": "✓", "error": "!", "warning": "!", "info": "i"}
    _TONE_KEYS = {"success": "up", "error": "down", "warning": "warning", "info": "accent"}

    def __init__(self, parent: Optional[QWidget] = None, ui: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self.setObjectName("toastOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 16, 8)
        lay.setSpacing(8)
        self._icon = QLabel("", self)
        self._icon.setFixedWidth(16)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._text = QLabel("", self)
        self._text.setWordWrap(False)
        self._text.setFont(_theme.font(11, False, False, self._ui))
        self._text.setMaximumWidth(580)
        lay.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._text, 1, Qt.AlignmentFlag.AlignVCenter)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        try:
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(20)
            shadow.setOffset(0, 4)
            shadow.setColor(QColor(18, 30, 48, 64))
            self.setGraphicsEffect(shadow)
        except Exception:
            pass
        self._kind = "info"
        self.hide()

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self._text.setFont(_theme.font(11, False, False, self._ui))
        if self.isVisible():
            self._style()

    def _style(self) -> None:
        p = palette(self._ui)
        tone = p.get(self._TONE_KEYS.get(self._kind, "accent"), p["accent"])
        self.setStyleSheet(
            "QFrame#toastOverlay { background: %(panel)s; border: 1px solid %(border)s; "
            "border-left: 4px solid %(tone)s; border-radius: 5px; }"
            " QLabel { background: transparent; border: none; color: %(text)s; }"
            % dict(p, tone=tone)
        )
        self._icon.setStyleSheet("color: %s; font-weight: 700; background: transparent;" % tone)
        self._text.setStyleSheet("color: %s; background: transparent;" % p["text"])

    def show_message(self, text: str, kind: str = "info", duration: Optional[int] = None) -> None:
        self._kind = kind if kind in self._TONE_KEYS else "info"
        msg = str(text or "").strip() or "完成"
        self._icon.setText(self._ICONS.get(self._kind, "i"))
        self._text.setText(msg)
        self._text.setToolTip(msg)
        self._style()
        self.adjustSize()
        if self.width() > 660:
            self.setFixedWidth(660)
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(660)
        self.reposition()
        self.show()
        self.raise_()
        default_ms = int(self._ui.get("toast_duration_ms") or 3200)
        if self._kind == "error":
            default_ms = max(default_ms, 4600)
        self._timer.start(int(duration or default_ms))

    def current_text(self) -> str:
        return self._text.text()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        margin = 18
        bottom_margin = 42
        x = max(8, parent.width() - self.width() - margin)
        y = max(8, parent.height() - self.height() - bottom_margin)
        self.move(x, y)


__all__ = [
    "palette",
    "repolish",
    "qcolor",
    "make_button",
    "make_label",
    "set_role",
    "set_badge",
    "make_badge",
    "hline",
    "vline",
    "clear_layout",
    "to_float",
    "fmt_num",
    "fmt_price",
    "fmt_signed",
    "fmt_pct",
    "fmt_lots",
    "fmt_time",
    "fmt_datetime",
    "fmt_log_time",
    "display_symbol",
    "symbol_name",
    "shorten",
    "action_label",
    "signal_tone",
    "category_label",
    "category_role",
    "INST_TYPE_LABELS",
    "inst_type_code",
    "inst_type_label",
    "inst_type_role",
    "is_tradable_meta",
    "market_status",
    "market_status_note",
    "env_state",
    "env_from_bootstrap",
    "Sparkline",
    "ToggleSwitch",
    "Segmented",
    "StatusDot",
    "BrandMark",
    "EmptyState",
    "ToastOverlay",
    "ACTION_LABELS",
    "SIGNAL_LABELS",
    "CATEGORY_META",
    "LEVEL_LABELS",
]
