"""OKX 适配器离线测试（绝不联网、绝不使用真实凭证）。

覆盖：签名固定向量、ISO 时间戳、GET query/POST body 签名、demo 头、请求构造、
ticker/klines/books/trades 归一化、K 线历史分页、余额/持仓/订单映射、张↔币换算、
lotSz 向下取整、minSz 校验、开多/开空/平多/平空 payload、错误映射、缺凭证、
公共 WS 缓存优先级与 REST 降级、注册表注入、密钥不泄漏、超时/限频/不重试下单。
"""
from __future__ import annotations

import asyncio
import copy
import io
import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tradingflow.adapters import (  # noqa: E402
    ExchangeAuthError,
    ExchangeConnectionError,
    ExchangeError,
    ExchangeNotSupportedError,
    ExchangeRateLimitError,
    ExchangeRegistry,
    OkxExchange,
)
from tradingflow.adapters.okx import (  # noqa: E402
    HttpResponse,
    OKX_BAR_MAP,
    UrllibTransport,
    build_iso_timestamp,
    build_sign,
)
from tradingflow.secrets import SecretStore  # noqa: E402

SYMBOLS = json.loads((ROOT / "config" / "symbols.json").read_text(encoding="utf-8"))["symbols"]
SYMBOL_IDS = [s["symbol"] for s in SYMBOLS]
META = {s["symbol"]: s for s in SYMBOLS}
EXCHANGES = json.loads((ROOT / "config" / "exchanges.json").read_text(encoding="utf-8"))
BASE_CFG = copy.deepcopy(EXCHANGES["adapters"]["okx"])
BASE_CFG.update({"timeout_sec": 3.0, "verify_on_connect": True, "connect_parallel": False})
BASE_CFG.setdefault("network_transport", {})["connect_parallel"] = False

BTC = "BTC-USDT-SWAP"
ETH = "ETH-USDT-SWAP"
SOL = "SOL-USDT-SWAP"
XRP = "XRP-USDT-SWAP"
DOGE = "DOGE-USDT-SWAP"
ADA = "ADA-USDT-SWAP"

NOW_MS = 1_700_000_000_000
NOW_ISO = "2023-11-14T22:13:20.000Z"

DEMO_ENV = {
    "OKX_DEMO_API_KEY": "demo_key_PLACEHOLDER",
    "OKX_DEMO_API_SECRET": "demo_secret_PLACEHOLDER",
    "OKX_DEMO_API_PASSPHRASE": "demo_pass_PLACEHOLDER",
}
LIVE_ENV = {
    "OKX_API_KEY": "live_key_PLACEHOLDER",
    "OKX_API_SECRET": "live_secret_PLACEHOLDER",
    "OKX_API_PASSPHRASE": "live_pass_PLACEHOLDER",
}
SECRET_VALUES = list(DEMO_ENV.values()) + list(LIVE_ENV.values())

# ---------------------------------------------------------------- 模拟响应数据
INSTRUMENTS = [
    {"instId": BTC, "ctVal": "0.01", "ctValCcy": "BTC", "tickSz": "0.1", "lotSz": "1", "minSz": "1", "state": "live", "settleCcy": "USDT", "ctType": "linear"},
    {"instId": ETH, "ctVal": "0.1", "ctValCcy": "ETH", "tickSz": "0.01", "lotSz": "1", "minSz": "1", "state": "live", "settleCcy": "USDT", "ctType": "linear"},
    {"instId": SOL, "ctVal": "1", "ctValCcy": "SOL", "tickSz": "0.01", "lotSz": "1", "minSz": "1", "state": "live", "settleCcy": "USDT", "ctType": "linear"},
    {"instId": XRP, "ctVal": "100", "ctValCcy": "XRP", "tickSz": "0.0001", "lotSz": "1", "minSz": "1", "state": "live", "settleCcy": "USDT", "ctType": "linear"},
    {"instId": DOGE, "ctVal": "1000", "ctValCcy": "DOGE", "tickSz": "0.00001", "lotSz": "1", "minSz": "1", "state": "live", "settleCcy": "USDT", "ctType": "linear"},
    {"instId": ADA, "ctVal": "100", "ctValCcy": "ADA", "tickSz": "0.0001", "lotSz": "1", "minSz": "1", "state": "live", "settleCcy": "USDT", "ctType": "linear"},
]
ACCOUNT_CONFIG = {"uid": "123456", "acctLv": "2", "posMode": "net_mode", "autoLoan": False, "greeksType": "PA", "level": "Lv1"}

TICKER_ROW = {
    "instId": BTC,
    "last": "68250.5",
    "lastSz": "1",
    "askPx": "68251.0",
    "askSz": "3",
    "bidPx": "68250.0",
    "bidSz": "4",
    "open24h": "68000.0",
    "high24h": "69000.0",
    "low24h": "67500.0",
    "volCcy24h": "12345.6",
    "vol24h": "1234560",
    "ts": "1700000000123",
}


def _ticker_row(sym: str, last: str) -> dict:
    row = dict(TICKER_ROW)
    row.update({"instId": sym, "last": last, "bidPx": last, "askPx": last, "open24h": last, "high24h": last, "low24h": last, "ts": str(NOW_MS - 1000)})
    return row


TICKER_ROWS = [dict(TICKER_ROW)] + [_ticker_row(s, str(META[s]["reference_price"])) for s in SYMBOL_IDS if s != BTC]
TICKER_ROWS.append(_ticker_row("OTHER-USDT-SWAP", "1.23"))

BALANCE_ROW = {
    "uTime": str(NOW_MS),
    "totalEq": "100500.25",
    "imr": "682.61",
    "upl": "-0.55",
    "details": [
        {"ccy": "USDT", "cashBal": "100000.0", "eq": "100500.25", "availBal": "99317.64", "availEq": "99317.64", "upl": "-0.55", "imr": "682.61", "frozenBal": "0", "ordFrozen": "0"},
        {"ccy": "BTC", "cashBal": "0.1", "eq": "0.1", "availBal": "0.1", "upl": "0", "imr": "0"},
    ],
}
POSITIONS = [
    {"instId": BTC, "posSide": "net", "pos": "5", "avgPx": "68000.0", "upl": "12.5", "uplRatio": "0.018382", "lever": "5", "imr": "680.0", "markPx": "68250.0", "liqPx": "55000.0", "cTime": "1700000000000", "mgnMode": "cross", "ccy": "USDT", "notionalUsd": "3412.5"},
    {"instId": ETH, "posSide": "net", "pos": "-20", "avgPx": "3600.0", "upl": "-40.0", "uplRatio": "-0.055556", "lever": "5", "margin": "1440.0", "markPx": "3580.0", "liqPx": "4250.0", "cTime": "1700000001000", "mgnMode": "cross", "ccy": "USDT"},
    {"instId": SOL, "posSide": "net", "pos": "0", "avgPx": "", "upl": "0", "uplRatio": "", "lever": "5", "imr": "0", "markPx": "164.5", "liqPx": "", "cTime": "", "mgnMode": "cross"},
]
CANDLE_BASE = 1_699_999_940_000
CANDLES = [
    [str(CANDLE_BASE + 120_000), "105", "112", "104", "110", "30", "3.0", "330", "0"],
    [str(CANDLE_BASE), "100", "106", "99", "105", "10", "1.0", "105", "1"],
    [str(CANDLE_BASE + 60_000), "105", "108", "101", "105", "20", "2.0", "210", "1"],
    [str(CANDLE_BASE + 180_000), "110", "115", "109", "112", "50"],  # 仅 6 列：volume 回退 vol*ctVal
]
BOOK_ROW = {
    "asks": [["68260.0", "25", "0", "3"], ["68255.5", "10", "0", "2"], ["68251.0", "3", "0", "1"]],
    "bids": [["68244.5", "7", "0", "1"], ["68240.0", "15", "0", "2"]],
    "ts": "1700000000456",
}
TRADES_ROWS = [
    {"instId": BTC, "tradeId": "T3", "px": "68251.0", "sz": "5", "side": "buy", "ts": "1700000003000"},
    {"instId": BTC, "tradeId": "T1", "px": "68250.0", "sz": "10", "side": "sell", "ts": "1700000001000"},
    {"instId": BTC, "tradeId": "T2", "px": "68250.5", "sz": "2", "side": "buy", "ts": "1700000002000"},
]


def raw_order(**over):
    base = {
        "instId": BTC,
        "ordId": "1001",
        "clOrdId": "cid1001",
        "px": "68250.4",
        "sz": "5",
        "ordType": "limit",
        "side": "buy",
        "posSide": "net",
        "tdMode": "cross",
        "state": "live",
        "avgPx": "",
        "accFillSz": "0",
        "fillSz": "0",
        "fee": "0",
        "feeCcy": "USDT",
        "reduceOnly": False,
        "cTime": "1700000000000",
        "uTime": "1700000001000",
        "lever": "5",
        "pnl": "0",
        "cancelSource": "",
        "cancelSourceReason": "",
    }
    base.update(over)
    return base


def filled_raw_order(**over):
    base = raw_order(
        ordId="2001", clOrdId="", px="", ordType="market", side="buy", sz="5", state="filled",
        avgPx="68250.5", accFillSz="5", fillSz="5", fee="-1.7062625", uTime="1700000001500",
    )
    base.update(over)
    return base


def install_echo_order_routes(env):
    """让 GET /trade/order 回显最近一次 POST 的字段（模拟真实交易所已成交订单），
    用于验证 place/close 的映射与 payload 一致。"""
    state = {"last": None}

    def post(call):
        body = json.loads(call["body"])
        state["last"] = body
        return payload_ok([{"ordId": "2001", "clOrdId": body.get("clOrdId", ""), "sCode": "0", "sMsg": "", "ts": str(NOW_MS)}])

    def get(call):
        b = state["last"] or {}
        ord_type = b.get("ordType", "market")
        px = b.get("px") or ""
        avg = px or "68250.5"
        raw = raw_order(
            ordId="2001",
            instId=b.get("instId", BTC),
            clOrdId=b.get("clOrdId", ""),
            side=b.get("side", "buy"),
            sz=b.get("sz", "5"),
            px=px,
            ordType=ord_type,
            state="filled",
            avgPx=avg,
            accFillSz=b.get("sz", "5"),
            fillSz=b.get("sz", "5"),
            fee="-0.1",
            reduceOnly=bool(b.get("reduceOnly", False)),
            uTime=str(NOW_MS),
        )
        return payload_ok([raw])

    env.transport.add("POST", "/api/v5/trade/order", handler=post)
    env.transport.add("GET", "/api/v5/trade/order", handler=get)
    return state


PENDING_ORDERS = [
    raw_order(ordId="3002", clOrdId="cid3002", state="live", px="68000.0", sz="3", ordType="limit", side="buy", cTime="1700000002000", uTime="1700000002500", reduceOnly=False),
    raw_order(ordId="3001", clOrdId="cid3001", state="live", px="69000.0", sz="2", ordType="limit", side="sell", cTime="1700000000000", uTime="1700000001000", reduceOnly=True),
]
HISTORY_ORDERS = [
    filled_raw_order(ordId="4001", side="buy", sz="5", cTime="1700000000000"),
    filled_raw_order(ordId="4002", side="sell", sz="2", cTime="1700000005000", avgPx="68500.0", accFillSz="2", fillSz="2"),
]


def payload_ok(data):
    return {"code": "0", "msg": "", "data": data}


class FakeTransport:
    """离线 transport：按 (method, path) 路由；记录每次调用的 url/headers/body/timeout。"""

    def __init__(self):
        self.routes = {}
        self.calls = []
        self.default = None
        self.add_default_routes()

    def add(self, method, path, payload=None, *, status=200, handler=None, raw=None):
        self.routes[(method.upper(), path)] = {"payload": payload, "status": status, "handler": handler, "raw": raw}
        return self

    def add_default_routes(self):
        self.add("GET", "/api/v5/public/time", payload_ok([{"ts": str(NOW_MS)}]))
        self.add("GET", "/api/v5/public/instruments", payload_ok(INSTRUMENTS))
        self.add("GET", "/api/v5/account/config", payload_ok([ACCOUNT_CONFIG]))
        self.add("GET", "/api/v5/account/balance", payload_ok([BALANCE_ROW]))
        self.add("GET", "/api/v5/account/positions", payload_ok(POSITIONS))
        self.add("GET", "/api/v5/market/ticker", payload_ok([TICKER_ROW]))
        self.add("GET", "/api/v5/market/tickers", payload_ok(TICKER_ROWS))
        self.add("GET", "/api/v5/market/candles", payload_ok(CANDLES))
        self.add("GET", "/api/v5/market/history-candles", payload_ok([]))
        self.add("GET", "/api/v5/market/books", payload_ok([BOOK_ROW]))
        self.add("GET", "/api/v5/market/trades", payload_ok(TRADES_ROWS))
        self.add("POST", "/api/v5/trade/order", payload_ok([{"ordId": "2001", "clOrdId": "", "sCode": "0", "sMsg": "", "ts": str(NOW_MS)}]))
        self.add("GET", "/api/v5/trade/order", payload_ok([filled_raw_order()]))
        self.add("POST", "/api/v5/trade/cancel-order", payload_ok([{"ordId": "3001", "clOrdId": "", "sCode": "0", "sMsg": "", "ts": str(NOW_MS)}]))
        self.add("GET", "/api/v5/trade/orders-pending", payload_ok(PENDING_ORDERS))
        self.add("GET", "/api/v5/trade/orders-history", payload_ok(HISTORY_ORDERS))

    def calls_to(self, method, path):
        return [c for c in self.calls if c["method"] == method.upper() and c["path"] == path]

    def request(self, method, url, headers=None, body=None, timeout=None):
        parts = urllib.parse.urlsplit(url)
        call = {
            "method": str(method).upper(),
            "url": url,
            "scheme": parts.scheme,
            "netloc": parts.netloc,
            "path": parts.path,
            "query": parts.query,
            "params": dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True)),
            "headers": dict(headers or {}),
            "body": body,
            "timeout": timeout,
        }
        self.calls.append(call)
        route = self.routes.get((call["method"], call["path"]))
        if route is None:
            raise AssertionError(f"FakeTransport: unexpected request {call['method']} {url}")
        if route["handler"] is not None:
            out = route["handler"](call)
        elif route["raw"] is not None:
            out = HttpResponse(route["status"], {}, route["raw"])
        else:
            out = HttpResponse(route["status"], {}, json.dumps(route["payload"] if route["payload"] is not None else payload_ok([])))
        if isinstance(out, tuple):
            out = HttpResponse(int(out[0]), {}, json.dumps(out[1]))
        elif isinstance(out, (dict, list)):
            out = HttpResponse(200, {}, json.dumps(out))
        return out


class CaptureLogger:
    def __init__(self):
        self.records = []

    def log(self, category, message, data=None, level="INFO"):
        self.records.append((category, message, data or {}, level))

    def __str__(self):
        return json.dumps(self.records, ensure_ascii=False, default=str)


def wait_until(pred, timeout=3.0, interval=0.02):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(interval)
    return pred()


@pytest.fixture
def okx_env(monkeypatch, tmp_path):
    transport = FakeTransport()
    for key, value in DEMO_ENV.items():
        monkeypatch.setenv(key, value)
    for key in LIVE_ENV:
        monkeypatch.delenv(key, raising=False)

    def make(environment="demo", connect=True, config_dir=None, logger=None, **overrides):
        cfg = copy.deepcopy(BASE_CFG)
        cfg["environment"] = environment
        cfg.update(overrides)
        ex = OkxExchange(
            cfg,
            SYMBOLS,
            logger=logger,
            config_dir=(config_dir if config_dir is not None else tmp_path),
            transport=transport,
            clock=lambda: NOW_MS,
        )
        if connect:
            ex.connect()
        return ex

    return SimpleNamespace(transport=transport, tmp=tmp_path, make=make, config_dir=tmp_path, monkeypatch=monkeypatch)


# ===================================================================== 纯函数：签名/时间
def test_build_iso_timestamp():
    assert build_iso_timestamp(0) == "1970-01-01T00:00:00.000Z"
    assert build_iso_timestamp(1607418537715) == "2020-12-08T09:08:57.715Z"
    assert build_iso_timestamp(1700000000123) == "2023-11-14T22:13:20.123Z"
    assert build_iso_timestamp(NOW_MS) == NOW_ISO
    now = build_iso_timestamp()
    assert len(now) == 24 and now.endswith("Z") and now[10] == "T" and now[19] == "."
    from datetime import datetime, timezone

    parsed = datetime.strptime(now, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    assert abs(parsed.timestamp() * 1000 - time.time() * 1000) < 5000  # 当前时间可解析且接近 now


def test_build_sign_fixed_vectors():
    # 固定向量（由独立 HMAC 实现预先计算；修改实现会立刻被发现）
    assert build_sign("2020-12-08T09:08:57.715Z", "GET", "/api/v5/account/balance?ccy=BTC", "", "22582BD0CFF14C41EDBF1AB98506286D") == "HiZhvSfMtWJA3uUIVXV3a/bSXNPCWvYFXoGCVS8V4zY="
    body = '{"instId":"BTC-USDT-SWAP","tdMode":"cross","side":"buy","ordType":"market","sz":"1"}'
    assert build_sign("2020-12-08T09:08:57.715Z", "POST", "/api/v5/trade/order", body, "SECRETVECTOR") == "q1a4qOpMXN5FAHbZjdbCymDq+RBeobEyOfusNJhRT4I="
    assert build_sign("2024-01-02T03:04:05.678Z", "GET", "/api/v5/market/ticker?instId=BTC-USDT-SWAP", "", "demo_secret_placeholder") == "tERC6E11KcC6932XvJNvuqhP+0lAj9Bt6i+GH53BcVI="
    # body None 等价于空串；method 大小写不敏感
    assert build_sign("2020-12-08T09:08:57.715Z", "get", "/api/v5/account/balance?ccy=BTC", None, "22582BD0CFF14C41EDBF1AB98506286D") == "HiZhvSfMtWJA3uUIVXV3a/bSXNPCWvYFXoGCVS8V4zY="
    # 独立重算（不调用被测函数）
    import base64
    import hashlib
    import hmac

    prehash = "2020-12-08T09:08:57.715Z" + "POST" + "/api/v5/trade/order" + body
    expected = base64.b64encode(hmac.new(b"SECRETVECTOR", prehash.encode(), hashlib.sha256).digest()).decode()
    assert build_sign("2020-12-08T09:08:57.715Z", "POST", "/api/v5/trade/order", body, "SECRETVECTOR") == expected
    # 任一字段变化 → 签名变化
    base = build_sign("2020-12-08T09:08:57.715Z", "POST", "/api/v5/trade/order", body, "SECRETVECTOR")
    assert build_sign("2020-12-08T09:08:57.716Z", "POST", "/api/v5/trade/order", body, "SECRETVECTOR") != base
    assert build_sign("2020-12-08T09:08:57.715Z", "POST", "/api/v5/trade/order", body + " ", "SECRETVECTOR") != base
    assert build_sign("2020-12-08T09:08:57.715Z", "POST", "/api/v5/trade/order", body, "other") != base
    assert len(base) == 44 and base.endswith("=")


# ===================================================================== 请求构造/签名头
def test_demo_public_request_headers_url_query(okx_env):
    ex = okx_env.make(connect=False)
    tk = ex.get_ticker(BTC)
    call = okx_env.transport.calls[-1]
    assert call["method"] == "GET"
    assert call["scheme"] == "https" and call["netloc"] == "openapi.okx.com"
    assert call["path"] == "/api/v5/market/ticker"
    assert call["params"] == {"instId": BTC}
    assert call["query"] == f"instId={BTC}"
    assert call["url"] == f"https://openapi.okx.com/api/v5/market/ticker?instId={BTC}"
    assert call["body"] is None and call["timeout"] == 3.0
    headers = call["headers"]
    assert headers["x-simulated-trading"] == "1"
    assert headers["Content-Type"] == "application/json"
    assert "OK-ACCESS-KEY" not in headers and "OK-ACCESS-SIGN" not in headers
    assert "demo_key_PLACEHOLDER" not in json.dumps(headers)


def test_demo_private_request_headers_and_signature(okx_env):
    ex = okx_env.make(connect=False)
    bal = ex.get_balance()
    assert bal["currency"] == "USDT"
    call = okx_env.transport.calls[-1]
    assert call["path"] == "/api/v5/account/balance" and call["params"] == {"ccy": "USDT"}
    headers = call["headers"]
    assert headers["x-simulated-trading"] == "1"
    assert headers["Content-Type"] == "application/json"
    assert headers["OK-ACCESS-KEY"] == DEMO_ENV["OKX_DEMO_API_KEY"]
    assert headers["OK-ACCESS-PASSPHRASE"] == DEMO_ENV["OKX_DEMO_API_PASSPHRASE"]
    assert headers["OK-ACCESS-RECV-WINDOW"] == "30000"
    assert headers["OK-ACCESS-TIMESTAMP"] == NOW_ISO
    request_path = "/api/v5/account/balance?ccy=USDT"
    expected = build_sign(NOW_ISO, "GET", request_path, "", DEMO_ENV["OKX_DEMO_API_SECRET"])
    assert headers["OK-ACCESS-SIGN"] == expected
    # 修改 query 会改变签名（query 属于 requestPath）
    assert expected != build_sign(NOW_ISO, "GET", "/api/v5/account/balance", "", DEMO_ENV["OKX_DEMO_API_SECRET"])


def test_live_request_has_no_demo_header_and_uses_live_credentials(okx_env, monkeypatch):
    for key, value in LIVE_ENV.items():
        monkeypatch.setenv(key, value)
    ex = okx_env.make(environment="live", connect=False)
    assert ex.environment == "live" and ex.is_real_money is True and ex.is_simulated is False
    # 公开请求：无 demo 头
    ex.get_ticker(BTC)
    pub = okx_env.transport.calls[-1]
    assert "x-simulated-trading" not in pub["headers"]
    # 私有请求：live 环境变量 + live 密钥签名
    ex.get_balance()
    call = okx_env.transport.calls[-1]
    headers = call["headers"]
    assert "x-simulated-trading" not in headers
    assert headers["OK-ACCESS-KEY"] == LIVE_ENV["OKX_API_KEY"]
    assert headers["OK-ACCESS-PASSPHRASE"] == LIVE_ENV["OKX_API_PASSPHRASE"]
    expected = build_sign(NOW_ISO, "GET", "/api/v5/account/balance?ccy=USDT", "", LIVE_ENV["OKX_API_SECRET"])
    assert headers["OK-ACCESS-SIGN"] == expected
    # 用的是 live secret 而不是 demo secret
    assert expected != build_sign(NOW_ISO, "GET", "/api/v5/account/balance?ccy=USDT", "", DEMO_ENV["OKX_DEMO_API_SECRET"])
    # live 环境不读取 demo 凭证（删除 demo 环境变量仍可工作）
    for key in DEMO_ENV:
        monkeypatch.delenv(key, raising=False)
    ex2 = okx_env.make(environment="live", connect=False)
    assert ex2.get_balance()["currency"] == "USDT"


def test_custom_credential_env_names(okx_env, monkeypatch, tmp_path):
    for key in DEMO_ENV:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("MY_OKX_KEY", "custom-key-value")
    monkeypatch.setenv("MY_OKX_SECRET", "custom-secret-value")
    monkeypatch.setenv("MY_OKX_PASS", "custom-pass-value")
    cfg = copy.deepcopy(BASE_CFG)
    cfg["credential_env"] = {"demo": {"api_key": "MY_OKX_KEY", "api_secret": "MY_OKX_SECRET", "passphrase": "MY_OKX_PASS"}}
    ex = OkxExchange(cfg, SYMBOLS, config_dir=tmp_path, transport=okx_env.transport, clock=lambda: NOW_MS)
    ex.connect()
    ex.get_balance()
    headers = okx_env.transport.calls[-1]["headers"]
    assert headers["OK-ACCESS-KEY"] == "custom-key-value"
    assert headers["OK-ACCESS-SIGN"] == build_sign(NOW_ISO, "GET", "/api/v5/account/balance?ccy=USDT", "", "custom-secret-value")


def test_post_body_signed_verbatim(okx_env):
    ex = okx_env.make()
    order = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    posts = okx_env.transport.calls_to("POST", "/api/v5/trade/order")
    assert len(posts) == 1
    call = posts[0]
    assert call["timeout"] == 3.0
    headers = call["headers"]
    assert headers["OK-ACCESS-SIGN"] == build_sign(headers["OK-ACCESS-TIMESTAMP"], "POST", "/api/v5/trade/order", call["body"], DEMO_ENV["OKX_DEMO_API_SECRET"])
    assert headers["OK-ACCESS-TIMESTAMP"] == NOW_ISO
    assert headers["x-simulated-trading"] == "1"
    # body 是紧凑 JSON 字符串；query 为空；签名路径就是 /api/v5/trade/order
    assert call["query"] == "" and call["url"] == "https://openapi.okx.com/api/v5/trade/order"
    assert json.loads(call["body"]) == {"instId": BTC, "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "5"}
    assert call["body"] == '{"instId":"BTC-USDT-SWAP","tdMode":"cross","side":"buy","ordType":"market","sz":"5"}'


# ===================================================================== 凭证 / SecretStore
def test_missing_credentials_message_only_env_names(okx_env, monkeypatch, tmp_path):
    for key in DEMO_ENV:
        monkeypatch.delenv(key, raising=False)
    ex = okx_env.make(connect=False, config_dir=tmp_path / "empty_cfg")
    with pytest.raises(ExchangeAuthError) as ei:
        ex.connect()
    err = ei.value
    assert err.code == "CREDENTIALS_MISSING"
    assert ex.is_connected() is False
    assert okx_env.transport.calls == []
    for name in DEMO_ENV:
        assert name in err.message
        assert name in err.details["missing"]
    assert err.details["environment"] == "demo"
    assert "PLACEHOLDER" not in str(err) and "PLACEHOLDER" not in json.dumps(err.details)
    # 私有接口同样在联网前抛缺凭证
    with pytest.raises(ExchangeAuthError) as ei2:
        ex.get_balance()
    assert ei2.value.code == "CREDENTIALS_MISSING"
    assert okx_env.transport.calls == []
    with pytest.raises(ExchangeAuthError) as ei3:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01})
    assert ei3.value.code == "CREDENTIALS_MISSING"
    assert okx_env.transport.calls == []
    # 公开行情不需要凭证
    assert ex.get_ticker(BTC)["price"] == 68250.5

    # 加入占位凭证后同一个实例可连接并调用只读映射
    for key, value in DEMO_ENV.items():
        monkeypatch.setenv(key, value)
    ex.connect()
    assert ex.is_connected() is True
    bal = ex.get_balance()
    assert bal["balance"] == 100000.0 and bal["simulated"] is False
    assert any(c["path"] == "/api/v5/account/balance" for c in okx_env.transport.calls)


def test_partial_credentials_lists_only_missing(okx_env, monkeypatch, tmp_path):
    monkeypatch.delenv("OKX_DEMO_API_SECRET", raising=False)
    monkeypatch.delenv("OKX_DEMO_API_PASSPHRASE", raising=False)
    ex = okx_env.make(connect=False, config_dir=tmp_path / "empty_cfg")
    with pytest.raises(ExchangeAuthError) as ei:
        ex.connect()
    err = ei.value
    assert err.code == "CREDENTIALS_MISSING"
    assert set(err.details["missing"]) == {"OKX_DEMO_API_SECRET", "OKX_DEMO_API_PASSPHRASE"}
    assert "OKX_DEMO_API_KEY" not in err.details["missing"]
    assert "OKX_DEMO_API_SECRET" in err.message and "OKX_DEMO_API_PASSPHRASE" in err.message
    assert DEMO_ENV["OKX_DEMO_API_KEY"] not in str(err)
    assert okx_env.transport.calls == []


def test_secret_store_env_file_top_level_and_nested(tmp_path, monkeypatch):
    for key in list(DEMO_ENV) + list(LIVE_ENV) + ["MY_CUSTOM_KEY"]:
        monkeypatch.delenv(key, raising=False)
    store = SecretStore(tmp_path)
    # 无文件、无环境变量
    assert store.get("OKX_DEMO_API_KEY") is None
    assert store.get("OKX_DEMO_API_KEY", "fallback") == "fallback"
    assert store.status(["OKX_DEMO_API_KEY", "OKX_API_SECRET"]) == [
        {"name": "OKX_DEMO_API_KEY", "present": False},
        {"name": "OKX_API_SECRET", "present": False},
    ]
    assert store.status("OKX_DEMO_API_KEY") == [{"name": "OKX_DEMO_API_KEY", "present": False}]
    assert store.status(None) == []
    assert store.has("OKX_DEMO_API_KEY") is False

    # 顶层同名键
    secret_file = tmp_path / "secrets.local.json"
    secret_file.write_text(
        json.dumps({"OKX_DEMO_API_KEY": "file-demo-key", "OKX_DEMO_API_SECRET": "file-demo-secret", "OKX_DEMO_API_PASSPHRASE": "file-demo-pass"}),
        encoding="utf-8",
    )
    store.reload()
    assert store.get("OKX_DEMO_API_KEY") == "file-demo-key"
    assert store.get("OKX_DEMO_API_SECRET") == "file-demo-secret"
    assert store.get("OKX_DEMO_API_PASSPHRASE") == "file-demo-pass"
    # 环境变量优先
    monkeypatch.setenv("OKX_DEMO_API_KEY", "env-demo-key")
    assert store.get("OKX_DEMO_API_KEY") == "env-demo-key"
    st = store.status(["OKX_DEMO_API_KEY", "OKX_DEMO_API_SECRET", "NOPE"])
    assert st == [
        {"name": "OKX_DEMO_API_KEY", "present": True},
        {"name": "OKX_DEMO_API_SECRET", "present": True},
        {"name": "NOPE", "present": False},
    ]
    assert "env-demo-key" not in json.dumps(st) and "file-demo-key" not in json.dumps(st)
    assert "env-demo-key" not in repr(store)

    # 嵌套 okx_demo / okx_live（按环境变量名自动映射 & 点路径）
    monkeypatch.delenv("OKX_DEMO_API_KEY", raising=False)
    secret_file.write_text(
        json.dumps(
            {
                "okx_demo": {"api_key": "nested-demo-key", "api_secret": "nested-demo-secret", "passphrase": "nested-demo-pass"},
                "okx_live": {"api_key": "nested-live-key", "api_secret": "nested-live-secret", "passphrase": "nested-live-pass"},
            }
        ),
        encoding="utf-8",
    )
    store.reload()
    assert store.get("OKX_DEMO_API_KEY") == "nested-demo-key"
    assert store.get("OKX_DEMO_API_SECRET") == "nested-demo-secret"
    assert store.get("OKX_DEMO_API_PASSPHRASE") == "nested-demo-pass"
    assert store.get("OKX_API_KEY") == "nested-live-key"
    assert store.get("OKX_API_SECRET") == "nested-live-secret"
    assert store.get("OKX_API_PASSPHRASE") == "nested-live-pass"
    assert store.get("okx_demo.api_key") == "nested-demo-key"
    assert store.get("OKX_DEMO_API_KEY", section="okx_demo") == "nested-demo-key"
    assert store.status(["OKX_DEMO_API_KEY", "OKX_API_SECRET"], section="okx_demo") == [
        {"name": "OKX_DEMO_API_KEY", "present": True},
        {"name": "OKX_API_SECRET", "present": False},
    ]
    # 自定义环境变量名 + 显式 section 也能读嵌套段
    assert store.get("MY_CUSTOM_KEY", section="okx_demo") == "nested-demo-key"
    # camelCase 字段别名
    secret_file.write_text(json.dumps({"okx_demo": {"apiKey": "camel-key", "apiSecret": "camel-secret", "passphrase": "camel-pass"}}), encoding="utf-8")
    store.reload()
    assert store.get("OKX_DEMO_API_KEY") == "camel-key"
    assert store.get("OKX_DEMO_API_SECRET") == "camel-secret"

    # 损坏 / 非对象 JSON：静默视为没有本地密钥
    secret_file.write_text("{not valid json", encoding="utf-8")
    store.reload()
    assert store.get("OKX_DEMO_API_KEY") is None
    secret_file.write_text("[]", encoding="utf-8")
    store.reload()
    assert store.get("OKX_DEMO_API_KEY") is None
    # 空值 / 空白环境变量视为缺失，回退文件
    secret_file.write_text(json.dumps({"OKX_DEMO_API_KEY": "  file-key  "}), encoding="utf-8")
    store.reload()
    monkeypatch.setenv("OKX_DEMO_API_KEY", "   ")
    assert store.get("OKX_DEMO_API_KEY") == "file-key"
    assert store.describe()["exists"] is True
    assert "file-key" not in json.dumps(store.describe())
    # 缺失目录不会报错
    missing = SecretStore(tmp_path / "no_such_dir")
    assert missing.get("OKX_DEMO_API_KEY") is None


def test_secret_file_nested_used_by_adapter(okx_env, monkeypatch, tmp_path):
    for key in DEMO_ENV:
        monkeypatch.delenv(key, raising=False)
    cfg_dir = tmp_path / "cfg_nested"
    cfg_dir.mkdir()
    (cfg_dir / "secrets.local.json").write_text(
        json.dumps({"okx_demo": {"api_key": "file-key-X", "api_secret": "file-secret-X", "passphrase": "file-pass-X"}}), encoding="utf-8"
    )
    ex = okx_env.make(connect=False, config_dir=cfg_dir)
    ex.connect()
    ex.get_balance()
    headers = okx_env.transport.calls[-1]["headers"]
    assert headers["OK-ACCESS-KEY"] == "file-key-X"
    assert headers["OK-ACCESS-SIGN"] == build_sign(NOW_ISO, "GET", "/api/v5/account/balance?ccy=USDT", "", "file-secret-X")
    # 环境变量优先于文件：设置占位环境变量后换用 env 值
    monkeypatch.setenv("OKX_DEMO_API_KEY", "env-key-overrides")
    ex2 = okx_env.make(connect=False, config_dir=cfg_dir)
    ex2.connect()
    ex2.get_balance()
    assert okx_env.transport.calls[-1]["headers"]["OK-ACCESS-KEY"] == "env-key-overrides"
    # credential_status 只报告存在性，不返回值
    status = ex.credential_status()
    assert status["present"] is True
    assert all(set(item.keys()) == {"name", "present"} for item in status["credentials"])
    assert "file-key-X" not in json.dumps(status) and "file-secret-X" not in json.dumps(status)


# ===================================================================== 连接 / 环境
def test_connect_supports_long_short_mode_auto_detect(okx_env):
    """双向持仓 long_short_mode 受支持：即使旧配置显式 pos_mode=net，也按账户实际模式自动适配。"""
    okx_env.transport.add("GET", "/api/v5/account/config", payload_ok([{**ACCOUNT_CONFIG, "posMode": "long_short_mode"}]))
    ex = okx_env.make(connect=False, pos_mode="net")
    ex.connect()
    assert ex.is_connected() is True
    assert ex.pos_mode == "long_short" and ex.account_pos_mode == "long_short_mode"
    health = ex.health()
    assert health["pos_mode"] == "long_short" and health["hedge_mode"] is True
    assert health["account_pos_mode"] == "long_short_mode" and health["pos_mode_checked"] is True
    # 连接只做只读校验，不会下单/撤单
    assert okx_env.transport.calls_to("POST", "/api/v5/trade/order") == []
    assert okx_env.transport.calls_to("POST", "/api/v5/trade/cancel-order") == []
    assert len(okx_env.transport.calls_to("GET", "/api/v5/account/config")) == 1


def test_connect_auto_detects_net_mode_with_auto_config(okx_env):
    ex = okx_env.make(connect=False)
    assert str(ex.config.get("pos_mode") or "auto") == "auto"
    ex.connect()
    assert ex.pos_mode == "net" and ex.account_pos_mode == "net_mode"
    assert ex.health()["hedge_mode"] is False


def test_connect_unknown_pos_mode_also_rejected(okx_env):
    okx_env.transport.add("GET", "/api/v5/account/config", payload_ok([{"posMode": "unknown_mode"}]))
    ex = okx_env.make(connect=False)
    with pytest.raises(ExchangeNotSupportedError):
        ex.connect()
    assert ex.is_connected() is False


# ===================================================================== 双向持仓（long_short_mode）
def _hedge_env(okx_env, **kw):
    okx_env.transport.add("GET", "/api/v5/account/config", payload_ok([{**ACCOUNT_CONFIG, "posMode": "long_short_mode"}]))
    return okx_env.make(**kw)


def test_hedge_place_order_payloads_and_ack(okx_env):
    ex = _hedge_env(okx_env, confirm_on_place=False)
    assert ex.pos_mode == "long_short"
    # 开多/加多：buy + posSide=long；不带 reduceOnly
    o1 = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    b1 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert b1 == {"instId": BTC, "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "5", "posSide": "long"}
    assert "reduceOnly" not in b1
    assert o1["position_side"] == "long" and o1["reduce_only"] is False
    # 开空/加空：sell + posSide=short
    o2 = ex.place_order({"symbol": ETH, "side": "sell", "order_type": "market", "qty": 0.2, "position_side": "short"})
    b2 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert b2 == {"instId": ETH, "tdMode": "cross", "side": "sell", "ordType": "market", "sz": "2", "posSide": "short"}
    assert "reduceOnly" not in b2
    assert o2["position_side"] == "short" and o2["reduce_only"] is False
    # 平多：sell + reduce_only + position_side=long → posSide=long；不带 reduceOnly
    o3 = ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "long"})
    b3 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert b3 == {"instId": BTC, "tdMode": "cross", "side": "sell", "ordType": "market", "sz": "5", "posSide": "long"}
    assert "reduceOnly" not in b3
    assert o3["position_side"] == "long" and o3["reduce_only"] is True
    # 平空：buy + reduce_only + position_side=short → posSide=short；不带 reduceOnly
    o4 = ex.place_order({"symbol": ETH, "side": "buy", "order_type": "market", "qty": 0.2, "reduce_only": True, "position_side": "short"})
    b4 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert b4 == {"instId": ETH, "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "2", "posSide": "short"}
    assert "reduceOnly" not in b4
    assert o4["position_side"] == "short" and o4["reduce_only"] is True
    # 未显式 position_side 时按 side + reduce_only 推导
    ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True})
    assert json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])["posSide"] == "long"
    ex.place_order({"symbol": ETH, "side": "buy", "order_type": "market", "qty": 0.2, "reduce_only": True})
    assert json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])["posSide"] == "short"


def test_hedge_echo_order_maps_pos_side_and_reduce_flag(okx_env):
    _hedge_env(okx_env)
    install_echo_order_routes(okx_env)
    ex = okx_env.make(confirm_on_place=True)  # 重新 make 会复用 transport 路由（echo）
    o_open = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert o_open["position_side"] == "long" and o_open["reduce_only"] is False
    assert o_open["side"] == "buy" and o_open["status"] == "filled"
    o_close = ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "long"})
    assert o_close["position_side"] == "long" and o_close["reduce_only"] is True
    assert o_close["side"] == "sell"
    # 实际 wire 仍不带 reduceOnly
    post_bodies = [json.loads(c["body"]) for c in okx_env.transport.calls_to("POST", "/api/v5/trade/order")]
    assert all("reduceOnly" not in b for b in post_bodies)
    assert [b["posSide"] for b in post_bodies] == ["long", "long"]


def test_hedge_rejects_mismatched_side_and_pos_side(okx_env):
    ex = _hedge_env(okx_env, confirm_on_place=False)
    before = len(okx_env.transport.calls_to("POST", "/api/v5/trade/order"))
    bad = [
        {"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05, "position_side": "short"},  # 开多方向却 short
        {"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "position_side": "long"},  # 开空方向却 long
        {"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "short"},  # 平空应 buy
        {"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "long"},  # 平多应 sell
    ]
    for req in bad:
        with pytest.raises(ExchangeError) as ei:
            ex.place_order(req)
        assert ei.value.code == "INVALID_ORDER"
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/order")) == before


def test_hedge_positions_map_both_sides(okx_env):
    rows = [
        {**POSITIONS[0], "instId": BTC, "posSide": "long", "pos": "5"},
        {**POSITIONS[0], "instId": BTC, "posSide": "short", "pos": "-2", "avgPx": "68400.0", "upl": "-14.25", "uplRatio": "-0.020833", "cTime": "1700000005000"},
        {**POSITIONS[0], "instId": ETH, "posSide": "long", "pos": "0"},
    ]
    okx_env.transport.add("GET", "/api/v5/account/positions", payload_ok(rows))
    ex = _hedge_env(okx_env)
    pos = ex.get_positions()
    assert [(p["symbol"], p["side"]) for p in pos] == [(BTC, "long"), (BTC, "short")]
    assert pos[0]["qty"] == 0.05 and pos[1]["qty"] == 0.02
    assert pos[0]["lots"] == 5.0 and pos[1]["lots"] == 2.0
    assert pos[1]["entry_price"] == 68400.0 and pos[1]["unrealized_pnl"] == -14.25


def test_connect_timeout_maps_to_connection_error_and_no_retry(okx_env):
    def boom(call):
        raise socket.timeout("timed out")

    okx_env.transport.add("GET", "/api/v5/public/time", handler=boom)
    ex = okx_env.make(connect=False)
    with pytest.raises(ExchangeConnectionError) as ei:
        ex.connect()
    assert "超时" in ei.value.message or "网络" in ei.value.message
    assert ex.is_connected() is False
    assert len(okx_env.transport.calls) == 1  # 不重试
    assert any(c["path"] == "/api/v5/public/time" for c in okx_env.transport.calls)


def test_connect_urlerror_maps_to_connection_error(okx_env):
    def boom(call):
        raise urllib.error.URLError("dns failure")

    okx_env.transport.add("GET", "/api/v5/public/time", handler=boom)
    ex = okx_env.make(connect=False)
    with pytest.raises(ExchangeConnectionError):
        ex.connect()
    assert len(okx_env.transport.calls) == 1


def test_connect_verify_false_skips_network_but_still_requires_credentials(okx_env, monkeypatch):
    ex = okx_env.make(connect=False, verify_on_connect=False)
    ex.connect()
    assert ex.is_connected() is True
    assert okx_env.transport.calls == []  # 只校验凭证，不联网
    # 公开+私有接口仍可用
    assert ex.get_ticker(BTC)["price"] == 68250.5
    assert ex.get_balance()["balance"] == 100000.0
    assert len(okx_env.transport.calls) == 2

    for key in DEMO_ENV:
        monkeypatch.delenv(key, raising=False)
    calls_before = len(okx_env.transport.calls)
    ex2 = okx_env.make(connect=False, verify_on_connect=False, config_dir=okx_env.tmp / "none")
    with pytest.raises(ExchangeAuthError) as ei:
        ex2.connect()
    assert ei.value.code == "CREDENTIALS_MISSING"
    assert len(okx_env.transport.calls) == calls_before  # ex2 没发出请求


def test_environment_config_validation_and_health(okx_env):
    with pytest.raises(ExchangeError) as ei:
        OkxExchange({"environment": "paper"}, SYMBOLS, config_dir=okx_env.tmp, transport=okx_env.transport)
    assert ei.value.code == "INVALID_CONFIG"
    ex = okx_env.make()
    assert ex.adapter_id == "okx" and ex.display_name == "OKX 永续合约"
    assert ex.environment == "demo" and ex.is_simulated is False and ex.is_real_money is False
    health = ex.health()
    assert health["connected"] is True and health["environment"] == "demo"
    assert health["is_real_money"] is False and health["td_mode"] == "cross"
    assert health["instruments_cached"] == 6 and health["pos_mode_checked"] is True
    assert health["clock_mode"] == "real"
    assert health["time_offset_ms"] == 0 and health["server_time_ms"] == NOW_MS
    assert health["credentials"]["present"] is True
    assert all(set(i.keys()) == {"name", "present"} for i in health["credentials"]["credentials"])
    dumped = json.dumps(health, ensure_ascii=False)
    for value in SECRET_VALUES:
        assert value not in dumped
    assert health["endpoint"] == "https://openapi.okx.com"
    assert health["websocket"]["enabled"] is False
    # 对时：服务器时间比本地快 5 秒 → 偏移记录并用于后续签名时间戳
    okx_env.transport.add("GET", "/api/v5/public/time", payload_ok([{"ts": str(NOW_MS + 5000)}]))
    ex._time_offset_ms = 0
    ex._sync_time()
    assert ex._time_offset_ms == 5000
    assert ex.server_time_ms() == NOW_MS + 5000
    ex.get_balance()
    assert okx_env.transport.calls[-1]["headers"]["OK-ACCESS-TIMESTAMP"] == build_iso_timestamp(NOW_MS + 5000)


def test_instruments_cache_ttl_and_public_helper(okx_env):
    ex = okx_env.make()
    assert len(okx_env.transport.calls_to("GET", "/api/v5/public/instruments")) == 1  # connect 已加载
    ex._ensure_instruments()
    ex.get_instruments(BTC)
    assert len(okx_env.transport.calls_to("GET", "/api/v5/public/instruments")) == 1  # 命中 TTL 缓存
    spec = ex.get_instruments(BTC)
    assert spec["ctVal"] == 0.01 and spec["tickSz"] == 0.1 and spec["lotSz"] == 1.0 and spec["minSz"] == 1.0
    assert spec["state"] == "live" and spec["ctValCcy"] == "BTC"
    assert len(ex.get_instruments()) == 6


def test_align_api_clock_compensates_offset_and_reports_quality(okx_env):
    okx_env.transport.add("GET", "/api/v5/public/time", payload_ok([{"ts": str(NOW_MS + 1234)}]))
    ex = okx_env.make(connect=False)
    status = ex.align_api_clock(samples=3)
    assert status["ok"] is True and status["samples"] == 3
    assert status["offset_ms"] == 1234 and status["jitter_ms"] == 0.0
    assert ex.server_time_ms() == NOW_MS + 1234
    assert ex.health()["time_sync"]["recv_window_ms"] == 30000


def test_align_api_clock_failure_does_not_mark_synced(okx_env):
    def boom(call):
        raise socket.timeout("timed out")
    okx_env.transport.add("GET", "/api/v5/public/time", handler=boom)
    ex = okx_env.make(connect=False)
    status = ex.align_api_clock(samples=2)
    assert status["ok"] is False and status["samples"] == 0
    assert ex._time_synced_at == 0.0
    assert ex.health()["time_sync"]["ok"] is False


def test_recv_window_is_capped_to_official_30_seconds(okx_env):
    ex = okx_env.make(connect=False, recv_window_ms=60000)
    assert ex.recv_window_ms == 30000
    with pytest.raises(ExchangeError) as ei:
        ex.get_instruments("NOPE-USDT-SWAP")
    assert ei.value.code == "INSTRUMENT_NOT_FOUND"
    # 过期后重新拉取
    ex._instruments_at = 0.0
    ex._ensure_instruments()
    assert len(okx_env.transport.calls_to("GET", "/api/v5/public/instruments")) == 2


# ===================================================================== 公共行情映射
def test_ticker_mapping(okx_env):
    ex = okx_env.make(connect=False)
    t = ex.get_ticker(BTC)
    assert set(t.keys()) == {"symbol", "price", "bid", "ask", "change_pct_24h", "high_24h", "low_24h", "volume_24h", "ts", "simulated"}
    assert t["symbol"] == BTC
    assert t["price"] == 68250.5 and t["bid"] == 68250.0 and t["ask"] == 68251.0
    assert t["high_24h"] == 69000.0 and t["low_24h"] == 67500.0
    assert t["volume_24h"] == 12345.6  # volCcy24h
    assert t["ts"] == 1700000000123 and t["simulated"] is False
    assert t["change_pct_24h"] == round((68250.5 - 68000.0) / 68000.0 * 100.0, 4) == 0.3684
    # open24h=0 / 缺失字段的兜底
    ex2 = okx_env.make(connect=False)
    ex2._map_ticker({"instId": "X", "last": "12.5", "open24h": "0", "ts": ""})
    fallback = ex2._map_ticker({"instId": "X", "last": "12.5", "open24h": "0", "ts": ""})
    assert fallback["bid"] == 12.5 and fallback["ask"] == 12.5 and fallback["change_pct_24h"] == 0.0
    assert fallback["ts"] == NOW_MS
    # 空响应 → OKX_ERROR
    okx_env.transport.add("GET", "/api/v5/market/ticker", payload_ok([]))
    with pytest.raises(ExchangeError) as ei:
        ex.get_ticker(BTC)
    assert ei.value.code == "OKX_ERROR"


def test_get_tickers_batch_filters_to_configured(okx_env):
    ex = okx_env.make(connect=False)
    tickers = ex.get_tickers()
    assert len(tickers) == 6
    assert set(tickers.keys()) == set(SYMBOL_IDS)
    assert "OTHER-USDT-SWAP" not in tickers
    assert tickers[BTC]["price"] == 68250.5
    calls = okx_env.transport.calls_to("GET", "/api/v5/market/tickers")
    assert len(calls) == 1  # 批量一次，不逐标的请求
    assert calls[0]["params"] == {"instType": "SWAP"}
    assert okx_env.transport.calls_to("GET", "/api/v5/market/ticker") == []
    # 子集
    sub = ex.get_tickers([ETH, SOL])
    assert list(sub.keys()) == [ETH, SOL]
    assert okx_env.transport.calls_to("GET", "/api/v5/market/tickers")[-1]["params"] == {"instType": "SWAP"}
    # 全部缺失 → OKX_ERROR
    okx_env.transport.add("GET", "/api/v5/market/tickers", payload_ok([_ticker_row("OTHER-USDT-SWAP", "1.0")]))
    with pytest.raises(ExchangeError) as ei:
        ex.get_tickers([BTC])
    assert ei.value.code == "OKX_ERROR"


def test_klines_mapping_bar_map_and_volume(okx_env):
    ex = okx_env.make(connect=False)
    expected_bars = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1H", "4h": "4H", "1d": "1Dutc"}
    for tf, bar in OKX_BAR_MAP.items():
        assert bar == expected_bars[tf]
        bars = ex.get_klines(BTC, tf, 10)
        call = okx_env.transport.calls_to("GET", "/api/v5/market/candles")[-1]
        assert call["params"] == {"instId": BTC, "bar": bar, "limit": "10"}
        assert call["params"]["limit"] == 10 or call["params"]["limit"] == "10"
        # 原始 4 行乱序 → 升序 4 根
        assert len(bars) == 4
        assert [b["time"] for b in bars] == sorted(b["time"] for b in bars)
        assert bars[0]["time"] == CANDLE_BASE and bars[-1]["time"] == CANDLE_BASE + 180_000
        # 字段与类型
        for b in bars:
            assert set(b.keys()) == {"time", "open", "high", "low", "close", "volume"}
            assert isinstance(b["time"], int)
            assert all(isinstance(b[k], float) for k in ("open", "high", "low", "close", "volume"))
        # volume 优先 volCcy（base 币）；无第 7 列时回退 vol*ctVal
        assert bars[0]["volume"] == 1.0  # volCcy=1.0
        assert bars[1]["volume"] == 2.0
        assert bars[2]["volume"] == 3.0
        assert bars[3]["volume"] == 0.5  # 50 张 * ctVal 0.01
        assert bars[0]["open"] == 100.0 and bars[0]["close"] == 105.0
        assert bars[0]["high"] == 106.0 and bars[0]["low"] == 99.0
    # limit 截断尾部
    small = ex.get_klines(BTC, "1m", 2)
    assert [b["time"] for b in small] == [CANDLE_BASE + 120_000, CANDLE_BASE + 180_000]
    # limit<=0 → []
    assert ex.get_klines(BTC, "1m", 0) == []
    # 不支持的周期 → 不发请求
    before = len(okx_env.transport.calls)
    with pytest.raises(ExchangeError) as ei:
        ex.get_klines(BTC, "2m", 10)
    assert ei.value.code == "INVALID_TIMEFRAME"
    assert len(okx_env.transport.calls) == before


def test_klines_history_pagination_over_300(okx_env):
    bar_ms = 60_000
    newest = 1_800_000_000_000

    def candles(call):
        lim = int(call["params"].get("limit", "300"))
        rows = []
        for i in range(lim):
            ts = newest - i * bar_ms
            rows.append([str(ts), "100", "101", "99", "100.5", "10", "1.5", "150", "1" if i > 0 else "0"])
        return payload_ok(rows)  # 降序（OKX 实际顺序）

    def history(call):
        after = int(call["params"]["after"])
        lim = int(call["params"]["limit"])
        rows = []
        for i in range(lim):
            ts = after - (i + 1) * bar_ms
            rows.append([str(ts), "100", "101", "99", "100.5", "10", "1.5", "150", "1"])
        return payload_ok(rows)

    okx_env.transport.add("GET", "/api/v5/market/candles", handler=candles)
    okx_env.transport.add("GET", "/api/v5/market/history-candles", handler=history)
    ex = okx_env.make(connect=False)

    bars = ex.get_klines(BTC, "1m", 450)
    assert len(bars) == 450
    assert [b["time"] for b in bars] == sorted(set(b["time"] for b in bars))
    assert bars[-1]["time"] == newest
    assert bars[0]["time"] == newest - 449 * bar_ms
    c_call = okx_env.transport.calls_to("GET", "/api/v5/market/candles")
    assert len(c_call) == 1 and str(c_call[0]["params"]["limit"]) == "300"
    h_calls = okx_env.transport.calls_to("GET", "/api/v5/market/history-candles")
    assert len(h_calls) == 2  # 300 + 100 + 50
    assert h_calls[0]["params"]["after"] == str(newest - 299 * bar_ms)
    assert str(h_calls[0]["params"]["limit"]) == "100"
    assert h_calls[1]["params"]["after"] == str(newest - 399 * bar_ms)
    assert str(h_calls[1]["params"]["limit"]) == "50"
    assert all(c["params"]["bar"] == "1m" for c in h_calls)

    # limit=1000：300 + 7 页 x 100（最后一页 100 恰好补满）
    okx_env.transport.calls.clear()
    bars = ex.get_klines(BTC, "1h", 1000)
    assert len(bars) == 1000
    h_calls = okx_env.transport.calls_to("GET", "/api/v5/market/history-candles")
    assert len(h_calls) == 7
    assert all(c["params"]["bar"] == "1H" for c in h_calls)
    assert all(str(c["params"]["limit"]) == "100" for c in h_calls)
    assert bars[0]["time"] == newest - 999 * bar_ms

    # 历史接口无更多数据时提前结束，不无限循环
    okx_env.transport.calls.clear()
    okx_env.transport.add("GET", "/api/v5/market/history-candles", payload_ok([]))
    bars = ex.get_klines(BTC, "1m", 500)
    assert len(bars) == 300
    assert len(okx_env.transport.calls_to("GET", "/api/v5/market/history-candles")) == 1


def test_orderbook_mapping_and_sorting(okx_env):
    ex = okx_env.make(connect=False)
    ob = ex.get_orderbook(BTC, 10)
    call = okx_env.transport.calls_to("GET", "/api/v5/market/books")[-1]
    assert call["params"] == {"instId": BTC, "sz": "10"}
    assert set(ob.keys()) == {"symbol", "asks", "bids", "ts", "simulated"}
    assert ob["symbol"] == BTC and ob["ts"] == 1700000000456 and ob["simulated"] is False
    # asks 升序、bids 降序（原始数据乱序）
    assert [a["price"] for a in ob["asks"]] == [68251.0, 68255.5, 68260.0]
    assert [b["price"] for b in ob["bids"]] == [68244.5, 68240.0]
    # size 由张数换算为 base 币：sz*ctVal（BTC ctVal 0.01）
    assert [a["size"] for a in ob["asks"]] == [0.03, 0.1, 0.25]
    assert [b["size"] for b in ob["bids"]] == [0.07, 0.15]
    # depth 参数 & 截断
    ex.get_orderbook(BTC, 5)
    assert okx_env.transport.calls_to("GET", "/api/v5/market/books")[-1]["params"]["sz"] == "5"
    # 空数据 → 空盘口（不抛异常）
    okx_env.transport.add("GET", "/api/v5/market/books", payload_ok([]))
    empty = ex.get_orderbook(BTC, 10)
    assert empty["asks"] == [] and empty["bids"] == [] and empty["symbol"] == BTC


def test_trades_mapping(okx_env):
    ex = okx_env.make(connect=False)
    trades = ex.get_recent_trades(BTC, 50)
    call = okx_env.transport.calls_to("GET", "/api/v5/market/trades")[-1]
    assert call["params"] == {"instId": BTC, "limit": "50"}
    assert len(trades) == 3
    assert [t["ts"] for t in trades] == [1700000001000, 1700000002000, 1700000003000]  # 升序
    assert [t["id"] for t in trades] == ["T1", "T2", "T3"]
    assert set(trades[0].keys()) == {"id", "symbol", "price", "size", "side", "ts"}
    assert trades[0]["symbol"] == BTC and trades[0]["side"] == "sell"
    assert trades[1]["price"] == 68250.5
    # size 换算：10 张 * 0.01 = 0.1；2 张 = 0.02；5 张 = 0.05
    assert [t["size"] for t in trades] == [0.1, 0.02, 0.05]
    assert len(ex.get_recent_trades(BTC, 2)) == 2  # 取最新 2 笔（按时间尾部）
    assert ex.get_recent_trades(BTC, 0) == []


# ===================================================================== 私有账户 / 持仓映射
def test_balance_mapping_and_fallbacks(okx_env):
    ex = okx_env.make()
    bal = ex.get_balance()
    call = okx_env.transport.calls_to("GET", "/api/v5/account/balance")[-1]
    assert call["params"] == {"ccy": "USDT"}
    assert set(bal.keys()) == {"balance", "equity", "available", "margin_used", "unrealized_pnl", "currency", "leverage", "simulated"}
    assert bal["balance"] == 100000.0  # cashBal（不是 totalEq、也不是 USDT eq=100500.25）
    assert bal["equity"] == 100500.25
    assert bal["available"] == 99317.64  # availBal 优先
    assert bal["unrealized_pnl"] == -0.55
    assert bal["margin_used"] == 682.61
    assert bal["currency"] == "USDT" and bal["simulated"] is False
    assert bal["leverage"] == 1.0  # 无持仓/配置 → 默认 1

    # 无 USDT 明细 → 0 结构
    okx_env.transport.add("GET", "/api/v5/account/balance", payload_ok([{"details": [{"ccy": "BTC", "cashBal": "1"}]}]))
    zero = ex.get_balance()
    assert zero["balance"] == 0.0 and zero["equity"] == 0.0 and zero["available"] == 0.0
    assert zero["margin_used"] == 0.0 and zero["unrealized_pnl"] == 0.0 and zero["currency"] == "USDT"

    # cashBal 缺失 → eq - upl；availBal 缺失 → availEq；detail imr 缺失 → 账户 imr；detail upl 缺失 → 账户 upl
    acct = {
        "upl": "-2.0",
        "imr": "30.0",
        "details": [{"ccy": "USDT", "eq": "1002.0", "availEq": "900.0", "upl": "-2.0"}],
    }
    okx_env.transport.add("GET", "/api/v5/account/balance", payload_ok([acct]))
    b2 = ex.get_balance()
    assert b2["balance"] == 1004.0  # eq - upl = 1002 - (-2)
    assert b2["equity"] == 1002.0 and b2["available"] == 900.0
    assert b2["unrealized_pnl"] == -2.0 and b2["margin_used"] == 30.0
    # 杠杆从有效持仓取
    ex.get_positions()
    ex.get_balance()
    assert ex.get_balance()["leverage"] == 5.0


def test_positions_mapping_net_mode(okx_env):
    ex = okx_env.make()
    positions = ex.get_positions()
    call = okx_env.transport.calls_to("GET", "/api/v5/account/positions")[-1]
    assert call["params"] == {"instType": "SWAP"}
    assert len(positions) == 2  # SOL pos=0 被跳过
    btc_pos, eth_pos = positions
    assert btc_pos["symbol"] == BTC and btc_pos["side"] == "long"
    assert btc_pos["qty"] == 0.05  # 5 张 * ctVal 0.01
    assert btc_pos["lots"] == 5.0 and btc_pos["contracts"] == 5.0
    assert btc_pos["entry_price"] == 68000.0 and btc_pos["mark_price"] == 68250.0
    assert btc_pos["unrealized_pnl"] == 12.5
    assert btc_pos["unrealized_pnl_pct"] == round(0.018382 * 100, 4) == 1.8382
    assert btc_pos["leverage"] == 5.0 and btc_pos["margin"] == 680.0
    assert btc_pos["opened_at"] == 1700000000000
    assert btc_pos["liquidation_price"] == 55000.0
    assert btc_pos["simulated"] is False and btc_pos["mgn_mode"] == "cross"
    assert eth_pos["symbol"] == ETH and eth_pos["side"] == "short"  # pos=-20 → short
    assert eth_pos["qty"] == 2.0  # 20 张 * ctVal 0.1
    assert eth_pos["lots"] == 20.0 and eth_pos["contracts"] == 20.0
    assert eth_pos["entry_price"] == 3600.0 and eth_pos["mark_price"] == 3580.0
    assert eth_pos["unrealized_pnl"] == -40.0
    assert eth_pos["unrealized_pnl_pct"] == round(-0.055556 * 100, 4) == -5.5556
    assert eth_pos["margin"] == 1440.0  # imr 缺失 → margin
    assert eth_pos["liquidation_price"] == 4250.0
    # 无持仓
    okx_env.transport.add("GET", "/api/v5/account/positions", payload_ok([]))
    assert ex.get_positions() == []


def test_positions_pct_and_margin_fallbacks(okx_env):
    rows = [
        {"instId": BTC, "posSide": "net", "pos": "2", "avgPx": "68000", "upl": "10", "lever": "4", "markPx": "68250", "cTime": "1700000000000"},
        {"instId": ETH, "posSide": "long", "pos": "3", "avgPx": "3500", "upl": "3", "lever": "2", "markPx": "3600", "cTime": "1700000000001"},
    ]
    okx_env.transport.add("GET", "/api/v5/account/positions", payload_ok(rows))
    ex = okx_env.make()
    pos = ex.get_positions()
    assert len(pos) == 2
    # uplRatio 缺失 → 计算 upl / margin * 100；margin 缺失 → qty*entry/lever
    p0 = pos[0]
    expected_margin = 0.02 * 68000 / 4
    assert abs(p0["margin"] - expected_margin) < 1e-6
    assert abs(p0["unrealized_pnl_pct"] - (10 / expected_margin * 100)) < 1e-4
    # posSide=long 的显式方向
    assert pos[1]["side"] == "long" and pos[1]["qty"] == 0.3  # 3 * 0.1
    assert pos[1]["lots"] == 3.0


# ===================================================================== 下单
def _assert_order_require_fields(order):
    required = {
        "id", "client_order_id", "symbol", "side", "order_type", "qty", "lots", "price",
        "filled_qty", "avg_price", "fee", "status", "reduce_only", "position_side", "source",
        "reason", "created_at", "updated_at", "simulated",
    }
    assert required.issubset(set(order.keys())), set(required) - set(order.keys())


def test_place_order_market_open_long_payload_and_mapping(okx_env):
    ex = okx_env.make()
    order = ex.place_order(
        {"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05, "source": "strategy", "reason": "breakout", "client_order_id": "Entry-001"}
    )
    post = okx_env.transport.calls_to("POST", "/api/v5/trade/order")
    assert len(post) == 1
    body = json.loads(post[0]["body"])
    assert body == {"instId": BTC, "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "5", "clOrdId": "Entry001"}
    # 不发送 source/reason/posSide/px/price
    assert "source" not in body and "reason" not in body and "posSide" not in body and "px" not in body
    # 默认会 GET 订单补全
    get_calls = okx_env.transport.calls_to("GET", "/api/v5/trade/order")
    assert len(get_calls) == 1
    assert get_calls[0]["params"] == {"instId": BTC, "ordId": "2001"}
    _assert_order_require_fields(order)
    assert order["id"] == "2001" and order["ordId"] == "2001"
    assert order["client_order_id"] == "Entry001" and order["clOrdId"] == "Entry001"
    assert order["symbol"] == BTC and order["side"] == "buy" and order["order_type"] == "market"
    assert order["qty"] == 0.05 and order["lots"] == 5.0 and order["contracts"] == 5.0
    assert order["price"] is None  # 市价单 px 为空
    assert order["filled_qty"] == 0.05 and order["avg_price"] == 68250.5
    assert order["fee"] == 1.7062625  # OKX fee 负数取绝对值
    assert order["status"] == "filled"
    assert order["reduce_only"] is False and order["position_side"] is None
    assert order["source"] == "strategy" and order["reason"] == "breakout"  # 本地附加，不上送
    assert order["created_at"] == 1700000000000 and order["updated_at"] == 1700000001500
    assert order["simulated"] is False


def test_place_order_market_open_short_payload(okx_env):
    ex = okx_env.make()
    order = ex.place_order({"symbol": ETH, "side": "sell", "order_type": "market", "qty": 0.2})
    body = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body == {"instId": ETH, "tdMode": "cross", "side": "sell", "ordType": "market", "sz": "2"}
    assert order["id"] == "2001"
    assert order["reduce_only"] is False and order["position_side"] is None


def test_place_order_limit_price_normalization_and_quantity_floor(okx_env):
    ex = okx_env.make(confirm_on_place=False)
    order = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.053, "price": 68250.37})
    body = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    # 0.053 / 0.01 = 5.3 张 → lotSz=1 向下取整 5 张；价格按 tickSz=0.1 四舍五入到 68250.4
    assert body == {"instId": BTC, "tdMode": "cross", "side": "buy", "ordType": "limit", "sz": "5", "px": "68250.4"}
    # 返回的 qty 是规范化后的 base 数量（0.05 而非 0.053）
    assert order["qty"] == 0.05 and order["lots"] == 5.0 and order["contracts"] == 5.0
    # limit 挂单未成交时 avgPx 为空 → 按契约回退到 px
    assert order["avg_price"] == 68250.4

    # 浮点容差：0.07/0.01 = 6.999999999999999 → 应取 7 张而不是 6
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.07, "price": 68000.0})
    body2 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body2["sz"] == "7"
    # 0.03/0.01 → 3 张
    ex.place_order({"symbol": BTC, "side": "sell", "order_type": "limit", "qty": 0.03, "price": 70000.0})
    assert json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])["sz"] == "3"
    # 价格下偏/上偏都按最近 tick 规范化
    ex.place_order({"symbol": BTC, "side": "sell", "order_type": "limit", "qty": 0.01, "price": 68250.34})
    assert json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])["px"] == "68250.3"


def test_place_order_fractional_lot_size(okx_env):
    custom = copy.deepcopy(INSTRUMENTS)
    for row in custom:
        if row["instId"] == BTC:
            row.update({"lotSz": "0.1", "minSz": "0.1"})
    okx_env.transport.add("GET", "/api/v5/public/instruments", payload_ok(custom))
    ex = okx_env.make(confirm_on_place=False)
    order = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.053})
    body = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    # 5.3 张 → lotSz=0.1 → 5.3 张（不截断）；base = 5.3*0.01 = 0.053
    assert body["sz"] == "5.3"
    assert order["qty"] == 0.053 and order["contracts"] == 5.3 and order["lots"] == 5.3
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.0538})
    body2 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body2["sz"] == "5.3"  # 5.38 → 向下 5.3
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.015})
    assert json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])["sz"] == "1.5"


def test_place_order_invalid_quantity_and_price(okx_env):
    ex = okx_env.make()
    before = len(okx_env.transport.calls_to("POST", "/api/v5/trade/order"))
    bad = [
        ({"symbol": BTC, "side": "buy", "qty": 0.001}, "INVALID_QUANTITY"),  # 0.1 张 → 向下 0
        ({"symbol": BTC, "side": "buy", "qty": 0.005}, "INVALID_QUANTITY"),  # 0.5 张 → 0
        ({"symbol": BTC, "side": "buy", "qty": 0}, "INVALID_QUANTITY"),
        ({"symbol": BTC, "side": "buy", "qty": -0.05}, "INVALID_QUANTITY"),
        ({"symbol": BTC, "side": "buy", "qty": "abc"}, "INVALID_QUANTITY"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.01}, "INVALID_PRICE"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.01, "price": 0}, "INVALID_PRICE"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.01, "price": -1}, "INVALID_PRICE"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.01, "price": "x"}, "INVALID_PRICE"),
        ({"side": "buy", "order_type": "market", "qty": 0.01}, "INVALID_ORDER"),
        ({"symbol": BTC, "side": "hold", "qty": 0.01}, "INVALID_ORDER"),
        ({"symbol": BTC, "side": "buy", "order_type": "stop", "qty": 0.01}, "INVALID_ORDER"),
    ]
    for req, code in bad:
        with pytest.raises(ExchangeError) as ei:
            ex.place_order(req)
        assert ei.value.code == code, (req, ei.value.code, code)
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/order")) == before  # 没有任何下单请求

    # minSz 校验：lotSz=1 但 minSz=6 → 5 张不足
    custom = copy.deepcopy(INSTRUMENTS)
    for row in custom:
        if row["instId"] == BTC:
            row.update({"lotSz": "1", "minSz": "6"})
    okx_env.transport.add("GET", "/api/v5/public/instruments", payload_ok(custom))
    ex2 = okx_env.make()
    with pytest.raises(ExchangeError) as ei:
        ex2.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ei.value.code == "INVALID_QUANTITY"
    assert "minSz" in ei.value.details and ei.value.details["minSz"] == 6.0
    assert okx_env.transport.calls_to("POST", "/api/v5/trade/order") == []

    # 价格按 tickSz 取整后为 0 → INVALID_PRICE
    custom2 = copy.deepcopy(INSTRUMENTS)
    for row in custom2:
        if row["instId"] == BTC:
            row.update({"tickSz": "1"})
    okx_env.transport.add("GET", "/api/v5/public/instruments", payload_ok(custom2))
    ex3 = okx_env.make()
    with pytest.raises(ExchangeError) as ei:
        ex3.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.01, "price": 0.4})
    assert ei.value.code == "INVALID_PRICE"
    assert okx_env.transport.calls_to("POST", "/api/v5/trade/order") == []


def test_place_order_reduce_only_payloads(okx_env):
    install_echo_order_routes(okx_env)
    ex = okx_env.make()
    # 平多（市价）：sell + reduceOnly=True，不传 posSide / long
    order = ex.place_order(
        {"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "long"}
    )
    body = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body == {"instId": BTC, "tdMode": "cross", "side": "sell", "ordType": "market", "sz": "5", "reduceOnly": True}
    assert "posSide" not in body
    assert order["reduce_only"] is True and order["position_side"] == "long"
    # 平空（市价）：buy + reduceOnly=True
    ex.place_order({"symbol": ETH, "side": "buy", "order_type": "market", "qty": 0.2, "reduce_only": True, "position_side": "short"})
    body2 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body2 == {"instId": ETH, "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "2", "reduceOnly": True}
    # 平多（限价）：带 px 与 reduceOnly
    ex.place_order({"symbol": BTC, "side": "sell", "order_type": "limit", "qty": 0.05, "price": 70000.26, "reduce_only": True, "position_side": "long"})
    body3 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body3 == {"instId": BTC, "tdMode": "cross", "side": "sell", "ordType": "limit", "sz": "5", "px": "70000.3", "reduceOnly": True}
    # 平空（限价）
    ex.place_order({"symbol": ETH, "side": "buy", "order_type": "limit", "qty": 0.2, "price": 3500.0, "reduce_only": True, "position_side": "short"})
    body4 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body4 == {"instId": ETH, "tdMode": "cross", "side": "buy", "ordType": "limit", "sz": "2", "px": "3500", "reduceOnly": True}
    # 不指定 position_side 时也可按 side 推断目标方向（平多/平空）
    ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True})
    assert json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"]).get("reduceOnly") is True
    # 方向与 position_side 不一致 → 本地拒绝，不发请求
    before = len(okx_env.transport.calls_to("POST", "/api/v5/trade/order"))
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "long"})
    assert ei.value.code == "INVALID_ORDER"
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/order")) == before


def test_place_order_sCode_and_top_level_error_mapping(okx_env):
    ex = okx_env.make()

    def post_route(payload):
        okx_env.transport.add("POST", "/api/v5/trade/order", payload)

    # top-level code = 0 但 data[0].sCode != 0 → 按 sCode 映射
    post_route(payload_ok([{"ordId": "", "clOrdId": "", "sCode": "51008", "sMsg": "Insufficient margin", "ts": ""}]))
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    err = ei.value
    assert type(err) is ExchangeError and err.code == "INSUFFICIENT_MARGIN"
    assert err.details["okx_code"] == "51008" and err.details["okx_msg"] == "Insufficient margin"
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/order")) == 1  # 不重试
    assert okx_env.transport.calls_to("GET", "/api/v5/trade/order") == []

    post_route(payload_ok([{"sCode": "51000", "sMsg": "Parameter sz error"}]))
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ei.value.code == "OKX_ERROR" and ei.value.details["okx_code"] == "51000"

    post_route(payload_ok([{"sCode": "50113", "sMsg": "Invalid Sign"}]))
    with pytest.raises(ExchangeAuthError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ei.value.details["okx_code"] == "50113"

    post_route({"code": "50011", "msg": "Too Many Requests", "data": []})
    with pytest.raises(ExchangeRateLimitError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ei.value.details["okx_code"] == "50011"

    post_route({"code": "50113", "msg": "Invalid Sign", "data": []})
    with pytest.raises(ExchangeAuthError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ei.value.details["okx_code"] == "50113"

    # code=0 但缺少 ordId → OKX_ERROR
    post_route(payload_ok([{"sCode": "0", "sMsg": "", "ordId": ""}]))
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ei.value.code == "OKX_ERROR" and "ordId" in ei.value.message
    # 所有失败都只 POST 一次（没有自动重试）
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/order")) == 6


def test_place_order_confirm_failure_returns_ack(okx_env):
    ex = okx_env.make()
    # 下单成功但查单超时 → 返回 ack 的 open 单，不把已提交订单当失败
    okx_env.transport.add("GET", "/api/v5/trade/order", handler=lambda call: (_ for _ in ()).throw(socket.timeout("timed out")))
    order = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05, "source": "strategy", "reason": "entry"})
    assert order["id"] == "2001" and order["ordId"] == "2001"
    assert order["status"] == "open" and order["filled_qty"] == 0.0 and order["avg_price"] == 0.0
    assert order["qty"] == 0.05 and order["lots"] == 5.0 and order["price"] is None
    assert order["source"] == "strategy" and order["reason"] == "entry"
    assert order["reduce_only"] is False and order["position_side"] is None
    _assert_order_require_fields(order)
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/order")) == 1
    assert len(okx_env.transport.calls_to("GET", "/api/v5/trade/order")) == 1

    # 查单返回业务错误同样回退 ack；之后仍能按缓存 symbol 查询/撤单
    okx_env.transport.add("GET", "/api/v5/trade/order", payload={"code": "51603", "msg": "Order does not exist", "data": []})
    order2 = ex.place_order({"symbol": BTC, "side": "sell", "order_type": "limit", "qty": 0.05, "price": 69000.0})
    assert order2["status"] == "open" and order2["price"] == 69000.0 and order2["avg_price"] == 69000.0  # 限价 ack 回退 px
    # 恢复查单为 filled → 用缓存 symbol 可查到
    okx_env.transport.add("GET", "/api/v5/trade/order", payload_ok([filled_raw_order(ordId="2001")]))
    got = ex.get_order("2001")
    assert got["id"] == "2001" and got["status"] == "filled"
    # 下单后缓存了 symbol：无需再传 symbol
    assert len(okx_env.transport.calls_to("GET", "/api/v5/trade/order")) >= 2


def test_place_order_confirm_disabled_returns_ack(okx_env):
    ex = okx_env.make(confirm_on_place=False)
    order = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.05, "price": 68000.0})
    assert okx_env.transport.calls_to("GET", "/api/v5/trade/order") == []
    assert order["id"] == "2001" and order["status"] == "open"
    assert order["price"] == 68000.0 and order["avg_price"] == 68000.0
    assert order["filled_qty"] == 0.0 and order["fee"] == 0.0
    assert order["qty"] == 0.05 and order["contracts"] == 5.0
    _assert_order_require_fields(order)
    # 缓存 symbol 已建立
    assert ex._order_symbol["2001"] == BTC


def test_client_order_id_normalization(okx_env):
    ex = okx_env.make()
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01, "client_order_id": "my-order_123!@#"})
    body = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body["clOrdId"] == "myorder123"
    assert len(body["clOrdId"]) <= 32
    order = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01, "client_order_id": "x" * 50})
    body2 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert len(body2["clOrdId"]) == 32 and body2["clOrdId"] == "x" * 32
    assert order["client_order_id"] == "x" * 32
    # 无客户单号 → 不上送 clOrdId
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01})
    body3 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert "clOrdId" not in body3
    # 全部非法字符 → 省略
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01, "client_order_id": "---"})
    assert "clOrdId" not in json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])


# ===================================================================== 查单 / 撤单 / 挂单
def test_map_order_states_and_fields(okx_env):
    ex = okx_env.make()
    state_map = {"live": "open", "partially_filled": "open", "filled": "filled", "canceled": "canceled", "mmp_canceled": "canceled", "rejected": "rejected"}
    for raw_state, expected in state_map.items():
        o = ex._map_order(raw_order(state=raw_state))
        assert o["status"] == expected, raw_state
        assert o["okx_state"] == raw_state
    # 未知状态默认 open（不误判为终态）
    assert ex._map_order(raw_order(state="some_new_state"))["status"] == "open"
    # 部分成交：用 accFillSz（累计成交），不是 fillSz（最近一笔）
    o = ex._map_order(
        raw_order(state="partially_filled", side="sell", sz="5", accFillSz="2", fillSz="1", avgPx="68000.5", fee="-0.34", reduceOnly=True)
    )
    assert o["qty"] == 0.05 and o["filled_qty"] == 0.02
    assert o["avg_price"] == 68000.5 and o["fee"] == 0.34
    assert o["reduce_only"] is True and o["position_side"] == "long"  # net 模式按 side 推导平仓目标
    assert o["side"] == "sell" and o["order_type"] == "limit"
    assert o["price"] == 68250.4 and o["contracts"] == 5.0 and o["lots"] == 5.0
    # avgPx 为空 → 用 px
    assert ex._map_order(raw_order(avgPx="", px="68000.0"))["avg_price"] == 68000.0
    # 市价单 px 空、avgPx 空 → price=None, avg_price=0.0
    o_market = ex._map_order(raw_order(ordType="market", px="", avgPx="", state="live"))
    assert o_market["order_type"] == "market" and o_market["price"] is None and o_market["avg_price"] == 0.0
    # 其他 ordType（post_only 等）归为 limit，同时保留 okx_state/原始字段
    o_post = ex._map_order(raw_order(ordType="post_only"))
    assert o_post["order_type"] == "limit"
    # reduceOnly 字符串 "true" 也可解析
    assert ex._map_order(raw_order(reduceOnly="true", side="buy"))["reduce_only"] is True
    assert ex._map_order(raw_order(reduceOnly="false"))["reduce_only"] is False
    # 显式 posSide=short（双向模式数据）也能映射
    o_ls = ex._map_order(raw_order(posSide="short", side="sell", state="live", reduceOnly=False))
    assert o_ls["position_side"] == "short"
    # 时间字段
    o_t = ex._map_order(raw_order(cTime="1700000000000", uTime="1700000005000"))
    assert o_t["created_at"] == 1700000000000 and o_t["updated_at"] == 1700000005000
    # 缺 cTime/uTime 时回退当前时间
    o_notime = ex._map_order(raw_order(cTime="", uTime=""))
    assert o_notime["created_at"] == NOW_MS and o_notime["updated_at"] == NOW_MS


def test_get_order_lookup_and_missing(okx_env):
    ex = okx_env.make()
    # 无 symbol 且无缓存 → OKX_ERROR，不发请求
    before = len(okx_env.transport.calls)
    with pytest.raises(ExchangeError) as ei:
        ex.get_order("9999")
    assert ei.value.code == "OKX_ERROR"
    assert len(okx_env.transport.calls) == before
    # 显式 symbol 查询：捕获 query 顺序与内容
    okx_env.transport.add("GET", "/api/v5/trade/order", payload_ok([raw_order(ordId="9001", clOrdId="cid9001", state="live", avgPx="")]))
    o = ex.get_order("9001", BTC)
    call = okx_env.transport.calls_to("GET", "/api/v5/trade/order")[-1]
    assert call["params"] == {"instId": BTC, "ordId": "9001"}
    assert call["query"] == f"instId={BTC}&ordId=9001"
    assert o["id"] == "9001" and o["client_order_id"] == "cid9001" and o["status"] == "open"
    # 查询成功后缓存 symbol → 之后可不传 symbol
    o2 = ex.get_order("9001")
    assert o2["id"] == "9001"
    assert okx_env.transport.calls_to("GET", "/api/v5/trade/order")[-1]["params"] == {"instId": BTC, "ordId": "9001"}
    # data 为空 → OKX_ERROR
    okx_env.transport.add("GET", "/api/v5/trade/order", payload_ok([]))
    with pytest.raises(ExchangeError) as ei:
        ex.get_order("9001")
    assert ei.value.code == "OKX_ERROR" and "订单不存在" in ei.value.message
    # 业务错误码 → OKX_ERROR（带 okx_code/okx_msg）
    okx_env.transport.add("GET", "/api/v5/trade/order", payload={"code": "51603", "msg": "Order does not exist", "data": []})
    with pytest.raises(ExchangeError) as ei:
        ex.get_order("9001")
    assert ei.value.code == "OKX_ERROR" and ei.value.details["okx_code"] == "51603"
    # 空订单号
    with pytest.raises(ExchangeError) as ei:
        ex.get_order("")
    assert ei.value.code == "INVALID_ORDER"


def test_get_open_orders_mapping_and_filters(okx_env):
    ex = okx_env.make()
    orders = ex.get_open_orders()
    call = okx_env.transport.calls_to("GET", "/api/v5/trade/orders-pending")[-1]
    assert call["params"] == {"instType": "SWAP"}
    assert [o["id"] for o in orders] == ["3001", "3002"]  # 按 created_at 升序
    o1, o2 = orders
    assert o1["reduce_only"] is True and o1["position_side"] == "long" and o1["side"] == "sell"
    assert o1["qty"] == 0.02 and o1["lots"] == 2.0 and o1["price"] == 69000.0 and o1["status"] == "open"
    assert o2["reduce_only"] is False and o2["position_side"] is None and o2["side"] == "buy"
    assert o2["qty"] == 0.03 and o2["price"] == 68000.0 and o2["filled_qty"] == 0.0
    assert o1["avg_price"] == 69000.0 and o1["fee"] == 0.0  # avgPx 空 → px
    assert o1["source"] == "manual" and o1["reason"] == "" and o1["simulated"] is False
    for o in orders:
        _assert_order_require_fields(o)
    # 已缓存 symbol：可不带 symbol 撤单（见 cancel 测试）；带 symbol 过滤
    ex.get_open_orders(BTC)
    assert okx_env.transport.calls_to("GET", "/api/v5/trade/orders-pending")[-1]["params"] == {"instType": "SWAP", "instId": BTC}
    assert "3001" in ex._order_symbol


def test_cancel_order_success_errors_and_fallback(okx_env):
    ex = okx_env.make()
    ex.get_open_orders()
    # 撤单成功 → 查单返回终态（这里模拟交易所已标记 canceled）
    okx_env.transport.add("GET", "/api/v5/trade/order", payload_ok([raw_order(ordId="3001", state="canceled", px="69000.0", side="sell", sz="2", reduceOnly=True, uTime="1700000005000")]))
    o = ex.cancel_order("3001")
    cancel_call = okx_env.transport.calls_to("POST", "/api/v5/trade/cancel-order")[-1]
    assert cancel_call["params"] == {} and cancel_call["url"].endswith("/api/v5/trade/cancel-order")
    assert json.loads(cancel_call["body"]) == {"instId": BTC, "ordId": "3001"}
    assert cancel_call["headers"]["OK-ACCESS-SIGN"] == build_sign(NOW_ISO, "POST", "/api/v5/trade/cancel-order", cancel_call["body"], DEMO_ENV["OKX_DEMO_API_SECRET"])
    get_call = okx_env.transport.calls_to("GET", "/api/v5/trade/order")[-1]
    assert get_call["params"] == {"instId": BTC, "ordId": "3001"}
    assert o["id"] == "3001" and o["status"] == "canceled" and o["okx_state"] == "canceled"
    assert o["side"] == "sell" and o["reduce_only"] is True and o["position_side"] == "long"
    assert o["updated_at"] == 1700000005000
    # 带 symbol 的撤单同样只带 instId/ordId
    ex.cancel_order("3002", symbol=BTC)
    assert json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/cancel-order")[-1]["body"]) == {"instId": BTC, "ordId": "3002"}
    # 撤单业务错误（例如已成交）→ OKX_ERROR，带 OKX 码，不重试
    okx_env.transport.add("POST", "/api/v5/trade/cancel-order", payload_ok([{"ordId": "3001", "clOrdId": "", "sCode": "51400", "sMsg": "Cancellation failed as the order was already filled.", "ts": ""}]))
    before = len(okx_env.transport.calls_to("POST", "/api/v5/trade/cancel-order"))
    with pytest.raises(ExchangeError) as ei:
        ex.cancel_order("3001", BTC)
    assert ei.value.code == "OKX_ERROR"
    assert ei.value.details["okx_code"] == "51400" and "already filled" in ei.value.details["okx_msg"]
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/cancel-order")) == before + 1
    # 顶层业务错误
    okx_env.transport.add("POST", "/api/v5/trade/cancel-order", payload={"code": "50011", "msg": "Too Many Requests", "data": []})
    with pytest.raises(ExchangeRateLimitError):
        ex.cancel_order("3001", BTC)
    # 无 symbol 且无缓存 → 本地拒绝，不发请求
    okx_env.transport.calls.clear()
    with pytest.raises(ExchangeError) as ei:
        ex.cancel_order("no-such-order")
    assert ei.value.code == "OKX_ERROR"
    assert okx_env.transport.calls == []
    # 撤单成功后查单失败 → 返回最小 canceled 对象（不把成功撤单误报为失败）
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01})
    okx_env.transport.add("POST", "/api/v5/trade/cancel-order", payload_ok([{"ordId": "2001", "sCode": "0", "sMsg": ""}]))
    okx_env.transport.add("GET", "/api/v5/trade/order", payload={"code": "51603", "msg": "Order does not exist", "data": []})
    fallback = ex.cancel_order("2001")
    assert fallback["id"] == "2001" and fallback["status"] == "canceled" and fallback["symbol"] == BTC


def test_close_position_end_to_end(okx_env):
    install_echo_order_routes(okx_env)
    ex = okx_env.make()
    # 平多：side=sell、reduceOnly=True、sz=持仓张数（5），不传 posSide
    order = ex.close_position(BTC, "long")
    body = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body == {"instId": BTC, "tdMode": "cross", "side": "sell", "ordType": "market", "sz": "5", "reduceOnly": True}
    assert order["id"] == "2001" and order["reduce_only"] is True and order["position_side"] == "long"
    assert order["qty"] == 0.05 and order["filled_qty"] == 0.05
    # 平空：side=buy、sz=20
    order2 = ex.close_position(ETH, "short")
    body2 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body2 == {"instId": ETH, "tdMode": "cross", "side": "buy", "ordType": "market", "sz": "20", "reduceOnly": True}
    assert order2["reduce_only"] is True and order2["position_side"] == "short"
    # 部分平仓：lots=1.0（BTC cs=0.01）→ qty=0.01 → 1 张
    okx_env.transport.calls.clear()
    ex.close_position(BTC, "long", lots=1.0)
    body3 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body3["sz"] == "1" and body3["reduceOnly"] is True and body3["side"] == "sell"
    # position_side=None：默认取该标的第一个持仓（long→sell）
    ex.close_position(BTC)
    body4 = json.loads(okx_env.transport.calls_to("POST", "/api/v5/trade/order")[-1]["body"])
    assert body4["side"] == "sell" and body4["sz"] == "5" and body4["reduceOnly"] is True
    # 无持仓 → NO_POSITION，不发下单请求
    okx_env.transport.add("GET", "/api/v5/account/positions", payload_ok([]))
    okx_env.transport.calls.clear()
    with pytest.raises(ExchangeError) as ei:
        ex.close_position(BTC, "long")
    assert ei.value.code == "NO_POSITION"
    assert okx_env.transport.calls_to("POST", "/api/v5/trade/order") == []
    # 方向不存在 → NO_POSITION
    okx_env.transport.add("GET", "/api/v5/account/positions", payload_ok(POSITIONS))
    with pytest.raises(ExchangeError) as ei:
        ex.close_position(ETH, "long")
    assert ei.value.code == "NO_POSITION"
    assert okx_env.transport.calls_to("POST", "/api/v5/trade/order") == []


def test_get_recent_orders_history(okx_env):
    ex = okx_env.make()
    orders = ex.get_recent_orders(50)
    call = okx_env.transport.calls_to("GET", "/api/v5/trade/orders-history")[-1]
    assert call["params"] == {"instType": "SWAP", "limit": "50"}
    # 新→旧
    assert [o["id"] for o in orders] == ["4002", "4001"]
    assert orders[0]["status"] == "filled" and orders[0]["qty"] == 0.02
    assert orders[1]["status"] == "filled" and orders[1]["qty"] == 0.05
    ex.get_recent_orders(10, symbol=BTC)
    assert okx_env.transport.calls_to("GET", "/api/v5/trade/orders-history")[-1]["params"] == {"instType": "SWAP", "limit": "10", "instId": BTC}
    assert ex.get_recent_orders(0) == []


# ===================================================================== 错误映射 / 超时 / 限频
def test_error_mapping_matrix(okx_env):
    ex = okx_env.make(connect=False)
    # 认证类错误码
    for code in ("50102", "50105", "50110", "50111", "50112", "50113", "50114"):
        body = json.dumps({"code": code, "msg": "auth failed", "data": []})
        with pytest.raises(ExchangeAuthError) as ei:
            ex._decode_response("GET", "/api/v5/x", 200, body)
        assert type(ei.value) is ExchangeAuthError
        assert ei.value.details["okx_code"] == code
        assert ei.value.details["okx_msg"] == "auth failed"
        assert "auth failed" in ei.value.message
    # 限频
    with pytest.raises(ExchangeRateLimitError) as ei:
        ex._decode_response("GET", "/api/v5/x", 200, json.dumps({"code": "50011", "msg": "Too Many Requests", "data": []}))
    assert ei.value.details["okx_code"] == "50011"
    with pytest.raises(ExchangeRateLimitError) as ei:
        ex._decode_response("GET", "/api/v5/x", 429, json.dumps({"code": "50011", "msg": "Too Many Requests", "data": []}))
    assert ei.value.http_status == 429
    with pytest.raises(ExchangeRateLimitError):
        ex._decode_response("GET", "/api/v5/x", 429, "")  # 空 body 的 429
    with pytest.raises(ExchangeRateLimitError):
        ex._decode_response("GET", "/api/v5/x", 200, json.dumps({"code": "50013", "msg": "System busy", "data": []}))
    # 保证金不足
    with pytest.raises(ExchangeError) as ei:
        ex._decode_response("GET", "/api/v5/x", 200, json.dumps({"code": "51008", "msg": "Insufficient margin", "data": []}))
    assert type(ei.value) is ExchangeError and ei.value.code == "INSUFFICIENT_MARGIN"
    assert ei.value.details["okx_code"] == "51008" and ei.value.details["okx_msg"] == "Insufficient margin"
    # 其它业务错误
    with pytest.raises(ExchangeError) as ei:
        ex._decode_response("GET", "/api/v5/x", 200, json.dumps({"code": "51000", "msg": "Parameter error", "data": []}))
    assert type(ei.value) is ExchangeError and ei.value.code == "OKX_ERROR"
    assert ei.value.details == {"okx_code": "51000", "okx_msg": "Parameter error", "http_status": 200}
    # HTTP 状态与 body 组合
    with pytest.raises(ExchangeAuthError):
        ex._decode_response("GET", "/api/v5/x", 400, json.dumps({"code": "50113", "msg": "Invalid Sign", "data": []}))
    with pytest.raises(ExchangeAuthError) as ei:
        ex._decode_response("GET", "/api/v5/x", 401, "<html>Unauthorized</html>")
    assert ei.value.http_status == 401
    with pytest.raises(ExchangeAuthError):
        ex._decode_response("GET", "/api/v5/x", 403, "")
    with pytest.raises(ExchangeConnectionError) as ei:
        ex._decode_response("GET", "/api/v5/x", 502, "<html>Bad Gateway</html>")
    assert ei.value.details["http_status"] == 502
    with pytest.raises(ExchangeConnectionError):
        ex._decode_response("GET", "/api/v5/x", 500, json.dumps({"code": "0", "msg": "", "data": []}))
    # 200 但非 JSON / 非对象
    with pytest.raises(ExchangeError) as ei:
        ex._decode_response("GET", "/api/v5/x", 200, "<html>oops</html>")
    assert ei.value.code == "OKX_ERROR"
    with pytest.raises(ExchangeError):
        ex._decode_response("GET", "/api/v5/x", 200, "[1,2,3]")
    with pytest.raises(ExchangeError):
        ex._decode_response("GET", "/api/v5/x", 404, "<html>Not Found</html>")
    # 成功
    ok = ex._decode_response("GET", "/api/v5/x", 200, json.dumps({"code": "0", "msg": "", "data": []}))
    assert ok["code"] == "0" and ok["data"] == []


def test_http_error_body_parsed(okx_env):
    def handler(call):
        raise urllib.error.HTTPError(
            call["url"], 400, "Bad Request", {"Content-Type": "application/json"}, io.BytesIO(json.dumps({"code": "50113", "msg": "Invalid Sign", "data": []}).encode())
        )

    okx_env.transport.add("GET", "/api/v5/account/balance", handler=handler)
    ex = okx_env.make(connect=False)
    with pytest.raises(ExchangeAuthError) as ei:
        ex.get_balance()
    assert ei.value.details["okx_code"] == "50113" and ei.value.http_status == 400
    assert len(okx_env.transport.calls) == 1


def test_network_exceptions_on_public_and_private(okx_env):
    for exc_factory in (lambda: socket.timeout("timed out"), lambda: urllib.error.URLError("dns"), lambda: ConnectionResetError("reset")):
        okx_env.transport.add("GET", "/api/v5/market/ticker", handler=lambda call, f=exc_factory: (_ for _ in ()).throw(f()))
        ex = okx_env.make(connect=False)
        okx_env.transport.calls.clear()
        with pytest.raises(ExchangeConnectionError) as ei:
            ex.get_ticker(BTC)
        assert isinstance(ei.value, ExchangeConnectionError)
        assert len(okx_env.transport.calls) == 1  # 不重试
        # 密码/密钥不出现在异常中
        assert "PLACEHOLDER" not in str(ei.value)


def test_timeout_on_place_order_no_retry(okx_env):
    ex = okx_env.make()
    okx_env.transport.calls.clear()

    def boom(call):
        raise socket.timeout("timed out")

    okx_env.transport.add("POST", "/api/v5/trade/order", handler=boom)
    with pytest.raises(ExchangeConnectionError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01})
    assert ei.value.code == "EXCHANGE_NETWORK_ERROR" or isinstance(ei.value, ExchangeConnectionError)
    posts = okx_env.transport.calls_to("POST", "/api/v5/trade/order")
    assert len(posts) == 1  # 绝不自动重试下单
    assert okx_env.transport.calls_to("GET", "/api/v5/trade/order") == []
    assert ex._order_symbol == {}  # 没有把失败当成功缓存
    # 服务端 5xx 也映射为连接类错误且不重试
    okx_env.transport.add("POST", "/api/v5/trade/order", payload={"code": "0", "msg": "", "data": []}, status=503)
    okx_env.transport.calls.clear()
    with pytest.raises(ExchangeConnectionError):
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01})
    assert len(okx_env.transport.calls_to("POST", "/api/v5/trade/order")) == 1


def test_no_secret_leak_in_logs_errors_and_health(okx_env, monkeypatch):
    logger = CaptureLogger()
    ex = okx_env.make(logger=logger)
    # 触发多种错误：认证失败 / 限频 / 网络 / 下单业务错误
    okx_env.transport.add("GET", "/api/v5/account/balance", payload={"code": "50113", "msg": "Invalid Sign", "data": []})
    with pytest.raises(ExchangeAuthError) as e1:
        ex.get_balance()
    okx_env.transport.add("GET", "/api/v5/account/balance", payload={"code": "50011", "msg": "Too Many Requests", "data": []})
    with pytest.raises(ExchangeRateLimitError) as e2:
        ex.get_balance()
    okx_env.transport.add("GET", "/api/v5/market/ticker", handler=lambda call: (_ for _ in ()).throw(socket.timeout("timed out")))
    with pytest.raises(ExchangeConnectionError) as e3:
        ex.get_ticker(BTC)
    okx_env.transport.add("POST", "/api/v5/trade/order", payload_ok([{"ordId": "", "sCode": "51008", "sMsg": "Insufficient margin"}]))
    with pytest.raises(ExchangeError) as e4:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    # 连接失败（凭证存在）也不应泄露
    okx_env.transport.add("GET", "/api/v5/public/time", handler=lambda call: (_ for _ in ()).throw(socket.timeout("timed out")))
    ex_fresh = okx_env.make(connect=False)
    with pytest.raises(ExchangeConnectionError) as e5:
        ex_fresh.connect()
    texts = [str(e.value) for e in (e1, e2, e3, e4, e5)] + [json.dumps(e.value.details, ensure_ascii=False, default=str) for e in (e1, e2, e3, e4, e5)]
    texts.append(str(logger))
    texts.append(json.dumps(ex.health(), ensure_ascii=False, default=str))
    blob = "\n".join(texts)
    for value in SECRET_VALUES:
        assert value not in blob, f"secret leaked: {value}"
    # 日志里也没有签名 / 完整请求头
    assert "OK-ACCESS-SIGN" not in str(logger)
    assert "OK-ACCESS-KEY" not in str(logger)
    # health 只展示凭证存在性
    h = ex.health()
    assert h["credentials"]["present"] is True
    assert all(set(i.keys()) == {"name", "present"} for i in h["credentials"]["credentials"])
    assert logger.records  # 确实产生了日志（不是空验证）


# ===================================================================== 可选公共 WS
def test_ws_cache_priority_and_staleness(okx_env):
    ex = okx_env.make()
    ws_ticker = {
        "symbol": BTC, "price": 99999.0, "bid": 99998.0, "ask": 100000.0, "change_pct_24h": 1.0,
        "high_24h": 100001.0, "low_24h": 99990.0, "volume_24h": 1.0, "ts": NOW_MS, "simulated": False,
    }
    ex._ws_tickers[BTC] = {"ticker": ws_ticker, "at": time.monotonic()}
    before = len(okx_env.transport.calls)
    assert ex.get_ticker(BTC)["price"] == 99999.0
    assert len(okx_env.transport.calls) == before  # 新鲜缓存命中，不发 REST
    # 批量：BTC 用缓存，其余 REST；只发一次 tickers
    tickers = ex.get_tickers()
    assert tickers[BTC]["price"] == 99999.0
    assert tickers[ETH]["price"] == META[ETH]["reference_price"]
    assert len(okx_env.transport.calls) == before + 1
    assert okx_env.transport.calls[-1]["path"] == "/api/v5/market/tickers"
    # 全部新鲜 → 不发 REST
    for i, sym in enumerate(SYMBOL_IDS):
        t = dict(ws_ticker, symbol=sym, price=float(i + 1))
        ex._ws_tickers[sym] = {"ticker": t, "at": time.monotonic()}
    before = len(okx_env.transport.calls)
    all_fresh = ex.get_tickers()
    assert len(all_fresh) == 6 and all_fresh[ETH]["price"] == 2.0
    assert len(okx_env.transport.calls) == before
    # 过期缓存 → 回退 REST
    ex._ws_tickers[BTC] = {"ticker": ws_ticker, "at": time.monotonic() - 100.0}
    fresh = ex.get_ticker(BTC)
    assert fresh["price"] == 68250.5
    assert okx_env.transport.calls[-1]["path"] == "/api/v5/market/ticker"


def test_use_websocket_unreachable_degrades_to_rest(okx_env):
    ex = okx_env.make(connect=False, use_websocket=True, ws_public="ws://127.0.0.1:1/ws/v5/public")
    ex.connect()  # 不应因 WS 连不上而失败
    assert ex.is_connected() is True
    # 等待 WS 首次失败（连接被拒绝）后仍能 REST
    time.sleep(0.15)
    tk = ex.get_ticker(BTC)
    assert tk["price"] == 68250.5
    assert ex.get_balance()["balance"] == 100000.0
    assert ex._ws is not None
    ex.disconnect()
    assert ex._ws is None and ex.is_connected() is False
    # 已断开后 REST 读取仍可用
    assert ex.get_ticker(BTC)["price"] == 68250.5


def test_websocket_available_helper_is_safe():
    from tradingflow.adapters.okx_ws import OkxPublicWebSocket, websockets_available

    assert isinstance(websockets_available(), bool)
    ws = OkxPublicWebSocket("", [])
    assert ws.available() is False
    assert ws.start() is False  # 空订阅/URL 直接返回 False，不起线程
    ws.stop()
    ws2 = OkxPublicWebSocket("ws://127.0.0.1:1/ws", [])
    assert ws2.available() is False  # 无订阅
    assert ws2.start() is False


def test_public_ws_local_server_subscribe_reconnect_and_cache(okx_env):
    """本地 loopback WebSocket 服务器：验证订阅 tickers、缓存优先、断线重连（不访问外网）。"""
    websockets = pytest.importorskip("websockets")
    from tradingflow.adapters.okx_ws import OkxPublicWebSocket  # noqa: F401

    state = {"port": None, "ready": threading.Event(), "connections": 0, "sub": None, "loop": None, "error": None, "stop": None}
    thread = None

    def server_thread():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        state["loop"] = loop
        stop_evt = asyncio.Event()
        state["stop"] = stop_evt

        async def handler(ws):
            idx = state["connections"]
            state["connections"] += 1
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
                state["sub"] = json.loads(raw)
                await ws.send(json.dumps({"event": "subscribe", "arg": {"channel": "tickers", "instId": BTC}}))
                price = 77777.7 if idx == 0 else 77778.8
                payload = {
                    "arg": {"channel": "tickers", "instId": BTC},
                    "data": [
                        {
                            "instId": BTC, "last": str(price), "bidPx": str(price - 1.0), "askPx": str(price + 1.0),
                            "open24h": "77000.0", "high24h": "78000.0", "low24h": "76000.0", "volCcy24h": "1.0", "ts": str(NOW_MS),
                        }
                    ],
                }
                await ws.send(json.dumps(payload))
                if idx == 0:
                    await ws.close()  # 首次连接后断开 → 客户端应自动重连
                else:
                    await stop_evt.wait()  # 保持连接直到测试收尾，便于干净关闭
            except Exception:
                pass

        async def main():
            async with websockets.serve(handler, "127.0.0.1", 0) as server:
                state["port"] = server.sockets[0].getsockname()[1]
                state["ready"].set()
                await stop_evt.wait()

        try:
            loop.run_until_complete(main())
        except Exception as exc:  # pragma: no cover - 测试环境关闭顺序差异
            state["error"] = exc
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass

    def stop_server():
        loop = state.get("loop")
        ev = state.get("stop")
        if loop is not None and ev is not None:
            try:
                loop.call_soon_threadsafe(ev.set)
            except Exception:
                pass

    thread = threading.Thread(target=server_thread, daemon=True)
    thread.start()
    try:
        assert state["ready"].wait(6.0), "本地 WS 服务器未就绪"
        port = state["port"]
        ex = okx_env.make(connect=False, use_websocket=True, ws_public=f"ws://127.0.0.1:{port}/ws/v5/public")
        ex.connect()
        # 订阅消息内容
        deadline = time.time() + 6.0
        while time.time() < deadline and state["sub"] is None:
            time.sleep(0.02)
        assert state["sub"]["op"] == "subscribe"
        assert {"channel": "tickers", "instId": BTC} in state["sub"]["args"]
        assert len(state["sub"]["args"]) == len(SYMBOL_IDS)  # 订阅全部配置标的
        assert all(arg["channel"] == "tickers" for arg in state["sub"]["args"])

        def reconnected():
            fresh = ex._ws_fresh_ticker(BTC)
            return bool(fresh and fresh["price"] == 77778.8 and state["connections"] >= 2)

        assert wait_until(reconnected, timeout=8.0), f"WS 未重连/未更新: {state}"
        assert state["connections"] >= 2
        # get_ticker 优先使用 WS 新鲜缓存，不发 REST
        before = len(okx_env.transport.calls)
        tk = ex.get_ticker(BTC)
        assert tk["price"] == 77778.8 and tk["bid"] == 77777.8 and tk["ask"] == 77779.8
        assert tk["change_pct_24h"] == round((77778.8 - 77000.0) / 77000.0 * 100.0, 4)
        assert tk["simulated"] is False and tk["ts"] == NOW_MS
        assert len(okx_env.transport.calls) == before
        # get_tickers：BTC 走缓存，其余走一次批量 REST
        tickers = ex.get_tickers()
        assert tickers[BTC]["price"] == 77778.8
        assert tickers[ETH]["price"] == META[ETH]["reference_price"]
        new_calls = okx_env.transport.calls[before:]
        assert [c["path"] for c in new_calls] == ["/api/v5/market/tickers"]
        assert ex.health()["websocket"]["connected"] is True
        # 服务端数据（WS）与 REST 同结构映射
        ws_tickers = [m for m in tickers.values() if m["symbol"] == BTC]
        assert ws_tickers and set(ws_tickers[0].keys()) == {
            "symbol", "price", "bid", "ask", "change_pct_24h", "high_24h", "low_24h", "volume_24h", "ts", "simulated",
        }
        ex.disconnect()
        assert ex._ws is None and ex.is_connected() is False
        assert ex.health()["websocket"]["enabled"] is False
    finally:
        stop_server()
        if thread is not None:
            thread.join(timeout=3.0)


# ===================================================================== 注册表集成
def test_registry_creates_okx_with_injected_transport_and_config_dir(okx_env):
    registry = ExchangeRegistry(plugin_dirs=[okx_env.tmp / "plugins"], config_dir=okx_env.tmp, data_dir=okx_env.tmp, logger=CaptureLogger())
    meta = [m for m in registry.list_adapters() if m["id"] == "okx"][0]
    assert meta["kind"] == "builtin" and meta["environment"] == "demo"
    cfg = copy.deepcopy(BASE_CFG)
    cfg.update({"transport": okx_env.transport, "clock": lambda: NOW_MS})
    ex = registry.create("okx", cfg, SYMBOLS)
    assert isinstance(ex, OkxExchange)
    assert ex.config_dir == okx_env.tmp
    assert ex.is_connected() is False
    ex.connect()
    assert ex.is_connected() is True
    assert ex.get_balance()["balance"] == 100000.0
    assert ex.get_ticker(BTC)["price"] == 68250.5
    # 通过 registry 注入的 transport 确实被使用（不是真实 urllib）
    assert any(c["path"] == "/api/v5/account/balance" for c in okx_env.transport.calls)
    # okx 环境由 config 决定（demo→live 需要 live 凭证；此处仅验证构造属性）
    ex_live = registry.create("okx", {**copy.deepcopy(BASE_CFG), "environment": "live"}, SYMBOLS)
    assert ex_live.environment == "live" and ex_live.is_real_money is True
    ex.disconnect()
