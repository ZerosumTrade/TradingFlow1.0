"""底部 Dock：深度盘口页。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import theme as _theme
from .bridge import run_async
from .dock_strategy_page import _paint_elided
from .widgets import (
    EmptyState,
    display_symbol,
    env_state,
    fmt_num,
    fmt_price,
    fmt_time,
    make_badge,
    make_label,
    palette,
    repolish,
    set_badge,
    shorten,
    to_float,
)


# ===========================================================================
# 深度盘口页
# ===========================================================================
class _RatioBar(QWidget):
    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._bid = 0.0
        self._ask = 0.0
        self.setFixedSize(64, 6)

    def set_values(self, bid: float, ask: float) -> None:
        self._bid = max(0.0, float(bid or 0.0))
        self._ask = max(0.0, float(ask or 0.0))
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = palette(self._ui)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p["border_light"]))
        painter.drawRoundedRect(r, 3, 3)
        total = self._bid + self._ask
        if total > 0:
            w = r.width() * (self._bid / total)
            painter.setBrush(QColor(p["up"]))
            painter.drawRoundedRect(QRectF(r.left(), r.top(), max(2.0, w), r.height()), 3, 3)
            painter.setBrush(QColor(p["down"]))
            painter.drawRoundedRect(QRectF(r.left() + w, r.top(), max(2.0, r.width() - w), r.height()), 3, 3)
        painter.end()


class _DepthRow(QWidget):
    """一档盘口：价格 / 数量 / 累计 + 深度背景条（卖盘右锚定、买盘左锚定）。"""

    ROW_H = 18

    def __init__(self, side: str, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self.side = "ask" if side == "ask" else "bid"
        self._price: Optional[float] = None
        self._size: Optional[float] = None
        self._cum: float = 0.0
        self._max_cum: float = 1.0
        self._prec = 2
        self.setFixedHeight(self.ROW_H)
        self._font_price = _theme.font(10, True, True, self._ui)
        self._font_num = _theme.font(9, False, True, self._ui)

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self._font_price = _theme.font(10, True, True, self._ui)
        self._font_num = _theme.font(9, False, True, self._ui)
        self.update()

    def clear_row(self) -> None:
        self._price = None
        self._size = None
        self._cum = 0.0
        self.update()

    def set_row(self, price: Any, size: Any, cum: float, max_cum: float, prec: int, level: int = 0) -> None:
        self._price = to_float(price)
        self._size = to_float(size)
        self._cum = float(cum or 0.0)
        self._max_cum = max(1e-12, float(max_cum or 1.0))
        self._prec = int(prec)
        if self._price is not None:
            self.setToolTip(
                "%s%d 档 · 价格 %s · 数量 %s · 累计 %s"
                % ("卖" if self.side == "ask" else "买", level, fmt_price(self._price, prec), fmt_num(self._size, 4), fmt_num(self._cum, 4))
            )
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        if self._price is None:
            return
        p = palette(self._ui)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        fill = p.get("ask_fill" if self.side == "ask" else "bid_fill") or (p["down_soft"] if self.side == "ask" else p["up_soft"])
        depth_cfg = self._ui.get("depth") if isinstance(self._ui.get("depth"), dict) else {}
        if self.side == "ask":
            fill = depth_cfg.get("ask_fill") or fill
        else:
            fill = depth_cfg.get("bid_fill") or fill
        frac = max(0.0, min(1.0, self._cum / self._max_cum))
        bar_w = max(0.0, w * frac)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(str(fill)))
        if self.side == "ask":
            painter.drawRect(QRectF(w - bar_w, 1.0, bar_w, h - 2.0))
        else:
            painter.drawRect(QRectF(0.0, 1.0, bar_w, h - 2.0))
        # 文字
        pcolor = p["down"] if self.side == "ask" else p["up"]
        painter.setFont(self._font_price)
        painter.setPen(QColor(pcolor))
        price_text = fmt_price(self._price, self._prec)
        _paint_elided(painter, QRectF(6.0, 0.0, max(12.0, w * 0.42 - 6.0), h), price_text, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft))
        painter.setFont(self._font_num)
        painter.setPen(QColor(p["text_secondary"]))
        size_text = fmt_num(self._size, 4) if (self._size or 0) < 1000 else fmt_num(self._size, 1)
        _paint_elided(painter, QRectF(w * 0.46, 0.0, max(12.0, w * 0.26), h), size_text, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight))
        painter.setPen(QColor(p["muted"]))
        cum_text = fmt_num(self._cum, 2) if self._cum < 10000 else fmt_num(self._cum, 0)
        _paint_elided(painter, QRectF(w * 0.74, 0.0, max(12.0, w * 0.26 - 7.0), h), cum_text, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight))
        painter.end()


class _TradeRow(QWidget):
    ROW_H = 18

    def __init__(self, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._ui = ui or {}
        self._ts: Optional[float] = None
        self._price: Optional[float] = None
        self._size: Optional[float] = None
        self._side = "buy"
        self._prec = 2
        self.setFixedHeight(self.ROW_H)
        self._font = _theme.font(9, False, True, self._ui)
        self._font_bold = _theme.font(9, True, True, self._ui)

    def set_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self._font = _theme.font(9, False, True, self._ui)
        self._font_bold = _theme.font(9, True, True, self._ui)
        self.update()

    def clear_row(self) -> None:
        self._ts = None
        self._price = None
        self._size = None
        self.update()

    def set_row(self, row: Dict[str, Any], prec: int) -> None:
        self._ts = to_float(row.get("ts") or row.get("time_ms") or row.get("time"))
        self._price = to_float(row.get("price"))
        self._size = to_float(row.get("size") or row.get("qty"))
        self._side = "sell" if str(row.get("side") or "").lower() in ("sell", "short", "ask") else "buy"
        self._prec = int(prec)
        if self._price is not None:
            self.setToolTip(
                "%s %s · 价格 %s · 数量 %s"
                % (fmt_time(self._ts), "主动买入" if self._side == "buy" else "主动卖出", fmt_price(self._price, prec), fmt_num(self._size, 4))
            )
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        if self._price is None:
            return
        p = palette(self._ui)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        side_color = p["up"] if self._side == "buy" else p["down"]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(side_color))
        painter.drawEllipse(QRectF(5.0, h / 2.0 - 2.3, 4.6, 4.6))
        painter.setFont(self._font)
        painter.setPen(QColor(p["muted"]))
        _paint_elided(painter, QRectF(15.0, 0.0, 52.0, h), fmt_time(self._ts), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft))
        painter.setFont(self._font_bold)
        painter.setPen(QColor(side_color))
        _paint_elided(painter, QRectF(w * 0.47, 0.0, max(12.0, w * 0.29), h), fmt_price(self._price, self._prec), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight))
        painter.setFont(self._font)
        painter.setPen(QColor(p["text_secondary"]))
        _paint_elided(painter, QRectF(w * 0.76, 0.0, max(12.0, w * 0.24 - 7.0), h), fmt_num(self._size, 3), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight))
        painter.end()


class DepthPage(QWidget):
    """16 档盘口 + 逐笔成交：仅 tab 激活时由 DockTabs 驱动刷新。"""

    ROW_H = 18

    def __init__(self, bridge: Any, ui: Optional[Dict[str, Any]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.bridge = bridge
        self._ui = ui or {}
        self._boot: Dict[str, Any] = {}
        self._snap: Dict[str, Any] = {}
        self._symbol = ""
        self._meta: Dict[str, Any] = {}
        self._ob: Optional[Dict[str, Any]] = None
        self._trades: List[Dict[str, Any]] = []
        self._inflight = False
        self._closing = False
        self._seq = 0
        self._error = ""
        self._loaded_once = False
        self._depth = 16
        self._trades_limit = 30
        self._ask_rows: List[_DepthRow] = []
        self._bid_rows: List[_DepthRow] = []
        self._trade_rows: List[_TradeRow] = []
        self._apply_ui_values()

        self.setObjectName("depthPage")
        self.setStyleSheet(
            """
QWidget#depthPage { background: %(panel)s; }
QFrame#depthPanel, QFrame#tradesPanel { background: %(panel)s; border: 1px solid %(border_light)s; border-radius: 3px; }
QWidget#depthHead, QWidget#tradesHead { background: %(panel_alt)s; border: none; border-bottom: 1px solid %(border_light)s; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
""" % palette(self._ui)
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 5, 10, 6)
        root.setSpacing(4)

        # 顶栏：标的 / 来源 / 最新价 / 点差 / 买卖比 / 更新时间
        top = QHBoxLayout()
        top.setSpacing(6)
        self.symbol_label = make_label("—", "secondary", size=11, bold=True, mono=True, ui=self._ui)
        self.symbol_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.symbol_label.setMinimumWidth(0)
        top.addWidget(self.symbol_label, 1)
        self.source_badge = make_badge("—", "badge")
        top.addWidget(self.source_badge)
        self.source_detail = make_label("", "muted", size=9, ui=self._ui)
        self.source_detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.source_detail.setMinimumWidth(0)
        top.addWidget(self.source_detail, 1)
        top.addSpacing(4)
        top.addWidget(make_label("最新", "muted", size=9, ui=self._ui))
        self.last_label = make_label("—", "secondary", size=11, bold=True, mono=True, ui=self._ui)
        top.addWidget(self.last_label)
        self.spread_caption = make_label("点差", "muted", size=9, ui=self._ui)
        top.addWidget(self.spread_caption)
        self.spread_label = make_label("—", "secondary", size=10, bold=True, mono=True, ui=self._ui)
        top.addWidget(self.spread_label)
        top.addSpacing(2)
        self.ratio_caption = make_label("买/卖", "muted", size=9, ui=self._ui)
        top.addWidget(self.ratio_caption)
        self.ratio_label = make_label("—", "secondary", size=10, bold=True, mono=True, ui=self._ui)
        top.addWidget(self.ratio_label)
        self.ratio_bar = _RatioBar(self._ui)
        top.addWidget(self.ratio_bar)
        self.updated_label = make_label("等待刷新", "muted", size=9, mono=True, ui=self._ui)
        self.updated_label.setMinimumWidth(72)
        top.addWidget(self.updated_label)
        root.addLayout(top)

        # 主体：盘口栈 / 逐笔
        body = QHBoxLayout()
        body.setSpacing(8)
        self.book_stack = QStackedWidget()
        self.book_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.book_body = QWidget()
        bb = QVBoxLayout(self.book_body)
        bb.setContentsMargins(0, 0, 0, 0)
        bb.setSpacing(0)
        self.book_body.setMinimumHeight(60)
        self.book_body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.ask_panel = QFrame()
        self.ask_panel.setObjectName("depthPanel")
        ask_l = QVBoxLayout(self.ask_panel)
        ask_l.setContentsMargins(0, 0, 0, 0)
        ask_l.setSpacing(0)
        ask_head = QWidget()
        ask_head.setObjectName("depthHead")
        ah = QHBoxLayout(ask_head)
        ah.setContentsMargins(7, 2, 6, 2)
        ah.setSpacing(4)
        ah.addWidget(make_label("卖盘 ASK", "down", size=9, bold=True, ui=self._ui))
        ah.addStretch(1)
        self.ask_cols = make_label("价格 / 数量 / 累计", "muted", size=8, ui=self._ui)
        ah.addWidget(self.ask_cols)
        ask_l.addWidget(ask_head)
        self.asks_scroll = QScrollArea()
        self.asks_scroll.setWidgetResizable(True)
        self.asks_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.asks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.asks_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner_a = QWidget()
        self.asks_layout = QVBoxLayout(inner_a)
        self.asks_layout.setContentsMargins(0, 1, 0, 1)
        self.asks_layout.setSpacing(0)
        self.asks_layout.addStretch(1)
        self.asks_scroll.setWidget(inner_a)
        ask_l.addWidget(self.asks_scroll, 1)

        self.bid_panel = QFrame()
        self.bid_panel.setObjectName("depthPanel")
        bid_l = QVBoxLayout(self.bid_panel)
        bid_l.setContentsMargins(0, 0, 0, 0)
        bid_l.setSpacing(0)
        bid_head = QWidget()
        bid_head.setObjectName("depthHead")
        bh = QHBoxLayout(bid_head)
        bh.setContentsMargins(7, 2, 6, 2)
        bh.setSpacing(4)
        bh.addWidget(make_label("买盘 BID", "up", size=9, bold=True, ui=self._ui))
        bh.addStretch(1)
        self.bid_cols = make_label("价格 / 数量 / 累计", "muted", size=8, ui=self._ui)
        bh.addWidget(self.bid_cols)
        bid_l.addWidget(bid_head)
        self.bids_scroll = QScrollArea()
        self.bids_scroll.setWidgetResizable(True)
        self.bids_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.bids_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.bids_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner_b = QWidget()
        self.bids_layout = QVBoxLayout(inner_b)
        self.bids_layout.setContentsMargins(0, 1, 0, 1)
        self.bids_layout.setSpacing(0)
        self.bids_layout.addStretch(1)
        self.bids_scroll.setWidget(inner_b)
        bid_l.addWidget(self.bids_scroll, 1)

        cols = QHBoxLayout()
        cols.setSpacing(6)
        cols.addWidget(self.ask_panel, 1)
        cols.addWidget(self.bid_panel, 1)
        bb.addLayout(cols, 1)

        self.book_error = make_label("", "down", size=9, wrap=True, ui=self._ui)
        self.book_error.setVisible(False)
        bb.addWidget(self.book_error)

        self.book_stack.addWidget(self.book_body)
        self.book_empty = EmptyState("等待盘口数据", "深度盘口仅在当前标签页激活时每 0.9 秒刷新。", glyph="◇", ui=self._ui)
        self.book_stack.addWidget(self.book_empty)
        body.addWidget(self.book_stack, 7)

        self.trades_panel = QFrame()
        self.trades_panel.setObjectName("tradesPanel")
        tp = QVBoxLayout(self.trades_panel)
        tp.setContentsMargins(0, 0, 0, 0)
        tp.setSpacing(0)
        thead = QWidget()
        thead.setObjectName("tradesHead")
        th = QHBoxLayout(thead)
        th.setContentsMargins(7, 2, 6, 2)
        th.setSpacing(4)
        th.addWidget(make_label("逐笔成交", "secondary", size=9, bold=True, ui=self._ui))
        th.addStretch(1)
        th.addWidget(make_label("最新在上", "muted", size=8, ui=self._ui))
        tp.addWidget(thead)
        self.trades_stack = QStackedWidget()
        self.trades_scroll = QScrollArea()
        self.trades_scroll.setWidgetResizable(True)
        self.trades_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.trades_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner_t = QWidget()
        self.trades_layout = QVBoxLayout(inner_t)
        self.trades_layout.setContentsMargins(0, 1, 0, 1)
        self.trades_layout.setSpacing(0)
        self.trades_layout.addStretch(1)
        self.trades_scroll.setWidget(inner_t)
        self.trades_stack.addWidget(self.trades_scroll)
        self.trades_empty = EmptyState("暂无逐笔成交", "成交明细会在盘口刷新时一并更新。", compact=True, glyph="◇", ui=self._ui)
        self.trades_stack.addWidget(self.trades_empty)
        tp.addWidget(self.trades_stack, 1)
        body.addWidget(self.trades_panel, 3)
        root.addLayout(body, 1)

        self._set_empty("等待盘口数据", "深度盘口仅在当前标签页激活时每 0.9 秒刷新。")

    def _fit_top(self) -> None:
        narrow = self.width() < 900
        very_narrow = self.width() < 620
        self.source_detail.setVisible(not narrow)
        self.ratio_bar.setVisible(not very_narrow)
        for widget in (self.spread_caption, self.spread_label, self.ratio_caption, self.ratio_label):
            widget.setVisible(not very_narrow)
        self.source_badge.setVisible(self.width() >= 520)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_top()
        QTimer.singleShot(0, self._fit_top)

    # ------------------------------------------------------------------ 配置
    def _apply_ui_values(self) -> None:
        cfg = self._ui.get("depth") if isinstance(self._ui.get("depth"), dict) else {}
        self._depth = max(1, min(50, int(to_float(cfg.get("orderbook_depth"), 16) or 16)))
        self._trades_limit = max(1, min(200, int(to_float(cfg.get("trades_limit"), 30) or 30)))

    def apply_ui(self, ui: Optional[Dict[str, Any]]) -> None:
        self._ui = ui or {}
        self._apply_ui_values()
        self.setStyleSheet(
            """
QWidget#depthPage { background: %(panel)s; }
QFrame#depthPanel, QFrame#tradesPanel { background: %(panel)s; border: 1px solid %(border_light)s; border-radius: 3px; }
QWidget#depthHead, QWidget#tradesHead { background: %(panel_alt)s; border: none; border-bottom: 1px solid %(border_light)s; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
""" % palette(self._ui)
        )
        for r in self._ask_rows + self._bid_rows:
            r.set_ui(self._ui)
        for r in self._trade_rows:
            r.set_ui(self._ui)
        self.ratio_bar._ui = self._ui
        self.ratio_bar.update()

    def set_bootstrap(self, bootstrap: Optional[Dict[str, Any]]) -> None:
        self._boot = bootstrap if isinstance(bootstrap, dict) else {}

    def set_snapshot(self, snapshot: Optional[Dict[str, Any]]) -> None:
        self._snap = snapshot if isinstance(snapshot, dict) else {}
        self.refresh_source_labels()

    def set_symbol(self, symbol: str, meta: Optional[Dict[str, Any]] = None) -> None:
        sym = str(symbol or "")
        if sym == self._symbol and meta is None:
            return
        changed = sym != self._symbol
        self._symbol = sym
        self._meta = dict(meta or self._meta or {})
        self.symbol_label.setText(display_symbol(sym, self._meta) if sym else "—")
        if changed:
            self._ob = None
            self._trades = []
            self._error = ""
            self._inflight = False
            self._seq += 1
            for r in self._ask_rows + self._bid_rows:
                r.clear_row()
            for r in self._trade_rows:
                r.clear_row()
            self.last_label.setText("—")
            self.spread_label.setText("—")
            self.ratio_label.setText("—")
            self.ratio_bar.set_values(0, 0)
            self.updated_label.setText("等待刷新")
            self._set_empty("加载盘口…", "%s · 等待最新 %d 档盘口与逐笔成交" % (display_symbol(sym, self._meta), self._depth))
            self.book_error.setVisible(False)
            self.refresh_source_labels()

    def reset_for_mode(self) -> None:
        """模式切换：丢弃旧盘口，等待下一次刷新。"""
        self._ob = None
        self._trades = []
        self._error = ""
        self._inflight = False
        self._seq += 1
        for r in self._ask_rows + self._bid_rows:
            r.clear_row()
        for r in self._trade_rows:
            r.clear_row()
        self.last_label.setText("—")
        self.spread_label.setText("—")
        self.ratio_label.setText("—")
        self.ratio_bar.set_values(0, 0)
        self.updated_label.setText("等待刷新")
        self._set_empty("加载盘口…", "正在按当前模式读取盘口…")
        self.refresh_source_labels()

    def _set_empty(self, title: str, hint: str) -> None:
        self.book_empty.set_text(title, hint)
        self.book_stack.setCurrentIndex(1)

    # ------------------------------------------------------------------ 来源标注
    def _mode(self) -> str:
        return str(self._snap.get("mode") or "live")

    def source_text(self) -> str:
        ob = self._ob or {}
        mode = self._mode()
        simulated = ob.get("simulated")
        env = env_state(self._snap, self._boot)
        adapter = str(env.get("adapter_id") or "paper").lower()
        if mode == "backtest":
            return "回测合成盘口"
        if simulated is False and adapter == "okx":
            return "OKX 实时盘口" if env.get("is_real_money") else "OKX 实时盘口 · 模拟盘"
        if simulated is True or adapter == "paper":
            return "模拟盘口 · 重建"
        return "实时盘口"

    def refresh_source_labels(self) -> None:
        ob = self._ob or {}
        mode = self._mode()
        env = env_state(self._snap, self._boot)
        if mode == "backtest":
            set_badge(self.source_badge, "回测合成盘口", "badge")
            self.source_detail.setText("来源 回测合成数据（研究）")
            self.book_empty.set_text("加载盘口…", "回测模式：按最新收盘价合成 %d 档盘口（合成研究数据）。" % self._depth)
        elif ob.get("simulated") is False and str(env.get("adapter_id")) == "okx":
            set_badge(self.source_badge, "OKX 实时盘口", "badge-blue")
            self.source_detail.setText("来源 OKX 订单簿 · %s" % ("真实资金" if env.get("is_real_money") else "模拟盘"))
        else:
            set_badge(self.source_badge, "模拟盘口 · 重建", "badge-warn")
            self.source_detail.setText("来源 PAPER 模拟撮合（Paper 重建盘口，非真实订单簿）")
        order = str(env.get("adapter_id") or "").upper() or "PAPER"
        self.ask_cols.setText("价格 / 数量 / 累计")
        self.symbol_label.setText(display_symbol(self._symbol, self._meta) if self._symbol else "—")
        # 顶部标的最右侧显示来源适配器
        self.book_empty.setToolTip("数据来源：%s" % order)

    # ------------------------------------------------------------------ 刷新
    def on_activated(self) -> None:
        if self._closing:
            return
        self.refresh_source_labels()
        if self._ob is None and not self._inflight:
            self._set_empty("加载盘口…", "%s · 正在读取 %d 档盘口与逐笔成交…" % ((display_symbol(self._symbol, self._meta) if self._symbol else "—"), self._depth))
        self.refresh_now()

    def refresh_now(self) -> None:
        if self._closing or self._inflight or not self._symbol:
            return
        symbol = self._symbol
        depth = self._depth
        limit = self._trades_limit
        self._inflight = True
        self._seq += 1
        seq = self._seq

        def task() -> Dict[str, Any]:
            ob = self.bridge.orderbook(symbol, depth=depth)
            trades = self.bridge.trades(symbol, limit)
            return {"ob": ob, "trades": trades}

        run_async(task, on_ok=lambda res: self._on_loaded(seq, symbol, res), on_error=self._on_err, owner=self)

    def _on_err(self, message: str, info: Optional[Dict[str, Any]] = None) -> None:
        self._inflight = False
        if self._closing:
            return
        self._error = str(message or "盘口读取失败")
        self.updated_label.setText("刷新失败")
        self.book_error.setText("盘口读取失败：%s · 稍后自动重试" % shorten(self._error, 90))
        self.book_error.setVisible(True)
        if self._ob is None:
            prev = self.source_text()
            self._set_empty("盘口读取失败", "%s\n稍后会自动重试；可切换标签页或点击 F5 手动刷新。" % shorten(self._error, 100))
            self.refresh_source_labels()

    def _on_loaded(self, seq: int, symbol: str, result: Any) -> None:
        self._inflight = False
        if self._closing:
            return
        if seq != self._seq or symbol != self._symbol:
            return
        if not isinstance(result, dict):
            self._on_err("盘口返回格式异常")
            return
        ob = result.get("ob")
        if not isinstance(ob, dict):
            self._on_err("盘口返回格式异常")
            return
        trades = result.get("trades")
        self._ob = ob
        self._trades = list(trades or []) if isinstance(trades, list) else []
        self._error = ""
        self._loaded_once = True
        self.book_error.setVisible(False)
        self.updated_label.setText("更新 %s" % fmt_time(ob.get("ts") or None))
        self.refresh_source_labels()
        self._render_book(ob)
        self._render_trades(self._trades)
        self.book_stack.setCurrentIndex(0)
        if self._trades:
            self.trades_stack.setCurrentIndex(0)
        else:
            self.trades_stack.setCurrentIndex(1)

    # ------------------------------------------------------------------ 行池
    def _ensure_depth_rows(self, n: int) -> None:
        while len(self._ask_rows) < n:
            row = _DepthRow("ask", self._ui)
            self._ask_rows.append(row)
            self.asks_layout.insertWidget(self.asks_layout.count() - 1, row)
        while len(self._bid_rows) < n:
            row = _DepthRow("bid", self._ui)
            self._bid_rows.append(row)
            self.bids_layout.insertWidget(self.bids_layout.count() - 1, row)

    def _ensure_trade_rows(self, n: int) -> None:
        while len(self._trade_rows) < max(1, n):
            row = _TradeRow(self._ui)
            self._trade_rows.append(row)
            self.trades_layout.insertWidget(self.trades_layout.count() - 1, row)

    def _render_book(self, ob: Dict[str, Any]) -> None:
        prec = int(to_float(self._meta.get("price_precision"), 2) or 2)
        asks = [a for a in (ob.get("asks") or []) if isinstance(a, dict)][: self._depth]
        bids = [b for b in (ob.get("bids") or []) if isinstance(b, dict)][: self._depth]
        if not asks and not bids:
            self._set_empty("暂无盘口数据", "当前交易环境未返回买卖档位，稍后自动重试。")
            return
        cum_a = 0.0
        a_vals: List[Tuple[float, float, float]] = []
        for row in asks:
            p = to_float(row.get("price"), 0.0) or 0.0
            s = to_float(row.get("size"), 0.0) or 0.0
            cum_a += s
            a_vals.append((p, s, cum_a))
        cum_b = 0.0
        b_vals: List[Tuple[float, float, float]] = []
        for row in bids:
            p = to_float(row.get("price"), 0.0) or 0.0
            s = to_float(row.get("size"), 0.0) or 0.0
            cum_b += s
            b_vals.append((p, s, cum_b))
        max_cum = max(cum_a, cum_b, 1e-12)
        self._ensure_depth_rows(self._depth)
        for i, row in enumerate(self._ask_rows):
            if i < len(a_vals):
                p, s, c = a_vals[i]
                row.set_row(p, s, c, max_cum, prec, i + 1)
                row.setVisible(True)
            else:
                row.clear_row()
                row.setVisible(False)
        for i, row in enumerate(self._bid_rows):
            if i < len(b_vals):
                p, s, c = b_vals[i]
                row.set_row(p, s, c, max_cum, prec, i + 1)
                row.setVisible(True)
            else:
                row.clear_row()
                row.setVisible(False)
        # 顶部摘要
        last = to_float(ob.get("last_price"))
        if last is None:
            tk = (self._snap.get("tickers") or {}).get(self._symbol) if isinstance(self._snap.get("tickers"), dict) else {}
            last = to_float((tk or {}).get("price"))
        self.last_label.setText(fmt_price(last, prec))
        spread = to_float(ob.get("spread"))
        if spread is None and asks and bids:
            spread = (to_float(asks[0].get("price"), 0.0) or 0.0) - (to_float(bids[0].get("price"), 0.0) or 0.0)
        self.spread_label.setText(fmt_price(spread, prec) if spread is not None else "—")
        ratio = (cum_b / cum_a) if cum_a > 0 else (999.0 if cum_b > 0 else 0.0)
        self.ratio_label.setText(fmt_num(ratio, 2) if cum_a > 0 else "—")
        self.ratio_label.setProperty("role", "up" if ratio >= 1 else "down")
        repolish(self.ratio_label)
        self.ratio_bar.set_values(cum_b, cum_a)
        self.ask_panel.setToolTip("卖盘 %d 档 · 累计数量 %s（价格越高越靠下；深度条按累计量比例）" % (len(a_vals), fmt_num(cum_a, 2)))
        self.bid_panel.setToolTip("买盘 %d 档 · 累计数量 %s（价格越低越靠下；深度条按累计量比例）" % (len(b_vals), fmt_num(cum_b, 2)))

    def _render_trades(self, trades: List[Dict[str, Any]]) -> None:
        prec = int(to_float(self._meta.get("price_precision"), 2) or 2)
        rows = [t for t in trades if isinstance(t, dict)]
        rows.sort(key=lambda r: to_float(r.get("ts") or r.get("time_ms") or r.get("time"), 0.0) or 0.0, reverse=True)
        rows = rows[: self._trades_limit]
        self._ensure_trade_rows(self._trades_limit)
        for i, row in enumerate(self._trade_rows):
            if i < len(rows):
                row.set_row(rows[i], prec)
                row.setVisible(True)
            else:
                row.clear_row()
                row.setVisible(False)

    def stop(self) -> None:
        self._closing = True


