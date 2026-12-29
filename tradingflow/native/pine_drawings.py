"""Pine 绘图对象在原生 K 线上的绘制（v5.2 扩展）。

输入为 `tradingflow.indicators.pine_full.evaluate_full()` 返回的 drawings：
labels / boxes / lines / tables / bgcolor / plotshapes（颜色 #RRGGBB 或 #RRGGBBAA）。
本模块只负责把已求值的绘图对象画到 QPainter 上，不执行 Pine、不改任何数据。
所有绘制均裁剪在主图区域内；单对象异常被吞掉，不影响 K 线/指标。

坐标约定：
* drawings 中 x 已由 chart 调整为当前可见 K 线切片内的 bar_index（0..n-1 或更大 = 未来延伸）；
* y 为价格；由 view["y_of"](price) 映射到像素；x 由 view["x_of_index"](idx) 映射。
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF

from . import theme as _theme

__all__ = [
    "paint_pine_drawings", "pine_label_has_box", "pine_axis_levels",
    "pine_harmonize_color", "pine_table_metrics",
]

_SIZE_PX = {"tiny": 8, "small": 9, "normal": 10, "large": 11, "huge": 12}
_FONT_FAMILIES = ("Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei")


def _color(value: Any, default: Optional[QColor] = None) -> Optional[QColor]:
    """#RGB / #RRGGBB / #RRGGBBAA 或 CSS 颜色名 → QColor；na/空 → default。"""
    if value is None:
        return default
    if isinstance(value, QColor):
        return QColor(value)
    s = str(value).strip()
    if not s or s.lower() in ("na", "none", "null"):
        return default
    if s.startswith("#"):
        h = s[1:]
        try:
            if len(h) == 3:
                r, g, b = (int(ch * 2, 16) for ch in h)
                return QColor(r, g, b)
            if len(h) == 6:
                return QColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            if len(h) == 8:
                return QColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
            if len(h) == 4:
                r, g, b, a = (int(ch * 2, 16) for ch in h)
                return QColor(r, g, b, a)
        except Exception:
            return default
    c = QColor(s)
    return c if c.isValid() else default


_FONT_CACHE: Dict[Tuple[float, bool, str], QFont] = {}
_FM_CACHE: Dict[Tuple[float, bool, str], QFontMetrics] = {}
_ADV_CACHE: Dict[Tuple[str, float, bool, str], float] = {}
_PAL_CACHE: Dict[str, Dict[str, Any]] = {}
_COLOR_CACHE: Dict[Tuple[Any, ...], QColor] = {}
_TABLE_GEOM_CACHE: Dict[Tuple[int, str], Tuple[Any, Dict[str, Any]]] = {}


def _theme_key(ui: Optional[Dict[str, Any]]) -> str:
    try:
        return repr((ui or {}).get("theme")) if isinstance(ui, dict) else ""
    except Exception:
        return ""


def _pal_cached(ui: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    key = _theme_key(ui)
    pal = _PAL_CACHE.get(key)
    if pal is None:
        pal = _theme.palette(ui)
        if len(_PAL_CACHE) > 24:
            _PAL_CACHE.clear()
        _PAL_CACHE[key] = pal
    return pal


def _font(px: float, *, bold: bool = False, ui: Optional[Dict[str, Any]] = None) -> QFont:
    px = max(7.0, min(18.0, float(px)))
    key = (px, bool(bold), _theme_key(ui))
    f = _FONT_CACHE.get(key)
    if f is None:
        f = _theme.font(px, bold=bold, ui=ui)
        if len(_FONT_CACHE) > 256:
            _FONT_CACHE.clear()
        _FONT_CACHE[key] = f
    return f


def _fm(px: float, *, bold: bool = False, ui: Optional[Dict[str, Any]] = None) -> QFontMetrics:
    """缓存 QFontMetrics（每帧 200+ 标签不再重复构造字体/度量）。"""
    px = max(7.0, min(18.0, float(px)))
    key = (px, bool(bold), _theme_key(ui))
    fm = _FM_CACHE.get(key)
    if fm is None:
        fm = QFontMetrics(_font(px, bold=bold, ui=ui))
        if len(_FM_CACHE) > 256:
            _FM_CACHE.clear()
        _FM_CACHE[key] = fm
    return fm


def _advance(text: str, px: float, *, bold: bool = False, ui: Optional[Dict[str, Any]] = None) -> float:
    px = max(7.0, min(18.0, float(px)))
    key = (text, px, bool(bold), _theme_key(ui))
    v = _ADV_CACHE.get(key)
    if v is None:
        v = float(_fm(px, bold=bold, ui=ui).horizontalAdvance(text))
        if len(_ADV_CACHE) > 4096:
            _ADV_CACHE.clear()
        _ADV_CACHE[key] = v
    return v


def pine_harmonize_color(
    value: Any, ui: Optional[Dict[str, Any]] = None, *, text: bool = False,
    alpha: Optional[int] = None, custom_colors: Optional[Any] = None,
) -> Optional[QColor]:
    """把 Pine/SMC 的来源色映射到 TradingFlow 本体主题色（浅色终端：up/down/accent/warning/muted/text）。

    语义按色相归类：红/粉→down，橙/黄→warning，绿/青绿→up，青/蓝→accent，紫/品红→accent，
    中性灰：text=True 时亮灰→text_secondary / 深灰→muted，否则统一 muted。保留原 alpha（或显式 alpha）。
    这样 SMC 的霓虹 TradingView 配色与深色表格会统一成程序本体风格，同时仍保留涨/跌/警示/强调语义。
    """
    c = _color(value)
    if c is None:
        return None
    # 用户在「指标设置」里自定义的颜色：原样使用（不映射成本体色），保证颜色选择所见即所得。
    if custom_colors:
        try:
            rgb = "%02X%02X%02X" % (c.red(), c.green(), c.blue())
            wanted = {str(x).strip().upper().lstrip("#")[:6] for x in custom_colors if str(x).strip()}
            if rgb in wanted:
                out = QColor(c)
                out.setAlpha(int(alpha if alpha is not None else c.alpha()))
                return out
        except Exception:
            pass
    try:
        _ck = (str(value), bool(text), alpha, _theme_key(ui), tuple(sorted(str(x).upper() for x in custom_colors)) if custom_colors else None)
        _cached = _COLOR_CACHE.get(_ck)
        if _cached is not None:
            return QColor(_cached)
    except Exception:
        _ck = None
    pal = _pal_cached(ui)
    h = c.hueF()
    s = c.saturationF()
    v = c.valueF()
    if s < 0.16 or v < 0.20:
        if text:
            key = "text_secondary" if v > 0.55 else "muted"
        else:
            key = "muted"
    elif h >= 0.93 or h < 0.04:
        key = "down"
    elif h < 0.20:
        key = "warning"
    elif h < 0.50:
        key = "up"
    elif h < 0.72:
        key = "accent"
    else:
        key = "accent"
    base = QColor(str(pal.get(key) or "#7B8797"))
    base.setAlpha(int(alpha if alpha is not None else c.alpha()))
    try:
        if _ck is not None:
            if len(_COLOR_CACHE) > 8192:
                _COLOR_CACHE.clear()
            _COLOR_CACHE[_ck] = QColor(base)
    except Exception:
        pass
    return base


def _dash(style: str) -> List[float]:
    st = str(style or "").lower()
    if "dotted" in st:
        return [1.5, 3.0]
    if "dashed" in st:
        return [5.0, 4.0]
    return []


def _set_pen_style(pen: QPen, style: str) -> None:
    pat = _dash(style)
    if pat:
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern(pat)
    else:
        pen.setStyle(Qt.PenStyle.SolidLine)


def _visible_x(value: Any) -> Optional[float]:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v


def pine_label_has_box(item: Dict[str, Any]) -> bool:
    """Pine label 是否绘制背景药丸/文本框。

    SMC 的 label.new 全部使用 ``color = color(na)`` → 背景透明，按参考图应只画纯文字
    （无文本框、无背景色）；其它脚本显式指定不透明颜色时仍保留标签底。
    """
    bg = _color(item.get("color") if isinstance(item, dict) else None)
    return bool(bg is not None and bg.alpha() > 0)


def pine_axis_levels(drawing_sets: Sequence[Dict[str, Any]], ui: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """收集 Pine 价位矩形的上下阈值（供右侧价格轴同色标签）。

    * 每个 box 的 top/bottom 两个价位；按价格去重（保留优先级高者）；
    * 颜色取 box 的 bgcolor（无填充色/全透明则跳过）；优先级 = 饱和度 + 有色文字/相对不透明度；
      右侧轴被占满时优先保留彩色供需/溢价折价区域，其次中性灰区间；
    * 返回 [{price, color(QColor), priority, hex, has_text}]，不修改绘图数据。
    """
    best: Dict[float, Dict[str, Any]] = {}
    custom_colors: set = set()
    for di, ds in enumerate(drawing_sets or []):
        if isinstance(ds, dict):
            for h in ds.get("custom_colors") or []:
                hs = str(h).strip().upper().lstrip("#")[:6]
                if hs:
                    custom_colors.add(hs)
    for ds in drawing_sets or []:
        if not isinstance(ds, dict):
            continue
        dw = ds.get("drawings")
        if not isinstance(dw, dict):
            continue
        for b in dw.get("boxes") or []:
            if not isinstance(b, dict):
                continue
            src_bg = _color(b.get("bgcolor"))
            if src_bg is None or src_bg.alpha() <= 0:
                continue
            bg = pine_harmonize_color(src_bg, ui, custom_colors=custom_colors)
            if bg is None:
                continue
            try:
                y1, y2 = float(b.get("y1")), float(b.get("y2"))
            except (TypeError, ValueError):
                continue
            sat = float(src_bg.saturationF())
            prio = 2.0 * sat + (0.6 if b.get("text") else 0.0) + (0.25 if src_bg.alpha() >= 40 else 0.0)
            for y in (y1, y2):
                key = round(y, 5)
                if key not in best or prio > float(best[key].get("priority") or 0.0):
                    best[key] = {
                        "price": y,
                        "color": QColor(bg),
                        "priority": prio,
                        "span": abs(y2 - y1),
                        "hex": "#%02X%02X%02X" % (bg.red(), bg.green(), bg.blue()),
                        "source_hex": "#%02X%02X%02X" % (src_bg.red(), src_bg.green(), src_bg.blue()),
                        "has_text": bool(str(b.get("text") or "").strip()),
                    }
    # 大面积价位区（区间/溢价折价/供需区）的阈值优先于小 OB 的重复阈值；同色再由右轴避让/最多 3 个限制，
    # 避免 5 个同色 OB 把 PD/区间等大区域的上下阈值全部挤掉。
    max_span = max((float(x.get("span") or 0.0) for x in best.values()), default=0.0)
    if max_span > 0.0:
        for x in best.values():
            x["priority"] = float(x.get("priority") or 0.0) + 2.0 * float(x.get("span") or 0.0) / max_span
    return list(best.values())


class _Ctx:
    """绘制上下文：chart / layout / view / painter + 常用几何。"""

    def __init__(self, painter: QPainter, chart: Any, layout: Dict[str, Any], view: Dict[str, Any], ui: Optional[Dict[str, Any]]) -> None:
        self.painter = painter
        self.chart = chart
        self.layout = layout
        self.view = view
        self.ui = ui or {}
        self.pal = _pal_cached(self.ui)
        self.W = float(layout.get("W") or 1.0)
        self.H = float(layout.get("H") or 1.0)
        self.left = float(layout.get("left") or 10.0)
        self.right = float(layout.get("right") or self.W - 10.0)
        self.top = float(layout.get("top") or 0.0)
        self.pr: QRectF = layout.get("price_rect") or QRectF(self.left, self.top, self.right - self.left, self.H - self.top)
        self.x_of = view.get("x_of_index")
        self.y_of = view.get("y_of")
        self.spacing = float(view.get("spacing") or 10.0)
        self.bars: Sequence[Dict[str, Any]] = getattr(chart, "_klines", None) or []
        self.label_rects: List[QRectF] = []
        self.custom_colors: set = set()
        self.clip_plot = QRectF(self.left - 1.0, self.pr.top() - 1.0, max(1.0, self.W - self.left - 1.0), max(1.0, self.pr.height() + 2.0))
        self.clip_chart = QRectF(1.0, max(1.0, self.top - 2.0), max(1.0, self.W - 2.0), max(1.0, self.pr.bottom() - self.top + 4.0))

    def x(self, bar_index: Any) -> Optional[float]:
        try:
            idx = float(bar_index)
            if self.x_of is None:
                return None
            return float(self.x_of(idx))
        except Exception:
            return None

    def y(self, price: Any) -> Optional[float]:
        try:
            val = float(price)
            if self.y_of is None:
                return None
            return float(self.y_of(val))
        except Exception:
            return None

    def harmonize(self, value: Any, *, text: bool = False, alpha: Optional[int] = None) -> Optional[QColor]:
        return pine_harmonize_color(value, self.ui, text=text, alpha=alpha, custom_colors=self.custom_colors)


# ---------------------------------------------------------------------------
# bgcolor
# ---------------------------------------------------------------------------
def _paint_bgcolor(c: _Ctx, colors: Sequence[Any]) -> None:
    p = c.painter
    n = min(len(colors), len(c.bars))
    if n <= 0 or c.x_of is None:
        return
    # v5.2.1 性能：全 None/空色（绝大多数指标）直接返回，避免 1500+ 次 harmonize/QColor 构造
    if not any(x is not None for x in colors[:n]):
        return
    p.save()
    p.setClipRect(c.clip_plot)
    p.setPen(Qt.PenStyle.NoPen)
    half = max(1.0, c.spacing * 0.5)
    for i in range(n):
        x = c.x(i)
        if x is None or x < c.left - c.spacing or x > c.W + c.spacing:
            continue
        col = c.harmonize(colors[i])
        if col is None or col.alpha() <= 0:
            continue
        p.setBrush(col)
        p.drawRect(QRectF(x - half, c.pr.top(), half * 2.0, c.pr.height()))
    p.restore()


# ---------------------------------------------------------------------------
# boxes
# ---------------------------------------------------------------------------
def _box_text_halign(item: dict) -> str:
    h = str(item.get("text_halign") or "").lower()
    if "right" in h:
        return "right"
    if "center" in h:
        return "center"
    return "left"


def _paint_boxes(c: _Ctx, boxes: Iterable[dict]) -> None:
    """背景层：只画价位矩形填充/边框（无边框 → 仅半透明填充，置于蜡烛之下）。"""
    p = c.painter
    for item in boxes:
        try:
            if not isinstance(item, dict):
                continue
            x1 = c.x(item.get("x1"))
            x2 = c.x(item.get("x2"))
            y1 = c.y(item.get("y1"))
            y2 = c.y(item.get("y2"))
            if None in (x1, x2, y1, y2):
                continue
            if x2 < x1:
                x1, x2 = x2, x1
            if x2 < c.left - 4.0 or x1 > c.W + 4.0:
                continue
            x1 = max(c.left - 1.0, x1)
            x2 = min(c.W - 2.0, x2)
            if x2 - x1 < 1.0:
                x2 = x1 + 1.0
            yt, yb = (y1, y2) if y1 <= y2 else (y2, y1)
            rect = QRectF(x1, yt, max(1.0, x2 - x1), max(1.0, yb - yt))
            bg = c.harmonize(item.get("bgcolor"))
            bc = c.harmonize(item.get("border_color"))
            # 参考图：价位区间为无边框半透明矩形；低 alpha 填充略提亮以便白底可见
            if bg is not None and 0 < bg.alpha() < 90:
                bg = QColor(bg.red(), bg.green(), bg.blue(), min(235, int(bg.alpha() * 1.35) + 8))
            p.save()
            p.setClipRect(c.clip_plot)
            p.setBrush(bg if bg is not None else Qt.BrushStyle.NoBrush)
            if bc is not None and bc.alpha() > 0:
                bw = max(1.0, min(6.0, float(item.get("border_width") or 1.0)))
                p.setPen(QPen(bc, bw))
            else:
                p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(rect)
            p.restore()
        except Exception:
            continue


def _paint_box_texts(c: _Ctx, boxes: Iterable[dict]) -> None:
    """前景层：价位矩形内的文字（如 Demand OB / FVG）；不画文本框/背景。"""
    p = c.painter
    for item in boxes:
        try:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            x1 = c.x(item.get("x1"))
            x2 = c.x(item.get("x2"))
            y1 = c.y(item.get("y1"))
            y2 = c.y(item.get("y2"))
            if None in (x1, x2, y1, y2):
                continue
            if x2 < x1:
                x1, x2 = x2, x1
            if x2 < c.left - 4.0 or x1 > c.W + 4.0:
                continue
            x1 = max(c.left - 1.0, x1)
            x2 = min(c.W - 2.0, x2)
            if x2 - x1 < 1.0:
                x2 = x1 + 1.0
            yt, yb = (y1, y2) if y1 <= y2 else (y2, y1)
            rect = QRectF(x1, yt, max(1.0, x2 - x1), max(1.0, yb - yt))
            fs = _SIZE_PX.get(str(item.get("text_size") or "small").lower(), 9)
            f = _font(fs, bold=False, ui=c.ui)
            fm = _fm(fs, bold=False, ui=c.ui)
            txt_col = c.harmonize(item.get("text_color"), text=True) or QColor(str(c.pal.get("text_secondary", "#465365")))
            tw = min(fm.horizontalAdvance(text), max(8.0, rect.width() - 8.0))
            align = _box_text_halign(item)
            if align == "right":
                tx = rect.right() - 4.0 - tw
            elif align == "center":
                tx = rect.center().x() - tw / 2.0
            else:
                tx = rect.left() + 4.0
            tx = max(rect.left() + 2.0, min(rect.right() - tw - 2.0, tx))
            p.save()
            p.setClipRect(rect.adjusted(1.0, 1.0, -1.0, -1.0))
            p.setFont(f)
            p.setPen(txt_col)
            p.drawText(QRectF(tx, rect.top() + 2.0, max(8.0, tw + 2.0), max(10.0, fs + 4.0)),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), text)
            p.restore()
        except Exception:
            continue


# ---------------------------------------------------------------------------
# lines
# ---------------------------------------------------------------------------
def _paint_lines(c: _Ctx, lines: Iterable[dict]) -> None:
    p = c.painter
    for item in lines:
        try:
            if not isinstance(item, dict):
                continue
            x1 = c.x(item.get("x1"))
            x2 = c.x(item.get("x2"))
            y1 = c.y(item.get("y1"))
            y2 = c.y(item.get("y2"))
            if None in (x1, x2, y1, y2):
                continue
            if max(x1, x2) < c.left - 4.0 or min(x1, x2) > c.W + 4.0:
                continue
            col = c.harmonize(item.get("color")) or QColor(str(c.pal.get("muted", "#7B8797")))
            width = max(1.0, min(5.0, float(item.get("width") or 1.0)))
            pen = QPen(col, width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            _set_pen_style(pen, str(item.get("style") or ""))
            p.save()
            p.setClipRect(c.clip_plot)
            p.setPen(pen)
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
            p.restore()
        except Exception:
            continue


# ---------------------------------------------------------------------------
# labels
# ---------------------------------------------------------------------------
def _pill_pos(style: str, x: float, y: float, w: float, h: float, W: float, top: float, bottom: float) -> Tuple[float, float, str]:
    """返回药丸左上角 (px, py) 与箭头方向（down/up/left/right/none）。"""
    st = str(style or "").lower()
    gap = 5.0
    if "label_down" in st:
        px = x - w / 2.0
        py = y - gap - h
        arrow = "down"
    elif "label_up" in st:
        px = x - w / 2.0
        py = y + gap
        arrow = "up"
    elif "label_left" in st:
        px = x - gap - w
        py = y - h / 2.0
        arrow = "left"
    elif "label_right" in st:
        px = x + gap
        py = y - h / 2.0
        arrow = "right"
    else:
        px = x - w / 2.0
        py = y - h / 2.0
        arrow = "none"
    px = max(2.0, min(W - w - 2.0, px))
    py = max(top + 2.0, min(bottom - h - 2.0, py))
    return px, py, arrow


def _paint_labels(c: _Ctx, labels: Iterable[dict]) -> None:
    p = c.painter
    # 稠密行情下纯文字标签可能互相覆盖：近期优先（倒序绘制），与已绘文字矩形重叠的旧标签隐藏。
    label_items = list(labels)
    label_items.reverse()
    for item in label_items:
        try:
            if not isinstance(item, dict):
                continue
            raw_x = c.x(item.get("x"))
            y = c.y(item.get("y"))
            if raw_x is None or y is None:
                continue
            st = str(item.get("style") or "").lower()
            # 离屏裁剪：不把历史标签全部夹到左边缘（1500 根时 195 个标签→只画可见的十几个）；
            # label_left 的右轴范围/区间标注锚点在右侧未来区，保留并夹到右边缘，其余离屏直接跳过。
            if raw_x < c.left - 6.0:
                continue
            if raw_x > c.right + 6.0 and "label_left" not in st:
                continue
            if y < c.pr.top() - 12.0 or y > c.pr.bottom() + 12.0:
                continue
            x = raw_x
            text = str(item.get("text") or "")
            if not text:
                continue
            fs = _SIZE_PX.get(str(item.get("size") or "small").lower(), 9)
            f = _font(fs, bold=True, ui=c.ui)
            tw = _advance(text, fs, bold=True, ui=c.ui)
            h = max(14.0, fs + 7.0)
            w = tw + 12.0
            bg = c.harmonize(item.get("color"))
            tc = c.harmonize(item.get("textcolor"), text=True, alpha=255) or QColor(str(c.pal.get("text", "#1D2633")))
            if bg is None or bg.alpha() <= 0:
                # v5.2 参考图：color=na / 全透明的 Pine 标签 = 纯文字，无文本框、无背景、无箭头。
                # 用 1px 自适应细描边保证白底与深色蜡烛上都可读（不是文本框/背景）。
                tw2 = tw
                th2 = max(float(fs) + 3.0, float(_fm(fs, bold=True, ui=c.ui).height()) - 2.0)
                gap = 3.0
                if "label_down" in st:
                    tx = x - tw2 / 2.0
                    ty = y - gap - th2
                elif "label_up" in st:
                    tx = x - tw2 / 2.0
                    ty = y + gap
                elif "label_left" in st:
                    tx = x - gap - tw2
                    ty = y - th2 / 2.0
                elif "label_right" in st:
                    tx = x + gap
                    ty = y - th2 / 2.0
                else:
                    tx = x - tw2 / 2.0
                    ty = y - th2 / 2.0
                # 纯文字标签限制在主图内（右边界到 plot.right），避免与右轴同色阈值标签/价格轴重叠
                tx = max(c.left + 1.0, min(c.right - tw2 - 2.0, tx))
                ty = max(c.top + 1.0, min(c.pr.bottom() - th2 - 1.0, ty))
                rect = QRectF(tx, ty, tw2 + 2.0, th2 + 2.0)
                try:
                    if any(rect.adjusted(-2.0, -2.0, 2.0, 2.0).intersects(old) for old in c.label_rects):
                        continue
                    c.label_rects.append(rect)
                except Exception:
                    pass
                lum = (0.2126 * tc.red() + 0.7152 * tc.green() + 0.0722 * tc.blue()) / 255.0
                if lum > 0.62:
                    halo = QColor(str(c.pal.get("text", "#1D2633")))
                    halo.setAlpha(180)
                else:
                    halo = QColor(str(c.pal.get("chart_bg", "#FFFFFF")))
                    halo.setAlpha(228)
                p.save()
                p.setClipRect(c.clip_chart)
                p.setFont(f)
                p.setPen(halo)
                # 120fps：由 8 向描边改为 1px 投影（2 次 drawText/标签），白底与深色蜡烛仍清晰
                p.drawText(rect.translated(1.0, 1.0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
                p.setPen(tc)
                p.drawText(rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
                p.restore()
                continue
            if bg.alpha() < 160:
                # 其它脚本显式给了底色但透明度过高：叠一层深底保证文字可读（保留标签底）
                bg = QColor(bg.red(), bg.green(), bg.blue(), max(bg.alpha(), 175))
            px, py, arrow = _pill_pos(str(item.get("style") or ""), x, y, w, h, c.W, c.top, c.pr.bottom())
            p.save()
            p.setClipRect(c.clip_chart)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(px, py, w, h), 3.0, 3.0)
            # 指向锚点的小三角
            tri = QPainterPath()
            acx = px + w / 2.0
            acy = py + h / 2.0
            if arrow == "down":
                tri.moveTo(x, y - 1.0); tri.lineTo(x - 4.0, y - 6.0); tri.lineTo(x + 4.0, y - 6.0)
            elif arrow == "up":
                tri.moveTo(x, y + 1.0); tri.lineTo(x - 4.0, y + 6.0); tri.lineTo(x + 4.0, y + 6.0)
            elif arrow == "left":
                tri.moveTo(x - 1.0, y); tri.lineTo(x - 6.0, y - 4.0); tri.lineTo(x - 6.0, y + 4.0)
            elif arrow == "right":
                tri.moveTo(x + 1.0, y); tri.lineTo(x + 6.0, y - 4.0); tri.lineTo(x + 6.0, y + 4.0)
            if arrow != "none":
                tri.closeSubpath()
                p.setBrush(bg)
                p.drawPath(tri)
            p.setFont(f)
            p.setPen(tc)
            p.drawText(QRectF(px + 6.0, py, w - 12.0, h), int(Qt.AlignmentFlag.AlignCenter), text)
            p.restore()
        except Exception:
            continue


# ---------------------------------------------------------------------------
# plotshape
# ---------------------------------------------------------------------------
def _paint_plotshapes(c: _Ctx, shapes: Iterable[dict]) -> None:
    p = c.painter
    bars = c.bars
    for item in shapes:
        try:
            if not isinstance(item, dict):
                continue
            series = item.get("series") or []
            if not isinstance(series, (list, tuple)):
                continue
            col = c.harmonize(item.get("color")) or QColor(str(c.pal.get("muted", "#7B8797")))
            style = str(item.get("style") or "triangleup").lower()
            loc = str(item.get("location") or "abovebar").lower()
            try:
                offset = int(item.get("offset") or 0)
            except (TypeError, ValueError):
                offset = 0
            fs = _SIZE_PX.get(str(item.get("size") or "tiny").lower(), 8)
            rad = max(3.0, fs * 0.62)
            for i, on in enumerate(series):
                if not on:
                    continue
                idx = i + offset
                if idx < 0 or idx >= len(bars):
                    continue
                x = c.x(idx)
                if x is None or x < c.left - 6.0 or x > c.W + 6.0:
                    continue
                y_hi = c.y(bars[idx].get("high"))
                y_lo = c.y(bars[idx].get("low"))
                if y_hi is None or y_lo is None:
                    continue
                if "below" in loc:
                    cy = y_lo + 7.0 + rad
                else:
                    cy = y_hi - 7.0 - rad
                path = QPainterPath()
                if "triangledown" in style or "down" in style:
                    path.moveTo(x, cy + rad)
                    path.lineTo(x - rad, cy - rad * 0.75)
                    path.lineTo(x + rad, cy - rad * 0.75)
                elif "triangleup" in style or "up" in style:
                    path.moveTo(x, cy - rad)
                    path.lineTo(x - rad, cy + rad * 0.75)
                    path.lineTo(x + rad, cy + rad * 0.75)
                elif "circle" in style:
                    p.save(); p.setClipRect(c.clip_chart); p.setPen(QPen(col, 1.2)); p.setBrush(col)
                    p.drawEllipse(QPointF(x, cy), rad * 0.8, rad * 0.8); p.restore()
                    continue
                elif "diamond" in style:
                    path.moveTo(x, cy - rad); path.lineTo(x + rad, cy); path.lineTo(x, cy + rad); path.lineTo(x - rad, cy)
                elif "square" in style:
                    path.addRect(QRectF(x - rad, cy - rad, rad * 2.0, rad * 2.0))
                else:
                    path.moveTo(x, cy - rad); path.lineTo(x - rad, cy + rad); path.lineTo(x + rad, cy + rad)
                path.closeSubpath()
                p.save()
                p.setClipRect(c.clip_chart)
                _oc = QColor(str(c.pal.get("chart_bg", "#FFFFFF")))
                _oc.setAlpha(200)
                p.setPen(QPen(_oc, 1.0))
                p.setBrush(col)
                p.drawPath(path)
                p.restore()
        except Exception:
            continue


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------
def _table_position(pos: str, W: float, left: float, right: float, top: float, bottom: float, tw: float, th: float) -> Tuple[float, float]:
    s = str(pos or "").lower()
    margin = 5.0
    if "bottom_left" in s:
        return left + margin, bottom - th - margin
    if "bottom_right" in s:
        return right - tw - margin, bottom - th - margin
    if "top_left" in s:
        return left + margin, top + margin
    return right - tw - margin, top + margin  # top_right / default


def _table_geom(item: dict, ui: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """计算表格几何（列宽/行高/合并覆盖/单元格索引）；供绘制与图表头部预留共用。"""
    if not isinstance(item, dict):
        return None
    theme_key = _theme_key(ui)
    cache_key = (id(item), theme_key)
    try:
        cols = int(item.get("columns") or 0)
        rows = int(item.get("rows") or 0)
    except (TypeError, ValueError):
        return None
    if cols <= 0 or rows <= 0 or cols > 64 or rows > 200:
        return None
    cells = [x for x in (item.get("cells") or []) if isinstance(x, dict)]
    merges = [m for m in (item.get("merges") or []) if isinstance(m, dict)]
    # 缓存键含 drawing 身份与主题；同时校验轻量内容签名，兼容测试/设置页原地更新单元格。
    geom_sig = (
        cols, rows, tuple((id(cell), str(cell.get("column")), str(cell.get("row")),
                           str(cell.get("text") or ""), str(cell.get("text_size") or "")) for cell in cells),
        tuple((id(m), str(m.get("start_col")), str(m.get("start_row")), str(m.get("end_col")), str(m.get("end_row"))) for m in merges),
    )
    cached = _TABLE_GEOM_CACHE.get(cache_key)
    if cached is not None and cached[0] == geom_sig:
        return cached[1]
    if len(_TABLE_GEOM_CACHE) > 256:
        _TABLE_GEOM_CACHE.clear()
    cells_by: Dict[Tuple[int, int], dict] = {}
    for cell in cells:
        try:
            key = (int(cell.get("column")), int(cell.get("row")))
        except (TypeError, ValueError):
            continue
        if 0 <= key[0] < cols and 0 <= key[1] < rows:
            cells_by[key] = cell
    covered: set = set()
    for m in merges:
        try:
            sc, sr, ec, er = int(m.get("start_col")), int(m.get("start_row")), int(m.get("end_col")), int(m.get("end_row"))
        except (TypeError, ValueError):
            continue
        for cc in range(min(sc, ec), max(sc, ec) + 1):
            for rr in range(min(sr, er), max(sr, er) + 1):
                if (cc, rr) != (sc, sr):
                    covered.add((cc, rr))

    def font_for(cell: Optional[dict]) -> QFont:
        fs = _SIZE_PX.get(str((cell or {}).get("text_size") or "small").lower(), 9)
        return _font(fs, bold=False, ui=ui)

    # 列宽：按未合并单元格文字宽度估算；至少 56px
    col_w = [56.0] * cols
    row_h = [max(16.0, float(_SIZE_PX.get(str((cells_by.get((0, rr)) or {}).get("text_size") or "small").lower(), 9)) + 8.0) for rr in range(rows)]
    for (cc, rr), cell in cells_by.items():
        if (cc, rr) in covered:
            continue
        fm = _fm(_SIZE_PX.get(str(cell.get("text_size") or "small").lower(), 9), bold=False, ui=ui)
        w = fm.horizontalAdvance(str(cell.get("text") or "")) + 14.0
        span = 1
        for m in merges:
            try:
                if int(m.get("start_col")) == cc and int(m.get("start_row")) == rr:
                    span = max(1, int(m.get("end_col")) - cc + 1)
            except (TypeError, ValueError):
                pass
        if span <= 1:
            col_w[cc] = max(col_w[cc], min(360.0, w))
    geom = {
        "cols": cols, "rows": rows, "cells_by": cells_by, "merges": merges, "covered": covered,
        "col_w": col_w, "row_h": row_h, "tw": float(sum(col_w)), "th": float(sum(row_h)),
        "font_for": font_for,
    }
    _TABLE_GEOM_CACHE[cache_key] = (geom_sig, geom)
    return geom


def pine_table_metrics(drawing_sets: Sequence[Dict[str, Any]], ui: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """所有 Pine 表格的尺寸/位置（与 _paint_tables 的遍历顺序一致），用于图表头部预留区。"""
    out: List[Dict[str, Any]] = []
    for di, ds in enumerate(drawing_sets or []):
        dw = ds.get("drawings") if isinstance(ds, dict) else None
        if not isinstance(dw, dict):
            continue
        for item in dw.get("tables") or []:
            geom = _table_geom(item if isinstance(item, dict) else {}, ui)
            if geom is None:
                continue
            out.append({
                "width": geom["tw"], "height": geom["th"], "columns": geom["cols"], "rows": geom["rows"],
                "position": str((item or {}).get("position") or "").lower(),
                "drawing_index": di,
                "spec_index": int(ds.get("spec_index", -1)) if isinstance(ds, dict) else -1,
                "name": str(ds.get("name") or "Pine 绘图") if isinstance(ds, dict) else "Pine 绘图",
            })
    return out


def _paint_tables(c: _Ctx, tables: Iterable[dict], placements: Optional[Sequence[Optional[QRectF]]] = None) -> None:
    """表格绘制：程序本体浅色卡片风格；顶部表格可由 chart 指定到头部预留区（不遮挡 K 线）。"""
    p = c.painter
    pal = c.pal
    ti = -1
    for item in tables:
        try:
            if not isinstance(item, dict):
                continue
            geom = _table_geom(item, c.ui)
            if geom is None:
                continue
            ti += 1
            cols, rows = geom["cols"], geom["rows"]
            cells_by, merges, covered = geom["cells_by"], geom["merges"], geom["covered"]
            col_w, row_h = geom["col_w"], geom["row_h"]
            tw, th = geom["tw"], geom["th"]
            font_for = geom["font_for"]
            if placements is not None and ti < len(placements) and placements[ti] is not None:
                pr = placements[ti]
                bx, by = float(pr.x()), float(pr.y())
            else:
                bx, by = _table_position(str(item.get("position") or ""), c.W, c.left, c.right, c.pr.top(), c.pr.bottom(), tw, th)

            def _neutral_dark(q: Optional[QColor]) -> bool:
                return bool(q is not None and q.saturationF() < 0.22 and q.valueF() < 0.48)

            # 程序本体配色：深色 TradingView 表格 → 浅色 panel 卡片；彩色单元格 → 本体 up/down/accent/warning
            src_bg = _color(item.get("bgcolor"))
            if src_bg is not None and src_bg.alpha() > 0 and not _neutral_dark(src_bg):
                bg = pine_harmonize_color(src_bg, c.ui) or QColor(str(pal.get("panel_alt", "#F8FAFC")))
            else:
                bg = QColor(str(pal.get("panel_alt", "#F8FAFC")))
            bg.setAlpha(250)
            border = QColor(str(pal.get("border_light", "#E1E6EC")))
            frame = QColor(str(pal.get("border", "#C7D0DB")))
            p.save()
            p.setClipRect(QRectF(0.0, 0.0, c.W, c.H))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(bx, by, tw, th), 4.0, 4.0)
            for rr in range(rows):
                cy = by + sum(row_h[:rr])
                cx = bx
                for cc in range(cols):
                    cw = col_w[cc]
                    cell = cells_by.get((cc, rr))
                    if (cc, rr) in covered:
                        cx += cw
                        continue
                    merge_w = cw
                    merge_h = row_h[rr]
                    for m in merges:
                        try:
                            if int(m.get("start_col")) == cc and int(m.get("start_row")) == rr:
                                ec, er = int(m.get("end_col")), int(m.get("end_row"))
                                merge_w = sum(col_w[cc:min(cols, ec + 1)])
                                merge_h = sum(row_h[rr:min(rows, er + 1)])
                        except (TypeError, ValueError):
                            pass
                    rect = QRectF(cx, cy, merge_w, merge_h)
                    raw_cb = _color((cell or {}).get("bgcolor"))
                    colored_cell = bool(raw_cb is not None and raw_cb.alpha() > 0 and not _neutral_dark(raw_cb) and raw_cb.saturationF() >= 0.18)
                    if raw_cb is not None and raw_cb.alpha() > 0:
                        cb = pine_harmonize_color(raw_cb, c.ui) if colored_cell else QColor(str(pal.get("panel_alt", "#F8FAFC")))
                        if cb is not None:
                            cb.setAlpha(max(int(raw_cb.alpha()), 210) if colored_cell else 255)
                            p.setPen(Qt.PenStyle.NoPen)
                            p.setBrush(cb)
                            p.drawRect(rect)
                    if border.alpha() > 0:
                        p.setPen(QPen(border, 1.0))
                        p.setBrush(Qt.BrushStyle.NoBrush)
                        p.drawRect(rect)
                    text = str((cell or {}).get("text") or "")
                    if text:
                        f = font_for(cell)
                        p.setFont(f)
                        raw_tc = _color((cell or {}).get("text_color"))
                        if raw_tc is None:
                            tc = QColor(str(pal.get("text", "#1D2633")))
                        elif colored_cell and (raw_tc.saturationF() < 0.25 or raw_tc.valueF() > 0.72):
                            tc = QColor(str(pal.get("chart_bg", "#FFFFFF")))
                        elif raw_tc.saturationF() < 0.18:
                            tc = QColor(str(pal.get("text", "#1D2633") if raw_tc.valueF() > 0.72 else pal.get("text_secondary", "#465365")))
                        else:
                            tc = pine_harmonize_color(raw_tc, c.ui, text=True, alpha=255) or QColor(str(pal.get("text", "#1D2633")))
                        p.setPen(tc)
                        al = str((cell or {}).get("text_halign") or "").lower()
                        flag = Qt.AlignmentFlag.AlignVCenter
                        if "right" in al:
                            flag |= Qt.AlignmentFlag.AlignRight
                        elif "center" in al:
                            flag |= Qt.AlignmentFlag.AlignHCenter
                        else:
                            flag |= Qt.AlignmentFlag.AlignLeft
                        p.drawText(rect.adjusted(5.0, 1.0, -5.0, -1.0), int(flag), text)
                    cx += cw
            if frame.alpha() > 0:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(frame, max(1.0, float(item.get("frame_width") or 1.0))))
                p.drawRoundedRect(QRectF(bx, by, tw, th), 4.0, 4.0)
            p.restore()
        except Exception:
            continue


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def paint_pine_drawings(
    painter: QPainter,
    *,
    chart: Any,
    layout: Dict[str, Any],
    view: Dict[str, Any],
    drawing_sets: Sequence[Dict[str, Any]],
    ui: Optional[Dict[str, Any]] = None,
    layer: str = "all",
) -> None:
    """绘制已启用的 Pine 绘图对象集合；每集合 drawings 见 pine_full 返回结构。

    layer:
      * ``"background"``：仅 bgcolor + 价位矩形填充（蜡烛之下，参考图的无边框半透明区域）；
      * ``"foreground"``：结构线 / plotshape / 纯文字标签 / 矩形内文字 / 表格（蜡烛之上）；
      * ``"all"``：全部（默认，供独立调用/测试）。
    """
    if not drawing_sets or view is None:
        return
    c = _Ctx(painter, chart, layout, view, ui)
    try:
        for ds in drawing_sets:
            if isinstance(ds, dict):
                for h in ds.get("custom_colors") or []:
                    hs = str(h).strip().upper().lstrip("#")[:6]
                    if hs:
                        c.custom_colors.add(hs)
    except Exception:
        pass
    layer = str(layer or "all").lower()
    painter.save()
    try:
        if layer in ("background", "all"):
            # 1) 逐 bar 背景色（半透明；默认 showTrendBg=false）
            for ds in drawing_sets:
                dw = ds.get("drawings") if isinstance(ds, dict) else None
                if isinstance(dw, dict):
                    _paint_bgcolor(c, dw.get("bgcolor") or [])
            # 2) 价位矩形填充/边框（无边框 → 仅半透明填充，置于蜡烛之下）
            for ds in drawing_sets:
                dw = ds.get("drawings") if isinstance(ds, dict) else None
                if isinstance(dw, dict):
                    _paint_boxes(c, dw.get("boxes") or [])
        if layer in ("foreground", "all"):
            # 3) 结构线 / 水平线
            for ds in drawing_sets:
                dw = ds.get("drawings") if isinstance(ds, dict) else None
                if isinstance(dw, dict):
                    _paint_lines(c, dw.get("lines") or [])
            # 4) plotshape 标记（分形等）
            for ds in drawing_sets:
                dw = ds.get("drawings") if isinstance(ds, dict) else None
                if isinstance(dw, dict):
                    _paint_plotshapes(c, dw.get("plotshapes") or [])
            # 5) 文本标签（HH/HL/BMS/Range 标注等；color=na → 纯文字无框无底）
            for ds in drawing_sets:
                dw = ds.get("drawings") if isinstance(ds, dict) else None
                if isinstance(dw, dict):
                    _paint_labels(c, dw.get("labels") or [])
            # 5b) 矩形内文字（Demand OB / FVG 等；画在蜡烛之上）
            for ds in drawing_sets:
                dw = ds.get("drawings") if isinstance(ds, dict) else None
                if isinstance(dw, dict):
                    _paint_box_texts(c, dw.get("boxes") or [])
            # 6) 仪表盘 / 词汇表表格
            for ds in drawing_sets:
                dw = ds.get("drawings") if isinstance(ds, dict) else None
                if isinstance(dw, dict):
                    _paint_tables(c, dw.get("tables") or [], placements=layout.get("pine_table_placements"))
    except Exception:
        pass
    finally:
        painter.restore()
