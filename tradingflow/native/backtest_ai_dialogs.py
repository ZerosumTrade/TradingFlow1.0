"""AI 回测分析对话框（从 backtest_view 拆分；只依赖 helpers / ai_errors 与主题）。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .ai_errors import (
    AI_ERROR_DEFAULTS as _AI_ERROR_DEFAULTS,
    AI_UNCONFIGURED_TEXT as _AI_UNCONFIGURED_TEXT,
    ai_elapsed_text as _ai_elapsed_text,
    ai_generated_at_text as _ai_generated_at_text,
    ai_report_filename as _ai_report_filename,
    ai_usage_text as _ai_usage_text,
    redact_sensitive as _redact_sensitive,
    sanitize_ai_markdown as _sanitize_ai_markdown,
)
from .backtest_view_helpers import (
    BT_SOURCE_SYNTHETIC_DISPLAY,
    _bt_annualized_return,
    _bt_long_short_stats,
    _bt_profit_text,
    _bt_result_source_info,
    _bt_total_return_pct,
    _finite_or_none,
    _short_symbol,
)

# ---------------------------------------------------------------------------
# AI 分析：友好错误 / 未配置提示对话框
# ---------------------------------------------------------------------------
class AIAnalysisErrorDialog(QDialog):
    """AI 分析失败提示：未配置 API（含设置指引）或其它错误（可重试/关闭）。"""

    def __init__(
        self,
        *,
        kind: str = "error",
        message: str = "",
        code: str = "",
        allow_retry: bool = False,
        parent: Optional[QWidget] = None,
        ui: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("aiErrorDialog")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.kind = "unconfigured" if kind == "unconfigured" else "error"
        self._ui = ui or {}
        self._c = theme.palette(self._ui)
        self.retry_requested = False
        self._code = _redact_sensitive(str(code or "").strip())
        self._allow_retry = bool(allow_retry and self.kind != "unconfigured")
        self._title = "尚未配置智能体 API" if self.kind == "unconfigured" else "AI 回测分析失败"
        self._message = _redact_sensitive(str(message or "").strip())
        self.setWindowTitle(self._title)
        self.setMinimumWidth(620)
        self.resize(640, 450)
        self._build_ui()
        self.setStyleSheet(self._build_qss())

    def _build_ui(self) -> None:
        c = self._c
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("aiErrHeader")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(22, 12, 14, 10)
        hl.setSpacing(2)
        eyebrow = QLabel("AI ASSISTANT", header)
        eyebrow.setObjectName("aiErrEyebrow")
        eyebrow.setFont(theme.font(9, bold=True, ui=self._ui))
        self.title_label = QLabel(self._title, header)
        self.title_label.setObjectName("aiErrTitle")
        self.title_label.setFont(theme.font(19, bold=True, ui=self._ui))
        hl.addWidget(eyebrow)
        hl.addWidget(self.title_label)
        root.addWidget(header)

        body = QWidget(self)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(22, 16, 22, 12)
        bl.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(12)
        icon = QLabel("!", body)
        icon.setFixedSize(42, 42)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if self.kind == "unconfigured":
            icon.setStyleSheet(
                f"background: #FFF4DE; color: {c.get('warning', '#BE7A12')};"
                "border-radius: 21px; font-size: 20px; font-weight: 700;"
            )
        else:
            icon.setStyleSheet(
                f"background: {c.get('down_soft', '#FDECEC')}; color: {c.get('down', '#D94A4F')};"
                "border-radius: 21px; font-size: 20px; font-weight: 700;"
            )
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(8)
        self.body_label = QLabel("", body)
        self.body_label.setObjectName("aiErrBody")
        self.body_label.setWordWrap(True)
        self.body_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body_label.setFont(theme.font(12, ui=self._ui))
        self.body_label.setText(
            _AI_UNCONFIGURED_TEXT if self.kind == "unconfigured" else (self._message or _AI_ERROR_DEFAULTS["AI_REQUEST_FAILED"])
        )
        self.body_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        col.addWidget(self.body_label)

        if self.kind == "unconfigured":
            note_text = "当前回测结果与报告保持不变；完成配置后可直接再次点击「AI 分析」。"
        else:
            note_text = "当前回测结果与报告保持不变，可稍后重试；如持续失败请检查智能体 API 配置或网络。"
        self.note_label = QLabel(note_text, body)
        self.note_label.setObjectName("aiErrNote")
        self.note_label.setFont(theme.font(11, ui=self._ui))
        self.note_label.setWordWrap(True)
        col.addWidget(self.note_label)
        self.code_label = QLabel("", body)
        self.code_label.setObjectName("aiErrCode")
        self.code_label.setFont(theme.font(10, mono=True, ui=self._ui))
        if self.kind != "unconfigured" and self._code:
            self.code_label.setText("错误码：%s" % self._code)
        self.code_label.setVisible(bool(self.code_label.text()))
        col.addWidget(self.code_label)
        col.addStretch(1)
        top.addLayout(col, 1)
        bl.addLayout(top)
        bl.addStretch(1)
        root.addWidget(body, 1)

        footer = QFrame(self)
        footer.setObjectName("aiErrFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(18, 8, 14, 8)
        fl.setSpacing(8)
        hint = QLabel("AI 生成内容仅供研究参考，不构成投资建议", footer)
        hint.setObjectName("aiErrNote")
        hint.setFont(theme.font(10, ui=self._ui))
        fl.addWidget(hint, 1)
        self.close_btn = QPushButton("关闭", footer)
        self.close_btn.setAutoDefault(False)
        self.close_btn.setMinimumWidth(84)
        self.close_btn.clicked.connect(self._on_close)
        fl.addWidget(self.close_btn)
        self.retry_btn: Optional[QPushButton] = None
        if self._allow_retry:
            self.retry_btn = QPushButton("重试", footer)
            self.retry_btn.setProperty("variant", "primary")
            self.retry_btn.setMinimumWidth(84)
            self.retry_btn.setAutoDefault(False)
            self.retry_btn.clicked.connect(self._on_retry)
            fl.addWidget(self.retry_btn)
        else:
            self.close_btn.setProperty("variant", "primary")
        root.addWidget(footer)

    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QDialog#aiErrorDialog {{ background: {c['bg']}; }}
        QFrame#aiErrHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QFrame#aiErrFooter {{ background: {c['toolbar']}; border: none; border-top: 1px solid {c['toolbar_border']}; }}
        QLabel#aiErrEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QLabel#aiErrTitle {{ font-size: 19px; font-weight: 700; color: {c['text']}; }}
        QLabel#aiErrBody {{ color: {c['text']}; font-size: 12px; }}
        QLabel#aiErrNote {{ color: {c['text_secondary']}; font-size: 11px; }}
        QLabel#aiErrCode {{ color: {c['muted']}; font-size: 10px; }}
        """

    # ---- 事件
    def _on_retry(self, *_args) -> None:
        self.retry_requested = True
        self.accept()

    def _on_close(self, *_args) -> None:
        self.reject()


# ---------------------------------------------------------------------------
# AI 分析：报告展示对话框（Markdown 安全渲染 + 复制 / 保存）
# ---------------------------------------------------------------------------
class AIAnalysisDialog(QDialog):
    """AI 回测分析报告：头部元信息、Markdown 正文（含纯文本回退）、复制与保存 Markdown。"""

    def __init__(
        self,
        analysis: Dict[str, Any],
        result: Optional[Dict[str, Any]] = None,
        scheme: Optional[Dict[str, Any]] = None,
        *,
        ui: Optional[Dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
        cached: bool = False,
        default_dir: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("aiAnalysisDialog")
        self.setWindowTitle("AI 回测分析报告")
        self.setModal(True)
        self.setSizeGripEnabled(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self._ui = ui or {}
        self._c = theme.palette(self._ui)
        self._data: Dict[str, Any] = dict(analysis) if isinstance(analysis, dict) else {"analysis": str(analysis or "")}
        self._result: Dict[str, Any] = result if isinstance(result, dict) else {}
        self._scheme: Dict[str, Any] = scheme if isinstance(scheme, dict) else {}
        self._cached = bool(cached)
        self._raw_markdown = str(self._data.get("analysis") or "")
        self._safe_markdown = _sanitize_ai_markdown(self._raw_markdown)
        self._plain_mode = False
        self._status_seq = 0
        self._default_hint = "AI 生成内容可能存在错误，仅供研究参考，不构成投资建议。"
        self._last_dir = str(default_dir or "")
        self._last_saved_path = ""
        self._source_info = _bt_result_source_info(self._result)
        self._source_is_demo = bool(self._source_info.get("is_demo"))
        self._source_display = str(self._source_info.get("display_name") or "—")
        self._scheme_name = str(self._result.get("scheme_name") or self._scheme.get("name") or "—")
        self._scheme_id = str(self._result.get("scheme_id") or self._scheme.get("id") or "")
        symbols = self._result.get("symbols")
        if not isinstance(symbols, list):
            symbols = self._scheme.get("symbols") if isinstance(self._scheme.get("symbols"), list) else []
        self._symbols: List[Any] = list(symbols or [])
        self._timeframe = str(self._result.get("timeframe") or self._scheme.get("timeframe") or "—")
        self._model = str(self._data.get("model") or "—")
        self._generated_text = _ai_generated_at_text(self._data.get("generated_at"))
        self._elapsed_text = _ai_elapsed_text(self._data.get("elapsed_ms"))
        self._usage_text = _ai_usage_text(self._data.get("usage"))
        self._filename = _ai_report_filename(self._result, self._data)
        self._body_rendered = False

        width, height, min_w, min_h = 1020, 760, 740, 500
        try:
            screen = QApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                min_w = min(740, max(320, avail.width() - 32))
                min_h = min(500, max(240, avail.height() - 32))
                width = min(width, max(min_w, avail.width() - 48))
                height = min(height, max(min_h, avail.height() - 48))
        except Exception:
            pass
        self.setMinimumSize(min_w, min_h)
        self.resize(width, height)
        self._build_ui()
        self.setStyleSheet(self._build_qss())
        self._apply_markdown()

    # ------------------------------------------------------------------ 元信息
    def _symbols_short(self) -> str:
        short: List[str] = []
        for item in self._symbols[:8]:
            label = _short_symbol(item)
            short.append(label.split("/")[0] if "/" in label else label)
        return " / ".join(short) or "—"

    def _meta_html(self) -> str:
        c = self._c
        muted = c.get("muted", "#7B8797")
        text = c.get("text", "#1D2633")
        sep = f"<span style='color:{c.get('border', '#C7D0DB')}'>  ·  </span>"
        parts = [
            f"<span style='color:{muted}'>方案</span> <b style='color:{text}'>{html.escape(self._scheme_name)}</b>"
            + (
                f" <span style='color:{muted}; font-family:{c.get('font_mono')};'>{html.escape(self._scheme_id)}</span>"
                if self._scheme_id
                else ""
            ),
            f"<span style='color:{muted}'>标的</span> <span style='color:{text}'>{html.escape(self._symbols_short())}</span>",
            f"<span style='color:{muted}'>周期</span> <b style='color:{text}'>{html.escape(self._timeframe)}</b>",
            (
                f"<span style='color:{muted}'>数据源</span> <span style='color:{c.get('warning', '#BE7A12')}'>{html.escape(BT_SOURCE_SYNTHETIC_DISPLAY)}</span>"
                if self._source_is_demo
                else f"<span style='color:{muted}'>数据源</span> <span style='color:{text}'>{html.escape(self._source_display)}</span>"
            ),
            f"<span style='color:{muted}'>模型</span> <b style='color:{text}'>{html.escape(self._model)}</b>",
            f"<span style='color:{muted}'>生成时间</span> <span style='color:{text}'>{html.escape(self._generated_text)}</span>",
            f"<span style='color:{muted}'>耗时</span> <span style='color:{text}'>{html.escape(self._elapsed_text)}</span>",
        ]
        return sep.join(parts)

    def _meta_tooltip(self) -> str:
        lines = [
            "方案：%s（%s）" % (self._scheme_name, self._scheme_id or "—"),
            "标的：%s" % (", ".join(str(item) for item in self._symbols) or "—"),
            "周期：%s" % self._timeframe,
            "模型：%s" % self._model,
            "生成时间：%s" % self._generated_text,
            "耗时：%s" % self._elapsed_text,
        ]
        if self._usage_text:
            lines.append("Token 使用：%s" % self._usage_text)
        if self._result.get("result_id"):
            lines.append("结果 ID：%s" % self._result.get("result_id"))
        if self._source_is_demo:
            lines.append("数据源：合成演示数据（synthetic，仅功能验证）")
        else:
            lines.append("数据源：%s" % self._source_display)
        return "\n".join(lines)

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
                # 足够宽高，避免中文星期/日期在悬浮日历中被省略成 "..."
                cal.setMinimumWidth(300)
                cal.setMinimumHeight(260)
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
            try:
                cal.setPalette(cal.palette())
            except Exception:
                pass
        except Exception:
            pass

    def _build_ui(self) -> None:
        c = self._c
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("aiHeader")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(20, 10, 12, 8)
        hl.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eyebrow = QLabel("AI BACKTEST REVIEW", header)
        eyebrow.setObjectName("aiEyebrow")
        eyebrow.setFont(theme.font(9, bold=True, ui=self._ui))
        titles.addWidget(eyebrow)
        title_row = QHBoxLayout()
        title_row.setSpacing(7)
        self.title_label = QLabel("AI 回测分析报告", header)
        self.title_label.setObjectName("aiTitle")
        self.title_label.setFont(theme.font(20, bold=True, ui=self._ui))
        title_row.addWidget(self.title_label)
        self.ai_badge = QLabel("AI 生成", header)
        self.ai_badge.setProperty("role", "badge-blue")
        self.ai_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        title_row.addWidget(self.ai_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.demo_badge = QLabel("合成演示数据" if self._source_is_demo else "", header)
        self.demo_badge.setProperty("role", "badge-warn")
        self.demo_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        self.demo_badge.setVisible(self._source_is_demo)
        title_row.addWidget(self.demo_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.cached_badge = QLabel("缓存结果", header)
        self.cached_badge.setProperty("role", "badge")
        self.cached_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        self.cached_badge.setToolTip("同一 result_id 已生成过分析，本次直接展示缓存；重新运行回测可获得新分析")
        self.cached_badge.setVisible(self._cached)
        title_row.addWidget(self.cached_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        titles.addLayout(title_row)
        top.addLayout(titles)
        top.addStretch(1)
        close_x = QPushButton("×", header)
        close_x.setProperty("variant", "close-btn")
        close_x.setFixedSize(28, 28)
        close_x.setAutoDefault(False)
        close_x.setToolTip("关闭（Esc）")
        close_x.clicked.connect(self.accept)
        top.addWidget(close_x, 0, Qt.AlignmentFlag.AlignTop)
        hl.addLayout(top)
        self.meta_label = QLabel(self._meta_html(), header)
        self.meta_label.setObjectName("aiMeta")
        self.meta_label.setTextFormat(Qt.TextFormat.RichText)
        self.meta_label.setWordWrap(True)
        self.meta_label.setFont(theme.font(11, ui=self._ui))
        self.meta_label.setToolTip(self._meta_tooltip())
        self.meta_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        hl.addWidget(self.meta_label)
        root.addWidget(header)

        body = QWidget(self)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(18, 8, 18, 8)
        bl.setSpacing(6)
        self.demo_note = QFrame(body)
        self.demo_note.setObjectName("aiDemoNote")
        dl = QHBoxLayout(self.demo_note)
        dl.setContentsMargins(10, 5, 10, 5)
        self.demo_note_label = QLabel(
            ("合成演示数据 · 本分析所依据的回测来自内置合成行情（synthetic），仅用于功能验证，不代表真实市场表现，不构成投资建议。"
             if self._source_is_demo else ""),
            self.demo_note,
        )
        self.demo_note_label.setObjectName("aiDemoNoteText")
        self.demo_note_label.setWordWrap(True)
        self.demo_note_label.setFont(theme.font(11, ui=self._ui))
        dl.addWidget(self.demo_note_label, 1)
        self.demo_note.setVisible(self._source_is_demo)
        bl.addWidget(self.demo_note)

        self.body_stack = QStackedWidget(body)
        self.body_stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self.markdown_view = QTextBrowser(body)
        self.markdown_view.setObjectName("aiReportView")
        self.markdown_view.setOpenLinks(False)
        self.markdown_view.setOpenExternalLinks(False)
        self.markdown_view.setSearchPaths([])
        self.markdown_view.setFont(theme.font(12, ui=self._ui))
        self.markdown_view.setTabChangesFocus(True)
        self.markdown_view.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.markdown_view.anchorClicked.connect(self._on_anchor_clicked)
        try:
            self.markdown_view.document().setDocumentMargin(16)
        except Exception:
            pass
        self.body_stack.addWidget(self.markdown_view)

        self.plain_view = QPlainTextEdit(body)
        self.plain_view.setObjectName("aiPlainView")
        self.plain_view.setReadOnly(True)
        self.plain_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.plain_view.setFont(theme.font(11, mono=True, ui=self._ui))
        self.plain_view.setPlainText(self._raw_markdown)
        self.plain_view.setTabChangesFocus(True)
        self.body_stack.addWidget(self.plain_view)
        bl.addWidget(self.body_stack, 1)
        root.addWidget(body, 1)

        footer = QFrame(self)
        footer.setObjectName("aiFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(18, 8, 14, 8)
        fl.setSpacing(8)
        self.status_lbl = QLabel(self._default_hint, footer)
        self.status_lbl.setObjectName("aiStatus")
        self.status_lbl.setFont(theme.font(10, ui=self._ui))
        self.status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_lbl.setMinimumWidth(0)
        self.status_lbl.setStyleSheet(f"color: {c.get('muted')};")
        fl.addWidget(self.status_lbl, 1)
        self.mode_btn = QPushButton("纯文本", footer)
        self.mode_btn.setProperty("variant", "tool")
        self.mode_btn.setAutoDefault(False)
        self.mode_btn.setToolTip("在 Markdown 排版与纯文本 Markdown 源码之间切换（纯文本回退）")
        self.mode_btn.clicked.connect(self._toggle_plain_mode)
        fl.addWidget(self.mode_btn)
        self.copy_btn = QPushButton("复制报告", footer)
        self.copy_btn.setAutoDefault(False)
        self.copy_btn.setMinimumWidth(86)
        self.copy_btn.setToolTip("复制完整报告到剪贴板（Markdown：标题 + 元信息 + AI 正文）")
        self.copy_btn.clicked.connect(self._on_copy)
        fl.addWidget(self.copy_btn)
        self.save_btn = QPushButton("保存 Markdown…", footer)
        self.save_btn.setAutoDefault(False)
        self.save_btn.setMinimumWidth(116)
        self.save_btn.setToolTip("将完整 AI 分析报告保存为 UTF-8 Markdown 文件")
        self.save_btn.clicked.connect(self._on_save)
        fl.addWidget(self.save_btn)
        self.close_btn = QPushButton("关闭", footer)
        self.close_btn.setProperty("variant", "primary")
        self.close_btn.setAutoDefault(False)
        self.close_btn.setMinimumWidth(78)
        self.close_btn.clicked.connect(self.accept)
        fl.addWidget(self.close_btn)
        root.addWidget(footer)

    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QDialog#aiAnalysisDialog {{ background: {c['bg']}; }}
        QFrame#aiHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QLabel#aiEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QLabel#aiTitle {{ font-size: 20px; font-weight: 700; color: {c['text']}; }}
        QLabel#aiMeta {{ color: {c['text_secondary']}; font-size: 11px; }}
        QFrame#aiFooter {{ background: {c['toolbar']}; border: none; border-top: 1px solid {c['toolbar_border']}; }}
        QFrame#aiDemoNote {{ background: #FFF8E8; border: 1px solid #F0D9A8; border-radius: 3px; }}
        QLabel#aiDemoNoteText {{ color: {c['warning']}; font-size: 11px; }}
        QTextBrowser#aiReportView {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; color: {c['text']}; selection-background-color: {c['accent']}; selection-color: #FFFFFF; }}
        QPlainTextEdit#aiPlainView {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; color: {c['text']}; font-family: "{c['font_mono']}"; font-size: 11px; }}
        QLabel#aiStatus {{ font-size: 10px; }}
        """

    def _doc_css(self) -> str:
        c = self._c
        return f"""
        h1 {{ color: {c['text']}; font-size: 22px; font-weight: 700; margin-top: 6px; margin-bottom: 8px; }}
        h2 {{ color: {c['text']}; font-size: 17px; font-weight: 700; margin-top: 18px; margin-bottom: 6px; }}
        h3 {{ color: {c['text_secondary']}; font-size: 14px; font-weight: 700; margin-top: 12px; margin-bottom: 4px; }}
        p {{ color: {c['text']}; font-size: 13px; margin-top: 3px; margin-bottom: 6px; }}
        li {{ color: {c['text']}; font-size: 13px; margin-top: 2px; margin-bottom: 2px; }}
        blockquote {{ color: {c['text_secondary']}; background-color: {c['panel_alt']}; margin-left: 0px; margin-right: 0px; }}
        code {{ font-family: "{c['font_mono']}"; font-size: 12px; color: {c['text']}; background-color: {c['panel_alt']}; }}
        pre {{ font-family: "{c['font_mono']}"; font-size: 12px; color: {c['text']}; background-color: {c['panel_alt']}; }}
        th {{ background-color: {c['panel_alt']}; color: {c['text_secondary']}; font-size: 12px; }}
        td {{ color: {c['text']}; font-size: 12px; }}
        a {{ color: {c['accent']}; }}
        """

    # ------------------------------------------------------------------ 正文
    def _apply_markdown(self) -> None:
        """用 setMarkdown 安全渲染（不使用 setHtml）；渲染为空时回退到纯文本。"""
        try:
            doc = self.markdown_view.document()
            doc.setDefaultStyleSheet(self._doc_css())
            self.markdown_view.setMarkdown(self._safe_markdown)
            rendered = self.markdown_view.toPlainText().strip()
        except Exception:
            rendered = ""
        self._body_rendered = bool(rendered)
        if not rendered:
            self._plain_mode = True
            self.body_stack.setCurrentIndex(1)
            self.mode_btn.setText("Markdown 排版")
        else:
            self._plain_mode = False
            self.body_stack.setCurrentIndex(0)
            self.mode_btn.setText("纯文本")

    def _toggle_plain_mode(self, *_args) -> None:
        self._plain_mode = not self._plain_mode
        if self._plain_mode:
            self.body_stack.setCurrentIndex(1)
            self.mode_btn.setText("Markdown 排版")
            self.mode_btn.setToolTip("切回 Markdown 排版视图")
        else:
            self.body_stack.setCurrentIndex(0)
            self.mode_btn.setText("纯文本")
            self.mode_btn.setToolTip("切换到纯文本 Markdown 源码（纯文本回退）")

    def _on_anchor_clicked(self, _url) -> None:
        # 离线报告：不打开任何外部链接，不发起网络请求
        self._set_status("已禁用外部链接：AI 报告为离线文本，不会访问网络。", "warn", auto_reset=2600)

    # ------------------------------------------------------------------ 导出 / 复制
    def analysis_markdown(self) -> str:
        """AI 返回的原始分析正文（Markdown）。"""
        return self._raw_markdown

    def full_markdown(self) -> str:
        """完整报告（标题 + 元信息 + 免责声明 + AI 正文），用于复制与保存。"""
        metrics = self._result.get("metrics") if isinstance(self._result.get("metrics"), dict) else {}
        total_pct = _bt_total_return_pct(self._result, metrics)
        ann_pct = _bt_annualized_return(self._result, metrics)
        lstats = _bt_long_short_stats(self._result, metrics)
        long_profit = _finite_or_none(lstats.get("long_profit"))
        short_profit = _finite_or_none(lstats.get("short_profit"))

        def _pct_text(v: Optional[float]) -> str:
            return "—" if v is None else f"{v:+.2f}%"

        lines = [
            "# AI 回测分析报告",
            "",
            "- 方案：%s%s" % (self._scheme_name, ("（%s）" % self._scheme_id) if self._scheme_id else ""),
            "- 标的：%s" % (", ".join(str(item) for item in self._symbols) or "—"),
            "- 周期：%s" % self._timeframe,
            "- 累计收益：%s" % _pct_text(total_pct),
            "- 年化收益：%s" % _pct_text(ann_pct),
            "- 多仓盈利：%s" % _bt_profit_text(long_profit),
            "- 空仓盈利：%s" % _bt_profit_text(short_profit),
            "- 模型：%s" % self._model,
            "- 生成时间：%s" % self._generated_text,
            "- 耗时：%s" % self._elapsed_text,
        ]
        if self._usage_text:
            lines.append("- Token 使用：%s" % self._usage_text)
        if self._source_is_demo:
            lines.append("- 数据源：合成演示数据（synthetic，仅功能验证）")
        else:
            lines.append("- 数据源：%s" % self._source_display)
        if self._cached:
            lines.append("- 说明：本报告由同一 result_id 的 AI 分析缓存展示")
        if self._result.get("result_id"):
            lines.append("- 结果 ID：%s" % self._result.get("result_id"))
        lines.extend(
            [
                "",
                "> 说明：本报告由 AI 根据回测结果自动生成，仅供研究参考，不构成任何投资建议；AI 输出可能存在错误，请结合原始回测数据自行判断。",
                "",
                "---",
                "",
                self._raw_markdown.rstrip(),
                "",
            ]
        )
        return "\n".join(lines)

    def default_save_path(self) -> str:
        base = self._last_dir or str(Path.cwd())
        return str(Path(base) / self._filename)

    def _on_copy(self, *_args) -> None:
        text = self.full_markdown()
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError("剪贴板不可用")
            clipboard.setText(text)
            self._set_status("已复制完整报告到剪贴板（Markdown，含标题与元信息）", "success", auto_reset=2400)
        except Exception as exc:
            self._set_status("复制失败：%s" % _redact_sensitive(exc), "error")

    def _on_save(self, *_args) -> None:
        default_path = self.default_save_path()
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "保存 AI 分析报告",
            default_path,
            "Markdown 文件 (*.md);;所有文件 (*)",
        )
        if not path:
            return
        path = str(path)
        if not path.lower().endswith((".md", ".markdown", ".txt")):
            path += ".md"
        try:
            Path(path).write_text(self.full_markdown(), encoding="utf-8")
            self._last_dir = str(Path(path).parent)
            self._last_saved_path = path
            self._set_status("已保存 Markdown：%s" % path, "success")
        except Exception as exc:
            self._set_status("保存失败：%s" % _redact_sensitive(exc), "error")

    # ------------------------------------------------------------------ 状态
    def _set_status(self, text: str, tone: str = "muted", *, auto_reset: int = 0) -> None:
        c = self._c
        color = {
            "success": c.get("up", "#199C61"),
            "error": c.get("down", "#D94A4F"),
            "warn": c.get("warning", "#BE7A12"),
            "accent": c.get("accent", "#1F6FD6"),
            "muted": c.get("muted", "#7B8797"),
        }.get(tone, c.get("muted", "#7B8797"))
        text = str(text or "")
        self.status_lbl.setText(text)
        self.status_lbl.setToolTip(text)
        self.status_lbl.setStyleSheet(f"color: {color};")
        if auto_reset > 0:
            self._status_seq += 1
            seq = self._status_seq
            QTimer.singleShot(auto_reset, lambda: self._reset_status(seq))

    def _reset_status(self, seq: int) -> None:
        if seq != self._status_seq:
            return
        self.status_lbl.setText(self._default_hint)
        self.status_lbl.setToolTip(self._default_hint)
        self.status_lbl.setStyleSheet(f"color: {self._c.get('muted', '#7B8797')};")
