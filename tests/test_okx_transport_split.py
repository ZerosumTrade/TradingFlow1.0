# -*- coding: utf-8 -*-
"""okx.py / okx_transport.py 拆分回归：回导兼容、类身份、签名与代理纯函数。"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from tradingflow.adapters import okx, okx_transport


_PROXY_ENV_KEYS = (
    "HTTPS_PROXY",
    "https_proxy",
    "ALL_PROXY",
    "all_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "NO_PROXY",
    "no_proxy",
)

_TRANSPORT_CLASSES = (
    "HttpResponse",
    "UrllibTransport",
    "_NetworkMetrics",
    "_TokenBucket",
    "_DeadlineHTTPConnection",
    "_DeadlineHTTPSConnection",
)


def _route(host, port, source):
    return {
        "host": host,
        "port": port,
        "username": "",
        "password": "",
        "display": "%s:%d" % (host, port),
        "source": source,
    }


def _clear_proxy_env(monkeypatch):
    for key in _PROXY_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_okx_transport_does_not_import_okx():
    """新模块只能单向依赖 base/utils，绝不能反向 import okx（避免循环导入）。"""
    source = Path(okx_transport.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[-1] != "okx", alias.name
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[-1] != "okx", node.module
            for alias in node.names:
                assert alias.name != "okx", node.module


def test_okx_reexports_all_transport_names_with_identity():
    assert len(okx_transport.__all__) == len(set(okx_transport.__all__))
    for name in okx_transport.__all__:
        assert hasattr(okx, name), name
        assert getattr(okx, name) is getattr(okx_transport, name), name
    # 原有公开导出保持不变。
    assert okx.__all__ == [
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


@pytest.mark.parametrize("name", _TRANSPORT_CLASSES)
def test_transport_class_identity_and_module(name):
    assert getattr(okx, name) is getattr(okx_transport, name)
    assert getattr(okx_transport, name).__module__ == "tradingflow.adapters.okx_transport"


def test_okx_exchange_stays_in_okx_module():
    assert okx.OkxExchange.__module__ == "tradingflow.adapters.okx"
    assert not hasattr(okx_transport, "OkxExchange")


def test_moved_function_signatures_unchanged():
    sig = inspect.signature(okx.build_sign)
    assert list(sig.parameters) == ["timestamp", "method", "request_path", "body", "secret"]
    assert all(param.default is inspect.Parameter.empty for param in sig.parameters.values())

    sig = inspect.signature(okx.build_iso_timestamp)
    assert list(sig.parameters) == ["ms"]
    assert sig.parameters["ms"].default is None

    sig = inspect.signature(okx.resolve_okx_endpoints)
    assert list(sig.parameters) == ["cfg", "env"]

    sig = inspect.signature(okx.resolve_proxy)
    assert list(sig.parameters) == ["setting", "target_host", "local_ports"]
    assert sig.parameters["setting"].default == "auto"
    assert sig.parameters["target_host"].default == "openapi.okx.com"
    assert sig.parameters["local_ports"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["local_ports"].default == okx.DEFAULT_LOCAL_PROXY_PORTS

    sig = inspect.signature(okx.resolve_proxy_candidates)
    assert list(sig.parameters) == ["setting", "target_host", "local_ports", "probe_budget"]
    assert sig.parameters["probe_budget"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["probe_budget"].default == 0.45

    sig = inspect.signature(okx._probe_local_proxies)
    assert list(sig.parameters) == ["host", "ports", "timeout", "budget"]
    assert sig.parameters["host"].default == "openapi.okx.com"
    assert sig.parameters["ports"].default == okx.DEFAULT_LOCAL_PROXY_PORTS
    assert sig.parameters["timeout"].default == 0.18
    assert sig.parameters["budget"].default == 0.45

    sig = inspect.signature(okx.UrllibTransport.__init__)
    assert list(sig.parameters) == [
        "self",
        "default_timeout",
        "proxy",
        "target_host",
        "request_deadline_sec",
        "route_race_timeout",
        "proxy_probe_budget",
        "proxy_refresh_sec",
        "legacy_mode",
        "route_mode",
        "dns_cache_sec",
        "force_ipv4",
        "stale_get_retries",
    ]
    assert sig.parameters["default_timeout"].default == 10.0
    assert sig.parameters["proxy"].default == "auto"
    assert sig.parameters["target_host"].default == "openapi.okx.com"
    for name in (
        "request_deadline_sec",
        "route_race_timeout",
        "proxy_probe_budget",
        "proxy_refresh_sec",
        "legacy_mode",
        "route_mode",
        "dns_cache_sec",
        "force_ipv4",
        "stale_get_retries",
    ):
        assert sig.parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["request_deadline_sec"].default == 1.8
    assert sig.parameters["proxy_refresh_sec"].default == 60.0

    sig = inspect.signature(okx.HttpResponse.__init__)
    assert list(sig.parameters) == ["self", "status", "headers", "text"]
    assert sig.parameters["status"].default == 200
    assert sig.parameters["headers"].default is None
    assert sig.parameters["text"].default == ""


def test_build_iso_timestamp_and_build_sign_basic_behavior():
    assert okx.build_iso_timestamp(0) == "1970-01-01T00:00:00.000Z"
    assert okx.build_iso_timestamp(1607418537715) == "2020-12-08T09:08:57.715Z"
    assert okx.build_sign(
        "2020-12-08T09:08:57.715Z",
        "GET",
        "/api/v5/account/balance?ccy=BTC",
        "",
        "22582BD0CFF14C41EDBF1AB98506286D",
    ) == "HiZhvSfMtWJA3uUIVXV3a/bSXNPCWvYFXoGCVS8V4zY="
    body = '{"instId":"BTC-USDT-SWAP","tdMode":"cross","side":"buy","ordType":"market","sz":"1"}'
    assert okx.build_sign(
        "2020-12-08T09:08:57.715Z", "POST", "/api/v5/trade/order", body, "SECRETVECTOR"
    ) == "q1a4qOpMXN5FAHbZjdbCymDq+RBeobEyOfusNJhRT4I="
    # dict body 使用紧凑 JSON 序列化，与等价字符串签名一致。
    assert okx.build_sign(
        "2020-12-08T09:08:57.715Z",
        "POST",
        "/api/v5/trade/order",
        {
            "instId": "BTC-USDT-SWAP",
            "tdMode": "cross",
            "side": "buy",
            "ordType": "market",
            "sz": "1",
        },
        "SECRETVECTOR",
    ) == "q1a4qOpMXN5FAHbZjdbCymDq+RBeobEyOfusNJhRT4I="


def test_endpoint_resolution_basic_behavior():
    assert okx.resolve_okx_endpoints({"api_region": "us"}, "demo") == {
        "region": "us",
        "rest": "https://us.okx.com",
        "ws_public": "wss://wsuspap.okx.com/ws/v5/public",
        "ws_private": "wss://wsuspap.okx.com/ws/v5/private",
    }
    # 旧 8443 端口被规范化为 443；显式 rest 覆盖优先。
    got = okx.resolve_okx_endpoints(
        {
            "api_region": "global",
            "endpoints": {
                "demo": {
                    "rest": "https://old.example",
                    "ws_public": "wss://old.example:8443/ws/v5/public?x=1",
                }
            },
        },
        "demo",
    )
    assert got["rest"] == "https://old.example"
    assert got["ws_public"] == "wss://old.example/ws/v5/public?x=1"
    with pytest.raises(okx.ExchangeError) as excinfo:
        okx.resolve_okx_endpoints({"api_region": "mars"}, "live")
    assert excinfo.value.code == "INVALID_CONFIG"


def test_response_wrappers_and_normalization():
    resp = okx.HttpResponse(200, {"X-Test": "1"}, b'{"ok":true}')
    assert resp.status == 200
    assert resp.headers == {"X-Test": "1"}
    assert resp.text == '{"ok":true}'
    assert okx._normalize_response(resp) == (200, '{"ok":true}')
    assert okx._normalize_response((201, {"a": 1})) == (201, '{"a": 1}')
    assert okx._normalize_response({"status_code": 202, "body": "raw"}) == (202, "raw")

    class _Obj:
        status = 203
        text = "obj"

    assert okx._normalize_response(_Obj()) == (203, "obj")
    assert okx._to_text(None) == ""
    assert okx._to_text(b"abc") == "abc"


def test_proxy_pure_helpers():
    parsed = okx._parse_proxy_value("http://alice:secret123@127.0.0.1:7897")
    assert parsed["host"] == "127.0.0.1"
    assert parsed["port"] == 7897
    assert parsed["username"] == "alice"
    assert parsed["password"] == "secret123"
    assert parsed["source"] == "config"
    assert okx._parse_proxy_value("127.0.0.1:7899")["port"] == 7899
    assert okx._parse_proxy_value("socks5://127.0.0.1:10808") is None
    assert okx._parse_proxy_value("") is None

    assert okx._host_in_no_proxy("openapi.okx.com", "localhost,.okx.com,127.0.0.1") is True
    assert okx._host_in_no_proxy("openapi.okx.com", "*") is True
    assert okx._host_in_no_proxy("openapi.okx.com", "localhost,example.com") is False

    assert okx._direct_route() == {"direct": True, "source": "direct", "display": "direct"}
    routes = [
        {"direct": True, "source": "direct"},
        {"direct": True, "source": "direct"},
        _route("127.0.0.1", 7897, "local-auto"),
        _route("127.0.0.1", 7897, "env:HTTPS_PROXY"),
    ]
    deduped = okx._dedupe_routes(routes)
    assert len(deduped) == 2
    assert deduped[0]["direct"] is True and deduped[1]["source"] == "local-auto"

    assert okx._percentile([], 0.5) is None
    assert okx._percentile([5], 0.9) == 5.0
    assert okx._percentile([1, 2, 3, 4], 0.5) == 2.5


def test_resolve_proxy_explicit_and_auto_direct(monkeypatch):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setattr(okx, "_system_proxy", lambda host: None)

    assert okx.resolve_proxy("direct", "openapi.okx.com", local_ports=())["source"] == "config-direct"
    info = okx.resolve_proxy("http://127.0.0.1:7897", "openapi.okx.com", local_ports=())
    assert info["host"] == "127.0.0.1" and info["port"] == 7897 and info["source"] == "config"
    assert okx.resolve_proxy("socks5://127.0.0.1:10808", "openapi.okx.com", local_ports=())["direct"] is True

    auto = okx.resolve_proxy("auto", "openapi.okx.com", local_ports=())
    assert auto["direct"] is True and auto["source"] == "direct"


def test_legacy_okx_module_monkeypatch_reaches_transport_internals(monkeypatch):
    """既有测试在 okx 模块上打补丁；回导后传输层内部调用也必须看到补丁。"""
    _clear_proxy_env(monkeypatch)
    monkeypatch.setattr(okx, "_env_proxy", lambda host: _route("127.0.0.1", 8888, "env:HTTPS_PROXY"))
    monkeypatch.setattr(okx, "_system_proxy", lambda host: _route("127.0.0.1", 7890, "system"))
    monkeypatch.setattr(okx, "_probe_local_proxies", lambda *args, **kwargs: [7897, 7891])

    candidates = okx.resolve_proxy_candidates("auto", "openapi.okx.com", local_ports=())
    assert [row["source"] for row in candidates] == [
        "env:HTTPS_PROXY",
        "system",
        "local-auto",
        "local-auto",
        "direct",
    ]
    assert candidates[-1]["direct"] is True
    assert okx.resolve_proxy("auto", "openapi.okx.com", local_ports=())["source"] == "env:HTTPS_PROXY"

    # 系统 bypass 不压过环境代理。
    monkeypatch.setattr(
        okx,
        "_system_proxy",
        lambda host: {"direct": True, "source": "system-bypass", "display": "direct (system bypass)"},
    )
    candidates = okx.resolve_proxy_candidates("auto", "openapi.okx.com", local_ports=())
    assert [row["source"] for row in candidates] == ["env:HTTPS_PROXY", "system-bypass"]


def test_legacy_okx_module_monkeypatch_reaches_urllib_transport(monkeypatch):
    proxy = _route("127.0.0.1", 7897, "local-auto")
    direct = {"direct": True, "source": "direct", "display": "direct"}
    monkeypatch.setattr(
        okx,
        "resolve_proxy_candidates",
        lambda *args, **kwargs: [dict(proxy), dict(direct)],
    )
    transport = okx.UrllibTransport(proxy="auto", proxy_refresh_sec=0, request_deadline_sec=1.0)
    try:
        monkeypatch.setattr(
            transport,
            "_race_health",
            lambda candidates, host, port, scheme: [
                {"key": "127.0.0.1:7897", "ok": True, "latency_ms": 30.0},
                {"key": "direct", "ok": True, "latency_ms": 10.0},
            ],
        )
        assert transport.proxy_info()["direct"] is True
        assert transport.proxy_info()["candidate_count"] == 2
    finally:
        transport.close()


def test_legacy_okx_module_monkeypatch_probe_hook(monkeypatch):
    monkeypatch.setattr(okx, "_probe_local_proxy_port", lambda host, port, timeout: True)
    found = okx._probe_local_proxies(ports=(7897, 7891), timeout=0.05, budget=0.20)
    assert found == [7897, 7891]


def test_legacy_monkeypatch_forwarding_is_undone():
    original = okx_transport._system_proxy
    sentinel = lambda host: None
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(okx, "_system_proxy", sentinel)
        assert okx._system_proxy is sentinel
        assert okx_transport._system_proxy is sentinel
    assert okx._system_proxy is original
    assert okx_transport._system_proxy is original
