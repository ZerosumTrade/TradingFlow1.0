"""原生视图共享的 AI 错误与报告展示纯函数。

回测报告、策略工坊和策略实验室统一使用这里的脱敏、未配置判断和耗时
格式化实现；本模块不依赖 Qt，也不导入任何视图模块。
"""
from __future__ import annotations

import datetime as _dt
import math
import re
import time
from typing import Any, Dict, List, Optional

__all__ = [
    "UNCONFIGURED_TEXT",
    "AI_UNCONFIGURED_TEXT",
    "AI_UNAVAILABLE_TEXT",
    "AI_ERROR_DEFAULTS",
    "ai_error_code",
    "ai_is_unconfigured",
    "redact_sensitive",
    "ai_error_text",
    "sanitize_ai_markdown",
    "ai_generated_at_text",
    "ai_elapsed_text",
    "ai_usage_text",
    "safe_filename_part",
    "ai_report_filename",
]

UNCONFIGURED_TEXT = "尚未配置智能体 API：请到 设置 → 智能体 API 配置后重试"
AI_UNCONFIGURED_TEXT = (
    "AI 回测分析需要调用智能体 API，但当前尚未完成配置。\n\n"
    "请前往「设置 → 智能体 API」：\n"
    "  1. 填写 Base URL\n"
    "  2. 填写 Model\n"
    "  3. 填写 API Key\n"
    "  4. 点击「测试连接」，确认可用后回到回测报告，再次点击「AI 分析」。\n\n"
    "提示：API Key 仅保存在本机设置中，不会显示在报告、日志或导出文件中。"
)
AI_UNAVAILABLE_TEXT = (
    "AI 分析功能暂不可用：当前版本未提供智能体分析接口（analyze_backtest），暂时无法生成 AI 回测分析。\n"
    "请更新到包含 AI 分析能力的版本后重试。"
)
AI_ERROR_DEFAULTS: Dict[str, str] = {
    "AI_NOT_CONFIGURED": "尚未配置智能体 API，请前往「设置 → 智能体 API」完成配置后重试。",
    "AI_REQUEST_FAILED": "AI 请求失败，请检查智能体 API 配置或网络连接后重试。",
    "AI_TIMEOUT": "AI 请求超时，请稍后重试，或检查网络与模型服务状态。",
    "AI_NOT_AVAILABLE": "AI 分析功能暂不可用，请更新版本后重试。",
    "AI_EMPTY": "AI 返回的分析内容为空，请稍后重试。",
    "AI_RENDER_FAILED": "AI 分析报告展示失败，请稍后重试或关闭对话框。",
}
_AI_RAW_CODE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception)?$")
_AI_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def ai_error_code(info: Any) -> str:
    if not isinstance(info, dict):
        return ""
    code = info.get("code")
    if code:
        return str(code)
    details = info.get("details")
    if isinstance(details, dict):
        return str(details.get("code") or "")
    return ""


def ai_is_unconfigured(message: Any, info: Any) -> bool:
    """AI_NOT_CONFIGURED 或 message 暗示未配置（中英文均可识别）。"""
    code = ai_error_code(info).upper()
    if code in ("AI_NOT_CONFIGURED", "NOT_CONFIGURED", "AI_CONFIG_MISSING"):
        return True
    chunks: List[str] = [str(message or "")]
    if isinstance(info, dict):
        details = info.get("details")
        if isinstance(details, dict):
            chunks.extend(str(details.get(key) or "") for key in ("code", "message", "reason", "detail"))
        chunks.append(str(info.get("error_type") or ""))
    text = " ".join(chunks).lower()
    if "not_configured" in text or "not configured" in text or "no api key" in text:
        return True
    for token in ("未配置", "尚未配置", "未设置智能体", "缺少 api key", "未填写 api key", "未填写api key", "没有配置"):
        if token in text:
            return True
    return False


def redact_sensitive(text: Any) -> str:
    """错误信息展示前的兜底脱敏：绝不把疑似 API Key / Bearer token 显示出来。"""
    out = str(text or "")
    try:
        out = re.sub(r"(?i)\bsk-[A-Za-z0-9_\-]{8,}\b", "sk-***", out)
        out = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9._\-]{8,}", r"\1***", out)
        out = re.sub(
            r"(?i)\b(api[_-]?key|api[_-]?secret|access[_-]?token|secret[_-]?key|token)\b\s*[=:：]\s*[^\s,;，；]+",
            r"\1=***",
            out,
        )
    except Exception:
        pass
    return out


def ai_error_text(message: Any, info: Any) -> str:
    """把 bridge/异常消息整理为中文可读原因（不泄露任何密钥）。"""
    code = ai_error_code(info).upper()
    raw = redact_sensitive(str(message or "").strip())
    default = AI_ERROR_DEFAULTS.get(code) or "AI 分析请求失败，请稍后重试。"
    if not raw or raw.upper() == code or _AI_RAW_CODE_RE.match(raw):
        return default
    if not _AI_CJK_RE.search(raw):
        return "%s（%s）" % (default, raw) if raw else default
    return raw


def sanitize_ai_markdown(markdown: Any) -> str:
    """安全渲染前处理：移除脚本、样式、框架、图片等远程或可执行内容。"""
    text = str(markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > 200_000:
        text = text[:200_000] + "\n\n…（报告过长，已截断显示）"
    try:
        text = re.sub(r"(?is)<!--.*?-->", "", text)
        text = re.sub(
            r"(?is)<\s*(script|style|iframe|object|embed|template|noscript|link|meta|base|form|input|button|textarea|select|video|audio|source|svg)\b[^>]*>.*?<\s*/\s*\1\s*>",
            "",
            text,
        )
        text = re.sub(
            r"(?is)<\s*/?\s*(script|style|iframe|object|embed|template|noscript|link|meta|base|form|input|button|textarea|select|video|audio|source|svg|img)\b[^>]*>",
            "",
            text,
        )
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    except Exception:
        pass
    return text.strip()


def _parse_time_ms(value: Any) -> Optional[float]:
    """解析 ISO 时间串 / 秒或毫秒时间戳；非法值返回 None。"""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = float(value)
        return stamp * 1000.0 if abs(stamp) < 1e11 else stamp
    text = str(value).strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return _dt.datetime.fromisoformat(text).timestamp() * 1000.0
    except Exception:
        return None


def _fmt_time(ms: Any, fmt: str) -> str:
    """UTC 毫秒 → 本地时间文本；非法值返回“—”。"""
    try:
        stamp = float(ms)
        if not math.isfinite(stamp):
            return "—"
        if abs(stamp) < 1e11:
            stamp *= 1000.0
        return _dt.datetime.fromtimestamp(stamp / 1000.0).strftime(fmt)
    except Exception:
        return "—"


def ai_generated_at_text(value: Any) -> str:
    ms = _parse_time_ms(value)
    if ms is not None:
        return _fmt_time(ms, "%Y-%m-%d %H:%M:%S")
    raw = str(value or "").strip()
    return raw or "—"


def ai_elapsed_text(value: Any) -> str:
    try:
        ms = float(value)
    except (TypeError, ValueError, OverflowError):
        return "—"
    if not math.isfinite(ms) or ms < 0:
        return "—"
    if ms >= 1000.0:
        return "%.2f s" % (ms / 1000.0)
    return "%d ms" % int(round(ms))


def ai_usage_text(usage: Any) -> str:
    if not isinstance(usage, dict):
        return ""
    parts: List[str] = []
    prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
    completion = usage.get("completion_tokens", usage.get("output_tokens"))
    total = usage.get("total_tokens")
    if prompt is not None:
        parts.append("输入 %s" % prompt)
    if completion is not None:
        parts.append("输出 %s" % completion)
    if total is not None:
        parts.append("合计 %s" % total)
    return " · ".join(parts)


def safe_filename_part(text: Any, fallback: str = "方案") -> str:
    raw = re.sub(r'[\\/:*?"<>|\r\n\t]+', "-", str(text or "").strip())
    raw = re.sub(r"\s+", "-", raw).strip("-. ")
    return raw[:60] or fallback


def ai_report_filename(result: Any, data: Any) -> str:
    res = result if isinstance(result, dict) else {}
    payload = data if isinstance(data, dict) else {}
    scheme = str(res.get("scheme_name") or res.get("scheme_id") or "回测")
    stamp = _parse_time_ms(payload.get("generated_at"))
    if stamp is None:
        stamp = time.time() * 1000.0
    return "TradingFlow-AI-分析-%s-%s.md" % (safe_filename_part(scheme, "回测"), _fmt_time(stamp, "%Y%m%d-%H%M%S"))
