"""OKX API v5 网络/传输层（自 ``okx.py`` 拆分而来）。

本模块不导入 ``okx.py``，只依赖标准库、``.base`` 异常与 ``..utils.now_ms``。包含：
* 端点解析（区域 REST/WS 端点、旧 8443 端口兼容规范化）；
* 时间戳与请求签名（``build_iso_timestamp`` / ``build_sign``）；
* 响应封装（``HttpResponse`` / ``_normalize_response`` / ``_to_text``）；
* 代理路由（配置/环境变量/Windows 系统代理/本机探测/直连）与健康竞速；
* 绝对 deadline 连接、连接池、限速令牌桶、网络指标与 ``UrllibTransport``。

``okx.py`` 会回导本模块的全部名字以保持既有导入与 monkeypatch 兼容。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .base import ExchangeError
from ..utils import now_ms

__all__ = [
    "OKX_REST_DEFAULT",
    "OKX_REGION_API_DOMAINS",
    "OKX_REGION_WS_DOMAINS",
    "DEFAULT_LOCAL_PROXY_PORTS",
    "HttpResponse",
    "UrllibTransport",
    "build_iso_timestamp",
    "build_sign",
    "resolve_okx_endpoints",
    "resolve_proxy",
    "resolve_proxy_candidates",
    "_normalize_okx_ws_url",
    "_to_text",
    "_normalize_response",
    "_parse_proxy_value",
    "_host_in_no_proxy",
    "_env_proxy",
    "_system_proxy",
    "_probe_local_proxy_port",
    "_probe_local_proxies",
    "_probe_local_proxy",
    "_direct_route",
    "_dedupe_routes",
    "_percentile",
    "_NetworkMetrics",
    "_TokenBucket",
    "_DeadlineHTTPConnection",
    "_DeadlineHTTPSConnection",
]


OKX_REST_DEFAULT = "https://openapi.okx.com"
# OKX 官方区域域名：美国/澳大利亚注册账户使用 us.okx.com，欧盟账户使用 eea.okx.com。
# WebSocket 8443 已于 2026-10-31（公网）/2026-11-16（Colo）下线，统一使用 443。
OKX_REGION_API_DOMAINS: Dict[str, str] = {
    "global": "openapi.okx.com",
    "us": "us.okx.com",
    "eea": "eea.okx.com",
}
OKX_REGION_WS_DOMAINS: Dict[str, Dict[str, str]] = {
    "global": {"demo": "wspap.okx.com", "live": "ws.okx.com"},
    "us": {"demo": "wsuspap.okx.com", "live": "wsus.okx.com"},
    "eea": {"demo": "wseeapap.okx.com", "live": "wseea.okx.com"},
}


def _normalize_okx_ws_url(url: Any, default: str) -> str:
    """兼容旧配置：移除已下线的 8443 端口；保留路径/查询参数。"""
    text = str(url or "").strip()
    if not text:
        return default
    try:
        parts = urllib.parse.urlsplit(text)
        host = parts.hostname or ""
        if not host:
            return default
        port = parts.port
        netloc = host if port in (None, 443, 8443) else "%s:%d" % (host, port)
        path = parts.path or ("/ws/v5/private" if "private" in default else "/ws/v5/public")
        return urllib.parse.urlunsplit((parts.scheme or "wss", netloc, path, parts.query, ""))
    except Exception:
        return default


def resolve_okx_endpoints(cfg: Optional[Dict[str, Any]], env: str) -> Dict[str, str]:
    """按注册地区解析 REST/WS 端点（显式覆盖 > 区域配置 > 旧 endpoints 兼容 > 官方默认）。"""
    cfg = cfg if isinstance(cfg, dict) else {}
    env = str(env or "demo").lower()
    raw_region = str(cfg.get("api_region") or "global").strip().lower()
    aliases = {"default": "global", "auto": "global", "global": "global", "us": "us", "eea": "eea"}
    region = aliases.get(raw_region)
    if region is None:
        raise ExchangeError(
            "OKX api_region 仅支持 global / us / eea（按账户注册地区选择）",
            code="INVALID_CONFIG", details={"api_region": raw_region},
        )
    region_eps = cfg.get("region_endpoints") if isinstance(cfg.get("region_endpoints"), dict) else {}
    ep = region_eps.get(region) if isinstance(region_eps.get(region), dict) else {}
    ep = ep.get(env) if isinstance(ep.get(env), dict) else {}
    endpoints = cfg.get("endpoints") if isinstance(cfg.get("endpoints"), dict) else {}
    legacy = endpoints.get(env) if isinstance(endpoints.get(env), dict) else {}
    api_host = OKX_REGION_API_DOMAINS[region]
    ws_host = OKX_REGION_WS_DOMAINS[region][env]
    default_rest = "https://" + api_host
    default_public = "wss://%s/ws/v5/public" % ws_host
    default_private = "wss://%s/ws/v5/private" % ws_host
    # 非 global 区域不能意外回退到 global 旧端点；global 保留旧 endpoints 兼容。
    legacy_rest = legacy.get("rest") if region == "global" else None
    legacy_public = legacy.get("ws_public") if region == "global" else None
    legacy_private = legacy.get("ws_private") if region == "global" else None
    rest = str(cfg.get("rest") or cfg.get("base_url") or ep.get("rest") or legacy_rest or default_rest).rstrip("/")
    ws_public = _normalize_okx_ws_url(cfg.get("ws_public") or ep.get("ws_public") or legacy_public, default_public)
    ws_private = _normalize_okx_ws_url(cfg.get("ws_private") or ep.get("ws_private") or legacy_private, default_private)
    return {"region": region, "rest": rest, "ws_public": ws_public, "ws_private": ws_private}


def build_iso_timestamp(ms: Optional[int] = None) -> str:
    """UTC 毫秒 → ``YYYY-MM-DDTHH:MM:SS.mmmZ``（OKX 要求的 ISO8601 毫秒精度）。"""
    value = int(ms) if ms is not None else int(now_ms())
    dt = datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def build_sign(timestamp: str, method: str, request_path: str, body: Any, secret: str) -> str:
    """OKX v5 签名：Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + body))。"""
    if body is None:
        body_text = ""
    elif isinstance(body, (bytes, bytearray)):
        body_text = bytes(body).decode("utf-8")
    elif isinstance(body, str):
        body_text = body
    else:
        body_text = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    prehash = f"{timestamp}{str(method).upper()}{request_path}{body_text}"
    digest = hmac.new(str(secret).encode("utf-8"), prehash.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", "replace")
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, ensure_ascii=False)
        except Exception:
            return str(value)
    return str(value)


class HttpResponse:
    """transport 返回的轻量响应对象。"""

    __slots__ = ("status", "headers", "text")

    def __init__(self, status: int = 200, headers: Optional[Dict[str, str]] = None, text: Any = "") -> None:
        self.status = int(status)
        self.headers = dict(headers or {})
        self.text = _to_text(text)

    def __repr__(self) -> str:  # pragma: no cover
        return f"HttpResponse(status={self.status}, bytes={len(self.text)})"


def _normalize_response(resp: Any) -> Tuple[int, str]:
    """把注入 transport 的任意返回形式统一成 (status, text)。"""
    if resp is None:
        return 200, ""
    if isinstance(resp, HttpResponse):
        return int(resp.status), resp.text
    if isinstance(resp, tuple):
        if len(resp) == 0:
            return 200, ""
        if len(resp) == 1:
            return 200, _to_text(resp[0])
        if len(resp) == 2:
            return int(resp[0] or 200), _to_text(resp[1])
        return int(resp[0] or 200), _to_text(resp[2])
    if isinstance(resp, dict):
        status = resp.get("status", resp.get("status_code", 200))
        text = resp.get("text", resp.get("body", ""))
        return int(status or 200), _to_text(text)
    status = getattr(resp, "status", None)
    if status is None:
        status = getattr(resp, "status_code", 200)
    text = getattr(resp, "text", None)
    if text is None:
        text = getattr(resp, "body", "")
    return int(status or 200), _to_text(text)


# ---------------------------------------------------------------- 网络代理与连接复用
DEFAULT_LOCAL_PROXY_PORTS: Tuple[int, ...] = (7897, 7890, 7891, 7899, 10809, 20171, 8080, 8888, 1080)


def _parse_proxy_value(value: Any) -> Optional[Dict[str, Any]]:
    """解析 ``http://host:port`` / ``host:port`` 代理（仅 HTTP CONNECT；可含 user:pass）。"""
    if isinstance(value, dict):
        value = value.get("https") or value.get("http") or value.get("url") or ""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if "://" not in text:
        text = "http://" + text
    try:
        parts = urllib.parse.urlsplit(text)
    except Exception:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    host = parts.hostname
    if not host:
        return None
    try:
        port = int(parts.port or 80)
    except Exception:
        return None
    user = urllib.parse.unquote(parts.username or "")
    pwd = urllib.parse.unquote(parts.password or "")
    return {
        "host": host,
        "port": port,
        "username": user,
        "password": pwd,
        "display": "%s:%s" % (host, port),
        "source": "config",
    }


def _host_in_no_proxy(host: str, no_proxy: Any) -> bool:
    host = str(host or "").strip().lower()
    if not host:
        return False
    for raw in str(no_proxy or "").split(","):
        item = raw.strip().lower()
        if not item:
            continue
        if item == "*":
            return True
        item = item.split(":")[0].lstrip(".")
        if item and (host == item or host.endswith("." + item)):
            return True
    return False


def _env_proxy(host: str) -> Optional[Dict[str, Any]]:
    no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    if _host_in_no_proxy(host, no_proxy):
        return {"direct": True, "source": "no_proxy", "display": "direct (NO_PROXY)"}
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy"):
        raw = (os.environ.get(key) or "").strip()
        if not raw:
            continue
        if raw.lower().startswith("socks"):
            # 标准库无 SOCKS 客户端；忽略并继续尝试其它代理来源
            continue
        p = _parse_proxy_value(raw)
        if p:
            p["source"] = "env:" + key
            return p
    return None


def _system_proxy(host: str) -> Optional[Dict[str, Any]]:
    """读取 Windows 系统代理（HKCU Internet Settings）；失败/非 Windows 返回 None。"""
    try:
        import winreg  # type: ignore

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as key:
            try:
                enabled = int(winreg.QueryValueEx(key, "ProxyEnable")[0])
            except Exception:
                enabled = 0
            if not enabled:
                return None
            try:
                server = str(winreg.QueryValueEx(key, "ProxyServer")[0] or "")
            except Exception:
                server = ""
            try:
                override = str(winreg.QueryValueEx(key, "ProxyOverride")[0] or "")
            except Exception:
                override = ""
    except Exception:
        return None
    if not server.strip():
        return None
    if _host_in_no_proxy(host, override.replace(";", ",")):
        return {"direct": True, "source": "system-bypass", "display": "direct (system bypass)"}
    raw = server.strip()
    if "=" in raw:
        table: Dict[str, str] = {}
        for item in raw.split(";"):
            if "=" in item:
                k, v = item.split("=", 1)
                table[k.strip().lower()] = v.strip()
        raw = table.get("https") or table.get("http") or ""
    p = _parse_proxy_value(raw)
    if p:
        p["source"] = "system"
    return p


def _probe_local_proxy_port(host: str, port: int, timeout: float) -> bool:
    """探测单个回环 HTTP CONNECT 端口；不把 SOCKS/纯 TCP 服务误判为 HTTP 代理。"""
    sock: Optional[socket.socket] = None
    try:
        sock = socket.create_connection(("127.0.0.1", int(port)), timeout=max(0.01, float(timeout)))
        sock.settimeout(max(0.01, float(timeout)))
        req = (
            "CONNECT %s:443 HTTP/1.1\r\nHost: %s:443\r\nProxy-Connection: keep-alive\r\n\r\n"
            % (host, host)
        ).encode("ascii", "ignore")
        sock.sendall(req)
        data = sock.recv(128)
        first = data.split(b"\r\n", 1)[0] if data else b""
        return b" 200" in first
    except Exception:
        return False
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def _probe_local_proxies(
    host: str = "openapi.okx.com",
    ports: Tuple[int, ...] = DEFAULT_LOCAL_PROXY_PORTS,
    timeout: float = 0.18,
    budget: float = 0.45,
) -> List[int]:
    """并行探测本机代理端口，并用一个总预算约束等待时间。

    旧实现逐个探测 9 个端口，最坏需要约 1.6s；这里所有端口同时开始，主线程最多
    等待 ``budget`` 秒。单个 socket 仍受 ``timeout`` 约束，超时后由 daemon 线程自行收尾。
    """
    values: List[int] = []
    for raw in ports or ():
        try:
            value = int(raw)
        except (TypeError, ValueError):
            continue
        if 0 < value < 65536 and value not in values:
            values.append(value)
    if not values:
        return []
    deadline = time.monotonic() + max(0.02, float(budget or 0.45))
    found: List[int] = []
    lock = threading.Lock()

    def _one(port: int) -> None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        if _probe_local_proxy_port(host, port, min(max(0.01, float(timeout or 0.18)), remaining)):
            with lock:
                found.append(port)

    threads = [threading.Thread(target=_one, args=(port,), name="tradingflow-proxy-probe-%d" % port, daemon=True) for port in values]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    order = {port: idx for idx, port in enumerate(values)}
    return sorted(found, key=lambda port: order.get(port, 0))


def _probe_local_proxy(host: str = "openapi.okx.com", ports: Tuple[int, ...] = DEFAULT_LOCAL_PROXY_PORTS, timeout: float = 0.18) -> Optional[int]:
    """兼容旧接口：返回第一个可用的本机 HTTP CONNECT 代理端口。"""
    found = _probe_local_proxies(host, ports, timeout=timeout, budget=max(0.05, float(timeout or 0.18) * 2.0))
    return int(found[0]) if found else None


def _direct_route(source: str = "direct", display: str = "direct") -> Dict[str, Any]:
    return {"direct": True, "source": source, "display": display}


def _dedupe_routes(routes: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for route in routes:
        if route.get("direct"):
            key = ("direct",)
        else:
            key = ("proxy", str(route.get("host") or ""), int(route.get("port") or 0))
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(route))
    return out


def resolve_proxy_candidates(
    setting: Any = "auto",
    target_host: str = "openapi.okx.com",
    *,
    local_ports: Tuple[int, ...] = DEFAULT_LOCAL_PROXY_PORTS,
    probe_budget: float = 0.45,
) -> List[Dict[str, Any]]:
    """返回兼容优先级的全部候选路由（供 auto 模式做直连/代理健康竞速）。

    显式 direct/off 或显式代理保持确定性；``auto`` 依次收集环境变量、系统代理、
    本机可用 HTTP CONNECT 端口，最后追加直连。``NO_PROXY``/系统 bypass 只返回直连。
    """
    host = str(target_host or "openapi.okx.com").strip().lower()
    text = str(setting if setting is not None else "auto").strip()
    low = text.lower()
    if low in ("direct", "off", "none", "false", "disabled"):
        return [_direct_route("config-direct")]
    if low and low != "auto":
        proxy = _parse_proxy_value(text)
        return [proxy or _direct_route("config-invalid")]
    env_route = _env_proxy(host)
    if env_route is not None and env_route.get("direct"):
        return [env_route]
    system_route = _system_proxy(host)
    routes: List[Dict[str, Any]] = []
    if env_route is not None:
        routes.append(env_route)
    if system_route is not None:
        if system_route.get("direct"):
            if env_route is None:
                return [system_route]
            return _dedupe_routes([env_route, system_route])
        routes.append(system_route)
    for port in _probe_local_proxies(host, tuple(local_ports or ()), budget=probe_budget):
        routes.append(
            {
                "host": "127.0.0.1",
                "port": int(port),
                "username": "",
                "password": "",
                "display": "127.0.0.1:%d" % int(port),
                "source": "local-auto",
            }
        )
    routes.append(_direct_route())
    return _dedupe_routes(routes)


def resolve_proxy(setting: Any = "auto", target_host: str = "openapi.okx.com", *, local_ports: Tuple[int, ...] = DEFAULT_LOCAL_PROXY_PORTS) -> Dict[str, Any]:
    """解析代理设置：显式配置 → 环境变量 → Windows 系统代理 → 本机常见 HTTP 代理 → 直连。

    * ``auto``（默认）：兼容代理环境与非代理环境；无可用代理时直连。
    * ``direct``/``off``/``none``：强制直连（用于不希望走代理的场景）。
    * ``http://host:port``：显式 HTTP CONNECT 代理（Clash mixed / v2ray HTTP 入站等）。
    不支持 SOCKS5（标准库无 SOCKS 客户端）；遇到 socks 值会跳过并继续探测。
    """
    candidates = resolve_proxy_candidates(setting, target_host, local_ports=local_ports)
    return dict(candidates[0]) if candidates else _direct_route()


def _percentile(values: Iterable[float], quantile: float) -> Optional[float]:
    ordered = sorted(float(v) for v in values)
    if not ordered:
        return None
    if len(ordered) == 1:
        return round(ordered[0], 3)
    pos = max(0.0, min(1.0, float(quantile))) * (len(ordered) - 1)
    lo = int(pos)
    hi = min(len(ordered) - 1, lo + 1)
    value = ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)
    return round(value, 3)


class _NetworkMetrics:
    """线程安全、有界滑动窗口；只保存数值/分类，绝不保存 URL、请求头或凭证。"""

    def __init__(self, window_size: int = 512) -> None:
        self.window_size = max(16, int(window_size or 512))
        self._samples: deque = deque(maxlen=self.window_size)
        self._by_endpoint: Dict[str, deque] = {}
        self._lock = threading.RLock()
        self._counters: Dict[str, int] = {
            "requests": 0,
            "errors": 0,
            "retries": 0,
            "pool_hits": 0,
            "pool_misses": 0,
            "new_connections": 0,
            "reused_connections": 0,
            "closed_connections": 0,
        }

    def record(
        self,
        *,
        endpoint_class: str,
        total_ms: float,
        route: str = "",
        source: str = "",
        dns_ms: float = 0.0,
        connect_ms: float = 0.0,
        tls_ms: float = 0.0,
        ttfb_ms: float = 0.0,
        pool_hit: bool = False,
        reused: bool = False,
        new: bool = False,
        closed: bool = False,
        http_code: Optional[int] = None,
        ok: bool = True,
        error_type: str = "",
        retry: bool = False,
    ) -> None:
        sample = {
            "endpoint_class": str(endpoint_class or "unknown"),
            "route": str(route or ""),
            "source": str(source or ""),
            "dns_ms": round(max(0.0, float(dns_ms or 0.0)), 3),
            "connect_ms": round(max(0.0, float(connect_ms or 0.0)), 3),
            "tls_ms": round(max(0.0, float(tls_ms or 0.0)), 3),
            "ttfb_ms": round(max(0.0, float(ttfb_ms or 0.0)), 3),
            "total_ms": round(max(0.0, float(total_ms or 0.0)), 3),
            "pool_hit": bool(pool_hit),
            "reused": bool(reused),
            "new": bool(new),
            "closed": bool(closed),
            "http_code": int(http_code) if http_code is not None else None,
            "ok": bool(ok),
            "error_type": str(error_type or ""),
        }
        with self._lock:
            self._samples.append(sample)
            self._by_endpoint.setdefault(sample["endpoint_class"], deque(maxlen=self.window_size)).append(sample)
            self._counters["requests"] += 1
            self._counters["errors"] += int(not sample["ok"])
            self._counters["retries"] += int(retry)
            self._counters["pool_hits"] += int(sample["pool_hit"])
            self._counters["pool_misses"] += int(not sample["pool_hit"])
            self._counters["new_connections"] += int(sample["new"])
            self._counters["reused_connections"] += int(sample["reused"])
            self._counters["closed_connections"] += int(sample["closed"])

    def increment(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self._counters[str(name)] = self._counters.get(str(name), 0) + int(amount)

    @staticmethod
    def _summary(samples: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        rows = list(samples)
        totals = [float(row.get("total_ms") or 0.0) for row in rows]
        routes: Dict[str, int] = {}
        for row in rows:
            key = str(row.get("route") or "")
            routes[key] = routes.get(key, 0) + 1
        return {
            "sample_count": len(rows),
            "p50_ms": _percentile(totals, 0.50),
            "p95_ms": _percentile(totals, 0.95),
            "avg_ms": round(sum(totals) / len(totals), 3) if totals else None,
            "max_ms": round(max(totals), 3) if totals else None,
            "error_count": sum(not bool(row.get("ok")) for row in rows),
            "routes": routes,
            "last": dict(rows[-1]) if rows else None,
        }

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            out = self._summary(self._samples)
            out.update(
                {
                    "window_size": self.window_size,
                    "counters": dict(self._counters),
                    "by_endpoint": {name: self._summary(rows) for name, rows in self._by_endpoint.items()},
                }
            )
            return out


class _TokenBucket:
    """单调时钟令牌桶；容量默认一个窗口的配额，等待时间计入请求总 deadline。"""

    def __init__(self, rate: int, window_sec: float = 2.0, *, capacity: Optional[int] = None, clock: Optional[Callable[[], float]] = None) -> None:
        self.rate = max(0, int(rate or 0))
        self.window_sec = max(0.05, float(window_sec or 2.0))
        self.capacity = float(self.rate if capacity is None else max(0, int(capacity)))
        self._tokens = self.capacity
        self._updated = float(clock() if clock else time.monotonic())
        self._clock = clock or time.monotonic
        self._condition = threading.Condition()
        self.wait_count = 0
        self.total_wait_ms = 0.0

    def _refill_locked(self, now: float) -> None:
        if self.rate <= 0:
            return
        elapsed = max(0.0, now - self._updated)
        if elapsed:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.rate / self.window_sec)
            self._updated = now

    def acquire(self, timeout: Optional[float] = None) -> float:
        if self.rate <= 0:
            return 0.0
        started = self._clock()
        deadline = None if timeout is None else started + max(0.0, float(timeout))
        with self._condition:
            while True:
                now = self._clock()
                self._refill_locked(now)
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    waited = max(0.0, now - started)
                    if waited > 0:
                        self.wait_count += 1
                        self.total_wait_ms += waited * 1000.0
                    return waited
                wait = (1.0 - self._tokens) * self.window_sec / self.rate
                if deadline is not None and now + wait > deadline:
                    raise TimeoutError("OKX rate limit wait exceeded request deadline")
                self._condition.wait(timeout=wait if deadline is None else min(wait, max(0.0, deadline - now)))

    def snapshot(self) -> Dict[str, Any]:
        with self._condition:
            self._refill_locked(self._clock())
            return {
                "rate_per_window": self.rate,
                "window_sec": self.window_sec,
                "capacity": self.capacity,
                "tokens": round(self._tokens, 6),
                "wait_count": self.wait_count,
                "total_wait_ms": round(self.total_wait_ms, 3),
            }


class _DeadlineHTTPConnection(http.client.HTTPConnection):
    """带绝对 deadline 的 HTTP 连接；DNS/TCP 使用 transport 的 IPv4/缓存实现。"""

    def __init__(self, host: str, port: int, *, timeout: float, deadline: float, transport: "UrllibTransport", timings: Dict[str, float]) -> None:
        super().__init__(host, port, timeout=timeout)
        self._deadline = deadline
        self._transport = transport
        self._timings = timings
        self._create_connection = self._create_deadline_connection

    def _create_deadline_connection(self, address: Any, timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT, source_address: Any = None) -> socket.socket:
        host, port = address[0], int(address[1])
        return self._transport._create_tcp_connection(host, port, timeout, self._deadline, self._timings, source_address)

    def _sync_deadline_timeout(self) -> None:
        remaining = self._transport._remaining(self._deadline)
        self.timeout = remaining
        if self.sock is not None:
            self.sock.settimeout(remaining)

    def connect(self) -> None:
        self._sync_deadline_timeout()
        tunnel_started = time.perf_counter()
        try:
            super().connect()
        finally:
            if self._tunnel_host:
                self._timings["connect_ms"] = self._timings.get("connect_ms", 0.0) + (time.perf_counter() - tunnel_started) * 1000.0
        self._sync_deadline_timeout()


class _DeadlineHTTPSConnection(http.client.HTTPSConnection):
    """带绝对 deadline 的 HTTPS 连接；TLS 使用共享 SSLContext。"""

    def __init__(self, host: str, port: int, *, timeout: float, deadline: float, transport: "UrllibTransport", timings: Dict[str, float], context: ssl.SSLContext) -> None:
        super().__init__(host, port, timeout=timeout, context=context)
        self._deadline = deadline
        self._transport = transport
        self._timings = timings
        self._create_connection = self._create_deadline_connection

    def _create_deadline_connection(self, address: Any, timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT, source_address: Any = None) -> socket.socket:
        host, port = address[0], int(address[1])
        return self._transport._create_tcp_connection(host, port, timeout, self._deadline, self._timings, source_address)

    def _sync_deadline_timeout(self) -> None:
        remaining = self._transport._remaining(self._deadline)
        self.timeout = remaining
        if self.sock is not None:
            self.sock.settimeout(remaining)

    def connect(self) -> None:
        self._sync_deadline_timeout()
        # 先完成 TCP +（可选）HTTP CONNECT，再单独计时 TLS。
        tunnel_started = time.perf_counter()
        try:
            http.client.HTTPConnection.connect(self)
        finally:
            if self._tunnel_host:
                self._timings["connect_ms"] = self._timings.get("connect_ms", 0.0) + (time.perf_counter() - tunnel_started) * 1000.0
        self._sync_deadline_timeout()
        started = time.perf_counter()
        try:
            self.sock = self._context.wrap_socket(self.sock, server_hostname=self._tunnel_host or self.host)
        finally:
            self._timings["tls_ms"] = self._timings.get("tls_ms", 0.0) + (time.perf_counter() - started) * 1000.0
        self._sync_deadline_timeout()


class UrllibTransport:
    """默认 HTTP transport：长连接复用、auto 路由竞速、统一 deadline 与网络指标。

    * 显式配置保持确定性；``auto`` 按 env → system → local → direct 收集候选，用
      0.3–0.5s 的 TCP/TLS 健康竞速选择低延迟路由，并按近期错误率定期刷新/故障切换。
    * GET/HEAD 仅可对陈旧连接重试一次，重试共享同一绝对 deadline；POST 永远只提交一次，
      失败后不会换路由重复提交。
    * 共享 SSLContext、DNS 缓存、默认 IPv4（避免 IPv6 黑洞阻塞）、TCP_NODELAY。
    * 不记录/不打印请求头与代理口令；``proxy_info`` / ``network_metrics`` 均脱敏。
    """

    _STALE_ERRORS = (
        http.client.RemoteDisconnected,
        http.client.BadStatusLine,
        http.client.CannotSendRequest,
        BrokenPipeError,
        ConnectionResetError,
        ConnectionAbortedError,
    )

    def __init__(
        self,
        default_timeout: float = 10.0,
        proxy: Any = "auto",
        target_host: str = "openapi.okx.com",
        *,
        request_deadline_sec: Optional[float] = 1.8,
        route_race_timeout: float = 0.45,
        proxy_probe_budget: float = 0.45,
        proxy_refresh_sec: float = 60.0,
        legacy_mode: bool = False,
        route_mode: str = "auto",
        dns_cache_sec: float = 300.0,
        force_ipv4: bool = True,
        stale_get_retries: int = 1,
    ) -> None:
        self.default_timeout = float(default_timeout or 10.0)
        self.proxy_setting = proxy if proxy is not None else "auto"
        self.target_host = str(target_host or "openapi.okx.com")
        self.request_deadline_sec = None if request_deadline_sec is None else max(0.05, float(request_deadline_sec))
        self.route_race_timeout = max(0.05, float(route_race_timeout or 0.45))
        self.proxy_probe_budget = max(0.02, float(proxy_probe_budget or 0.45))
        self.proxy_refresh_sec = max(0.0, float(proxy_refresh_sec or 0.0))
        self.legacy_mode = bool(legacy_mode or str(route_mode or "auto").lower() == "legacy")
        self.dns_cache_sec = max(0.0, float(dns_cache_sec or 0.0))
        self.force_ipv4 = bool(force_ipv4)
        self.stale_get_retries = max(0, min(2, int(stale_get_retries or 0)))
        self._lock = threading.RLock()
        self._route_lock = threading.RLock()
        self._route_init_lock = threading.RLock()
        self._pool: Dict[Tuple[Any, ...], List[Tuple[Any, float]]] = {}
        self._proxy_state: Optional[Dict[str, Any]] = None
        self._route_candidates: List[Dict[str, Any]] = []
        self._route_health: Dict[str, Dict[str, Any]] = {}
        self._route_refreshed_at = 0.0
        self._max_pool_per_key = 8
        self._max_pool_total = 64
        self._metrics = _NetworkMetrics()
        self._ssl_context = ssl.create_default_context()
        self._dns_cache: Dict[Tuple[str, int], Tuple[float, List[Any]]] = {}
        self._dns_slots = threading.BoundedSemaphore(16)
        self._refresh_stop = threading.Event()
        self._refresh_thread: Optional[threading.Thread] = None
        self._start_route_refresher()

    # ---- 路由解析 / 健康检查
    @staticmethod
    def _route_key(info: Dict[str, Any]) -> str:
        if info.get("direct"):
            return "direct"
        return "%s:%d" % (str(info.get("host") or ""), int(info.get("port") or 0))

    @staticmethod
    def _remaining(deadline: float) -> float:
        remaining = float(deadline) - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("OKX request deadline exceeded")
        return remaining

    def _start_route_refresher(self) -> None:
        if self.legacy_mode or self.proxy_refresh_sec <= 0 or str(self.proxy_setting).strip().lower() != "auto":
            return
        with self._lock:
            if self._refresh_thread is not None and self._refresh_thread.is_alive():
                return
            self._refresh_stop.clear()
            thread = threading.Thread(target=self._route_refresh_loop, name="tradingflow-okx-route-refresh", daemon=True)
            self._refresh_thread = thread
            thread.start()

    def _route_refresh_loop(self) -> None:
        while not self._refresh_stop.wait(self.proxy_refresh_sec):
            try:
                self._refresh_routes(force=False)
            except Exception:
                # 刷新失败保留当前可用路由；下一次周期再试。
                continue

    def _health_check(self, info: Dict[str, Any], host: str, port: int, scheme: str, timeout: float) -> Dict[str, Any]:
        metric_started = time.perf_counter()
        deadline = time.monotonic() + max(0.01, float(timeout))
        timings: Dict[str, float] = {}
        conn: Any = None
        ok = False
        error_type = ""
        try:
            conn = self._build_connection(scheme, host, port, info, deadline, timings)
            conn.connect()
            ok = True
        except Exception as exc:
            error_type = type(exc).__name__
        finally:
            if conn is not None:
                self._discard(conn)
            self._metrics.record(
                endpoint_class="health",
                total_ms=(time.perf_counter() - metric_started) * 1000.0,
                route=self._route_key(info),
                source=str(info.get("source") or ""),
                dns_ms=timings.get("dns_ms", 0.0),
                connect_ms=timings.get("connect_ms", 0.0),
                tls_ms=timings.get("tls_ms", 0.0),
                pool_hit=False,
                new=True,
                closed=False,
                ok=ok,
                error_type=error_type,
            )
        return {"key": self._route_key(info), "ok": ok, "latency_ms": (time.perf_counter() - metric_started) * 1000.0, "error_type": error_type}

    def _race_health(self, candidates: List[Dict[str, Any]], host: str, port: int, scheme: str) -> List[Dict[str, Any]]:
        results: List[Optional[Dict[str, Any]]] = [None] * len(candidates)
        deadline = time.monotonic() + self.route_race_timeout

        def _one(idx: int, info: Dict[str, Any]) -> None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                results[idx] = {"key": self._route_key(info), "ok": False, "latency_ms": 0.0, "error_type": "TimeoutError"}
                return
            results[idx] = self._health_check(info, host, port, scheme, min(self.route_race_timeout, remaining))

        threads = [threading.Thread(target=_one, args=(idx, info), name="tradingflow-okx-route-race-%d" % idx, daemon=True) for idx, info in enumerate(candidates)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        return [row for row in results if row is not None]

    def _route_score_locked(self, key: str) -> float:
        health = self._route_health.get(key) or {}
        if not health.get("ok"):
            return float("inf")
        total = int(health.get("successes") or 0) + int(health.get("errors") or 0)
        error_rate = float(health.get("errors") or 0) / max(1, total)
        latency = float(health.get("latency_ms") or 0.0)
        return max(0.01, latency) * (1.0 + min(8.0, error_rate * 6.0))

    def _choose_route_locked(self) -> None:
        candidates = self._route_candidates
        if not candidates:
            self._proxy_state = _direct_route()
            return
        by_key = {self._route_key(info): info for info in candidates}
        current_key = self._route_key(self._proxy_state or {})
        successful = [key for key in by_key if self._route_score_locked(key) < float("inf")]
        if successful:
            best_key = min(successful, key=lambda key: self._route_score_locked(key))
            current_score = self._route_score_locked(current_key)
            best_score = self._route_score_locked(best_key)
            # 初始选择最低分；后续刷新要求明显改善（25% 滞回），避免频繁抖动。
            if current_key not in by_key or current_score >= float("inf") or best_score < current_score * 0.75:
                chosen = best_key
            else:
                chosen = current_key
        else:
            chosen = current_key if current_key in by_key else self._route_key(candidates[0])
        info = dict(by_key[chosen])
        info["route"] = chosen
        info["healthy"] = self._route_score_locked(chosen) < float("inf")
        info["candidate_count"] = len(candidates)
        self._proxy_state = info

    def _refresh_routes(self, force: bool = True) -> None:
        with self._route_init_lock:
            if self.legacy_mode:
                try:
                    self._proxy_state = resolve_proxy(self.proxy_setting, self.target_host)
                except Exception:
                    self._proxy_state = _direct_route()
                self._route_candidates = [dict(self._proxy_state or _direct_route())]
                self._route_refreshed_at = time.monotonic()
                return
            try:
                candidates = resolve_proxy_candidates(
                    self.proxy_setting,
                    self.target_host,
                    probe_budget=self.proxy_probe_budget,
                )
            except Exception:
                candidates = [_direct_route()]
            if not candidates:
                candidates = [_direct_route()]
            with self._route_lock:
                self._route_candidates = candidates
                # 单候选（显式代理/直连，或 auto 无代理）不额外发健康握手；首次真实请求会记录指标。
                if len(candidates) > 1:
                    parts = urllib.parse.urlsplit("https://" + self.target_host)
                    scheme = parts.scheme or "https"
                    port = parts.port or (443 if scheme == "https" else 80)
                    results = self._race_health(candidates, self.target_host, port, scheme)
                    now = time.monotonic()
                    for row in results:
                        key = str(row.get("key") or "")
                        old = self._route_health.get(key) or {"successes": 0, "errors": 0, "latency_ms": 0.0}
                        old["successes"] = int(old.get("successes") or 0) + int(bool(row.get("ok")))
                        old["errors"] = int(old.get("errors") or 0) + int(not bool(row.get("ok")))
                        old["ok"] = bool(row.get("ok"))
                        old["last_check_at"] = now
                        if row.get("ok"):
                            latency = float(row.get("latency_ms") or 0.0)
                            old["latency_ms"] = latency
                        self._route_health[key] = old
                self._route_refreshed_at = time.monotonic()
                self._choose_route_locked()

    def _proxy(self, refresh: bool = False) -> Dict[str, Any]:
        if refresh:
            self._refresh_routes(force=True)
        # 后台刷新持初始化锁做 0.3–0.5s 健康检查时，正常请求继续使用旧的可用路由，
        # 避免每分钟一次的刷新把 P95 拉高。
        current = self._proxy_state
        if current is not None:
            return dict(current)
        with self._route_init_lock:
            if self._proxy_state is None:
                self._refresh_routes(force=True)
            info = dict(self._proxy_state or _direct_route())
        return info

    def proxy_info(self, refresh: bool = False) -> Dict[str, Any]:
        """脱敏路由摘要；不包含用户名/口令。"""
        info = self._proxy(refresh=refresh)
        with self._route_lock:
            health = dict(self._route_health.get(self._route_key(info)) or {})
        out = {k: v for k, v in info.items() if k not in ("username", "password")}
        out["direct"] = bool(info.get("direct"))
        out["healthy"] = bool(info.get("healthy", health.get("ok", True)))
        out["latency_ms"] = health.get("latency_ms")
        out["error_count"] = int(health.get("errors") or 0)
        out["refresh_age_sec"] = round(max(0.0, time.monotonic() - self._route_refreshed_at), 3) if self._route_refreshed_at else None
        return out

    def _report_route_success(self, key: str, total_ms: float) -> None:
        with self._route_lock:
            health = self._route_health.setdefault(key, {"successes": 0, "errors": 0, "latency_ms": 0.0})
            health["ok"] = True
            health["successes"] = int(health.get("successes") or 0) + 1
            health["consecutive_errors"] = 0
            old_latency = float(health.get("latency_ms") or 0.0)
            health["latency_ms"] = float(total_ms) if old_latency <= 0 else old_latency * 0.7 + float(total_ms) * 0.3
            if self._proxy_state is not None and self._route_key(self._proxy_state) == key:
                self._proxy_state["healthy"] = True

    def _report_route_error(self, key: str, exc: BaseException, *, allow_failover: bool = True) -> None:
        with self._route_lock:
            health = self._route_health.setdefault(key, {"successes": 0, "errors": 0, "latency_ms": 0.0})
            health["ok"] = False
            health["errors"] = int(health.get("errors") or 0) + 1
            health["consecutive_errors"] = int(health.get("consecutive_errors") or 0) + 1
            health["last_error_type"] = type(exc).__name__
            if self._proxy_state is not None and self._route_key(self._proxy_state) == key:
                self._proxy_state["healthy"] = False
            # 只影响后续请求；当前 POST 不会换路由重复提交。
            if allow_failover and not self.legacy_mode and len(self._route_candidates) > 1:
                self._choose_route_locked()

    # ---- DNS / TCP / 连接池
    def _resolve_host(self, host: str, port: int, deadline: float, timings: Dict[str, float]) -> List[Any]:
        key = (str(host), int(port))
        now = time.monotonic()
        with self._lock:
            cached = self._dns_cache.get(key)
            if cached and cached[0] > now:
                return list(cached[1])
        started = time.perf_counter()
        family = socket.AF_INET if self.force_ipv4 else socket.AF_UNSPEC
        if not self._dns_slots.acquire(blocking=False):
            timings["dns_ms"] = timings.get("dns_ms", 0.0) + (time.perf_counter() - started) * 1000.0
            raise TimeoutError("OKX DNS resolver capacity exhausted")
        resolved: Dict[str, Any] = {}
        done = threading.Event()

        def _resolve() -> None:
            try:
                resolved["infos"] = socket.getaddrinfo(str(host), int(port), family, socket.SOCK_STREAM)
            except Exception as exc:
                resolved["error"] = exc
            finally:
                done.set()
                self._dns_slots.release()

        resolver = threading.Thread(target=_resolve, name="tradingflow-okx-dns", daemon=True)
        try:
            resolver.start()
        except Exception:
            self._dns_slots.release()
            raise
        if not done.wait(max(0.0, deadline - time.monotonic())):
            timings["dns_ms"] = timings.get("dns_ms", 0.0) + (time.perf_counter() - started) * 1000.0
            raise TimeoutError("OKX DNS resolution exceeded request deadline")
        if "error" in resolved:
            timings["dns_ms"] = timings.get("dns_ms", 0.0) + (time.perf_counter() - started) * 1000.0
            raise resolved["error"]
        infos = resolved.get("infos") or []
        deduped: List[Any] = []
        seen: set = set()
        for info in infos:
            sockaddr = info[4]
            marker = (sockaddr[0], int(sockaddr[1]))
            if marker not in seen:
                seen.add(marker)
                deduped.append(info)
        if not deduped:
            raise socket.gaierror("DNS returned no addresses")
        if self.dns_cache_sec > 0:
            with self._lock:
                self._dns_cache[key] = (time.monotonic() + self.dns_cache_sec, list(deduped))
                if len(self._dns_cache) > 256:
                    oldest = next(iter(self._dns_cache))
                    self._dns_cache.pop(oldest, None)
        # DNS 耗时由调用方通过 timings 记录；缓存命中为 0。
        timings["dns_ms"] = timings.get("dns_ms", 0.0) + (time.perf_counter() - started) * 1000.0
        return deduped

    def _create_tcp_connection(
        self,
        host: str,
        port: int,
        timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT,
        deadline: Optional[float] = None,
        timings: Optional[Dict[str, float]] = None,
        source_address: Any = None,
    ) -> socket.socket:
        del timeout  # deadline 是唯一权威，避免 socket 级超时叠加超出总预算
        absolute_deadline = deadline if deadline is not None else time.monotonic() + self.default_timeout
        timing = timings if timings is not None else {}
        infos = self._resolve_host(host, port, absolute_deadline, timing)
        last_error: Optional[BaseException] = None
        for idx, info in enumerate(infos):
            remaining = self._remaining(absolute_deadline)
            family, socktype, proto, _canonname, sockaddr = info
            sock: Optional[socket.socket] = None
            # 多地址时限制单次阻塞；默认 force_ipv4=True 已先排除 IPv6 黑洞。
            attempt_timeout = remaining if len(infos) == 1 else min(remaining, 0.30)
            started = time.perf_counter()
            try:
                sock = socket.socket(family, socktype, proto)
                sock.settimeout(attempt_timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(sockaddr)
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                sock.settimeout(self._remaining(absolute_deadline))
                timing["connect_ms"] = timing.get("connect_ms", 0.0) + (time.perf_counter() - started) * 1000.0
                return sock
            except Exception as exc:
                last_error = exc
                timing["connect_ms"] = timing.get("connect_ms", 0.0) + (time.perf_counter() - started) * 1000.0
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
                if idx + 1 >= len(infos):
                    break
        if last_error is not None:
            raise last_error
        raise OSError("no usable address")

    def _key(self, scheme: str, host: str, port: int, info: Optional[Dict[str, Any]] = None) -> Tuple[Any, ...]:
        route = info if info is not None else self._proxy()
        if route.get("direct"):
            return (scheme, host, port, "", 0)
        return (scheme, host, port, str(route.get("host") or ""), int(route.get("port") or 0))

    def _build_connection(
        self,
        scheme: str,
        host: str,
        port: int,
        info: Dict[str, Any],
        deadline: float,
        timings: Dict[str, float],
    ) -> Any:
        timeout = self._remaining(deadline)
        if info.get("direct"):
            if scheme == "https":
                if self.legacy_mode:
                    return http.client.HTTPSConnection(host, port, timeout=timeout, context=self._ssl_context)
                return _DeadlineHTTPSConnection(host, port, timeout=timeout, deadline=deadline, transport=self, timings=timings, context=self._ssl_context)
            if self.legacy_mode:
                return http.client.HTTPConnection(host, port, timeout=timeout)
            return _DeadlineHTTPConnection(host, port, timeout=timeout, deadline=deadline, transport=self, timings=timings)
        phost = str(info.get("host") or "")
        pport = int(info.get("port") or 0)
        tunnel_headers: Dict[str, str] = {}
        if info.get("username") or info.get("password"):
            token = base64.b64encode(("%s:%s" % (info.get("username") or "", info.get("password") or "")).encode("utf-8")).decode("ascii")
            tunnel_headers["Proxy-Authorization"] = "Basic " + token
        if scheme == "https":
            if self.legacy_mode:
                conn = http.client.HTTPSConnection(phost, pport, timeout=timeout, context=self._ssl_context)
            else:
                conn = _DeadlineHTTPSConnection(phost, pport, timeout=timeout, deadline=deadline, transport=self, timings=timings, context=self._ssl_context)
            conn.set_tunnel(host, port, headers=tunnel_headers or None)
            return conn
        if self.legacy_mode:
            return http.client.HTTPConnection(phost, pport, timeout=timeout)
        return _DeadlineHTTPConnection(phost, pport, timeout=timeout, deadline=deadline, transport=self, timings=timings)

    def _new_connection(
        self,
        scheme: str,
        host: str,
        port: int,
        timeout: float,
        *,
        info: Optional[Dict[str, Any]] = None,
        deadline: Optional[float] = None,
        timings: Optional[Dict[str, float]] = None,
    ) -> Any:
        route = info if info is not None else self._proxy()
        absolute_deadline = deadline if deadline is not None else time.monotonic() + max(0.01, float(timeout))
        return self._build_connection(scheme, host, port, route, absolute_deadline, timings if timings is not None else {})

    def _acquire(
        self,
        scheme: str,
        host: str,
        port: int,
        timeout: float,
        *,
        info: Dict[str, Any],
        deadline: float,
        timings: Dict[str, float],
    ) -> Tuple[Tuple[Any, ...], Any, bool]:
        key = self._key(scheme, host, port, info)
        now = time.monotonic()
        with self._lock:
            idle = self._pool.get(key)
            while idle:
                conn, last = idle.pop()
                if now - last < 40.0:
                    try:
                        conn.timeout = self._remaining(deadline)
                        if getattr(conn, "sock", None) is not None:
                            conn.sock.settimeout(conn.timeout)
                        return key, conn, True
                    except Exception:
                        self._discard(conn)
                        continue
                self._discard(conn)
        return key, self._new_connection(scheme, host, port, timeout, info=info, deadline=deadline, timings=timings), False

    def _release(self, key: Tuple[Any, ...], conn: Any) -> None:
        if conn is None:
            return
        with self._lock:
            idle = self._pool.setdefault(key, [])
            if len(idle) < self._max_pool_per_key:
                idle.append((conn, time.monotonic()))
                self._prune_pool_locked()
                return
        self._discard(conn)

    def _prune_pool_locked(self) -> None:
        total = sum(len(items) for items in self._pool.values())
        if total <= self._max_pool_total:
            return
        for key in sorted(self._pool, key=lambda item: self._pool[item][-1][1] if self._pool[item] else 0.0):
            items = self._pool.get(key) or []
            while items and total > self._max_pool_total:
                conn, _ts = items.pop(0)
                self._discard(conn)
                total -= 1
            if not items:
                self._pool.pop(key, None)

    def _discard(self, conn: Any) -> None:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._metrics.increment("closed_connections")

    def close(self) -> None:
        self._refresh_stop.set()
        thread = self._refresh_thread
        self._refresh_thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._lock:
            for _key, items in list(self._pool.items()):
                for conn, _ts in items:
                    self._discard(conn)
            self._pool.clear()
            self._dns_cache.clear()

    def idle_count(self) -> int:
        with self._lock:
            return sum(len(items) for items in self._pool.values())

    def network_metrics(self) -> Dict[str, Any]:
        return self._metrics.snapshot()

    def open_socket(self, host: str, port: int, scheme: str = "https", timeout: Optional[float] = None) -> Tuple[socket.socket, Dict[str, Any]]:
        """打开 TCP（可选 HTTP CONNECT）供 WebSocket 使用；TLS 由 websockets 包装。"""
        started = time.perf_counter()
        to = float(timeout or self.default_timeout)
        if self.request_deadline_sec is not None:
            to = min(to, self.request_deadline_sec)
        deadline = time.monotonic() + max(0.01, to)
        info = self._proxy()
        timings: Dict[str, float] = {}
        connect_host = str(host) if info.get("direct") else str(info.get("host") or "")
        connect_port = int(port) if info.get("direct") else int(info.get("port") or 0)
        sock = self._create_tcp_connection(connect_host, connect_port, to, deadline, timings)
        if not info.get("direct"):
            headers = [
                "CONNECT %s:%d HTTP/1.1" % (host, int(port)),
                "Host: %s:%d" % (host, int(port)),
                "Proxy-Connection: keep-alive",
            ]
            if info.get("username") or info.get("password"):
                token = base64.b64encode(("%s:%s" % (info.get("username") or "", info.get("password") or "")).encode("utf-8")).decode("ascii")
                headers.append("Proxy-Authorization: Basic " + token)
            sock.settimeout(self._remaining(deadline))
            sock.sendall(("\r\n".join(headers) + "\r\n\r\n").encode("ascii"))
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 65536:
                sock.settimeout(self._remaining(deadline))
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
            first = data.split(b"\r\n", 1)[0] if data else b""
            if b" 200" not in first:
                sock.close()
                self._metrics.increment("closed_connections")
                self._metrics.record(
                    endpoint_class="ws_connect",
                    total_ms=(time.perf_counter() - started) * 1000.0,
                    route=self._route_key(info),
                    source=str(info.get("source") or ""),
                    dns_ms=timings.get("dns_ms", 0.0),
                    connect_ms=timings.get("connect_ms", 0.0),
                    pool_hit=False,
                    new=True,
                    ok=False,
                    error_type="ProxyConnectError",
                )
                raise OSError("HTTP proxy CONNECT failed")
        self._metrics.record(
            endpoint_class="ws_connect",
            total_ms=(time.perf_counter() - started) * 1000.0,
            route=self._route_key(info),
            source=str(info.get("source") or ""),
            dns_ms=timings.get("dns_ms", 0.0),
            connect_ms=timings.get("connect_ms", 0.0),
            pool_hit=False,
            new=True,
            ok=True,
        )
        return sock, {k: v for k, v in info.items() if k not in ("username", "password")}

    def warmup(self, count: int = 5, host: Optional[str] = None, port: int = 443, scheme: str = "https", timeout: Optional[float] = None) -> int:
        """并行预热连接；超时后标记放弃，worker 完成后必须关闭，绝不泄漏。"""
        try:
            n = max(0, int(count or 0))
        except Exception:
            n = 0
        if n <= 0:
            return 0
        target = str(host or self.target_host)
        info = self._proxy()
        key = self._key(scheme, target, int(port), info)
        budget = max(0.02, float(timeout if timeout is not None else max(2.0, self.default_timeout + 1.0)))
        deadline = time.monotonic() + budget
        states: List[Dict[str, Any]] = [{"lock": threading.Lock(), "done": False, "abandoned": False, "conn": None} for _ in range(n)]

        def _one(state: Dict[str, Any]) -> None:
            conn: Any = None
            started = time.perf_counter()
            ok = False
            try:
                timings: Dict[str, float] = {}
                conn = self._new_connection(scheme, target, int(port), budget, info=info, deadline=deadline, timings=timings)
                conn.connect()
                ok = True
                self._metrics.record(
                    endpoint_class="warmup",
                    total_ms=(time.perf_counter() - started) * 1000.0,
                    route=self._route_key(info),
                    source=str(info.get("source") or ""),
                    dns_ms=timings.get("dns_ms", 0.0),
                    connect_ms=timings.get("connect_ms", 0.0),
                    tls_ms=timings.get("tls_ms", 0.0),
                    pool_hit=False,
                    new=True,
                    ok=True,
                )
            except Exception as exc:
                if conn is not None:
                    self._discard(conn)
                    conn = None
                self._metrics.record(
                    endpoint_class="warmup",
                    total_ms=(time.perf_counter() - started) * 1000.0,
                    route=self._route_key(info),
                    source=str(info.get("source") or ""),
                    pool_hit=False,
                    new=True,
                    closed=conn is not None,
                    ok=False,
                    error_type=type(exc).__name__,
                )
            finally:
                with state["lock"]:
                    if state["abandoned"]:
                        if conn is not None:
                            self._discard(conn)
                        conn = None
                    state["conn"] = conn
                    state["done"] = True

        threads = [threading.Thread(target=_one, args=(state,), name="tradingflow-warmup-%d" % idx, daemon=True) for idx, state in enumerate(states)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        ok_count = 0
        for state in states:
            with state["lock"]:
                if state["done"] and state["conn"] is not None:
                    self._release(key, state["conn"])
                    state["conn"] = None
                    ok_count += 1
                elif not state["done"]:
                    state["abandoned"] = True
        return ok_count

    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        body: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> HttpResponse:
        method_u = str(method or "GET").upper()
        parts = urllib.parse.urlsplit(str(url))
        scheme = (parts.scheme or "https").lower()
        host = parts.hostname or ""
        if not host:
            raise urllib.error.URLError("invalid url: missing host")
        try:
            port = int(parts.port or (443 if scheme == "https" else 80))
        except Exception:
            port = 443 if scheme == "https" else 80
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        data = body.encode("utf-8") if isinstance(body, str) and body != "" else None
        if body == "":
            data = b""
        hdrs: Dict[str, str] = dict(headers or {})
        hdrs.setdefault("Host", host if parts.port is None else "%s:%d" % (host, port))
        hdrs["Connection"] = "keep-alive"
        to = float(timeout or self.default_timeout)
        if self.request_deadline_sec is not None:
            to = min(to, self.request_deadline_sec)
        metric_started = time.perf_counter()
        deadline = time.monotonic() + max(0.01, to)
        safe_method = method_u in ("GET", "HEAD", "OPTIONS")
        attempts = 1 + (self.stale_get_retries if safe_method else 0)
        authenticated = any(str(key).lower() == "ok-access-key" for key in hdrs)
        endpoint_class = ("private-read" if authenticated else "public-read") if safe_method else "private-write"
        last_exc: Optional[BaseException] = None
        for attempt in range(attempts):
            info = self._proxy()
            route_key = self._route_key(info)
            via_proxy = not info.get("direct")
            req_path = str(url) if (via_proxy and scheme == "http") else path
            timings: Dict[str, float] = {}
            key: Optional[Tuple[Any, ...]] = None
            conn: Any = None
            reused = False
            status: Optional[int] = None
            ttfb_ms = 0.0
            ok = False
            error_type = ""
            try:
                self._remaining(deadline)
                key, conn, reused = self._acquire(scheme, host, port, to, info=info, deadline=deadline, timings=timings)
                conn.timeout = self._remaining(deadline)
                if getattr(conn, "sock", None) is not None:
                    conn.sock.settimeout(conn.timeout)
                conn.request(method_u, req_path, body=data, headers=hdrs)
                conn.timeout = self._remaining(deadline)
                if getattr(conn, "sock", None) is not None:
                    conn.sock.settimeout(conn.timeout)
                resp = conn.getresponse()
                ttfb_ms = (time.perf_counter() - metric_started) * 1000.0
                status = int(getattr(resp, "status", 200) or 200)
                raw = bytearray()
                while True:
                    conn.timeout = self._remaining(deadline)
                    if getattr(conn, "sock", None) is not None:
                        conn.sock.settimeout(conn.timeout)
                    chunk = resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)
                    if not chunk:
                        break
                    raw.extend(chunk)
                try:
                    resp.close()
                except Exception:
                    pass
                resp_headers: Dict[str, str] = {}
                try:
                    resp_headers = {str(k): str(v) for k, v in (resp.getheaders() or [])}
                except Exception:
                    resp_headers = {}
                if getattr(resp, "will_close", False):
                    self._discard(conn)
                    conn = None
                else:
                    self._release(key, conn)
                    conn = None
                ok = True
                self._report_route_success(route_key, (time.perf_counter() - metric_started) * 1000.0)
                return HttpResponse(status=status, headers=resp_headers, text=raw.decode("utf-8", "replace"))
            except self._STALE_ERRORS as exc:
                last_exc = exc
                error_type = type(exc).__name__
                if conn is not None:
                    self._discard(conn)
                    conn = None
                self._report_route_error(route_key, exc, allow_failover=True)
                if attempt + 1 < attempts and time.monotonic() < deadline:
                    self._metrics.increment("retries")
                    continue
                raise
            except Exception as exc:
                last_exc = exc
                error_type = type(exc).__name__
                if conn is not None:
                    self._discard(conn)
                    conn = None
                self._report_route_error(route_key, exc, allow_failover=True)
                raise
            finally:
                self._metrics.record(
                    endpoint_class=endpoint_class,
                    total_ms=(time.perf_counter() - metric_started) * 1000.0,
                    route=route_key,
                    source=str(info.get("source") or ""),
                    dns_ms=timings.get("dns_ms", 0.0),
                    connect_ms=timings.get("connect_ms", 0.0),
                    tls_ms=timings.get("tls_ms", 0.0),
                    ttfb_ms=ttfb_ms,
                    pool_hit=reused,
                    reused=reused,
                    new=not reused,
                    http_code=status,
                    ok=ok,
                    error_type=error_type,
                    retry=attempt > 0,
                )
        if last_exc is not None:
            raise last_exc
        raise urllib.error.URLError("request failed")
