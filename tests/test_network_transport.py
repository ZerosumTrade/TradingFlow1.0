# -*- coding: utf-8 -*-
"""阶段3网络传输离线测试：路由竞速/刷新、deadline、限速、WS 代理、指标与 warmup 回收。"""
from __future__ import annotations

import asyncio
import json
import select
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from tradingflow.adapters import okx as okxmod
from tradingflow.adapters.okx import HttpResponse, OkxExchange, UrllibTransport, _TokenBucket, resolve_proxy, resolve_proxy_candidates
from tradingflow.adapters.okx_ws import OkxPublicWebSocket


def _wait_until(predicate, timeout=3.0, interval=0.02):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


def _clean_proxy_env(monkeypatch):
    for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(okxmod, "_system_proxy", lambda host: None)


def _route(host, port, source):
    return {"host": host, "port": port, "username": "", "password": "", "display": "%s:%d" % (host, port), "source": source}


def test_candidate_priority_keeps_legacy_first_route(monkeypatch):
    _clean_proxy_env(monkeypatch)
    monkeypatch.setattr(okxmod, "_env_proxy", lambda host: _route("127.0.0.1", 8888, "env:HTTPS_PROXY"))
    monkeypatch.setattr(okxmod, "_system_proxy", lambda host: _route("127.0.0.1", 7890, "system"))
    monkeypatch.setattr(okxmod, "_probe_local_proxies", lambda *args, **kwargs: [7897, 7891])
    candidates = resolve_proxy_candidates("auto", "openapi.okx.com", local_ports=())
    assert [row["source"] for row in candidates] == ["env:HTTPS_PROXY", "system", "local-auto", "local-auto", "direct"]
    assert candidates[-1]["direct"] is True
    # 旧 resolve_proxy 仍返回优先级最高候选，行为兼容。
    assert resolve_proxy("auto", "openapi.okx.com", local_ports=())["source"] == "env:HTTPS_PROXY"
    # 系统 bypass 不能压过更高优先级的环境代理。
    monkeypatch.setattr(okxmod, "_system_proxy", lambda host: {"direct": True, "source": "system-bypass", "display": "direct (system bypass)"})
    candidates = resolve_proxy_candidates("auto", "openapi.okx.com", local_ports=())
    assert [row["source"] for row in candidates] == ["env:HTTPS_PROXY", "system-bypass"]
    assert resolve_proxy("auto", "openapi.okx.com", local_ports=())["source"] == "env:HTTPS_PROXY"


def test_auto_route_race_selects_latency_and_refreshes_with_hysteresis(monkeypatch):
    proxy = _route("127.0.0.1", 7897, "local-auto")
    direct = {"direct": True, "source": "direct", "display": "direct"}
    monkeypatch.setattr(okxmod, "resolve_proxy_candidates", lambda *args, **kwargs: [dict(proxy), dict(direct)])
    tr = UrllibTransport(proxy="auto", proxy_refresh_sec=0, request_deadline_sec=1.0)
    try:
        monkeypatch.setattr(tr, "_race_health", lambda candidates, host, port, scheme: [
            {"key": "127.0.0.1:7897", "ok": True, "latency_ms": 180.0},
            {"key": "direct", "ok": True, "latency_ms": 40.0},
        ])
        assert tr.proxy_info()["direct"] is True
        # 代理延迟降到 20ms（明显优于 40ms），下一次刷新切换。
        monkeypatch.setattr(tr, "_race_health", lambda candidates, host, port, scheme: [
            {"key": "127.0.0.1:7897", "ok": True, "latency_ms": 20.0},
            {"key": "direct", "ok": True, "latency_ms": 40.0},
        ])
        tr._refresh_routes(force=True)
        info = tr.proxy_info()
        assert info["direct"] is False and info["source"] == "local-auto"
        assert info["candidate_count"] == 2
    finally:
        tr.close()


@pytest.mark.parametrize(
    "region,env,rest,ws_public,ws_private",
    [
        ("global", "live", "https://openapi.okx.com", "wss://ws.okx.com/ws/v5/public", "wss://ws.okx.com/ws/v5/private"),
        ("global", "demo", "https://openapi.okx.com", "wss://wspap.okx.com/ws/v5/public", "wss://wspap.okx.com/ws/v5/private"),
        ("us", "live", "https://us.okx.com", "wss://wsus.okx.com/ws/v5/public", "wss://wsus.okx.com/ws/v5/private"),
        ("us", "demo", "https://us.okx.com", "wss://wsuspap.okx.com/ws/v5/public", "wss://wsuspap.okx.com/ws/v5/private"),
        ("eea", "live", "https://eea.okx.com", "wss://wseea.okx.com/ws/v5/public", "wss://wseea.okx.com/ws/v5/private"),
        ("eea", "demo", "https://eea.okx.com", "wss://wseeapap.okx.com/ws/v5/public", "wss://wseeapap.okx.com/ws/v5/private"),
    ],
)
def test_official_region_endpoints(region, env, rest, ws_public, ws_private):
    got = okxmod.resolve_okx_endpoints({"api_region": region}, env)
    assert got == {"region": region, "rest": rest, "ws_public": ws_public, "ws_private": ws_private}


def test_legacy_ws_8443_is_normalized_to_443_and_explicit_override_wins():
    cfg = {
        "api_region": "global",
        "endpoints": {"demo": {"rest": "https://old.example", "ws_public": "wss://old.example:8443/ws/v5/public?x=1"}},
    }
    got = okxmod.resolve_okx_endpoints(cfg, "demo")
    assert got["rest"] == "https://old.example"
    assert got["ws_public"] == "wss://old.example/ws/v5/public?x=1"
    assert ":8443" not in got["ws_public"]
    override = dict(cfg, rest="https://custom.example", ws_public="wss://custom.example:8443/ws/v5/public")
    got2 = okxmod.resolve_okx_endpoints(override, "demo")
    assert got2["rest"] == "https://custom.example"
    assert got2["ws_public"] == "wss://custom.example/ws/v5/public"


def test_invalid_okx_region_is_rejected_before_network():
    with pytest.raises(okxmod.ExchangeError) as ei:
        okxmod.resolve_okx_endpoints({"api_region": "mars"}, "live")
    assert ei.value.code == "INVALID_CONFIG"


def test_route_failure_switches_future_requests_but_never_resubmits_post(monkeypatch):
    proxy = _route("127.0.0.1", 7897, "local-auto")
    direct = {"direct": True, "source": "direct", "display": "direct"}
    monkeypatch.setattr(okxmod, "resolve_proxy_candidates", lambda *args, **kwargs: [dict(proxy), dict(direct)])
    tr = UrllibTransport(proxy="auto", proxy_refresh_sec=0, request_deadline_sec=1.0)
    calls = []

    class FailConnection:
        def __init__(self):
            self.sock = None
            self.timeout = 1.0

        def request(self, *args, **kwargs):
            calls.append(1)
            raise ConnectionResetError("closed")

        def close(self):
            pass

    monkeypatch.setattr(tr, "_race_health", lambda candidates, host, port, scheme: [
        {"key": "127.0.0.1:7897", "ok": True, "latency_ms": 10.0},
        {"key": "direct", "ok": True, "latency_ms": 30.0},
    ])
    monkeypatch.setattr(tr, "_acquire", lambda *args, **kwargs: (("key",), FailConnection(), False))
    try:
        assert tr.proxy_info()["direct"] is False
        with pytest.raises(ConnectionResetError):
            tr.request("POST", "https://openapi.okx.com/api/v5/trade/order", body="{}")
        assert len(calls) == 1  # POST 只提交一次
        # 故障切换只影响后续请求，不重复提交刚才的 POST。
        assert tr.proxy_info()["direct"] is True
    finally:
        tr.close()


def test_local_proxy_probe_is_parallel_and_budgeted(monkeypatch):
    def slow_probe(host, port, timeout):
        time.sleep(min(0.20, max(0.0, timeout)))
        return False

    monkeypatch.setattr(okxmod, "_probe_local_proxy_port", slow_probe)
    started = time.monotonic()
    found = okxmod._probe_local_proxies(ports=(7897, 7890, 7891, 7899, 10809, 20171, 8080, 8888, 1080), timeout=0.18, budget=0.30)
    elapsed = time.monotonic() - started
    assert found == []
    assert elapsed < 0.50, "9 个端口不得串行探测（旧实现最坏约 1.6s）"


class _DeadlineHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    stale_count = 0

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
            pass

    def do_GET(self):
        if self.path.startswith("/stale"):
            type(self).stale_count += 1
            if type(self).stale_count == 1:
                self.close_connection = True
                return
            time.sleep(0.50)
        elif self.path.startswith("/slow"):
            time.sleep(0.50)
        body = b'{"code":"0","data":[]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, OSError):
            pass

    def log_message(self, *args):
        pass


def test_total_deadline_and_stale_get_retry_share_one_budget():
    _DeadlineHandler.stale_count = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _DeadlineHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    tr = UrllibTransport(proxy="direct", default_timeout=2.0, request_deadline_sec=0.20)
    base = "http://127.0.0.1:%d" % server.server_port
    try:
        started = time.monotonic()
        with pytest.raises((TimeoutError, socket.timeout)):
            tr.request("GET", base + "/slow")
        assert time.monotonic() - started < 0.45

        _DeadlineHandler.stale_count = 0
        started = time.monotonic()
        with pytest.raises((TimeoutError, socket.timeout)):
            tr.request("GET", base + "/stale")
        elapsed = time.monotonic() - started
        assert _DeadlineHandler.stale_count == 2  # 陈旧连接只安全重试一次
        assert elapsed < 0.50  # 第二次请求使用剩余预算，不重新获得 0.20s
    finally:
        tr.close()
        server.shutdown()
        server.server_close()


def test_dns_resolution_is_inside_total_deadline(monkeypatch):
    def slow_dns(*args, **kwargs):
        time.sleep(0.50)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", slow_dns)
    tr = UrllibTransport(proxy="direct", request_deadline_sec=0.10, dns_cache_sec=0)
    try:
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            tr.request("GET", "https://does-not-resolve.invalid/api/v5/public/time")
        assert time.monotonic() - started < 0.30
    finally:
        tr.close()


def test_token_bucket_public_private_rates_and_deadline():
    now = [0.0]
    bucket = _TokenBucket(2, 2.0, clock=lambda: now[0])
    assert bucket.acquire(timeout=0.01) == 0.0
    assert bucket.acquire(timeout=0.01) == 0.0
    with pytest.raises(TimeoutError):
        bucket.acquire(timeout=0.10)
    now[0] = 1.0
    assert bucket.acquire(timeout=0.01) == 0.0
    snapshot = bucket.snapshot()
    assert snapshot["rate_per_window"] == 2 and snapshot["window_sec"] == 2.0
    assert snapshot["wait_count"] == 0


def test_adapter_uses_configured_public_private_token_buckets(monkeypatch, tmp_path):
    for key, value in {
        "OKX_DEMO_API_KEY": "key",
        "OKX_DEMO_API_SECRET": "secret",
        "OKX_DEMO_API_PASSPHRASE": "pass",
    }.items():
        monkeypatch.setenv(key, value)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MetricsHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    transport = UrllibTransport(proxy="direct", request_deadline_sec=1.8)
    ex = OkxExchange(
        {
            "environment": "demo",
            "rest": "http://127.0.0.1:%d" % server.server_port,
            "verify_on_connect": False,
            "rate_limit": {"public_per_2s": 2, "private_per_2s": 1},
        },
        [{"symbol": "BTC-USDT-SWAP"}],
        config_dir=tmp_path,
        transport=transport,
    )
    try:
        ex._request("GET", "/api/v5/public/time")
        ex._request("GET", "/api/v5/public/time")
        started = time.monotonic()
        ex._request("GET", "/api/v5/public/time")
        assert time.monotonic() - started >= 0.75  # 第 3 次公共请求等待约 1s
        started = time.monotonic()
        ex._request("GET", "/api/v5/account/balance", auth=True)
        assert time.monotonic() - started < 0.40  # 私有桶独立，不被公共桶阻塞
        metrics = ex.network_metrics()
        assert metrics["rate_limit"]["enabled"] is True
        assert metrics["rate_limit"]["public"]["rate_per_window"] == 2
        assert metrics["rate_limit"]["private"]["rate_per_window"] == 1
        assert metrics["rate_limit"]["public"]["wait_count"] >= 1
    finally:
        ex.disconnect()
        server.shutdown()
        server.server_close()


def test_proxy_state_refreshes_periodically(monkeypatch):
    monkeypatch.setattr(okxmod, "resolve_proxy_candidates", lambda *args, **kwargs: [{"direct": True, "source": "direct", "display": "direct"}])
    tr = UrllibTransport(proxy="auto", proxy_refresh_sec=0.05, request_deadline_sec=1.0)
    try:
        tr._proxy()
        first = tr._route_refreshed_at
        with tr._route_init_lock:
            started = time.monotonic()
            assert tr._proxy()["direct"] is True
            assert time.monotonic() - started < 0.05  # 后台刷新不阻塞正常请求
        assert _wait_until(lambda: tr._route_refreshed_at > first + 0.03, timeout=1.0)
    finally:
        tr.close()


class _MetricsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
            pass

    def do_GET(self):
        code = 429 if self.path.startswith("/limited") else 200
        body = b'{"code":"0","data":[]}'
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_metrics_route_timings_pool_percentiles_and_http_code():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MetricsHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    tr = UrllibTransport(proxy="direct", request_deadline_sec=1.0)
    url = "http://127.0.0.1:%d/api/v5/public/time" % server.server_port
    try:
        for _ in range(3):
            assert tr.request("GET", url).status == 200
        metrics = tr.network_metrics()
        assert metrics["sample_count"] == 3
        assert metrics["p50_ms"] is not None and metrics["p95_ms"] is not None
        assert metrics["p95_ms"] >= metrics["p50_ms"]
        counters = metrics["counters"]
        assert counters["pool_hits"] == 2 and counters["pool_misses"] == 1
        assert counters["new_connections"] == 1 and counters["reused_connections"] == 2
        last = metrics["last"]
        assert last["route"] == "direct" and last["source"] == "config-direct"
        assert last["endpoint_class"] == "public-read" and last["http_code"] == 200
        assert {"dns_ms", "connect_ms", "tls_ms", "ttfb_ms", "total_ms"} <= set(last)
        assert "public-read" in metrics["by_endpoint"]
        assert tr.request("GET", "http://127.0.0.1:%d/limited" % server.server_port).status == 429
        assert tr.network_metrics()["last"]["http_code"] == 429
        assert "OK-ACCESS" not in json.dumps(metrics)
    finally:
        tr.close()
        assert tr.network_metrics()["counters"]["closed_connections"] >= 1
        server.shutdown()
        server.server_close()


def test_warmup_timeout_abandons_and_closes_late_connection(monkeypatch):
    tr = UrllibTransport(proxy="direct", request_deadline_sec=1.0)

    class SlowConnection:
        def __init__(self):
            self.release = threading.Event()
            self.closed = threading.Event()

        def connect(self):
            self.release.wait(1.0)

        def close(self):
            self.closed.set()

    conn = SlowConnection()
    monkeypatch.setattr(tr, "_new_connection", lambda *args, **kwargs: conn)
    try:
        started = time.monotonic()
        assert tr.warmup(count=1, timeout=0.05) == 0
        assert time.monotonic() - started < 0.20
        conn.release.set()
        assert _wait_until(conn.closed.is_set, timeout=1.0)
        assert tr.idle_count() == 0
    finally:
        conn.release.set()
        tr.close()


class _ConnectTransport:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.time_index = 0
        self.active = 0
        self.max_active = 0

    def request(self, method, url, headers=None, body=None, timeout=None):
        path = urllib.parse.urlsplit(url).path
        with self.lock:
            self.calls.append((path, time.monotonic()))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            time.sleep(0.08)
            if path == "/api/v5/public/time":
                with self.lock:
                    offsets = [1000, 3000, 2000]
                    value = offsets[min(self.time_index, len(offsets) - 1)]
                    self.time_index += 1
                return HttpResponse(200, {}, json.dumps({"code": "0", "data": [{"ts": str(1_700_000_000_000 + value)}]}))
            if path == "/api/v5/public/instruments":
                data = [{"instId": "BTC-USDT-SWAP", "ctVal": "0.01", "ctValCcy": "BTC", "tickSz": "0.1", "lotSz": "1", "minSz": "1", "state": "live"}]
            elif path == "/api/v5/account/config":
                data = [{"posMode": "net_mode"}]
            else:
                data = []
            return HttpResponse(200, {}, json.dumps({"code": "0", "data": data}))
        finally:
            with self.lock:
                self.active -= 1

    def warmup(self, count=0, timeout=None, **kwargs):
        time.sleep(0.08)
        return count


def test_connect_parallel_and_time_sync_uses_midpoint_median(monkeypatch, tmp_path):
    for key, value in {
        "OKX_DEMO_API_KEY": "key",
        "OKX_DEMO_API_SECRET": "secret",
        "OKX_DEMO_API_PASSPHRASE": "pass",
    }.items():
        monkeypatch.setenv(key, value)
    transport = _ConnectTransport()
    ex = OkxExchange(
        {"environment": "demo", "timeout_sec": 2.0, "connect_parallel": True, "time_sync_samples": 3},
        [{"symbol": "BTC-USDT-SWAP"}],
        config_dir=tmp_path,
        transport=transport,
        clock=lambda: 1_700_000_000_000,
    )
    started = time.monotonic()
    ex.connect()
    elapsed = time.monotonic() - started
    assert ex.is_connected() is True
    assert ex._time_offset_ms == 2000  # [1000, 3000, 2000] 的中位数
    assert len(ex._time_samples) == 3
    # 用实际并发度证明 4 个冷启动任务重叠，避免仅依赖墙钟阈值造成抖动。
    assert transport.max_active >= 2
    assert elapsed < 0.80
    assert ex.health()["network"]["adapter"]["sample_count"] >= 5
    assert ex.health()["time_sync"]["samples"] == 3
    ex.disconnect()


def test_legacy_feature_flag_restores_old_transport_semantics(monkeypatch, tmp_path):
    for key, value in {
        "OKX_DEMO_API_KEY": "key",
        "OKX_DEMO_API_SECRET": "secret",
        "OKX_DEMO_API_PASSPHRASE": "pass",
    }.items():
        monkeypatch.setenv(key, value)

    class Fake:
        def request(self, method, url, headers=None, body=None, timeout=None):
            return HttpResponse(200, {}, '{"code":"0","data":[]}')

    ex = OkxExchange(
        {"environment": "demo", "transport_optimizations": False, "verify_on_connect": False},
        [{"symbol": "BTC-USDT-SWAP"}],
        config_dir=tmp_path,
        transport=Fake(),
    )
    assert ex._transport_optimizations is False
    assert ex._connect_parallel is False
    assert ex._rate_limit_enabled is False
    assert ex._time_sync_samples == 1
    assert ex._ws_dynamic_subscriptions is False
    legacy = OkxExchange(
        {"environment": "demo", "transport_optimizations": False, "verify_on_connect": False},
        [{"symbol": "BTC-USDT-SWAP"}],
        config_dir=tmp_path,
    )
    assert legacy._transport.legacy_mode is True
    assert legacy._transport.request_deadline_sec is None
    ex.connect()
    ex.disconnect()


def test_ws_uses_http_connect_proxy_and_dynamic_subscription():
    websockets = pytest.importorskip("websockets")
    state = {"port": None, "ready": threading.Event(), "stop": None, "messages": [], "ticker": None, "error": None}
    loop_box = {"loop": None}

    def server_thread():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop_box["loop"] = loop
        stop = asyncio.Event()
        state["stop"] = stop

        async def handler(ws):
            async for raw in ws:
                msg = json.loads(raw)
                state["messages"].append(msg)
                for arg in msg.get("args", []):
                    await ws.send(json.dumps({"event": "subscribe", "arg": arg}))
                    if arg.get("instId") == "BTC-USDT-SWAP":
                        row = {"instId": "BTC-USDT-SWAP", "last": "68000", "bidPx": "67999", "askPx": "68001", "open24h": "67000", "ts": "1700000000000"}
                        state["ticker"] = row
                        await ws.send(json.dumps({"arg": arg, "data": [row]}))

        async def main():
            async with websockets.serve(handler, "127.0.0.1", 0) as server:
                state["port"] = server.sockets[0].getsockname()[1]
                state["ready"].set()
                await stop.wait()

        try:
            loop.run_until_complete(main())
        except Exception as exc:
            state["error"] = exc
        finally:
            loop.close()

    thread = threading.Thread(target=server_thread, daemon=True)
    thread.start()
    assert state["ready"].wait(3.0)
    ws_port = state["port"]

    proxy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    proxy.bind(("127.0.0.1", 0))
    proxy.listen(4)
    proxy_port = proxy.getsockname()[1]
    proxy_seen = []
    proxy_stop = threading.Event()

    def proxy_thread():
        while not proxy_stop.is_set():
            try:
                proxy.settimeout(0.2)
                client, _ = proxy.accept()
            except Exception:
                continue
            try:
                data = b""
                while b"\r\n\r\n" not in data:
                    data += client.recv(4096)
                proxy_seen.append(data)
                upstream = socket.create_connection(("127.0.0.1", ws_port), timeout=2.0)
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                client.setblocking(False)
                upstream.setblocking(False)
                while not proxy_stop.is_set():
                    readable, _, _ = select.select([client, upstream], [], [], 0.2)
                    for source in readable:
                        chunk = source.recv(65536)
                        if not chunk:
                            return
                        (upstream if source is client else client).sendall(chunk)
            except Exception:
                pass
            finally:
                try:
                    client.close()
                except Exception:
                    pass

    proxy_thread_obj = threading.Thread(target=proxy_thread, daemon=True)
    proxy_thread_obj.start()
    transport = UrllibTransport(proxy="http://127.0.0.1:%d" % proxy_port, request_deadline_sec=2.0, proxy_refresh_sec=0)
    tickers = []
    ws = OkxPublicWebSocket(
        "ws://127.0.0.1:%d/ws/v5/public" % ws_port,
        ["BTC-USDT-SWAP"],
        on_ticker=tickers.append,
        transport=transport,
        reconnect_delay=0.2,
    )
    try:
        assert ws.start() is True
        assert _wait_until(lambda: bool(tickers), timeout=4.0), {"state": state, "ws": ws.status(), "proxy": proxy_seen, "metrics": transport.network_metrics()}
        ws.subscribe("ETH-USDT-SWAP")
        assert _wait_until(lambda: any(arg.get("instId") == "ETH-USDT-SWAP" for msg in state["messages"] for arg in msg.get("args", [])), timeout=3.0)
        assert proxy_seen and proxy_seen[0].startswith(b"CONNECT 127.0.0.1:%d HTTP/1.1" % ws_port)
        status = ws.status()
        assert status["route_source"] == "config" and status["rest_fallback"] is True
        assert set(status["subscriptions"]) == {"BTC-USDT-SWAP", "ETH-USDT-SWAP"}
    finally:
        ws.stop()
        transport.close()
        proxy_stop.set()
        proxy.close()
        proxy_thread_obj.join(timeout=1.0)
        loop = loop_box.get("loop")
        stop = state.get("stop")
        if loop is not None and stop is not None:
            try:
                asyncio.run_coroutine_threadsafe(stop.set(), loop)
            except Exception:
                pass
        thread.join(timeout=2.0)
