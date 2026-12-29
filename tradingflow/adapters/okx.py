"""OKX API v5 永续合约适配器（用户指定的主实盘对接平台）。

实现要点（严格对齐契约 §4.4）
==============================
* **签名**：``timestamp = YYYY-MM-DDTHH:MM:SS.mmmZ``（UTC，毫秒）；``prehash =
  timestamp + METHOD + requestPath + body``；HMAC-SHA256 → Base64。GET 的 query
  计入 requestPath，POST 的 JSON 字符串原样参与签名。
* **请求头**：``OK-ACCESS-KEY / OK-ACCESS-SIGN / OK-ACCESS-TIMESTAMP /
  OK-ACCESS-PASSPHRASE / Content-Type: application/json``；demo 环境额外加
  ``x-simulated-trading: 1``；``OK-ACCESS-RECV-WINDOW`` 来自配置。
* **产品**：仅 ``SWAP`` 永续；``tdMode`` 来自配置（默认 ``cross``）；持仓模式
  **自动识别**并支持 ``net_mode``（买卖/单向）与 ``long_short_mode``（双向持仓）。
  连接时读取 ``GET /account/config`` 的 ``posMode`` 并以账户实际模式为准
  （``self.pos_mode = "net" | "long_short"``）；未知模式抛
  ``ExchangeNotSupportedError``。``pos_mode`` 配置默认 ``auto``，显式值仅作提示，
  与账户不一致时自动适配并记录警告。
* **数量**：OKX ``sz`` 为张数；``contracts = qty_base / ctVal`` 按 ``lotSz`` 向下
  取整（带浮点容差），校验 ``>= minSz`` 且 > 0；不足抛
  ``ExchangeError(code="INVALID_QUANTITY")``。订单/持仓的 ``qty/filled_qty/avg``
  统一为 base 币；``lots = qty / symbol.contract_size``；订单附 ``contracts``。
* **价格**：限价按 ``tickSz`` 规范化（四舍五入到最小价位；取整后 <=0 抛
  ``INVALID_PRICE``）；市价单不上送 ``px``。
* **下单方向**：net 模式用 ``side`` + ``reduceOnly:true`` 平仓，不传 ``posSide``；
  long_short 模式**每单必传** ``posSide``（开/加多 ``buy+long``、开/加空 ``sell+short``、
  平多 ``sell+long``、平空 ``buy+short``），并且**不上送 ``reduceOnly``**（OKX 在
  long/short 模式下通过 side+posSide 约束平仓）。未显式给 ``position_side`` 时按
  ``side`` 与 ``reduce_only`` 推导。下市价单不自动重试。
* **错误映射**：网络/超时 → ``ExchangeConnectionError``；``50011``/HTTP 429 →
  ``ExchangeRateLimitError``；``50102/50105/50110/50111/50112/50113/50114`` →
  ``ExchangeAuthError``；``51008`` → ``ExchangeError(code="INSUFFICIENT_MARGIN")``；
  其他非 0 → ``ExchangeError(code="OKX_ERROR", details={"okx_code","okx_msg"})``。
  同时解析 HTTPError 响应体；绝不记录/返回密钥、Passphrase、签名。
* **凭证**：由 ``SecretStore`` 读取；缺失抛 ``ExchangeAuthError(code=
  "CREDENTIALS_MISSING")``，消息/详情只含环境变量名。构造不联网；``connect()``
  校验凭证后（默认）联网校验时间、合约规格与账户持仓模式。
* **可注入 transport**：默认 ``UrllibTransport``；测试可传带
  ``request(method, url, headers=, body=, timeout=)`` 的对象（或
  5 参数可调用对象）返回 ``HttpResponse`` / ``(status, body)`` / 带 ``status,text``
  的对象。
* **公共 WS**（可选，``use_websocket`` 默认 false）：由 ``okx_ws.OkxPublicWebSocket``
  订阅 tickers；缓存新鲜时 ``get_ticker/get_tickers`` 优先使用；失败/缺包静默降级 REST。
* **传输层拆分**：网络/代理/连接复用等实现位于 ``okx_transport.py``；本模块回导其全部名字以保持既有导入与 monkeypatch 兼容。

未验证项：当前环境无法连通 OKX，因此真实网络、真实账户、真实下单/撤单/持仓与
demo/live 环境均**未做在线验收**；仅完成离线单测（固定签名向量、请求构造、映射、
payload、错误）与代码级审查。
"""
from __future__ import annotations

import http.client
import json
import math
import re
import socket
import statistics
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .base import (
    ExchangeAdapter,
    ExchangeAuthError,
    ExchangeConnectionError,
    ExchangeError,
    ExchangeNotSupportedError,
    ExchangeRateLimitError,
)
from .okx_ws import OkxPublicWebSocket, websockets_available
from ..secrets import SecretStore
from ..timeframes import TF_MS, is_valid_timeframe
from ..utils import decimals_for_step, now_ms, round_to_step, safe_float

# 网络/传输层已拆分到 okx_transport.py；这里回导所有被移动的名字，保持既有导入兼容。
from . import okx_transport as _okx_transport
from .okx_transport import (
    OKX_REST_DEFAULT,
    OKX_REGION_API_DOMAINS,
    OKX_REGION_WS_DOMAINS,
    DEFAULT_LOCAL_PROXY_PORTS,
    HttpResponse,
    UrllibTransport,
    build_iso_timestamp,
    build_sign,
    resolve_okx_endpoints,
    resolve_proxy,
    resolve_proxy_candidates,
    _normalize_okx_ws_url,
    _to_text,
    _normalize_response,
    _parse_proxy_value,
    _host_in_no_proxy,
    _env_proxy,
    _system_proxy,
    _probe_local_proxy_port,
    _probe_local_proxies,
    _probe_local_proxy,
    _direct_route,
    _dedupe_routes,
    _percentile,
    _NetworkMetrics,
    _TokenBucket,
    _DeadlineHTTPConnection,
    _DeadlineHTTPSConnection,
)

__all__ = [
    "OkxExchange",
    "HttpResponse",
    "UrllibTransport",
    "build_sign",
    "build_iso_timestamp",
    "OKX_BAR_MAP",
    "OKX_STATE_MAP",
    "OKX_AUTH_CODES",
    "resolve_okx_endpoints",
]


# ---- 回导名字的 monkeypatch 兼容：
# 旧测试会 monkeypatch okx 模块上的 _env_proxy/_system_proxy/_probe_local_proxies 等名字；
# 模块级 __setattr__ 把对这些回导名字的替换同步到 okx_transport，使传输层内部调用也能看到补丁。
_TRANSPORT_REEXPORTS = frozenset(_okx_transport.__all__)


class _OkxModule(types.ModuleType):
    def __setattr__(self, name: str, value: Any) -> None:
        if name in _TRANSPORT_REEXPORTS:
            setattr(_okx_transport, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _OkxModule


OKX_BAR_MAP: Dict[str, str] = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "1h": "1H",
    "4h": "4H",
    "1d": "1Dutc",
}
OKX_STATE_MAP: Dict[str, str] = {
    "live": "open",
    "partially_filled": "open",
    "filled": "filled",
    "canceled": "canceled",
    "mmp_canceled": "canceled",
    "rejected": "rejected",
}
#: OKX 认证/权限类错误码（契约 §4.4）。
OKX_AUTH_CODES = frozenset({"50102", "50105", "50110", "50111", "50112", "50113", "50114"})
OKX_RATE_LIMIT_CODES = frozenset({"50011", "50013"})
OKX_INSURFFICIENT_MARGIN_CODE = "51008"
#: 公共 K 线全量历史的安全上限（15m BTC 全历史约 25 万根；1m/5m 超限时取最近 30 万根）。
ALL_HISTORY_MAX_BARS = 300_000
#: v4.3.1 全历史时间窗并行：仅有效目标 >= 8000 根且周期 <= 1h 时启用。
#: v4.4：阈值 20000 → 8000，让 16000 根回测数据（8 窗 × ~2000 根，约 161 请求）走并行。
#: v5.0：周期上限 1h → 12h（4h/6h/12h 大历史也走并行；9000×4h ≈ 8 窗 × 12 页）；
#: 1d 保持串行（OKX 实际约 2552 根，避免 16 窗空页）。
HISTORY_PARALLEL_MIN_BARS = 8_000
HISTORY_PARALLEL_WORKERS = 8
HISTORY_PARALLEL_WINDOWS_MIN = 8
HISTORY_PARALLEL_WINDOWS_MAX = 16
HISTORY_PARALLEL_MAX_TF_MS = 43_200_000

_DEFAULT_CRED_ENV: Dict[str, Dict[str, str]] = {
    "demo": {
        "api_key": "OKX_DEMO_API_KEY",
        "api_secret": "OKX_DEMO_API_SECRET",
        "passphrase": "OKX_DEMO_API_PASSPHRASE",
    },
    "live": {
        "api_key": "OKX_API_KEY",
        "api_secret": "OKX_API_SECRET",
        "passphrase": "OKX_API_PASSPHRASE",
    },
}
_CRED_SECTIONS = {"demo": "okx_demo", "live": "okx_live"}
_CRED_FIELDS = ("api_key", "api_secret", "passphrase")


# ==================================================================== 纯工具函数
def _to_num(value: Any, default: Optional[float] = None) -> Optional[float]:
    return safe_float(value, default)


def _to_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "y", "t"):
        return True
    if text in ("0", "false", "no", "off", "n", "f", ""):
        return False
    return default


def _fmt_decimal(value: float, decimals: int = 12) -> str:
    """把数量/价格格式化成普通十进制字符串（不使用科学计数法，去掉多余尾零）。"""
    try:
        text = f"{float(value):.{max(0, int(decimals))}f}"
    except (TypeError, ValueError, OverflowError):
        text = str(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        text = "0"
    return text


def _normalize_clordid(value: Any) -> Optional[str]:
    """clOrdId 仅允许字母数字且 <=32 字符；非法字符剔除，空则省略。"""
    if value is None:
        return None
    text = re.sub(r"[^0-9A-Za-z]", "", str(value))[:32]
    return text or None


def _emit(logger: Any, level: str, category: str, message: str, data: Optional[dict] = None) -> None:
    if logger is None:
        return
    payload = data or {}
    try:
        log_fn = getattr(logger, "log", None)
        if callable(log_fn):
            try:
                log_fn(category, message, payload, level=level)
            except TypeError:
                log_fn(category, message, payload)
            return
        fn = getattr(logger, str(level).lower(), None)
        if callable(fn):
            try:
                fn(category, message, payload)
            except TypeError:
                fn(message, payload)
    except Exception:
        pass


# ==================================================================== 适配器
class OkxExchange(ExchangeAdapter):
    """OKX 永续合约适配器（API v5，net 模式）。"""

    adapter_id = "okx"
    display_name = "OKX 永续合约"
    environment = "demo"
    is_simulated = False
    is_real_money = False
    supports_websocket = False

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        logger: Any = None,
        *,
        config_dir: Any = None,
        secret_store: Optional[SecretStore] = None,
        transport: Any = None,
        data_dir: Any = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        cfg: Dict[str, Any] = dict(config) if isinstance(config, dict) else {}
        env = str(cfg.get("environment") or "demo").strip().lower()
        if env not in ("demo", "live"):
            raise ExchangeError(
                f"OKX environment 仅支持 demo 或 live（当前 {env!r}）", code="INVALID_CONFIG", details={"environment": env}
            )
        super().__init__(cfg, symbols if isinstance(symbols, list) else list(symbols or []), logger)
        self.environment = env
        self.is_real_money = env == "live"
        self.is_simulated = False

        # ---- 端点：按账户注册地区选择 global/us/eea；显式 rest/ws 覆盖仍优先。
        resolved_endpoints = resolve_okx_endpoints(cfg, env)
        self.api_region = resolved_endpoints["region"]
        self.rest_base = resolved_endpoints["rest"]
        self.ws_public = resolved_endpoints["ws_public"]
        self.ws_private = resolved_endpoints["ws_private"]

        # ---- 凭证环境变量名
        cred_cfg = cfg.get("credential_env") if isinstance(cfg.get("credential_env"), dict) else {}
        section_names = cred_cfg.get(env) if isinstance(cred_cfg.get(env), dict) else cred_cfg
        names: Dict[str, str] = {}
        for field in _CRED_FIELDS:
            value = section_names.get(field) if isinstance(section_names, dict) else None
            names[field] = str(value or _DEFAULT_CRED_ENV[env][field])
        self._cred_names: Dict[str, str] = names
        self._cred_env_section = _CRED_SECTIONS[env]

        # ---- SecretStore / config_dir（registry 会注入 config_dir / data_dir）
        cd = config_dir or cfg.get("config_dir") or cfg.get("_config_dir") or cfg.get("secret_config_dir")
        dd = data_dir or cfg.get("data_dir") or cfg.get("_data_dir")
        if not cd and dd:
            p = Path(str(dd))
            cd = p if p.name.lower() == "config" else p / "config"
        if not cd:
            try:
                from ..paths import resolve_paths

                cd = resolve_paths(data_dir=(str(dd) if dd else None)).config_dir
            except Exception:
                cd = None
        self.config_dir = Path(str(cd)) if cd else None
        self.secrets: SecretStore = secret_store if secret_store is not None else SecretStore(self.config_dir)

        # ---- 运行参数
        self.td_mode = str(cfg.get("td_mode") or "cross").strip().lower()
        # auto（默认，推荐）：连接后按账户实际 posMode 自动设为 net/long_short；
        # 显式配置与实际不一致时也以账户为准（仅日志警告），避免用户被旧配置锁死。
        self.pos_mode = str(cfg.get("pos_mode") or "auto").strip().lower()
        if self.pos_mode == "long_short_mode":
            self.pos_mode = "long_short"
        self.account_pos_mode: str = ""
        self.timeout_sec = float(_to_num(cfg.get("timeout_sec"), 10.0) or 10.0)
        if self.timeout_sec <= 0:
            self.timeout_sec = 10.0
        network_cfg = cfg.get("network_transport") if isinstance(cfg.get("network_transport"), dict) else {}
        self._transport_optimizations = _to_bool(cfg.get("transport_optimizations"), True) and _to_bool(network_cfg.get("enabled"), True)
        if isinstance(cfg.get("network_transport"), bool):
            self._transport_optimizations = self._transport_optimizations and bool(cfg.get("network_transport"))
        route_mode = str(network_cfg.get("route_mode") or ("auto" if self._transport_optimizations else "legacy")).strip().lower()
        request_deadline = _to_num(network_cfg.get("request_deadline_sec"), _to_num(cfg.get("request_deadline_sec"), 1.8))
        self._request_deadline_sec = max(0.05, float(request_deadline if request_deadline is not None else 1.8))
        self._connect_parallel = _to_bool(network_cfg.get("connect_parallel"), _to_bool(cfg.get("connect_parallel"), self._transport_optimizations))
        self._time_sync_samples = max(1, min(9, int(_to_num(network_cfg.get("time_sync_samples"), 3 if self._transport_optimizations else 1) or 1)))
        self._time_sync_interval_sec = max(30.0, float(_to_num(network_cfg.get("time_sync_interval_sec"), 600.0) or 600.0))
        self._time_offset_threshold_ms = max(0, int(_to_num(network_cfg.get("time_offset_threshold_ms"), 30000) or 0))
        self._ws_dynamic_subscriptions = _to_bool(network_cfg.get("ws_dynamic_subscriptions"), self._transport_optimizations)
        rest_parts = urllib.parse.urlsplit(self.rest_base)
        transport_host = rest_parts.hostname or "openapi.okx.com"
        # 默认传输：自动代理（配置/环境/系统/本机常见 HTTP 代理→直连）+ HTTP/1.1 长连接复用。
        # 配置 proxies: okx.proxy = "auto"(默认) | "direct" | "http://127.0.0.1:7897"。
        self._transport: Any = transport if transport is not None else UrllibTransport(
            default_timeout=self.timeout_sec,
            proxy=cfg.get("proxy", "auto"),
            target_host=transport_host,
            request_deadline_sec=self._request_deadline_sec if self._transport_optimizations else None,
            route_race_timeout=float(_to_num(network_cfg.get("route_race_timeout_sec"), 0.45) or 0.45),
            proxy_probe_budget=float(_to_num(network_cfg.get("proxy_probe_budget_sec"), 0.45) or 0.45),
            proxy_refresh_sec=float(_to_num(network_cfg.get("proxy_refresh_sec"), 60.0) or 0.0),
            legacy_mode=not self._transport_optimizations,
            route_mode=route_mode,
            dns_cache_sec=float(_to_num(network_cfg.get("dns_cache_sec"), 300.0) or 0.0),
            force_ipv4=_to_bool(network_cfg.get("force_ipv4"), True),
            stale_get_retries=int(_to_num(network_cfg.get("stale_get_retries"), 1) or 0),
        )
        rate_cfg = cfg.get("rate_limit") if isinstance(cfg.get("rate_limit"), dict) else {}
        # 注入的轻量 transport 主要由离线测试/自定义网关使用；默认传输与真实
        # UrllibTransport 始终启用统一限速，避免测试桩被真实墙钟令牌桶拖慢。
        self._rate_limit_enabled = self._transport_optimizations and isinstance(self._transport, UrllibTransport) and _to_bool(network_cfg.get("rate_limit_enabled"), _to_bool(cfg.get("rate_limit_enabled"), True))
        public_rate = max(0, int(_to_num(rate_cfg.get("public_per_2s"), 18) or 0))
        private_rate = max(0, int(_to_num(rate_cfg.get("private_per_2s"), 8) or 0))
        self._rate_limiters = {
            "public": _TokenBucket(public_rate, 2.0),
            "private": _TokenBucket(private_rate, 2.0),
        }
        self._adapter_metrics = _NetworkMetrics()
        # OKX 官方：服务器拒绝与服务器时间相差超过 30 秒的请求；recv window 不得放大到 30s 以上。
        self.recv_window_ms = max(0, min(30000, int(_to_num(cfg.get("recv_window_ms"), 30000) or 30000)))
        self.instruments_ttl_sec = float(_to_num(cfg.get("instruments_ttl_sec"), 3600.0) or 3600.0)
        self.use_websocket = _to_bool(cfg.get("use_websocket"), False)
        self._verify_on_connect = _to_bool(cfg.get("verify_on_connect"), True)
        self._confirm_on_place = _to_bool(cfg.get("confirm_on_place"), True)
        self._ws_cache_ttl = float(_to_num(cfg.get("ws_cache_ttl_sec"), 3.0) or 3.0)
        # 全量历史分页的页间限速（秒）：OKX 文档公共行情 20 请求 / 2s（IP），默认 0.11s ≈ ≤18/2s。
        _hpi = _to_num(cfg.get("history_page_interval_sec"), 0.11)
        self._history_page_interval_sec = max(0.0, min(2.0, float(_hpi if _hpi is not None else 0.11)))
        self._clock: Optional[Callable[[], float]] = clock if callable(clock) else None

        # ---- 运行状态
        self._lock = threading.RLock()
        self._connected = False
        self._time_offset_ms = 0
        self._time_samples: deque = deque(maxlen=9)
        self._time_sync_lock = threading.Lock()
        self._time_sync_run_lock = threading.Lock()
        self._time_synced_at = 0.0
        self._time_sync_attempt_at = 0.0
        self._time_sync_status: Dict[str, Any] = {
            "ok": False, "samples": 0, "offset_ms": 0, "jitter_ms": None,
            "rtt_ms": None, "last_ok_ms": None, "last_error": None,
        }
        self._time_sync_local = threading.local()
        self._credentials: Optional[Dict[str, str]] = None
        self._instruments: Dict[str, Dict[str, Any]] = {}
        self._instruments_at: float = 0.0
        self._account_config: Optional[Dict[str, Any]] = None
        self._pos_mode_checked = False
        self._last_positions: List[Dict[str, Any]] = []
        self._order_meta: Dict[str, Dict[str, Any]] = {}
        self._order_symbol: Dict[str, str] = {}
        self._orders_seen: Dict[str, Dict[str, Any]] = {}
        self._ws_tickers: Dict[str, Dict[str, Any]] = {}
        self._ws: Optional[OkxPublicWebSocket] = None
        # 账户杠杆（GET /account/leverage-info）：symbol → {long, short, net, leverage, ...}；
        # 30s TTL、force 刷新；不同标的的 long/short 可不同（如 long 3x / short 4x）。
        self._leverages_cache: Dict[str, Dict[str, Any]] = {}
        self._leverages_at: float = 0.0
        self._leverages_at_ms: int = 0
        self._leverage_failed: set = set()
        self.last_leverage_errors: List[Dict[str, Any]] = []
        self._leverage_ttl_sec = float(_to_num(cfg.get("leverage_ttl_sec"), 30.0) or 30.0)
        # config/instruments.json（max_leverage）懒加载缓存：仅 symbol → max_leverage。
        self._leverage_catalog: Dict[str, float] = {}
        self._leverage_catalog_key: Optional[Tuple[Any, ...]] = None
        # 最近一次 REST 请求耗时（供 UI API 延迟指示；包含公共与私有请求）
        self.last_latency_ms: Optional[float] = None
        self.last_latency_at_ms: int = 0
        self.last_latency_ok: bool = False

    # ================================================================ 时钟 / 日志
    def _local_ms(self) -> int:
        """本地时钟毫秒（可注入 clock：返回秒或毫秒均可）。"""
        if self._clock is not None:
            try:
                value = float(self._clock())
                if math.isfinite(value):
                    if value < 1e11:
                        return int(value * 1000.0)
                    return int(value)
            except Exception:
                pass
        return int(now_ms())

    def server_time_ms(self) -> int:
        """本地时钟校正后的交易所时间（毫秒）；未对时则等于本地时间。"""
        return int(self._local_ms() + self._time_offset_ms)

    def _sign_time_ms(self) -> int:
        return int(self._local_ms() + self._time_offset_ms)

    def _log(self, level: str, message: str, data: Optional[dict] = None, category: str = "market") -> None:
        _emit(self.logger, level, category, message, data)

    # ================================================================ 凭证
    def _load_credentials(self) -> Dict[str, str]:
        """从 SecretStore 读取三件套；缺失 → ExchangeAuthError(code=CREDENTIALS_MISSING)。

        错误消息/详情只包含环境变量名，绝不包含任何值。
        """
        values: Dict[str, str] = {}
        missing: List[str] = []
        for field in _CRED_FIELDS:
            env_name = self._cred_names[field]
            value = self.secrets.get(env_name, None, section=self._cred_env_section)
            text = str(value).strip() if value is not None else ""
            if not text:
                missing.append(env_name)
            else:
                values[field] = text
        if missing:
            raise ExchangeAuthError(
                "缺少 OKX 凭证：请设置环境变量 " + "、".join(missing) + "（或写入 secrets.local.json 的 okx_demo/okx_live 段）",
                code="CREDENTIALS_MISSING",
                details={"missing": missing, "environment": self.environment},
            )
        return values

    def _ensure_auth(self) -> Dict[str, str]:
        with self._lock:
            if self._credentials is None:
                self._credentials = self._load_credentials()
            return self._credentials

    def credential_status(self) -> Dict[str, Any]:
        """安全状态：只返回环境变量名与是否存在，不返回值。"""
        env_names = [self._cred_names[f] for f in _CRED_FIELDS]
        items = self.secrets.status(env_names, section=self._cred_env_section)
        return {"environment": self.environment, "credentials": items, "present": all(i["present"] for i in items)}

    # ================================================================ 底层 HTTP
    def _build_request_path(self, path: str, params: Optional[Dict[str, Any]] = None) -> str:
        p = str(path or "")
        if not p.startswith("/"):
            p = "/" + p
        if params:
            pairs: List[Tuple[str, str]] = []
            for key, value in params.items():
                if value is None:
                    continue
                if isinstance(value, bool):
                    text = "true" if value else "false"
                else:
                    text = str(value)
                pairs.append((str(key), text))
            if pairs:
                query = urllib.parse.urlencode(pairs)
                p = p + ("&" if "?" in p else "?") + query
        return p

    def _transport_call(
        self,
        method: str,
        url: str,
        headers: Dict[str, str],
        body: Optional[str],
        timeout: Optional[float] = None,
    ) -> Tuple[int, str]:
        transport = self._transport
        request_timeout = float(timeout if timeout is not None else self.timeout_sec)
        try:
            if hasattr(transport, "request"):
                resp = transport.request(method, url, headers=headers, body=body, timeout=request_timeout)
            elif callable(transport):
                resp = transport(method, url, headers, body, request_timeout)
            else:
                raise ExchangeConnectionError("OKX transport 配置无效（需要 .request() 或可调用对象）")
        except ExchangeError:
            raise
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except Exception:
                raw = b""
            return int(getattr(exc, "code", 500) or 500), _to_text(raw)
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, http.client.HTTPException) as exc:
            raise ExchangeConnectionError(
                "OKX 网络请求失败或超时，请检查网络连接/代理设置",
                details={"operation": f"{method} {url.split('?')[0]}", "reason": type(exc).__name__},
            )
        except Exception as exc:
            raise ExchangeConnectionError(
                "OKX 请求失败",
                details={"operation": f"{method} {url.split('?')[0]}", "reason": type(exc).__name__},
            )
        return _normalize_response(resp)

    def _mapped_error(self, code: str, msg: str, http_status: Optional[int] = None) -> ExchangeError:
        """按契约把 OKX 业务码映射为统一异常（不包含任何本地凭证）。"""
        code_s = str(code if code is not None else "")
        msg_s = str(msg or "")[:400]
        details: Dict[str, Any] = {"okx_code": code_s, "okx_msg": msg_s}
        if http_status is not None:
            details["http_status"] = int(http_status)
        if code_s in OKX_AUTH_CODES or http_status in (401, 403):
            return ExchangeAuthError(
                f"OKX 认证失败（{code_s or 'HTTP ' + str(http_status)}）：{msg_s or '请检查 API Key/Secret/Passphrase 与接口权限'}",
                details=details,
                http_status=http_status,
            )
        if code_s in OKX_RATE_LIMIT_CODES or http_status == 429:
            return ExchangeRateLimitError(
                f"OKX 请求过于频繁（{code_s or 'HTTP 429'}）：{msg_s or '请降低请求频率后重试'}",
                details=details,
                http_status=http_status,
            )
        if code_s == OKX_INSURFFICIENT_MARGIN_CODE:
            return ExchangeError(
                f"OKX 保证金不足（{code_s}）：{msg_s or '请降低仓位或补充保证金'}",
                code="INSUFFICIENT_MARGIN",
                details=details,
                http_status=http_status,
            )
        return ExchangeError(
            f"OKX 接口错误（{code_s or 'unknown'}）：{msg_s or '未知错误'}",
            code="OKX_ERROR",
            details=details,
            http_status=http_status,
        )

    def _decode_response(self, method: str, path: str, status: Any, text: Any) -> Dict[str, Any]:
        try:
            http_status = int(status) if status is not None else 200
        except (TypeError, ValueError):
            http_status = 200
        text_s = _to_text(text)
        payload: Any = None
        if text_s:
            try:
                payload = json.loads(text_s)
            except Exception:
                payload = None
        # HTTP 429 优先（即使 body 不可解析）
        if http_status == 429:
            code = ""
            msg = ""
            if isinstance(payload, dict):
                code = str(payload.get("code") or "")
                msg = str(payload.get("msg") or "")
            raise self._mapped_error(code if code and code != "0" else "50011", msg or "Too Many Requests", http_status)
        if not isinstance(payload, dict):
            if http_status in (401, 403):
                raise self._mapped_error("", f"HTTP {http_status}", http_status)
            if http_status >= 500:
                raise ExchangeConnectionError(
                    f"OKX 服务暂时不可用（HTTP {http_status}）",
                    details={"http_status": http_status, "operation": f"{method} {path}"},
                )
            raise ExchangeError(
                f"OKX 返回了无法解析的响应（HTTP {http_status}）",
                code="OKX_ERROR",
                details={"http_status": http_status, "okx_code": "", "okx_msg": ""},
                http_status=http_status,
            )
        code = str(payload.get("code")) if payload.get("code") is not None else "0"
        msg = str(payload.get("msg") or "")
        if code != "0":
            raise self._mapped_error(code, msg, http_status)
        if http_status >= 400:
            if http_status in (401, 403):
                raise ExchangeAuthError(
                    f"OKX 认证失败（HTTP {http_status}）：{msg or '请检查凭证与权限'}",
                    details={"http_status": http_status, "okx_code": "", "okx_msg": msg},
                    http_status=http_status,
                )
            if http_status >= 500:
                raise ExchangeConnectionError(
                    f"OKX 服务暂时不可用（HTTP {http_status}）",
                    details={"http_status": http_status, "okx_code": code, "okx_msg": msg},
                )
            raise ExchangeError(
                f"OKX 请求失败（HTTP {http_status}）",
                code="OKX_ERROR",
                details={"http_status": http_status, "okx_code": code, "okx_msg": msg},
                http_status=http_status,
            )
        return payload

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        body: Any = None,
        *,
        auth: bool = False,
    ) -> Dict[str, Any]:
        """发一次 OKX 请求（永不自动重试）。"""
        method_u = str(method).upper()
        t0 = time.perf_counter()
        if str(path) != "/api/v5/public/time":
            self._maybe_sync_time()
        request_path = self._build_request_path(path, params)
        url = self.rest_base + request_path
        body_text: Optional[str] = None
        if body is not None:
            if isinstance(body, str):
                body_text = body
            else:
                body_text = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
        headers: Dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "TradingFlow/1.0",
        }
        if auth:
            creds = self._ensure_auth()
            ts = build_iso_timestamp(self._sign_time_ms())
            signature = build_sign(ts, method_u, request_path, body_text or "", creds["api_secret"])
            headers["OK-ACCESS-KEY"] = creds["api_key"]
            headers["OK-ACCESS-SIGN"] = signature
            headers["OK-ACCESS-TIMESTAMP"] = ts
            headers["OK-ACCESS-PASSPHRASE"] = creds["passphrase"]
            if self.recv_window_ms:
                headers["OK-ACCESS-RECV-WINDOW"] = str(int(self.recv_window_ms))
        if self.environment == "demo":
            # 模拟盘标识；live 环境绝不带此头。
            headers["x-simulated-trading"] = "1"
        ok = False
        status: Optional[int] = None
        endpoint_class = ("private" if auth else "public") + ("-write" if method_u not in ("GET", "HEAD", "OPTIONS") else "-read")
        try:
            limiter = self._rate_limiters["private" if auth else "public"]
            if self._rate_limit_enabled:
                limiter.acquire(timeout=max(0.0, self._request_deadline_sec - (time.perf_counter() - t0)))
            transport_timeout = self.timeout_sec
            if self._transport_optimizations and isinstance(self._transport, UrllibTransport):
                remaining = self._request_deadline_sec - (time.perf_counter() - t0)
                transport_timeout = max(0.01, min(self.timeout_sec, remaining))
            status, text = self._transport_call(method_u, url, headers, body_text, timeout=transport_timeout)
            payload = self._decode_response(method_u, str(path), status, text)
            ok = True
            return payload
        except TimeoutError as exc:
            raise ExchangeConnectionError(
                "OKX 请求在总 deadline 内未完成（可能等待限速或网络响应）",
                details={"operation": f"{method_u} {str(path).split('?')[0]}", "reason": type(exc).__name__},
            )
        finally:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
            with self._lock:
                self.last_latency_ms = elapsed
                self.last_latency_at_ms = int(now_ms())
                self.last_latency_ok = bool(ok)
            route = self._network_proxy_info()
            self._adapter_metrics.record(
                endpoint_class=endpoint_class,
                total_ms=elapsed,
                route=route.get("display") or "",
                source=route.get("source") or "",
                http_code=status,
                ok=ok,
                error_type="" if ok else "request_error",
            )

    def network_metrics(self) -> Dict[str, Any]:
        """返回传输层细分指标 + 适配器汇总；所有字段均脱敏。"""
        getter = getattr(self._transport, "network_metrics", None)
        transport_metrics = getter() if callable(getter) else {}
        route = self._network_proxy_info()
        adapter_summary = self._adapter_metrics.snapshot()
        return {
            "route": route.get("display") or "",
            "source": route.get("source") or "",
            "direct": route.get("direct"),
            "sample_count": adapter_summary.get("sample_count", 0),
            "p50_ms": adapter_summary.get("p50_ms"),
            "p95_ms": adapter_summary.get("p95_ms"),
            "last": adapter_summary.get("last"),
            "transport": transport_metrics,
            "adapter": adapter_summary,
            "rate_limit": {
                "enabled": self._rate_limit_enabled,
                "public": self._rate_limiters["public"].snapshot(),
                "private": self._rate_limiters["private"].snapshot(),
            },
        }

    # ================================================================ 生命周期
    def connect(self) -> None:
        """校验凭证；默认联网校验时间/合约规格/账户持仓模式；成功后置 connected。

        缺凭证在联网前抛 ``ExchangeAuthError(code="CREDENTIALS_MISSING")``。若当前网络
        不可达，``verify_on_connect`` 默认 True 会抛 ``ExchangeConnectionError``（调用方
        应捕获并向用户展示）；配置 ``verify_on_connect: false`` 可只校验凭证不联网。
        """
        with self._lock:
            self._credentials = self._load_credentials()
            if self._connected:
                return
        if self._verify_on_connect:
            warm = getattr(self._transport, "warmup", None)

            def _warmup() -> None:
                if not callable(warm):
                    return
                try:
                    warm(count=5, timeout=self._request_deadline_sec)
                except TypeError:
                    try:
                        warm(count=5)
                    except Exception:
                        pass
                except Exception:
                    pass

            if self._connect_parallel:
                # 四个独立冷启动任务并行；任一关键校验失败仍让 connect 失败。
                with ThreadPoolExecutor(max_workers=4, thread_name_prefix="tradingflow-okx-connect") as pool:
                    futures = [
                        pool.submit(self._sync_time),
                        pool.submit(self._ensure_instruments, True),
                        pool.submit(self._ensure_account_mode, True),
                        pool.submit(_warmup),
                    ]
                    first_error: Optional[BaseException] = None
                    for future in as_completed(futures):
                        try:
                            future.result()
                        except BaseException as exc:
                            if first_error is None:
                                first_error = exc
                    if first_error is not None:
                        raise first_error
            else:
                self._sync_time()
                self._ensure_instruments(force=True)
                self._ensure_account_mode(force=True)
                _warmup()
        with self._lock:
            self._connected = True
        if self.use_websocket:
            self._start_ws()
        self._log(
            "info",
            "OKX 适配器已连接",
            {
                "environment": self.environment,
                "endpoint": self.rest_base,
                "api_region": self.api_region,
                "td_mode": self.td_mode,
                "proxy": self._network_proxy_info().get("display"),
                "proxy_source": self._network_proxy_info().get("source"),
            },
            category="system",
        )

    def disconnect(self) -> None:
        """停止公共 WS、标记断开（幂等）。不撤销任何订单、不发送请求。"""
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                ws.stop()
            except Exception:
                pass
        with self._lock:
            was = self._connected
            self._connected = False
            self.supports_websocket = False
        close_transport = getattr(self._transport, "close", None)
        if callable(close_transport):
            try:
                close_transport()
            except Exception:
                pass
        if was:
            self._log("info", "OKX 适配器已断开", {"environment": self.environment}, category="system")

    # ================================================================ 公共市场数据
    def _record_time_sample(self, server_ms: float, sent_ms: int, received_ms: int) -> None:
        """用请求/响应中点估算本机偏移，并以多样本中位数抑制网络抖动。"""
        midpoint_ms = (int(sent_ms) + int(received_ms)) / 2.0
        offset = float(server_ms) - midpoint_ms
        with self._time_sync_lock:
            self._time_samples.append(float(offset))
            self._time_offset_ms = int(round(statistics.median(self._time_samples)))

    def align_api_clock(self, samples: Optional[int] = None, *, force: bool = True) -> Dict[str, Any]:
        """显式时钟补偿对齐：多样本请求/响应中点 + 中位数偏移，返回对齐质量。

        只有至少一个有效 ``public/time`` 样本才更新 ``_time_synced_at``；失败不会把
        “从未对齐”误标为已对齐。OKX 官方要求 OK-ACCESS-TIMESTAMP 为 UTC 毫秒精度，
        服务器容忍窗口 30 秒，本方法用于把本地签名时钟稳定压入该窗口。
        """
        try:
            n = max(1, min(9, int(samples if samples is not None else self._time_sync_samples)))
        except (TypeError, ValueError):
            n = self._time_sync_samples
        now_mono = time.monotonic()
        with self._time_sync_lock:
            if not force and self._time_synced_at > 0:
                age = now_mono - self._time_synced_at
                if age < self._time_sync_interval_sec and abs(int(self._time_offset_ms)) < self._time_offset_threshold_ms:
                    return dict(self._time_sync_status)
        if not self._time_sync_run_lock.acquire(blocking=False):
            return {**dict(self._time_sync_status), "ok": False, "last_error": "busy"}
        offsets: List[float] = []
        rtts: List[float] = []
        errors: List[str] = []
        try:
            with self._time_sync_lock:
                self._time_sync_attempt_at = time.monotonic()
            for _idx in range(n):
                sent_ms = self._local_ms()
                try:
                    payload = self._request("GET", "/api/v5/public/time")
                    received_ms = self._local_ms()
                    data = payload.get("data")
                    server_ms = _to_num(data[0].get("ts"), None) if isinstance(data, list) and data and isinstance(data[0], dict) else None
                    if server_ms is None or server_ms <= 0:
                        raise ValueError("invalid public/time payload")
                    rtt = max(0.0, float(received_ms - sent_ms))
                    offset = float(server_ms) - (float(sent_ms) + float(received_ms)) / 2.0
                    if not math.isfinite(offset):
                        raise ValueError("non-finite clock offset")
                    offsets.append(float(offset))
                    rtts.append(rtt)
                    self._record_time_sample(server_ms, sent_ms, received_ms)
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    # 网络/超时类失败继续重试只会放大冷启动延迟；成功样本才做多样本对齐。
                    if isinstance(exc, (ExchangeConnectionError, socket.timeout, TimeoutError, urllib.error.URLError, OSError)):
                        break
            if not offsets:
                status = {
                    "ok": False, "samples": 0, "offset_ms": int(self._time_offset_ms),
                    "jitter_ms": None, "rtt_ms": None, "last_ok_ms": None,
                    "last_error": errors[-1] if errors else "no_samples",
                }
                with self._time_sync_lock:
                    self._time_sync_status = status
                return dict(status)
            offset_median = float(statistics.median(offsets))
            jitter = float(statistics.median([abs(x - offset_median) for x in offsets]))
            rtt_median = float(statistics.median(rtts))
            with self._time_sync_lock:
                self._time_samples.clear()
                self._time_samples.extend(offsets)
                self._time_offset_ms = int(round(offset_median))
                self._time_synced_at = time.monotonic()
                self._time_sync_status = {
                    "ok": True, "samples": len(offsets), "offset_ms": self._time_offset_ms,
                    "jitter_ms": round(jitter, 3), "rtt_ms": round(rtt_median, 3),
                    "last_ok_ms": int(now_ms()), "last_error": None,
                }
                return dict(self._time_sync_status)
        finally:
            self._time_sync_run_lock.release()

    def _maybe_sync_time(self) -> None:
        """每 5–15 分钟刷新；偏移超阈值时至少间隔 30s 刷新，失败不阻断当前私有请求。"""
        if not self._transport_optimizations:
            return
        now = time.monotonic()
        with self._time_sync_lock:
            if self._time_synced_at <= 0:
                return
            age = now - self._time_synced_at if self._time_synced_at > 0 else float("inf")
            offset = abs(int(self._time_offset_ms))
        interval = self._time_sync_interval_sec
        threshold_due = bool(self._time_offset_threshold_ms and offset >= self._time_offset_threshold_ms and age >= 30.0)
        if age < interval and not threshold_due:
            return
        try:
            status = self.align_api_clock(force=True)
            if not status.get("ok"):
                raise ExchangeConnectionError("OKX 时间刷新失败：%s" % status.get("last_error"))
        except Exception as exc:
            self._log("warning", "OKX 时间刷新失败，继续使用现有偏移", {"error": type(exc).__name__}, category="system")

    def _sync_time(self) -> None:
        """connect 使用：失败即抛出，避免带未对齐时钟继续启动。"""
        status = self.align_api_clock(force=True)
        if not status.get("ok"):
            raise ExchangeConnectionError(
                "OKX 时间同步失败，请检查网络/代理连接",
                details={"time_sync": status},
            )

    def _ensure_instruments(self, force: bool = False) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            cached = self._instruments
            # _instruments_at=0.0 表示“从未加载/强制过期”；必须显式排除，否则系统刚启动
            # （monotonic < TTL）时会把 0.0 当成刚刚加载过，导致过期刷新失效（也造成测试随开机时长抖动）。
            fresh = bool(cached) and self._instruments_at > 0.0 and (time.monotonic() - self._instruments_at) < max(1.0, self.instruments_ttl_sec)
            if not force and fresh:
                return cached
        payload = self._request("GET", "/api/v5/public/instruments", params={"instType": "SWAP"})
        data = payload.get("data")
        if not isinstance(data, list):
            raise ExchangeError(
                "OKX 合约规格响应格式异常", code="OKX_ERROR", details={"okx_code": "", "okx_msg": "invalid instruments payload"}
            )
        out: Dict[str, Dict[str, Any]] = {}
        for row in data:
            if not isinstance(row, dict):
                continue
            inst = str(row.get("instId") or "")
            if not inst:
                continue
            ct_val = _to_num(row.get("ctVal"), 1.0)
            lot_sz = _to_num(row.get("lotSz"), 1.0)
            min_sz = _to_num(row.get("minSz"), 1.0)
            tick_sz = _to_num(row.get("tickSz"), 0.01)
            out[inst] = {
                "instId": inst,
                "ctVal": ct_val if (ct_val is not None and ct_val > 0) else 1.0,
                "ctValCcy": str(row.get("ctValCcy") or ""),
                "tickSz": tick_sz if (tick_sz is not None and tick_sz > 0) else 0.01,
                "lotSz": lot_sz if (lot_sz is not None and lot_sz > 0) else 1.0,
                "minSz": min_sz if (min_sz is not None and min_sz > 0) else 1.0,
                "state": str(row.get("state") or ""),
                "settleCcy": str(row.get("settleCcy") or ""),
                "ctType": str(row.get("ctType") or ""),
            }
        if not out:
            raise ExchangeError("OKX 合约规格列表为空", code="OKX_ERROR", details={"okx_code": "", "okx_msg": "empty instruments"})
        with self._lock:
            self._instruments = out
            self._instruments_at = time.monotonic()
        return out

    def get_instruments(self, symbol: Optional[str] = None) -> Any:
        """返回缓存的合约规格（可选扩展；不对外暴露原始大响应）。"""
        specs = self._ensure_instruments()
        if symbol:
            spec = specs.get(symbol)
            if spec is None:
                raise ExchangeError(f"OKX 未找到合约规格: {symbol}", code="INSTRUMENT_NOT_FOUND", details={"symbol": symbol})
            return dict(spec)
        return [dict(v) for v in specs.values()]

    def _symbol_meta(self, symbol: str) -> Dict[str, Any]:
        for row in self.symbols:
            if isinstance(row, dict) and row.get("symbol") == symbol:
                return row
        return {}

    def register_symbols(self, rows: Any) -> Dict[str, Any]:
        """按需把新标的加入本适配器的 symbols/meta（线程安全；不联网、不重置状态）。

        用于全量目录中用户激活的 SPOT / SWAP / FUTURES。新增后 ``get_tickers`` 会按 instType
        分组请求公共行情；``get_klines/get_orderbook/get_recent_trades`` 只需 instId（任意品种）。
        """
        if isinstance(rows, dict):
            rows = [rows]
        added: List[str] = []
        updated: List[str] = []
        with self._lock:
            existing = {str(r.get("symbol")) for r in self.symbols if isinstance(r, dict) and r.get("symbol")}
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                sym = str(row.get("symbol") or "").strip()
                if not sym:
                    continue
                if sym in existing:
                    for idx, old in enumerate(self.symbols):
                        if isinstance(old, dict) and old.get("symbol") == sym:
                            merged = dict(old)
                            merged.update(row)
                            self.symbols[idx] = merged
                            break
                    updated.append(sym)
                else:
                    self.symbols.append(dict(row))
                    existing.add(sym)
                    added.append(sym)
        if added or updated:
            self._log(
                "info",
                "OKX 已注册新标的：%s" % ("、".join(added) if added else "、".join(updated)),
                {"added": added, "updated": updated, "total": len(self.symbols)},
                category="system",
            )
            if added and self._ws_dynamic_subscriptions and self._ws is not None:
                try:
                    self._ws.set_subscriptions([str(row.get("symbol")) for row in self.symbols if isinstance(row, dict) and row.get("symbol")])
                except Exception:
                    pass
        return {"added": added, "updated": updated, "count": len(self.symbols)}

    def _inst_type(self, symbol: str) -> str:
        """推断标的 instType：SWAP（-SWAP）/ SPOT（无后缀）/ FUTURES（如 *-USD_UM_XPERP-310905）。"""
        meta = self._symbol_meta(symbol) or {}
        raw = str(meta.get("inst_type") or meta.get("instType") or "").strip().upper()
        if raw in ("SPOT", "SWAP", "FUTURES"):
            return raw
        sym = str(symbol or "").upper()
        if sym.endswith("-SWAP"):
            return "SWAP"
        if "_XPERP-" in sym or "-USD-" in sym or re.search(r"-\d{6}$", sym):
            return "FUTURES"
        return "SPOT"

    def _ctval(self, symbol: str) -> float:
        """SWAP 使用 ctVal（缓存规格 → 元数据 contract_size → 1.0）；非 SWAP 一律回退 1.0。

        注：SPOT/FUTURES 的行情数量（K 线成交量、盘口、逐笔）按 base 币/原始单位处理，
        不乘永续合约面值；下单仅允许 USDT 线性永续，非 SWAP 在 place_order 前即被拒绝。
        """
        if self._inst_type(symbol) != "SWAP":
            return 1.0
        spec = self._instruments.get(symbol)
        if spec:
            ct = _to_num(spec.get("ctVal"), None)
            if ct is not None and ct > 0:
                return ct
        meta = self._symbol_meta(symbol)
        cs = _to_num(meta.get("contract_size"), None)
        if cs is not None and cs > 0:
            return cs
        return 1.0

    def _contract_size(self, symbol: str) -> float:
        """UI 手数换算基准（symbols.json 的 contract_size；缺失时用 ctVal）。"""
        meta = self._symbol_meta(symbol)
        cs = _to_num(meta.get("contract_size"), None)
        if cs is not None and cs > 0:
            return cs
        return self._ctval(symbol)

    # ------------------------------------------------------------ ticker
    def _map_ticker(self, raw: Dict[str, Any], fallback_symbol: Optional[str] = None) -> Dict[str, Any]:
        symbol = str(raw.get("instId") or fallback_symbol or "")
        last = _to_num(raw.get("last"), None)
        if last is None:
            last = _to_num(raw.get("lastPx"), None)
        if last is None:
            last = 0.0
        bid = _to_num(raw.get("bidPx"), None)
        ask = _to_num(raw.get("askPx"), None)
        if bid is None:
            bid = last
        if ask is None:
            ask = last
        open24 = _to_num(raw.get("open24h"), None)
        open24 = open24 if open24 is not None else 0.0
        high = _to_num(raw.get("high24h"), None)
        low = _to_num(raw.get("low24h"), None)
        if high is None:
            high = last
        if low is None:
            low = last
        # 24h 成交量统一尽量为 base 币：SWAP/FUTURES 优先 volCcy24h；SPOT 的 vol24h 才是 base 币
        # （SPOT 的 volCcy24h 是计价币成交量）。缺失时互相回退。
        if self._inst_type(symbol) == "SPOT":
            vol = _to_num(raw.get("vol24h"), None)
            if vol is None:
                vol = _to_num(raw.get("volCcy24h"), 0.0)
        else:
            vol = _to_num(raw.get("volCcy24h"), None)
            if vol is None:
                vol = _to_num(raw.get("vol24h"), 0.0)
        if vol is None:
            vol = 0.0
        ts = _to_num(raw.get("ts"), None)
        ts_i = int(ts) if ts is not None else 0
        if ts_i <= 0:
            ts_i = int(self.server_time_ms())
        change = ((last - open24) / open24 * 100.0) if open24 > 0 else 0.0
        return {
            "symbol": symbol,
            "price": float(last),
            "bid": float(bid),
            "ask": float(ask),
            "change_pct_24h": round(change, 4),
            "high_24h": float(high),
            "low_24h": float(low),
            "volume_24h": float(vol),
            "ts": ts_i,
            "simulated": False,
        }

    def _ws_fresh_ticker(self, symbol: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            item = self._ws_tickers.get(symbol)
            if not item:
                return None
            if (time.monotonic() - float(item.get("at") or 0.0)) > self._ws_cache_ttl:
                return None
            return dict(item["ticker"])

    def _on_ws_ticker(self, row: Dict[str, Any]) -> None:
        try:
            ticker = self._map_ticker(row)
        except Exception:
            return
        sym = ticker.get("symbol")
        if not sym:
            return
        with self._lock:
            self._ws_tickers[str(sym)] = {"ticker": ticker, "at": time.monotonic()}

    def _start_ws(self) -> None:
        if not self.ws_public:
            self._log("warning", "OKX 未配置 ws_public，公共 WS 禁用（使用 REST）")
            return
        inst_ids: List[str] = []
        for row in self.symbols:
            if isinstance(row, dict) and row.get("symbol"):
                inst_ids.append(str(row["symbol"]))
        if not inst_ids:
            with self._lock:
                inst_ids = [s for s in self._instruments.keys() if s.endswith("-USDT-SWAP")]
        try:
            ws = OkxPublicWebSocket(
                self.ws_public,
                inst_ids,
                on_ticker=self._on_ws_ticker,
                logger=self.logger,
                connect_timeout=min(self._request_deadline_sec, 10.0),
                transport=self._transport,
                dynamic_subscriptions=self._ws_dynamic_subscriptions,
            )
            started = ws.start()
        except Exception:
            ws = None
            started = False
        if started and ws is not None:
            with self._lock:
                self._ws = ws
                self.supports_websocket = True
        else:
            self.supports_websocket = False
            self._log("info", "OKX 公共 WS 不可用，已静默降级为 REST 行情")

    def get_ticker(self, symbol: str) -> Dict[str, Any]:
        fresh = self._ws_fresh_ticker(symbol)
        if fresh is not None:
            return fresh
        payload = self._request("GET", "/api/v5/market/ticker", params={"instId": symbol})
        data = payload.get("data")
        rows = data if isinstance(data, list) else []
        if not rows or not isinstance(rows[0], dict):
            raise ExchangeError(
                f"OKX 未返回 {symbol} 的行情数据", code="OKX_ERROR", details={"okx_code": "", "okx_msg": "empty ticker"}
            )
        return self._map_ticker(rows[0], fallback_symbol=symbol)

    def _wanted_symbols(self, symbols: Optional[Iterable[Any]]) -> List[str]:
        wanted: List[str] = []
        if isinstance(symbols, (str, dict)):
            symbols = [symbols]
        if symbols:
            for item in symbols:
                if isinstance(item, dict):
                    item = item.get("symbol")
                if item is None:
                    continue
                sym = str(item)
                if sym not in wanted:
                    wanted.append(sym)
        else:
            with self._lock:
                rows_snapshot = list(self.symbols)
            for row in rows_snapshot:
                if isinstance(row, dict) and row.get("symbol"):
                    wanted.append(str(row["symbol"]))
        return wanted

    def get_tickers(self, symbols: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
        """批量取行情：按 wanted 的 instType 分组（SWAP / SPOT / FUTURES 各一次请求）。

        * 旧行为兼容：全部为 SWAP（或未指定 symbols 且已注册均为 SWAP）时与旧版一致，
          只发一次 ``GET /market/tickers?instType=SWAP``，返回 wanted 子集。
        * 混合品种（例如同时激活 BTC-USDT-SWAP、BTC-USDT、AAPL-USD_UM_XPERP-310711）时，
          每种 instType 各请求一次并合并；WS 新鲜缓存优先。
        """
        wanted = self._wanted_symbols(symbols)
        fresh: Dict[str, Dict[str, Any]] = {}
        for sym in wanted:
            cached = self._ws_fresh_ticker(sym)
            if cached is not None:
                fresh[sym] = cached
        if wanted and len(fresh) == len(wanted):
            return fresh
        groups: Dict[str, List[str]] = {}
        for sym in wanted:
            if sym in fresh:
                continue
            groups.setdefault(self._inst_type(sym), []).append(sym)
        mapped: Dict[str, Dict[str, Any]] = {}
        # 固定顺序：SWAP → SPOT → FUTURES（仅请求实际需要的类型）
        for inst_type in ("SWAP", "SPOT", "FUTURES"):
            syms = groups.get(inst_type)
            if not syms:
                continue
            payload = self._request("GET", "/api/v5/market/tickers", params={"instType": inst_type})
            data = payload.get("data")
            rows = data if isinstance(data, list) else []
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                ticker = self._map_ticker(raw)
                if ticker["symbol"]:
                    mapped[ticker["symbol"]] = ticker
        if not wanted:
            # 未注册任何标的且未指定 wanted：保持旧版“SWAP 批量返回全部映射”的行为
            payload = self._request("GET", "/api/v5/market/tickers", params={"instType": "SWAP"})
            data = payload.get("data")
            rows = data if isinstance(data, list) else []
            out_all: Dict[str, Dict[str, Any]] = {}
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                ticker = self._map_ticker(raw)
                if ticker["symbol"]:
                    out_all[ticker["symbol"]] = ticker
            return out_all
        out: Dict[str, Dict[str, Any]] = {}
        for sym in wanted:
            if sym in fresh:
                out[sym] = fresh[sym]
            elif sym in mapped:
                out[sym] = mapped[sym]
        if not out:
            raise ExchangeError(
                "OKX 批量行情未包含所请求的合约",
                code="OKX_ERROR",
                details={"okx_code": "", "okx_msg": "requested symbols not in tickers response", "symbols": wanted},
            )
        return out

    # ------------------------------------------------------------ klines
    def _dedupe_rows(self, rows: Iterable[Any]) -> List[Any]:
        by_time: Dict[int, Any] = {}
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            ts = _to_num(row[0], None)
            if ts is None:
                continue
            by_time[int(ts)] = row
        return [by_time[t] for t in sorted(by_time.keys())]

    def _map_klines(self, rows: Iterable[Any], symbol: str, limit: int) -> List[Dict[str, Any]]:
        """OKX candles 行 → 统一 Kline（升序；volume 取 base 币，优先 volCcy）。"""
        dedup: Dict[int, Dict[str, Any]] = {}
        ctval = self._ctval(symbol)
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            ts = _to_num(row[0], None)
            o = _to_num(row[1], None)
            h = _to_num(row[2], None)
            lo = _to_num(row[3], None)
            c = _to_num(row[4], None)
            if ts is None or o is None or h is None or lo is None or c is None:
                continue
            if ts <= 0:
                continue
            volume: Optional[float] = None
            if self._inst_type(symbol) == "SPOT":
                # SPOT：row[5] vol 为 base 币成交量；row[6] volCcy 是计价币（USDT）成交量，不能当 base。
                if len(row) > 5:
                    volume = _to_num(row[5], None)
                if volume is None and len(row) > 6:
                    volume = _to_num(row[6], None)
            else:
                # SWAP/FUTURES：优先 volCcy（base 币）；缺失时 vol(张/合约) × ctVal / 1.0
                if len(row) > 6:
                    volume = _to_num(row[6], None)
                if volume is None:
                    contracts = _to_num(row[5], 0.0)
                    volume = (contracts or 0.0) * ctval
            if volume is None:
                volume = 0.0
            dedup[int(ts)] = {
                "time": int(ts),
                "open": float(o),
                "high": float(h),
                "low": float(lo),
                "close": float(c),
                "volume": float(volume),
            }
        ordered = [dedup[t] for t in sorted(dedup.keys())]
        return ordered[-int(limit):] if limit and limit > 0 else ordered

    def get_klines(self, symbol: str, timeframe: str, limit: int = 300) -> List[Dict[str, Any]]:
        """最近 K 线（升序）。≤300 用 ``/market/candles``；>300 先取最新 300 再用
        ``/market/history-candles`` 以 ``after`` 向更早分页（每页 ≤100，最多 12 页）。"""
        tf = str(timeframe)
        if not is_valid_timeframe(tf):
            raise ExchangeError(f"不支持的周期: {tf}", code="INVALID_TIMEFRAME", details={"timeframe": tf})
        bar = OKX_BAR_MAP[tf]
        try:
            lim = int(limit)
        except (TypeError, ValueError):
            raise ExchangeError("limit 必须为整数", code="INVALID_LIMIT", details={"limit": limit})
        if lim <= 0:
            return []
        lim = min(lim, 1000)
        if lim <= 300:
            payload = self._request(
                "GET", "/api/v5/market/candles", params={"instId": symbol, "bar": bar, "limit": lim}
            )
            data = payload.get("data")
            rows = self._dedupe_rows(data if isinstance(data, list) else [])
            return self._map_klines(rows, symbol, lim)

        # > 300：最新 300 根（含未收盘末根）+ 更早历史分页
        payload = self._request("GET", "/api/v5/market/candles", params={"instId": symbol, "bar": bar, "limit": 300})
        data = payload.get("data")
        rows = self._dedupe_rows(data if isinstance(data, list) else [])
        pages = 0
        while len(rows) < lim and pages < 12:
            pages += 1
            if not rows:
                break
            oldest = _to_num(rows[0][0], None)
            if oldest is None or oldest <= 0:
                break
            need = min(100, max(lim - len(rows), 1))
            older_payload = self._request(
                "GET",
                "/api/v5/market/history-candles",
                params={"instId": symbol, "bar": bar, "limit": need, "after": int(oldest)},
            )
            older_data = older_payload.get("data")
            older_rows = [r for r in (older_data if isinstance(older_data, list) else []) if isinstance(r, (list, tuple))]
            before = len(rows)
            rows = self._dedupe_rows(list(rows) + older_rows)
            if len(rows) <= before:
                break
        return self._map_klines(rows, symbol, lim)

    # ------------------------------------------------------------ orderbook / trades
    # ------------------------------------------------------------ 全部历史 K 线（全量分页）
    @staticmethod
    def _history_cancel_requested(cancel: Any) -> bool:
        """cancel 可为 threading.Event（is_set）或可调用对象；异常视为未取消。"""
        if cancel is None:
            return False
        try:
            if callable(cancel):
                return bool(cancel())
            checker = getattr(cancel, "is_set", None)
            if callable(checker):
                return bool(checker())
            return bool(cancel)
        except Exception:
            return False

    def get_history_klines(
        self,
        symbol: str,
        timeframe: str,
        limit: Any = None,
        *,
        max_bars: int = ALL_HISTORY_MAX_BARS,
        progress: Optional[Callable[[int, Optional[int]], None]] = None,
        cancel: Any = None,
    ) -> List[Dict[str, Any]]:
        """读取大量 / 全部历史 K 线（升序、去重；**含最新未收盘最后一根**，调用方自行过滤）。

        * ``limit<=1000``：直接沿用 :meth:`get_klines` 的原行为（≤300 用 ``/market/candles``；
          >300 取最新 300 + ``history-candles`` 分页），不改变 live 旧行为/上限。
        * 中大数据（有效 target 1000..7999，或 4h/1d 任意大小）：先取最新 300，再用
          ``GET /api/v5/market/history-candles`` 以 ``after=最老ts`` **串行**向更早分页
          （每页最多 100），直到空页 / 达到 ``limit`` 或 ``max_bars`` / ``cancel`` 置位。
        * **全量/大数据加速（v4.3.1；v4.4 阈值 8000；v5.0 周期上限 12h）**：有效 target **>= 8000 根且周期 <= 12h** 时走时间窗并行
          （``after=窗尾, before=窗头`` 分 8–16 窗、8 线程、每窗独立翻页、全局节流）；4h/1d
          保持串行（历史跨度远小于 max_bars）。并行返回与串行一致：升序去重、含最新未收盘。
        * ``max_bars`` 默认/上限 **300000**（安全上限）；显式 limit 超过 max_bars 时按 max_bars。
        * **限速**：每页请求间默认 sleep ``0.11s``（``history_page_interval_sec`` 可配；约 ≤18 请求/2s，
          低于 OKX 公共行情 20 请求/2s 的 IP 限额）。并行时所有请求共享同一把锁+同一间隔（全局限速）。
          测试可替换 ``self._history_sleep``（callable(sec)）或 monkeypatch ``time.sleep``。
        * ``progress(n_loaded, target_or_none)``：开始时 (0, target)、随后逐页/线程安全汇总、最终各回调；
          全量时第二参数为 None，显式 limit 时为有效 target。回调异常不影响读取。
        * ``cancel``：``threading.Event`` 或 callable；置位后返回已加载的部分（升序）。

        错误沿用适配器映射（``INVALID_TIMEFRAME`` / ``INVALID_LIMIT`` / 网络 / 限频等）。
        """
        tf = str(timeframe)
        if not is_valid_timeframe(tf):
            raise ExchangeError(f"不支持的周期: {tf}", code="INVALID_TIMEFRAME", details={"timeframe": tf})
        # ---- 解析 limit / max_bars
        all_mode = False
        requested = 0
        raw = limit
        if raw is None:
            all_mode = True
        elif isinstance(raw, bool):
            raise ExchangeError("limit 必须为正整数、None、'all' 或 '*'", code="INVALID_LIMIT", details={"limit": raw})
        elif isinstance(raw, str):
            text = raw.strip().lower()
            if text in ("", "all", "*"):
                all_mode = True
            else:
                try:
                    num = float(text)
                except (TypeError, ValueError):
                    raise ExchangeError(
                        "limit 必须为正整数、None、'all' 或 '*'", code="INVALID_LIMIT", details={"limit": raw}
                    )
                if not math.isfinite(num):
                    raise ExchangeError("limit 必须为有限数字", code="INVALID_LIMIT", details={"limit": raw})
                if num <= 0:
                    all_mode = True
                else:
                    requested = int(num)
        else:
            try:
                num = float(raw)
            except (TypeError, ValueError):
                raise ExchangeError(
                    "limit 必须为正整数、None、'all' 或 '*'", code="INVALID_LIMIT", details={"limit": raw}
                )
            if not math.isfinite(num):
                raise ExchangeError("limit 必须为有限数字", code="INVALID_LIMIT", details={"limit": raw})
            if num <= 0:
                all_mode = True
            else:
                requested = int(num)
        try:
            mb = int(max_bars)
        except (TypeError, ValueError):
            mb = ALL_HISTORY_MAX_BARS
        if mb <= 0:
            mb = ALL_HISTORY_MAX_BARS
        mb = min(mb, ALL_HISTORY_MAX_BARS)
        target = mb if all_mode else min(requested, mb)
        progress_target: Optional[int] = None if all_mode else target

        def _notify(n_loaded: int, force: bool = False) -> None:
            if progress is None:
                return
            try:
                progress(int(n_loaded), progress_target)
            except Exception:
                pass

        _notify(0)
        if target <= 0:
            return []
        # ---- 兼容路径：limit<=1000 直接 get_klines（保持旧行为/旧上限）
        if target <= 1000:
            rows = self.get_klines(symbol, timeframe, target)
            _notify(len(rows), force=True)
            return rows
        if self._history_cancel_requested(cancel):
            return []

        tf_ms = TF_MS[tf]
        if target >= HISTORY_PARALLEL_MIN_BARS and tf_ms <= HISTORY_PARALLEL_MAX_TF_MS:
            return self._get_history_klines_parallel(
                symbol,
                timeframe,
                tf,
                target=target,
                progress=progress,
                progress_target=progress_target,
                cancel=cancel,
            )

        bar = OKX_BAR_MAP[tf]
        # 增量字典：避免每页对全量做 O(n) 去重/排序（30 万根时分页内存/时间都线性）
        by_time: Dict[int, Any] = {}
        payload = self._request("GET", "/api/v5/market/candles", params={"instId": symbol, "bar": bar, "limit": 300})
        data = payload.get("data")
        for row in self._dedupe_rows(data if isinstance(data, list) else []):
            try:
                by_time[int(row[0])] = row
            except (TypeError, ValueError, IndexError):
                continue
        last_reported = len(by_time)
        _notify(last_reported)

        history_requests = 0
        max_pages = int(math.ceil(max(target - len(by_time), 0) / 100.0)) + 3
        while len(by_time) < target and history_requests < max_pages:
            if self._history_cancel_requested(cancel):
                break
            if not by_time:
                break
            oldest = min(by_time.keys())
            if oldest <= 0:
                break
            need = min(100, max(target - len(by_time), 1))
            # 限速：每页请求前 sleep（默认 0.11s；测试可替换 _history_sleep 或 monkeypatch time.sleep）
            wait = float(getattr(self, "_history_page_interval_sec", 0.11) or 0.0)
            if wait > 0:
                sleeper = getattr(self, "_history_sleep", None)
                try:
                    if callable(sleeper):
                        sleeper(wait)
                    else:
                        time.sleep(wait)
                except Exception:
                    pass
            if self._history_cancel_requested(cancel):
                break
            history_requests += 1
            older_payload = self._request(
                "GET",
                "/api/v5/market/history-candles",
                params={"instId": symbol, "bar": bar, "limit": need, "after": int(oldest)},
            )
            older_data = older_payload.get("data")
            raw_rows = [r for r in (older_data if isinstance(older_data, list) else []) if isinstance(r, (list, tuple))]
            if not raw_rows:
                break
            added = 0
            for row in self._dedupe_rows(raw_rows):
                try:
                    ts = int(row[0])
                except (TypeError, ValueError, IndexError):
                    continue
                if ts not in by_time:
                    by_time[ts] = row
                    added += 1
            if added <= 0:
                break
            if len(by_time) != last_reported:
                last_reported = len(by_time)
                _notify(last_reported)

        ordered_raw = [by_time[t] for t in sorted(by_time.keys())]
        out = self._map_klines(ordered_raw, symbol, target)
        if len(out) != last_reported:
            _notify(len(out), force=True)
        return out

    def get_history_klines_range(
        self,
        symbol: str,
        timeframe: str,
        start_ms: Any,
        end_ms: Any,
        *,
        progress: Optional[Callable[[int, Optional[int]], None]] = None,
        cancel: Any = None,
        max_bars: int = 16010,
    ) -> List[Dict[str, Any]]:
        """读取 ``[start_ms, end_ms]``（闭区间）历史 K 线（升序去重；含未收盘，由调用方按需过滤）。

        v5.0：按 OKX ``/market/history-candles`` 的 ``before`` / ``after`` 时间窗从 end 向 start
        翻页（每页 ≤100），遵守 ``history_page_interval_sec`` 全局限速；支持 progress/cancel。
        用于「回测时间区间」的按需下载（``prepare_backtest_data``）；不改变
        ``get_history_klines`` 既有行为。``max_bars`` 默认 16010（回测区间安全上限 + 边界余量）。
        """
        tf = str(timeframe)
        if not is_valid_timeframe(tf):
            raise ExchangeError(f"不支持的周期: {tf}", code="INVALID_TIMEFRAME", details={"timeframe": tf})
        try:
            start = int(start_ms)
            end = int(end_ms)
        except (TypeError, ValueError):
            raise ExchangeError("start_ms/end_ms 必须为毫秒时间戳", code="INVALID_LIMIT", details={"start_ms": start_ms, "end_ms": end_ms})
        if end <= start:
            return []
        bar = OKX_BAR_MAP[tf]
        tf_ms = TF_MS[tf]
        try:
            mb = int(max_bars)
        except (TypeError, ValueError):
            mb = 16010
        mb = max(1, min(mb, 16010))
        target = min(mb, int((end - start) // tf_ms) + 2)

        def _notify(n: int, force: bool = False) -> None:
            if progress is None:
                return
            try:
                progress(int(n), target)
            except Exception:
                pass

        _notify(0)
        after = int(end) + tf_ms  # after：只取更早（< after）→ 包含 end 所在 bar
        before = max(0, int(start) - tf_ms)  # before：只取更新（> before）→ 包含 start 边界
        by_time: Dict[int, Any] = {}
        pages = 0
        max_pages = int(math.ceil(max(end - start, 0) / float(tf_ms) / 100.0)) + 8
        interval = float(getattr(self, "_history_page_interval_sec", 0.11) or 0.0)
        while pages < max_pages and len(by_time) < mb:
            if self._history_cancel_requested(cancel):
                break
            pages += 1
            if interval > 0 and pages > 1:
                sleeper = getattr(self, "_history_sleep", None)
                try:
                    if callable(sleeper):
                        sleeper(interval)
                    else:
                        time.sleep(interval)
                except Exception:
                    pass
            if self._history_cancel_requested(cancel):
                break
            payload = self._request(
                "GET",
                "/api/v5/market/history-candles",
                params={
                    "instId": symbol,
                    "bar": bar,
                    "after": int(after),
                    "before": int(before),
                    "limit": 100,
                },
            )
            data = payload.get("data")
            raw_rows = [r for r in (data if isinstance(data, list) else []) if isinstance(r, (list, tuple))]
            if not raw_rows:
                break
            deduped = self._dedupe_rows(raw_rows)
            page_oldest: Optional[int] = None
            added = 0
            for row in deduped:
                try:
                    ts = int(row[0])
                except (TypeError, ValueError, IndexError):
                    continue
                if page_oldest is None or ts < page_oldest:
                    page_oldest = ts
                if start <= ts <= end and ts not in by_time:
                    by_time[ts] = row
                    added += 1
            if added:
                _notify(len(by_time))
            if page_oldest is None or page_oldest <= start:
                break
            if page_oldest >= after:
                break
            after = page_oldest

        ordered = [by_time[t] for t in sorted(by_time.keys())]
        out = self._map_klines(ordered, symbol, len(ordered) or 1)
        if out:
            _notify(len(out), force=True)
        return out

    def _get_history_klines_parallel(
        self,
        symbol: str,
        timeframe: str,
        tf: str,
        *,
        target: int,
        progress: Optional[Callable[[int, Optional[int]], None]] = None,
        progress_target: Optional[int] = None,
        cancel: Any = None,
    ) -> List[Dict[str, Any]]:
        """时间窗并行全历史（仅 ``target >= 8000`` 且周期 <=12h 调用；小数据/1d 走串行）。

        原理：按 tf 对齐把 ``[now - target*tf, now]`` 切成 8–16 个时间窗；每窗用
        ``history-candles?after=窗尾+tf&before=窗头-tf&limit=100`` 取窗内 newest→oldest，随后
        ``after=本页最老ts`` 继续向更早翻页，直到空页 / 到窗头 / cancel。窗边界各多取 1 根
        （after/before 的包含语义未知 → 允许重叠），全局按 ts 去重合并、升序、取最后 target 根。
        当前未收盘 bar 落在最后一个时间窗内（窗尾=当前周期下一根开盘 + tf 余量）。

        并发与限速：``ThreadPoolExecutor(max_workers=8)``；所有 history 请求共享同一把锁并
        串行 sleep ``history_page_interval_sec``（默认 0.11s）→ 请求起始间隔 ≥0.11s（≤9.1 req/s，
        低于 OKX 公共行情 20 请求/2s）；无初始 ``/market/candles`` 请求。测试可注入
        ``self._history_sleep``（callable(sec)）并检查调用次数=history 请求数。

        错误：任一 worker 抛错（网络/限频等）→ 置 abort、取消未开始窗口、在途请求完成后立即
        停止其余窗，最后**原样抛出**首个异常（不吞）。``cancel`` 置位 → 返回已加载的部分
        （升序去重、最多 target 根）；``progress`` 由锁串行回调（单调不减、粗略汇总、最终=len(out)）。
        """
        bar = OKX_BAR_MAP[tf]
        tf_ms = TF_MS[tf]
        target = max(1, int(target))
        now = int(self.server_time_ms())
        # 时间范围：end_excl = 当前周期下一根开盘（含当前未收盘 bar）；start 向下对齐。
        end_excl = (now // tf_ms + 1) * tf_ms
        start_aligned = max(0, ((now - target * tf_ms) // tf_ms) * tf_ms)
        total_slots = max(1, (end_excl - start_aligned) // tf_ms)  # ≈ target+1
        n_windows = max(
            HISTORY_PARALLEL_WINDOWS_MIN,
            min(HISTORY_PARALLEL_WINDOWS_MAX, int(math.ceil(target / 8000.0))),
        )
        n_windows = max(1, min(n_windows, total_slots))
        workers = min(HISTORY_PARALLEL_WORKERS, n_windows)
        base_slots, rem = divmod(total_slots, n_windows)
        bounds: List[int] = [start_aligned]
        acc = 0
        for i in range(n_windows):
            acc += base_slots + (1 if i < rem else 0)
            bounds.append(start_aligned + acc * tf_ms)
        # bounds[-1] == end_excl

        interval = float(getattr(self, "_history_page_interval_sec", 0.11) or 0.0)
        pace_lock = threading.Lock()
        abort = threading.Event()
        state_lock = threading.Lock()
        seen_ts: set = set()
        last_n = [0]

        def _sleeper() -> Any:
            fn = getattr(self, "_history_sleep", None)
            return fn if callable(fn) else time.sleep

        def _pace() -> None:
            """全局限速：持锁 sleep(interval) 后再释放，保证任意两次请求起始间隔 ≥ interval。"""
            if interval <= 0:
                return
            sleep_fn = _sleeper()
            with pace_lock:
                try:
                    sleep_fn(interval)
                except Exception:
                    pass

        def _emit(n_override: Optional[int] = None, force: bool = False) -> None:
            if progress is None:
                return
            with state_lock:
                n = len(seen_ts) if n_override is None else int(n_override)
                n = max(0, min(n, target))
                if not force and n <= last_n[0]:
                    return
                if n < last_n[0]:
                    n = last_n[0]
                last_n[0] = n
                try:
                    progress(int(n), progress_target)
                except Exception:
                    pass

        def _run_window(idx: int) -> Dict[int, Any]:
            if abort.is_set() or self._history_cancel_requested(cancel):
                return {}
            w_lo, w_hi = bounds[idx], bounds[idx + 1]
            query_before = max(0, int(w_lo - tf_ms))  # 多取窗头前 1 根（防 before 排他丢边界）
            after = int(w_hi + tf_ms)  # 多取窗尾后 1 根（防 after 排他丢边界；也覆盖最新未收盘 bar）
            out_rows: Dict[int, Any] = {}
            pages = 0
            max_pages = int(math.ceil(max(w_hi - w_lo, 0) / float(tf_ms) / 100.0)) + 4
            while pages < max_pages:
                if abort.is_set() or self._history_cancel_requested(cancel):
                    break
                _pace()
                if abort.is_set() or self._history_cancel_requested(cancel):
                    break
                pages += 1
                payload = self._request(
                    "GET",
                    "/api/v5/market/history-candles",
                    params={
                        "instId": symbol,
                        "bar": bar,
                        "after": int(after),
                        "before": int(query_before),
                        "limit": 100,
                    },
                )
                data = payload.get("data")
                raw_rows = [r for r in (data if isinstance(data, list) else []) if isinstance(r, (list, tuple))]
                if not raw_rows:
                    break
                deduped = self._dedupe_rows(raw_rows)
                oldest_page: Optional[int] = None
                with state_lock:
                    for row in deduped:
                        try:
                            ts = int(row[0])
                        except (TypeError, ValueError, IndexError):
                            continue
                        if oldest_page is None or ts < oldest_page:
                            oldest_page = ts
                        if ts not in out_rows:
                            out_rows[ts] = row
                        seen_ts.add(ts)
                _emit()
                if oldest_page is None or oldest_page <= w_lo:
                    break  # 已到/越过窗头
                if oldest_page >= after:
                    break  # 无向更早推进（防死循环）
                after = oldest_page
            return out_rows

        first_error: Optional[BaseException] = None
        futures: List[Any] = []
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="okx-hist") as pool:
            futures = [pool.submit(_run_window, i) for i in range(n_windows)]
            try:
                for fut in as_completed(futures):
                    if abort.is_set():
                        break
                    exc = fut.exception()
                    if exc is not None:
                        first_error = exc
                        abort.set()
                        for f in futures:
                            if f is not fut:
                                f.cancel()
                        break
                    if self._history_cancel_requested(cancel):
                        abort.set()
                        for f in futures:
                            f.cancel()
                        break
            finally:
                if first_error is not None or self._history_cancel_requested(cancel):
                    abort.set()
                    for f in futures:
                        f.cancel()

        # 汇总（with 退出时已等待全部在途 worker；被取消的 future 跳过）
        merged: Dict[int, Any] = {}
        for fut in futures:
            if fut.cancelled():
                continue
            try:
                exc = fut.exception()
            except Exception:
                exc = None
            if exc is not None and first_error is None:
                first_error = exc
            if exc is None:
                try:
                    res = fut.result() or {}
                except Exception:
                    res = {}
                if res:
                    merged.update(res)
        if first_error is not None:
            raise first_error
        ordered_raw = [merged[t] for t in sorted(merged.keys())]
        out = self._map_klines(ordered_raw, symbol, target)
        _emit(n_override=len(out), force=True)
        return out

    def get_orderbook(self, symbol: str, depth: int = 10) -> Dict[str, Any]:
        """盘口快照：10 档（可配 1..400）；``size`` 统一为 base 币（OKX 原始 sz 为张数）。"""
        try:
            dep = int(depth)
        except (TypeError, ValueError):
            dep = 10
        dep = max(1, min(dep, 400))
        payload = self._request("GET", "/api/v5/market/books", params={"instId": symbol, "sz": dep})
        data = payload.get("data")
        raw = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        ctval = self._ctval(symbol)

        def _convert(rows: Any, reverse: bool) -> List[Dict[str, float]]:
            out: List[Dict[str, float]] = []
            if not isinstance(rows, list):
                return out
            for row in rows:
                if not isinstance(row, (list, tuple)) or len(row) < 2:
                    continue
                px = _to_num(row[0], None)
                contracts = _to_num(row[1], 0.0) or 0.0
                if px is None:
                    continue
                out.append({"price": float(px), "size": round(contracts * ctval, 10)})
            out.sort(key=lambda item: item["price"], reverse=reverse)
            return out

        asks = _convert(raw.get("asks"), False)
        bids = _convert(raw.get("bids"), True)
        ts = _to_num(raw.get("ts"), None)
        ts_i = int(ts) if ts is not None and ts > 0 else int(self.server_time_ms())
        return {"symbol": symbol, "asks": asks, "bids": bids, "ts": ts_i, "simulated": False}

    def get_recent_trades(self, symbol: str, limit: int = 50) -> List[Dict[str, Any]]:
        """最近逐笔（升序）；``size`` 统一为 base 币（OKX sz × ctVal）。"""
        try:
            lim = int(limit)
        except (TypeError, ValueError):
            lim = 50
        if lim <= 0:
            return []
        lim = min(lim, 500)
        payload = self._request("GET", "/api/v5/market/trades", params={"instId": symbol, "limit": lim})
        data = payload.get("data")
        rows = data if isinstance(data, list) else []
        ctval = self._ctval(symbol)
        out: List[Dict[str, Any]] = []
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            px = _to_num(raw.get("px"), None)
            sz = _to_num(raw.get("sz"), 0.0) or 0.0
            if px is None:
                continue
            side = str(raw.get("side") or "").strip().lower()
            ts = _to_num(raw.get("ts"), None)
            out.append(
                {
                    "id": str(raw.get("tradeId") or raw.get("tradeID") or ""),
                    "symbol": str(raw.get("instId") or symbol),
                    "price": float(px),
                    "size": round(sz * ctval, 10),
                    "side": side,
                    "ts": int(ts) if ts is not None else int(self.server_time_ms()),
                }
            )
        out.sort(key=lambda item: (item["ts"], item["id"]))
        return out[-lim:]

    # ================================================================ 私有：账户 / 持仓
    def get_account_config(self, force: bool = False) -> Dict[str, Any]:
        """``GET /account/config`` 原始 data[0]（含 posMode），缓存。"""
        with self._lock:
            if self._account_config is not None and not force:
                return dict(self._account_config)
        payload = self._request("GET", "/api/v5/account/config", auth=True)
        data = payload.get("data")
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise ExchangeError("OKX 账户配置响应为空", code="OKX_ERROR", details={"okx_code": "", "okx_msg": "empty account config"})
        cfg = dict(data[0])
        with self._lock:
            self._account_config = cfg
        return dict(cfg)

    def _ensure_account_mode(self, force: bool = False) -> Dict[str, Any]:
        """识别账户实际持仓模式并自动适配：``net_mode``→net，``long_short_mode``→long_short。

        两种模式均受支持；未知/空模式 → ExchangeNotSupportedError。
        账户实际模式是唯一权威：即使配置 pos_mode 显式写了 net/long_short 与之不一致，
        也按实际模式运行并记录一条警告（旧配置无需用户手改）。
        """
        with self._lock:
            if self._pos_mode_checked and not force and self._account_config is not None:
                return dict(self._account_config)
        cfg = self.get_account_config(force=force)
        mode = str(cfg.get("posMode") or "").strip()
        if mode not in ("net_mode", "long_short_mode"):
            raise ExchangeNotSupportedError(
                f"OKX 账户持仓模式（{mode or '未知'}）不受支持；仅支持买卖模式（net_mode）与双向持仓模式（long_short_mode）。",
                details={"posMode": mode},
            )
        actual = "long_short" if mode == "long_short_mode" else "net"
        configured = str(self.config.get("pos_mode") or "auto").strip().lower() if isinstance(self.config, dict) else "auto"
        if configured == "long_short_mode":
            configured = "long_short"
        with self._lock:
            changed = (not self._pos_mode_checked) or (self.pos_mode != actual)
            self.pos_mode = actual
            self.account_pos_mode = mode
            self._pos_mode_checked = True
            mismatch = configured in ("net", "long_short") and configured != actual
        if mismatch:
            self._log(
                "warning",
                "OKX 账户实际持仓模式为 %s，与配置 pos_mode=%s 不一致；已按账户实际模式自动适配（%s）"
                % (mode, configured, "双向持仓" if actual == "long_short" else "买卖模式"),
                {"configured": configured, "actual": actual, "posMode": mode, "auto_adapted": True},
                category="system",
            )
        elif changed:
            self._log(
                "info",
                "OKX 账户持仓模式：%s（%s）" % (mode, "双向持仓 / long_short" if actual == "long_short" else "买卖模式 / net"),
                {"pos_mode": actual, "posMode": mode, "hedge": actual == "long_short", "auto_detected": True},
                category="system",
            )
        return cfg

    def _current_leverage(self) -> float:
        with self._lock:
            for pos in self._last_positions:
                lev = _to_num(pos.get("leverage"), None)
                if lev is not None and lev > 0:
                    return lev
            cfg = self._account_config or {}
            for key in ("lever", "leverage", "lev"):
                lev = _to_num(cfg.get(key), None)
                if lev is not None and lev > 0:
                    return lev
            lev = _to_num(self.config.get("leverage"), None)
            if lev is not None and lev > 0:
                return lev
        return 1.0

    def get_balance(self) -> Dict[str, Any]:
        self._ensure_auth()
        payload = self._request("GET", "/api/v5/account/balance", params={"ccy": "USDT"}, auth=True)
        data = payload.get("data")
        acct: Dict[str, Any] = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        detail: Optional[Dict[str, Any]] = None
        details = acct.get("details")
        if isinstance(details, list):
            for row in details:
                if isinstance(row, dict) and str(row.get("ccy") or "").upper() == "USDT":
                    detail = row
                    break
        leverage = self._current_leverage()
        if detail is None:
            # 无 USDT 明细：返回 0 结构（契约）
            return {
                "balance": 0.0,
                "equity": 0.0,
                "available": 0.0,
                "margin_used": 0.0,
                "unrealized_pnl": 0.0,
                "currency": "USDT",
                "leverage": leverage,
                "simulated": False,
            }
        upl = _to_num(detail.get("upl"), None)
        if upl is None:
            upl = _to_num(acct.get("upl"), 0.0)
        if upl is None:
            upl = 0.0
        eq = _to_num(detail.get("eq"), None)
        cash = _to_num(detail.get("cashBal"), None)
        if cash is None:
            cash = (eq - upl) if eq is not None else 0.0
        if eq is None:
            eq = cash + upl
        avail = _to_num(detail.get("availBal"), None)
        if avail is None:
            avail = _to_num(detail.get("availEq"), None)
        if avail is None:
            avail = _to_num(acct.get("availEq"), 0.0)
        if avail is None:
            avail = 0.0
        imr = _to_num(detail.get("imr"), None)
        if imr is None:
            imr = _to_num(acct.get("imr"), 0.0)
        if imr is None:
            imr = 0.0
        return {
            "balance": float(cash),
            "equity": float(eq),
            "available": float(avail),
            "margin_used": float(imr),
            "unrealized_pnl": float(upl),
            "currency": "USDT",
            "leverage": leverage,
            "simulated": False,
        }

    def _map_position(self, raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        inst = str(raw.get("instId") or "")
        pos_val = _to_num(raw.get("pos"), 0.0) or 0.0
        if abs(pos_val) <= 1e-12:
            return None
        pos_side_raw = str(raw.get("posSide") or "").strip().lower()
        if pos_side_raw in ("long", "short"):
            side = pos_side_raw
        else:
            side = "long" if pos_val > 0 else "short"
        contracts = abs(pos_val)
        ctval = self._ctval(inst)
        qty = contracts * ctval
        cs = self._contract_size(inst)
        lots = (qty / cs) if cs > 0 else qty
        entry = _to_num(raw.get("avgPx"), 0.0) or 0.0
        mark = _to_num(raw.get("markPx"), None)
        if mark is None:
            mark = entry
        upl = _to_num(raw.get("upl"), 0.0) or 0.0
        lever = _to_num(raw.get("lever"), 1.0) or 1.0
        if lever <= 0:
            lever = 1.0
        margin = _to_num(raw.get("imr"), None)
        if margin is None:
            margin = _to_num(raw.get("margin"), None)
        if margin is None:
            margin = (qty * entry / lever) if lever > 0 else 0.0
        upl_ratio = _to_num(raw.get("uplRatio"), None)
        if upl_ratio is not None:
            pct = upl_ratio * 100.0
        else:
            pct = (upl / margin * 100.0) if margin > 0 else 0.0
        liq = _to_num(raw.get("liqPx"), 0.0) or 0.0
        opened = _to_num(raw.get("cTime"), 0.0) or 0.0
        return {
            "symbol": inst,
            "side": side,
            "qty": round(qty, 10),
            "lots": round(lots, 8),
            "entry_price": float(entry),
            "mark_price": float(mark),
            "unrealized_pnl": float(upl),
            "unrealized_pnl_pct": round(pct, 4),
            "leverage": float(lever),
            "margin": round(float(margin), 8),
            "opened_at": int(opened),
            "liquidation_price": float(liq),
            "simulated": False,
            "contracts": round(contracts, 10),
            "mgn_mode": str(raw.get("mgnMode") or ""),
        }

    def get_positions(self) -> List[Dict[str, Any]]:
        self._ensure_auth()
        payload = self._request("GET", "/api/v5/account/positions", params={"instType": "SWAP"}, auth=True)
        data = payload.get("data")
        rows = data if isinstance(data, list) else []
        out: List[Dict[str, Any]] = []
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            mapped = self._map_position(raw)
            if mapped is not None:
                out.append(mapped)
        order = {}
        for idx, row in enumerate(self.symbols):
            if isinstance(row, dict) and row.get("symbol"):
                order[str(row["symbol"])] = idx
        out.sort(key=lambda p: (order.get(p["symbol"], 999), p["symbol"]))
        with self._lock:
            self._last_positions = out
        return out

    # ================================================================ 订单映射
    # ---------------------------------------------------------------- 账户杠杆（/account/leverage-info）
    def _leverage_targets(self, symbols: Optional[Iterable[Any]] = None) -> List[str]:
        """规范化杠杆请求标的：去重保序；仅保留可识别的 SWAP；未知/非 SWAP 省略。"""
        if symbols is None:
            raw_iter: Iterable[Any] = [row.get("symbol") for row in self.symbols if isinstance(row, dict)]
        elif isinstance(symbols, (str, dict)):
            raw_iter = [symbols]
        else:
            raw_iter = symbols
        out: List[str] = []
        seen = set()
        for item in raw_iter:
            if isinstance(item, dict):
                item = item.get("symbol")
            if item is None:
                continue
            sym = str(item).strip()
            if not sym or sym in seen:
                continue
            seen.add(sym)
            if not self._leverage_symbol_supported(sym):
                continue
            out.append(sym)
        return out

    def _leverage_symbol_supported(self, symbol: str) -> bool:
        """杠杆只对永续有意义：SWAP 且为已知标的（或适配器未配置 symbols 时信任调用方）。"""
        try:
            if self._inst_type(symbol) != "SWAP":
                return False
        except Exception:
            pass
        if self._symbol_meta(symbol):
            return True
        if symbol in self._instruments:
            return True
        return not bool(self.symbols)

    def _catalog_max_leverage_map(self) -> Dict[str, float]:
        """懒加载 ``config/instruments.json`` 的 symbol→max_leverage（缺失/损坏返回 {}，不抛异常）。"""
        candidates: List[Path] = []
        try:
            if self.config_dir:
                candidates.append(Path(self.config_dir) / "instruments.json")
        except Exception:
            pass
        try:
            candidates.append(Path(__file__).resolve().parents[2] / "config" / "instruments.json")
        except Exception:
            pass
        for path in candidates:
            try:
                st = path.stat()
            except OSError:
                continue
            key = (str(path), int(st.st_mtime_ns), int(st.st_size))
            with self._lock:
                if self._leverage_catalog_key == key and self._leverage_catalog:
                    return self._leverage_catalog
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            rows = raw.get("instruments") if isinstance(raw, dict) else raw
            if not isinstance(rows, list):
                continue
            out: Dict[str, float] = {}
            for row in rows:
                if not isinstance(row, dict):
                    continue
                sym = str(row.get("symbol") or row.get("instId") or "").strip()
                lev = _to_num(row.get("max_leverage"), None)
                if sym and lev is not None and lev > 0:
                    out[sym] = float(lev)
            with self._lock:
                self._leverage_catalog = out
                self._leverage_catalog_key = key
            if out:
                return out
        return {}

    def _catalog_max_leverage(self, symbol: str) -> Optional[float]:
        """标的目录里的最大杠杆（engine 在 meta 未带 max_leverage 时也会回退到这里）。"""
        try:
            lev = _to_num(self._catalog_max_leverage_map().get(str(symbol)), None)
        except Exception:
            lev = None
        return float(lev) if (lev is not None and lev > 0) else None

    def _max_leverage_for(self, symbol: str) -> Optional[float]:
        """max_leverage：优先 symbols/register_symbols 的 meta，其次 instruments.json 目录。"""
        meta = self._symbol_meta(symbol)
        lev = _to_num(meta.get("max_leverage"), None)
        if lev is not None and lev > 0:
            return float(lev)
        return self._catalog_max_leverage(symbol)

    @staticmethod
    def _map_leverage_rows(rows: Any, symbol: str, td_mode: str) -> Optional[Dict[str, Any]]:
        """把 leverage-info 的 data 行映射为 long/short/net + 综合 leverage。

        * ``posSide=long`` / ``short`` 分别保留；``posSide=net``（或空）→ net。
        * long 与 short 都有且相同 → 该值；不同 → 取 max（两者字段仍各自保留）；
          单边缺失用另一边；net 模式用 net。
        * ``lever`` 非数字/<=0 忽略；mgnMode 与请求不一致的行忽略。
        """
        long_v: Optional[float] = None
        short_v: Optional[float] = None
        net_v: Optional[float] = None
        mode_wanted = str(td_mode or "").strip().lower()
        if not isinstance(rows, list):
            return None
        for row in rows:
            if not isinstance(row, dict):
                continue
            mode = str(row.get("mgnMode") or "").strip().lower()
            if mode and mode_wanted and mode != mode_wanted:
                continue
            ps = str(row.get("posSide") or "").strip().lower()
            lever = _to_num(row.get("lever"), None)
            if lever is None or lever <= 0:
                continue
            if ps == "long":
                long_v = float(lever)
            elif ps == "short":
                short_v = float(lever)
            elif ps in ("net", "", "both"):
                if net_v is None:
                    net_v = float(lever)
        if long_v is not None and short_v is not None:
            leverage = long_v if abs(long_v - short_v) < 1e-9 else max(long_v, short_v)
        elif long_v is not None:
            leverage = long_v
        elif short_v is not None:
            leverage = short_v
        elif net_v is not None:
            leverage = net_v
        else:
            return None
        return {"long": long_v, "short": short_v, "net": net_v, "leverage": float(leverage)}

    def _warm_leverage_connections(self, count: int) -> None:
        """并发拉杠杆前按需补预热连接池（connect 已 warmup 5 条时不会重复建连）。"""
        try:
            need = max(0, min(int(count or 0), 4))
        except Exception:
            return
        if need <= 0:
            return
        warm = getattr(self._transport, "warmup", None)
        if not callable(warm):
            return
        idle: Optional[int] = None
        counter = getattr(self._transport, "idle_count", None)
        if callable(counter):
            try:
                idle = int(counter())
            except Exception:
                idle = None
        if idle is not None and idle >= need:
            return
        n = need if idle is None else max(1, need - idle)
        try:
            parts = urllib.parse.urlsplit(self.rest_base)
            scheme = parts.scheme or "https"
            host = parts.hostname or "openapi.okx.com"
            port = parts.port or (443 if scheme == "https" else 80)
            try:
                warm(count=n, host=host, port=port, scheme=scheme)
            except TypeError:
                warm(count=n)
        except Exception:
            pass

    def get_leverages(
        self, symbols: Optional[Iterable[str]] = None, *, force: bool = False
    ) -> Dict[str, Dict[str, Any]]:
        """按 OKX 账户实际杠杆（多/空分别）同步标的杠杆。

        逐标的调用 ``GET /api/v5/account/leverage-info?instId=<sym>&mgnMode=<td_mode>``
        （auth），由 ``ThreadPoolExecutor(max_workers=4)`` 并发；结果缓存 30s（``force`` 刷新）。

        返回 ``{symbol: {"symbol","long","short","net","leverage","max_leverage",
        "mgn_mode","source":"okx_account","updated_at_ms"}}``：

        * long/short 各自保留；二者不同时 ``leverage`` 取 max；单边缺失用另一边；
          net 模式用 net；全部无效则视为该标的失败。
        * 单标的失败不影响其它标的：``last_leverage_errors`` 记录 ``{symbol,code,message,okx_code}``，
          结果里不含失败标的（缓存里的旧值保留，供后续/engine 回退）。
        * 全部失败（或网络异常）抛最后一个 mapped error，由 engine 记录并保留旧值。
        * 空 symbols 返回 ``{}``；未知/非 SWAP 标的省略；请求永不缺 ``instId``。
        """
        targets = self._leverage_targets(symbols)
        if not targets:
            return {}
        now = time.monotonic()
        ttl = max(1.0, float(self._leverage_ttl_sec or 30.0))
        with self._lock:
            fresh = bool(self._leverages_cache) and self._leverages_at > 0.0 and (now - self._leverages_at) < ttl
            cached_subset = {s: dict(self._leverages_cache[s]) for s in targets if s in self._leverages_cache}
            failed_prev = set(self._leverage_failed)
        # TTL 内：已缓存的直接返回；从未成功过的标的若上次已失败则不重复打（避免每次调用都
        # 重试坏标的并整体报错）；尚未尝试过的新标的会补拉。要强制立即刷新用 force=True。
        if not force and fresh:
            to_fetch = [s for s in targets if s not in cached_subset and s not in failed_prev]
            if not to_fetch:
                return cached_subset
        else:
            to_fetch = list(targets)

        self._warm_leverage_connections(len(to_fetch))
        td_mode = str(self.td_mode or "cross").strip().lower() or "cross"
        updated_ms = int(self.server_time_ms())
        results: Dict[str, Dict[str, Any]] = {}
        errors: List[Dict[str, Any]] = []
        last_error: Optional[ExchangeError] = None

        def _one(sym: str) -> Tuple[str, Dict[str, Any]]:
            payload = self._request(
                "GET",
                "/api/v5/account/leverage-info",
                params={"instId": sym, "mgnMode": td_mode},
                auth=True,
            )
            data = payload.get("data")
            mapped = self._map_leverage_rows(data if isinstance(data, list) else [], sym, td_mode)
            if mapped is None:
                raise ExchangeError(
                    "OKX 杠杆信息为空或无效: %s" % sym,
                    code="OKX_ERROR",
                    details={"okx_code": "", "okx_msg": "empty or invalid leverage info", "symbol": sym},
                )
            return sym, mapped

        max_workers = max(1, min(4, len(to_fetch)))
        pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="tradingflow-lev")
        try:
            future_map = {pool.submit(_one, sym): sym for sym in to_fetch}
            for fut in as_completed(future_map):
                sym = future_map[fut]
                try:
                    got_sym, mapped = fut.result()
                except Exception as exc:
                    if isinstance(exc, ExchangeError):
                        err = exc
                    else:
                        err = ExchangeError(
                            "OKX 杠杆信息请求失败（%s）" % sym,
                            code="OKX_ERROR",
                            details={"okx_code": "", "okx_msg": type(exc).__name__, "symbol": sym},
                        )
                    last_error = err
                    details = getattr(err, "details", None)
                    okx_code = ""
                    if isinstance(details, dict):
                        okx_code = str(details.get("okx_code") or "")
                    errors.append(
                        {
                            "symbol": sym,
                            "code": str(getattr(err, "code", "OKX_ERROR") or "OKX_ERROR"),
                            "message": str(getattr(err, "message", "") or type(exc).__name__)[:200],
                            "okx_code": okx_code,
                        }
                    )
                    continue
                max_lev = self._max_leverage_for(got_sym)
                results[got_sym] = {
                    "symbol": got_sym,
                    "long": mapped["long"],
                    "short": mapped["short"],
                    "net": mapped["net"],
                    "leverage": float(mapped["leverage"]),
                    "max_leverage": float(max_lev) if (max_lev is not None and max_lev > 0) else None,
                    "mgn_mode": td_mode,
                    "source": "okx_account",
                    "updated_at_ms": updated_ms,
                }
        finally:
            try:
                pool.shutdown(wait=True)
            except Exception:
                pass

        with self._lock:
            self.last_leverage_errors = errors
            failed_now = {e["symbol"] for e in errors}
            if force or not fresh:
                self._leverage_failed = set(failed_now)
            else:
                self._leverage_failed = set(failed_prev) | set(failed_now)
            if results:
                self._leverages_cache.update({s: dict(v) for s, v in results.items()})
                self._leverages_at = time.monotonic()
                self._leverages_at_ms = updated_ms
            cache_copy = {s: dict(self._leverages_cache[s]) for s in targets if s in self._leverages_cache}

        # 返回：本次成功的 + 本次未抓取（缓存仍有效）的旧值；本次失败的标的省略（旧值保留在缓存）
        failed = {e["symbol"] for e in errors}
        out: Dict[str, Dict[str, Any]] = {}
        for sym in targets:
            if sym in results:
                out[sym] = dict(results[sym])
            elif sym not in failed and sym in cache_copy:
                out[sym] = dict(cache_copy[sym])
        if not out and last_error is not None:
            # 本次请求的所有标的都拿不到数据（无本次成功、也无可用缓存旧值）→ 抛最后一个
            # mapped error，让 engine 记录并保留旧值。单标的/部分失败不会走到这里。
            raise last_error
        return out

    # ---------------------------------------------------------------- 设置账户杠杆（/account/set-leverage）
    @staticmethod
    def _parse_leverage_value(raw: Any, max_leverage: float) -> Tuple[Optional[int], str]:
        """解析目标杠杆：整数（或整数值 float / 数字字符串）且 1..max；返回 (int|None, 原因)。"""
        if isinstance(raw, bool) or raw is None:
            return None, "杠杆必须为整数"
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None, "杠杆必须为整数"
        if not math.isfinite(val):
            return None, "杠杆必须为有限数值"
        if abs(val - round(val)) > 1e-9:
            return None, "杠杆必须为整数"
        ival = int(round(val))
        if ival < 1:
            return None, "杠杆必须 >= 1"
        if ival > float(max_leverage) + 1e-9:
            return None, "杠杆超过该标的最大杠杆 %g" % float(max_leverage)
        return ival, ""

    def set_leverage(self, symbol: str, leverage: Any, *, mgn_mode: Optional[str] = None) -> Dict[str, Any]:
        """设置 OKX 账户某标的的杠杆（``POST /api/v5/account/set-leverage``）。

        * **cross + SWAP 是合约层面（多空同时生效）**：``long_short`` 模式也**不传 posSide**，
          请求体恰为 ``{instId, lever:"<整数>", mgnMode:"cross"}``（无 tdMode/reduceOnly/posSide）。
        * ``isolated`` 且账户 ``pos_mode == "long_short"`` 时，按文档分别对 ``posSide=long/short``
          发两次请求并合并；其它情形（cross 任意模式 / isolated net）只发一次。
        * 仅 SWAP 且 tradable 的已知标的；``leverage`` 必须为 1..max_leverage 的整数
          （整数值 float / 数字字符串可接受）；非法 → ``ExchangeError(code="INVALID_LEVERAGE")``，
          **不发送任何请求**。max_leverage：symbols meta → instruments.json 目录 → 默认 100。
        * 错误沿用 ``_request/_mapped_error``（缺凭证 CREDENTIALS_MISSING、只读/无权限 Key →
          ExchangeAuthError 501xx、其它 → OKX_ERROR）；不记录/不回显请求头、密钥或敏感 body。
        * 成功后同步 ``_leverages_cache[sym]``：long/short/leverage = 新值（cross 多空同时生效），
          net 模式同时更新 net；``_leverages_at`` / ``_leverages_at_ms`` 刷新；返回
          ``{ok, symbol, long, short, net, leverage, max_leverage, mgn_mode, source, updated_at_ms}``。
        """
        sym = str(symbol or "").strip()
        if not sym:
            raise ExchangeError("缺少 symbol", code="INVALID_SYMBOL")
        meta = self._symbol_meta(sym)
        known = bool(meta) or sym in self._instruments
        if not known and bool(self.symbols):
            raise ExchangeError("未知标的: %s" % sym, code="UNKNOWN_SYMBOL", details={"symbol": sym})
        inst_type = self._inst_type(sym)
        if inst_type != "SWAP":
            raise ExchangeError(
                "仅支持 SWAP 永续合约设置杠杆（%s 为 %s）" % (sym, inst_type),
                code="INVALID_SYMBOL",
                details={"symbol": sym, "inst_type": inst_type},
            )
        if meta and meta.get("tradable", True) is False:
            raise ExchangeError(
                "该品种仅提供行情，不支持设置杠杆（当前仅支持 USDT 线性永续）",
                code="INSTRUMENT_NOT_TRADABLE",
                details={"symbol": sym, "inst_type": meta.get("inst_type")},
            )
        mode = str(mgn_mode if mgn_mode is not None else (self.td_mode or "cross")).strip().lower() or "cross"
        if mode not in ("cross", "isolated"):
            raise ExchangeError(
                "不支持的保证金模式: %s（仅支持 cross / isolated）" % mode,
                code="INVALID_MGN_MODE",
                details={"mgn_mode": mode},
            )
        max_lev = self._max_leverage_for(sym)
        if max_lev is None or max_lev <= 0:
            max_lev = 100.0
        max_lev = float(max_lev)
        lev_int, why = self._parse_leverage_value(leverage, max_lev)
        if lev_int is None:
            raw_text = str(leverage)[:60] if isinstance(leverage, (str, int, float, type(None))) else type(leverage).__name__
            raise ExchangeError(
                "非法杠杆 %s：%s（允许 1..%g 的整数）" % (raw_text, why, max_lev),
                code="INVALID_LEVERAGE",
                details={"symbol": sym, "leverage": raw_text, "max_leverage": max_lev, "reason": why},
            )
        # 参数校验通过后才检查凭证（缺凭证在联网前抛 CREDENTIALS_MISSING）并发送请求。
        self._ensure_auth()
        lever_str = str(int(lev_int))
        hedge = str(self.pos_mode or "").strip().lower() in ("long_short", "long_short_mode", "hedge", "longshort")
        bodies: List[Dict[str, Any]] = []
        if mode == "isolated" and hedge:
            for ps in ("long", "short"):
                bodies.append({"instId": sym, "lever": lever_str, "mgnMode": mode, "posSide": ps})
        else:
            # cross（含 long_short 双向持仓）或 net：一次请求；不传 tdMode / posSide / reduceOnly。
            bodies.append({"instId": sym, "lever": lever_str, "mgnMode": mode})
        for body in bodies:
            payload = self._request("POST", "/api/v5/account/set-leverage", body=body, auth=True)
            data = payload.get("data")
            if data is not None and not isinstance(data, list):
                raise ExchangeError(
                    "OKX 设置杠杆响应格式异常（data 应为数组或空）",
                    code="OKX_ERROR",
                    details={"okx_code": "", "okx_msg": "invalid set-leverage data", "symbol": sym},
                )
            if isinstance(data, list):
                for row in data:
                    if not isinstance(row, dict):
                        continue
                    s_code = row.get("sCode")
                    if s_code is not None and str(s_code) not in ("0", ""):
                        raise self._mapped_error(str(s_code), str(row.get("sMsg") or payload.get("msg") or ""), 200)
        updated_ms = int(self.server_time_ms())
        with self._lock:
            prior = dict(self._leverages_cache.get(sym) or {})
        prior_net = _to_num(prior.get("net"), None)
        prior_is_net_only = prior_net is not None and prior.get("long") is None and prior.get("short") is None
        is_net_mode = prior_is_net_only or str(self.pos_mode or "").strip().lower() == "net"
        net_val: Optional[float] = float(lev_int) if is_net_mode else (
            float(prior_net) if (prior_net is not None and prior_net > 0) else None
        )
        entry: Dict[str, Any] = {
            "symbol": sym,
            "long": float(lev_int),
            "short": float(lev_int),
            "net": net_val,
            "leverage": float(lev_int),
            "max_leverage": max_lev,
            "mgn_mode": mode,
            "source": "okx_account",
            "updated_at_ms": updated_ms,
        }
        with self._lock:
            self._leverages_cache[sym] = dict(entry)
            self._leverages_at = time.monotonic()
            self._leverages_at_ms = updated_ms
            self._leverage_failed.discard(sym)
        out: Dict[str, Any] = {"ok": True}
        out.update(entry)
        return out

    def _map_order(self, raw: Dict[str, Any], *, source: Optional[str] = None, reason: Optional[str] = None) -> Dict[str, Any]:
        inst = str(raw.get("instId") or "")
        ord_id = str(raw.get("ordId") or raw.get("orderId") or "")
        ctval = self._ctval(inst)
        cs = self._contract_size(inst)
        sz_contracts = _to_num(raw.get("sz"), 0.0) or 0.0
        qty = sz_contracts * ctval
        fill_contracts = _to_num(raw.get("accFillSz"), None)
        if fill_contracts is None:
            fill_contracts = _to_num(raw.get("fillSz"), 0.0) or 0.0
        filled = fill_contracts * ctval
        side = str(raw.get("side") or "").strip().lower()
        ord_type_raw = str(raw.get("ordType") or "market").strip().lower()
        order_type = "market" if ord_type_raw == "market" else "limit"
        price_raw = _to_num(raw.get("px"), None)
        price = float(price_raw) if (price_raw is not None and price_raw > 0) else None
        avg_raw = _to_num(raw.get("avgPx"), None)
        if avg_raw is None:
            # 契约：avgPx 空用 px（无可用的 px 时为 0.0）
            avg_price = float(price_raw) if price_raw is not None else 0.0
        else:
            avg_price = float(avg_raw)
        fee = abs(_to_num(raw.get("fee"), 0.0) or 0.0)
        state_raw = str(raw.get("state") or "").strip().lower()
        status = OKX_STATE_MAP.get(state_raw, "open")
        meta = self._order_meta.get(ord_id) or {}
        reduce_raw = raw.get("reduceOnly")
        if reduce_raw is None:
            reduce_raw = raw.get("reduce_only")
        reduce_only = _to_bool(reduce_raw, False) or bool(meta.get("reduce_only"))
        pos_side_raw = str(raw.get("posSide") or "").strip().lower()
        pos_side: Optional[str] = pos_side_raw if pos_side_raw in ("long", "short") else None
        if pos_side is None:
            meta_ps = str(meta.get("position_side") or "").strip().lower()
            if meta_ps in ("long", "short"):
                pos_side = meta_ps
        if pos_side is None and reduce_only:
            pos_side = "long" if side == "sell" else "short"
        src = source if source is not None else (meta.get("source") or "manual")
        rsn = reason if reason is not None else (meta.get("reason") or "")
        client_id = str(raw.get("clOrdId") or raw.get("clientOrderId") or meta.get("client_order_id") or "")
        created = int(_to_num(raw.get("cTime"), 0.0) or 0.0)
        updated = int(_to_num(raw.get("uTime"), 0.0) or 0.0)
        if created <= 0:
            created = updated if updated > 0 else int(self.server_time_ms())
        if updated <= 0:
            updated = created
        lots = (qty / cs) if cs > 0 else qty
        return {
            "id": ord_id,
            "client_order_id": client_id,
            "symbol": inst,
            "side": side,
            "order_type": order_type,
            "qty": round(qty, 10),
            "lots": round(lots, 8),
            "price": price,
            "filled_qty": round(filled, 10),
            "avg_price": float(avg_price),
            "fee": float(fee),
            "status": status,
            "reduce_only": bool(reduce_only),
            "position_side": pos_side,
            "source": src,
            "reason": rsn,
            "created_at": created,
            "updated_at": updated,
            "simulated": False,
            "ordId": ord_id,
            "clOrdId": client_id,
            "contracts": round(sz_contracts, 10),
            "okx_state": state_raw,
            "fee_currency": str(raw.get("feeCcy") or ""),
            "pnl": _to_num(raw.get("pnl"), 0.0) or 0.0,
        }

    def _remember_seen(self, order: Dict[str, Any]) -> None:
        oid = order.get("id")
        if not oid:
            return
        with self._lock:
            self._orders_seen[str(oid)] = order
            if order.get("symbol"):
                self._order_symbol[str(oid)] = str(order["symbol"])

    def get_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        oid = str(order_id or "").strip()
        if not oid:
            raise ExchangeError("缺少订单号", code="INVALID_ORDER")
        self._ensure_auth()
        sym = symbol
        if not sym:
            with self._lock:
                sym = self._order_symbol.get(oid)
        if not sym:
            raise ExchangeError(
                "缺少 symbol 且内部缓存无该订单映射，无法查询订单",
                code="OKX_ERROR",
                details={"okx_code": "", "okx_msg": "missing symbol for order lookup", "order_id": oid},
            )
        payload = self._request("GET", "/api/v5/trade/order", params={"instId": sym, "ordId": oid}, auth=True)
        data = payload.get("data")
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise ExchangeError(
                "OKX 订单不存在", code="OKX_ERROR", details={"okx_code": "", "okx_msg": "order not found", "order_id": oid}
            )
        raw = data[0]
        order = self._map_order(raw)
        self._remember_seen(order)
        return order

    def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        self._ensure_auth()
        params: Dict[str, Any] = {"instType": "SWAP"}
        if symbol:
            params["instId"] = symbol
        payload = self._request("GET", "/api/v5/trade/orders-pending", params=params, auth=True)
        data = payload.get("data")
        rows = data if isinstance(data, list) else []
        out: List[Dict[str, Any]] = []
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            order = self._map_order(raw)
            if not order.get("id"):
                continue
            out.append(order)
            self._remember_seen(order)
        out.sort(key=lambda item: (item.get("created_at") or 0, item.get("id") or ""))
        return out

    def get_recent_orders(self, limit: int = 50, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """可选扩展：``GET /trade/orders-history``（最近 7 天，新→旧），与 Paper 同名方法对应。"""
        try:
            lim = int(limit)
        except (TypeError, ValueError):
            lim = 50
        if lim <= 0:
            return []
        lim = min(lim, 100)
        self._ensure_auth()
        params: Dict[str, Any] = {"instType": "SWAP", "limit": lim}
        if symbol:
            params["instId"] = symbol
        payload = self._request("GET", "/api/v5/trade/orders-history", params=params, auth=True)
        data = payload.get("data")
        rows = data if isinstance(data, list) else []
        out: List[Dict[str, Any]] = []
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            order = self._map_order(raw)
            if not order.get("id"):
                continue
            out.append(order)
            self._remember_seen(order)
        out.sort(key=lambda item: (item.get("created_at") or 0, item.get("id") or ""))
        return list(reversed(out))[:lim]

    def place_order(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """提交订单（POST /trade/order）；不自动重试。

        * 数量：qty(base) → contracts=qty/ctVal，按 lotSz 向下取整，校验 >= minSz。
        * 限价：按 tickSz 规范化为字符串；市价不上送 px。
        * reduce_only：仅加 ``reduceOnly: true``（net 模式不传 posSide）。
        * 成功返回统一 Order（``id`` = ordId，另含 ``ordId``）；默认会再 GET 一次订单以
          补全成交状态；若补全失败则返回基于回执的 open 单（绝不把已提交订单当失败）。
        """
        if not isinstance(request, dict):
            raise ExchangeError("下单请求格式错误", code="INVALID_ORDER")
        symbol = str(request.get("symbol") or "").strip()
        if not symbol:
            raise ExchangeError("缺少 symbol", code="INVALID_ORDER")
        # 防御：目录中非可交易品种（SPOT / FUTURES / 反向永续）仅提供行情，禁止下单
        _meta = self._symbol_meta(symbol)
        if _meta and _meta.get("tradable", True) is False:
            raise ExchangeError(
                "该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）",
                code="INSTRUMENT_NOT_TRADABLE",
                details={"symbol": symbol, "inst_type": _meta.get("inst_type")},
            )
        side = str(request.get("side") or "").strip().lower()
        if side not in ("buy", "sell"):
            raise ExchangeError("side 必须为 buy 或 sell", code="INVALID_ORDER", details={"side": request.get("side")})
        order_type = str(request.get("order_type") or request.get("type") or "market").strip().lower()
        if order_type not in ("market", "limit"):
            raise ExchangeError(
                "order_type 必须为 market 或 limit", code="INVALID_ORDER", details={"order_type": order_type}
            )
        reduce_only = _to_bool(request.get("reduce_only", request.get("reduceOnly", False)), False)
        raw_ps = request.get("position_side", request.get("posSide"))
        position_side: Optional[str] = None
        if raw_ps is not None:
            text = str(raw_ps).strip().lower()
            if text in ("long", "short"):
                position_side = text
            elif text in ("", "none", "null", "net"):
                position_side = None
            else:
                raise ExchangeError("position_side 必须为 long / short / null", code="INVALID_ORDER")
        if reduce_only and position_side is not None:
            expected_side = "sell" if position_side == "long" else "buy"
            if side != expected_side:
                raise ExchangeError(
                    "reduce_only 订单方向与 position_side 不一致",
                    code="INVALID_ORDER",
                    details={"side": side, "position_side": position_side},
                )

        # 私有准备：凭证、持仓模式（net / long_short 自动识别）、合约规格
        self._ensure_auth()
        self._ensure_account_mode()
        hedge = self.pos_mode == "long_short"
        if hedge:
            # long_short（双向持仓）模式：OKX 要求每一单都显式传 posSide=long/short，
            # 且不接受 reduceOnly（由 side+posSide 共同决定开/平方向）。
            # 若调用方未显式给出 position_side，则按 side + reduce_only 推导：
            #   非平仓 buy→long / sell→short；平仓 sell→long（平多）/ buy→short（平空）。
            if position_side is None:
                if reduce_only:
                    position_side = "long" if side == "sell" else "short"
                else:
                    position_side = "long" if side == "buy" else "short"
            expected_side = (
                ("sell" if position_side == "long" else "buy")
                if reduce_only
                else ("buy" if position_side == "long" else "sell")
            )
            if side != expected_side:
                raise ExchangeError(
                    "下单方向与 position_side 不一致（%s）" % ("平仓" if reduce_only else "开仓"),
                    code="INVALID_ORDER",
                    details={"side": side, "position_side": position_side, "reduce_only": reduce_only, "pos_mode": self.pos_mode},
                )
        specs = self._ensure_instruments()
        spec = specs.get(symbol)
        if spec is None:
            raise ExchangeError(
                f"OKX 未找到合约规格: {symbol}", code="INSTRUMENT_NOT_FOUND", details={"symbol": symbol}
            )
        ctval = float(spec["ctVal"])
        lot_sz = float(spec["lotSz"])
        min_sz = float(spec["minSz"])
        tick_sz = float(spec["tickSz"])
        cs = self._contract_size(symbol)

        # ---- 数量（base → 张 → lotSz 向下）
        qty_base = _to_num(request.get("qty"), None)
        if qty_base is None:
            lots_in = _to_num(request.get("lots"), None)
            if lots_in is not None:
                qty_base = lots_in * cs
        if qty_base is None or not math.isfinite(qty_base) or qty_base <= 0:
            raise ExchangeError(
                "下单数量必须为正数（qty，base 币）", code="INVALID_QUANTITY", details={"qty": request.get("qty")}
            )
        raw_contracts = qty_base / ctval
        contracts = round_to_step(raw_contracts, lot_sz, "down")
        if contracts is not None:
            contracts = round(float(contracts), decimals_for_step(lot_sz) + 2)
        if contracts is None or contracts <= 0:
            raise ExchangeError(
                f"下单数量不足 1 张（{symbol}: ctVal={ctval}, lotSz={lot_sz}, minSz={min_sz}）",
                code="INVALID_QUANTITY",
                details={"qty": qty_base, "ctVal": ctval, "lotSz": lot_sz, "minSz": min_sz, "raw_contracts": raw_contracts},
            )
        if contracts + 1e-9 < min_sz:
            raise ExchangeError(
                f"下单张数 {contracts:g} 低于最小下单张数 {min_sz:g}（{symbol}）",
                code="INVALID_QUANTITY",
                details={"qty": qty_base, "contracts": contracts, "ctVal": ctval, "minSz": min_sz, "lotSz": lot_sz},
            )
        sz_str = _fmt_decimal(contracts, decimals_for_step(lot_sz) + 2)

        # ---- 价格（限价按 tickSz 规范化；市价不上送）
        px_norm: Optional[float] = None
        px_str: Optional[str] = None
        if order_type == "limit":
            raw_px = _to_num(request.get("price", request.get("px")), None)
            if raw_px is None or not math.isfinite(raw_px) or raw_px <= 0:
                raise ExchangeError(
                    "限价单必须提供大于 0 的价格", code="INVALID_PRICE", details={"price": request.get("price")}
                )
            px_norm = round_to_step(raw_px, tick_sz, "nearest")
            if px_norm is None or px_norm <= 0:
                raise ExchangeError(
                    "限价按 tickSz 取整后无效（价格为 0）",
                    code="INVALID_PRICE",
                    details={"price": raw_px, "tickSz": tick_sz},
                )
            px_norm = round(float(px_norm), decimals_for_step(tick_sz) + 2)
            px_str = _fmt_decimal(px_norm, decimals_for_step(tick_sz) + 2)

        clordid = _normalize_clordid(
            request.get("client_order_id") or request.get("clOrdId") or request.get("clientOrderId")
        )
        source = str(request.get("source") or "manual")
        reason = str(request.get("reason") or "")

        payload: Dict[str, Any] = {
            "instId": symbol,
            "tdMode": self.td_mode,
            "side": side,
            "ordType": order_type,
            "sz": sz_str,
        }
        if order_type == "limit":
            payload["px"] = px_str
        if hedge:
            # 双向持仓：必传 posSide；不上送 reduceOnly（OKX long/short 模式不接受该字段）
            payload["posSide"] = position_side
        elif reduce_only:
            payload["reduceOnly"] = True
        if clordid:
            payload["clOrdId"] = clordid

        resp = self._request("POST", "/api/v5/trade/order", body=payload, auth=True)
        data = resp.get("data")
        row: Dict[str, Any] = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        s_code_raw = row.get("sCode")
        s_code = str(s_code_raw) if s_code_raw is not None else "0"
        if s_code != "0":
            raise self._mapped_error(s_code, str(row.get("sMsg") or resp.get("msg") or ""), 200)
        ord_id = str(row.get("ordId") or "")
        if not ord_id:
            raise ExchangeError(
                "OKX 下单响应缺少 ordId", code="OKX_ERROR", details={"okx_code": s_code, "okx_msg": str(row.get("sMsg") or "")}
            )
        effective_client_id = str(row.get("clOrdId") or clordid or "")
        now = int(self.server_time_ms())
        meta = {
            "symbol": symbol,
            "source": source,
            "reason": reason,
            "client_order_id": effective_client_id,
            "reduce_only": reduce_only,
            "position_side": position_side,
        }
        with self._lock:
            self._order_meta[ord_id] = meta
            self._order_symbol[ord_id] = symbol

        base_qty = round(contracts * ctval, 10)
        ack_pos_side: Optional[str] = None
        if hedge:
            ack_pos_side = position_side
        elif reduce_only:
            ack_pos_side = position_side if position_side is not None else ("long" if side == "sell" else "short")
        ack: Dict[str, Any] = {
            "id": ord_id,
            "client_order_id": effective_client_id,
            "symbol": symbol,
            "side": side,
            "order_type": order_type,
            "qty": base_qty,
            "lots": round(base_qty / cs, 8) if cs > 0 else base_qty,
            "price": float(px_norm) if px_norm is not None else None,
            "filled_qty": 0.0,
            "avg_price": float(px_norm) if px_norm is not None else 0.0,
            "fee": 0.0,
            "status": "open",
            "reduce_only": reduce_only,
            "position_side": ack_pos_side,
            "source": source,
            "reason": reason,
            "created_at": now,
            "updated_at": now,
            "simulated": False,
            "ordId": ord_id,
            "clOrdId": effective_client_id,
            "contracts": round(contracts, 10),
            "okx_state": "live",
            "fee_currency": "",
            "pnl": 0.0,
        }
        self._log(
            "info",
            "OKX 下单已受理",
            {
                "order_id": ord_id,
                "symbol": symbol,
                "side": side,
                "order_type": order_type,
                "contracts": contracts,
                "reduce_only": reduce_only,
                "position_side": position_side,
                "pos_mode": self.pos_mode,
            },
            category="orders",
        )
        # 尽量补全成交状态；补全失败不影响"下单已受理"这一事实，返回 ack 的 open 单。
        if self._confirm_on_place:
            try:
                return self.get_order(ord_id, symbol)
            except Exception:
                self._log(
                    "warning",
                    "OKX 下单后查询订单失败，返回下单回执（未重试下单）",
                    {"order_id": ord_id, "symbol": symbol},
                    category="orders",
                )
        return ack

    def cancel_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        """撤单（POST /trade/cancel-order）；成功后查单返回最新订单（可能已是 filled/canceled）。"""
        oid = str(order_id or "").strip()
        if not oid:
            raise ExchangeError("缺少订单号", code="INVALID_ORDER")
        self._ensure_auth()
        sym = symbol
        if not sym:
            with self._lock:
                sym = self._order_symbol.get(oid)
        if not sym:
            raise ExchangeError(
                "缺少 symbol 且内部缓存无该订单映射，无法撤单",
                code="OKX_ERROR",
                details={"okx_code": "", "okx_msg": "missing symbol for order cancel", "order_id": oid},
            )
        payload = {"instId": sym, "ordId": oid}
        resp = self._request("POST", "/api/v5/trade/cancel-order", body=payload, auth=True)
        data = resp.get("data")
        row: Dict[str, Any] = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        s_code_raw = row.get("sCode")
        s_code = str(s_code_raw) if s_code_raw is not None else "0"
        if s_code != "0":
            raise self._mapped_error(s_code, str(row.get("sMsg") or resp.get("msg") or ""), 200)
        with self._lock:
            self._order_symbol.setdefault(oid, str(sym))
        self._log("info", "OKX 撤单请求已受理", {"order_id": oid, "symbol": sym}, category="orders")
        try:
            return self.get_order(oid, str(sym))
        except Exception:
            # 撤单成功后查单失败：返回缓存/最小化的 canceled 对象（不把成功撤单报成失败）
            now = int(self.server_time_ms())
            with self._lock:
                cached = self._orders_seen.get(oid)
            if cached is not None:
                fallback = dict(cached)
                fallback["status"] = "canceled"
                fallback["updated_at"] = now
                fallback["okx_state"] = "canceled"
                return fallback
            return {
                "id": oid,
                "client_order_id": "",
                "symbol": str(sym),
                "side": "",
                "order_type": "",
                "qty": 0.0,
                "lots": 0.0,
                "price": None,
                "filled_qty": 0.0,
                "avg_price": 0.0,
                "fee": 0.0,
                "status": "canceled",
                "reduce_only": False,
                "position_side": None,
                "source": "manual",
                "reason": "",
                "created_at": now,
                "updated_at": now,
                "simulated": False,
                "ordId": oid,
                "clOrdId": "",
                "contracts": 0.0,
                "okx_state": "canceled",
            }

    # ================================================================ 元信息
    def _network_proxy_info(self) -> Dict[str, Any]:
        """当前传输层的网络代理摘要（仅脱敏端点与来源，不含任何口令/请求头）。"""
        getter = getattr(self._transport, "proxy_info", None)
        if callable(getter):
            try:
                info = getter() or {}
                return {
                    "display": info.get("display") or ("direct" if info.get("direct") else ""),
                    "source": info.get("source") or "",
                    "direct": bool(info.get("direct")),
                    "route": info.get("route") or info.get("display") or ("direct" if info.get("direct") else ""),
                    "healthy": info.get("healthy"),
                    "latency_ms": info.get("latency_ms"),
                    "error_count": info.get("error_count"),
                    "refresh_age_sec": info.get("refresh_age_sec"),
                }
            except Exception:
                pass
        return {"display": "", "source": "custom-transport", "direct": None}

    def health(self) -> Dict[str, Any]:
        with self._lock:
            out = super().health()
            ws = self._ws.status() if self._ws is not None else {
                "available": websockets_available(),
                "enabled": False,
                "connected": False,
            }
            try:
                creds = self.credential_status()
            except Exception:
                creds = {"environment": self.environment, "credentials": [], "present": False}
            out.update(
                {
                    "environment": self.environment,
                    "is_real_money": self.is_real_money,
                    "endpoint": self.rest_base,
                    "api_region": self.api_region,
                    "td_mode": self.td_mode,
                    "pos_mode": self.pos_mode,
                    "account_pos_mode": self.account_pos_mode,
                    "hedge_mode": self.pos_mode == "long_short",
                    "proxy": self._network_proxy_info().get("display"),
                    "proxy_source": self._network_proxy_info().get("source"),
                    "clock_mode": "real",
                    "server_time_ms": int(self.server_time_ms()),
                    "time_offset_ms": self._time_offset_ms,
                    "time_sync": {
                        **dict(self._time_sync_status),
                        "samples": len(self._time_samples),
                        "last_sync_age_sec": round(max(0.0, time.monotonic() - self._time_synced_at), 3) if self._time_synced_at else None,
                        "interval_sec": self._time_sync_interval_sec,
                        "offset_threshold_ms": self._time_offset_threshold_ms,
                        "recv_window_ms": self.recv_window_ms,
                    },
                    "instruments_cached": len(self._instruments),
                    "leverages_cached": len(self._leverages_cache),
                    "leverage_updated_at_ms": int(self._leverages_at_ms or 0),
                    "leverage_errors": len(self.last_leverage_errors),
                    "pos_mode_checked": self._pos_mode_checked,
                    "websocket": ws,
                    "credentials": creds,
                    "network": self.network_metrics(),
                    "last_latency_ms": self.last_latency_ms,
                    "last_latency_at_ms": self.last_latency_at_ms,
                    "last_latency_ok": self.last_latency_ok,
                }
            )
            return out
