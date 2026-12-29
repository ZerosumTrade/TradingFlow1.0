# -*- coding: utf-8 -*-
"""OKX 传输层：代理自动探测 / 直连兼容 / HTTP 长连接复用 / POST 不自动重试（离线测试，绝不联网）。"""
from __future__ import annotations

import http.client
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tradingflow.adapters import okx as okxmod
from tradingflow.adapters.okx import UrllibTransport, resolve_proxy

_PROXY_ENV_KEYS = (
    "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy",
)


@pytest.fixture
def clean_proxy_env(monkeypatch):
    for key in _PROXY_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(okxmod, "_system_proxy", lambda host: None)
    return monkeypatch


# ---------------------------------------------------------------- 代理解析（纯逻辑）
def test_proxy_auto_without_any_proxy_is_direct(clean_proxy_env):
    info = resolve_proxy("auto", "openapi.okx.com", local_ports=())
    assert info["direct"] is True and info["source"] == "direct"


def test_proxy_direct_and_explicit_config(clean_proxy_env):
    assert resolve_proxy("direct", "openapi.okx.com", local_ports=())["source"] == "config-direct"
    assert resolve_proxy("off", "openapi.okx.com", local_ports=())["direct"] is True
    info = resolve_proxy("http://127.0.0.1:7897", "openapi.okx.com", local_ports=())
    assert not info.get("direct") and info["host"] == "127.0.0.1" and info["port"] == 7897
    assert info["source"] == "config" and info["display"] == "127.0.0.1:7897"
    # host:port 无 scheme 也接受
    info2 = resolve_proxy("127.0.0.1:7899", "openapi.okx.com", local_ports=())
    assert info2["port"] == 7899
    # SOCKS 显式配置不支持 → 直连，不崩溃
    assert resolve_proxy("socks5://127.0.0.1:10808", "openapi.okx.com", local_ports=())["direct"] is True


def test_proxy_env_takes_priority_and_sanitizes_credentials(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://alice:secret123@127.0.0.1:8888")
    info = resolve_proxy("auto", "openapi.okx.com", local_ports=())
    assert info["host"] == "127.0.0.1" and info["port"] == 8888
    assert info["source"] == "env:HTTPS_PROXY"
    assert info["username"] == "alice" and info["password"] == "secret123"
    tr = UrllibTransport(proxy="http://alice:secret123@127.0.0.1:8888", target_host="openapi.okx.com")
    pub = tr.proxy_info()
    assert pub["display"] == "127.0.0.1:8888" and pub["source"] == "config"
    assert "username" not in pub and "password" not in pub and "secret123" not in str(pub)


def test_proxy_respects_no_proxy(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://127.0.0.1:7897")
    clean_proxy_env.setenv("NO_PROXY", "localhost,.okx.com,127.0.0.1")
    info = resolve_proxy("auto", "openapi.okx.com", local_ports=())
    assert info["direct"] is True and info["source"] == "no_proxy"


def test_proxy_local_auto_probe_detects_http_connect_proxy(clean_proxy_env):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    seen = []

    def serve():
        try:
            conn, _ = srv.accept()
            data = conn.recv(1024)
            seen.append(data)
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            time.sleep(0.05)
            conn.close()
        finally:
            srv.close()

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    info = resolve_proxy("auto", "openapi.okx.com", local_ports=(port,))
    th.join(timeout=2)
    assert info["source"] == "local-auto" and info["host"] == "127.0.0.1" and info["port"] == port
    # 探测发送的是 HTTP CONNECT（不会误把 SOCKS 端口当 HTTP 代理）
    assert seen and seen[0].startswith(b"CONNECT openapi.okx.com:443 HTTP/1.1")
    assert info["display"] == "127.0.0.1:%d" % port


# ---------------------------------------------------------------- 长连接 / 不重试 POST
class _KeepAliveHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    connections = 0

    def setup(self):
        super().setup()
        type(self).connections += 1

    def do_GET(self):
        if "slow" in self.path:
            time.sleep(0.08)
        body = b'{"code":"0","data":[{"ok":true}]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_transport_reuses_keepalive_connection_for_get():
    _KeepAliveHandler.connections = 0
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _KeepAliveHandler)
    srv.daemon_threads = True
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    tr = UrllibTransport(proxy="direct", default_timeout=3.0)
    try:
        url = "http://127.0.0.1:%d/api/v5/public/time" % srv.server_port
        r1 = tr.request("GET", url)
        r2 = tr.request("GET", url)
        r3 = tr.request("GET", url)
        assert r1.status == 200 and r2.status == 200 and r3.status == 200
        assert '"ok":true' in r1.text
        # 三次 GET 复用同一条 TCP 连接（无代理环境直连同样复用）
        assert _KeepAliveHandler.connections == 1
    finally:
        tr.close()
        srv.shutdown()
        srv.server_close()


def test_transport_does_not_retry_post_when_connection_closes():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]
    accepts = []

    def serve():
        try:
            conn, _ = srv.accept()
            accepts.append(1)
            try:
                conn.recv(4096)
            except Exception:
                pass
            conn.close()
        finally:
            srv.close()

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    tr = UrllibTransport(proxy="direct", default_timeout=2.0)
    try:
        url = "http://127.0.0.1:%d/api/v5/trade/order" % port
        with pytest.raises((OSError, http.client.HTTPException)):
            tr.request("POST", url, headers={"Content-Type": "application/json"}, body='{"instId":"BTC-USDT-SWAP"}')
        th.join(timeout=2)
        # 下单 POST 绝不自动重试：服务端只接受过一次连接
        assert len(accepts) == 1
    finally:
        tr.close()


def test_transport_concurrent_get_from_multiple_threads_all_succeed():
    """真实引擎有行情/策略/保护/UI 多线程并发请求：http.client 连接不可共享，必须每线程独立连接。"""
    _KeepAliveHandler.connections = 0
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _KeepAliveHandler)
    srv.daemon_threads = True
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    tr = UrllibTransport(proxy="direct", default_timeout=3.0)
    url = "http://127.0.0.1:%d/api/v5/slow/balance" % srv.server_port
    barrier = threading.Barrier(7)
    errors = []
    statuses = []
    lock = threading.Lock()

    def worker():
        try:
            barrier.wait(timeout=3)
            for _ in range(3):
                r = tr.request("GET", url)
                with lock:
                    statuses.append(r.status)
        except Exception as exc:  # noqa: BLE001
            with lock:
                errors.append("%s: %s" % (type(exc).__name__, exc))

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(6)]
    for t in threads:
        t.start()
    barrier.wait(timeout=3)
    for t in threads:
        t.join(timeout=10)
    try:
        assert errors == [], errors
        assert len(statuses) == 18 and all(s == 200 for s in statuses)
        # 6 个线程各建一条长连接（连接数不应退化为 18，也不应并发共享 1 条而报错）
        assert 2 <= _KeepAliveHandler.connections <= 6
    finally:
        tr.close()
        srv.shutdown()
        srv.server_close()


def test_transport_pool_is_shared_and_reused_across_threads():
    """连接归还到共享空闲池：不同线程串行请求可复用同一条已建立的长连接。"""
    _KeepAliveHandler.connections = 0
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _KeepAliveHandler)
    srv.daemon_threads = True
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    tr = UrllibTransport(proxy="direct", default_timeout=3.0)
    url = "http://127.0.0.1:%d/api/v5/public/time" % srv.server_port
    out = []

    def worker():
        out.append(tr.request("GET", url).status)

    try:
        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=5)
        r2 = tr.request("GET", url)  # 主线程借用同一空闲池中的连接
        assert out == [200] and r2.status == 200
        assert _KeepAliveHandler.connections == 1
    finally:
        tr.close()
        srv.shutdown()
        srv.server_close()
