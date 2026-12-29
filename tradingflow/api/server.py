"""TradingFlow 本地自动化 HTTP API（标准库 ThreadingHTTPServer；原生桌面版的可选模式）。

* 仅作为 ``--no-open`` / ``--api`` 无界面自动化模式使用；产品界面为 PySide6 原生窗口，**不依赖 Web**。
* 默认绑定 127.0.0.1；非回环绑定必须显式 ``allow_remote=true`` 且配置 Bearer token。
  JSON API 前缀 ``/api``；根路径仅返回 API-only 说明，不提供任何静态网页。
* 所有错误统一为 ``{"error": CODE, "message": 中文, "details": ...}``；不向客户端返回堆栈/密钥。
* 请求体上限 2 MiB；非法 JSON / 非对象 / 超大请求体返回明确 4xx。
* 每个请求一个线程（daemon）；``server.shutdown()`` 由 AppController 的退出回调触发。
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from ..live.errors import LiveError
from ..utils import now_ms
from ..version import APP_NAME, RELEASE_NAME, __version__

MAX_BODY_BYTES = 2 * 1024 * 1024
API_VERSION = "1"

# 安全响应头：仅允许同源脚本/样式（样式需兼容前端大量内联 style 属性），禁止被嵌入 iframe。
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
}


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
def _first(query: Dict[str, List[str]], key: str, default: Any = None) -> Any:
    vals = query.get(key)
    if not vals:
        return default
    return vals[0]


RouteFn = Callable[[Any, re.Match, Dict[str, List[str]], Any], Any]


class _Route:
    __slots__ = ("method", "pattern", "handler", "name")

    def __init__(self, method: str, pattern: str, handler: RouteFn, name: str = "") -> None:
        self.method = method
        self.pattern = re.compile(pattern)
        self.handler = handler
        self.name = name


def _r_get_health(c: Any, m: Any, q: Any, b: Any) -> Any:
    return {"ok": True, "name": APP_NAME, "version": __version__, "release_name": RELEASE_NAME, "api": API_VERSION, "mode": c.mode, "time_ms": now_ms(), "server_time_ms": now_ms()}


def _r_get_info(c: Any, m: Any, q: Any, b: Any) -> Any:
    return {
        "ok": True,
        "name": APP_NAME,
        "version": __version__,
        "release_name": RELEASE_NAME,
        "api": API_VERSION,
        "mode": c.mode,
        "message": "TradingFlow 本地 API。请访问 / 使用界面；所有数据接口见 /api/bootstrap。",
        "server_time_ms": now_ms(),
    }


def _r_get_indicators(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.list_indicators()
    res["ok"] = True
    return res


def _r_get_exchanges(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.list_adapters()
    res["ok"] = True
    return res


def _r_get_data_sources(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.list_data_sources()
    res["ok"] = True
    return res


def _r_get_symbols(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_symbols()
    res["ok"] = True
    return res


def _r_get_instruments(c: Any, m: Any, q: Any, b: Any) -> Any:
    filters = {str(k): (v[0] if isinstance(v, list) and v else v) for k, v in (q or {}).items()}
    res = c.list_instruments(filters)
    res["ok"] = True
    return res


def _r_get_bootstrap(c: Any, m: Any, q: Any, b: Any) -> Any:
    payload = c.bootstrap()
    payload["ok"] = True
    return payload


def _r_get_snapshot(c: Any, m: Any, q: Any, b: Any) -> Any:
    snap = c.snapshot()
    snap["ok"] = True
    return snap


def _r_get_klines(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_klines(_first(q, "symbol"), _first(q, "timeframe"), _first(q, "limit", 420), _first(q, "source"))
    res["ok"] = True
    return res


def _r_get_orderbook(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_orderbook(_first(q, "symbol"), _first(q, "depth"))
    res["ok"] = True
    return res


def _r_get_trades(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_trades(_first(q, "symbol"), _first(q, "limit", 50))
    res["ok"] = True
    return res


def _r_get_sparklines(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_sparklines()
    res["ok"] = True
    return res


def _r_get_logs(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_logs(_first(q, "category"), _first(q, "limit", 150), _first(q, "level"))
    res["ok"] = True
    return res


def _r_get_favorites(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_favorites()
    res["ok"] = True
    return res


def _r_put_favorites(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.update_favorites(b)
    res["ok"] = True
    return res


def _r_get_ui(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_ui()
    res["ok"] = True
    return res


def _r_put_ui(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.update_ui(b)
    res["ok"] = True
    return res


def _r_list_schemes(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.list_schemes()
    res["ok"] = True
    return res


def _r_get_scheme(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_scheme(unquote(m.group("id")))
    res["ok"] = True
    return res


def _r_export_scheme(c: Any, m: Any, q: Any, b: Any) -> Any:
    sid = unquote(m.group("id"))
    payload = c.export_scheme(sid)
    headers = {"Content-Disposition": 'attachment; filename="tradingflow-scheme-%s.json"' % re.sub(r"[^A-Za-z0-9_-]", "_", sid)}
    return 200, payload, headers


def _r_create_scheme(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.save_scheme(b)
    res["ok"] = True
    # 新建 201 / 更新 200；前端只关心 2xx，按 created 语义返回更规范
    return (201 if res.get("created") else 200), res


def _r_validate_scheme(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.validate_scheme(b)
    res["ok"] = True
    return res


def _r_import_scheme(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.import_scheme(b)
    res["ok"] = True
    return res


def _r_delete_scheme(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.delete_scheme(unquote(m.group("id")))
    res["ok"] = True
    return res


def _r_run_backtest(c: Any, m: Any, q: Any, b: Any) -> Any:
    result = c.run_backtest(b)
    return {"ok": True, "result": result, "scheme_id": result.get("scheme_id") or (b.get("scheme_id") if isinstance(b, dict) else None) or c.active_scheme_id, "result_id": result.get("result_id")}


def _strategy_response(result: Any) -> Dict[str, Any]:
    if not isinstance(result, dict):
        raise LiveError("策略接口返回格式异常", "STRATEGY_INVALID_RESPONSE", 502)
    out = dict(result)
    out["ok"] = True
    return out


def _r_optimize_strategy(c: Any, m: Any, q: Any, b: Any) -> Any:
    return _strategy_response(c.optimize_strategy(b))


def _r_forward_strategy(c: Any, m: Any, q: Any, b: Any) -> Any:
    return _strategy_response(c.forward_validate_strategy(b))


def _r_portfolio_strategy(c: Any, m: Any, q: Any, b: Any) -> Any:
    return _strategy_response(c.run_portfolio_backtest(b))


def _r_replay_strategy(c: Any, m: Any, q: Any, b: Any) -> Any:
    return _strategy_response(c.run_event_replay(b))


def _r_ai_auto_strategy(c: Any, m: Any, q: Any, b: Any) -> Any:
    return _strategy_response(c.ai_auto_optimize_strategy(b))


def _r_latest_result(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.latest_result(_first(q, "scheme_id"))
    res["ok"] = True
    return res


def _r_list_results(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.list_results(_first(q, "scheme_id"))
    res["ok"] = True
    return res


def _r_get_result(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_result(unquote(m.group("result_id")), _first(q, "scheme_id"))
    res["ok"] = True
    return res


def _r_set_mode(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.set_mode(b.get("mode") if isinstance(b, dict) else None)
    res["ok"] = True
    return res


def _r_select_strategy(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.select_strategy(b)
    res["ok"] = True
    return res


def _r_get_orders(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_orders()
    res["ok"] = True
    return res


def _r_place_order(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.manual_order(b)
    res["ok"] = True
    return res


def _r_cancel_order(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.cancel_order(b)
    res["ok"] = True
    return res


def _r_live_master(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.live_master(b)
    res["ok"] = True
    return res


def _r_live_auto(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.live_auto(b)
    res["ok"] = True
    return res


def _r_reset_risk(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.reset_risk(b if isinstance(b, dict) else {})
    res["ok"] = True
    return res


def _r_get_risk_settings(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.get_risk_settings()
    res["ok"] = True
    return res


def _r_update_risk_settings(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.update_risk_settings(b)
    res["ok"] = True
    return res


def _r_set_risk_lock(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.set_risk_lock(b)
    res["ok"] = True
    return res


def _r_heartbeat(c: Any, m: Any, q: Any, b: Any) -> Any:
    res = c.heartbeat()
    res["ok"] = True
    return res


def _r_shutdown(c: Any, m: Any, q: Any, b: Any) -> Any:
    if not isinstance(b, dict) or b.get("confirm") is not True:
        raise LiveError("退出程序需要确认（confirm:true）", "CONFIRMATION_REQUIRED", 400)
    info = c.request_shutdown()
    return {"ok": True, "message": "程序正在退出", "shutting_down": True, "already_requested": bool(info.get("already_requested"))}


ROUTES: List[_Route] = [
    _Route("GET", r"^/api$", _r_get_info, "info"),
    _Route("GET", r"^/api/$", _r_get_info, "info"),
    _Route("GET", r"^/api/health$", _r_get_health, "health"),
    _Route("GET", r"^/api/indicators$", _r_get_indicators, "indicators"),
    _Route("GET", r"^/api/exchanges$", _r_get_exchanges, "exchanges"),
    _Route("GET", r"^/api/data-sources$", _r_get_data_sources, "data_sources"),
    _Route("GET", r"^/api/symbols$", _r_get_symbols, "symbols"),
    _Route("GET", r"^/api/instruments$", _r_get_instruments, "instruments"),
    _Route("GET", r"^/api/bootstrap$", _r_get_bootstrap, "bootstrap"),
    _Route("GET", r"^/api/snapshot$", _r_get_snapshot, "snapshot"),
    _Route("GET", r"^/api/klines$", _r_get_klines, "klines"),
    _Route("GET", r"^/api/orderbook$", _r_get_orderbook, "orderbook"),
    _Route("GET", r"^/api/trades$", _r_get_trades, "trades"),
    _Route("GET", r"^/api/sparklines$", _r_get_sparklines, "sparklines"),
    _Route("GET", r"^/api/logs$", _r_get_logs, "logs"),
    _Route("GET", r"^/api/favorites$", _r_get_favorites, "favorites"),
    _Route("PUT", r"^/api/favorites$", _r_put_favorites, "favorites_update"),
    _Route("GET", r"^/api/config/ui$", _r_get_ui, "ui"),
    _Route("PUT", r"^/api/config/ui$", _r_put_ui, "ui_update"),
    _Route("GET", r"^/api/schemes$", _r_list_schemes, "schemes"),
    _Route("POST", r"^/api/schemes$", _r_create_scheme, "scheme_create"),
    _Route("POST", r"^/api/schemes/validate$", _r_validate_scheme, "scheme_validate"),
    _Route("POST", r"^/api/schemes/import$", _r_import_scheme, "scheme_import"),
    _Route("GET", r"^/api/schemes/(?P<id>[^/]+)/export$", _r_export_scheme, "scheme_export"),
    _Route("GET", r"^/api/schemes/(?P<id>[^/]+)$", _r_get_scheme, "scheme_get"),
    _Route("DELETE", r"^/api/schemes/(?P<id>[^/]+)$", _r_delete_scheme, "scheme_delete"),
    _Route("POST", r"^/api/backtest/run$", _r_run_backtest, "backtest_run"),
    _Route("GET", r"^/api/backtest/latest$", _r_latest_result, "backtest_latest"),
    _Route("GET", r"^/api/backtest/results$", _r_list_results, "backtest_results"),
    _Route("GET", r"^/api/backtest/results/(?P<result_id>[^/]+)$", _r_get_result, "backtest_result"),
    _Route("POST", r"^/api/mode$", _r_set_mode, "mode"),
    _Route("POST", r"^/api/strategy/select$", _r_select_strategy, "strategy_select"),
    _Route("POST", r"^/api/strategy/optimize$", _r_optimize_strategy, "strategy_optimize"),
    _Route("POST", r"^/api/strategy/forward$", _r_forward_strategy, "strategy_forward"),
    _Route("POST", r"^/api/strategy/portfolio$", _r_portfolio_strategy, "strategy_portfolio"),
    _Route("POST", r"^/api/strategy/replay$", _r_replay_strategy, "strategy_replay"),
    _Route("POST", r"^/api/strategy/ai-auto$", _r_ai_auto_strategy, "strategy_ai_auto"),
    _Route("GET", r"^/api/orders$", _r_get_orders, "orders"),
    _Route("POST", r"^/api/orders$", _r_place_order, "orders_place"),
    _Route("POST", r"^/api/orders/cancel$", _r_cancel_order, "orders_cancel"),
    _Route("POST", r"^/api/live/master$", _r_live_master, "live_master"),
    _Route("POST", r"^/api/live/auto$", _r_live_auto, "live_auto"),
    _Route("POST", r"^/api/risk/reset$", _r_reset_risk, "risk_reset"),
    _Route("GET", r"^/api/risk/settings$", _r_get_risk_settings, "risk_settings"),
    _Route("PUT", r"^/api/risk/settings$", _r_update_risk_settings, "risk_settings_update"),
    _Route("POST", r"^/api/risk/settings$", _r_update_risk_settings, "risk_settings_update"),
    _Route("POST", r"^/api/risk/lock$", _r_set_risk_lock, "risk_lock"),
    _Route("POST", r"^/api/heartbeat$", _r_heartbeat, "heartbeat"),
    _Route("POST", r"^/api/shutdown$", _r_shutdown, "shutdown"),
]


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------
class TradingFlowRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "TradingFlow"
    sys_version = ""

    # 默认访问日志/错误输出全部静默（由 StructuredLogger 记录业务日志）
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - 标准库签名
        return

    def log_error(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    # ------------------------------------------------------------------ 入口
    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def do_HEAD(self) -> None:  # noqa: N802
        self._dispatch("HEAD")

    def do_OPTIONS(self) -> None:  # noqa: N802
        if self._security_reject_reason("OPTIONS"):
            self._send_json(403, {"error": "FORBIDDEN_ORIGIN", "message": "拒绝跨站/非法 Host 请求"})
            return
        self._send_bytes(204, b"", {"Allow": "GET, POST, PUT, DELETE, OPTIONS, HEAD", "Content-Length": "0"}, head=False)

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    # ------------------------------------------------------------------ 分发
    def _dispatch(self, method: str) -> None:
        controller = getattr(self.server, "controller", None)
        try:
            rejected = self._security_reject_reason(method)
            if rejected:
                self._discard_body()
                is_api = str(self.path or "").split("?", 1)[0].startswith("/api")
                if is_api:
                    self._send_json(403, {"error": "FORBIDDEN_ORIGIN", "message": rejected})
                else:
                    self._send_bytes(403, b"Forbidden", {"Content-Type": "text/plain; charset=utf-8"})
                return
            parsed = urlsplit(self.path or "/")
            raw_path = parsed.path or "/"
            try:
                path = unquote(raw_path)
            except Exception:
                path = raw_path
            query = parse_qs(parsed.query or "", keep_blank_values=True)
            is_api = path == "/api" or path.startswith("/api/")
            if not is_api:
                if method not in ("GET", "HEAD"):
                    self._send_json(405, {"error": "METHOD_NOT_ALLOWED", "message": "此端口仅提供本地自动化 API"}, {"Allow": "GET, HEAD, OPTIONS"})
                    return
                if path in ("/", "/index.html"):
                    # 原生桌面应用不再提供 Web UI；此端口仅用于 --no-open/--api 的本地自动化集成。
                    self._send_json(200, {
                        "ok": True,
                        "name": APP_NAME,
                        "version": __version__,
                        "release_name": RELEASE_NAME,
                        "mode": "api-only",
                        "message": "TradingFlow 原生产品界面请启动桌面 exe；本机端口仅提供自动化 API（/api/*）。",
                    })
                else:
                    self._send_json(404, {"error": "NOT_FOUND", "message": "Web 界面已移除；请使用原生桌面程序，或调用 /api/*"})
                return
            self._dispatch_api(controller, method, path, query)
        except LiveError as exc:
            self._send_json(exc.status, exc.to_dict())
        except _BodyTooLarge as exc:
            self.close_connection = True
            self._send_json(413, {"error": "PAYLOAD_TOO_LARGE", "message": str(exc)})
        except _BadBody as exc:
            self.close_connection = True
            self._send_json(400, {"error": "INVALID_JSON", "message": str(exc)})
        except _UnsupportedMediaType as exc:
            self._discard_body()
            self._send_json(415, {"error": "UNSUPPORTED_MEDIA_TYPE", "message": str(exc)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:
            # 绝不向客户端泄漏堆栈；只记录错误类型与消息到运行日志
            try:
                if controller is not None and getattr(controller, "logger", None) is not None:
                    controller.logger.error(
                        "errors",
                        "未处理的 API 异常：%s %s" % (method, (self.path or "").split("?")[0][:160]),
                        {"error_type": type(exc).__name__, "error": str(exc)[:500]},
                    )
            except Exception:
                pass
            self._send_json(500, {"error": "INTERNAL_ERROR", "message": "服务器内部错误，请查看运行日志"})

    def _dispatch_api(self, controller: Any, method: str, path: str, query: Dict[str, List[str]]) -> None:
        if self._auth_reject_reason(method, path):
            self._discard_body()
            self._send_json(
                401,
                {"error": "UNAUTHORIZED", "message": "需要有效的 Bearer token"},
                {"WWW-Authenticate": "Bearer"},
            )
            return
        if controller is None:
            self._send_json(503, {"error": "SERVICE_UNAVAILABLE", "message": "服务尚未初始化"})
            return
        head = method == "HEAD"
        effective = "GET" if head else method
        matched_other_methods: List[str] = []
        for route in ROUTES:
            m = route.pattern.match(path)
            if not m:
                continue
            if route.method != effective:
                matched_other_methods.append(route.method)
                continue
            body: Any = None
            if method in ("POST", "PUT", "DELETE", "PATCH"):
                body = self._read_json_body()
            try:
                result = route.handler(controller, m, query, body)
            except LiveError:
                raise
            except Exception as exc:
                # 路由内部未预期错误：记录并统一 500（不泄漏堆栈）
                try:
                    controller.logger.error("errors", "API 处理异常：%s %s" % (method, path), {"error_type": type(exc).__name__, "error": str(exc)[:500]})
                except Exception:
                    pass
                self._send_json(500, {"error": "INTERNAL_ERROR", "message": "服务器内部错误，请查看运行日志"})
                return
            status = 200
            headers: Dict[str, str] = {}
            payload = result
            if isinstance(result, tuple):
                if len(result) == 2:
                    status, payload = result
                elif len(result) == 3:
                    status, payload, headers = result
            if effective == "HEAD":
                self._send_encoded(status, b"", headers, head=True)
            else:
                self._send_json(status, payload, headers)
            return
        if matched_other_methods:
            self._discard_body()
            allowed = sorted(set(matched_other_methods) | {"OPTIONS"})
            self._send_json(
                405,
                {"error": "METHOD_NOT_ALLOWED", "message": "该接口不支持 %s 方法" % method, "details": {"allowed": sorted(set(matched_other_methods))}},
                {"Allow": ", ".join(allowed)},
            )
            return
        self._discard_body()
        self._send_json(404, {"error": "NOT_FOUND", "message": "接口不存在：%s %s" % (method, path)})

    def _discard_body(self) -> None:
        """对未消费请求体的 404/405 响应：小请求体读完，避免 HTTP/1.1 keep-alive 串包。"""
        try:
            length = int(str(self.headers.get("Content-Length") or "0").strip())
        except (TypeError, ValueError):
            return
        if length <= 0:
            return
        if length > 1024 * 1024:
            self.close_connection = True
            return
        try:
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        except Exception:
            self.close_connection = True

    # ------------------------------------------------------------------ 请求体
    def _read_json_body(self) -> Any:
        transfer_encoding = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in transfer_encoding:
            raise _BadBody("不支持分块传输的请求体")
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return {}
        try:
            length = int(str(length_header).strip())
        except (TypeError, ValueError):
            raise _BadBody("Content-Length 非法")
        if length < 0:
            raise _BadBody("Content-Length 非法")
        if length > MAX_BODY_BYTES:
            # 先把请求体读掉（上限 64MB）再回 413：Windows 上带着未读数据直接关闭连接会触发 RST，
            # 客户端将拿不到 413 JSON，而只会看到 ConnectionAbortedError。
            to_drain = min(length, 64 * 1024 * 1024)
            remaining = to_drain
            try:
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except Exception:
                pass
            if length > to_drain:
                self.close_connection = True
            raise _BodyTooLarge("请求体过大（上限 %d 字节）" % MAX_BODY_BYTES)
        if length == 0:
            return {}
        # 写接口强制 application/json：浏览器跨站表单/fetch(text/plain) 无法伪造；跨站 JSON fetch 会触发预检，
        # 而本服务不返回任何 Access-Control-Allow-Origin，因此被浏览器拦截。
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise _UnsupportedMediaType("写接口必须使用 Content-Type: application/json")
        try:
            raw = self.rfile.read(length)
        except Exception as exc:
            raise _BadBody("读取请求体失败：%s" % exc)
        if len(raw) != length:
            raise _BadBody("请求体不完整")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise _BadBody("请求体必须为 UTF-8 编码的 JSON")
        if not text.strip():
            return {}
        try:
            return json.loads(text, parse_constant=_reject_json_constant)
        except (ValueError, json.JSONDecodeError):
            raise _BadBody("请求体不是合法 JSON")

    # ------------------------------------------------------------------ 响应
    def _send_json(self, status: int, payload: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
        try:
            body = json.dumps(_json_safe(payload), ensure_ascii=False, default=str, separators=(",", ":"), allow_nan=False).encode("utf-8")
        except Exception:
            body = b'{"error":"INTERNAL_ERROR","message":"\\u54cd\\u5e94\\u5e8f\\u5217\\u5316\\u5931\\u8d25"}'
            status = 500
        headers = {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        self._send_encoded(status, body, headers, head=False)

    def _send_encoded(self, status: int, body: bytes, headers: Optional[Dict[str, str]] = None, *, head: bool = False) -> None:
        try:
            self.send_response(status)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            for key, value in SECURITY_HEADERS.items():
                self.send_header(key, value)
            self.end_headers()
            if not head and body and not (status == 204):
                self.wfile.write(body)
                try:
                    self.wfile.flush()
                except Exception:
                    pass
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            self.close_connection = True

    def _send_bytes(self, status: int, body: bytes, headers: Optional[Dict[str, str]] = None, *, head: bool = False) -> None:
        self._send_encoded(status, body, headers, head=head)

    # ------------------------------------------------------------------ 本地 API 安全边界
    def _auth_reject_reason(self, method: str, path: str) -> bool:
        """配置 token 时保护 API；远程绑定强制开启，健康检查保持公开。"""
        expected = str(getattr(self.server, "api_token", "") or "")
        if not expected:
            return False
        if method in ("GET", "HEAD") and path == "/api/health":
            return False
        values = self.headers.get_all("Authorization", []) or []
        if len(values) != 1:
            return True
        parts = str(values[0] or "").split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return True
        try:
            return not hmac.compare_digest(parts[1].encode("utf-8"), expected.encode("utf-8"))
        except Exception:
            return True

    def _security_reject_reason(self, method: str) -> Optional[str]:
        """校验 Host / Origin / Sec-Fetch-Site，阻止 DNS 重绑定与跨站请求伪造。

        默认只监听回环地址；适用于本机自动化客户端（curl/脚本/测试）。无 Origin 的客户端允许，
        但写接口仍必须使用 application/json（见 _read_json_body）。通配绑定不会自动把本机
        主机名或网卡地址加入 Host/Origin 白名单。
        """
        headers = self.headers
        actual_port = int(self.server.server_address[1])
        allowed_hosts = set(getattr(self.server, "allowed_hosts", None) or {"localhost", "127.0.0.1", "::1", "[::1]"})
        host_header = (headers.get("Host") or "").strip()
        if not host_header:
            return "缺少 Host 请求头"
        host_only = host_header
        port_part: Optional[str] = None
        if host_header.startswith("["):
            end = host_header.find("]")
            if end < 0:
                return "Host 请求头非法"
            host_only = host_header[1:end]
            rest = host_header[end + 1:]
            if rest:
                if not rest.startswith(":") or not rest[1:]:
                    return "Host 请求头非法"
                port_part = rest[1:]
        elif ":" in host_header:
            host_only, port_part = host_header.rsplit(":", 1)
        host_only = host_only.strip().lower().rstrip(".")
        if host_only not in allowed_hosts:
            return "Host 不在本机允许列表内"
        if port_part is not None and port_part != str(actual_port):
            return "Host 端口与本地服务不一致"

        origin = (headers.get("Origin") or "").strip()
        if origin:
            if origin.lower() == "null":
                return "拒绝不透明来源（Origin: null）"
            try:
                op = urlsplit(origin)
            except Exception:
                return "Origin 请求头非法"
            if op.scheme != "http" or not op.hostname:
                return "Origin 协议或主机非法"
            if op.username is not None or op.password is not None or op.path not in ("", "/") or op.query or op.fragment:
                return "Origin 请求头非法"
            if op.hostname.lower().rstrip(".") not in allowed_hosts:
                return "Origin 与本地服务不同源"
            try:
                origin_port = op.port
            except ValueError:
                return "Origin 端口非法"
            if origin_port is None:
                origin_port = 80
            if origin_port != actual_port:
                return "Origin 端口与本地服务不一致"

        site = (headers.get("Sec-Fetch-Site") or "").strip().lower()
        if method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS") and site and site not in ("same-origin", "none"):
            return "拒绝跨站写请求（Sec-Fetch-Site=%s）" % site
        return None


class _BodyTooLarge(Exception):
    pass


class _BadBody(Exception):
    pass


class _UnsupportedMediaType(Exception):
    pass


def _reject_json_constant(value: str) -> Any:
    """json.loads 的 parse_constant：拒绝 NaN / Infinity / -Infinity 非法 JSON 扩展。"""
    raise ValueError("非法数值常量: %s" % value)


def _json_safe(value: Any) -> Any:
    """把可能的非有限浮点转为 null，保证响应始终是严格合法的 JSON。"""
    import math

    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
class TradingFlowHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上 SO_REUSEADDR 允许第二个进程绑定同一端口并同时 LISTEN，导致两个实例状态分裂；
    # 这里关闭端口复用：端口被占用时 bind_server_with_fallback 会顺序探测下一个端口。
    allow_reuse_address = False
    request_queue_size = 64

    def __init__(self, server_address: Tuple[str, int], controller: Any) -> None:
        self.controller = controller
        remote_binding, api_token = _resolve_api_security(controller, server_address[0])
        self.remote_binding = remote_binding
        self.api_token = api_token
        self.base_url = ""
        self.allowed_hosts = _build_allowed_hosts(server_address[0])
        super().__init__(server_address, TradingFlowRequestHandler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        # 避免标准库把异常堆栈打到控制台（无控制台打包也应安静）；仅记入结构化错误日志
        try:
            import sys

            exc_type, exc_value, _tb = sys.exc_info()
            logger = getattr(getattr(self, "controller", None), "logger", None)
            if logger is not None and exc_type is not None:
                logger.error("errors", "HTTP 连接处理异常", {"error_type": exc_type.__name__, "error": str(exc_value)[:500]})
        except Exception:
            pass


def _pick_display_host(host: str) -> str:
    if host in ("0.0.0.0", "::", ""):
        return "127.0.0.1"
    return host


def _normalize_bind_host(host: str) -> str:
    value = str(host or "").strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    # IPv6 zone id 不参与回环判定或 Host 白名单比较。
    value = value.split("%", 1)[0]
    return value.lower().rstrip(".")


def _is_loopback_bind_host(host: str) -> bool:
    normalized = _normalize_bind_host(host)
    if not normalized:
        return False
    try:
        return bool(ipaddress.ip_address(normalized).is_loopback)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(normalized, None, type=socket.SOCK_STREAM)
    except Exception:
        return False
    if not infos:
        return False
    try:
        return all(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]).is_loopback for info in infos)
    except ValueError:
        return False


def _explicit_true(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def _resolve_api_security(controller: Any, bind_host: str) -> Tuple[bool, str]:
    """在 bind 前执行远程访问策略，失败时绝不监听 socket。"""
    app_cfg = getattr(controller, "app_config", {}) or {}
    if not isinstance(app_cfg, dict):
        app_cfg = {}
    remote_binding = not _is_loopback_bind_host(bind_host)
    configured = app_cfg.get("api_token")
    api_token = configured.strip() if isinstance(configured, str) else ""
    if not api_token:
        api_token = str(os.environ.get("TRADINGFLOW_API_TOKEN") or "").strip()
    if remote_binding and not _explicit_true(app_cfg.get("allow_remote")):
        raise PermissionError("拒绝绑定非回环地址：必须显式设置 allow_remote=true")
    if remote_binding and not api_token:
        raise PermissionError("拒绝远程监听：必须配置 api_token 或 TRADINGFLOW_API_TOKEN")
    return remote_binding, api_token


def _build_allowed_hosts(bind_host: str) -> set:
    """本机 Host 允许列表：回环 + 明确的绑定地址。

    默认绑定 127.0.0.1 时仅允许 localhost / 127.0.0.1 / ::1；这使 DNS 重绑定
    （evil.example 解析到 127.0.0.1 后带着 Host: evil.example 访问）被 403 拒绝。
    0.0.0.0 / :: 等通配绑定同样只保留回环别名，绝不自动放行本机主机名或网卡地址。
    """
    allowed = {"localhost", "127.0.0.1", "::1", "[::1]"}
    host = _normalize_bind_host(bind_host)
    if host and host not in ("0.0.0.0", "::", "*"):
        allowed.add(host)
        if ":" in host:
            allowed.add("[" + host + "]")
    return allowed


def create_server(controller: Any, host: Optional[str] = None, port: Optional[int] = None) -> TradingFlowHTTPServer:
    """创建并绑定 HTTP 服务器（不启动 serve_forever）。port=0 时由系统分配。"""
    app_cfg = getattr(controller, "app_config", {}) or {}
    bind_host = host if host is not None else str(app_cfg.get("host") or "127.0.0.1")
    bind_port = int(port if port is not None else (app_cfg.get("port") or 8765))
    _resolve_api_security(controller, bind_host)
    server = TradingFlowHTTPServer((bind_host, bind_port), controller)
    actual_port = int(server.server_address[1])
    display_host = _pick_display_host(bind_host)
    server.base_url = "http://%s:%d" % (display_host, actual_port)
    return server


def bind_server_with_fallback(controller: Any, host: Optional[str] = None, port: Optional[int] = None, attempts: int = 10) -> TradingFlowHTTPServer:
    """优先绑定指定端口；被占用时尝试后续端口（最多 attempts 个），避免启动失败。"""
    app_cfg = getattr(controller, "app_config", {}) or {}
    bind_host = host if host is not None else str(app_cfg.get("host") or "127.0.0.1")
    first_port = int(port if port is not None else (app_cfg.get("port") or 8765))
    # 安全策略错误不是端口占用，不能进入逐个端口重试。
    _resolve_api_security(controller, bind_host)
    last_exc: Optional[BaseException] = None
    for offset in range(max(1, attempts)):
        candidate = first_port + offset
        if candidate > 65535:
            break
        try:
            server = TradingFlowHTTPServer((bind_host, candidate), controller)
            display_host = _pick_display_host(bind_host)
            server.base_url = "http://%s:%d" % (display_host, int(server.server_address[1]))
            if offset > 0:
                try:
                    controller.logger.warning("system", "端口 %d 被占用，已改用端口 %d" % (first_port, candidate), {"requested_port": first_port, "port": candidate})
                except Exception:
                    pass
            return server
        except PermissionError:
            raise
        except OSError as exc:
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    raise OSError("无法绑定端口 %d" % first_port)


def start_server_thread(server: TradingFlowHTTPServer, name: str = "tradingflow-http") -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, name=name, daemon=True)
    thread.start()
    return thread


def shutdown_server(server: TradingFlowHTTPServer) -> None:
    try:
        server.shutdown()
    except Exception:
        pass
    try:
        server.server_close()
    except Exception:
        pass


__all__ = [
    "TradingFlowHTTPServer",
    "TradingFlowRequestHandler",
    "ROUTES",
    "MAX_BODY_BYTES",
    "create_server",
    "bind_server_with_fallback",
    "start_server_thread",
    "shutdown_server",
]
