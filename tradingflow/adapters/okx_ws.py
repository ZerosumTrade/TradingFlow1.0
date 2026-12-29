"""OKX 公共行情 WebSocket（可选增强；私有 WS 不实现）。

* **延迟导入** ``websockets``：未安装/导入失败时本模块仍可正常导入，``start()`` 返回
  ``False``，由 ``OkxExchange`` 静默降级为 REST 轮询。
* 连接 ``endpoints[env].ws_public``，订阅 ``{"channel": "tickers", "instId": ...}``；
  只读公共频道，不涉及任何凭证。
* 后台 daemon 线程里运行 asyncio 事件循环；断线自动重连（指数退避）；``stop()``
  置位停止事件并关闭连接，最多等待 ``recv_timeout`` 收尾。
* 收到的原始 ticker 行交给 ``on_ticker(row)`` 回调（由 OkxExchange 映射并缓存）；
  本模块不解释业务字段，避免与 REST 映射逻辑重复。
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional

__all__ = ["OkxPublicWebSocket", "websockets_available"]

_MISSING_MSG = "websockets 未安装或不可用"


def websockets_available() -> bool:
    """探测 websockets 是否可用（导入失败绝不抛出）。"""
    try:
        import websockets  # type: ignore  # noqa: F401

        return True
    except Exception:
        return False


def _emit(logger: Any, level: str, message: str, data: Optional[dict] = None) -> None:
    if logger is None:
        return
    payload = data or {}
    try:
        log_fn = getattr(logger, "log", None)
        if callable(log_fn):
            try:
                log_fn("market", message, payload, level=level)
            except TypeError:
                log_fn("market", message, payload)
            return
        fn = getattr(logger, str(level).lower(), None)
        if callable(fn):
            try:
                fn("market", message, payload)
            except TypeError:
                fn(message, payload)
    except Exception:
        pass


class OkxPublicWebSocket:
    """OKX 公共 tickers 订阅客户端（一个后台线程 + 一个 asyncio 循环）。"""

    def __init__(
        self,
        url: str,
        inst_ids: List[str],
        on_ticker: Optional[Callable[[Dict[str, Any]], None]] = None,
        logger: Any = None,
        *,
        ping_interval: float = 20.0,
        ping_timeout: float = 20.0,
        connect_timeout: float = 10.0,
        recv_timeout: float = 0.5,
        reconnect_delay: float = 1.0,
        max_reconnect_delay: float = 15.0,
        transport: Any = None,
        proxy: Any = "auto",
        dynamic_subscriptions: bool = True,
    ) -> None:
        self.url = str(url or "").strip()
        self.inst_ids = [str(i) for i in (inst_ids or []) if i]
        self.on_ticker = on_ticker
        self.logger = logger
        self.ping_interval = max(5.0, float(ping_interval or 20.0))
        self.ping_timeout = max(5.0, float(ping_timeout or 20.0))
        self.connect_timeout = max(1.0, float(connect_timeout or 10.0))
        self.recv_timeout = max(0.1, float(recv_timeout or 0.5))
        self.reconnect_delay = max(0.2, float(reconnect_delay or 1.0))
        self.max_reconnect_delay = max(self.reconnect_delay, float(max_reconnect_delay or 15.0))
        self.dynamic_subscriptions = bool(dynamic_subscriptions)
        self._owned_transport: Any = None
        if transport is not None:
            self._transport = transport
        else:
            # 延迟导入避免 okx.py ↔ okx_ws.py 循环；独立 WS 客户端也复用 REST 的同一套路由实现。
            try:
                from .okx import UrllibTransport

                parts = urllib.parse.urlsplit(self.url)
                self._transport = UrllibTransport(
                    default_timeout=self.connect_timeout,
                    proxy=proxy,
                    target_host=parts.hostname or "openapi.okx.com",
                    request_deadline_sec=min(self.connect_timeout, 1.8),
                    proxy_refresh_sec=60.0,
                )
                self._owned_transport = self._transport
            except Exception:
                self._transport = None

        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws: Any = None
        self._lock = threading.Lock()
        self._connected = False
        self._reconnect_count = 0
        self._last_message_ms = 0
        self._error_count = 0
        self._subscription_lock = threading.RLock()
        self._desired_inst_ids: List[str] = list(self.inst_ids)
        self._last_connect_ms: Optional[float] = None
        self._route = ""
        self._route_source = ""

    # ------------------------------------------------------------ 生命周期
    def available(self) -> bool:
        return websockets_available() and bool(self.url) and bool(self.inst_ids)

    def start(self) -> bool:
        """启动后台线程；websockets 缺失、URL/订阅为空或线程已活着时返回 False/True。

        永不抛异常（连接失败由线程内部退避重试，REST 仍可用）。
        """
        if not self.available():
            _emit(self.logger, "info", "OKX 公共 WS 跳过（websockets 不可用或配置缺失），使用 REST 行情")
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True
            self._stop.clear()
            thread = threading.Thread(target=self._thread_main, name="tradingflow-okx-ws", daemon=True)
            self._thread = thread
        thread.start()
        return True

    def stop(self, timeout: float = 3.0) -> None:
        """停止并关闭连接（幂等，不抛异常）。"""
        self._stop.set()
        loop: Optional[asyncio.AbstractEventLoop] = None
        ws: Any = None
        with self._lock:
            loop = self._loop
            ws = self._ws
        if loop is not None and ws is not None:
            try:
                fut = asyncio.run_coroutine_threadsafe(ws.close(), loop)
                fut.result(timeout=1.0)
            except Exception:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            try:
                thread.join(timeout=timeout)
            except RuntimeError:
                pass
        with self._lock:
            self._connected = False
            self._ws = None
            self._loop = None
        if self._owned_transport is not None:
            try:
                self._owned_transport.close()
            except Exception:
                pass

    def is_connected(self) -> bool:
        with self._lock:
            return bool(self._connected)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "available": websockets_available(),
                "enabled": self._thread is not None,
                "connected": bool(self._connected),
                "url": self.url,
                "subscriptions": list(self.inst_ids),
                "reconnect_count": self._reconnect_count,
                "last_message_ms": self._last_message_ms,
                "error_count": self._error_count,
                "rest_fallback": True,
                "route": self._route,
                "route_source": self._route_source,
                "last_connect_ms": self._last_connect_ms,
            }

    def set_subscriptions(self, inst_ids: List[str]) -> None:
        """动态更新订阅；连接中发送 subscribe/unsubscribe，未连接时仅保存目标集合。"""
        if not self.dynamic_subscriptions:
            return
        desired: List[str] = []
        for value in inst_ids or []:
            text = str(value or "").strip()
            if text and text not in desired:
                desired.append(text)
        with self._subscription_lock:
            old = set(self._desired_inst_ids)
            new = set(desired)
            added = [value for value in desired if value not in old]
            removed = [value for value in self._desired_inst_ids if value not in new]
            self._desired_inst_ids = desired
            self.inst_ids = list(desired)
            loop = self._loop
            ws = self._ws
        if (added or removed) and loop is not None and ws is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._send_subscription_delta(added, removed), loop)
            except Exception:
                pass

    def subscribe(self, inst_id: str) -> None:
        with self._subscription_lock:
            values = list(self._desired_inst_ids)
        if str(inst_id) not in values:
            values.append(str(inst_id))
            self.set_subscriptions(values)

    def unsubscribe(self, inst_id: str) -> None:
        with self._subscription_lock:
            values = [value for value in self._desired_inst_ids if value != str(inst_id)]
        self.set_subscriptions(values)

    async def _send_subscription_delta(self, added: List[str], removed: List[str]) -> None:
        ws = self._ws
        if ws is None:
            return
        if removed:
            await ws.send(json.dumps({"op": "unsubscribe", "args": [{"channel": "tickers", "instId": value} for value in removed]}, separators=(",", ":")))
        if added:
            await ws.send(json.dumps({"op": "subscribe", "args": [{"channel": "tickers", "instId": value} for value in added]}, separators=(",", ":")))

    # ------------------------------------------------------------ 线程入口
    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as exc:  # 后台线程绝不向外抛
            self._error_count += 1
            _emit(self.logger, "warning", "OKX 公共 WS 线程退出", {"error": type(exc).__name__})
        finally:
            with self._lock:
                self._connected = False
                self._ws = None
                self._loop = None
            if self._owned_transport is not None:
                try:
                    self._owned_transport.close()
                except Exception:
                    pass

    async def _run(self) -> None:
        try:
            import websockets  # 延迟导入：缺包时模块仍可导入
        except Exception:
            _emit(self.logger, "info", "websockets 不可用，OKX 公共 WS 降级为 REST")
            return
        delay = self.reconnect_delay
        while not self._stop.is_set():
            ws = None
            try:
                ws = await self._connect(websockets)
                with self._lock:
                    self._ws = ws
                    self._loop = asyncio.get_running_loop()
                    self._connected = True
                delay = self.reconnect_delay
                with self._subscription_lock:
                    subscriptions = list(self._desired_inst_ids)
                subscribe = {
                    "op": "subscribe",
                    "args": [{"channel": "tickers", "instId": inst_id} for inst_id in subscriptions],
                }
                await ws.send(json.dumps(subscribe, separators=(",", ":")))
                _emit(self.logger, "info", "OKX 公共 WS 已连接", {"subscriptions": len(subscriptions), "route": self._route, "route_source": self._route_source})
                while not self._stop.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=self.recv_timeout)
                    except asyncio.TimeoutError:
                        continue
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        # 连接异常：跳出内层，触发重连
                        raise
                    self._handle_message(raw)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if not self._stop.is_set():
                    self._error_count += 1
                    _emit(
                        self.logger,
                        "warning",
                        "OKX 公共 WS 连接中断，稍后重连（REST 仍可用）",
                        {"error": type(exc).__name__, "retry_in_sec": round(delay, 2)},
                    )
            finally:
                with self._lock:
                    self._connected = False
                    self._ws = None
                    self._loop = None
                if ws is not None:
                    try:
                        await ws.close()
                    except Exception:
                        pass
            if self._stop.is_set():
                break
            # 可被 stop() 快速打断的退避等待
            waited = 0.0
            while waited < delay and not self._stop.is_set():
                step = min(0.2, delay - waited)
                await asyncio.sleep(step)
                waited += step
            delay = min(delay * 2.0, self.max_reconnect_delay)
            if not self._stop.is_set():
                self._reconnect_count += 1

    async def _connect(self, websockets: Any) -> Any:
        """通过共享 transport 的 TCP/CONNECT 路由连接；websockets 13.1 自身不支持 proxy 参数。"""
        kwargs: Dict[str, Any] = {
            "ping_interval": self.ping_interval,
            "ping_timeout": self.ping_timeout,
            "close_timeout": 2,
            "open_timeout": self.connect_timeout,
            "max_queue": 256,
        }
        opener = getattr(self._transport, "open_socket", None)
        if not callable(opener):
            return await websockets.connect(self.url, **kwargs)
        parts = urllib.parse.urlsplit(self.url)
        host = parts.hostname or ""
        port = int(parts.port or (443 if parts.scheme == "wss" else 80))
        scheme = "https" if parts.scheme == "wss" else "http"
        started = time.perf_counter()
        sock = None
        try:
            sock, route = await asyncio.wait_for(
                asyncio.to_thread(opener, host, port, scheme, self.connect_timeout),
                timeout=self.connect_timeout + 0.5,
            )
            self._last_connect_ms = round((time.perf_counter() - started) * 1000.0, 3)
            self._route = str(route.get("route") or route.get("display") or ("direct" if route.get("direct") else ""))
            self._route_source = str(route.get("source") or "")
            kwargs["sock"] = sock
            if parts.scheme == "wss":
                context = getattr(self._transport, "_ssl_context", None)
                kwargs["ssl"] = context if context is not None else True
                kwargs["server_hostname"] = host
            return await websockets.connect(self.url, **kwargs)
        except Exception as exc:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
            reporter = getattr(self._transport, "_report_route_error", None)
            info_getter = getattr(self._transport, "proxy_info", None)
            if callable(reporter) and callable(info_getter):
                try:
                    info = info_getter() or {}
                    key = str(info.get("route") or info.get("display") or ("direct" if info.get("direct") else ""))
                    reporter(key, exc)
                except Exception:
                    pass
            raise

    # ------------------------------------------------------------ 消息处理
    def _handle_message(self, raw: Any) -> None:
        try:
            if isinstance(raw, (bytes, bytearray)):
                raw = raw.decode("utf-8", "replace")
            msg = json.loads(raw)
        except Exception:
            return
        if not isinstance(msg, dict):
            return
        event = msg.get("event")
        if event == "error":
            self._error_count += 1
            _emit(
                self.logger,
                "warning",
                "OKX 公共 WS 返回错误",
                {"code": msg.get("code"), "msg": str(msg.get("msg") or "")[:200]},
            )
            return
        data = msg.get("data")
        if not isinstance(data, list):
            return
        self._last_message_ms = int(time.time() * 1000)
        for row in data:
            if not isinstance(row, dict):
                continue
            if self.on_ticker is not None:
                try:
                    self.on_ticker(row)
                except Exception:
                    self._error_count += 1
