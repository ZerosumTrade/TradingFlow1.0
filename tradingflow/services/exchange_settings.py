"""交易所 API 设置：凭证安全存储（secrets.local.json）、适配器/环境切换、连接测试。

安全约定
========
* 明文凭证只写入 ``<data_dir>/config/secrets.local.json`` 的 ``okx_demo`` / ``okx_live`` 段（原子写、
  尽量 0600），保留其他顶层键与另一环境段；**绝不写日志、绝不回显、绝不出现在返回值**。
* ``get_settings`` 只返回掩码（``abcd…wxyz``）与 ``has_*`` 布尔。
* ``test_connection`` **不保存任何内容、不写 secrets 文件**；未保存的凭证通过内存 overlay 注入临时
  适配器；临时网络请求只用于轻量认证（``get_balance``），不重试、不下单。
* 错误信息会剔除已提供的密钥字面值，避免第三方错误消息回显。
"""
from __future__ import annotations

import copy
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..adapters import OkxExchange
from ..adapters.base import ExchangeError
from ..live.errors import LiveError
from ..secrets import SECRETS_FILENAME, SecretStore
from ..utils import atomic_write_json, read_json

__all__ = [
    "mask_secret",
    "get_settings",
    "save_settings_files",
    "test_connection",
    "OverlaySecretStore",
]

_FIELDS = ("api_key", "api_secret", "passphrase")
_DEFAULT_CRED_ENV: Dict[str, Dict[str, str]] = {
    "demo": {"api_key": "OKX_DEMO_API_KEY", "api_secret": "OKX_DEMO_API_SECRET", "passphrase": "OKX_DEMO_API_PASSPHRASE"},
    "live": {"api_key": "OKX_API_KEY", "api_secret": "OKX_API_SECRET", "passphrase": "OKX_API_PASSPHRASE"},
}
_SECTIONS = {"demo": "okx_demo", "live": "okx_live"}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def mask_secret(value: Any) -> str:
    """返回密钥掩码（绝不返回完整明文）：空 → ""；长串 ``abcd…wxyz``；短串仅省略号。"""
    text = str(value).strip() if value is not None else ""
    if not text:
        return ""
    if len(text) >= 12:
        return text[:4] + "…" + text[-4:]
    if len(text) >= 6:
        return text[:2] + "…" + text[-2:]
    return "…" * max(1, min(len(text), 6))


def _scrub(text: Any, secrets: List[str]) -> str:
    """从错误文本中剔除已知密钥字面值。"""
    out = str(text or "")
    for secret in secrets:
        if secret and len(secret) >= 3:
            out = out.replace(secret, "***")
    return out


def _normalize_env(value: Any, default: str = "demo") -> str:
    env = str(value or default).strip().lower()
    if env not in ("demo", "live"):
        raise LiveError("OKX 环境仅支持 demo / live（当前 %r）" % (value,), "INVALID_ARGUMENT", 400)
    return env


def _exchange_cfg(controller: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """返回 (live_cfg, exchanges_cfg) 的深拷贝。"""
    try:
        live_cfg = controller.config.live() or {}
    except Exception:
        live_cfg = {}
    try:
        exchanges = controller.config.exchanges() or {}
    except Exception:
        exchanges = {}
    return dict(live_cfg), copy.deepcopy(exchanges)


def _okx_cfg(exchanges: Dict[str, Any]) -> Dict[str, Any]:
    adapters = exchanges.get("adapters") if isinstance(exchanges.get("adapters"), dict) else {}
    okx = adapters.get("okx") if isinstance(adapters.get("okx"), dict) else {}
    return dict(okx)


def _cred_env_names(okx_cfg: Dict[str, Any], env: str) -> Dict[str, str]:
    cred_cfg = okx_cfg.get("credential_env") if isinstance(okx_cfg.get("credential_env"), dict) else {}
    section = cred_cfg.get(env) if isinstance(cred_cfg.get(env), dict) else {}
    names: Dict[str, str] = {}
    for field in _FIELDS:
        value = section.get(field) if isinstance(section, dict) else None
        names[field] = str(value or _DEFAULT_CRED_ENV[env][field])
    return names


def _okx_base_url(okx_cfg: Dict[str, Any], env: str) -> str:
    endpoints = okx_cfg.get("endpoints") if isinstance(okx_cfg.get("endpoints"), dict) else {}
    ep = endpoints.get(env) if isinstance(endpoints.get(env), dict) else {}
    rest = okx_cfg.get("rest") or okx_cfg.get("base_url") or ep.get("rest") or "https://openapi.okx.com"
    return str(rest).rstrip("/")


def _secret_values(controller: Any, env: str) -> Dict[str, str]:
    """读取当前生效凭证（env 优先，其次 secrets.local.json）；仅供内部掩码/清洗使用。"""
    _live, exchanges = _exchange_cfg(controller)
    okx = _okx_cfg(exchanges)
    names = _cred_env_names(okx, env)
    store = getattr(controller, "_secrets", None)
    if store is None:
        store = SecretStore(getattr(controller.paths, "config_dir", None))
    values: Dict[str, str] = {}
    section = _SECTIONS[env]
    for field in _FIELDS:
        try:
            val = store.get(names[field], None, section=section)
        except Exception:
            val = None
        values[field] = str(val).strip() if val is not None else ""
    return values


# ---------------------------------------------------------------------------
# 读取设置
# ---------------------------------------------------------------------------
def get_settings(controller: Any) -> Dict[str, Any]:
    """返回交易所 API 设置（只含掩码与存在性，绝不含明文/密钥/短语）。"""
    live_cfg, exchanges = _exchange_cfg(controller)
    adapters = exchanges.get("adapters") if isinstance(exchanges.get("adapters"), dict) else {}
    adapter = str(live_cfg.get("adapter") or exchanges.get("default") or "paper").strip().lower()
    if adapter not in ("paper", "okx"):
        adapter = "paper"
    okx = _okx_cfg(exchanges)
    env = str(okx.get("environment") or "demo").strip().lower()
    if env not in ("demo", "live"):
        env = "demo"
    names = _cred_env_names(okx, env)
    section = _SECTIONS[env]
    store = getattr(controller, "_secrets", None) or SecretStore(getattr(controller.paths, "config_dir", None))
    values: Dict[str, str] = {}
    for field in _FIELDS:
        try:
            val = store.get(names[field], None, section=section)
        except Exception:
            val = None
        values[field] = str(val).strip() if val is not None else ""
    has_key = bool(values["api_key"])
    has_secret = bool(values["api_secret"])
    has_pass = bool(values["passphrase"])
    adapter_cfg = adapters.get(adapter) if isinstance(adapters.get(adapter), dict) else {}
    adapter_name = str(adapter_cfg.get("display_name") or ("Paper 模拟交易所" if adapter == "paper" else "OKX 永续合约"))
    if adapter == "paper":
        configured = True
        note = "Paper 模拟盘：本地合成行情与虚拟资金，不连接交易所、不下真实订单。可在此预填 OKX 凭证后切换适配器。"
    elif not (has_key and has_secret and has_pass):
        configured = False
        note = "OKX 需要 API Key、API Secret 与 Passphrase 三项凭证；可写入本地 secrets.local.json 或设置环境变量（环境变量优先）。"
    elif env == "live":
        configured = True
        note = "真实资金（OKX live）：启用实盘总开关还需环境变量闸门与确认短语；请确认 API 权限最小化并先在模拟盘验证。"
    else:
        configured = True
        note = "OKX 模拟盘（demo）：使用模拟交易环境，不涉及真实资金；适配器会自动识别买卖模式（net_mode）或双向持仓模式（long_short_mode）。"
    env_override = [names[f] for f in _FIELDS if os.environ.get(names[f], "").strip()]
    # Paper 的 environment 固定为 simulated；OKX 才暴露 demo/live（OKX 当前环境另见 okx_environment）
    display_env = "simulated" if adapter == "paper" else env
    return {
        "adapter": adapter,
        "environment": display_env,
        "okx_environment": env,
        "api_key_masked": mask_secret(values["api_key"]),
        "has_api_key": has_key,
        "has_api_secret": has_secret,
        "has_passphrase": has_pass,
        "configured": bool(configured),
        "base_url": _okx_base_url(okx, env),
        "adapter_name": adapter_name,
        "note": note,
        "credential_env": dict(names),
        "section": section,
        "env_override": bool(env_override),
        "env_override_names": env_override,
    }


# ---------------------------------------------------------------------------
# 保存设置（仅写文件；重启引擎由 controller 负责）
# ---------------------------------------------------------------------------
def _write_private_json(path: Path, data: Any) -> None:
    """原子写 JSON 并尽量设置 0600 权限（Windows 上 no-op）。"""
    atomic_write_json(path, data)
    try:
        os.chmod(str(path), 0o600)
    except Exception:
        pass


def save_settings_files(controller: Any, payload: Any) -> Dict[str, Any]:
    """校验并持久化交易所设置；返回不含密钥的变更摘要。失败抛 LiveError（不假装成功）。"""
    if not isinstance(payload, dict):
        raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
    live_cfg, exchanges = _exchange_cfg(controller)
    current_adapter = str(live_cfg.get("adapter") or exchanges.get("default") or "paper").strip().lower()
    okx = _okx_cfg(exchanges)
    current_env = str(okx.get("environment") or "demo").strip().lower()
    if current_env not in ("demo", "live"):
        current_env = "demo"

    adapter = payload.get("adapter", current_adapter)
    if not isinstance(adapter, str) or adapter.strip().lower() not in ("paper", "okx"):
        raise LiveError("adapter 仅支持 paper 或 okx", "INVALID_ARGUMENT", 400)
    adapter = adapter.strip().lower()
    raw_env = payload.get("environment", None)
    raw_env_text = str(raw_env).strip().lower() if raw_env is not None else ""
    persist_okx_env = False
    if adapter == "paper":
        # Paper：environment 接受 simulated / demo / 空 → 统一归一化为 simulated；
        # 不改写 OKX 的 environment（保留用户之前配置的 demo/live，供以后切换 OKX 使用）。
        if raw_env_text in ("", "simulated", "demo"):
            env = current_env
            display_env = "simulated"
        else:
            raise LiveError(
                "Paper 模拟盘不支持 environment=%r；如需配置 OKX 实盘/模拟盘，请选择 OKX 适配器" % (raw_env,),
                "INVALID_ARGUMENT",
                400,
            )
    else:
        env = _normalize_env(raw_env if raw_env_text else current_env, current_env)
        display_env = env
        persist_okx_env = True

    clear = payload.get("clear_credentials") is True
    provided: Dict[str, str] = {}
    for field in _FIELDS:
        if field not in payload:
            continue
        raw = payload.get(field)
        if raw is None:
            continue
        if not isinstance(raw, str):
            raise LiveError("%s 必须为字符串" % field, "INVALID_ARGUMENT", 400)
        value = raw.strip()
        if value:
            provided[field] = value  # 空字符串 = 保留现有值

    paths = controller.paths
    config_dir = Path(paths.config_dir)
    config_dir.mkdir(parents=True, exist_ok=True)
    secrets_path = config_dir / SECRETS_FILENAME
    existing_raw = read_json(secrets_path, {}) if secrets_path.exists() else {}
    existing: Dict[str, Any] = dict(existing_raw) if isinstance(existing_raw, dict) else {}
    section = _SECTIONS[env]
    names = _cred_env_names(okx, env)
    current_section = existing.get(section) if isinstance(existing.get(section), dict) else {}
    new_section: Dict[str, Any] = {} if clear else dict(current_section)
    # 规范化：只保留/写入标准字段；用户可能使用 camelCase 别名 → 读取时保留但覆盖标准字段
    if not clear:
        for alias, canonical in (("apiKey", "api_key"), ("apiSecret", "api_secret"), ("passPhrase", "passphrase"), ("pass_phrase", "passphrase")):
            if alias in new_section and canonical not in new_section:
                new_section[canonical] = new_section.pop(alias)
    for field, value in provided.items():
        new_section[field] = value

    secrets_changed = False
    new_data: Dict[str, Any] = dict(existing)
    if clear or provided:
        # 旧式顶层环境变量名键会优先于嵌套段，保存/清除时一并移除，确保设置生效
        for field in _FIELDS:
            if clear or field in provided:
                new_data.pop(names[field], None)
        if new_section:
            new_data[section] = new_section
        else:
            new_data.pop(section, None)
        if new_data != existing:
            try:
                _write_private_json(secrets_path, new_data)
                secrets_changed = True
            except Exception as exc:
                raise LiveError("保存 API 凭证失败（未写入磁盘）", "EXCHANGE_SETTINGS_SAVE_FAILED", 500, {"reason": type(exc).__name__})

    new_live = dict(live_cfg)
    new_live["adapter"] = adapter
    new_exchanges = copy.deepcopy(exchanges)
    adapters = new_exchanges.get("adapters") if isinstance(new_exchanges.get("adapters"), dict) else {}
    okx_new = dict(adapters.get("okx") or {}) if isinstance(adapters.get("okx"), dict) else {}
    if persist_okx_env:
        okx_new["environment"] = env
    elif not okx_new.get("environment"):
        okx_new["environment"] = current_env
    adapters["okx"] = okx_new
    new_exchanges["adapters"] = adapters
    new_exchanges["default"] = adapter

    live_changed = new_live != live_cfg
    exchanges_changed = new_exchanges != exchanges
    try:
        if live_changed:
            controller.config.save("live", new_live)
        if exchanges_changed:
            controller.config.save("exchanges", new_exchanges)
    except Exception as exc:
        # 配置写失败：尽量回滚 secrets 文件，避免“半保存”造成凭证与适配器不一致
        if secrets_changed:
            try:
                if existing:
                    _write_private_json(secrets_path, existing)
                elif secrets_path.exists():
                    secrets_path.unlink()
            except Exception:
                pass
        raise LiveError("保存交易所设置失败（配置未写入）", "EXCHANGE_SETTINGS_SAVE_FAILED", 500, {"reason": type(exc).__name__})

    try:
        store = getattr(controller, "_secrets", None)
        if store is not None:
            store.reload()
        elif secrets_path.is_file():
            # 没有共享 store：由 adapter 自己按 mtime 重新读取
            pass
    except Exception:
        pass

    return {
        "adapter": adapter,
        "environment": display_env,
        "okx_environment": env,
        "secrets_changed": bool(secrets_changed),
        "config_changed": bool(live_changed or exchanges_changed),
        "cleared": bool(clear),
        "provided_fields": sorted(provided.keys()),
        "adapter_changed": adapter != current_adapter,
        "environment_changed": bool(persist_okx_env and env != current_env),
    }


# ---------------------------------------------------------------------------
# 连接测试（不保存、不写文件）
# ---------------------------------------------------------------------------
class OverlaySecretStore:
    """内存 overlay：未保存凭证优先，其余回退到真实 SecretStore（不写文件、不改环境变量）。"""

    def __init__(self, base: Any, overrides: Optional[Dict[str, str]] = None) -> None:
        self.base = base
        self.overrides: Dict[str, str] = {str(k): str(v) for k, v in (overrides or {}).items() if v}

    def get(self, name: str, default: Any = None, *, section: Optional[str] = None) -> Any:
        key = str(name or "")
        if key in self.overrides:
            return self.overrides[key]
        if self.base is not None:
            try:
                return self.base.get(name, default, section=section)
            except TypeError:
                return self.base.get(name, default)
        return default

    def status(self, names: Any = None, *, section: Optional[str] = None) -> List[Dict[str, Any]]:
        if names is None:
            names = []
        if isinstance(names, str):
            names = [names]
        out: List[Dict[str, Any]] = []
        for name in names:
            out.append({"name": name, "present": self.get(name, None, section=section) is not None})
        return out

    def reload(self) -> None:  # pragma: no cover - 兼容接口
        return None


def _new_okx_adapter(controller: Any, cfg: Dict[str, Any], overrides: Dict[str, str], section: str) -> Any:
    base_store = getattr(controller, "_secrets", None) or SecretStore(getattr(controller.paths, "config_dir", None))
    overlay = OverlaySecretStore(base_store, overrides)
    return OkxExchange(
        cfg,
        symbols=getattr(controller, "symbols", None) or [],
        logger=None,
        config_dir=getattr(controller.paths, "config_dir", None),
        secret_store=overlay,
        data_dir=getattr(controller.paths, "data_dir", None),
    )


def test_connection(controller: Any, payload: Any = None) -> Dict[str, Any]:
    """测试适配器连通性/凭证：Paper 本地成功；OKX 用临时适配器 + 未保存凭证发起轻量认证请求。

    不保存任何内容、不写 secrets 文件、不下单。任何错误都转为 ``{ok: False, message, ...}``，
    不抛堆栈、不泄露密钥。
    """
    payload = payload if isinstance(payload, dict) else {}
    live_cfg, exchanges = _exchange_cfg(controller)
    okx = _okx_cfg(exchanges)
    adapter = payload.get("adapter") or live_cfg.get("adapter") or exchanges.get("default") or "paper"
    adapter = str(adapter).strip().lower()
    if adapter not in ("paper", "okx"):
        return {"ok": False, "message": "不支持的适配器：%s（仅 paper / okx）" % adapter, "latency_ms": None, "adapter": adapter, "environment": None}
    if adapter == "paper":
        return {
            "ok": True,
            "message": "Paper 模拟盘可用：本地合成行情与虚拟资金，无需网络连接",
            "latency_ms": 0.0,
            "adapter": "paper",
            "environment": "simulated",
        }
    current_env = str(okx.get("environment") or "demo").strip().lower()
    if current_env not in ("demo", "live"):
        current_env = "demo"
    try:
        env = _normalize_env(payload.get("environment", current_env), current_env)
    except LiveError as exc:
        return {"ok": False, "message": exc.message, "latency_ms": None, "adapter": "okx", "environment": None, "code": exc.code}
    names = _cred_env_names(okx, env)
    section = _SECTIONS[env]
    overrides: Dict[str, str] = {}
    for field in _FIELDS:
        raw = payload.get(field)
        if isinstance(raw, str) and raw.strip():
            overrides[names[field]] = raw.strip()
    # 用于清洗错误文本的候选密钥（仅内存，不返回）
    scrub_values: List[str] = list(overrides.values())
    try:
        effective = _secret_values(controller, env)
        scrub_values.extend([v for v in effective.values() if v])
    except Exception:
        pass

    cfg = copy.deepcopy(okx)
    cfg["environment"] = env
    # 连接测试不做 connect() 的重型联网校验；只发一次轻量认证请求
    cfg["verify_on_connect"] = False
    t0 = time.perf_counter()
    adapter_obj: Any = None
    try:
        adapter_obj = _new_okx_adapter(controller, cfg, overrides, section)
        bal = adapter_obj.get_balance()
        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        equity = None
        if isinstance(bal, dict):
            try:
                equity = float(bal.get("equity")) if bal.get("equity") is not None else None
            except (TypeError, ValueError):
                equity = None
        label = "模拟盘（demo）" if env == "demo" else "实盘（live）"
        return {
            "ok": True,
            "message": "OKX %s 连接成功：凭证认证通过，账户余额读取正常" % label,
            "latency_ms": elapsed,
            "adapter": "okx",
            "environment": env,
            "equity": equity,
        }
    except Exception as exc:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
        code = str(getattr(exc, "code", "") or type(exc).__name__)
        raw_msg = str(getattr(exc, "message", None) or str(exc) or "连接测试失败")
        message = _scrub(raw_msg, scrub_values)
        if code == "CREDENTIALS_MISSING":
            message = _scrub(raw_msg, scrub_values)
        elif code == "EXCHANGE_AUTH_ERROR" or "认证失败" in message:
            message = "OKX 认证失败：请检查 API Key / Secret / Passphrase 是否正确、是否与当前环境（demo/live）匹配，以及 API 权限"
        elif code in ("EXCHANGE_NETWORK_ERROR", "EXCHANGE_TIMEOUT") or "网络" in message or "超时" in message:
            message = "无法连接 OKX（网络不可达或超时）：请检查网络/代理后重试；当前环境可能无法访问 OKX"
        return {
            "ok": False,
            "message": message,
            "latency_ms": elapsed,
            "adapter": "okx",
            "environment": env,
            "code": code,
        }
    finally:
        if adapter_obj is not None:
            try:
                adapter_obj.disconnect()
            except Exception:
                pass
