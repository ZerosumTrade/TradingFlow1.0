"""AI 工作室后端（v4）：AI 生成自定义指标 + AI 优化因子方案。

* 复用 :mod:`tradingflow.services.ai_analysis` 的配置（``_effective``）与 chat/completions 调用
  （``_post_chat``，返回 ``(content, usage, model)``）；**不输出/不记录 API Key**，错误信息不含 key、
  不包含上游原始敏感头/原始响应全文。
* **AI 不得返回可执行代码**：自定义指标只接受 ``custom_formula`` 的 DSL（白名单 AST 解释执行）；
  方案优化只接受 ``proposed_scheme`` JSON，并由 controller 校验 + 本模块额外硬校验（id 保留、
  schema_version=1、未知 indicator / 未知 factor 引用 / op / 非有限 right / 参数越界等）。
* 结果**绝不自动保存**：``optimize_scheme`` 只返回建议；``generate_custom_indicator`` 只返回归一化
  indicator（写入 ``ui.chart.custom_indicators`` 由 controller/lead 完成）。
* 解析/校验失败时最多重试 1 次：把校验错误回给模型修复；仍失败抛 ``LiveError``（可读中文、不泄密钥）。

测试注入：``chat_fn`` 可选，签名为
``chat_fn(cfg, messages, *, max_tokens, temperature, timeout_sec) -> (content, usage, model)``；
也可 monkeypatch ``ai_studio._post_chat``。
"""
import json
import sys
import time
import types
from typing import Any, Callable, Dict, List, Optional

from ..contracts.strategy import SCHEME_ID_RE
from ..indicators import custom_formula as cf
from ..live.errors import LiveError
from ..utils import now_ms, utc_iso
from . import ai_studio_helpers as _ai_studio_helpers
from . import ai_studio_prompts as _ai_studio_prompts
# 兼容回导：历史调用方/测试会 monkeypatch ai_studio._post_chat（及 _effective）。
from .ai_analysis import _effective, _post_chat
# 回导全部被移动的 helper / 常量，保持 tradingflow.services.ai_studio.<name> 导入路径不变。
from .ai_studio_helpers import (
    STUDIO_MAX_ATTEMPTS,
    STUDIO_MAX_CHANGES,
    STUDIO_MAX_SUMMARY_CHARS,
    STUDIO_MAX_WARNINGS,
    STUDIO_MAX_INSTRUCTION_CHARS,
    STUDIO_MIN_DESCRIPTION_CHARS,
    STUDIO_MAX_DESCRIPTION_CHARS,
    STUDIO_MAX_SCHEME_JSON_CHARS,
    DEMO_MODEL,
    DEMO_WARNING,
    _DEMO_TAG,
    _FACTOR_ID_RE,
    _ISSUED_IDS,
    _SIGNAL_KEYS,
    _SIGNAL_OPS,
    _STUDIO_KEY_HINT,
    _INDICATOR_FORMATS,
    _log,
    _call_chat,
    _extract_json_object,
    _short,
    _errors_feedback,
    _ai_cfg_or_error,
    _max_tokens,
    _normalize_indicator_format,
    _indicator_user_prompt,
    _existing_custom_ids,
    _unique_indicator_id,
    _ID_OK,
    _parse_generated_indicator,
    _demo_blueprint,
    _demo_pine_supertrend,
    _demo_pine_simple,
    _generate_demo_indicator,
    _factor_community_catalog_prompt,
    _factor_user_prompt,
    _synthetic_factor_bars,
    _parse_generated_factor,
    _factor_probe_errors,
    _demo_factor_blueprint,
    _generate_demo_factor,
    _controller_scheme_errors,
    _indicator_meta,
    _digest_backtest,
    _latest_backtest_digest,
    _formula_factor_list,
    _opt_user_prompt,
    _safe_change_value,
    _sanitize_changes,
    _sanitize_warnings,
    _validate_proposed_scheme,
    _parse_optimized,
    _demo_rsi_ids,
    _demo_tweak,
    _optimize_scheme_demo,
)
from .ai_studio_prompts import (
    _FACTOR_SYSTEM_PROMPT,
    _INDICATOR_SYSTEM_PROMPT,
    _SCHEME_OPT_SYSTEM_PROMPT,
)

__all__ = [
    "generate_custom_indicator",
    "generate_factor",
    "optimize_scheme",
    "auto_optimize_scheme",
    "STUDIO_MAX_ATTEMPTS",
    "STUDIO_MAX_CHANGES",
    "STUDIO_MAX_SUMMARY_CHARS",
]

# ---- 回导名字的 monkeypatch 兼容：
# 旧测试/调用方会 monkeypatch ai_studio._post_chat 或某个回导 helper 名字；
# 模块级 __setattr__ 把替换同步到 ai_studio_helpers / ai_studio_prompts，
# 使 helper 内部调用也能看到补丁（与 okx / okx_transport 的兼容策略一致）。
_HELPER_REEXPORTS = frozenset(_ai_studio_helpers.__all__)
_PROMPT_REEXPORTS = frozenset(_ai_studio_prompts.__all__)
_SYNC_TO_HELPERS = _HELPER_REEXPORTS | frozenset({"_post_chat", "_effective"})


class _AiStudioModule(types.ModuleType):
    def __setattr__(self, name: str, value: Any) -> None:
        if name in _SYNC_TO_HELPERS:
            setattr(_ai_studio_helpers, name, value)
        if name in _PROMPT_REEXPORTS:
            setattr(_ai_studio_prompts, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _AiStudioModule

# ===========================================================================
# 1) AI 生成自定义指标（公开入口；helper 见 ai_studio_helpers.py）
# ===========================================================================
def generate_custom_indicator(
    config_dir: Any,
    payload: Any,
    *,
    chat_fn: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """AI 生成自定义指标（仅返回归一化 spec，不落盘/不写 ui.json）。

    payload: ``{description: str（必填 4–500 字）, name?: str}``
    返回: ``{ok: True, indicator: normalized, model, elapsed_ms, generated_at, warnings: List[str]}``
    失败: ``INVALID_ARGUMENT`` 400 / ``AI_NOT_CONFIGURED`` 400 / ``AI_TIMEOUT`` 504 /
          ``AI_REQUEST_FAILED`` 502 / ``AI_INVALID_RESPONSE`` 502（非 JSON）/ ``AI_INVALID_INDICATOR`` 502。
    """
    if not isinstance(payload, dict):
        raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
    description_raw = payload.get("description")
    if not isinstance(description_raw, str):
        raise LiveError("description 必须为字符串（4–500 字）", "INVALID_ARGUMENT", 400)
    description = description_raw.strip()
    if len(description) < STUDIO_MIN_DESCRIPTION_CHARS:
        raise LiveError("description 过短（至少 %d 字）" % STUDIO_MIN_DESCRIPTION_CHARS, "INVALID_ARGUMENT", 400)
    if len(description) > STUDIO_MAX_DESCRIPTION_CHARS:
        raise LiveError("description 过长（上限 %d 字）" % STUDIO_MAX_DESCRIPTION_CHARS, "INVALID_ARGUMENT", 400)
    payload_name: Optional[str] = None
    if payload.get("name") not in (None, ""):
        raw_name = payload.get("name")
        if not isinstance(raw_name, str):
            raise LiveError("name 必须为字符串（≤24 字）", "INVALID_ARGUMENT", 400)
        payload_name = raw_name.strip()
        if len(payload_name) > cf.CUSTOM_FORMULA_MAX_NAME:
            raise LiveError("name 过长（上限 %d 字）" % cf.CUSTOM_FORMULA_MAX_NAME, "INVALID_ARGUMENT", 400)
    fmt = _normalize_indicator_format(payload.get("format"))

    # 本地演示（非 AI）：只有显式 demo=True 才走；否则未配置 Key 仍 AI_NOT_CONFIGURED
    if payload.get("demo") is True:
        return _generate_demo_indicator(config_dir, description, payload_name, fmt)

    cfg = _ai_cfg_or_error(config_dir)
    started = time.perf_counter()
    max_tokens = _max_tokens(cfg, 700, 1800)
    temperature = float(cfg.get("temperature") or 0.3)
    timeout_sec = float(cfg.get("timeout_sec") or 60.0)
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": _INDICATOR_SYSTEM_PROMPT},
        {"role": "user", "content": _indicator_user_prompt(description, payload_name, fmt)},
    ]
    warnings: List[str] = []
    last_errors: List[str] = ["未知错误"]
    last_kind = "json"
    model = str(cfg.get("model") or "deepseek-chat")
    for attempt in range(STUDIO_MAX_ATTEMPTS):
        content, _usage, model = _call_chat(chat_fn, cfg, messages, max_tokens=max_tokens, temperature=temperature, timeout_sec=timeout_sec)
        candidate, errors, kind = _parse_generated_indicator(content, description, payload_name, fmt)
        if candidate is not None:
            existing = _existing_custom_ids(config_dir)
            ident = _unique_indicator_id(str(candidate.get("name") or "custom"), existing)
            candidate["id"] = ident
            candidate["enabled"] = True
            candidate["source"] = "ai"
            candidate["created_at_ms"] = int(now_ms())
            ok2, errors2 = cf.validate_custom_indicator(candidate)
            if ok2:
                try:
                    indicator = cf.normalize_custom_indicator(candidate)
                except ValueError as exc:
                    last_errors = [str(exc)]
                    last_kind = "indicator"
                else:
                    elapsed_ms = int(round((time.perf_counter() - started) * 1000.0))
                    return {
                        "ok": True,
                        "indicator": indicator,
                        "model": model,
                        "elapsed_ms": elapsed_ms,
                        "generated_at": utc_iso(),
                        "warnings": warnings,
                        "demo": False,
                        "format": ("pine" if (indicator.get("engine") == "pine" or indicator.get("pine_code")) else "json"),
                    }
            else:
                last_errors = errors2
                last_kind = "indicator"
        else:
            last_errors = errors or ["输出未通过校验"]
            last_kind = kind or "indicator"
        if attempt == 0:
            warnings.append("首次生成结果未通过校验，已请求模型修复 1 次")
            feedback = (
                "上一次输出未通过校验：\n" + _errors_feedback(last_errors)
                + "\n请修正上述问题，并只返回一个完整的 JSON 对象（不要代码块、不要解释、不要额外文本）。"
            )
            messages = list(messages) + [
                {"role": "assistant", "content": _short(content, 6000)},
                {"role": "user", "content": feedback},
            ]
            continue
    if last_kind == "json":
        msg = "AI 返回内容不是合法 JSON，重试 1 次后仍失败"
        code = "AI_INVALID_RESPONSE"
    else:
        first = "；".join(_short(e, 160) for e in last_errors[:2])
        msg = "AI 生成的自定义指标未通过校验（重试 1 次后仍失败）" + ("：" + first if first else "")
        code = "AI_INVALID_INDICATOR"
    raise LiveError(msg, code, 502, {"errors": [_short(e, 260) for e in last_errors[:20]]})


# ===========================================================================
# 1.5) AI 生成自定义公式因子（公开入口）
# ===========================================================================
def generate_factor(
    controller: Any,
    payload: Any,
    *,
    chat_fn: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """AI 生成自定义公式因子（v4.1，仅返回 factor 对象，不落盘/不写方案）。

    payload: ``{description: str（4–500）, name?: str（≤24）, existing_factor_ids?: [str], demo?: true}``
    返回: ``{ok: True, factor: {id, name, kind:"formula", formula, description, enabled:True, source:"ai"},
            rationale, model, elapsed_ms, generated_at, warnings, demo}``
    失败: ``INVALID_ARGUMENT`` 400 / ``AI_NOT_CONFIGURED`` 400 / ``AI_TIMEOUT`` 504 /
          ``AI_REQUEST_FAILED`` 502 / ``AI_INVALID_RESPONSE`` 502（非 JSON）/
          ``AI_INVALID_FACTOR`` 502（formula/name/求值校验失败）。
    """
    if not isinstance(payload, dict):
        raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
    description_raw = payload.get("description")
    if not isinstance(description_raw, str):
        raise LiveError("description 必须为字符串（4–500 字）", "INVALID_ARGUMENT", 400)
    description = description_raw.strip()
    if len(description) < STUDIO_MIN_DESCRIPTION_CHARS:
        raise LiveError("description 过短（至少 %d 字）" % STUDIO_MIN_DESCRIPTION_CHARS, "INVALID_ARGUMENT", 400)
    if len(description) > STUDIO_MAX_DESCRIPTION_CHARS:
        raise LiveError("description 过长（上限 %d 字）" % STUDIO_MAX_DESCRIPTION_CHARS, "INVALID_ARGUMENT", 400)
    payload_name: Optional[str] = None
    if payload.get("name") not in (None, ""):
        raw_name = payload.get("name")
        if not isinstance(raw_name, str):
            raise LiveError("name 必须为字符串（≤24 字）", "INVALID_ARGUMENT", 400)
        payload_name = raw_name.strip()
        if len(payload_name) > cf.CUSTOM_FORMULA_MAX_NAME:
            raise LiveError("name 过长（上限 %d 字）" % cf.CUSTOM_FORMULA_MAX_NAME, "INVALID_ARGUMENT", 400)
    existing_ids: List[str] = []
    raw_existing = payload.get("existing_factor_ids")
    if raw_existing is not None:
        if not isinstance(raw_existing, (list, tuple)):
            raise LiveError("existing_factor_ids 必须为字符串数组", "INVALID_ARGUMENT", 400)
        for item in list(raw_existing)[:500]:
            if not isinstance(item, str):
                raise LiveError("existing_factor_ids 只能包含字符串", "INVALID_ARGUMENT", 400)
            text = item.strip()
            if text:
                existing_ids.append(text)

    # 本地演示（非 AI）：仅显式 demo=True；未配置 Key 且未传 demo 仍 AI_NOT_CONFIGURED
    if payload.get("demo") is True:
        return _generate_demo_factor(controller, description, payload_name, existing_ids)

    config_dir = getattr(getattr(controller, "paths", None), "config_dir", None)
    if config_dir is None:
        raise LiveError("无法读取配置目录（controller.paths.config_dir）", "INVALID_ARGUMENT", 400)
    cfg = _ai_cfg_or_error(config_dir)
    started = time.perf_counter()
    max_tokens = _max_tokens(cfg, 600, 1400)
    temperature = float(cfg.get("temperature") or 0.3)
    timeout_sec = float(cfg.get("timeout_sec") or 60.0)
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": _FACTOR_SYSTEM_PROMPT},
        {"role": "user", "content": _factor_user_prompt(description, payload_name, existing_ids)},
    ]
    warnings: List[str] = []
    last_errors: List[str] = ["未知错误"]
    last_kind = "json"
    model = str(cfg.get("model") or "deepseek-chat")
    for attempt in range(STUDIO_MAX_ATTEMPTS):
        content, _usage, model = _call_chat(chat_fn, cfg, messages, max_tokens=max_tokens, temperature=temperature, timeout_sec=timeout_sec)
        candidate, errors, kind = _parse_generated_factor(content, description, payload_name)
        if candidate is not None:
            probe_factor = {
                "id": "ai_probe_factor", "name": candidate["name"], "kind": "formula",
                "formula": candidate["formula"], "description": candidate["description"],
                "enabled": True, "source": "ai",
            }
            probe_errors = _factor_probe_errors(controller, probe_factor)
            if not probe_errors:
                ident = _unique_indicator_id(candidate["name"], existing_ids, prefix="ai_")
                factor = {
                    "id": ident,
                    "name": candidate["name"],
                    "kind": "formula",
                    "formula": candidate["formula"],
                    "description": candidate["description"],
                    "enabled": True,
                    "source": "ai",
                }
                elapsed_ms = int(round((time.perf_counter() - started) * 1000.0))
                return {
                    "ok": True,
                    "factor": factor,
                    "rationale": candidate.get("rationale") or "",
                    "model": model,
                    "elapsed_ms": elapsed_ms,
                    "generated_at": utc_iso(),
                    "warnings": warnings,
                    "demo": False,
                }
            last_errors = probe_errors
            last_kind = "factor"
        else:
            last_errors = errors or ["输出未通过校验"]
            last_kind = kind or "factor"
        if attempt == 0:
            warnings.append("首次生成结果未通过校验，已请求模型修复 1 次")
            feedback = (
                "上一次输出未通过校验：\n" + _errors_feedback(last_errors)
                + "\n请修正上述问题，并只返回一个完整的 JSON 对象（name/description/formula/rationale?；formula 为单条 DSL 表达式，不要代码块、不要解释、不要额外文本）。"
            )
            messages = list(messages) + [
                {"role": "assistant", "content": _short(content, 6000)},
                {"role": "user", "content": feedback},
            ]
            continue
    if last_kind == "json":
        msg = "AI 返回内容不是合法 JSON，重试 1 次后仍失败"
        code = "AI_INVALID_RESPONSE"
    else:
        first = "；".join(_short(e, 160) for e in last_errors[:2])
        msg = "AI 生成的自定义因子未通过校验（重试 1 次后仍失败）" + ("：" + first if first else "")
        code = "AI_INVALID_FACTOR"
    raise LiveError(msg, code, 502, {"errors": [_short(e, 260) for e in last_errors[:20]]})


# ===========================================================================
# 2) AI 优化因子方案（公开入口）
# ===========================================================================
def optimize_scheme(
    controller: Any,
    payload: Any,
    *,
    chat_fn: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """AI 优化因子方案（**只返回建议，绝不自动保存**）。

    payload: ``{scheme: dict（当前草稿，必填）, instruction?: str（≤500 字）, backtest?: dict（可选摘要）}``
    返回: ``{ok: True, proposal: {scheme, summary, changes, warnings}, base_scheme_id, model, elapsed_ms, generated_at}``
    失败: ``INVALID_ARGUMENT`` 400 / ``AI_NOT_CONFIGURED`` 400 / ``AI_TIMEOUT`` 504 / ``AI_REQUEST_FAILED`` 502 /
          ``AI_INVALID_RESPONSE`` 502（details.errors 为中文校验错误列表，不泄密钥/原始响应）。
    """
    if not isinstance(payload, dict):
        raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
    base = payload.get("scheme")
    if not isinstance(base, dict):
        raise LiveError("scheme 必须为当前草稿方案对象", "INVALID_ARGUMENT", 400)
    base_id = base.get("id")
    if not isinstance(base_id, str) or not base_id.strip():
        raise LiveError("当前方案缺少合法 id，无法优化", "INVALID_ARGUMENT", 400)
    base_id = base_id.strip()
    if not _FACTOR_ID_RE.match(base_id) and not SCHEME_ID_RE.fullmatch(base_id):
        raise LiveError("当前方案 id 非法，无法优化", "INVALID_ARGUMENT", 400)
    raw_instruction = payload.get("instruction")
    if raw_instruction is None:
        instruction = ""
    elif not isinstance(raw_instruction, str):
        raise LiveError("instruction 必须为字符串（≤%d 字）" % STUDIO_MAX_INSTRUCTION_CHARS, "INVALID_ARGUMENT", 400)
    else:
        instruction = raw_instruction.strip()
        if len(instruction) > STUDIO_MAX_INSTRUCTION_CHARS:
            raise LiveError("instruction 过长（上限 %d 字）" % STUDIO_MAX_INSTRUCTION_CHARS, "INVALID_ARGUMENT", 400)
    raw_bt = payload.get("backtest")
    if raw_bt is not None and not isinstance(raw_bt, dict):
        raise LiveError("backtest 必须为对象（可选）", "INVALID_ARGUMENT", 400)
    try:
        if len(json.dumps(base, ensure_ascii=False, default=str)) > STUDIO_MAX_SCHEME_JSON_CHARS:
            raise LiveError("scheme 数据过大（上限 %d 字符），请简化后再优化" % STUDIO_MAX_SCHEME_JSON_CHARS, "INVALID_ARGUMENT", 400)
    except LiveError:
        raise
    except Exception:
        raise LiveError("scheme 无法序列化", "INVALID_ARGUMENT", 400)

    # 本地演示（非 AI）：显式 demo=True 才触发；未配置 Key 仍 AI_NOT_CONFIGURED
    if payload.get("demo") is True:
        base_errors = _controller_scheme_errors(controller, base)
        if base_errors:
            raise LiveError(
                "当前草稿方案未通过校验，请先修正后再优化：" + "；".join(_short(e, 140) for e in base_errors[:3]),
                "INVALID_ARGUMENT",
                400,
                {"errors": [_short(e, 260) for e in base_errors[:20]]},
            )
        return _optimize_scheme_demo(controller, base, base_id)

    config_dir = controller.paths.config_dir
    cfg = _ai_cfg_or_error(config_dir)
    # 当前草稿必须本身可校验（否则优化无意义，且避免 AI 被要求“修复”一份坏草稿）
    base_errors = _controller_scheme_errors(controller, base)
    if base_errors:
        raise LiveError(
            "当前草稿方案未通过校验，请先修正后再优化：" + "；".join(_short(e, 140) for e in base_errors[:3]),
            "INVALID_ARGUMENT",
            400,
            {"errors": [_short(e, 260) for e in base_errors[:20]]},
        )
    indicator_meta, indicator_specs = _indicator_meta(controller)
    if raw_bt is not None:
        digest = _digest_backtest(raw_bt)
    else:
        digest = _latest_backtest_digest(controller, base_id)

    started = time.perf_counter()
    max_tokens = _max_tokens(cfg, 1800, 3600)
    temperature = float(cfg.get("temperature") or 0.3)
    timeout_sec = float(cfg.get("timeout_sec") or 60.0)
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": _SCHEME_OPT_SYSTEM_PROMPT},
        {"role": "user", "content": _opt_user_prompt(base, base_id, indicator_meta, instruction, digest, formula_factors=_formula_factor_list(base))},
    ]
    warnings: List[str] = []
    last_errors: List[str] = ["未知错误"]
    last_kind = "json"
    model = str(cfg.get("model") or "deepseek-chat")
    for attempt in range(STUDIO_MAX_ATTEMPTS):
        content, _usage, model = _call_chat(chat_fn, cfg, messages, max_tokens=max_tokens, temperature=temperature, timeout_sec=timeout_sec)
        proposal, errors, kind = _parse_optimized(content, controller, base, base_id, indicator_specs)
        if proposal is not None:
            elapsed_ms = int(round((time.perf_counter() - started) * 1000.0))
            if warnings:
                proposal["warnings"] = (warnings + list(proposal.get("warnings") or []))[:STUDIO_MAX_WARNINGS]
            out = {
                "ok": True,
                "proposal": proposal,
                "base_scheme_id": base_id,
                "model": model,
                "elapsed_ms": elapsed_ms,
                "generated_at": utc_iso(),
                "demo": False,
            }
            _log(controller, "AI 方案优化已生成建议（未保存）", {"base_scheme_id": base_id, "model": model, "elapsed_ms": elapsed_ms, "changes": len(proposal.get("changes") or []), "warnings": len(proposal.get("warnings") or [])})
            return out
        last_errors = errors or ["输出未通过校验"]
        last_kind = kind or "invalid"
        if attempt == 0:
            warnings.append("首次优化结果未通过校验，已请求模型修复 1 次")
            feedback = (
                "上一次输出未通过校验：\n" + _errors_feedback(last_errors)
                + "\n请在不违反任何硬约束（保留 id、schema_version=1、只用给定 indicator 与合法参数、合法 signals DSL、right 为有限数字）的前提下修正，"
                  "并只返回一个完整的 JSON 对象（不要代码块/解释/额外文本）。"
            )
            messages = list(messages) + [
                {"role": "assistant", "content": _short(content, 8000)},
                {"role": "user", "content": feedback},
            ]
            continue
    first = "；".join(_short(e, 150) for e in last_errors[:3])
    msg = "AI 返回的方案优化结果未通过校验（重试 1 次后仍失败）" + ("：" + first if first else "")
    _log(controller, "AI 方案优化失败（校验未通过）", {"base_scheme_id": base_id, "model": model, "errors": len(last_errors)}, level="WARNING", category="errors")
    raise LiveError(msg, "AI_INVALID_RESPONSE", 502, {"errors": [_short(e, 260) for e in last_errors[:30]]})


# ===========================================================================
# 5) AI 自动对照寻优兼容入口（实现位于 strategy_ai）
# ===========================================================================
def auto_optimize_scheme(
    controller: Any,
    payload: Any,
    *,
    chat_fn: Optional[Callable[..., Any]] = None,
) -> Dict[str, Any]:
    """Compatibility wrapper for the extracted auto-comparison workflow."""
    from .strategy_ai import auto_optimize_scheme as _auto_optimize

    return _auto_optimize(controller, payload, chat_fn=chat_fn)


def __getattr__(name: str) -> Any:
    """Lazily expose moved auto-optimization constants to legacy importers."""
    if name in ("STUDIO_AUTO_MAX_ROUNDS", "STUDIO_AUTO_MAX_TOP_N"):
        from . import strategy_ai

        return getattr(strategy_ai, name)
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
