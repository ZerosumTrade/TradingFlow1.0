"""Serializable chart drawings and symbol-overlay models (V5.5).

The module deliberately has no Qt dependency.  Drawing anchors are stored as
``time`` (epoch milliseconds) + ``price`` so they remain stable while panning,
zooming, reloading data, or round-tripping through ``ui.chart`` JSON.
"""
from __future__ import annotations

import copy
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

FIB_LEVELS: Tuple[float, ...] = (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0)

DRAWING_TOOLS: Tuple[str, ...] = (
    "select", "trend", "horizontal", "rectangle", "ellipse", "fib", "text", "eraser",
)

_KIND_ALIASES = {
    "trend": "trend", "trendline": "trend", "line": "trend",
    "horizontal": "horizontal", "hline": "horizontal", "horizontal_line": "horizontal",
    "rectangle": "rectangle", "rect": "rectangle", "box": "rectangle",
    "ellipse": "ellipse", "oval": "ellipse", "circle": "ellipse",
    "fib": "fib", "fibonacci": "fib", "fib_retracement": "fib", "retracement": "fib",
    "text": "text", "textbox": "text", "text_box": "text", "note": "text",
}
_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def new_drawing_id() -> str:
    return "dw_" + uuid.uuid4().hex


def new_overlay_id() -> str:
    return "ov_" + uuid.uuid4().hex


def _finite(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    number = _finite(value, default)
    return max(float(lo), min(float(hi), float(number)))


def normalize_drawing_kind(value: Any) -> str:
    key = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return _KIND_ALIASES.get(key, key)


def normalize_color(value: Any, fallback: str = "#1F6FD6") -> str:
    if isinstance(value, str):
        text = value.strip()
        if _COLOR_RE.match(text):
            if len(text) == 4:
                return "#" + "".join(ch * 2 for ch in text[1:])
            return text.upper()
    return fallback.upper()


def normalize_overlay_mode(value: Any) -> str:
    key = str(value or "normalized").strip().lower()
    if key in ("independent", "price", "separate", "own_axis"):
        return "independent"
    return "normalized"


@dataclass
class DrawingPoint:
    time: float
    price: float

    def __post_init__(self) -> None:
        t = _finite(self.time)
        p = _finite(self.price)
        if t is None or p is None:
            raise ValueError("drawing anchor requires finite time and price")
        self.time = float(t)
        self.price = float(p)

    def to_dict(self) -> Dict[str, float]:
        return {"time": float(self.time), "price": float(self.price)}

    @classmethod
    def from_dict(cls, raw: Any) -> "DrawingPoint":
        if isinstance(raw, cls):
            return cls(raw.time, raw.price)
        if isinstance(raw, (list, tuple)) and len(raw) >= 2:
            return cls(raw[0], raw[1])
        if not isinstance(raw, dict):
            raise ValueError("drawing anchor must be an object or [time, price]")
        t = raw.get("time", raw.get("time_ms", raw.get("t")))
        p = raw.get("price", raw.get("p"))
        return cls(t, p)


@dataclass
class DrawingStyle:
    color: str = "#1F6FD6"
    width: float = 1.5
    opacity: float = 1.0
    fill_color: str = "#1F6FD6"
    fill_opacity: float = 0.10
    line_style: str = "solid"

    def __post_init__(self) -> None:
        self.color = normalize_color(self.color)
        self.fill_color = normalize_color(self.fill_color, self.color)
        self.width = _clamp(self.width, 0.5, 12.0, 1.5)
        self.opacity = _clamp(self.opacity, 0.0, 1.0, 1.0)
        self.fill_opacity = _clamp(self.fill_opacity, 0.0, 1.0, 0.10)
        ls = str(self.line_style or "solid").strip().lower()
        self.line_style = ls if ls in ("solid", "dashed", "dotted") else "solid"

    @property
    def alpha(self) -> float:
        """Compatibility alias used by a few callers/tests."""
        return self.opacity

    @alpha.setter
    def alpha(self, value: Any) -> None:
        self.opacity = _clamp(value, 0.0, 1.0, 1.0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "color": self.color,
            "width": float(self.width),
            "opacity": float(self.opacity),
            "fill_color": self.fill_color,
            "fill_opacity": float(self.fill_opacity),
            "line_style": self.line_style,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "DrawingStyle":
        if isinstance(raw, cls):
            return copy.deepcopy(raw)
        data = raw if isinstance(raw, dict) else {}
        return cls(
            color=data.get("color", "#1F6FD6"),
            width=data.get("width", data.get("line_width", 1.5)),
            opacity=data.get("opacity", data.get("alpha", 1.0)),
            fill_color=data.get("fill_color", data.get("color", "#1F6FD6")),
            fill_opacity=data.get("fill_opacity", 0.10),
            line_style=data.get("line_style", "solid"),
        )


@dataclass
class Drawing:
    kind: str
    points: List[DrawingPoint] = field(default_factory=list)
    id: str = field(default_factory=new_drawing_id)
    style: DrawingStyle = field(default_factory=DrawingStyle)
    text: str = ""
    enabled: bool = True
    locked: bool = False
    created_at: float = field(default_factory=time.time)
    z_index: int = 0
    snap_anchor: Optional[str] = None

    def __post_init__(self) -> None:
        self.kind = normalize_drawing_kind(self.kind)
        if not self.kind:
            raise ValueError("drawing kind is required")
        self.id = str(self.id or new_drawing_id()).strip() or new_drawing_id()
        self.points = [
            DrawingPoint(p.time, p.price) if isinstance(p, DrawingPoint) else DrawingPoint.from_dict(p)
            for p in (self.points or [])
        ]
        self.style = copy.deepcopy(self.style) if isinstance(self.style, DrawingStyle) else DrawingStyle.from_dict(self.style)
        self.text = str(self.text or "")
        self.enabled = bool(self.enabled)
        self.locked = bool(self.locked)
        if self.snap_anchor is not None:
            self.snap_anchor = str(self.snap_anchor).strip().lower()
            if self.snap_anchor not in ("open", "close", "high", "low"):
                self.snap_anchor = None
        created = _finite(self.created_at, time.time())
        self.created_at = float(created if created is not None else time.time())
        try:
            self.z_index = int(self.z_index)
        except (TypeError, ValueError, OverflowError):
            self.z_index = 0

    @property
    def type(self) -> str:
        return self.kind

    def validate(self) -> "Drawing":
        expected = 1 if self.kind in ("horizontal", "text") else 2
        if self.kind not in ("trend", "horizontal", "rectangle", "ellipse", "fib", "text"):
            raise ValueError("unsupported drawing kind: %s" % self.kind)
        if len(self.points) != expected:
            raise ValueError("%s drawing requires %d anchor(s)" % (self.kind, expected))
        return self

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "points": [p.to_dict() for p in self.points],
            "style": self.style.to_dict(),
            "text": self.text,
            "enabled": self.enabled,
            "locked": self.locked,
            "created_at": float(self.created_at),
            "z_index": int(self.z_index),
            "snap_anchor": self.snap_anchor,
        }

    def to_json(self) -> str:
        import json
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_dict(cls, raw: Any) -> "Drawing":
        if isinstance(raw, cls):
            return copy.deepcopy(raw).validate()
        if not isinstance(raw, dict):
            raise ValueError("drawing must be an object")
        kind = raw.get("kind", raw.get("type"))
        points_raw = raw.get("points", raw.get("anchors", []))
        if isinstance(points_raw, dict):
            points_raw = [points_raw]
        if not isinstance(points_raw, (list, tuple)):
            raise ValueError("drawing points must be a list")
        points = [DrawingPoint.from_dict(p) for p in points_raw]
        style_raw = raw.get("style")
        if not isinstance(style_raw, dict):
            style_raw = {k: raw[k] for k in ("color", "width", "line_width", "opacity", "alpha", "fill_color", "fill_opacity", "line_style") if k in raw}
        return cls(
            kind=kind,
            points=points,
            id=raw.get("id") or new_drawing_id(),
            style=DrawingStyle.from_dict(style_raw),
            text=raw.get("text", ""),
            enabled=raw.get("enabled", True),
            locked=raw.get("locked", False),
            created_at=raw.get("created_at", time.time()),
            z_index=raw.get("z_index", 0),
            snap_anchor=raw.get("snap_anchor"),
        ).validate()

    @classmethod
    def from_json(cls, text: str) -> "Drawing":
        import json
        return cls.from_dict(json.loads(text))

    def clone(self, *, new_id: bool = False) -> "Drawing":
        cloned = copy.deepcopy(self)
        if new_id:
            cloned.id = new_drawing_id()
        return cloned

    def translated(self, delta_time: float, delta_price: float, *, new_id: bool = False) -> "Drawing":
        out = self.clone(new_id=new_id)
        dt = _finite(delta_time, 0.0)
        dp = _finite(delta_price, 0.0)
        for point in out.points:
            point.time += float(dt or 0.0)
            point.price += float(dp or 0.0)
        return out

    def with_points(self, points: Sequence[DrawingPoint], *, new_id: bool = False) -> "Drawing":
        out = self.clone(new_id=new_id)
        out.points = [p if isinstance(p, DrawingPoint) else DrawingPoint.from_dict(p) for p in points]
        return out.validate()


def create_drawing(
    kind: Any,
    points: Sequence[Any],
    *,
    style: Any = None,
    text: str = "",
    drawing_id: Optional[str] = None,
    **kwargs: Any,
) -> Drawing:
    """Factory used by mouse handlers and tests; validates anchor count."""
    alias_id = kwargs.pop("id", None)
    if drawing_id is None:
        drawing_id = alias_id
    return Drawing(
        kind=kind,
        points=[p if isinstance(p, DrawingPoint) else DrawingPoint.from_dict(p) for p in points],
        id=drawing_id or new_drawing_id(),
        style=style if isinstance(style, DrawingStyle) else DrawingStyle.from_dict(style),
        text=text,
        **kwargs,
    ).validate()


def normalize_drawings(raw: Any, *, limit: int = 1000) -> List[Drawing]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[Drawing] = []
    seen: set = set()
    for item in raw[:max(0, int(limit))]:
        try:
            drawing = Drawing.from_dict(item)
        except (TypeError, ValueError, OverflowError):
            continue
        if drawing.id in seen:
            drawing.id = new_drawing_id()
        seen.add(drawing.id)
        out.append(drawing)
    return out


class DrawingStore:
    """Small ordered collection with stable ids and a selected object."""

    def __init__(self, drawings: Optional[Iterable[Any]] = None) -> None:
        self._items: List[Drawing] = []
        self._selected_id: Optional[str] = None
        self._revision = 0
        self.replace(drawings or [])

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self):
        return iter(self._items)

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def selected_id(self) -> Optional[str]:
        return self._selected_id

    @property
    def selected(self) -> Optional[Drawing]:
        return self.get(self._selected_id) if self._selected_id else None

    def get(self, drawing_id: Any) -> Optional[Drawing]:
        key = str(drawing_id or "")
        for item in self._items:
            if item.id == key:
                return item
        return None

    def add(self, drawing: Drawing) -> Drawing:
        if not isinstance(drawing, Drawing):
            drawing = Drawing.from_dict(drawing)
        drawing.validate()
        if self.get(drawing.id) is not None:
            drawing.id = new_drawing_id()
        self._items.append(drawing)
        self._selected_id = drawing.id
        self._revision += 1
        return drawing

    def remove(self, drawing_id: Any) -> bool:
        key = str(drawing_id or "")
        before = len(self._items)
        self._items = [item for item in self._items if item.id != key]
        if len(self._items) != before:
            if self._selected_id == key:
                self._selected_id = None
            self._revision += 1
            return True
        return False

    def clear(self) -> None:
        if self._items:
            self._items = []
            self._revision += 1
        self._selected_id = None

    def select(self, drawing_id: Any) -> bool:
        key = str(drawing_id or "") or None
        if key is not None and self.get(key) is None:
            self._selected_id = None
            self._revision += 1
            return False
        if self._selected_id != key:
            self._selected_id = key
            self._revision += 1
            return True
        return False

    def update(self, drawing_id: Any, drawing: Drawing) -> bool:
        key = str(drawing_id or "")
        for index, item in enumerate(self._items):
            if item.id == key:
                drawing.id = key
                drawing.validate()
                self._items[index] = drawing
                self._revision += 1
                return True
        return False

    def replace(self, drawings: Iterable[Any]) -> None:
        normalized = normalize_drawings(list(drawings))
        self._items = normalized
        self._selected_id = normalized[0].id if normalized else None
        self._revision += 1

    def to_list(self) -> List[Dict[str, Any]]:
        return [item.to_dict() for item in self._items]

    def to_json(self) -> str:
        import json
        return json.dumps(self.to_list(), ensure_ascii=False, separators=(",", ":"))


@dataclass
class SymbolOverlay:
    symbol: str
    timeframe: str
    id: str = field(default_factory=new_overlay_id)
    mode: str = "normalized"
    enabled: bool = True
    color: str = "#8B5CF6"
    width: float = 1.6
    opacity: float = 0.95

    def __post_init__(self) -> None:
        self.symbol = str(self.symbol or "").strip().upper()
        self.timeframe = str(self.timeframe or "").strip().lower()
        if not self.symbol:
            raise ValueError("overlay symbol is required")
        if not self.timeframe:
            raise ValueError("overlay timeframe is required")
        self.id = str(self.id or new_overlay_id()).strip() or new_overlay_id()
        self.mode = normalize_overlay_mode(self.mode)
        self.enabled = bool(self.enabled)
        self.color = normalize_color(self.color, "#8B5CF6")
        self.width = _clamp(self.width, 0.5, 8.0, 1.6)
        self.opacity = _clamp(self.opacity, 0.0, 1.0, 0.95)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "mode": self.mode,
            "enabled": self.enabled,
            "color": self.color,
            "width": float(self.width),
            "opacity": float(self.opacity),
        }

    def to_json(self) -> str:
        import json
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_dict(cls, raw: Any) -> "SymbolOverlay":
        if isinstance(raw, cls):
            return copy.deepcopy(raw)
        if not isinstance(raw, dict):
            raise ValueError("overlay must be an object")
        return cls(
            symbol=raw.get("symbol", ""),
            timeframe=raw.get("timeframe", raw.get("tf", "")),
            id=raw.get("id") or new_overlay_id(),
            mode=raw.get("mode", "normalized"),
            enabled=raw.get("enabled", True),
            color=raw.get("color", "#8B5CF6"),
            width=raw.get("width", 1.6),
            opacity=raw.get("opacity", raw.get("alpha", 0.95)),
        )

    @classmethod
    def from_json(cls, text: str) -> "SymbolOverlay":
        import json
        return cls.from_dict(json.loads(text))

    def clone(self, *, new_id: bool = False) -> "SymbolOverlay":
        out = copy.deepcopy(self)
        if new_id:
            out.id = new_overlay_id()
        return out


# Descriptive aliases for external callers.
OverlaySpec = SymbolOverlay
OverlayMode = str


def normalize_overlays(raw: Any, *, limit: int = 8) -> List[SymbolOverlay]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[SymbolOverlay] = []
    seen_ids: set = set()
    seen_keys: set = set()
    for item in raw[:max(0, int(limit))]:
        try:
            overlay = SymbolOverlay.from_dict(item)
        except (TypeError, ValueError, OverflowError):
            continue
        key = (overlay.symbol, overlay.timeframe)
        if key in seen_keys:
            continue
        if overlay.id in seen_ids:
            overlay.id = new_overlay_id()
        seen_ids.add(overlay.id)
        seen_keys.add(key)
        out.append(overlay)
    return out


@dataclass(frozen=True)
class NormalizedPoint:
    time: float
    value: float


def normalize_bars(bars: Sequence[Dict[str, Any]], base_price: Any = None) -> List[NormalizedPoint]:
    """Return close-price percentage change relative to the first valid close.

    ``base_price`` may be supplied by callers that want a fixed comparison base.
    Invalid/non-finite rows are skipped and never leak NaN into JSON or painting.
    """
    base = _finite(base_price)
    out: List[NormalizedPoint] = []
    for bar in bars or []:
        if not isinstance(bar, dict):
            continue
        t = _finite(bar.get("time", bar.get("t")))
        close = _finite(bar.get("close", bar.get("c")))
        if t is None or close is None or close <= 0.0:
            continue
        if base is None or base <= 0.0:
            base = close
        out.append(NormalizedPoint(float(t), (float(close) / float(base) - 1.0) * 100.0))
    return out


def series_values(bars: Sequence[Dict[str, Any]], mode: Any = "normalized") -> List[NormalizedPoint]:
    if normalize_overlay_mode(mode) == "independent":
        out: List[NormalizedPoint] = []
        for bar in bars or []:
            if not isinstance(bar, dict):
                continue
            t = _finite(bar.get("time", bar.get("t")))
            value = _finite(bar.get("close", bar.get("c")))
            if t is not None and value is not None:
                out.append(NormalizedPoint(float(t), float(value)))
        return out
    return normalize_bars(bars)


def distance_to_segment(x: float, y: float, x0: float, y0: float, x1: float, y1: float) -> float:
    dx = float(x1) - float(x0)
    dy = float(y1) - float(y0)
    if abs(dx) + abs(dy) < 1e-12:
        return math.hypot(float(x) - float(x0), float(y) - float(y0))
    t = ((float(x) - float(x0)) * dx + (float(y) - float(y0)) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(float(x) - (float(x0) + t * dx), float(y) - (float(y0) + t * dy))


def drawing_hit_test(
    drawing: Drawing,
    points: Sequence[Tuple[float, float]],
    x: float,
    y: float,
    *,
    tolerance: float = 7.0,
    text_size: Optional[Tuple[float, float]] = None,
    plot_bounds: Optional[Tuple[float, float, float, float]] = None,
) -> float:
    """Distance in logical pixels; 0 means inside/hit.  Used by select/eraser."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if not pts:
        return float("inf")
    fx, fy = float(x), float(y)
    tol = max(1.0, float(tolerance))
    if drawing.kind == "text":
        w, h = text_size or (max(80.0, min(260.0, 28.0 + len(drawing.text) * 7.0)), 30.0)
        x0, y0 = pts[0]
        inside = x0 - tol <= fx <= x0 + w + tol and y0 - tol <= fy <= y0 + h + tol
        return 0.0 if inside else min(
            distance_to_segment(fx, fy, x0, y0, x0 + w, y0),
            distance_to_segment(fx, fy, x0 + w, y0, x0 + w, y0 + h),
            distance_to_segment(fx, fy, x0 + w, y0 + h, x0, y0 + h),
            distance_to_segment(fx, fy, x0, y0 + h, x0, y0),
        )
    if drawing.kind == "horizontal":
        px, py = pts[0]
        x0, x1 = px - 1e6, px + 1e6
        if plot_bounds:
            x0, x1 = float(plot_bounds[0]), float(plot_bounds[2])
        return distance_to_segment(fx, fy, x0, py, x1, py)
    if len(pts) < 2:
        return math.hypot(fx - pts[0][0], fy - pts[0][1])
    x0, y0 = pts[0]
    x1, y1 = pts[1]
    if drawing.kind == "trend":
        return distance_to_segment(fx, fy, x0, y0, x1, y1)
    left, right = sorted((x0, x1))
    top, bottom = sorted((y0, y1))
    if drawing.kind == "rectangle":
        if left - tol <= fx <= right + tol and top - tol <= fy <= bottom + tol:
            return 0.0
        return min(
            distance_to_segment(fx, fy, left, top, right, top),
            distance_to_segment(fx, fy, right, top, right, bottom),
            distance_to_segment(fx, fy, right, bottom, left, bottom),
            distance_to_segment(fx, fy, left, bottom, left, top),
        )
    if drawing.kind == "ellipse":
        cx, cy = (left + right) / 2.0, (top + bottom) / 2.0
        rx, ry = max(1e-9, (right - left) / 2.0), max(1e-9, (bottom - top) / 2.0)
        radius = math.hypot((fx - cx) / rx, (fy - cy) / ry)
        if radius <= 1.0 + tol / max(1.0, min(rx, ry)):
            return 0.0
        return (radius - 1.0) * min(rx, ry)
    if drawing.kind == "fib":
        best = float("inf")
        for level in FIB_LEVELS:
            ly = y0 + (y1 - y0) * level
            best = min(best, distance_to_segment(fx, fy, left, ly, right, ly))
        return best
    return distance_to_segment(fx, fy, x0, y0, x1, y1)


def drawing_handle_hits(
    points: Sequence[Tuple[float, float]], x: float, y: float, *, tolerance: float = 8.0
) -> List[int]:
    hits: List[int] = []
    for index, (px, py) in enumerate(points):
        if math.hypot(float(x) - float(px), float(y) - float(py)) <= max(2.0, float(tolerance)):
            hits.append(index)
    return hits


__all__ = [
    "FIB_LEVELS", "DRAWING_TOOLS", "Drawing", "DrawingPoint", "DrawingStyle", "DrawingStore",
    "SymbolOverlay", "OverlaySpec", "NormalizedPoint", "create_drawing", "normalize_drawings",
    "normalize_overlays", "normalize_bars", "series_values", "distance_to_segment",
    "drawing_hit_test", "drawing_handle_hits", "new_drawing_id", "new_overlay_id",
    "DrawingObject", "ChartDrawing", "DrawingManager", "OverlaySymbol", "normalize_series",
]

# Compatibility aliases for integrations that use more explicit model names.
DrawingObject = Drawing
ChartDrawing = Drawing
DrawingManager = DrawingStore
OverlaySymbol = SymbolOverlay
normalize_series = normalize_bars
