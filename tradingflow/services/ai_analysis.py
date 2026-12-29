"""智能体 API 回测分析（OpenAI-compatible ``/chat/completions``）。

* 配置：``<config_dir>/ai.local.json``（gitignored），字段 ``base_url/model/api_key/timeout_sec/temperature/max_tokens``。
  环境变量 ``TRADINGFLOW_AI_API_KEY`` / ``TRADINGFLOW_AI_BASE_URL`` / ``TRADINGFLOW_AI_MODEL`` 可覆盖文件。
* Key 只保存在本地文件（尽量 0600）或环境变量；**不写日志、不回显、不放入错误信息/提示词**。
* ``analyze_backtest`` 仅把回测统计（指标/配置/权益抽样/交易摘要/近期样本）交给模型，不发送账户、
  持仓、密钥或服务器路径；要求中文 Markdown 五段式输出，并明确声明“仅基于回测统计，不构成投资建议，
  不保证未来收益；合成/模拟数据不得当作真实表现”。
* 网络走标准库 ``urllib``；支持 ``base_url`` 以 ``/v1`` 结尾、直接以 ``/chat/completions`` 结尾，
  或裸主机（自动补 ``/v1/chat/completions``）。不重试、不流式。
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..live.errors import LiveError
from ..backtest.metrics import result_annualized_return_pct, result_long_short_stats, result_period_days
from ..utils import atomic_write_json, now_ms, read_json, utc_iso
from .exchange_settings import mask_secret

__all__ = [
    "AI_FILENAME",
    "DEFAULT_BASE_URL",
    "DEFAULT_MODEL",
    "get_ai_settings",
    "save_ai_settings",
    "test_ai_connection",
    "analyze_backtest",
    "build_analysis_prompt",
]

AI_FILENAME = "ai.local.json"
DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT_SEC = 60.0
DEFAULT_TEMPERATURE = 0.3
DEFAULT_MAX_TOKENS = 1400
_ENV_KEY = "TRADINGFLOW_AI_API_KEY"
_ENV_BASE = "TRADINGFLOW_AI_BASE_URL"
_ENV_MODEL = "TRADINGFLOW_AI_MODEL"

_SYSTEM_PROMPT = (
    "你是 TradingFlow（TradingFlow 交易终端）的量化研究助理，擅长严谨、克制地解读回测统计。\n"
    "必须遵守：\n"
    "1. 只能依据用户提供的回测数据进行分析；不得编造未给出的数字、行情或结论。数据不足时明确说明。\n"
    "2. 回测仅基于历史/合成数据，不构成投资建议，不保证未来收益；若数据源为 synthetic / 演示/模拟数据，"
    "必须在结论与局限中明确指出“合成/演示数据，不得当作真实表现”。\n"
    "3. 使用中文 Markdown 输出，严格包含且仅包含以下五个编号章节："
    "① 结论摘要；② 收益与风险归因；③ 交易行为（胜率/盈亏比/持仓/退出）；④ 主要问题与改进建议；⑤ 数据与验证局限。\n"
    "4. 结论先行，具体引用给定数字（收益、回撤、夏普、胜率、盈亏比、交易数、费用、退出原因等）作为证据；"
    "区分“统计事实”与“推测”，推测需标注。\n"
    "5. 不给出具体买卖指令、不承诺收益、不推荐杠杆或真实资金操作；改进建议以研究/验证方法为主。\n"
    "6. 控制篇幅（约 700–1300 字），避免空泛套话；不要输出与回测无关的内容。"
)


# ---------------------------------------------------------------------------
# 配置读写
# ---------------------------------------------------------------------------
def _config_path(config_dir: Any) -> Path:
    return Path(config_dir) / AI_FILENAME


def _read_file(config_dir: Any) -> Dict[str, Any]:
    path = _config_path(config_dir)
    try:
        data = read_json(path, {})
    except Exception:
        data = {}
    return dict(data) if isinstance(data, dict) else {}


def _to_float(value: Any, default: float) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out or out in (float("inf"), float("-inf")):
        return default
    return out


def _normalize_url(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if not (text.startswith("http://") or text.startswith("https://")):
        return ""
    return text.rstrip("/")


def _effective(config_dir: Any, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """内部有效配置（含明文 key，仅供调用，绝不整体返回给前端/日志）。"""
    stored = _read_file(config_dir)
    overrides = overrides or {}
    env_key = str(os.environ.get(_ENV_KEY) or "").strip()
    env_base = _normalize_url(os.environ.get(_ENV_BASE) or "")
    env_model = str(os.environ.get(_ENV_MODEL) or "").strip()

    def _pick(field: str, default: Any = "") -> Any:
        if field in overrides and overrides.get(field) not in (None, ""):
            return overrides.get(field)
        if field == "api_key":
            return env_key or str(stored.get("api_key") or "").strip() or default
        if field == "base_url":
            return env_base or _normalize_url(stored.get("base_url")) or default
        if field == "model":
            return env_model or str(stored.get("model") or "").strip() or default
        value = stored.get(field)
        if value is None or value == "":
            return default
        return value

    base_url = _normalize_url(_pick("base_url", DEFAULT_BASE_URL)) or DEFAULT_BASE_URL
    model = str(_pick("model", DEFAULT_MODEL)).strip() or DEFAULT_MODEL
    api_key = str(_pick("api_key", "") or "").strip()
    timeout_sec = _to_float(_pick("timeout_sec", DEFAULT_TIMEOUT_SEC), DEFAULT_TIMEOUT_SEC)
    timeout_sec = max(3.0, min(300.0, timeout_sec))
    temperature = _to_float(_pick("temperature", DEFAULT_TEMPERATURE), DEFAULT_TEMPERATURE)
    temperature = max(0.0, min(2.0, temperature))
    max_tokens = int(_to_float(_pick("max_tokens", DEFAULT_MAX_TOKENS), float(DEFAULT_MAX_TOKENS)))
    max_tokens = max(32, min(8192, max_tokens))
    return {
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout_sec": timeout_sec,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "env_override": bool(env_key or env_base or env_model),
        "file_exists": _config_path(config_dir).is_file(),
    }


def get_ai_settings(config_dir: Any) -> Dict[str, Any]:
    """返回 AI 设置（只含掩码与存在性，绝不返回明文 key）。"""
    cfg = _effective(config_dir)
    has_key = bool(cfg["api_key"])
    if has_key:
        note = "AI 分析仅基于回测统计，不构成投资建议，不保证未来收益；API Key 仅保存在本机（ai.local.json 或环境变量），不会写入日志或回传前端。"
    else:
        note = "尚未配置 AI API Key：请在 ai.local.json 或环境变量 TRADINGFLOW_AI_API_KEY 中设置；base_url 默认 DeepSeek OpenAI 兼容接口。"
    return {
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "has_api_key": has_key,
        "api_key_masked": mask_secret(cfg["api_key"]),
        "configured": bool(has_key),
        "timeout_sec": cfg["timeout_sec"],
        "temperature": cfg["temperature"],
        "max_tokens": cfg["max_tokens"],
        "note": note,
        "env_override": cfg["env_override"],
        "file": str(_config_path(config_dir)),
    }


def _write_private(path: Path, data: Dict[str, Any]) -> None:
    atomic_write_json(path, data)
    try:
        os.chmod(str(path), 0o600)
    except Exception:
        pass


def save_ai_settings(config_dir: Any, payload: Any) -> Dict[str, Any]:
    """保存 AI 设置；空/缺失 api_key 保留现有 key；不返回明文 key。"""
    if not isinstance(payload, dict):
        raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
    path = _config_path(config_dir)
    existing = _read_file(config_dir)
    new_data: Dict[str, Any] = dict(existing)

    if "base_url" in payload and payload.get("base_url") not in (None, ""):
        url = _normalize_url(payload.get("base_url"))
        if not url:
            raise LiveError("base_url 必须以 http:// 或 https:// 开头", "INVALID_ARGUMENT", 400)
        parsed = urllib.parse.urlsplit(url)
        if not parsed.netloc:
            raise LiveError("base_url 不是合法 URL", "INVALID_ARGUMENT", 400)
        new_data["base_url"] = url
    elif "base_url" in payload and payload.get("base_url") == "" and not existing.get("base_url"):
        new_data["base_url"] = DEFAULT_BASE_URL

    if "model" in payload:
        model = str(payload.get("model") or "").strip()
        if not model or len(model) > 128:
            raise LiveError("model 必须为非空字符串且不超过 128 字符", "INVALID_ARGUMENT", 400)
        new_data["model"] = model

    if payload.get("clear_api_key") is True:
        new_data.pop("api_key", None)
    if "api_key" in payload:
        raw_key = payload.get("api_key")
        if raw_key is not None and not isinstance(raw_key, str):
            raise LiveError("api_key 必须为字符串", "INVALID_ARGUMENT", 400)
        key = (raw_key or "").strip()
        if key:
            new_data["api_key"] = key
        # 空字符串 / None = 保留现有 key（不清除）

    if "timeout_sec" in payload and payload.get("timeout_sec") not in (None, ""):
        timeout = _to_float(payload.get("timeout_sec"), -1.0)
        if timeout < 3.0 or timeout > 300.0:
            raise LiveError("timeout_sec 必须在 3–300 秒之间", "INVALID_ARGUMENT", 400)
        new_data["timeout_sec"] = round(timeout, 2)
    if "temperature" in payload and payload.get("temperature") not in (None, ""):
        temp = _to_float(payload.get("temperature"), -1.0)
        if temp < 0.0 or temp > 2.0:
            raise LiveError("temperature 必须在 0–2 之间", "INVALID_ARGUMENT", 400)
        new_data["temperature"] = round(temp, 3)
    if "max_tokens" in payload and payload.get("max_tokens") not in (None, ""):
        mt = _to_float(payload.get("max_tokens"), -1.0)
        if mt < 32 or mt > 8192:
            raise LiveError("max_tokens 必须在 32–8192 之间", "INVALID_ARGUMENT", 400)
        new_data["max_tokens"] = int(mt)

    new_data.setdefault("base_url", DEFAULT_BASE_URL)
    new_data.setdefault("model", DEFAULT_MODEL)
    new_data.setdefault("timeout_sec", DEFAULT_TIMEOUT_SEC)
    new_data.setdefault("temperature", DEFAULT_TEMPERATURE)
    new_data.setdefault("max_tokens", DEFAULT_MAX_TOKENS)
    changed = new_data != existing or not path.is_file()
    if changed:
        try:
            _write_private(path, new_data)
        except Exception as exc:
            raise LiveError("保存 AI 设置失败：无法写入 ai.local.json", "AI_SETTINGS_SAVE_FAILED", 500, {"reason": type(exc).__name__})
    return {"ok": True, "changed": bool(changed), "settings": get_ai_settings(config_dir)}


# ---------------------------------------------------------------------------
# Chat Completions
# ---------------------------------------------------------------------------
def _chat_url(base_url: str) -> str:
    url = _normalize_url(base_url) or DEFAULT_BASE_URL
    if url.endswith("/chat/completions"):
        return url
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path.rstrip("/")
    if path.endswith("/v1"):
        return url + "/chat/completions"
    return url + "/v1/chat/completions"


def _safe_detail(text: Any, secret: str) -> str:
    """从上游错误 JSON 中提取安全的短消息（剔除 key，截断）。"""
    raw = str(text or "")
    if secret:
        raw = raw.replace(secret, "***")
    detail = ""
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or "")
            elif isinstance(err, str):
                detail = err
            if not detail:
                detail = str(data.get("message") or data.get("msg") or "")
    except Exception:
        detail = raw
    detail = " ".join(detail.split())
    if len(detail) > 180:
        detail = detail[:180] + "…"
    return detail


def _post_chat(cfg: Dict[str, Any], messages: List[Dict[str, str]], *, max_tokens: int, temperature: float, timeout_sec: float) -> Tuple[str, Dict[str, Any], str]:
    """发一次 chat/completions；失败抛 LiveError（AI_TIMEOUT / AI_REQUEST_FAILED / AI_INVALID_RESPONSE）。"""
    api_key = str(cfg.get("api_key") or "")
    if not api_key:
        raise LiveError("尚未配置 AI API Key（ai.local.json 或环境变量 TRADINGFLOW_AI_API_KEY）", "AI_NOT_CONFIGURED", 400)
    url = _chat_url(str(cfg.get("base_url") or ""))
    body = json.dumps(
        {
            "model": cfg.get("model") or DEFAULT_MODEL,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
            "stream": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": "Bearer " + api_key,
        "User-Agent": "TradingFlow/1.0",
    }
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=float(timeout_sec)) as resp:
            raw = resp.read()
            status = int(getattr(resp, "status", 200) or 200)
    except urllib.error.HTTPError as exc:
        try:
            err_raw = exc.read()
        except Exception:
            err_raw = b""
        detail = _safe_detail(err_raw.decode("utf-8", errors="replace"), api_key)
        status = int(getattr(exc, "code", 0) or 0)
        if status in (401, 403):
            msg = "AI 服务认证失败（HTTP %d）：请检查 API Key 是否正确/有权限" % status
        elif status == 404:
            msg = "AI 接口不存在（HTTP 404）：请检查 base_url 是否正确（应指向 OpenAI 兼容的 /v1 或 /chat/completions）"
        elif status == 429:
            msg = "AI 服务请求过于频繁或额度不足（HTTP 429），请稍后重试"
        elif status >= 500:
            msg = "AI 服务暂时不可用（HTTP %d）" % status
        else:
            msg = "AI 请求失败（HTTP %d）%s" % (status, ("：" + detail) if detail else "")
        raise LiveError(msg, "AI_REQUEST_FAILED", 502, {"http_status": status})
    except (socket.timeout, TimeoutError) as exc:
        raise LiveError("AI 请求超时（%.0f 秒）：请检查网络或调大 timeout_sec" % float(timeout_sec), "AI_TIMEOUT", 504) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower():
            raise LiveError("AI 请求超时（%.0f 秒）：请检查网络或调大 timeout_sec" % float(timeout_sec), "AI_TIMEOUT", 504) from exc
        raise LiveError("无法连接 AI 服务：请检查 base_url 与网络连接", "AI_REQUEST_FAILED", 502, {"reason": type(reason).__name__}) from exc
    except LiveError:
        raise
    except Exception as exc:
        raise LiveError("AI 请求失败：%s" % type(exc).__name__, "AI_REQUEST_FAILED", 502) from exc

    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        raise LiveError("AI 服务返回了无法解析的响应（非 JSON）", "AI_INVALID_RESPONSE", 502)
    if not isinstance(data, dict):
        raise LiveError("AI 服务返回格式异常", "AI_INVALID_RESPONSE", 502)
    choices = data.get("choices")
    content = ""
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict):
            raw_content = message.get("content")
            if isinstance(raw_content, str):
                content = raw_content
            elif isinstance(raw_content, list):
                parts: List[str] = []
                for part in raw_content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        parts.append(part["text"])
                    elif isinstance(part, str):
                        parts.append(part)
                content = "".join(parts)
        elif isinstance(choices[0].get("text"), str):
            content = choices[0]["text"]
    content = str(content or "").strip()
    if not content:
        raise LiveError("AI 服务返回内容为空", "AI_INVALID_RESPONSE", 502)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    safe_usage = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
        if key in usage:
            try:
                safe_usage[key] = int(usage[key])
            except (TypeError, ValueError):
                pass
    model = str(data.get("model") or cfg.get("model") or DEFAULT_MODEL)
    return content, safe_usage, model


def _overrides_from_payload(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    out: Dict[str, Any] = {}
    for key in ("base_url", "model", "api_key", "timeout_sec"):
        value = payload.get(key)
        if value not in (None, ""):
            out[key] = value
    if "base_url" in out:
        if not _normalize_url(out["base_url"]):
            raise LiveError("base_url 必须以 http:// 或 https:// 开头", "INVALID_ARGUMENT", 400)
        out["base_url"] = _normalize_url(out["base_url"])
    if "timeout_sec" in out:
        timeout = _to_float(out["timeout_sec"], -1.0)
        if timeout < 3.0 or timeout > 300.0:
            raise LiveError("timeout_sec 必须在 3–300 秒之间", "INVALID_ARGUMENT", 400)
        out["timeout_sec"] = timeout
    if "api_key" in out:
        if not isinstance(out["api_key"], str):
            raise LiveError("api_key 必须为字符串", "INVALID_ARGUMENT", 400)
        out["api_key"] = out["api_key"].strip()
    if "model" in out:
        out["model"] = str(out["model"]).strip()
    return out


def test_ai_connection(config_dir: Any, payload: Any = None, logger: Any = None) -> Dict[str, Any]:
    """用提供/已存配置发一次最小 chat 请求；不保存、不写文件；失败返回 ok=False（不抛异常）。"""
    t0 = time.perf_counter()
    cfg: Optional[Dict[str, Any]] = None
    try:
        overrides = _overrides_from_payload(payload)
        cfg = _effective(config_dir, overrides)
    except LiveError as exc:
        return {"ok": False, "message": exc.message, "latency_ms": None, "model": None, "code": exc.code}
    model_name = str((cfg or {}).get("model") or DEFAULT_MODEL)
    if not cfg or not cfg.get("api_key"):
        return {
            "ok": False,
            "message": "尚未配置 AI API Key：请填写 API Key（保存到 ai.local.json 或设置环境变量 TRADINGFLOW_AI_API_KEY）",
            "latency_ms": 0.0,
            "model": model_name,
            "code": "AI_NOT_CONFIGURED",
        }
    try:
        content, _usage, model = _post_chat(
            cfg,
            [{"role": "user", "content": "回复 OK"}],
            max_tokens=8,
            temperature=0.0,
            timeout_sec=float(cfg["timeout_sec"]),
        )
        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        try:
            if logger is not None:
                logger.info("system", "AI 连接测试成功", {"model": model, "elapsed_ms": elapsed})
        except Exception:
            pass
        short = content.replace("\n", " ").strip()
        if len(short) > 40:
            short = short[:40] + "…"
        return {
            "ok": True,
            "message": "AI 服务连接成功（模型 %s）%s" % (model, ("，返回：" + short) if short else ""),
            "latency_ms": elapsed,
            "model": model,
            "usage": _usage,
        }
    except LiveError as exc:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        try:
            if logger is not None:
                logger.warning("system", "AI 连接测试失败", {"code": exc.code, "elapsed_ms": elapsed, "model": model_name})
        except Exception:
            pass
        return {"ok": False, "message": exc.message, "latency_ms": elapsed, "model": model_name, "code": exc.code}
    except Exception as exc:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        return {"ok": False, "message": "AI 连接测试失败：%s" % type(exc).__name__, "latency_ms": elapsed, "model": model_name, "code": "AI_REQUEST_FAILED"}


# ---------------------------------------------------------------------------
# 回测分析 prompt
# ---------------------------------------------------------------------------
def _fmt_ts(ms: Any) -> str:
    try:
        return utc_iso(int(ms))
    except Exception:
        return str(ms)


def _fmt_num(value: Any, digits: int = 2) -> str:
    try:
        return ("%." + str(digits) + "f") % float(value)
    except (TypeError, ValueError):
        return str(value)


def _equity_sample(curve: Any, limit: int = 12) -> Dict[str, Any]:
    pts: List[Dict[str, Any]] = []
    if isinstance(curve, list):
        for row in curve:
            if not isinstance(row, dict):
                continue
            try:
                eq = float(row.get("equity"))
            except (TypeError, ValueError):
                continue
            try:
                t = int(row.get("time") or 0)
            except (TypeError, ValueError):
                t = 0
            try:
                dd = float(row.get("drawdown_pct") or 0.0)
            except (TypeError, ValueError):
                dd = 0.0
            pts.append({"time": t, "equity": eq, "drawdown_pct": dd})
    if not pts:
        return {"points": [], "start": None, "end": None, "high": None, "low": None, "max_drawdown_pct": None, "peak_time": None, "trough_time": None}
    peak = pts[0]["equity"]
    peak_idx = 0
    worst = 0.0
    worst_peak = 0
    worst_trough = 0
    high_idx = 0
    low_idx = 0
    for i, p in enumerate(pts):
        if p["equity"] > peak:
            peak = p["equity"]
            peak_idx = i
        if p["equity"] > pts[high_idx]["equity"]:
            high_idx = i
        if p["equity"] < pts[low_idx]["equity"]:
            low_idx = i
        dd = (peak - p["equity"]) / peak * 100.0 if peak > 0 else 0.0
        if dd > worst:
            worst = dd
            worst_peak = peak_idx
            worst_trough = i
    n = len(pts)
    keep = {0, n - 1, high_idx, low_idx, worst_peak, worst_trough}
    slots = max(0, limit - len(keep))
    if slots > 0 and n > 1:
        for k in range(1, slots + 1):
            keep.add(int(round(k * (n - 1) / float(slots + 1))))
    if n > 1 and len(keep) < min(limit, n):
        for k in range(min(limit, n)):
            keep.add(int(round(k * (n - 1) / float(max(1, min(limit, n) - 1)))))
    selected = [pts[i] for i in sorted(keep)][: max(limit, 6)]
    return {
        "points": selected,
        "start": pts[0],
        "end": pts[-1],
        "high": pts[high_idx],
        "low": pts[low_idx],
        "max_drawdown_pct": round(worst, 4),
        "peak_time": _fmt_ts(pts[worst_peak]["time"]),
        "trough_time": _fmt_ts(pts[worst_trough]["time"]),
        "count": n,
    }


def _trades_summary(trades: Any) -> Dict[str, Any]:
    rows = [t for t in (trades or []) if isinstance(t, dict)]
    wins = [t for t in rows if _to_float(t.get("pnl"), 0.0) > 0]
    losses = [t for t in rows if _to_float(t.get("pnl"), 0.0) < 0]
    total_pnl = sum(_to_float(t.get("pnl"), 0.0) for t in rows)
    avg_win = (sum(_to_float(t.get("pnl"), 0.0) for t in wins) / len(wins)) if wins else 0.0
    avg_loss = (sum(_to_float(t.get("pnl"), 0.0) for t in losses) / len(losses)) if losses else 0.0
    reasons: Dict[str, int] = {}
    for t in rows:
        key = str(t.get("exit_reason") or "unknown")
        reasons[key] = reasons.get(key, 0) + 1
    bars = [_to_float(t.get("bars_held"), 0.0) for t in rows]
    best = max(rows, key=lambda t: _to_float(t.get("pnl"), 0.0)) if rows else None
    worst = min(rows, key=lambda t: _to_float(t.get("pnl"), 0.0)) if rows else None

    def _brief(t: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not t:
            return None
        return {
            "symbol": t.get("symbol"),
            "side": t.get("side"),
            "pnl": round(_to_float(t.get("pnl"), 0.0), 2),
            "pnl_pct": round(_to_float(t.get("pnl_pct"), 0.0), 2),
            "exit_reason": t.get("exit_reason"),
            "bars_held": t.get("bars_held"),
            "entry_price": t.get("entry_price"),
            "exit_price": t.get("exit_price"),
        }

    return {
        "count": len(rows),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / len(rows) * 100.0, 2) if rows else 0.0,
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "payoff_ratio": round(abs(avg_win / avg_loss), 2) if avg_loss else None,
        "sum_pnl": round(total_pnl, 2),
        "avg_bars_held": round(sum(bars) / len(bars), 2) if bars else 0.0,
        "exit_reasons": reasons,
        "best_trade": _brief(best),
        "worst_trade": _brief(worst),
        "recent_samples": [
            {
                "symbol": t.get("symbol"),
                "side": t.get("side"),
                "entry_time": _fmt_ts(t.get("entry_time")),
                "exit_time": _fmt_ts(t.get("exit_time")),
                "entry_price": t.get("entry_price"),
                "exit_price": t.get("exit_price"),
                "pnl": round(_to_float(t.get("pnl"), 0.0), 2),
                "pnl_pct": round(_to_float(t.get("pnl_pct"), 0.0), 2),
                "fees": round(_to_float(t.get("fees"), 0.0), 2),
                "exit_reason": t.get("exit_reason"),
                "bars_held": t.get("bars_held"),
            }
            for t in rows[-8:]
        ],
    }


def build_analysis_prompt(result: Dict[str, Any], scheme: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
    """构造中文、结构化的分析 prompt；只包含回测统计，不含账户/密钥/路径。"""
    scheme = scheme if isinstance(scheme, dict) else {}
    metrics = result.get("metrics") if isinstance(result.get("metrics"), dict) else {}
    config = result.get("config") if isinstance(result.get("config"), dict) else {}
    source = str(result.get("source") or "unknown")
    is_demo = bool(result.get("source_is_demo")) or source == "synthetic"
    source_display = str(result.get("source_display_name") or "").strip()
    if not source_display:
        source_display = "合成演示数据" if is_demo else ("OKX 实盘行情（同步实盘）" if source == "okx" else source)
    symbols = result.get("symbols") if isinstance(result.get("symbols"), list) else []
    curve = _equity_sample(result.get("equity_curve"), 12)
    trades = _trades_summary(result.get("trades"))
    ann_ret = result_annualized_return_pct(result)
    period_days = result_period_days(result)
    ls = result_long_short_stats(result)
    instr = scheme.get("description") or ""
    if len(str(instr)) > 200:
        instr = str(instr)[:200] + "…"
    equity_lines: List[str] = []
    for p in curve["points"]:
        equity_lines.append("- %s | 权益 %s | 回撤 %s%%" % (_fmt_ts(p["time"]), _fmt_num(p["equity"]), _fmt_num(p["drawdown_pct"])))
    reason_text = "，".join("%s=%d" % (k, v) for k, v in sorted(trades["exit_reasons"].items())) or "无"
    sample_lines: List[str] = []
    for t in trades["recent_samples"]:
        sample_lines.append(
            "- %s %s | 开 %s → 平 %s | 数量? | PnL %s（%s%%）| %s | 持仓 %s 根 | 费用 %s"
            % (
                t.get("symbol"), t.get("side"), _fmt_num(t.get("entry_price"), 6), _fmt_num(t.get("exit_price"), 6),
                _fmt_num(t.get("pnl")), _fmt_num(t.get("pnl_pct")), t.get("exit_reason"), t.get("bars_held"), _fmt_num(t.get("fees")),
            )
        )
    start_t = _fmt_ts(curve["start"]["time"]) if curve["start"] else "未知"
    end_t = _fmt_ts(curve["end"]["time"]) if curve["end"] else "未知"
    peak_t = curve["peak_time"] if curve["max_drawdown_pct"] is not None else "未知"
    trough_t = curve["trough_time"] if curve["max_drawdown_pct"] is not None else "未知"
    demo_line = (
        "**数据源：%s —— 合成/演示数据（source_is_demo=true），不得当作真实市场表现。**" % source_display
        if is_demo
        else "数据源：%s（source_is_demo=false，实盘公共行情已收盘 K 线；仍请说明回测/样本外局限）。" % source_display
    )
    user_prompt = "\n".join(
        [
            "请基于以下 TradingFlow 回测统计输出中文 Markdown 分析报告。",
            "",
            "## 一、回测概况",
            "- 方案名称：%s" % (result.get("scheme_name") or scheme.get("name") or result.get("scheme_id") or "未知"),
            "- 方案 ID：%s" % (result.get("scheme_id") or scheme.get("id") or "未知"),
            "- 周期：%s；标的（%d 个）：%s" % (result.get("timeframe") or "未知", len(symbols), "、".join(str(s) for s in symbols) or "未知"),
            "- K 线数量请求：%s；回测区间：%s ~ %s（UTC）" % (result.get("bars"), start_t, end_t),
            "- 数据源：%s" % demo_line,
            "- 方案说明：%s" % (instr or "（未提供）"),
            "",
            "## 二、回测配置（完整）",
            "```json",
            json.dumps(config, ensure_ascii=False, indent=2, default=str),
            "```",
            "",
            "## 三、绩效指标（完整，来自系统计算）",
            "- 累计收益 total_return_pct = %s%%；年化收益 annualized_return_pct = %s%%（按 365 天/年几何年化，区间约 %s 天；区间不足 1 天不年化）" % (
                metrics.get("total_return_pct"),
                ("%.4f" % ann_ret) if ann_ret is not None else "不可用",
                ("%.2f" % period_days) if period_days is not None else "未知",
            ),
            "- 多仓（long）盈利 long_profit = %s USDT（%d 笔，胜率 %s%%）；空仓（空头持仓 short）盈利 short_profit = %s USDT（%d 笔，胜率 %s%%）" % (
                _fmt_num(ls.get("long_profit")), ls.get("long_trades", 0), ls.get("long_win_rate_pct", 0.0),
                _fmt_num(ls.get("short_profit")), ls.get("short_trades", 0), ls.get("short_win_rate_pct", 0.0),
            ),
            "- 多仓 + 空仓已实现净盈亏 = %s USDT（交易明细 pnl 合计；已扣手续费）" % _fmt_num(
                float(ls.get("long_profit") or 0.0) + float(ls.get("short_profit") or 0.0)
            ),
            "```json",
            json.dumps(metrics, ensure_ascii=False, indent=2, default=str),
            "```",
            "",
            "## 四、权益曲线（抽样，共 %d 个点）" % curve.get("count", 0),
            "- 起始权益 %s；结束权益 %s；最高 %s；最低 %s" % (
                _fmt_num((curve["start"] or {}).get("equity")), _fmt_num((curve["end"] or {}).get("equity")),
                _fmt_num((curve["high"] or {}).get("equity")), _fmt_num((curve["low"] or {}).get("equity")),
            ),
            "- 回撤：系统 metrics.max_drawdown_pct = %s%%；曲线推算最大回撤 %s%%（峰值时间 %s，谷值时间 %s）" % (
                metrics.get("max_drawdown_pct"), curve.get("max_drawdown_pct"), peak_t, trough_t,
            ),
            "- 基准收益 benchmark_return_pct = %s%%" % metrics.get("benchmark_return_pct"),
            "抽样点：",
            *equity_lines,
            "",
            "## 五、交易统计（由 trades 汇总）",
            "- 总交易 %d 笔（盈利 %d / 亏损 %d，胜率 %s%%）；多/空：%s / %s" % (
                trades["count"], trades["wins"], trades["losses"], reasons if False else trades["win_rate_pct"],
                metrics.get("long_trades"), metrics.get("short_trades"),
            ),
            "- 盈利因子 profit_factor=%s；平均盈利 %s / 平均亏损 %s；盈亏比（平均盈利/|平均亏损|）=%s" % (
                metrics.get("profit_factor"), trades["avg_win"], trades["avg_loss"], trades["payoff_ratio"],
            ),
            "- 平均每笔 PnL %s；平均持仓 %s 根；总手续费 %s；风险熔断：%s（%s）" % (
                metrics.get("avg_trade_pnl"), trades["avg_bars_held"], metrics.get("total_fees"),
                metrics.get("risk_halted"), metrics.get("halt_reason"),
            ),
            "- 退出原因分布：%s" % reason_text,
            "- 最大盈利单：%s；最大亏损单：%s" % (json.dumps(trades["best_trade"], ensure_ascii=False), json.dumps(trades["worst_trade"], ensure_ascii=False)),
            "",
            "## 六、近期交易样本（最近 %d 笔）" % len(trades["recent_samples"]),
            *(sample_lines or ["- 无交易样本"]),
            "",
            "## 七、输出要求",
            "请严格按以下 5 个二级标题输出（可加粗/表格/要点）：",
            "① 结论摘要：2–4 条，先给总体判断，引用累计收益/年化收益、多仓与空仓分别盈利、回撤/夏普/交易数；如为合成数据必须提醒。",
            "② 收益与风险归因：结合权益曲线、回撤、收益风险比、基准对比、多空盈利拆分、费用与退出原因，区分事实与推测。",
            "③ 交易行为：胜率、盈亏比、多空分布、持仓时长、退出原因、单笔极值；分析是否存在过度交易/频繁止损/过早止盈等迹象（须有数字依据）。",
            "④ 主要问题与改进建议：列出 3–6 条具体、可验证的改进方向（如参数稳健性、样本外验证、风控阈值、成本敏感性），不要给具体买卖指令或收益承诺。",
            "⑤ 数据与验证局限：样本长度、单一周期/标的、合成数据、手续费/滑点假设、过拟合/幸存者偏差、未做样本外与实盘验证等。",
            "注意：不得编造未提供的数据；只基于以上统计；结尾写明“以上分析仅基于回测统计，不构成投资建议，不保证未来收益”。",
        ]
    )
    return _SYSTEM_PROMPT, user_prompt


# ---------------------------------------------------------------------------
# 分析入口（controller 调用）
# ---------------------------------------------------------------------------
def analyze_backtest(controller: Any, payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
    config_dir = controller.paths.config_dir
    # 先检查 AI 是否已配置（未配置时优先提示配置，而不是先报“无回测结果”）
    cfg = _effective(config_dir)
    if not cfg.get("api_key"):
        raise LiveError("尚未配置 AI API Key：请在设置中填写并保存，或设置环境变量 TRADINGFLOW_AI_API_KEY", "AI_NOT_CONFIGURED", 400)
    result = payload.get("result")
    scheme = payload.get("scheme") if isinstance(payload.get("scheme"), dict) else None
    scheme_id = str(payload.get("scheme_id") or (result or {}).get("scheme_id") if isinstance(result, dict) else payload.get("scheme_id") or "")
    if not isinstance(result, dict) or not isinstance(result.get("metrics"), dict):
        sid = str(payload.get("scheme_id") or controller.active_scheme_id or "").strip()
        if not sid:
            raise LiveError("未提供回测结果，也没有可用的当前方案", "AI_NO_BACKTEST_RESULT", 404)
        latest = controller.latest_result(sid)
        result = latest.get("result") if isinstance(latest, dict) else None
        if not isinstance(result, dict):
            raise LiveError("方案 %s 暂无回测结果，请先运行回测后再分析" % sid, "AI_NO_BACKTEST_RESULT", 404)
        scheme_id = str(result.get("scheme_id") or sid)
    else:
        scheme_id = str(result.get("scheme_id") or payload.get("scheme_id") or controller.active_scheme_id or "")
    if scheme is None and scheme_id:
        try:
            scheme = controller.repository.get_scheme(scheme_id)
        except Exception:
            scheme = None

    system_prompt, user_prompt = build_analysis_prompt(result, scheme)
    t0 = time.perf_counter()
    try:
        content, usage, model = _post_chat(
            cfg,
            [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            max_tokens=int(cfg["max_tokens"]),
            temperature=float(cfg["temperature"]),
            timeout_sec=float(cfg["timeout_sec"]),
        )
    except LiveError as exc:
        try:
            if controller.logger is not None:
                controller.logger.warning("system", "AI 回测分析失败", {"code": exc.code, "result_id": result.get("result_id"), "scheme_id": scheme_id, "model": cfg.get("model")})
        except Exception:
            pass
        raise
    elapsed_ms = int(round((time.perf_counter() - t0) * 1000.0))
    out = {
        "ok": True,
        "analysis": content,
        "model": model,
        "elapsed_ms": elapsed_ms,
        "usage": usage,
        "generated_at": utc_iso(),
        "result_id": result.get("result_id"),
        "scheme_id": result.get("scheme_id") or scheme_id or None,
        "scheme_name": result.get("scheme_name") or (scheme or {}).get("name"),
    }
    try:
        if controller.logger is not None:
            controller.logger.info("system", "AI 回测分析完成", {"result_id": out["result_id"], "scheme_id": out["scheme_id"], "model": model, "elapsed_ms": elapsed_ms, "usage": usage, "analysis_chars": len(content)})
    except Exception:
        pass
    return out
