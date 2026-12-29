"""MT5 Light 原生界面主题：白色画布、浅灰虚线网格、经典交易终端配色。

颜色来自 ``<data_dir>/config/ui.json`` 的 ``theme`` 块（可外部修改、热重启生效）；
这里提供一份与 MT5 风格一致的默认配色与全局 QSS。所有 Qt 控件使用同一套字体与边距。
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication

# MT5 Light：白底 + 浅灰工具栏 + 蓝色强调 + 绿涨红跌
MT5_LIGHT: Dict[str, Any] = {
    "name": "MT5 Light",
    "bg": "#EDF0F4",
    "window": "#F4F6F8",
    "panel": "#FFFFFF",
    "panel_alt": "#F8FAFC",
    "toolbar": "#F2F4F7",
    "toolbar_border": "#C8D0DA",
    "border": "#C7D0DB",
    "border_light": "#E1E6EC",
    "text": "#1D2633",
    "text_secondary": "#465365",
    "muted": "#7B8797",
    "accent": "#1F6FD6",
    "accent_hover": "#185FBA",
    "accent_soft": "#E4EFFF",
    "up": "#199C61",
    "down": "#D94A4F",
    "up_soft": "#E8F6EF",
    "down_soft": "#FDECEC",
    "warning": "#BE7A12",
    "chart_bg": "#FFFFFF",
    "chart_grid": "#D2D8E0",
    "chart_axis": "#697588",
    "chart_text": "#283240",
    "chart_crosshair": "#7D8899",
    "chart_last_price": "#1F6FD6",
    "ma_colors": ["#1F6FD6", "#D98A1C", "#8C5BD6"],
    "volume_up": "#7BC8A4",
    "volume_down": "#E99A9D",
    "selection": "#D8E9FF",
    "hover": "#F0F6FD",
    "buy": "#159957",
    "sell": "#D94B4B",
    "font_ui": "Microsoft YaHei UI",
    "font_mono": "Bahnschrift",
}


def palette(ui: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """合并 ui.json 的主题覆盖到 MT5 Light 默认色板。"""
    out = dict(MT5_LIGHT)
    try:
        theme = (ui or {}).get("theme") if isinstance(ui, dict) else None
        if isinstance(theme, dict):
            for key, value in theme.items():
                if value is not None:
                    out[key] = value
    except Exception:
        pass
    return out


def color(name: str, ui: Optional[Dict[str, Any]] = None) -> str:
    return str(palette(ui).get(name, "#000000"))


def qcolor(name: str, ui: Optional[Dict[str, Any]] = None, alpha: Optional[int] = None) -> QColor:
    c = QColor(color(name, ui))
    if alpha is not None:
        c.setAlpha(max(0, min(255, int(alpha))))
    return c


def font(size: int = 10, bold: bool = False, mono: bool = False, ui: Optional[Dict[str, Any]] = None) -> QFont:
    """统一的 UI / 数字字体。mono 用于价格、数量、时间。"""
    p = palette(ui)
    family = str(p.get("font_mono") if mono else p.get("font_ui"))
    f = QFont(family)
    f.setPixelSize(max(8, int(size)))
    f.setBold(bool(bold))
    if mono:
        f.setStyleHint(QFont.StyleHint.Monospace)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.15)
    return f


def build_stylesheet(ui: Optional[Dict[str, Any]] = None) -> str:
    p = palette(ui)
    return """
/* ───────── TradingFlow · MT5 Light ───────── */
* { outline: 0; }
QWidget { color: %(text)s; font-family: "%(font_ui)s"; font-size: 12px; }
QMainWindow, QDialog { background: %(bg)s; }
QToolTip { background: #FFFFE1; color: #1D2633; border: 1px solid #B9C2CE; padding: 4px 6px; font-size: 11px; }

QFrame[panel="true"] { background: %(panel)s; border: 1px solid %(border)s; border-radius: 3px; }
QFrame[role="toolbar"] { background: %(toolbar)s; border: none; border-bottom: 1px solid %(toolbar_border)s; }
QFrame[role="topbar"] { background: #FFFFFF; border: none; border-bottom: 1px solid %(toolbar_border)s; }
QFrame[role="card"] { background: %(panel_alt)s; border: 1px solid %(border_light)s; border-radius: 3px; }
QFrame[role="separator"] { background: %(border_light)s; border: none; max-height: 1px; min-height: 1px; }
QFrame[role="vsep"] { background: %(border_light)s; border: none; max-width: 1px; min-width: 1px; }
QFrame[role="section-head"] { background: %(panel_alt)s; border: none; border-bottom: 1px solid %(border_light)s; }
QFrame[role="pill"] { background: #EEF2F6; border: 1px solid %(border_light)s; border-radius: 9px; }

QLabel { background: transparent; border: none; }
QLabel[role="h1"] { font-size: 18px; font-weight: 700; color: %(text)s; }
QLabel[role="h2"] { font-size: 14px; font-weight: 700; color: %(text)s; }
QLabel[role="eyebrow"] { font-size: 9px; font-weight: 700; color: %(muted)s; letter-spacing: 1px; }
QLabel[role="muted"] { color: %(muted)s; }
QLabel[role="secondary"] { color: %(text_secondary)s; }
QLabel[role="up"] { color: %(up)s; }
QLabel[role="down"] { color: %(down)s; }
QLabel[role="accent"] { color: %(accent)s; font-weight: 600; }
QLabel[role="warn"] { color: %(warning)s; }
QLabel[role="mono"], QLabel[role="price"] { font-family: "%(font_mono)s"; }
QLabel[role="big"] { font-family: "%(font_mono)s"; font-size: 22px; font-weight: 700; color: %(text)s; }
QLabel[role="mid"] { font-family: "%(font_mono)s"; font-size: 14px; font-weight: 600; color: %(text)s; }
QLabel[role="badge"] { background: #EEF2F6; border: 1px solid %(border_light)s; border-radius: 3px; padding: 2px 6px; font-size: 10px; color: %(text_secondary)s; }
QLabel[role="badge-blue"] { background: %(accent_soft)s; border: 1px solid #B9D4F8; border-radius: 3px; padding: 2px 6px; font-size: 10px; color: %(accent)s; font-weight: 600; }
QLabel[role="badge-green"] { background: %(up_soft)s; border: 1px solid #B7E2CC; border-radius: 3px; padding: 2px 6px; font-size: 10px; color: %(up)s; font-weight: 600; }
QLabel[role="badge-red"] { background: %(down_soft)s; border: 1px solid #F1C2C4; border-radius: 3px; padding: 2px 6px; font-size: 10px; color: %(down)s; font-weight: 600; }
QLabel[role="badge-warn"] { background: #FFF4DE; border: 1px solid #EBD3A2; border-radius: 3px; padding: 2px 6px; font-size: 10px; color: %(warning)s; font-weight: 600; }

QPushButton { background: #FFFFFF; color: %(text)s; border: 1px solid #BFC8D4; border-radius: 3px; padding: 5px 11px; min-height: 20px; }
QPushButton:hover { background: %(hover)s; border-color: %(accent)s; }
QPushButton:pressed { background: #DDE9F8; }
QPushButton:disabled { color: #A6AFBB; background: #F4F6F8; border-color: #DCE2E9; }
QPushButton:focus { border-color: %(accent)s; }
QPushButton[variant="primary"] { background: %(accent)s; color: #FFFFFF; border: 1px solid %(accent)s; font-weight: 600; }
QPushButton[variant="primary"]:hover { background: %(accent_hover)s; border-color: %(accent_hover)s; }
QPushButton[variant="buy"] { background: %(buy)s; color: #FFFFFF; border: 1px solid %(buy)s; font-weight: 700; }
QPushButton[variant="buy"]:hover { background: #12844B; }
QPushButton[variant="sell"] { background: %(sell)s; color: #FFFFFF; border: 1px solid %(sell)s; font-weight: 700; }
QPushButton[variant="sell"]:hover { background: #BF3F3F; }
QPushButton[variant="danger"] { color: %(down)s; border-color: #E2B9BB; background: #FFF8F8; }
QPushButton[variant="danger"]:hover { background: %(down_soft)s; }
QPushButton[variant="ghost"] { background: transparent; border-color: transparent; color: %(text_secondary)s; }
QPushButton[variant="ghost"]:hover { background: %(hover)s; color: %(accent)s; }
QPushButton[variant="link"] { background: transparent; border: none; color: %(accent)s; padding: 2px 4px; text-decoration: underline; }
QPushButton[variant="tool"] { background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 4px 8px; color: %(text_secondary)s; }
QPushButton[variant="tool"]:hover { background: %(hover)s; border-color: %(border_light)s; color: %(accent)s; }
QPushButton[variant="tool"]:checked { background: %(accent_soft)s; border-color: #B9D4F8; color: %(accent)s; font-weight: 600; }
QPushButton[variant="segment"] { background: #FFFFFF; border: 1px solid #C3CCD7; border-radius: 0; padding: 4px 10px; min-height: 18px; }
QPushButton[variant="segment"]:checked { background: %(accent)s; color: #FFFFFF; border-color: %(accent)s; font-weight: 600; }
QPushButton[variant="segment"]:hover:!checked { background: %(hover)s; }
QPushButton[variant="tab"] { background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 6px 12px; color: %(text_secondary)s; }
QPushButton[variant="tab"]:hover { color: %(accent)s; background: %(hover)s; }
QPushButton[variant="tab"]:checked { color: %(accent)s; border-bottom: 2px solid %(accent)s; font-weight: 700; }
QPushButton[variant="row"] { background: transparent; border: none; border-bottom: 1px solid %(border_light)s; border-radius: 0; padding: 7px 9px; text-align: left; }
QPushButton[variant="row"]:hover { background: %(hover)s; }
QPushButton[variant="star"] { background: transparent; border: none; color: #B3BDC9; padding: 1px 4px; font-size: 14px; }
QPushButton[variant="star"]:hover { color: #D99A1A; }
QPushButton[variant="star"]:checked { color: #D99A1A; }
QPushButton[variant="close-btn"] { background: transparent; border: none; color: %(muted)s; font-weight: 700; padding: 2px 5px; }
QPushButton[variant="close-btn"]:hover { color: %(down)s; background: %(down_soft)s; }
QPushButton[variant="arm"] { background: #FFFFFF; color: %(text)s; border: 1px solid #BFC8D4; padding: 5px 10px; font-weight: 600; }
QPushButton[variant="arm"]:checked { background: #D94A4F; color: #FFFFFF; border-color: #D94A4F; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
  background: #FFFFFF; border: 1px solid #BFC8D4; border-radius: 3px; padding: 4px 6px; min-height: 20px;
  selection-background-color: %(accent)s; selection-color: #FFFFFF;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border: 1px solid %(accent)s; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled { background: #F4F6F8; color: #9AA5B2; }
QLineEdit[error="true"] { border: 1px solid %(down)s; background: #FFF8F8; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox::down-arrow { image: none; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid #657184; margin-right: 7px; }
QComboBox QAbstractItemView { background: #FFFFFF; border: 1px solid #BFC8D4; selection-background-color: %(accent_soft)s; selection-color: %(text)s; outline: 0; padding: 2px; }
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button { width: 15px; background: #F5F7F9; border: none; border-left: 1px solid %(border_light)s; }

QCheckBox { spacing: 6px; color: %(text)s; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #AEB9C7; border-radius: 2px; background: #FFFFFF; }
QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s; image: none; }
QCheckBox::indicator:hover { border-color: %(accent)s; }
QRadioButton { spacing: 6px; }

QTabWidget::pane { border: none; background: %(panel)s; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: %(text_secondary)s; border: none; border-bottom: 2px solid transparent; padding: 7px 13px; margin-right: 2px; }
QTabBar::tab:hover { color: %(accent)s; background: %(hover)s; }
QTabBar::tab:selected { color: %(accent)s; border-bottom: 2px solid %(accent)s; font-weight: 700; }

QTableWidget, QTableView { background: #FFFFFF; alternate-background-color: #F8FAFC; border: 1px solid %(border_light)s; gridline-color: transparent; selection-background-color: %(selection)s; selection-color: %(text)s; outline: 0; }
QTableWidget::item, QTableView::item { padding: 3px 6px; border: none; }
QTableWidget::item:selected, QTableView::item:selected { background: %(selection)s; color: %(text)s; }
QHeaderView::section { background: #F0F3F6; color: %(text_secondary)s; border: none; border-bottom: 1px solid %(border)s; border-right: 1px solid %(border_light)s; padding: 5px 7px; font-weight: 600; font-size: 11px; }
QTableCornerButton::section { background: #F0F3F6; border: none; border-bottom: 1px solid %(border)s; }

QPlainTextEdit, QTextEdit { background: #FFFFFF; border: 1px solid %(border_light)s; border-radius: 3px; selection-background-color: %(accent)s; selection-color: #FFFFFF; font-family: "%(font_mono)s"; font-size: 11px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: #F1F4F7; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #C2CCD8; min-height: 26px; border-radius: 4px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: #A8B5C4; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #F1F4F7; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: #C2CCD8; min-width: 26px; border-radius: 4px; margin: 2px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QSplitter::handle { background: %(bg)s; }
QSplitter::handle:hover { background: #C9DCF5; }
QMdiArea { background: %(bg)s; }
QMenu { background: #FFFFFF; border: 1px solid #BFC8D4; padding: 4px; }
QMenu::item { padding: 5px 24px 5px 10px; border-radius: 2px; }
QMenu::item:selected { background: %(accent_soft)s; color: %(text)s; }
QProgressBar { background: #E8EDF2; border: none; border-radius: 2px; height: 4px; text-align: center; color: transparent; }
QProgressBar::chunk { background: %(accent)s; border-radius: 2px; }
QGroupBox { border: 1px solid %(border_light)s; border-radius: 3px; margin-top: 10px; padding-top: 8px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: %(text_secondary)s; }

QFrame[role="footer"] { background: %(toolbar)s; border-top: 1px solid %(toolbar_border)s; }
QFrame[role="acct"] { background: %(panel_alt)s; border-bottom: 1px solid %(border_light)s; }
QFrame[role="ticket"] { background: %(panel)s; }
QFrame[role="badge-box"] { background: %(accent_soft)s; border: 1px solid #B9D4F8; border-radius: 3px; }
""" % p


def apply_app_theme(app: QApplication, ui: Optional[Dict[str, Any]] = None) -> None:
    """应用 Fusion 风格 + MT5 Light 调色板/QSS（启动时调用一次）。"""
    try:
        app.setStyle("Fusion")
    except Exception:
        pass
    try:
        app.setFont(font(12, ui=ui))
    except Exception:
        pass
    app.setStyleSheet(build_stylesheet(ui))


__all__ = ["MT5_LIGHT", "palette", "color", "qcolor", "font", "build_stylesheet", "apply_app_theme"]
