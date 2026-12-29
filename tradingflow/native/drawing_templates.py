"""Drawing-template persistence and built-in chart layouts.

User templates live under ``ui.chart.drawing_templates``.  Built-ins use relative
anchors (bar offset + price fraction) and are materialised against the current
chart window when loaded, so they are useful on any symbol/timeframe.
"""
from __future__ import annotations

import copy
import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .chart_drawings import Drawing, DrawingPoint, DrawingStyle, normalize_drawings


def new_template_id() -> str:
    return "tpl_" + uuid.uuid4().hex


@dataclass
class DrawingTemplate:
    name: str
    drawings: List[Drawing] = field(default_factory=list)
    id: str = field(default_factory=new_template_id)
    description: str = ""
    builtin: bool = False
    relative: bool = False
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        self.name = str(self.name or "").strip()
        if not self.name:
            raise ValueError("template name is required")
        self.id = str(self.id or new_template_id()).strip() or new_template_id()
        self.drawings = normalize_drawings(list(self.drawings or []))
        self.description = str(self.description or "")
        self.builtin = bool(self.builtin)
        self.relative = bool(self.relative)
        try:
            created = float(self.created_at)
        except (TypeError, ValueError, OverflowError):
            created = time.time()
        self.created_at = created if math.isfinite(created) else time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "builtin": self.builtin,
            "relative": self.relative,
            "created_at": float(self.created_at),
            "drawings": [item.to_dict() for item in self.drawings],
        }

    def to_json(self) -> str:
        import json
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_dict(cls, raw: Any) -> "DrawingTemplate":
        if isinstance(raw, cls):
            return copy.deepcopy(raw)
        if not isinstance(raw, dict):
            raise ValueError("template must be an object")
        drawings = normalize_drawings(raw.get("drawings", []))
        return cls(
            name=raw.get("name", raw.get("title", "")),
            drawings=drawings,
            id=raw.get("id") or new_template_id(),
            description=raw.get("description", ""),
            builtin=raw.get("builtin", False),
            relative=raw.get("relative", False),
            created_at=raw.get("created_at", time.time()),
        )

    @classmethod
    def from_json(cls, text: str) -> "DrawingTemplate":
        import json
        return cls.from_dict(json.loads(text))

    def instantiate(
        self,
        *,
        reference_time: float = 0.0,
        timeframe_ms: float = 900_000.0,
        price_low: float = 0.0,
        price_high: float = 1.0,
        preserve_ids: bool = False,
    ) -> List[Drawing]:
        """Clone drawings; relative built-ins become absolute time/price anchors."""
        lo = float(price_low)
        hi = float(price_high)
        if hi <= lo:
            lo, hi = 0.0, 1.0
        tf_ms = float(timeframe_ms) if float(timeframe_ms) > 0.0 else 900_000.0
        out: List[Drawing] = []
        for item in self.drawings:
            drawing = item.clone(new_id=not preserve_ids)
            if self.relative:
                converted = [
                    DrawingPoint(
                        float(reference_time) + point.time * tf_ms,
                        lo + point.price * (hi - lo),
                    )
                    for point in drawing.points
                ]
                drawing = drawing.with_points(converted)
            out.append(drawing)
        return out


def _relative_drawing(
    drawing_id: str,
    kind: str,
    anchors: Sequence[Tuple[float, float]],
    *,
    color: str,
    text: str = "",
    fill_opacity: float = 0.10,
    line_style: str = "solid",
) -> Drawing:
    return Drawing(
        id=drawing_id,
        kind=kind,
        points=[DrawingPoint(bar_offset, fraction) for bar_offset, fraction in anchors],
        style=DrawingStyle(
            color=color,
            fill_color=color,
            fill_opacity=fill_opacity,
            line_style=line_style,
        ),
        text=text,
    ).validate()


def builtin_templates() -> List[DrawingTemplate]:
    """Return fresh built-ins with stable template/drawing ids."""
    return [
        DrawingTemplate(
            id="tpl_builtin_trend_support",
            name="趋势支撑",
            description="趋势线 + 0.5 斐波那契水平位（相对当前窗口）",
            builtin=True,
            relative=True,
            drawings=[
                _relative_drawing("tpl_ts_trend", "trend", [(-14, 0.28), (-2, 0.43)], color="#1F6FD6"),
                _relative_drawing("tpl_ts_horizontal", "horizontal", [(-1, 0.62)], color="#D94A4F", line_style="dashed"),
            ],
        ),
        DrawingTemplate(
            id="tpl_builtin_fib_pullback",
            name="斐波那契回撤",
            description="0 / 0.236 / 0.382 / 0.5 / 0.618 / 0.786 / 1 七档回撤",
            builtin=True,
            relative=True,
            drawings=[
                _relative_drawing("tpl_fib_main", "fib", [(-20, 0.24), (-1, 0.76)], color="#8B5CF6", fill_opacity=0.06),
            ],
        ),
        DrawingTemplate(
            id="tpl_builtin_range_box",
            name="交易区间",
            description="矩形区间 + 可编辑文本框",
            builtin=True,
            relative=True,
            drawings=[
                _relative_drawing("tpl_range_box", "rectangle", [(-16, 0.31), (-3, 0.68)], color="#199C61", fill_opacity=0.08),
                _relative_drawing("tpl_range_text", "text", [(-15, 0.61)], color="#1D2633", text="交易区间\n突破后观察量能", fill_opacity=0.82),
            ],
        ),
        DrawingTemplate(
            id="tpl_builtin_breakout_levels",
            name="突破观察位",
            description="0.2 / 0.5 / 0.8 三条水平观察线",
            builtin=True,
            relative=True,
            drawings=[
                _relative_drawing("tpl_bo_low", "horizontal", [(-1, 0.20)], color="#199C61", line_style="dashed"),
                _relative_drawing("tpl_bo_mid", "horizontal", [(-1, 0.50)], color="#1F6FD6", line_style="dashed"),
                _relative_drawing("tpl_bo_high", "horizontal", [(-1, 0.80)], color="#D94A4F", line_style="dashed"),
            ],
        ),
    ]


def normalize_templates(raw: Any, *, limit: int = 50) -> List[DrawingTemplate]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: List[DrawingTemplate] = []
    seen_ids: set = set()
    seen_names: set = set()
    for item in raw[:max(0, int(limit))]:
        try:
            template = DrawingTemplate.from_dict(item)
        except (TypeError, ValueError, OverflowError):
            continue
        template.builtin = False  # persisted entries are always user templates
        name_key = template.name.casefold()
        if name_key in seen_names:
            continue
        if template.id in seen_ids:
            template.id = new_template_id()
        seen_ids.add(template.id)
        seen_names.add(name_key)
        out.append(template)
    return out


def find_template(templates: Iterable[DrawingTemplate], template_id: str) -> Optional[DrawingTemplate]:
    key = str(template_id or "").strip()
    if not key:
        return None
    current = list(templates)
    for template in current:
        if template.id == key:
            return template
    for template in current:
        if template.name.casefold() == key.casefold():
            return template
    return None


def save_template(
    templates: Iterable[DrawingTemplate],
    name: str,
    drawings: Iterable[Any],
    *,
    description: str = "",
) -> Tuple[List[DrawingTemplate], DrawingTemplate]:
    """Insert/update by case-insensitive name, preserving the template id."""
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("模板名称不能为空")
    out = list(templates)
    normalized = normalize_drawings(list(drawings))
    existing = next((t for t in out if t.name.casefold() == clean_name.casefold()), None)
    if existing is not None:
        existing.drawings = normalized
        existing.description = str(description or "")
        existing.builtin = False
        existing.relative = False
        return out, existing
    template = DrawingTemplate(
        name=clean_name,
        drawings=normalized,
        description=str(description or ""),
        builtin=False,
        relative=False,
    )
    out.append(template)
    return out, template


def delete_template(templates: Iterable[DrawingTemplate], template_id: str) -> Tuple[List[DrawingTemplate], bool]:
    key = str(template_id or "")
    current = list(templates)
    out = [t for t in current if t.id != key and t.name.casefold() != key.casefold()]
    return out, len(out) != len(current)


__all__ = [
    "DrawingTemplate", "builtin_templates", "normalize_templates", "find_template",
    "save_template", "delete_template", "new_template_id",
]
