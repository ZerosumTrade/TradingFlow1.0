"""Pure helpers extracted from order_panel.py.

Kept free of order_panel imports so LeveragePopup and OrderPanel can both use
them without a circular dependency.
"""
from __future__ import annotations

from typing import Any, List

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QLabel

from .widgets import to_float


def _decimals_for_step(step: float) -> int:
    step = abs(float(step or 0.01))
    for d in range(0, 7):
        scaled = step * (10 ** d)
        if abs(scaled - round(scaled)) < 1e-6:
            return d
    return 3


def _lev_text(v: Any) -> str:
    """杠杆数字显示：整数省略小数（3× / 100×），非整数保留（2.5×）。"""
    f = to_float(v)
    if f is None or f <= 0:
        return "—"
    if abs(f - round(f)) < 1e-6:
        return str(int(round(f)))
    return ("%g" % round(f, 2))


def _set_elided(label: QLabel, text: Any) -> None:
    value = str(text or "")
    label.setProperty("fullText", value)
    width = label.width()
    if width < 20:
        width = max(60, label.sizeHint().width())
    try:
        shown = QFontMetrics(label.font()).elidedText(value, Qt.TextElideMode.ElideRight, max(12, width - 2))
    except Exception:
        shown = value
    label.setText(shown)
    label.setToolTip(value)


def _quick_leverages(max_lev: Any) -> List[int]:
    """快捷杠杆：常用档位过滤 ≤max，并确保包含 max。"""
    try:
        mx = int(round(float(max_lev)))
    except Exception:
        mx = 5
    mx = max(1, mx)
    base = [1, 2, 3, 5, 10, 20, 25, 50, 75, 100]
    return sorted({v for v in base if v <= mx} | {mx})


def _lev_sanitize(text: Any) -> str:
    """杠杆设置错误脱敏：不暴露 API Key / 完整 URL / 查询串。"""
    import re

    s = str(text or "")
    s = re.sub(r"https?://[^\s'\"<>，。；、)）]+", "[已隐藏链接]", s)
    s = re.sub(r"(?i)sk-[A-Za-z0-9_\-]{4,}", "sk-***", s)
    s = re.sub(r"(?i)\b(authorization)\s*[:=]\s*(?:Bearer\s+)?[^\s,;，；]+", r"\1=***", s)
    s = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{4,}", "Bearer ***", s)
    s = re.sub(r"(?i)(api[_-]?key|secret|passphrase|token|authorization)\s*[:=]\s*[^\s,;，；]+", r"\1=***", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > 180:
        s = s[:177] + "…"
    return s


_LEVERAGE_NOTE = (
    "调整 OKX 账户杠杆（cross，多空同时生效）；Paper 模拟盘固定 5×，不支持逐标的修改；回测不适用。"
    "修改杠杆需要交易权限的 API Key（只读 Key 会失败）。"
)
