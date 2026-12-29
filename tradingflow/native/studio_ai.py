"""原生策略工坊 v4 · AI 优化对话框（方案提案 / diff / 应用草稿）。

流程
====
* ``AIOptimizeDialog`` 显示当前方案概要、可选优化目标（≤500 字）、可选附带最近回测结果；
* 点击「开始 AI 优化」→ 后台 ``run_async(bridge.ai_optimize_scheme(payload))``；
* 返回 ``{ok, proposal: {scheme, summary, changes, warnings}, base_scheme_id, model, elapsed_ms, generated_at}``；
* 展示摘要、变更列表、warnings、拟议方案概览 + 可折叠 JSON；「应用到草稿」把 proposal 发回
  ``FactorStudioDialog._apply_ai_proposal``（保留当前 draft id、不自动保存/回测），或「放弃」关闭。
* 未配置 AI（``AI_NOT_CONFIGURED`` / message 暗示未配置 / ``bridge.ai_settings().configured == False``）时，
  显示指引并出现次要按钮 **「本地演示优化（非 AI）」**：以相同 payload + ``"demo": True`` 调用
  ``bridge.ai_optimize_scheme``（后端本地确定性微调），返回的提案在 UI 顶部显著标注
  ``本地演示提案（非真实 AI 模型）``；正常 AI 调用不传 demo。
* 失败统一友好中文 + 脱敏；关闭安全（请求在途时忽略关闭，避免回调打到已销毁对话框）。
* 仅 QtCore/QtGui/QtWidgets；配色/字体来自 theme（MT5 Light）。
"""
from __future__ import annotations

import copy
import json
import math
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import theme
from ..indicators.custom_formula import CUSTOM_FORMULA_MAX_EXPR_LEN, validate_formula_expr
from .ai_errors import (
    UNCONFIGURED_TEXT as _UNCONFIGURED_TEXT,
    ai_elapsed_text as _ai_elapsed_text,
    ai_error_code as _ai_error_code,
    ai_error_text as _ai_error_text,
    ai_generated_at_text as _ai_generated_at_text,
    ai_is_unconfigured as _ai_is_unconfigured,
    redact_sensitive as _redact_sensitive,
)
from .bridge import error_text, run_async

__all__ = ["AIOptimizeDialog", "merge_proposal_scheme", "validate_proposal_scheme", "formula_client_errors"]

_TIMEFRAMES = ("1m", "5m", "15m", "1h", "4h", "1d")
_OPS = (">", ">=", "<", "<=", "cross_above", "cross_below")
_SIGNAL_KEYS = ("long_entry", "short_entry", "long_exit", "short_exit")
_SIGNAL_TITLES = {"long_entry": "多头入场", "short_entry": "空头入场", "long_exit": "平多", "short_exit": "平空"}
_FACTOR_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_MAX_INSTRUCTION = 500
_REPLACE_KEYS = ("name", "description", "timeframe", "symbols", "tags", "factors", "signals")


# ---------------------------------------------------------------------------
# 提案合并 / 校验（客户端兜底）
# ---------------------------------------------------------------------------
def merge_proposal_scheme(current: Any, proposed: Any) -> Optional[Dict[str, Any]]:
    """把 proposal.scheme 合并到当前草稿：替换已知字段、缺省沿用当前、强制保留当前 id。"""
    if not isinstance(proposed, dict):
        return None
    base = copy.deepcopy(current) if isinstance(current, dict) else {}
    out = copy.deepcopy(base)
    for key in _REPLACE_KEYS:
        if key in proposed and proposed.get(key) is not None:
            out[key] = copy.deepcopy(proposed.get(key))
    out["id"] = str(base.get("id") or proposed.get("id") or "")
    out["schema_version"] = 1
    return out


def _validate_condition(cond: Any, path: str, fids: set, errors: List[str], depth: int = 0) -> None:
    if depth > 32:
        errors.append("%s 条件嵌套过深（最多 32 层）" % path)
        return
    if not isinstance(cond, dict) or not cond:
        errors.append("%s 必须是非空对象" % path)
        return
    keys = set(cond.keys())
    if "all" in keys or "any" in keys:
        mode = "all" if "all" in keys else "any"
        extra = sorted(str(k) for k in keys - {mode})
        if extra:
            errors.append("%s.%s 含多余字段：%s" % (path, mode, ", ".join(extra)))
        children = cond.get(mode)
        if not isinstance(children, list) or not children:
            errors.append("%s.%s 必须是非空数组" % (path, mode))
            return
        for i, child in enumerate(children):
            _validate_condition(child, "%s.%s[%d]" % (path, mode, i), fids, errors, depth + 1)
        return
    if "not" in keys:
        extra = sorted(str(k) for k in keys - {"not"})
        if extra:
            errors.append("%s.not 含多余字段：%s" % (path, ", ".join(extra)))
        _validate_condition(cond.get("not"), path + ".not", fids, errors, depth + 1)
        return
    allowed = {"left", "op", "right"}
    if not (keys & allowed):
        errors.append("%s 条件节点非法（需 all/any/not 或 left/op/right）" % path)
        return
    extra = sorted(str(k) for k in keys - allowed)
    if extra:
        errors.append("%s 含未知字段：%s" % (path, ", ".join(extra)))
    for key in ("left", "op", "right"):
        if key not in cond:
            errors.append("%s 缺少 %s" % (path, key))
    left = cond.get("left")
    if "left" in cond:
        if not isinstance(left, str) or left not in fids:
            errors.append("%s.left 引用了不存在的因子：%r" % (path, left))
    if "op" in cond and cond.get("op") not in _OPS:
        errors.append("%s.op 非法：%r" % (path, cond.get("op")))
    if "right" in cond:
        right = cond.get("right")
        if isinstance(right, dict):
            extra_r = sorted(str(k) for k in set(right.keys()) - {"factor"})
            if extra_r:
                errors.append("%s.right 含未知字段：%s" % (path, ", ".join(extra_r)))
            rf = right.get("factor")
            if not isinstance(rf, str) or rf not in fids:
                errors.append("%s.right 引用了不存在的因子：%r" % (path, rf))
        elif isinstance(right, bool) or not isinstance(right, (int, float)):
            errors.append('%s.right 必须是数字或 {"factor": "因子 id"}' % path)
        elif not math.isfinite(float(right)):
            errors.append("%s.right 必须是有限数字" % path)


_EXTENDED_FORMULA_RE = re.compile(r"\b(?:community|hl2|hlc3|ohlc4)\b")


def formula_client_errors(formula: Any) -> List[str]:
    """客户端公式兜底校验。

    v5.0：含 community(...) / hl2 / hlc3 / ohlc4 的公式由后端
    ``validate_factor_formula`` / 因子引擎权威校验；本地只做空值、长度、控制字符、
    括号配对与 community 调用形态的基础检查。其它（纯基础 DSL）保持原严格校验。
    """
    if not isinstance(formula, str):
        return ["公式表达式必须为字符串"]
    text = formula.strip()
    if not text:
        return ["公式表达式不能为空"]
    if len(text) > CUSTOM_FORMULA_MAX_EXPR_LEN:
        return ["公式表达式过长（上限 %d 字符）" % CUSTOM_FORMULA_MAX_EXPR_LEN]
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return ["公式表达式不能包含换行/控制字符"]
    if not _EXTENDED_FORMULA_RE.search(text):
        return validate_formula_expr(text)
    errors: List[str] = []
    if text.count("(") != text.count(")"):
        errors.append("公式括号不匹配")
    if "community" in text:
        for match in re.finditer(r"community\s*\(([^()]*)\)", text):
            inner = match.group(1).strip()
            parts = [part.strip() for part in inner.split(",")]
            if len(parts) < 2 or not all(p.startswith('"') and p.endswith('"') and len(p) >= 2 for p in parts[:2]):
                errors.append('community(...) 需为 community("指标id", "输出名", 输入默认值...) 形式')
                break
    return errors


def validate_proposal_scheme(scheme: Any) -> List[str]:
    """拟议方案（合并后）的客户端兜底校验：factors 数组、id 唯一、signals 可解析、引用因子存在。"""
    errors: List[str] = []
    if not isinstance(scheme, dict):
        return ["拟议方案必须是对象"]
    factors = scheme.get("factors")
    fids: set = set()
    if not isinstance(factors, list) or not factors:
        errors.append("factors 必须是非空数组")
    else:
        for i, factor in enumerate(factors):
            if not isinstance(factor, dict):
                errors.append("factors[%d] 必须是对象" % i)
                continue
            fid = factor.get("id")
            if not isinstance(fid, str) or not _FACTOR_ID_RE.match(fid):
                errors.append("factors[%d].id 非法：%r（需小写字母开头，2–32 位小写字母/数字/下划线）" % (i, fid))
                continue
            if fid in fids:
                errors.append("因子 id 重复：%s" % fid)
            fids.add(fid)
            if not isinstance(factor.get("name"), str) or not factor.get("name", "").strip():
                errors.append("因子 %s 缺少 name" % fid)
            fkind = factor.get("kind")
            is_formula = str(fkind or "") == "formula" or factor.get("formula") not in (None, "")
            if is_formula:
                if fkind not in (None, "", "formula"):
                    errors.append("因子 %s 提供了 formula 但 kind=%r（应为 formula）" % (fid, fkind))
                if factor.get("indicator") not in (None, ""):
                    errors.append("因子 %s 是 formula 因子，不能同时包含 indicator" % fid)
                raw_params = factor.get("params")
                if isinstance(raw_params, dict) and raw_params:
                    errors.append("因子 %s 是 formula 因子，params 必须为空或省略" % fid)
                elif raw_params is not None and not isinstance(raw_params, dict):
                    errors.append("因子 %s 的 params 必须为空对象或省略（formula 因子）" % fid)
                raw_formula = factor.get("formula")
                if not isinstance(raw_formula, str) or not raw_formula.strip():
                    errors.append("因子 %s 缺少非空 formula 表达式" % fid)
                else:
                    for ferr in formula_client_errors(raw_formula):
                        errors.append("因子 %s 的 formula 非法：%s" % (fid, ferr))
            else:
                if not isinstance(factor.get("indicator"), str) or not factor.get("indicator", "").strip():
                    errors.append("因子 %s 缺少 indicator" % fid)
                if "params" in factor and not isinstance(factor.get("params"), dict):
                    errors.append("因子 %s 的 params 必须是对象" % fid)
    signals = scheme.get("signals")
    if not isinstance(signals, dict):
        errors.append("signals 必须是对象")
    else:
        for key in signals:
            if key not in _SIGNAL_KEYS:
                errors.append("signals 含未知信号键：%s" % key)
        if not any(k in signals for k in ("long_entry", "short_entry")):
            errors.append("signals 至少需要 long_entry 或 short_entry 之一（至少一个入场信号）")
        for key in _SIGNAL_KEYS:
            if key not in signals:
                continue
            _validate_condition(signals.get(key), "signals.%s" % key, fids, errors)
    name = scheme.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append("name 不能为空")
    elif len(name.strip()) > 80:
        errors.append("name 不能超过 80 个字符")
    tf = scheme.get("timeframe")
    if tf not in _TIMEFRAMES:
        errors.append("timeframe 非法：%r" % tf)
    syms = scheme.get("symbols")
    if not isinstance(syms, list) or not syms or any(not isinstance(s, str) or not s.strip() for s in syms):
        errors.append("symbols 必须是非空字符串数组")
    tags = scheme.get("tags")
    if tags is not None and (not isinstance(tags, list) or any(not isinstance(t, str) for t in tags)):
        errors.append("tags 必须是字符串数组")
    return errors


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _compact_backtest(result: Any) -> Dict[str, Any]:
    """把完整回测结果压缩为优化 payload 的 backtest 部分（指标 + 精简交易样本）。"""
    res = result if isinstance(result, dict) else {}
    trades = res.get("trades") if isinstance(res.get("trades"), list) else []
    compact_trades: List[Dict[str, Any]] = []
    for trade in trades[-20:]:
        if not isinstance(trade, dict):
            continue
        compact_trades.append(
            {
                "symbol": trade.get("symbol"),
                "side": trade.get("side"),
                "entry_time": trade.get("entry_time"),
                "exit_time": trade.get("exit_time"),
                "pnl": trade.get("pnl"),
                "pnl_pct": trade.get("pnl_pct"),
                "exit_reason": trade.get("exit_reason"),
                "bars_held": trade.get("bars_held"),
            }
        )
    metrics = res.get("metrics") if isinstance(res.get("metrics"), dict) else {}
    return {
        "result_id": res.get("result_id"),
        "scheme_id": res.get("scheme_id"),
        "created_at": res.get("created_at"),
        "timeframe": res.get("timeframe"),
        "symbols": list(res.get("symbols") or []) if isinstance(res.get("symbols"), list) else [],
        "source": res.get("source"),
        "source_is_demo": bool(res.get("source_is_demo")),
        "metrics": copy.deepcopy(metrics),
        "trades": compact_trades,
        "trade_count": len(trades),
    }


def _fmt_change_value(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return ("%g" % value) if isinstance(value, float) else str(value)
    if isinstance(value, str):
        return value
    try:
        text = json.dumps(value, ensure_ascii=False)
    except Exception:
        text = str(value)
    return text


def _friendly_optimize_error(message: Any, info: Any) -> str:
    code = _ai_error_code(info).upper()
    if _ai_is_unconfigured(message, info) or code == "AI_NOT_CONFIGURED":
        return _UNCONFIGURED_TEXT
    text = _ai_error_text(message, info)
    # 再兜底：错误详情里若含请求头/认证信息，彻底隐藏（不只替换 key）。
    text = re.sub(r"(?i)\bAuthorization\s*[:：]\s*(?:Bearer\s+)?[^\s，。;；]+", "认证信息已隐藏", text)
    text = re.sub(r"(?i)\bBearer\s+[^\s，。;；]+", "Bearer ***", text)
    if code in ("AI_INVALID_RESPONSE", "AI_INVALID_PROPOSAL") and (
        not str(message or "").strip() or "AI 分析请求失败" in text
    ):
        return "AI 返回的优化提案无法解析，请重试。"
    return text


def _signal_summary(cond: Any, depth: int = 0) -> str:
    if depth > 20 or not isinstance(cond, dict):
        return "自定义"
    if "all" in cond and isinstance(cond.get("all"), list):
        return "ALL ×%d" % len(cond.get("all") or [])
    if "any" in cond and isinstance(cond.get("any"), list):
        return "ANY ×%d" % len(cond.get("any") or [])
    if "not" in cond:
        return "NOT ×1"
    if "left" in cond:
        return "单条件"
    return "自定义"


def _params_text(params: Any) -> str:
    if not isinstance(params, dict) or not params:
        return "无参数"
    parts = []
    for k, v in params.items():
        if isinstance(v, float) and v.is_integer():
            parts.append("%s=%d" % (k, int(v)))
        elif isinstance(v, (int, float, str)):
            parts.append("%s=%s" % (k, v))
        else:
            parts.append("%s=%s" % (k, json.dumps(v, ensure_ascii=False)))
    return ", ".join(parts)


def _factor_overview_text(factor: Dict[str, Any]) -> str:
    """方案概览中的因子一行：formula 因子展示自定义公式，旧指标因子保持原样。"""
    fid = str(factor.get("id") or "?")
    name = str(factor.get("name") or "")
    fkind = factor.get("kind")
    if str(fkind or "") == "formula" or factor.get("formula") not in (None, ""):
        formula = " ".join(str(factor.get("formula") or "").split())
        return "%s %s（自定义公式：%s）" % (fid, name, formula)
    return "%s %s（%s%s）" % (
        fid,
        name,
        factor.get("indicator") or "—",
        (", " + _params_text(factor.get("params"))) if factor.get("params") else "",
    )


# ---------------------------------------------------------------------------
# AIOptimizeDialog
# ---------------------------------------------------------------------------
class AIOptimizeDialog(QDialog):
    """AI 优化：目标输入 → 异步提案 → 摘要/变更/warnings/概览 → 应用到草稿或放弃。"""

    proposalApplied = Signal(object)

    def __init__(
        self,
        *,
        bridge: Any,
        scheme: Dict[str, Any],
        scheme_id: Optional[str] = None,
        is_new: bool = False,
        parent: Optional[QWidget] = None,
        ui: Optional[Dict[str, Any]] = None,
        latest_result: Any = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("aiOptimizeDialog")
        self.setModal(True)
        self.setWindowTitle("AI 优化方案")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setSizeGripEnabled(True)
        self.bridge = bridge
        self._ui = ui or {}
        self._c = theme.palette(self._ui)
        self._scheme: Dict[str, Any] = copy.deepcopy(scheme) if isinstance(scheme, dict) else {}
        self._is_new = bool(is_new)
        self._scheme_id: Optional[str] = scheme_id if scheme_id else (None if is_new else (self._scheme.get("id") or None))
        if self._scheme_id:
            self._scheme_id = str(self._scheme_id)
        self._current_id = str(self._scheme.get("id") or "")
        # 最近回测（仅已保存方案且有结果时）
        latest = latest_result if isinstance(latest_result, dict) else None
        if latest is None and self._scheme_id and not is_new:
            try:
                getter = getattr(bridge, "latest_result", None)
                if callable(getter):
                    raw = getter(self._scheme_id)
                    latest = raw if isinstance(raw, dict) else None
            except Exception:
                latest = None
        self._latest_result: Optional[Dict[str, Any]] = latest if isinstance(latest, dict) and latest else None
        # AI 配置状态（未配置 → 直接提供本地演示入口）
        self._ai_configured: Optional[bool] = None
        try:
            getter = getattr(bridge, "ai_settings", None)
            if callable(getter):
                settings = getter() or {}
                if isinstance(settings, dict) and "configured" in settings:
                    self._ai_configured = bool(settings.get("configured"))
        except Exception:
            self._ai_configured = None
        self._demo_available: bool = self._ai_configured is False
        self._demo_requested = False
        self._is_demo_proposal = False

        self._running = False
        self._token = 0
        self._proposal_raw: Optional[Dict[str, Any]] = None
        self._proposal_data: Optional[Dict[str, Any]] = None
        self._merged_scheme: Optional[Dict[str, Any]] = None
        self._validation_errors: List[str] = []
        self._applied_proposal: Optional[Dict[str, Any]] = None
        self.applied_demo = False
        self._syncing_text = False
        self._status_reset_seq = 0

        self.setMinimumSize(760, 560)
        width, height = 920, 760
        try:
            screen = QApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                width = max(760, min(width, avail.width() - 60))
                height = max(560, min(height, avail.height() - 70))
        except Exception:
            pass
        self.resize(width, height)
        self._build_ui()
        self.setStyleSheet(self._build_qss())
        self._refresh_header_meta()
        self._update_buttons()
        self.stack.setCurrentIndex(0)

    # ------------------------------------------------------------------ 属性
    @property
    def applied_proposal(self) -> Optional[Dict[str, Any]]:
        return self._applied_proposal

    @property
    def demo_used(self) -> bool:
        return bool(self._is_demo_proposal and self._proposal_data is not None)

    # ------------------------------------------------------------------ 样式
    def _build_qss(self) -> str:
        c = self._c
        return f"""
        QDialog#aiOptimizeDialog {{ background: {c['bg']}; }}
        QFrame#aiOptHeader {{ background: #FFFFFF; border: none; border-bottom: 1px solid {c['toolbar_border']}; }}
        QFrame#aiOptFooter {{ background: {c['toolbar']}; border: none; border-top: 1px solid {c['toolbar_border']}; }}
        QLabel#aiOptEyebrow {{ font-size: 9px; font-weight: 700; color: {c['muted']}; letter-spacing: 1px; }}
        QLabel#aiOptTitle {{ font-size: 20px; font-weight: 700; color: {c['text']}; }}
        QLabel#aiOptMeta {{ font-size: 11px; color: {c['text_secondary']}; }}
        QFrame#aiOptCard {{ background: {c['panel']}; border: 1px solid {c['border_light']}; border-radius: 4px; }}
        QFrame#aiOptError {{ background: {c['down_soft']}; border: 1px solid #F1C2C4; border-radius: 4px; }}
        QLabel#aiOptErrorText {{ color: {c['down']}; font-size: 11px; }}
        QFrame#aiOptDemoBanner {{ background: #FFF4DE; border: 1px solid #E8CC96; border-radius: 4px; }}
        QLabel#aiOptDemoTitle {{ color: {c['warning']}; font-size: 13px; font-weight: 700; }}
        QLabel#aiOptWarn {{ color: {c['warning']}; font-size: 11px; }}
        QFrame#aiOptWarn {{ background: #FFF8E8; border: 1px solid #F0D9A8; border-radius: 4px; }}
        QLabel#aiOptSummary {{ color: {c['text']}; font-size: 12px; }}
        QLabel#aiOptSection {{ color: {c['text']}; font-size: 12px; font-weight: 700; }}
        QLabel#aiOptHint {{ color: {c['muted']}; font-size: 10px; }}
        QLabel#aiOptField {{ color: {c['text_secondary']}; font-size: 11px; }}
        QLabel#aiOptStatus {{ color: {c['muted']}; font-size: 10px; }}
        QPlainTextEdit#aiOptJson {{ background: {c['panel_alt']}; border: 1px solid {c['border_light']}; border-radius: 3px; color: {c['text_secondary']}; font-family: "{c['font_mono']}"; font-size: 10px; }}
        QTableWidget#aiOptChanges {{ background: {c['panel']}; border: 1px solid {c['border_light']}; }}
        QProgressBar#aiOptBusy {{ background: {c['border_light']}; border: none; border-radius: 0; min-height: 3px; max-height: 3px; }}
        QProgressBar#aiOptBusy::chunk {{ background: {c['accent']}; border-radius: 0; }}
        QScrollArea#aiOptScroll {{ background: transparent; border: none; }}
        QScrollArea#aiOptScroll > QWidget > QWidget {{ background: transparent; }}
        """

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        c = self._c
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame(self)
        header.setObjectName("aiOptHeader")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(20, 10, 12, 9)
        hl.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        eyebrow = QLabel("AI SCHEME OPTIMIZER", header)
        eyebrow.setObjectName("aiOptEyebrow")
        eyebrow.setFont(theme.font(9, bold=True, ui=self._ui))
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.title_label = QLabel("AI 优化方案", header)
        self.title_label.setObjectName("aiOptTitle")
        self.title_label.setFont(theme.font(20, bold=True, ui=self._ui))
        title_row.addWidget(self.title_label)
        self.title_badge = QLabel("提案不自动保存", header)
        self.title_badge.setProperty("role", "badge-blue")
        self.title_badge.setFont(theme.font(9, bold=True, ui=self._ui))
        title_row.addWidget(self.title_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        titles.addWidget(eyebrow)
        titles.addLayout(title_row)
        top.addLayout(titles)
        top.addStretch(1)
        self.close_x_btn = QPushButton("×", header)
        self.close_x_btn.setProperty("variant", "close-btn")
        self.close_x_btn.setFixedSize(28, 28)
        self.close_x_btn.setAutoDefault(False)
        self.close_x_btn.setToolTip("取消并关闭（Esc）")
        self.close_x_btn.clicked.connect(self._on_cancel)
        top.addWidget(self.close_x_btn, 0, Qt.AlignmentFlag.AlignTop)
        hl.addLayout(top)
        self.header_meta_lbl = QLabel("", header)
        self.header_meta_lbl.setObjectName("aiOptMeta")
        self.header_meta_lbl.setWordWrap(True)
        self.header_meta_lbl.setFont(theme.font(11, ui=self._ui))
        hl.addWidget(self.header_meta_lbl)
        root.addWidget(header)

        self.stack = QStackedWidget(self)
        self.stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self.stack.addWidget(self._build_input_page())
        self.stack.addWidget(self._build_proposal_page())
        root.addWidget(self.stack, 1)

        footer = QFrame(self)
        footer.setObjectName("aiOptFooter")
        fv = QVBoxLayout(footer)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(0)
        self.busy_bar = QProgressBar(footer)
        self.busy_bar.setObjectName("aiOptBusy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedHeight(3)
        self.busy_bar.hide()
        fv.addWidget(self.busy_bar)
        fh = QHBoxLayout()
        fh.setContentsMargins(18, 8, 14, 8)
        fh.setSpacing(8)
        self.status_lbl = QLabel("AI 只生成优化提案，不会自动保存或回测。", footer)
        self.status_lbl.setObjectName("aiOptStatus")
        self.status_lbl.setFont(theme.font(10, ui=self._ui))
        self.status_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        fh.addWidget(self.status_lbl, 1)
        self.demo_btn = QPushButton("本地演示优化（非 AI）", footer)
        self.demo_btn.setObjectName("aiOptimizeDemoBtn")
        self.demo_btn.setAutoDefault(False)
        self.demo_btn.setMinimumWidth(158)
        self.demo_btn.setToolTip("不调用 AI；以相同方案/目标/回测请求后端本地确定性微调，生成可预览的演示提案（demo=true）")
        self.demo_btn.clicked.connect(self._on_demo_clicked)
        fh.addWidget(self.demo_btn)
        self.cancel_btn = QPushButton("关闭", footer)
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setMinimumWidth(78)
        self.cancel_btn.clicked.connect(self._on_cancel)
        fh.addWidget(self.cancel_btn)
        self.apply_btn = QPushButton("应用到草稿", footer)
        self.apply_btn.setProperty("variant", "primary")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.setMinimumWidth(104)
        self.apply_btn.setToolTip("把拟议方案应用到当前草稿（保留当前方案 ID；不保存、不自动回测）")
        self.apply_btn.clicked.connect(self._on_apply)
        fh.addWidget(self.apply_btn)
        self.start_btn = QPushButton("开始 AI 优化", footer)
        self.start_btn.setProperty("variant", "primary")
        self.start_btn.setAutoDefault(False)
        self.start_btn.setMinimumWidth(116)
        self.start_btn.setToolTip("调用智能体 API 分析当前草稿与最近回测，生成优化提案（不保存）")
        self.start_btn.clicked.connect(self._on_start_clicked)
        fh.addWidget(self.start_btn)
        fv.addLayout(fh)
        root.addWidget(footer)

    def _scroll_page(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea(self)
        scroll.setObjectName("aiOptScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    def _build_input_page(self) -> QWidget:
        content = QWidget()
        content.setObjectName("aiOptInputContent")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(8)

        intro = QLabel(
            "让 AI 分析当前草稿与最近回测，提出因子 / 参数 / 信号逻辑优化建议。"
            "AI 只生成提案，不会自动保存或自动回测；应用前请自行核对。",
            content,
        )
        intro.setObjectName("aiOptSummary")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        summary_card = QFrame(content)
        summary_card.setObjectName("aiOptCard")
        scl = QVBoxLayout(summary_card)
        scl.setContentsMargins(12, 9, 12, 9)
        scl.setSpacing(4)
        scl_title = QLabel("当前方案概要", summary_card)
        scl_title.setObjectName("aiOptSection")
        scl.addWidget(scl_title)
        self.scheme_summary_label = QLabel("", summary_card)
        self.scheme_summary_label.setObjectName("aiOptSummary")
        self.scheme_summary_label.setWordWrap(True)
        self.scheme_summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.scheme_summary_label.setFont(theme.font(11, ui=self._ui))
        scl.addWidget(self.scheme_summary_label)
        lay.addWidget(summary_card)

        card = QFrame(content)
        card.setObjectName("aiOptCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 9, 12, 9)
        cl.setSpacing(5)
        row = QHBoxLayout()
        row.setSpacing(6)
        lbl = QLabel("优化目标（可选）", card)
        lbl.setObjectName("aiOptSection")
        row.addWidget(lbl)
        row.addStretch(1)
        self.char_count_lbl = QLabel("0 / 500", card)
        self.char_count_lbl.setObjectName("aiOptHint")
        row.addWidget(self.char_count_lbl)
        cl.addLayout(row)
        self.instruction_edit = QPlainTextEdit(card)
        self.instruction_edit.setPlaceholderText("例如：提高收益回撤比，同时减少交易次数 / 降低回撤……（最多 500 字）")
        self.instruction_edit.setFixedHeight(80)
        self.instruction_edit.setFont(theme.font(11, ui=self._ui))
        self.instruction_edit.setTabChangesFocus(True)
        self.instruction_edit.textChanged.connect(self._on_instruction_changed)
        cl.addWidget(self.instruction_edit)
        self.instruction_hint = QLabel("留空则让 AI 基于回测指标与信号结构自行判断优化方向。", card)
        self.instruction_hint.setObjectName("aiOptHint")
        self.instruction_hint.setWordWrap(True)
        cl.addWidget(self.instruction_hint)
        lay.addWidget(card)

        opt_card = QFrame(content)
        opt_card.setObjectName("aiOptCard")
        ol = QVBoxLayout(opt_card)
        ol.setContentsMargins(12, 9, 12, 9)
        ol.setSpacing(4)
        self.use_backtest_cb = QCheckBox("参考最近回测结果", opt_card)
        self.use_backtest_cb.setFont(theme.font(11, ui=self._ui))
        self.use_backtest_cb.setToolTip("勾选后把最近回测的 result_id / 指标 / 精简交易样本随 payload 的 backtest 字段发送")
        ol.addWidget(self.use_backtest_cb)
        self.backtest_hint_lbl = QLabel("", opt_card)
        self.backtest_hint_lbl.setObjectName("aiOptHint")
        self.backtest_hint_lbl.setWordWrap(True)
        ol.addWidget(self.backtest_hint_lbl)
        self.send_hint_lbl = QLabel("", opt_card)
        self.send_hint_lbl.setObjectName("aiOptHint")
        self.send_hint_lbl.setWordWrap(True)
        ol.addWidget(self.send_hint_lbl)
        self.use_backtest_cb.toggled.connect(lambda _checked: self._refresh_header_meta())
        lay.addWidget(opt_card)

        self.input_error_banner = QFrame(content)
        self.input_error_banner.setObjectName("aiOptError")
        el = QHBoxLayout(self.input_error_banner)
        el.setContentsMargins(11, 7, 11, 7)
        self.input_error_label = QLabel("", self.input_error_banner)
        self.input_error_label.setObjectName("aiOptErrorText")
        self.input_error_label.setWordWrap(True)
        self.input_error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.input_error_label.setFont(theme.font(11, ui=self._ui))
        el.addWidget(self.input_error_label, 1)
        self.input_error_banner.hide()
        lay.addWidget(self.input_error_banner)

        self.demo_notice_lbl = QLabel("", content)
        self.demo_notice_lbl.setObjectName("aiOptWarn")
        self.demo_notice_lbl.setWordWrap(True)
        self.demo_notice_lbl.setFont(theme.font(11, ui=self._ui))
        self.demo_notice_lbl.hide()
        lay.addWidget(self.demo_notice_lbl)
        lay.addStretch(1)

        if self._latest_result is not None:
            rid = str(self._latest_result.get("result_id") or "—")
            self.use_backtest_cb.setEnabled(True)
            self.use_backtest_cb.setChecked(True)
            self.backtest_hint_lbl.setText("将附带最近回测的 result_id / 指标 / 精简交易样本（最近 20 笔）：result_id %s。" % rid)
        else:
            self.use_backtest_cb.setEnabled(False)
            self.use_backtest_cb.setChecked(False)
            if self._is_new:
                self.backtest_hint_lbl.setText("当前为新建草稿（尚未保存），暂无最近回测可参考。")
            elif self._scheme_id:
                self.backtest_hint_lbl.setText("当前方案暂无最近回测结果（请先运行一次回测，或先不参考回测直接优化）。")
            else:
                self.backtest_hint_lbl.setText("未指定已保存方案，暂无最近回测可参考。")
        self._refresh_header_meta()
        return self._scroll_page(content)

    def _build_proposal_page(self) -> QWidget:
        content = QWidget()
        content.setObjectName("aiOptProposalContent")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(18, 10, 18, 12)
        lay.setSpacing(8)

        self.demo_banner = QFrame(content)
        self.demo_banner.setObjectName("aiOptDemoBanner")
        dl = QVBoxLayout(self.demo_banner)
        dl.setContentsMargins(12, 8, 12, 8)
        dl.setSpacing(2)
        self.demo_banner_title = QLabel("本地演示提案（非真实 AI 模型）", self.demo_banner)
        self.demo_banner_title.setObjectName("aiOptDemoTitle")
        self.demo_banner_title.setFont(theme.font(13, bold=True, ui=self._ui))
        dl.addWidget(self.demo_banner_title)
        demo_sub = QLabel(
            "本提案由后端本地确定性规则生成（demo=true），用于预览优化流程；未调用任何 AI 模型，不代表真实 AI 判断，也不构成投资建议。",
            self.demo_banner,
        )
        demo_sub.setObjectName("aiOptWarn")
        demo_sub.setWordWrap(True)
        dl.addWidget(demo_sub)
        self.demo_banner.hide()
        lay.addWidget(self.demo_banner)

        self.proposal_meta_lbl = QLabel("", content)
        self.proposal_meta_lbl.setObjectName("aiOptMeta")
        self.proposal_meta_lbl.setWordWrap(True)
        self.proposal_meta_lbl.setFont(theme.font(11, ui=self._ui))
        lay.addWidget(self.proposal_meta_lbl)

        self.proposal_error_banner = QFrame(content)
        self.proposal_error_banner.setObjectName("aiOptError")
        pel = QHBoxLayout(self.proposal_error_banner)
        pel.setContentsMargins(11, 7, 11, 7)
        self.proposal_error_label = QLabel("", self.proposal_error_banner)
        self.proposal_error_label.setObjectName("aiOptErrorText")
        self.proposal_error_label.setWordWrap(True)
        self.proposal_error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.proposal_error_label.setFont(theme.font(11, ui=self._ui))
        pel.addWidget(self.proposal_error_label, 1)
        self.proposal_error_banner.hide()
        lay.addWidget(self.proposal_error_banner)

        # 摘要
        summary_card = QFrame(content)
        summary_card.setObjectName("aiOptCard")
        sl = QVBoxLayout(summary_card)
        sl.setContentsMargins(12, 9, 12, 9)
        sl.setSpacing(4)
        st = QLabel("提案摘要", summary_card)
        st.setObjectName("aiOptSection")
        sl.addWidget(st)
        self.summary_label = QLabel("", summary_card)
        self.summary_label.setObjectName("aiOptSummary")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_label.setFont(theme.font(12, ui=self._ui))
        sl.addWidget(self.summary_label)
        lay.addWidget(summary_card)

        # warnings
        self.warnings_box = QFrame(content)
        self.warnings_box.setObjectName("aiOptWarn")
        wl = QVBoxLayout(self.warnings_box)
        wl.setContentsMargins(11, 7, 11, 7)
        wt = QLabel("注意事项 / 警告", self.warnings_box)
        wt.setObjectName("aiOptWarn")
        wt.setFont(theme.font(11, bold=True, ui=self._ui))
        wl.addWidget(wt)
        self.warnings_label = QLabel("", self.warnings_box)
        self.warnings_label.setObjectName("aiOptWarn")
        self.warnings_label.setWordWrap(True)
        self.warnings_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.warnings_label.setFont(theme.font(11, ui=self._ui))
        wl.addWidget(self.warnings_label)
        self.warnings_box.hide()
        lay.addWidget(self.warnings_box)

        # changes
        self.changes_title_lbl = QLabel("变更列表", content)
        self.changes_title_lbl.setObjectName("aiOptSection")
        lay.addWidget(self.changes_title_lbl)
        self.changes_table = QTableWidget(content)
        self.changes_table.setObjectName("aiOptChanges")
        self.changes_table.setColumnCount(4)
        self.changes_table.setHorizontalHeaderLabels(["因子 / 对象", "字段", "原值 → 新值", "理由"])
        self.changes_table.verticalHeader().setVisible(False)
        self.changes_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.changes_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.changes_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.changes_table.setAlternatingRowColors(True)
        self.changes_table.setShowGrid(False)
        self.changes_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.changes_table.verticalHeader().setDefaultSectionSize(29)
        hh = self.changes_table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        hh.setHighlightSections(False)
        for col, width in ((0, 106), (1, 108), (2, 156)):
            self.changes_table.setColumnWidth(col, width)
        self.changes_table.setMinimumHeight(40)
        self.changes_table.setMaximumHeight(270)
        lay.addWidget(self.changes_table)
        self.changes_empty_lbl = QLabel("AI 未提出字段级变更（见摘要）。", content)
        self.changes_empty_lbl.setObjectName("aiOptHint")
        self.changes_empty_lbl.hide()
        lay.addWidget(self.changes_empty_lbl)

        # overview + JSON
        overview_card = QFrame(content)
        overview_card.setObjectName("aiOptCard")
        ov = QVBoxLayout(overview_card)
        ov.setContentsMargins(12, 9, 12, 9)
        ov.setSpacing(4)
        ot = QLabel("拟议方案概览", overview_card)
        ot.setObjectName("aiOptSection")
        ov.addWidget(ot)
        self.overview_label = QLabel("", overview_card)
        self.overview_label.setObjectName("aiOptSummary")
        self.overview_label.setWordWrap(True)
        self.overview_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.overview_label.setFont(theme.font(11, ui=self._ui))
        ov.addWidget(self.overview_label)
        self.json_toggle_btn = QPushButton("查看拟议方案 JSON", overview_card)
        self.json_toggle_btn.setProperty("variant", "tool")
        self.json_toggle_btn.setAutoDefault(False)
        self.json_toggle_btn.setToolTip("展开/收起诉议方案完整 JSON（可用于对照或贴到 JSON 源码页）")
        self.json_toggle_btn.clicked.connect(self._toggle_json)
        ov.addWidget(self.json_toggle_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.json_view = QPlainTextEdit(overview_card)
        self.json_view.setObjectName("aiOptJson")
        self.json_view.setReadOnly(True)
        self.json_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.json_view.setFont(theme.font(10, mono=True, ui=self._ui))
        self.json_view.setFixedHeight(200)
        self.json_view.hide()
        ov.addWidget(self.json_view)
        lay.addWidget(overview_card)
        lay.addStretch(1)
        return self._scroll_page(content)

    # ------------------------------------------------------------------ 头部 / 输入
    def _refresh_header_meta(self) -> None:
        c = self._c
        s = self._scheme if isinstance(self._scheme, dict) else {}
        name = str(s.get("name") or "未命名方案")
        sid = str(s.get("id") or "—")
        tf = str(s.get("timeframe") or "—")
        syms = [str(x) for x in (s.get("symbols") or []) if str(x).strip()]
        sym_short = " / ".join(x.split("-")[0] for x in syms[:6]) or "—"
        factors = [f for f in (s.get("factors") or []) if isinstance(f, dict)]
        signals = s.get("signals") if isinstance(s.get("signals"), dict) else {}
        parts = [
            "当前方案：<b>%s</b>" % _escape(name),
            "ID <span style='font-family:%s'>%s</span>%s" % (c.get("font_mono"), _escape(sid), "（新建草稿 · 未保存）" if self._is_new else ""),
            "周期 %s" % _escape(tf),
            "标的 %s" % _escape(sym_short),
            "因子 %d 个" % len(factors),
            "信号 %d 组" % len([k for k in _SIGNAL_KEYS if signals.get(k) is not None]),
        ]
        self.header_meta_lbl.setText("<span style='color:%s'>%s</span>" % (c.get("muted"), ("  ·  ".join(parts))))
        active_rid = (self._latest_result or {}).get("result_id") if self._latest_result else None
        self.send_hint_lbl.setText(
            "将发送：当前草稿快照 + 优化目标（若有）%s。不会发送 API Key；AI 只提出建议，不会自动保存。"
            % ((" + 最近回测 %s" % active_rid) if (active_rid and self.use_backtest_cb.isChecked()) else "")
        )
        if getattr(self, "scheme_summary_label", None) is not None:
            self.scheme_summary_label.setText(self._scheme_summary_text())

    def _scheme_summary_text(self) -> str:
        s = self._scheme if isinstance(self._scheme, dict) else {}
        factors = [f for f in (s.get("factors") or []) if isinstance(f, dict)]
        signals = s.get("signals") if isinstance(s.get("signals"), dict) else {}
        lines: List[str] = []
        flist = "；".join(_factor_overview_text(f) for f in factors[:10])
        if len(factors) > 10:
            flist += "；…共 %d 个" % len(factors)
        lines.append("因子（%d）：%s" % (len(factors), flist or "—"))
        sig_text = "；".join(
            "%s %s" % (_SIGNAL_TITLES.get(k, k), _signal_summary(signals.get(k)))
            for k in _SIGNAL_KEYS
            if k in signals and signals.get(k) is not None
        )
        lines.append("信号：%s" % (sig_text or "（尚未设置条件）"))
        if isinstance(self._latest_result, dict):
            metrics = self._latest_result.get("metrics") if isinstance(self._latest_result.get("metrics"), dict) else {}
            parts = []
            for key, label, suffix in (
                ("total_return_pct", "收益", "%"),
                ("max_drawdown_pct", "最大回撤", "%"),
                ("sharpe", "Sharpe", ""),
                ("total_trades", "交易", " 笔"),
            ):
                val = metrics.get(key)
                if isinstance(val, (int, float)):
                    parts.append("%s %s%s" % (label, ("%.2f" % val) if isinstance(val, float) else val, suffix))
            if parts:
                lines.append(
                    "最近回测（%s）：%s" % (self._latest_result.get("result_id") or "—", " · ".join(parts))
                )
        else:
            lines.append("最近回测：暂无（本次不附带 backtest）")
        return "\n".join(lines)

    def _on_instruction_changed(self) -> None:
        if self._syncing_text:
            return
        text = self.instruction_edit.toPlainText()
        if len(text) > _MAX_INSTRUCTION:
            self._syncing_text = True
            try:
                cursor = self.instruction_edit.textCursor()
                position = min(cursor.position(), _MAX_INSTRUCTION)
                self.instruction_edit.setPlainText(text[:_MAX_INSTRUCTION])
                cursor = self.instruction_edit.textCursor()
                cursor.setPosition(position)
                self.instruction_edit.setTextCursor(cursor)
            finally:
                self._syncing_text = False
            text = text[:_MAX_INSTRUCTION]
        self.char_count_lbl.setText("%d / %d" % (len(text), _MAX_INSTRUCTION))

    def _instruction_text(self) -> str:
        return self.instruction_edit.toPlainText().strip()[:_MAX_INSTRUCTION]

    def _build_payload(self, *, demo: bool) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "scheme": copy.deepcopy(self._scheme),
            "instruction": self._instruction_text(),
        }
        if self.use_backtest_cb.isChecked() and isinstance(self._latest_result, dict):
            payload["backtest"] = _compact_backtest(self._latest_result)
        if demo:
            payload["demo"] = True
        return payload

    # ------------------------------------------------------------------ 运行 / 状态
    def _set_status(self, text: str, tone: str = "muted") -> None:
        c = self._c
        color = {
            "success": c.get("up", "#199C61"),
            "error": c.get("down", "#D94A4F"),
            "warn": c.get("warning", "#BE7A12"),
            "accent": c.get("accent", "#1F6FD6"),
            "muted": c.get("muted", "#7B8797"),
        }.get(tone, c.get("muted", "#7B8797"))
        self.status_lbl.setText(str(text or ""))
        self.status_lbl.setToolTip(str(text or ""))
        self.status_lbl.setStyleSheet(f"color: {color}; font-size: 10px;")

    def _default_status(self) -> str:
        if self.stack.currentIndex() == 1:
            if self._is_demo_proposal:
                return "本地演示提案（非真实 AI 模型）：请检查后选择「应用到草稿」或「放弃」；应用后不会自动保存。"
            return "请检查提案后选择「应用到草稿」或「放弃」；应用后不会自动保存或回测。"
        if self._demo_available:
            return "尚未配置智能体 API：可先点「本地演示优化（非 AI）」预览本地确定性微调提案。"
        return "AI 只生成优化提案，不会自动保存或回测。"

    def _update_buttons(self) -> None:
        running = self._running
        page = self.stack.currentIndex()
        self.busy_bar.setVisible(running)
        self.close_x_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(not running)
        self.cancel_btn.setText("放弃" if page == 1 else "关闭")
        self.start_btn.setVisible(page == 0)
        self.apply_btn.setVisible(page == 1)
        self.demo_btn.setVisible(page == 0 and bool(self._demo_available))
        self.start_btn.setEnabled((not running) and page == 0)
        self.start_btn.setText("AI 优化中…" if running and page == 0 else "开始 AI 优化")
        self.demo_btn.setEnabled(not running)
        can_apply = (not running) and page == 1 and self._proposal_raw is not None and not self._validation_errors
        self.apply_btn.setEnabled(can_apply)
        self.instruction_edit.setReadOnly(running)
        self.use_backtest_cb.setEnabled((not running) and self._latest_result is not None)
        for w in (self.instruction_edit,):
            w.setEnabled(not running)
        # demo notice
        if page == 0 and self._demo_available and not self.input_error_banner.isVisible():
            self.demo_notice_lbl.setText(
                "当前尚未配置智能体 API。可先使用「本地演示优化（非 AI）」：以同样输入调用本地确定性规则（demo=true），"
                "生成带「本地演示提案（非真实 AI 模型）」标注的提案用于预览；不会调用任何 AI 模型。"
            )
            self.demo_notice_lbl.show()
        else:
            self.demo_notice_lbl.hide()

    def _show_input_error(self, text: str, *, unconfigured: bool = False) -> None:
        self.input_error_label.setText(str(text or "AI 优化失败"))
        self.input_error_banner.show()
        if unconfigured:
            self._demo_available = True
        self.stack.setCurrentIndex(0)
        self._update_buttons()
        self._refresh_header_meta()

    def _clear_input_error(self) -> None:
        self.input_error_label.setText("")
        self.input_error_banner.hide()

    def _ensure_demo_notice(self) -> None:
        if not self._demo_available:
            return
        self.demo_notice_lbl.setText(
            "当前尚未配置智能体 API。可先使用「本地演示优化（非 AI）」：以同样输入调用本地确定性规则（demo=true），"
            "生成带「本地演示提案（非真实 AI 模型）」标注的提案用于预览；不会调用任何 AI 模型。"
        )
        self.demo_notice_lbl.show()

    def _on_start_clicked(self) -> None:
        self._start_optimize(demo=False)

    def _on_demo_clicked(self) -> None:
        self._start_optimize(demo=True)

    def _start_optimize(self, *, demo: bool = False) -> None:
        if self._running:
            return
        bridge = self.bridge
        optimize = getattr(bridge, "ai_optimize_scheme", None)
        if not callable(optimize):
            self._clear_input_error()
            self._show_input_error(
                "当前版本不支持 AI 优化（bridge.ai_optimize_scheme 不可用）。请更新版本后重试。"
            )
            self._set_status("当前版本不支持 AI 优化", "error")
            return
        if self.stack.currentIndex() != 0:
            self.stack.setCurrentIndex(0)
        self._clear_input_error()
        self._demo_requested = bool(demo)
        payload = self._build_payload(demo=demo)
        self._running = True
        self._token += 1
        token = self._token
        self._update_buttons()
        self._set_status(
            "正在调用本地演示规则生成提案…（不调用 AI 模型、不保存）"
            if demo
            else "AI 正在分析当前方案并生成优化提案…（不保存、不自动回测）",
            "accent",
        )

        def work() -> Any:
            return optimize(payload)

        def ok(resp: Any) -> None:
            if token != self._token:
                return
            self._running = False
            self._update_buttons()
            self._handle_response(resp, demo)

        def err(message: str, info: Dict[str, Any]) -> None:
            if token != self._token:
                return
            self._running = False
            self._update_buttons()
            self._handle_error(message, info if isinstance(info, dict) else {}, demo)

        run_async(work, on_ok=ok, on_error=err, owner=self)

    # ------------------------------------------------------------------ 响应处理
    def _handle_error(self, message: Any, info: Any, demo: bool) -> None:
        info = info if isinstance(info, dict) else {}
        unconfigured = _ai_is_unconfigured(message, info) or _ai_error_code(info).upper() == "AI_NOT_CONFIGURED"
        if unconfigured:
            self._demo_available = True
            text = (
                _UNCONFIGURED_TEXT
                + "。\n\n请前往「设置 → 智能体 API」填写 Base URL / Model / API Key 并测试连接后再试；"
                "也可以先点击下方「本地演示优化（非 AI）」，用本地确定性规则生成一份演示提案预览（不会调用 AI 模型）。"
            )
            self._show_input_error(text, unconfigured=True)
            self._set_status("尚未配置智能体 API：可先使用本地演示优化（非 AI）或到设置中配置后重试。", "warn")
            return
        friendly = _friendly_optimize_error(message, info)
        code = _ai_error_code(info)
        suffix = ("（错误码：%s）" % _redact_sensitive(code)) if code else ""
        self._show_input_error(
            "%s%s\n\n当前草稿未改变；可点击「开始 AI 优化」重试%s。"
            % (friendly, suffix, "，或使用「本地演示优化（非 AI）」预览" if self._demo_available else "")
        )
        self._set_status("AI 优化失败：" + friendly, "error")

    def _handle_response(self, resp: Any, demo_requested: bool) -> None:
        if not isinstance(resp, dict):
            self._handle_error("AI 返回的优化提案格式异常（非对象）。", {"code": "AI_INVALID_RESPONSE"}, demo_requested)
            return
        if resp.get("ok") is False:
            info = {
                "code": resp.get("code") or resp.get("error_code") or resp.get("error") or "",
                "details": resp.get("details") if isinstance(resp.get("details"), dict) else {},
            }
            self._handle_error(
                resp.get("message") or resp.get("error") or "AI 返回的优化提案格式异常。",
                info,
                demo_requested,
            )
            return
        proposal = resp.get("proposal")
        if not isinstance(proposal, dict):
            self._handle_error(
                "AI 返回的优化提案格式异常（缺少 proposal）。可重试，或使用本地演示优化（非 AI）预览。",
                {"code": "AI_INVALID_RESPONSE"},
                demo_requested,
            )
            return
        model = str(resp.get("model") or proposal.get("model") or "")
        is_demo = bool(demo_requested) or bool(resp.get("demo")) or bool(proposal.get("demo")) or model == "local-demo"
        ps = proposal.get("scheme") if isinstance(proposal.get("scheme"), dict) else None
        merged = merge_proposal_scheme(self._scheme, ps) if isinstance(ps, dict) else None
        if merged is None:
            errors = ["AI 返回的优化提案缺少 scheme（拟议方案）"]
        else:
            errors = validate_proposal_scheme(merged)
        self._proposal_raw = copy.deepcopy(proposal)
        self._proposal_data = {
            "model": model,
            "elapsed_ms": resp.get("elapsed_ms"),
            "generated_at": resp.get("generated_at"),
            "demo": is_demo,
            "base_scheme_id": resp.get("base_scheme_id"),
        }
        self._merged_scheme = merged
        self._validation_errors = errors
        self._is_demo_proposal = is_demo
        self._show_proposal(resp, proposal, merged, errors, is_demo)

    def _show_proposal(
        self,
        resp: Dict[str, Any],
        proposal: Dict[str, Any],
        merged: Optional[Dict[str, Any]],
        errors: List[str],
        is_demo: bool,
    ) -> None:
        c = self._c
        self.stack.setCurrentIndex(1)
        self.demo_banner.setVisible(bool(is_demo))
        # meta
        model = str(resp.get("model") or proposal.get("model") or "—")
        elapsed = _ai_elapsed_text(resp.get("elapsed_ms"))
        gen = _ai_generated_at_text(resp.get("generated_at"))
        meta = "模型：<b>%s</b>  ·  耗时：%s  ·  生成时间：%s" % (_escape(model), _escape(elapsed), _escape(gen))
        if self._current_id:
            meta += "  ·  将保留当前草稿 ID：<span style='font-family:%s'>%s</span>" % (c.get("font_mono"), _escape(self._current_id))
        self.proposal_meta_lbl.setText(meta)
        # summary
        summary = str(proposal.get("summary") or "").strip() or "（AI 未提供摘要，请查看下方变更列表与拟议方案概览。）"
        self.summary_label.setText(_redact_sensitive(summary) if is_demo else summary)
        # warnings
        warnings = [str(w) for w in (proposal.get("warnings") or []) if str(w).strip()]
        proposed_id = str((proposal.get("scheme") or {}).get("id") or "") if isinstance(proposal.get("scheme"), dict) else ""
        if proposed_id and self._current_id and proposed_id != self._current_id:
            warnings.append(
                "提示：AI 提案返回的方案 ID「%s」与当前草稿不同，应用时将保留当前 ID「%s」。" % (proposed_id, self._current_id)
            )
        if is_demo and not any("本地演示" in w or "非真实" in w for w in warnings):
            warnings.insert(0, "本地演示提案（非真实 AI 模型）：由本地确定性规则生成，仅用于预览优化流程。")
        if warnings:
            self.warnings_label.setText("\n".join("• " + w for w in warnings))
            self.warnings_box.show()
        else:
            self.warnings_box.hide()
        # validation errors
        if errors:
            lines = errors[:10]
            if len(errors) > 10:
                lines.append("…另有 %d 项问题" % (len(errors) - 10))
            self.proposal_error_label.setText(
                "拟议方案校验未通过，已禁用「应用到草稿」：\n• " + "\n• ".join(lines)
            )
            self.proposal_error_banner.show()
        else:
            self.proposal_error_banner.hide()
        # changes table
        changes = [ch for ch in (proposal.get("changes") or []) if isinstance(ch, dict)]
        self.changes_title_lbl.setText("变更列表（%d 项）" % len(changes))
        table = self.changes_table
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        try:
            table.clearContents()
            table.setRowCount(len(changes))
            for row, change in enumerate(changes):
                factor_id = str(change.get("factor_id") or "全局")
                field_name = str(change.get("field") or "—")
                old_text = _fmt_change_value(change.get("from"))
                new_text = _fmt_change_value(change.get("to"))
                reason = str(change.get("reason") or "")
                values = [factor_id, field_name, "%s → %s" % (old_text, new_text), reason]
                for col, text in enumerate(values):
                    item = QTableWidgetItem(text)
                    item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                    item.setFont(theme.font(10, mono=(col in (0, 1)), ui=self._ui))
                    if col == 2:
                        item.setForeground(QColor(c.get("accent", "#1F6FD6")))
                    if col == 3 and reason:
                        item.setToolTip(reason)
                    table.setItem(row, col, item)
        finally:
            table.blockSignals(False)
            table.setUpdatesEnabled(True)
        if changes:
            table.show()
            self.changes_empty_lbl.hide()
            table.setFixedHeight(min(270, 36 + 29 * len(changes)))
        else:
            table.hide()
            self.changes_empty_lbl.show()
        # overview + JSON
        if isinstance(merged, dict):
            overview_lines = [
                "方案：%s（ID 保留为 %s）" % (str(merged.get("name") or "—"), self._current_id or str(merged.get("id") or "—")),
                "周期：%s  ·  标的：%s" % (
                    str(merged.get("timeframe") or "—"),
                    ", ".join(str(x).split("-")[0] for x in (merged.get("symbols") or [])) or "—",
                ),
            ]
            m_factors = [f for f in (merged.get("factors") or []) if isinstance(f, dict)]
            flist = "；".join(_factor_overview_text(f) for f in m_factors[:12])
            if len(m_factors) > 12:
                flist += "；…共 %d 个" % len(m_factors)
            overview_lines.append("因子（%d）：%s" % (len(m_factors), flist or "—"))
            m_signals = merged.get("signals") if isinstance(merged.get("signals"), dict) else {}
            sig_text = "；".join(
                "%s %s" % (_SIGNAL_TITLES.get(k, k), _signal_summary(m_signals.get(k)))
                for k in _SIGNAL_KEYS
                if k in m_signals
            ) or "（未设置）"
            overview_lines.append("信号：%s" % sig_text)
            if isinstance(merged.get("tags"), list) and merged.get("tags"):
                overview_lines.append("标签：%s" % ", ".join(str(t) for t in merged.get("tags")))
            self.overview_label.setText("\n".join(overview_lines))
        else:
            self.overview_label.setText("（无法合并拟议方案：缺少 proposal.scheme；请放弃并重试 / 重新生成）")
        json_obj = merged if isinstance(merged, dict) else proposal.get("scheme")
        try:
            self.json_view.setPlainText(json.dumps(json_obj, ensure_ascii=False, indent=2))
        except Exception:
            self.json_view.setPlainText(str(json_obj))
        self.json_view.hide()
        self.json_toggle_btn.setText("查看拟议方案 JSON")
        # scroll to top
        try:
            self.stack.currentWidget().verticalScrollBar().setValue(0)
        except Exception:
            pass
        self._update_buttons()
        self._set_status(self._default_status(), "warn" if is_demo else "muted")

    # ------------------------------------------------------------------ 交互
    def _toggle_json(self) -> None:
        visible = not self.json_view.isVisible()
        self.json_view.setVisible(visible)
        self.json_toggle_btn.setText("收起拟议方案 JSON" if visible else "查看拟议方案 JSON")

    def _on_apply(self) -> None:
        if self._running or self._proposal_raw is None or self._validation_errors:
            return
        self._applied_proposal = copy.deepcopy(self._proposal_raw)
        self.applied_demo = bool(self._is_demo_proposal)
        try:
            self.proposalApplied.emit(copy.deepcopy(self._applied_proposal))
        except Exception:
            pass
        self.accept()

    def _on_cancel(self) -> None:
        if self._running:
            self._set_status("AI 优化进行中，请等待完成后再关闭（不会自动保存）。", "warn")
            return
        self.reject()

    def reject(self) -> None:  # noqa: D401 - QDialog override
        if self._running:
            self._set_status("AI 优化进行中，请等待完成后再关闭（不会自动保存）。", "warn")
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._running:
            event.ignore()
            self._set_status("AI 优化进行中，请等待完成后再关闭（不会自动保存）。", "warn")
            return
        event.accept()


def _escape(text: Any) -> str:
    s = str(text if text is not None else "")
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
