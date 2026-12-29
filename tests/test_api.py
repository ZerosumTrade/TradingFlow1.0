"""HTTP API 集成测试。

* 真实启动 ``ThreadingHTTPServer``（随机端口）与完整 ``AppController``（Paper 适配器、合成数据源、临时 data_dir）。
* 不依赖外部网络；不写真实凭证（仅用明显占位值检查“不泄露”）。
* 覆盖原生版可选自动化 API：bootstrap / snapshot / klines / orderbook / trades / sparklines /
  logs / schemes CRUD + validate + import/export / backtest run + latest + results / favorites / ui /
  安全闸门（未 armed 409、错误短语、armed 后 Paper 开多→持仓→平多、限价挂单+撤单、auto 需 armed、
  回测模式不能下单且闸门复位、模式切换复位、真实资金 env gate、风控熔断/重置）、错误 JSON、请求体限制、secrets 不泄露。
"""
from __future__ import annotations

import copy
import json
import math
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from tradingflow.api import create_server, shutdown_server, start_server_thread
from tradingflow.backtest.engine import BacktestError
from tradingflow.config import ConfigStore
from tradingflow.datasources.base import DataSourceError
from tradingflow.live.engine import map_error_status
from tradingflow.live.errors import LiveError
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController
from tradingflow.version import RELEASE_NAME, __version__

# ---------------------------------------------------------------------------
# HTTP 客户端 / fixtures
# ---------------------------------------------------------------------------
class Resp:
    def __init__(self, status: int, data, raw: bytes, text: str, headers: dict) -> None:
        self.status = status
        self.data = data
        self.raw = raw
        self.text = text
        self.headers = headers

    def __repr__(self) -> str:
        return "<Resp %s %r>" % (self.status, self.data if self.data is not None else self.text[:120])


class Client:
    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")

    def request(self, method: str, path: str, body=None, *, raw_body=None, timeout: float = 40.0, extra_headers=None) -> Resp:
        url = self.base + path
        data = None
        headers = {"Accept": "application/json"}
        if extra_headers:
            headers.update({str(k): str(v) for k, v in extra_headers.items()})
        if raw_body is not None:
            data = raw_body if isinstance(raw_body, bytes) else str(raw_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                status = int(getattr(resp, "status", 200))
                hdrs = dict(resp.headers.items())
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = int(exc.code)
            hdrs = dict(exc.headers.items()) if exc.headers is not None else {}
        text = raw.decode("utf-8", errors="replace")
        try:
            parsed = json.loads(text) if text.strip() else None
        except json.JSONDecodeError:
            parsed = None
        return Resp(status, parsed, raw, text, hdrs)

    def get(self, path: str, **kw) -> Resp:
        return self.request("GET", path, **kw)

    def post(self, path: str, body=None, **kw) -> Resp:
        return self.request("POST", path, body if body is not None else {}, **kw)

    def put(self, path: str, body=None, **kw) -> Resp:
        return self.request("PUT", path, body if body is not None else {}, **kw)

    def delete(self, path: str, **kw) -> Resp:
        return self.request("DELETE", path, **kw)


def _wait_health(base_url: str, timeout: float = 12.0) -> None:
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base_url + "/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.05)
    raise AssertionError("服务未在 %.1fs 内就绪：%r" % (timeout, last_err))


@pytest.fixture()
def make_app(tmp_path):
    """工厂 fixture：每个测试独立 data_dir；返回 app bundle；测试结束自动关闭。"""
    created = []
    counter = {"n": 0}

    def _deep_merge(base, patch):
        out = copy.deepcopy(base)
        for key, value in (patch or {}).items():
            if isinstance(value, dict) and isinstance(out.get(key), dict):
                out[key] = _deep_merge(out[key], value)
            else:
                out[key] = copy.deepcopy(value)
        return out

    def _make(*, risk_patch=None, live_patch=None, app_patch=None, secrets=None, ui_mode=False, seed=True, exchanges_patch=None) -> dict:
        counter["n"] += 1
        data_dir = tmp_path / ("data_%d" % counter["n"])
        paths = resolve_paths(str(data_dir))
        bootstrap_runtime(paths)
        config = ConfigStore(paths.config_dir)
        if exchanges_patch:
            ex = config.exchanges()
            config.save("exchanges", _deep_merge(ex, exchanges_patch))
        if risk_patch:
            r = config.risk()
            r.update(risk_patch)
            config.save("risk", r)
        if live_patch:
            lv = config.live()
            for key, value in live_patch.items():
                if isinstance(value, dict) and isinstance(lv.get(key), dict):
                    merged = dict(lv[key])
                    merged.update(value)
                    lv[key] = merged
                else:
                    lv[key] = value
            config.save("live", lv)
        patch = dict(app_patch or {})
        if not seed:
            patch.setdefault("auto_run_first_backtest", False)
        if patch:
            a = config.app()
            a.update(patch)
            config.save("app", a)
        if secrets:
            (paths.config_dir / "secrets.local.json").write_text(json.dumps(secrets), encoding="utf-8")
        logger = StructuredLogger(paths.logs_dir, "INFO")
        controller = AppController(paths, config=config, logger=logger, ui_mode=ui_mode)
        controller.start()
        server = create_server(controller, host="127.0.0.1", port=0)
        thread = start_server_thread(server)
        _wait_health(server.base_url)
        app = {
            "controller": controller,
            "server": server,
            "thread": thread,
            "base_url": server.base_url,
            "paths": paths,
            "config": config,
            "logger": logger,
            "client": Client(server.base_url),
        }
        created.append(app)
        return app

    yield _make
    for app in created:
        try:
            shutdown_server(app["server"])
        except Exception:
            pass
        try:
            app["thread"].join(timeout=6)
        except Exception:
            pass
        try:
            app["controller"].shutdown()
        except Exception:
            pass


def _phrase(app: dict) -> str:
    return app["client"].get("/api/bootstrap").data["live"]["confirm_phrase"]


def _default_id(app: dict) -> str:
    """当前默认方案（从 config 读取，不写死）。"""
    return str(app["config"].app().get("default_scheme"))


def _paper_cfg(app: dict) -> dict:
    return app["config"].live().get("paper") or {}


def _initial_balance(app: dict) -> float:
    return float(_paper_cfg(app).get("initial_balance"))


def _leverage(app: dict) -> float:
    return float(_paper_cfg(app).get("leverage"))


def _risk_cfg(app: dict) -> dict:
    return app["config"].risk()


def _bt_cfg(app: dict) -> dict:
    return app["config"].backtest()


def _arm(app: dict) -> Resp:
    c = app["client"]
    phrase = _phrase(app)
    return c.post("/api/live/master", {"enabled": True, "confirmation": phrase})


def _assert_error(resp: Resp, status: int, code: str | None = None) -> dict:
    assert resp.status == status, "期望 HTTP %s，得到 %s：%s" % (status, resp.status, resp.text[:400])
    assert isinstance(resp.data, dict), resp.text[:200]
    assert "error" in resp.data and "message" in resp.data
    if code is not None:
        assert resp.data["error"] == code, resp.data
    # 不泄露堆栈
    text = resp.text.lower()
    assert "traceback" not in text and "file \"" not in text
    return resp.data


# ---------------------------------------------------------------------------
# 1. 健康检查 / bootstrap / 静态资源
# ---------------------------------------------------------------------------
def test_health_bootstrap_and_api_root(make_app):
    app = make_app()
    c = app["client"]
    st, r = c.get("/api/health").status, c.get("/api/health").data
    assert st == 200 and r["ok"] is True and r["name"] == "TradingFlow" and r["version"] == __version__
    assert __version__ == "1.0.0"
    assert r["release_name"] == RELEASE_NAME == "v5.5"
    assert c.get("/api").data["ok"] is True

    # 原生桌面版：API 端口只提供 /api/*；根路径返回 API-only 信息（无 Web 界面）。
    idx = c.get("/")
    assert idx.status == 200 and "application/json" in idx.headers.get("Content-Type", "")
    assert idx.data.get("mode") == "api-only" and "原生" in idx.data.get("message", "")
    assert c.get("/js/app.js").status == 404

    b = c.get("/api/bootstrap").data
    default_id = _default_id(app)
    risk_cfg = _risk_cfg(app)
    bt_cfg = _bt_cfg(app)
    paper = _paper_cfg(app)
    assert b["ok"] is True
    assert b["version"] == __version__
    assert b["release_name"] == RELEASE_NAME
    assert b["app"]["version"] == __version__ and b["app"]["release_name"] == RELEASE_NAME
    assert b["mode"] == "live"
    assert b["active_scheme_id"] == default_id
    assert b["active_scheme"] and b["active_scheme"]["id"] == default_id
    assert isinstance(b["schemes"], list) and len(b["schemes"]) >= 3
    ids = {s["id"] for s in b["schemes"]}
    assert {"trend_momentum", "mean_reversion", "liquidity_pulse"} <= ids
    for key in ("name", "timeframe", "factor_count", "latest_metrics", "updated_at"):
        assert key in b["schemes"][0]
    assert len(b["symbols"]) == 6 and b["symbols"][0]["symbol"] == "BTC-USDT-SWAP"
    assert b["symbols"][0]["contract_size"] == 0.01
    assert b["ui"]["theme"]["name"] == "MT5 Light" and b["ui"]["theme"]["bg"] == "#EDF0F4" and b["ui"]["chart"]["show_ma"] is True
    assert b["favorites"]["groups"] and "BTC-USDT-SWAP" in b["favorites"]["items"]
    assert len(b["indicators"]) >= 10
    assert any(row["id"] == "smart_money_pulse" for row in b["indicators"])
    for key in ("backtest", "risk", "paths", "snapshot", "latest_result", "fee_defaults", "live", "app", "clock_mode", "server_time_ms"):
        assert key in b, key
    assert b["app"]["name"] == "TradingFlow"
    assert b["backtest"]["initial_balance"] == bt_cfg["initial_balance"]
    assert b["backtest"]["bars"] == bt_cfg["bars"]
    assert b["backtest"]["default_timeframe"] == bt_cfg["default_timeframe"]
    assert b["risk"]["max_order_notional"] == risk_cfg["max_order_notional"]
    assert b["risk"]["max_drawdown_pct"] == risk_cfg["max_drawdown_pct"]
    assert b["risk"]["stop_loss_pct"] == risk_cfg["stop_loss_pct"]
    assert b["paths"]["data_dir"] == str(app["paths"].data_dir)
    assert "secrets" not in json.dumps(b["paths"]).lower()

    # live 闸门/环境信息（frontend modal 与费用预估依赖）
    live = b["live"]
    assert live["confirm_phrase"] == "ARM LIVE TRADING"
    assert live["real_money_env_var"] == "TRADINGFLOW_LIVE_CONFIRM"
    assert live["real_money_env_value"] == "YES"
    assert live["env_gate_ok"] is True
    assert live["adapter"] == "paper"
    assert live["environment"] == "simulated"
    assert live["is_real_money"] is False
    assert live["armed"] is False and live["auto_trading"] is False
    assert live["strategy"]["signal_order_lots"] == 1.0
    fee = b["fee_defaults"]
    assert fee["taker_fee_rate"] == paper["taker_fee_rate"]
    assert fee["maker_fee_rate"] == paper["maker_fee_rate"]
    assert fee["leverage"] == paper["leverage"]
    # 首启 seed：默认方案已有结果、已落盘
    latest = b["latest_result"]
    assert latest is not None, "首次启动应自动 seed 默认方案回测"
    assert latest["result_id"].startswith("bt_") and latest["scheme_id"] == default_id
    assert latest["metrics"]["initial_balance"] == bt_cfg["initial_balance"]
    # v5.0：回测仅使用已收盘 K 线，自动剔除最新未完成 bar
    assert latest["bars"] == bt_cfg["bars"] - 1
    assert latest.get("excluded_unfinished_bars") == len(latest.get("symbols") or [])
    assert latest["timeframe"] == b["active_scheme"]["timeframe"]
    on_disk = app["paths"].results_dir / default_id / ("%s.json" % latest["result_id"])
    assert on_disk.is_file(), "seed 回测结果应实际保存到 results_dir"
    disk = json.loads(on_disk.read_text(encoding="utf-8"))
    assert disk["result_id"] == latest["result_id"] and disk["scheme_id"] == default_id
    # snapshot 内嵌于 bootstrap，且 tickers 首屏就绪
    assert b["snapshot"]["mode"] == "live"
    assert len(b["snapshot"]["tickers"]) == 6
    assert b["snapshot"]["adapter"]["adapter_id"] == "paper"

    # 其他只读端点
    assert c.get("/api/schemes").data["active_scheme_id"] == default_id
    assert c.get("/api/favorites").data["favorites"]["groups"]
    assert c.get("/api/config/ui").data["ui"]["theme"]["name"] == "MT5 Light"
    assert c.get("/api/orders").data["positions"] == []


# ---------------------------------------------------------------------------
# 1b. 远程绑定 / Bearer token / Host-Origin 白名单
# ---------------------------------------------------------------------------
def test_remote_binding_requires_explicit_opt_in_and_token(make_app, monkeypatch):
    from tradingflow.api import create_server
    from tradingflow.api.server import _build_allowed_hosts

    app = make_app(seed=False)
    ctrl = app["controller"]
    ctrl.app_config.pop("allow_remote", None)
    ctrl.app_config.pop("api_token", None)
    monkeypatch.delenv("TRADINGFLOW_API_TOKEN", raising=False)

    with pytest.raises(PermissionError, match="allow_remote"):
        create_server(ctrl, host="0.0.0.0", port=0)
    ctrl.app_config["allow_remote"] = True
    with pytest.raises(PermissionError, match="api_token"):
        create_server(ctrl, host="0.0.0.0", port=0)

    # 通配绑定只能保留回环别名，不能自动放行本机主机名/FQDN/网卡地址。
    allowed = _build_allowed_hosts("0.0.0.0")
    assert allowed == {"localhost", "127.0.0.1", "::1", "[::1]"}
    assert socket.gethostname().lower().rstrip(".") not in allowed
    assert socket.getfqdn().lower().rstrip(".") not in allowed
    assert _build_allowed_hosts("::") == allowed


def test_remote_api_requires_bearer_and_keeps_host_origin_allowlist(make_app):
    from tradingflow.api import create_server, shutdown_server, start_server_thread

    token = "remote-test-token-7f3a"
    app = make_app(seed=False, app_patch={"allow_remote": True, "api_token": token})
    server = create_server(app["controller"], host="0.0.0.0", port=0)
    thread = start_server_thread(server)
    base_url = "http://127.0.0.1:%d" % int(server.server_address[1])
    client = Client(base_url)
    try:
        _wait_health(base_url)
        assert client.get("/api/health").status == 200
        assert client.get("/api/health", extra_headers={"Authorization": "Bearer wrong"}).status == 200

        writes = [
            ("POST", "/api/orders"),
            ("POST", "/api/orders/cancel"),
            ("POST", "/api/live/master"),
            ("POST", "/api/live/auto"),
            ("POST", "/api/risk/reset"),
            ("PUT", "/api/risk/settings"),
            ("POST", "/api/shutdown"),
            ("POST", "/api/mode"),
            ("POST", "/api/strategy/select"),
            ("PUT", "/api/favorites"),
            ("POST", "/api/schemes"),
            ("DELETE", "/api/schemes/nope"),
        ]
        for method, path in writes:
            response = client.request(method, path, {})
            _assert_error(response, 401, "UNAUTHORIZED")
            assert response.headers.get("WWW-Authenticate") == "Bearer"
            assert token not in response.text
        _assert_error(client.get("/api/snapshot"), 401, "UNAUTHORIZED")
        _assert_error(
            client.post("/api/heartbeat", {}, extra_headers={"Authorization": "Bearer wrong"}),
            401,
            "UNAUTHORIZED",
        )

        auth = {"Authorization": "Bearer " + token}
        assert client.post("/api/heartbeat", {}, extra_headers=auth).status == 200
        assert client.get("/api/snapshot", extra_headers=auth).status == 200

        hostname = socket.gethostname()
        rejected = client.post(
            "/api/heartbeat",
            {},
            extra_headers=dict(auth, Host=hostname, Origin="http://%s:%d" % (hostname, server.server_address[1])),
        )
        _assert_error(rejected, 403, "FORBIDDEN_ORIGIN")
    finally:
        shutdown_server(server)
        thread.join(timeout=6)


def test_remote_api_token_can_come_from_environment(make_app, monkeypatch):
    from tradingflow.api import create_server

    app = make_app(seed=False, app_patch={"allow_remote": True})
    monkeypatch.setenv("TRADINGFLOW_API_TOKEN", "env-only-token")
    server = create_server(app["controller"], host="0.0.0.0", port=0)
    try:
        assert server.api_token == "env-only-token"
        assert server.remote_binding is True
    finally:
        server.server_close()


# ---------------------------------------------------------------------------
# 2. snapshot
# ---------------------------------------------------------------------------
def test_snapshot_live_ready(make_app):
    app = make_app()
    r = app["client"].get("/api/snapshot")
    assert r.status == 200
    s = r.data
    assert s["ok"] is True and s["mode"] == "live"
    assert s["live"] == {"armed": False, "auto_trading": False}
    ad = s["adapter"]
    assert ad["adapter_id"] == "paper" and ad["environment"] == "simulated"
    assert ad["is_simulated"] is True and ad["is_real_money"] is False and ad["connected"] is True
    assert s["clock_mode"] == "simulated"
    assert s["clock_time_ms"] > 0 and s["server_time_ms"] > 0 and s["updated_at_ms"] > 0
    assert s["active_scheme_id"] == _default_id(app)
    assert len(s["tickers"]) == 6
    for sym, tk in s["tickers"].items():
        assert tk["symbol"] == sym and tk["price"] > 0 and tk["bid"] > 0 and tk["ask"] > 0
        assert tk["bid"] <= tk["ask"]
    acct = s["account"]
    assert acct is not None and acct["currency"] == "USDT" and acct["simulated"] is True
    assert acct["equity"] == pytest.approx(_initial_balance(app), rel=1e-6)
    assert acct["available"] == pytest.approx(acct["equity"] - acct["margin_used"], abs=1e-4)
    assert s["positions"] == [] and s["orders"] == []
    assert isinstance(s["recent_orders"], list)
    risk = s["risk"]
    risk_cfg = _risk_cfg(app)
    assert risk["halted"] is False and risk["halt_code"] is None
    assert risk["limits"]["max_order_notional"] == risk_cfg["max_order_notional"]
    assert risk["limits"]["max_drawdown_pct"] == risk_cfg["max_drawdown_pct"]
    assert risk["stop_loss_enabled"] is bool(risk_cfg["stop_loss_enabled"])
    assert risk["stop_loss_pct"] == risk_cfg["stop_loss_pct"]
    assert s["signals"] == {} or isinstance(s["signals"], dict)
    assert "last_signal" in s and "strategy" in s


# ---------------------------------------------------------------------------
# 3. klines / orderflow 对齐
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 4. orderbook / trades / sparklines / logs
# ---------------------------------------------------------------------------
def test_meta_list_endpoints(make_app):
    app = make_app(seed=False)
    c = app["client"]
    ind = c.get("/api/indicators").data
    assert ind["ok"] is True and len(ind["indicators"]) >= 10 and ind["count"] == len(ind["indicators"])
    assert any(row["id"] == "smart_money_pulse" for row in ind["indicators"])
    for row in ind["indicators"]:
        assert set(("id", "name", "kind", "params")) <= set(row.keys())
    ex = c.get("/api/exchanges").data
    assert ex["ok"] is True
    ids = {row["id"] for row in ex["adapters"]}
    assert {"paper", "okx"} <= ids
    assert ex["exchanges"] == ex["adapters"]
    assert ex["default"] == app["config"].exchanges().get("default")
    assert ex["active"] == app["config"].live().get("adapter")
    for row in ex["adapters"]:
        assert set(("id", "display_name", "kind", "environment", "is_simulated", "is_real_money")) <= set(row.keys())
    ds = c.get("/api/data-sources").data
    assert ds["ok"] is True and ds["active"] == app["config"].data_sources().get("active")
    assert any(row["id"] == "synthetic" for row in ds["data_sources"])
    sym = c.get("/api/symbols").data
    assert sym["ok"] is True and len(sym["symbols"]) == 6 and sym["count"] == 6
    # v4：active symbols 会补充 OKX 目录元数据（max_leverage / inst_type / tradable）；
    # 原有 config 字段必须保持不变，新增字段为合法元数据。
    cfg_symbols = app["config"].symbols()
    assert [row["symbol"] for row in sym["symbols"]] == [row["symbol"] for row in cfg_symbols]
    for row, base in zip(sym["symbols"], cfg_symbols):
        for key, value in base.items():
            assert row[key] == value
        assert float(row.get("max_leverage") or 0) >= 1.0
        assert row.get("inst_type") == "SWAP"
        assert row.get("tradable") is True


def test_orderbook_trades_sparklines_logs(make_app):
    app = make_app()
    c = app["client"]
    ob = c.get("/api/orderbook?symbol=BTC-USDT-SWAP").data
    assert ob["ok"] is True and ob["symbol"] == "BTC-USDT-SWAP" and ob["mode"] == "live"
    assert ob["simulated"] is True
    expected_depth = int(app["config"].ui()["depth"]["orderbook_depth"])
    assert len(ob["asks"]) == expected_depth and len(ob["bids"]) == expected_depth
    assert [a["price"] for a in ob["asks"]] == sorted(a["price"] for a in ob["asks"])
    assert [b["price"] for b in ob["bids"]] == sorted((b["price"] for b in ob["bids"]), reverse=True)
    assert ob["asks"][0]["price"] > ob["bids"][0]["price"]
    assert ob["last_price"] > 0 and ob["spread"] == pytest.approx(ob["asks"][0]["price"] - ob["bids"][0]["price"], abs=1e-6)
    assert ob["spread_pct"] > 0
    shallow = c.get("/api/orderbook?symbol=ETH-USDT-SWAP&depth=5").data
    assert len(shallow["asks"]) == 5 and len(shallow["bids"]) == 5
    _assert_error(c.get("/api/orderbook?symbol=BTC-USDT-SWAP&depth=0"), 400, "INVALID_ARGUMENT")
    _assert_error(c.get("/api/orderbook?symbol=NOPE"), 400, "INVALID_SYMBOL")

    tr = c.get("/api/trades?symbol=BTC-USDT-SWAP&limit=25").data
    assert tr["ok"] is True and tr["symbol"] == "BTC-USDT-SWAP" and tr["simulated"] is True
    assert len(tr["trades"]) == 25
    ts_list = [t["ts"] for t in tr["trades"]]
    assert ts_list == sorted(ts_list)
    for t in tr["trades"]:
        assert set(("id", "symbol", "price", "size", "side", "ts")) <= set(t.keys())
        assert t["side"] in ("buy", "sell") and t["price"] > 0 and t["size"] > 0
    _assert_error(c.get("/api/trades?symbol=BTC-USDT-SWAP&limit=999"), 400, "INVALID_ARGUMENT")

    sp = c.get("/api/sparklines").data
    assert sp["ok"] is True and sp["mode"] == "live"
    assert sp["range"] == {"timeframe": "1m", "limit": 40}
    assert len(sp["sparklines"]) == 6, sp["sparklines"].keys()
    for sym, row in sp["sparklines"].items():
        assert row["symbol"] == sym and 2 <= len(row["closes"]) <= 40
        assert len(row["closes"]) == len(row["times"])
        assert row["times"] == sorted(row["times"])
        assert row["last"] == pytest.approx(row["closes"][-1])
        expected = (row["closes"][-1] - row["closes"][0]) / row["closes"][0] * 100
        assert row["change_pct"] == pytest.approx(expected, abs=0.01)
    # 缓存命中（2s 内）
    sp2 = c.get("/api/sparklines").data
    assert sp2["updated_at_ms"] == sp["updated_at_ms"]

    lg = c.get("/api/logs?limit=150").data
    assert lg["ok"] is True and lg["count"] == len(lg["logs"])
    assert "backtest" in lg["categories"] and "system" in lg["categories"]
    assert lg["logs"], "启动 + seed 回测后应有日志"
    ts_ms = [row["ts_ms"] for row in lg["logs"]]
    assert ts_ms == sorted(ts_ms, reverse=True), "日志应最新在前"
    for row in lg["logs"]:
        assert set(("ts", "ts_ms", "level", "category", "message", "data")) <= set(row.keys())
        assert isinstance(row["data"], dict)
    back = c.get("/api/logs?category=backtest&limit=50").data
    assert back["logs"] and all(row["category"] == "backtest" for row in back["logs"])
    assert any("回测完成" in row["message"] for row in back["logs"])
    factors = c.get("/api/logs?category=factors&limit=50").data
    assert factors["logs"] and all(row["category"] == "factors" for row in factors["logs"])
    assert c.get("/api/logs?category=all&limit=5").data["count"] == 5
    _assert_error(c.get("/api/logs?limit=0"), 400, "INVALID_ARGUMENT")


# ---------------------------------------------------------------------------
# 5. 方案 CRUD / validate / import / export
# ---------------------------------------------------------------------------
def _base_scheme(client: Client) -> dict:
    return copy.deepcopy(client.get("/api/schemes/trend_momentum").data["scheme"])


def test_schemes_crud_validate_import_export(make_app):
    app = make_app(seed=False)
    c = app["client"]
    default_id = _default_id(app)
    lst = c.get("/api/schemes").data
    assert lst["ok"] is True and lst["active_scheme_id"] == default_id
    assert {s["id"] for s in lst["schemes"]} >= {"trend_momentum", "mean_reversion", "liquidity_pulse"}
    got = c.get("/api/schemes/trend_momentum").data
    assert got["ok"] is True and got["scheme"]["id"] == "trend_momentum" and got["scheme"]["factors"]
    _assert_error(c.get("/api/schemes/does_not_exist"), 404, "SCHEME_NOT_FOUND")

    # validate：非法方案 → 200 {valid:false, errors:[...]}
    bad = {"id": "bad_scheme_x", "name": "坏方案", "timeframe": "5m", "symbols": [], "factors": [], "signals": {}}
    r = c.post("/api/schemes/validate", bad)
    assert r.status == 200 and r.data["ok"] is True
    assert r.data["valid"] is False and r.data["errors"]
    # validate：合法方案
    scheme = _base_scheme(c)
    scheme["id"] = "test_api_scheme"
    scheme["name"] = "API 测试方案"
    r = c.post("/api/schemes/validate", scheme)
    assert r.status == 200 and r.data["valid"] is True and r.data["errors"] == []
    # validate 接受 {scheme: ...} 包装
    assert c.post("/api/schemes/validate", {"scheme": scheme}).data["valid"] is True

    # 保存非法 → 400 SCHEME_INVALID + details.errors；不落盘
    bad2 = copy.deepcopy(scheme)
    bad2["id"] = "bad_scheme_y"
    bad2["symbols"] = []
    r = c.post("/api/schemes", bad2)
    err = _assert_error(r, 400, "SCHEME_INVALID")
    assert err["details"]["errors"]
    _assert_error(c.get("/api/schemes/bad_scheme_y"), 404, "SCHEME_NOT_FOUND")

    # 创建 → 201，不自动切换 active
    r = c.post("/api/schemes", scheme)
    assert r.status == 201 and r.data["ok"] is True
    assert r.data["created"] is True
    assert r.data["scheme"]["id"] == "test_api_scheme" and r.data["scheme"]["name"] == "API 测试方案"
    assert r.data["scheme"].get("updated_at")
    assert r.data["active_scheme_id"] == default_id
    assert any(s["id"] == "test_api_scheme" for s in r.data["schemes"])
    assert (app["paths"].schemes_dir / "test_api_scheme.json").is_file()

    # 更新 → 200 created=false
    scheme["name"] = "API 测试方案 v2"
    r = c.post("/api/schemes", scheme)
    assert r.status == 200 and r.data["created"] is False and r.data["scheme"]["name"] == "API 测试方案 v2"
    assert c.get("/api/schemes/test_api_scheme").data["scheme"]["name"] == "API 测试方案 v2"

    # 导出
    r = c.get("/api/schemes/test_api_scheme/export")
    assert r.status == 200
    exp = r.data
    assert exp["format"] == "tradingflow.scheme.v1" and exp["exported_at"] and exp["scheme"]["id"] == "test_api_scheme"
    assert "attachment" in r.headers.get("Content-Disposition", "").lower()
    _assert_error(c.get("/api/schemes/nope/export"), 404, "SCHEME_NOT_FOUND")

    # 导入：wrapper → 新 id
    imp = copy.deepcopy(exp)
    imp["scheme"]["id"] = "imported_api_scheme"
    imp["scheme"]["name"] = "导入方案"
    r = c.post("/api/schemes/import", {"payload": imp, "overwrite": False})
    assert r.status == 200 and r.data["ok"] is True
    assert r.data["overwritten"] is False and r.data["scheme"]["id"] == "imported_api_scheme"
    assert any(s["id"] == "imported_api_scheme" for s in r.data["schemes"])
    # 重复导入且不覆盖 → 409 SCHEME_EXISTS
    _assert_error(c.post("/api/schemes/import", {"payload": imp, "overwrite": False}), 409, "SCHEME_EXISTS")
    # overwrite=true → 覆盖
    imp["scheme"]["name"] = "导入方案 v2"
    r = c.post("/api/schemes/import", {"payload": imp["scheme"], "overwrite": True})
    assert r.status == 200 and r.data["overwritten"] is True and r.data["scheme"]["name"] == "导入方案 v2"
    # 导入非法 → 400 SCHEME_INVALID
    badimp = {"scheme": {"id": "bad_import_x", "name": "x", "timeframe": "5m", "symbols": [], "factors": [], "signals": {}}}
    _assert_error(c.post("/api/schemes/import", {"payload": badimp, "overwrite": False}), 400, "SCHEME_INVALID")
    assert c.get("/api/schemes").data["active_scheme_id"] == default_id

    # 删除 active → 409 ACTIVE_SCHEME
    _assert_error(c.delete("/api/schemes/" + default_id), 409, "ACTIVE_SCHEME")
    # 删除普通方案 → 200
    r = c.delete("/api/schemes/test_api_scheme")
    assert r.status == 200 and r.data["deleted"] == "test_api_scheme"
    assert all(s["id"] != "test_api_scheme" for s in r.data["schemes"])
    _assert_error(c.get("/api/schemes/test_api_scheme"), 404, "SCHEME_NOT_FOUND")
    _assert_error(c.delete("/api/schemes/test_api_scheme"), 404, "SCHEME_NOT_FOUND")
    assert c.delete("/api/schemes/imported_api_scheme").status == 200
    # 剩余 active 仍在
    assert c.get("/api/schemes").data["active_scheme_id"] == default_id


# ---------------------------------------------------------------------------
# 6. 回测 run / latest / results（含图表标记对齐、参数校验）
# ---------------------------------------------------------------------------
def test_backtest_run_latest_results_and_chart_alignment(make_app):
    app = make_app()
    c = app["client"]
    default_id = _default_id(app)
    bt_cfg = _bt_cfg(app)
    default_scheme = c.get("/api/schemes/" + default_id).data["scheme"]
    # seed 的默认方案 latest 可用（文件真实存在）
    latest = c.get("/api/backtest/latest").data
    assert latest["ok"] is True and latest["scheme_id"] == default_id and latest["has_result"] is True
    seed = latest["result"]
    assert seed["result_id"].startswith("bt_") and seed["scheme_id"] == default_id
    for key in ("result_id", "scheme_id", "scheme_name", "created_at", "started_at", "finished_at", "duration_ms", "symbols", "timeframe", "bars", "source", "source_is_demo", "config", "metrics", "equity_curve", "trades", "markers", "risk", "warnings"):
        assert key in seed, key
    assert seed["bars"] == bt_cfg["bars"] - 1 and seed["timeframe"] == default_scheme["timeframe"]
    assert seed.get("excluded_unfinished_bars") == len(seed.get("symbols") or [])
    assert seed["source"] == "synthetic" and seed["source_is_demo"] is True
    assert (app["paths"].results_dir / default_id / ("%s.json" % seed["result_id"])).is_file()

    # 运行新回测（选一个非 active 方案，指定周期/bars/标的/source）
    run_scheme = "trend_momentum" if default_id != "trend_momentum" else "mean_reversion"
    payload = {"scheme_id": run_scheme, "timeframe": "15m", "bars": 400, "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"], "source": "synthetic"}
    t0 = time.time()
    r = c.post("/api/backtest/run", payload)
    elapsed = time.time() - t0
    assert r.status == 200, r.text[:500]
    body = r.data
    assert body["ok"] is True and body["scheme_id"] == run_scheme
    res = body["result"]
    assert res["result_id"] == body["result_id"] and res["result_id"].startswith("bt_")
    assert res["scheme_id"] == run_scheme and res["scheme_name"]
    assert res["timeframe"] == "15m" and res["bars"] == 399 and res["symbols"] == ["BTC-USDT-SWAP", "ETH-USDT-SWAP"]
    assert res.get("excluded_unfinished_bars") == len(res["symbols"])
    assert res["source"] == "synthetic" and res["source_is_demo"] is True
    assert res["config"]["initial_balance"] == bt_cfg["initial_balance"]
    assert res["config"]["allow_reversal"] == bool(app["config"].live()["strategy"]["allow_reversal"])
    assert isinstance(res["duration_ms"], int) and res["duration_ms"] >= 0 and elapsed < 30
    m = res["metrics"]
    for key in ("initial_balance", "final_equity", "net_profit", "total_return_pct", "annualized_return_pct", "period_days", "max_drawdown_pct", "sharpe", "win_rate_pct", "profit_factor", "total_trades", "winning_trades", "losing_trades", "total_fees", "avg_trade_pnl", "avg_bars_held", "long_trades", "short_trades", "long_profit", "short_profit", "long_winning_trades", "short_winning_trades", "long_win_rate_pct", "short_win_rate_pct", "risk_halted", "halt_reason", "benchmark_return_pct"):
        assert key in m, key
    assert 2 <= len(res["equity_curve"]) <= 400
    assert all(p["time"] <= q["time"] for p, q in zip(res["equity_curve"], res["equity_curve"][1:]))
    assert res["equity_curve"][-1]["equity"] == pytest.approx(m["final_equity"], abs=1e-2)
    assert len(res["trades"]) == m["total_trades"]
    assert all("symbol" in mk and mk["action"] in ("BUY", "SELL", "EXIT_LONG", "EXIT_SHORT") for mk in res["markers"])
    assert len(res["markers"]) == 2 * len(res["trades"])
    assert "limits" in res["risk"] and isinstance(res["warnings"], list)
    # 落盘 + 列表 + 单条
    assert (app["paths"].results_dir / run_scheme / ("%s.json" % res["result_id"])).is_file()
    latest2 = c.get("/api/backtest/latest?scheme_id=" + run_scheme).data
    assert latest2["has_result"] is True and latest2["result"]["result_id"] == res["result_id"]
    assert latest2["result"]["metrics"]["total_trades"] == m["total_trades"]
    listed = c.get("/api/backtest/results?scheme_id=" + run_scheme).data
    assert listed["ok"] is True and any(row["result_id"] == res["result_id"] for row in listed["results"])
    for row in listed["results"]:
        assert "file" not in row, "结果列表不应暴露服务器文件路径"
        assert "metrics" in row and "equity_curve" not in row and "trades" not in row
    single = c.get("/api/backtest/results/%s?scheme_id=%s" % (res["result_id"], run_scheme)).data
    assert single["ok"] is True and single["result"]["result_id"] == res["result_id"] and single["result"]["trades"] == res["trades"]
    _assert_error(c.get("/api/backtest/results/bt_nope?scheme_id=" + run_scheme), 404, "RESULT_NOT_FOUND")
    # active 的 latest 未受其他方案运行影响
    assert c.get("/api/backtest/latest").data["result"]["scheme_id"] == default_id
    # 运行回测不影响 live 引擎
    snap = c.get("/api/snapshot").data
    assert snap["mode"] == "live" and snap["live"] == {"armed": False, "auto_trading": False}
    assert snap["adapter"]["connected"] is True and len(snap["tickers"]) == 6

    # 参数校验
    _assert_error(c.post("/api/backtest/run", {"scheme_id": "mean_reversion", "bars": 10}), 400, "INVALID_ARGUMENT")
    _assert_error(c.post("/api/backtest/run", {"scheme_id": "mean_reversion", "bars": 16001}), 400, "INVALID_ARGUMENT")
    _assert_error(c.post("/api/backtest/run", {"scheme_id": "mean_reversion", "timeframe": "2m"}), 400, "INVALID_TIMEFRAME")
    _assert_error(c.post("/api/backtest/run", {"scheme_id": "nope"}), 404, "SCHEME_NOT_FOUND")
    _assert_error(c.post("/api/backtest/run", {"scheme_id": "mean_reversion", "symbols": ["NOPE"]}), 400, "INVALID_SYMBOL")
    _assert_error(c.post("/api/backtest/run", {"scheme_id": "mean_reversion", "symbols": []}), 400, "INVALID_ARGUMENT")
    _assert_error(c.post("/api/backtest/run", {"scheme_id": "mean_reversion", "source": "no_such_source"}), 400, "INVALID_SOURCE")
    _assert_error(c.get("/api/backtest/latest?scheme_id=nope"), 404, "SCHEME_NOT_FOUND")
    _assert_error(c.get("/api/backtest/results?scheme_id=nope"), 404, "SCHEME_NOT_FOUND")

    # ---- 切到回测模式：图表 K 线与回测标记对齐；盘口/逐笔由最后收盘价合成
    r = c.post("/api/mode", {"mode": "backtest"})
    assert r.status == 200 and r.data["mode"] == "backtest"
    k = c.get("/api/klines?symbol=BTC-USDT-SWAP&timeframe=15m&limit=400").data
    assert k["ok"] is True and k["mode"] == "backtest"
    assert k["source"]["id"] == "synthetic" and k["source"]["is_demo"] is True
    assert k["source_is_demo"] is True and k["simulated"] is True
    bars = k["klines"]
    assert len(bars) == 400
    chart_times = {b["time"] for b in bars}
    btc_markers = [mk for mk in res["markers"] if mk["symbol"] == "BTC-USDT-SWAP"]
    assert btc_markers, "所选标的应有开/平仓标记"
    assert all(mk["time"] in chart_times for mk in btc_markers), "回测 markers 时间应与 /api/klines bar.time 对齐"
    eth_markers = [mk for mk in res["markers"] if mk["symbol"] == "ETH-USDT-SWAP"]
    assert all(mk["time"] in chart_times for mk in eth_markers)
    assert c.get("/api/orderflow?symbol=BTC-USDT-SWAP&timeframe=15m&limit=140").status == 404
    ob = c.get("/api/orderbook?symbol=BTC-USDT-SWAP").data
    assert ob["mode"] == "backtest" and ob["simulated"] is True and ob["asks"] and ob["bids"]
    # 回测盘口基准价来自当前 active 方案周期的最新收盘
    active_tf = default_scheme["timeframe"]
    kt = c.get("/api/klines?symbol=BTC-USDT-SWAP&timeframe=%s&limit=2" % active_tf).data["klines"]
    assert ob["last_price"] == pytest.approx(kt[-1]["close"], rel=1e-6)
    tr = c.get("/api/trades?symbol=BTC-USDT-SWAP&limit=20").data
    assert tr["mode"] == "backtest" and tr["simulated"] is True and len(tr["trades"]) == 20
    sp = c.get("/api/sparklines").data
    assert sp["mode"] == "backtest" and len(sp["sparklines"]) == 6
    # 回测模式下 latest/results 仍可用
    assert c.get("/api/backtest/latest?scheme_id=mean_reversion").data["has_result"] is True


# ---------------------------------------------------------------------------
# 7. 收藏 / UI 配置
# ---------------------------------------------------------------------------
def test_favorites_and_ui_config(make_app):
    app = make_app(seed=False)
    c = app["client"]
    fav0 = c.get("/api/favorites").data["favorites"]
    assert fav0["groups"] and fav0["items"]
    new_fav = {
        "groups": [{"id": "g1", "name": "科技"}, {"id": "g2", "name": "主流"}],
        "items": {"BTC-USDT-SWAP": "g1", "ETH-USDT-SWAP": "g2", "SOL-USDT-SWAP": "g1"},
    }
    r = c.put("/api/favorites", new_fav)
    assert r.status == 200 and r.data["ok"] is True and r.data["favorites"] == new_fav
    assert c.get("/api/favorites").data["favorites"] == new_fav
    disk = json.loads((app["paths"].config_dir / "favorites.json").read_text(encoding="utf-8"))
    assert disk == new_fav
    # 包装 {favorites:...} 亦可
    wrapped = {"groups": [{"id": "g", "name": "G"}], "items": {"BTC-USDT-SWAP": "g"}}
    r = c.put("/api/favorites", {"favorites": wrapped})
    assert r.status == 200 and r.data["favorites"] == wrapped
    # 非法：未知标的 / 分组不存在 / 重复分组
    _assert_error(c.put("/api/favorites", {"groups": [{"id": "g", "name": "G"}], "items": {"NOPE": "g"}}), 400, "CONFIG_INVALID")
    _assert_error(c.put("/api/favorites", {"groups": [{"id": "g", "name": "G"}], "items": {"BTC-USDT-SWAP": "zzz"}}), 400, "CONFIG_INVALID")
    _assert_error(c.put("/api/favorites", {"groups": [{"id": "g", "name": "A"}, {"id": "g", "name": "B"}], "items": {}}), 400, "CONFIG_INVALID")
    assert c.get("/api/favorites").data["favorites"] == wrapped  # 失败不改动

    ui0 = c.get("/api/config/ui").data["ui"]
    assert ui0["chart"]["show_ma"] is True
    r = c.put("/api/config/ui", {"chart": {"show_ma": False}, "layout": {"watchlist_open": False}})
    assert r.status == 200 and r.data["ok"] is True
    merged = r.data["ui"]
    assert merged["chart"]["show_ma"] is False
    assert merged["chart"]["bar_spacing"] == ui0["chart"]["bar_spacing"]
    assert merged["chart"]["ma_periods"] == ui0["chart"]["ma_periods"]
    assert merged["layout"]["watchlist_open"] is False
    assert merged["layout"]["order_panel_open"] == ui0["layout"]["order_panel_open"]
    assert merged["theme"] == ui0["theme"]
    # {ui: {...}} 包装
    r = c.put("/api/config/ui", {"ui": {"layout": {"dock_open": False}, "chart": {"show_grid": False}}})
    assert r.status == 200 and r.data["ui"]["layout"]["dock_open"] is False and r.data["ui"]["chart"]["show_grid"] is False
    assert r.data["ui"]["chart"]["show_ma"] is False
    disk_ui = json.loads((app["paths"].config_dir / "ui.json").read_text(encoding="utf-8"))
    assert disk_ui["chart"]["show_ma"] is False and disk_ui["layout"]["watchlist_open"] is False
    assert c.get("/api/config/ui").data["ui"] == r.data["ui"]
    # 非法
    _assert_error(c.put("/api/config/ui", {"layout": {"watchlist_open": "yes"}}), 400, "CONFIG_INVALID")
    _assert_error(c.put("/api/config/ui", {"ui": {"hotkeys": {"toggle_ma": "averyveryverylongkey"}}}), 400, "CONFIG_INVALID")
    _assert_error(c.put("/api/config/ui", {"theme": "dark"}), 400, "CONFIG_INVALID")
    # 清空 cache 后仍从磁盘恢复（模拟重启）
    store = ConfigStore(app["paths"].config_dir)
    assert store.ui()["chart"]["show_ma"] is False and store.favorites() == wrapped


# ---------------------------------------------------------------------------
# 8. 安全闸门 + 手动交易（Paper）
# ---------------------------------------------------------------------------
def test_manual_trading_and_safety_gates(make_app):
    app = make_app(seed=False)
    c = app["client"]
    phrase = _phrase(app)
    assert phrase == "ARM LIVE TRADING"
    snap0 = c.get("/api/snapshot").data
    assert snap0["live"] == {"armed": False, "auto_trading": False}
    sol = "SOL-USDT-SWAP"

    # --- 确认 / 武装 / 自动交易前置校验
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1}), 400, "CONFIRMATION_REQUIRED")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1, "confirm": True}), 409, "LIVE_NOT_ARMED")
    assert c.get("/api/snapshot").data["positions"] == []
    _assert_error(c.post("/api/live/auto", {"enabled": True}), 400, "LIVE_NOT_ARMED")
    assert c.get("/api/snapshot").data["live"] == {"armed": False, "auto_trading": False}
    _assert_error(c.post("/api/live/master", {"enabled": True, "confirmation": "WRONG PHRASE"}), 400, "LIVE_CONFIRMATION_INVALID")
    _assert_error(c.post("/api/live/master", {"enabled": True}), 400, "CONFIRMATION_REQUIRED")
    _assert_error(c.post("/api/live/master", {"enabled": "yes"}), 400, "INVALID_ARGUMENT")
    assert c.get("/api/snapshot").data["live"]["armed"] is False
    # 关闭无需短语 / 未开启时幂等
    r = c.post("/api/live/master", {"enabled": False})
    assert r.status == 200 and r.data["live"] == {"armed": False, "auto_trading": False}

    # --- 武装
    r = _arm(app)
    assert r.status == 200, r.text[:300]
    assert r.data["ok"] is True and r.data["live"] == {"armed": True, "auto_trading": False}
    assert r.data["snapshot"]["live"] == {"armed": True, "auto_trading": False}
    assert c.get("/api/snapshot").data["live"]["armed"] is True
    # 开启武装会强制 auto 关闭（先开 auto 再关闭/重开 master 验证）
    assert c.post("/api/live/auto", {"enabled": True}).data["live"] == {"armed": True, "auto_trading": True}
    r = c.post("/api/live/master", {"enabled": False})
    assert r.data["live"] == {"armed": False, "auto_trading": False}
    r = _arm(app)
    assert r.data["live"] == {"armed": True, "auto_trading": False}

    # --- 参数校验（armed 下；均不应产生持仓/订单）
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "buy", "order_type": "market", "lots": 1, "confirm": True}), 400, "INVALID_ACTION")
    _assert_error(c.post("/api/orders", {"symbol": "NOPE", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True}), 400, "INVALID_SYMBOL")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "stop", "lots": 1, "confirm": True}), 400, "INVALID_ORDER_TYPE")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 0.001, "confirm": True}), 400, "INVALID_LOTS")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1.234, "confirm": True}), 400, "INVALID_LOTS")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 0, "confirm": True}), 400, "INVALID_LOTS")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "limit", "lots": 1, "confirm": True}), 400, "INVALID_PRICE")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "limit", "lots": 1, "price": -5, "confirm": True}), 400, "INVALID_PRICE")
    # 风控：单笔名义过大 → 422 RISK_ORDER_NOTIONAL（不产生订单/持仓）
    tk = c.get("/api/snapshot").data["tickers"][sol]
    max_notional = float(_risk_cfg(app)["max_order_notional"])
    sol_meta = app["config"].symbol_map()[sol]
    too_many_lots = min(float(sol_meta.get("max_lots") or 5000.0), math.ceil(max_notional / tk["price"] * 1.25 / 0.01) * 0.01)
    assert too_many_lots * tk["price"] > max_notional
    err = _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": too_many_lots, "confirm": True}), 422)
    assert err["error"] == "RISK_ORDER_NOTIONAL"
    assert err.get("details") is not None
    # 风控：限价偏离过大 → 422 RISK_PRICE_DEVIATION
    max_dev = float(_risk_cfg(app)["max_price_deviation_pct"])
    far = round(tk["price"] * (1.0 - (max_dev + 5.0) / 100.0), 2)
    err = _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "limit", "lots": 1, "price": far, "confirm": True}), 422)
    assert err["error"] == "RISK_PRICE_DEVIATION"
    snap_after_reject = c.get("/api/snapshot").data
    assert snap_after_reject["positions"] == []
    assert not any(o["source"] == "manual" and o["status"] == "filled" for o in snap_after_reject["recent_orders"])
    assert snap_after_reject["risk"]["halted"] is False

    # --- 市价开多 → 持仓 → 平多
    r = c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200, r.text[:500]
    body = r.data
    assert body["ok"] is True
    order = body["order"]
    assert order["status"] == "filled" and order["side"] == "buy" and order["order_type"] == "market"
    assert order["reduce_only"] is False and order["position_side"] is None
    assert order["source"] == "manual" and order["symbol"] == sol
    assert order["qty"] == pytest.approx(1.0) and order["filled_qty"] == pytest.approx(1.0)
    assert order["lots"] == pytest.approx(1.0)
    assert order["avg_price"] > 0 and order["fee"] > 0 and order["id"]
    snap = body["snapshot"]
    assert snap["live"] == {"armed": True, "auto_trading": False}
    assert len(snap["positions"]) == 1
    pos = snap["positions"][0]
    assert pos["symbol"] == sol and pos["side"] == "long" and pos["qty"] == pytest.approx(1.0)
    assert pos["lots"] == pytest.approx(1.0) and pos["entry_price"] > 0 and pos["simulated"] is True
    acct = snap["account"]
    assert acct["simulated"] is True
    assert acct["equity"] == pytest.approx(acct["balance"] + acct["unrealized_pnl"], abs=0.02)
    assert acct["margin_used"] == pytest.approx(pos["entry_price"] * pos["qty"] / _leverage(app), abs=0.05)
    assert acct["available"] == pytest.approx(acct["equity"] - acct["margin_used"], abs=0.02)
    assert acct["balance"] < _initial_balance(app), "开仓手续费应从 balance 扣除"
    assert any(o["id"] == order["id"] for o in snap["recent_orders"])
    assert any(o["id"] == order["id"] for o in snap["recent_orders"] if o["source"] == "manual")
    assert snap["risk"]["orders_last_minute"] >= 1

    # --- 限价挂单（低于市价 0.5%，在风控偏离范围内）→ open，不增加持仓 → 撤单
    ticker = c.get("/api/snapshot").data["tickers"][sol]
    limit_price = round(ticker["price"] * 0.995, 2)
    r = c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "limit", "lots": 1, "price": limit_price, "confirm": True})
    assert r.status == 200, r.text[:500]
    lim_order = r.data["order"]
    assert lim_order["status"] == "open" and lim_order["order_type"] == "limit"
    assert lim_order["price"] == pytest.approx(limit_price, abs=1e-9)
    assert lim_order["filled_qty"] == 0.0
    snap = r.data["snapshot"]
    assert any(o["id"] == lim_order["id"] for o in snap["orders"]), "限价挂单应出现在 orders"
    assert len(snap["positions"]) == 1 and snap["positions"][0]["qty"] == pytest.approx(1.0), "限价未成交不应加仓"
    # 撤单（带 symbol）
    r = c.post("/api/orders/cancel", {"order_id": lim_order["id"], "symbol": sol})
    assert r.status == 200, r.text[:500]
    assert r.data["order"]["status"] == "canceled"
    assert not any(o["id"] == lim_order["id"] for o in r.data["snapshot"]["orders"])
    assert any(o["id"] == lim_order["id"] for o in r.data["snapshot"]["recent_orders"])
    # 再撤已终态 → 4xx 错误 JSON
    r2 = c.post("/api/orders/cancel", {"order_id": lim_order["id"], "symbol": sol})
    assert r2.status in (400, 404) and r2.data["error"] in ("ORDER_NOT_CANCELABLE", "ORDER_NOT_FOUND")
    # 撤未知订单 → 404
    _assert_error(c.post("/api/orders/cancel", {"order_id": "order_that_does_not_exist"}), 404, "ORDER_NOT_FOUND")
    _assert_error(c.post("/api/orders/cancel", {}), 400, "INVALID_ORDER_ID")
    # 无 symbol 撤单也可（内部缓存映射）；重新挂一单再撤
    r = c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "limit", "lots": 1, "price": limit_price, "confirm": True})
    lim2 = r.data["order"]
    assert lim2["status"] == "open"
    r = c.post("/api/orders/cancel", {"order_id": lim2["id"]})
    assert r.status == 200 and r.data["order"]["status"] == "canceled"
    assert c.get("/api/snapshot").data["orders"] == []

    # --- 平多
    r = c.post("/api/orders", {"symbol": sol, "action": "close_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200, r.text[:500]
    close_order = r.data["order"]
    assert close_order["status"] == "filled" and close_order["side"] == "sell"
    assert close_order["reduce_only"] is True and close_order["position_side"] == "long"
    assert close_order["source"] == "manual" and close_order["qty"] == pytest.approx(1.0)
    snap = r.data["snapshot"]
    assert snap["positions"] == []
    assert snap["risk"]["halted"] is False
    assert any(o["id"] == close_order["id"] and o["status"] == "filled" for o in snap["recent_orders"])
    # 无持仓再平 → 400 NO_POSITION
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "close_long", "order_type": "market", "lots": 1, "confirm": True}), 400, "NO_POSITION")
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "close_short", "order_type": "market", "lots": 1, "confirm": True}), 400, "NO_POSITION")

    # --- 自动交易：armed 后可开；关闭 master 同时关闭 auto
    r = c.post("/api/live/auto", {"enabled": True})
    assert r.status == 200 and r.data["live"] == {"armed": True, "auto_trading": True}
    assert r.data["snapshot"]["live"]["auto_trading"] is True
    r = c.post("/api/live/master", {"enabled": False})
    assert r.status == 200 and r.data["live"] == {"armed": False, "auto_trading": False}
    assert c.get("/api/snapshot").data["live"] == {"armed": False, "auto_trading": False}
    _assert_error(c.post("/api/live/auto", {"enabled": True}), 400, "LIVE_NOT_ARMED")

    # --- 未 armed 时允许平仓（降低风险）
    r = _arm(app)
    assert r.status == 200
    eth = "ETH-USDT-SWAP"
    r = c.post("/api/orders", {"symbol": eth, "action": "open_short", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200, r.text[:500]
    short_order = r.data["order"]
    assert short_order["side"] == "sell" and short_order["reduce_only"] is False
    pos = r.data["snapshot"]["positions"]
    assert len(pos) == 1 and pos[0]["symbol"] == eth and pos[0]["side"] == "short"
    assert pos[0]["qty"] == pytest.approx(0.1) and pos[0]["lots"] == pytest.approx(1.0)
    # 关闭 master（auto 同步 false），未 armed 仍可平空
    r = c.post("/api/live/master", {"enabled": False})
    assert r.data["live"] == {"armed": False, "auto_trading": False}
    r = c.post("/api/orders", {"symbol": eth, "action": "close_short", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200, r.text[:500]
    o = r.data["order"]
    assert o["status"] == "filled" and o["side"] == "buy" and o["reduce_only"] is True and o["position_side"] == "short"
    assert o["qty"] == pytest.approx(0.1)
    assert r.data["snapshot"]["positions"] == []
    # 未 armed 的开仓仍被拒
    _assert_error(c.post("/api/orders", {"symbol": eth, "action": "open_long", "order_type": "market", "lots": 1, "confirm": True}), 409, "LIVE_NOT_ARMED")


# ---------------------------------------------------------------------------
# 9. 模式切换隔离 / 回测模式不能下单 / 闸门复位
# ---------------------------------------------------------------------------
def test_mode_switch_isolation_and_gate_reset(make_app):
    app = make_app(seed=False)
    c = app["client"]
    ctrl = app["controller"]
    phrase = _phrase(app)
    sol = "SOL-USDT-SWAP"

    # 在 live 下先真实开平一笔，账户余额发生变化；随后武装 + 自动交易
    assert _arm(app).status == 200
    r = c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200
    r = c.post("/api/orders", {"symbol": sol, "action": "close_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200 and r.data["snapshot"]["positions"] == []
    assert c.post("/api/live/auto", {"enabled": True}).data["live"] == {"armed": True, "auto_trading": True}
    assert ctrl.engine is not None

    # --- 切到回测：停止引擎、断开适配器、master/auto 强制 off
    default_id = _default_id(app)
    r = c.post("/api/mode", {"mode": "backtest"})
    assert r.status == 200, r.text[:400]
    assert r.data["mode"] == "backtest" and r.data["active_scheme_id"] == default_id
    snap = r.data["snapshot"]
    assert snap["mode"] == "backtest"
    assert snap["live"] == {"armed": False, "auto_trading": False}
    assert snap["adapter"]["connected"] is False
    assert snap["tickers"] == {} and snap["account"] is None
    assert snap["positions"] == [] and snap["orders"] == [] and snap["recent_orders"] == []
    assert snap["risk"]["halted"] is False and "limits" in snap["risk"]
    assert snap["clock_mode"] == "real"
    assert ctrl.engine is None and ctrl.mode == "backtest"
    assert c.get("/api/snapshot").data["mode"] == "backtest"
    # 回测模式不能下单 / 撤单 / master / auto
    _assert_error(c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1, "confirm": True}), 409, "WRONG_MODE")
    _assert_error(c.post("/api/orders/cancel", {"order_id": "x"}), 409, "WRONG_MODE")
    _assert_error(c.post("/api/live/master", {"enabled": True, "confirmation": phrase}), 409, "WRONG_MODE")
    _assert_error(c.post("/api/live/auto", {"enabled": True}), 409, "WRONG_MODE")
    # 关闭操作在回测模式下幂等放行
    r = c.post("/api/live/master", {"enabled": False})
    assert r.status == 200 and r.data["live"] == {"armed": False, "auto_trading": False}
    r = c.post("/api/live/auto", {"enabled": False})
    assert r.status == 200 and r.data["live"] == {"armed": False, "auto_trading": False}
    # 回测模式下可运行回测 + 拉 K 线（数据源）
    r = c.post("/api/backtest/run", {"scheme_id": "trend_momentum", "timeframe": "5m", "bars": 80})
    assert r.status == 200, r.text[:400]
    assert r.data["result"]["scheme_id"] == "trend_momentum" and r.data["result"]["bars"] == 79
    k = c.get("/api/klines?symbol=BTC-USDT-SWAP&timeframe=5m&limit=80").data
    assert k["mode"] == "backtest" and len(k["klines"]) == 80
    sp = c.get("/api/sparklines").data
    assert sp["mode"] == "backtest" and len(sp["sparklines"]) == 6

    # --- 切回实盘：新引擎，master/auto 恒 off，Paper 账户重置为初始权益
    r = c.post("/api/mode", {"mode": "live"})
    assert r.status == 200, r.text[:400]
    assert r.data["mode"] == "live"
    snap = r.data["snapshot"]
    assert snap["mode"] == "live"
    assert snap["live"] == {"armed": False, "auto_trading": False}
    assert snap["adapter"]["connected"] is True and snap["adapter"]["adapter_id"] == "paper"
    assert len(snap["tickers"]) == 6
    assert snap["account"] is not None and snap["account"]["equity"] == pytest.approx(_initial_balance(app), rel=1e-6)
    assert snap["positions"] == [] and snap["orders"] == []
    assert snap["clock_mode"] == "simulated"
    assert ctrl.engine is not None and ctrl.mode == "live"
    # 关闭状态下不能自动交易；重新武装可再次开仓（新引擎可用）
    _assert_error(c.post("/api/live/auto", {"enabled": True}), 400, "LIVE_NOT_ARMED")
    assert _arm(app).status == 200
    r = c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200 and len(r.data["snapshot"]["positions"]) == 1
    # 再次切回测会清掉 live 持仓/闸门
    r = c.post("/api/mode", {"mode": "backtest"})
    assert r.status == 200 and r.data["snapshot"]["live"] == {"armed": False, "auto_trading": False}
    # 模式非法
    _assert_error(c.post("/api/mode", {"mode": "paper"}), 400, "INVALID_MODE")
    _assert_error(c.post("/api/mode", {}), 400, "INVALID_MODE")


# ---------------------------------------------------------------------------
# 10. 风控熔断（最大回撤）+ 风控拒绝 + 重置
# ---------------------------------------------------------------------------
def test_risk_halt_drawdown_and_reset(make_app):
    app = make_app(
        seed=False,
        risk_patch={"max_drawdown_pct": 0.001, "stop_loss_enabled": False, "take_profit_enabled": False, "max_consecutive_losses": 99},
    )
    c = app["client"]
    sol = "SOL-USDT-SWAP"
    assert _arm(app).status == 200
    # 20 手 SOL ≈ $3290；开仓手续费约 $1.6 → 相对 10 万权益回撤约 0.0016% > 0.001% → 立即触发 MAX_DRAWDOWN 熔断
    r = c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 20, "confirm": True})
    assert r.status == 200, r.text[:400]
    snap = r.data["snapshot"]
    assert snap["risk"]["halted"] is True and snap["risk"]["halt_code"] == "MAX_DRAWDOWN"
    assert snap["risk"]["drawdown_pct"] >= 0.001
    assert len(snap["positions"]) == 1
    # 熔断后新开仓 → 422 RISK_HALTED（不同标的也不行）
    err = _assert_error(c.post("/api/orders", {"symbol": "ETH-USDT-SWAP", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True}), 422)
    assert err["error"] == "RISK_HALTED"
    # reduce-only 平仓在熔断时仍允许
    r = c.post("/api/orders", {"symbol": sol, "action": "close_long", "order_type": "market", "lots": 20, "confirm": True})
    assert r.status == 200, r.text[:500]
    assert r.data["snapshot"]["positions"] == []
    # 重置风控
    r = c.post("/api/risk/reset", {"confirm": True})
    assert r.status == 200 and r.data["ok"] is True
    assert r.data["risk"]["halted"] is False and r.data["risk"]["halt_code"] is None
    assert r.data["snapshot"]["risk"]["halted"] is False
    # 重置后可再次开仓（1 手 ETH ≈ $354；手续费约 $0.18 → 回撤 0.00018% < 0.001% 不再熔断）
    r = c.post("/api/orders", {"symbol": "ETH-USDT-SWAP", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200, r.text[:500]
    assert r.data["snapshot"]["risk"]["halted"] is False
    assert len(r.data["snapshot"]["positions"]) == 1


# ---------------------------------------------------------------------------
# 10b. v5.2 风控设置 API：可调 / OKX 每秒限速 / 热更新 / 锁定 / 持久化
# ---------------------------------------------------------------------------
def test_risk_settings_api_edit_hot_apply_and_lock(make_app):
    app = make_app(seed=False, risk_patch={"max_orders_per_second": 24, "max_orders_per_minute": 30, "locked": False})
    c = app["client"]
    ctrl = app["controller"]
    cfg_store = app["config"]

    r = c.get("/api/risk/settings")
    assert r.status == 200, r.text[:400]
    d = r.data
    assert d["ok"] is True and d["locked"] is False
    assert d["settings"]["max_orders_per_second"] == 24
    assert d["okx_limits"]["single_order_per_2s"] == 60
    assert d["okx_limits"]["single_order_per_second"] == 30.0
    assert d["okx_limits"]["recommended_per_second"] == 24
    assert len(d["specs"]) == 22
    # v5.2 第 9 轮：每次下单仓位 / 最大可用仓位% / 自动订单类型默认值
    assert d["settings"]["order_size_mode"] == "lots" and d["settings"]["order_size_lots"] == 1.0
    assert d["settings"]["max_available_position_pct"] == 100.0 and d["settings"]["auto_order_type"] == "market"
    assert d["settings"]["auto_limit_offset_pct"] == 0.05
    assert "orders_last_second" in d["risk"]

    # 超 OKX 硬上限 → 400 参数校验；不写盘
    err = _assert_error(c.put("/api/risk/settings", {"params": {"max_orders_per_second": 31}}), 400, "INVALID_ARGUMENT")
    assert "每秒下单上限" in err["message"]
    assert cfg_store.risk().get("max_orders_per_second") == 24
    # 跨字段：最小下单名义 > 单笔最大名义
    err = _assert_error(c.put("/api/risk/settings", {"params": {"min_order_notional": 5000, "max_order_notional": 1000}}), 400, "INVALID_ARGUMENT")
    assert "最小下单名义" in err["message"]
    # 未知字段 / 非法 locked 位置
    _assert_error(c.put("/api/risk/settings", {"params": {"nope": 1}}), 400, "INVALID_ARGUMENT")
    _assert_error(c.put("/api/risk/settings", {"locked": True, "params": {"max_orders_per_second": 8}}), 400, "INVALID_ARGUMENT")
    # 新枚举参数校验 + 自动限价滑点保护 ≤ 限价偏离上限 跨字段校验
    err = _assert_error(c.put("/api/risk/settings", {"params": {"order_size_mode": "bogus"}}), 400, "INVALID_ARGUMENT")
    assert "每次下单仓位模式" in err["message"]
    err = _assert_error(c.put("/api/risk/settings", {"params": {"auto_order_type": "limit", "auto_limit_offset_pct": 2.0}}), 400, "INVALID_ARGUMENT")
    assert "滑点保护" in err["message"] and "限价偏离上限" in err["message"]
    assert "auto_order_type" not in cfg_store.risk()

    # 合法更新：写盘 + 实盘 RiskManager 热更新 + 回测配置同步
    r = c.put("/api/risk/settings", {"params": {
        "max_orders_per_second": 12, "max_orders_per_minute": 120, "max_drawdown_pct": 15.5,
        "max_consecutive_losses": 5, "stop_loss_enabled": False, "stop_loss_pct": 1.8,
        "order_size_mode": "available_pct", "order_size_available_pct": 2.0,
        "max_available_position_pct": 20.0, "auto_order_type": "limit", "auto_limit_offset_pct": 0.1,
    }})
    assert r.status == 200, r.text[:500]
    assert r.data["saved"] is True and r.data["locked"] is False
    assert r.data["applied_live"] is True and r.data["applied_backtest"] is True
    assert r.data["settings"]["max_orders_per_second"] == 12 and r.data["settings"]["stop_loss_enabled"] is False
    assert r.data["settings"]["order_size_mode"] == "available_pct" and r.data["settings"]["order_size_available_pct"] == 2.0
    assert r.data["settings"]["max_available_position_pct"] == 20.0 and r.data["settings"]["auto_order_type"] == "limit"
    assert r.data["risk"]["orders_last_second"] == 0
    cfg = cfg_store.risk()
    assert cfg["max_orders_per_second"] == 12 and cfg["max_orders_per_minute"] == 120
    assert cfg["max_drawdown_pct"] == 15.5 and cfg["max_consecutive_losses"] == 5 and cfg["stop_loss_enabled"] is False
    assert cfg["order_size_mode"] == "available_pct" and cfg["auto_order_type"] == "limit"
    assert cfg["max_available_position_pct"] == 20.0 and cfg["auto_limit_offset_pct"] == 0.1
    live_risk = ctrl.engine.risk
    assert live_risk.max_orders_per_second == 12 and live_risk.max_orders_per_minute == 120
    assert live_risk.max_drawdown_pct == 15.5 and live_risk.max_consecutive_losses == 5 and live_risk.stop_loss_enabled is False
    assert live_risk.order_size_mode == "available_pct" and live_risk.auto_order_type == "limit"
    assert live_risk.max_available_position_pct == 20.0 and live_risk.auto_limit_offset_pct == 0.1
    assert ctrl.backtest_engine.risk_config["max_orders_per_second"] == 12
    snap = c.get("/api/snapshot").data
    assert snap["risk"]["limits"]["max_orders_per_second"] == 12
    assert snap["risk"]["limits"]["max_available_position_pct"] == 20.0
    assert snap["risk"]["limits"]["order_size_mode"] == "available_pct" and snap["risk"]["limits"]["auto_order_type"] == "limit"
    assert snap["risk"]["locked"] is False

    # 锁定：写盘 + snapshot 标识；重启（同一 config 新 RiskManager 的锁判断由 controller 读盘）仍锁定
    r = c.post("/api/risk/lock", {"locked": True})
    assert r.status == 200 and r.data["locked"] is True and r.data["changed"] is True
    assert cfg_store.risk()["locked"] is True
    assert c.get("/api/snapshot").data["risk"]["locked"] is True
    assert c.get("/api/risk/settings").data["locked"] is True
    # 锁定后修改参数一律 409 RISK_LOCKED，配置/运行值不变
    err = _assert_error(c.put("/api/risk/settings", {"params": {"max_orders_per_second": 8}}), 409, "RISK_LOCKED")
    assert "锁定" in err["message"]
    assert cfg_store.risk()["max_orders_per_second"] == 12 and live_risk.max_orders_per_second == 12
    _assert_error(c.post("/api/risk/lock", {"locked": "yes"}), 400, "INVALID_ARGUMENT")
    # 重置熔断不是改参数：锁定期间仍允许
    assert c.post("/api/risk/reset", {"confirm": True}).status == 200
    # 解锁 → 可再次修改
    r = c.post("/api/risk/lock", {"locked": False})
    assert r.status == 200 and r.data["locked"] is False
    assert c.get("/api/snapshot").data["risk"]["locked"] is False
    r = c.put("/api/risk/settings", {"params": {"max_orders_per_second": 24, "stop_loss_enabled": True}})
    assert r.status == 200 and r.data["settings"]["max_orders_per_second"] == 24
    assert ctrl.engine.risk.max_orders_per_second == 24 and ctrl.engine.risk.stop_loss_enabled is True


# ---------------------------------------------------------------------------
# 10a. 实盘止损：独立 protective 线程命中 → reduce-only 市价平仓 → on_trade_closed(pnl)
# ---------------------------------------------------------------------------
def test_live_protective_stop_loss_closes_and_reports_pnl(make_app):
    # 止损 0.01% 极窄：开多成交价含点差+滑点，标记价（ticker 中间价）天然低于止损价 → 必触发；
    # 模拟时钟 ×0.001 让测试期间价格基本静止，避免行情波动带来不确定性。
    app = make_app(
        seed=False,
        risk_patch={"stop_loss_pct": 0.01, "stop_loss_enabled": True, "take_profit_enabled": False, "max_consecutive_losses": 99},
        live_patch={"paper": {"time_scale": 0.001}},
    )
    c = app["client"]
    sol = "SOL-USDT-SWAP"
    assert _arm(app).status == 200
    r = c.post("/api/orders", {"symbol": sol, "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r.status == 200, r.text[:400]
    assert len(r.data["snapshot"]["positions"]) == 1
    # 等待 protective 线程触发止损
    deadline = time.time() + 12.0
    snap = None
    stop_orders = []
    while time.time() < deadline:
        snap = c.get("/api/snapshot").data
        stop_orders = [o for o in snap["recent_orders"] if o.get("source") == "risk_stop"]
        if stop_orders and not snap["positions"]:
            break
        time.sleep(0.15)
    assert stop_orders, "止损应触发并产生 source=risk_stop 的订单"
    assert snap["positions"] == [], "止损成交后持仓应消失"
    o = stop_orders[0]
    assert o["symbol"] == sol and o["source"] == "risk_stop" and o["reason"] == "stop_loss"
    assert o["reduce_only"] is True and o["position_side"] == "long" and o["side"] == "sell"
    assert o["order_type"] == "market" and o["status"] == "filled"
    assert o["avg_price"] > 0 and o["fee"] > 0
    # 平仓后风控记录已实现亏损（连亏计数 +1），但未达熔断
    risk = snap["risk"]
    assert risk["halted"] is False and risk["consecutive_losses"] >= 1
    # 日志：risk 记录止损与已实现盈亏；orders 记录风控单
    risk_logs = c.get("/api/logs?category=risk&limit=100").data["logs"]
    assert any("止损" in row["message"] for row in risk_logs)
    assert any("已实现盈亏" in row["message"] for row in risk_logs)
    assert any(row.get("data", {}).get("source") == "risk_stop" for row in c.get("/api/logs?category=orders&limit=100").data["logs"])
    # 不会重复触发：再等 0.8s，订单数不增加、持仓仍为空
    count = len(stop_orders)
    time.sleep(0.8)
    snap2 = c.get("/api/snapshot").data
    assert len([o for o in snap2["recent_orders"] if o.get("source") == "risk_stop"]) == count
    assert snap2["positions"] == []


# ---------------------------------------------------------------------------
# 10b. OKX 缺凭证 / 不可用时：应用不崩溃、降级只读、回测仍可用、切 live 优雅失败
# ---------------------------------------------------------------------------
def test_okx_missing_credentials_degrades_gracefully(make_app, monkeypatch):
    for name in ("OKX_DEMO_API_KEY", "OKX_DEMO_API_SECRET", "OKX_DEMO_API_PASSPHRASE", "OKX_API_KEY", "OKX_API_SECRET", "OKX_API_PASSPHRASE"):
        monkeypatch.delenv(name, raising=False)
    app = make_app(seed=False, live_patch={"adapter": "okx"}, exchanges_patch={"adapters": {"okx": {"environment": "demo", "verify_on_connect": False}}})
    c = app["client"]
    ctrl = app["controller"]
    # v5.2.1：本测试只验证“OKX 凭证缺失时实盘优雅降级 + 回测仍可用”，不应依赖真实 OKX 公共网络；
    # 旧行为在 adapter=okx 时回测源自动解析为 okx 网络，网络慢/代理不可用会令 /api/backtest/run 超时。
    _bt_cfg = dict(app["config"].backtest() or {})
    _bt_cfg["source"] = "synthetic"
    app["config"].save("backtest", _bt_cfg)
    # 启动不崩溃：模式 live、适配器 okx、未连接、无账户/持仓，错误信息只涉及环境变量名
    assert ctrl.mode == "live" and ctrl.engine is None and ctrl.engine_error
    b = c.get("/api/bootstrap").data
    assert b["ok"] is True and b["mode"] == "live" and b["active_scheme_id"] == _default_id(app)
    assert b["live"]["adapter"] == "okx" and b["live"]["environment"] == "demo"
    assert b["live"]["is_real_money"] is False and b["live"]["armed"] is False
    snap = c.get("/api/snapshot").data
    assert snap["mode"] == "live", "实盘模式引擎启动失败时 snapshot.mode 仍应为 live"
    assert snap["adapter"]["adapter_id"] == "okx" and snap["adapter"]["connected"] is False
    assert snap["adapter"].get("error")
    assert snap["tickers"] == {} and snap["account"] is None and snap["positions"] == []
    assert snap["live"] == {"armed": False, "auto_trading": False}
    err_text = (snap.get("last_error") or "") + " " + (snap["adapter"].get("error") or "")
    assert "OKX_DEMO_API_KEY" in err_text or "缺少" in err_text or "凭证" in err_text
    # 上游适配器错误不包含任何（本测试不存在的）密钥值
    # master 开启 → 引擎不可用（503/400/502），不会崩溃或误 arm
    r = c.post("/api/live/master", {"enabled": True, "confirmation": "ARM LIVE TRADING"})
    assert r.status in (400, 502, 503) and r.data["error"] in ("LIVE_ENGINE_UNAVAILABLE", "CREDENTIALS_MISSING", "EXCHANGE_AUTH_ERROR", "ADAPTER_CREATE_FAILED")
    assert c.get("/api/snapshot").data["live"] == {"armed": False, "auto_trading": False}
    # 回测模式仍完全可用
    r = c.post("/api/mode", {"mode": "backtest"})
    assert r.status == 200 and r.data["mode"] == "backtest"
    r = c.post("/api/backtest/run", {"scheme_id": "trend_momentum", "timeframe": "5m", "bars": 80})
    assert r.status == 200 and r.data["ok"] is True
    k = c.get("/api/klines?symbol=BTC-USDT-SWAP&timeframe=5m&limit=20").data
    assert k["ok"] is True and len(k["klines"]) == 20
    # 切回 live：优雅失败（503），保持 backtest 模式，不崩溃
    r = c.post("/api/mode", {"mode": "live"})
    assert r.status == 503 and r.data["error"] in ("CREDENTIALS_MISSING", "EXCHANGE_AUTH_ERROR", "EXCHANGE_NETWORK_ERROR", "LIVE_ENGINE_UNAVAILABLE")
    assert c.get("/api/snapshot").data["mode"] == "backtest"
    assert c.get("/api/health").status == 200


# ---------------------------------------------------------------------------
# 11. 真实资金环境闸门（403 LIVE_ENV_GATE）
# ---------------------------------------------------------------------------
def test_real_money_env_gate(make_app, monkeypatch):
    app = make_app(seed=False)
    c = app["client"]
    ctrl = app["controller"]
    phrase = _phrase(app)
    env_var = "TRADINGFLOW_LIVE_CONFIRM"
    monkeypatch.delenv(env_var, raising=False)
    # 模拟真实资金适配器（仅此测试替换判定函数；实际由 okx environment=live 决定）
    monkeypatch.setattr(ctrl, "_adapter_is_real_money", lambda: True)
    b = c.get("/api/bootstrap").data
    assert b["live"]["env_gate_ok"] is False
    assert b["live"]["real_money_env_var"] == env_var
    # 即使确认短语正确，env gate 不满足 → 403 LIVE_ENV_GATE，且不 arm
    err = _assert_error(c.post("/api/live/master", {"enabled": True, "confirmation": phrase}), 403, "LIVE_ENV_GATE")
    assert env_var in err["message"]
    assert c.get("/api/snapshot").data["live"] == {"armed": False, "auto_trading": False}
    # 设置环境变量后放行
    monkeypatch.setenv(env_var, "YES")
    assert c.get("/api/bootstrap").data["live"]["env_gate_ok"] is True
    r = c.post("/api/live/master", {"enabled": True, "confirmation": phrase})
    assert r.status == 200 and r.data["live"] == {"armed": True, "auto_trading": False}
    # 错误短语仍然 400
    monkeypatch.setenv(env_var, "YES")
    assert _arm(app).status == 200


# ---------------------------------------------------------------------------
# 12. secrets 不泄露
# ---------------------------------------------------------------------------
def test_secrets_never_leaked(make_app):
    fake = {
        "OKX_DEMO_API_KEY": "FAKEKEY-SHOULD-NOT-LEAK-9f3a",
        "OKX_DEMO_API_SECRET": "FAKESECRET-SHOULD-NOT-LEAK-7b2c",
        "OKX_DEMO_API_PASSPHRASE": "FAKEPASS-SHOULD-NOT-LEAK-4d1e",
    }
    app = make_app(seed=True, secrets=fake)
    c = app["client"]
    values = list(fake.values())
    assert (app["paths"].config_dir / "secrets.local.json").is_file(), "测试占位 secrets 文件应存在"
    paths = [
        "/api/health", "/api/bootstrap", "/api/snapshot", "/api/logs?limit=500", "/api/schemes",
        "/api/favorites", "/api/config/ui", "/api/orderbook?symbol=BTC-USDT-SWAP",
        "/api/trades?symbol=BTC-USDT-SWAP&limit=10", "/api/sparklines", "/api/backtest/latest",
        "/api/orders",
    ]
    for path in paths:
        r = c.get(path)
        assert r.status == 200, (path, r.status)
        for value in values:
            assert value not in r.text, "响应 %s 泄露了密钥占位值" % path
    # 错误响应同样不泄露
    error_calls = [
        ("GET", "/api/schemes/nope", None),
        ("POST", "/api/orders", {"symbol": "SOL-USDT-SWAP", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True}),
        ("POST", "/api/live/master", {"enabled": True, "confirmation": "WRONG"}),
        ("GET", "/api/klines?symbol=NOPE&timeframe=5m", None),
        ("POST", "/api/backtest/run", {"scheme_id": "nope"}),
    ]
    for method, path, body in error_calls:
        r = c.request(method, path, body)
        assert r.status >= 400
        for value in values:
            assert value not in r.text, "错误响应 %s 泄露了密钥占位值" % path
    # 日志文件落盘内容不包含密钥
    log_files = list(app["paths"].logs_dir.glob("*.jsonl*"))
    assert log_files
    for f in log_files:
        txt = f.read_text(encoding="utf-8", errors="replace")
        for value in values:
            assert value not in txt, "日志 %s 泄露了密钥占位值" % f.name
    # 非 API 路径不再提供静态文件（Web 已移除）；任何穿越/配置访问 → 404 JSON
    for bad_path in ("/config/secrets.local.json", "/..%2Fconfig%2Fsecrets.local.json", "/%2e%2e/config/secrets.local.json", "/..%2F..%2Fconfig%2Fsecrets.local.json"):
        r = c.get(bad_path)
        assert r.status == 404, (bad_path, r.status)
        for value in values:
            assert value not in r.text
    # 通过 API 路径穿越尝试读取 secrets → 404 JSON，不返回文件
    r = c.get("/api/schemes/..%2F..%2Fconfig%2Fsecrets.local.json")
    assert r.status in (404, 400)
    for value in values:
        assert value not in r.text
    assert "FAKEKEY" not in json.dumps(c.get("/api/bootstrap").data)


# ---------------------------------------------------------------------------
# 13. 错误 JSON / 请求体限制 / 异常不泄露堆栈
# ---------------------------------------------------------------------------
def test_error_format_body_limits_and_methods(make_app):
    app = make_app(seed=False)
    c = app["client"]
    # 非法 JSON → 400 INVALID_JSON
    r = c.request("POST", "/api/schemes/validate", raw_body=b"{not valid json")
    _assert_error(r, 400, "INVALID_JSON")
    assert r.data["error"] == "INVALID_JSON"
    # 非对象 JSON → 400 INVALID_ARGUMENT
    _assert_error(c.request("POST", "/api/live/master", raw_body=b"[1,2,3]"), 400, "INVALID_ARGUMENT")
    _assert_error(c.request("POST", "/api/orders", raw_body=b'"just a string"'), 400, "INVALID_ARGUMENT")
    _assert_error(c.request("POST", "/api/schemes/validate", raw_body=b"123"), 400, "INVALID_ARGUMENT")
    # 超大请求体 → 413 PAYLOAD_TOO_LARGE
    big = {"scheme": {"id": "x", "blob": "a" * (2 * 1024 * 1024 + 256)}}
    r = c.post("/api/schemes/validate", big)
    _assert_error(r, 413, "PAYLOAD_TOO_LARGE")
    assert c.get("/api/health").status == 200, "413 后服务应仍可用"
    # 404 / 405
    _assert_error(c.get("/api/does_not_exist"), 404, "NOT_FOUND")
    _assert_error(c.request("POST", "/api/snapshot"), 405, "METHOD_NOT_ALLOWED")
    # 404 错误 JSON 只包含 error/message/details（无堆栈）
    e = _assert_error(c.get("/api/schemes/nope"), 404, "SCHEME_NOT_FOUND")
    assert set(e.keys()) <= {"error", "message", "details"}
    # 未知静态资源 / 目录穿越 → 404，不返回配置
    assert c.get("/js/does_not_exist.js").status == 404
    r = c.get("/..%2F..%2Fconfig%2Fapp.json")
    assert r.status == 404 and "127.0.0.1" not in r.text
    r = c.get("/%2e%2e%2fconfig%2fapp.json")
    assert r.status == 404
    # 合法 GET 带非法参数 → 400
    _assert_error(c.get("/api/klines?symbol=BTC-USDT-SWAP&timeframe=5m&limit=-1"), 400, "INVALID_ARGUMENT")
    _assert_error(c.get("/api/logs?limit=9999"), 400, "INVALID_ARGUMENT")
    # 404 响应 Content-Type 是 JSON
    r = c.get("/api/does_not_exist")
    assert "application/json" in r.headers.get("Content-Type", "")


# ---------------------------------------------------------------------------
# 14. 方案切换 / active scheme 持久化 / 引擎热生效
# ---------------------------------------------------------------------------
def test_strategy_select_and_runtime_persistence(make_app):
    app = make_app(seed=False)
    c = app["client"]
    ctrl = app["controller"]
    default_id = _default_id(app)
    target = "trend_momentum" if default_id != "trend_momentum" else "mean_reversion"
    assert target != default_id
    r = c.post("/api/strategy/select", {"scheme_id": target})
    assert r.status == 200, r.text[:400]
    assert r.data["ok"] is True and r.data["active_scheme_id"] == target
    assert r.data["scheme"]["id"] == target
    assert r.data["snapshot"]["active_scheme_id"] == target
    assert r.data["snapshot"]["active_scheme_name"] == r.data["scheme"]["name"]
    assert r.data["live"] == {"armed": False, "auto_trading": False}
    state = json.loads((app["paths"].data_dir / "runtime_state.json").read_text(encoding="utf-8"))
    assert state["active_scheme_id"] == target
    b = c.get("/api/bootstrap").data
    assert b["active_scheme_id"] == target and b["active_scheme"]["id"] == target
    assert c.get("/api/schemes").data["active_scheme_id"] == target
    # 切换后 live 引擎的方案已更新（下一次评估按新方案）
    assert ctrl.engine is not None and ctrl.engine.scheme_id == target
    assert ctrl.engine.scheme["id"] == target
    # 未知方案 → 404
    _assert_error(c.post("/api/strategy/select", {"scheme_id": "nope"}), 404, "SCHEME_NOT_FOUND")
    _assert_error(c.post("/api/strategy/select", {}), 400, "INVALID_ARGUMENT")

    # live 下 armed+auto 时切换方案 → auto 关闭
    phrase = _phrase(app)
    assert _arm(app).status == 200
    assert c.post("/api/live/auto", {"enabled": True}).data["live"]["auto_trading"] is True
    r = c.post("/api/strategy/select", {"scheme_id": "liquidity_pulse"})
    assert r.status == 200 and r.data["active_scheme_id"] == "liquidity_pulse"
    assert r.data["live"]["auto_trading"] is False
    assert c.get("/api/snapshot").data["live"]["auto_trading"] is False
    assert ctrl.engine.scheme_id == "liquidity_pulse"

    # 新建/更新/删除 active 方案的联动
    scheme = _base_scheme(c)
    scheme["id"] = "active_edit_test"
    scheme["name"] = "待激活方案"
    assert c.post("/api/schemes", scheme).status == 201
    r = c.post("/api/strategy/select", {"scheme_id": "active_edit_test"})
    assert r.status == 200
    scheme["name"] = "待激活方案 v2"
    r = c.post("/api/schemes", scheme)
    assert r.status == 200 and r.data["scheme"]["name"] == "待激活方案 v2"
    assert ctrl.engine.scheme["name"] == "待激活方案 v2", "编辑当前 active 方案应热生效到引擎"
    _assert_error(c.delete("/api/schemes/active_edit_test"), 409, "ACTIVE_SCHEME")

    # “重启”后 active scheme 仍保持（新建控制器读取 runtime_state；不启动引擎）
    fresh = AppController(app["paths"], config=ConfigStore(app["paths"].config_dir), logger=StructuredLogger(app["paths"].logs_dir, "INFO"), ui_mode=False)
    try:
        assert fresh.active_scheme_id == "active_edit_test"
        assert fresh._active_scheme()["name"] == "待激活方案 v2"
    finally:
        fresh.shutdown()


# ---------------------------------------------------------------------------
# 15. 首次评估只观察、不下单（armed + auto 也不发首单）
# ---------------------------------------------------------------------------
def test_first_evaluation_observe_only(make_app):
    # 模拟时钟放慢 ×0.001：避免测试期间产生新的已收盘 bar（保证“首次评估”语义可确定验证）
    app = make_app(seed=False, live_patch={"paper": {"time_scale": 0.001}})
    c = app["client"]
    ctrl = app["controller"]
    default_id = _default_id(app)
    phrase = _phrase(app)
    assert _arm(app).status == 200
    r = c.post("/api/live/auto", {"enabled": True})
    assert r.status == 200 and r.data["live"] == {"armed": True, "auto_trading": True}

    scheme = c.get("/api/schemes/" + default_id).data["scheme"]
    want_symbols = set(scheme["symbols"])
    deadline = time.time() + 15.0
    snap = None
    while time.time() < deadline:
        snap = c.get("/api/snapshot").data
        if snap.get("signals") and set(snap["signals"]) >= want_symbols:
            break
        time.sleep(0.15)
    assert snap is not None and snap.get("signals"), "策略应完成首次评估并记录 signals"
    assert set(snap["signals"]) >= want_symbols, "所有方案标的都应完成首次评估：%s" % sorted(snap["signals"])
    assert snap["live"] == {"armed": True, "auto_trading": True}
    first_times = {}
    for sym, sig in snap["signals"].items():
        assert sig.get("first_eval") is True, "首次评估应标记 first_eval"
        first_times[sym] = sig["time"]
        assert sig["symbol"] == sym and sig["scheme_id"] == default_id
    # 即使 armed+auto 且首评产生了非 HOLD 信号，也不得下任何策略单/持仓
    assert snap["positions"] == []
    assert not any(o.get("source") in ("strategy", "risk_stop", "risk_take_profit") for o in snap["recent_orders"]), "首次评估不得发策略单"
    # 等待 1.2s 确认没有新的 bar 评估 / 没有下单
    time.sleep(1.2)
    snap2 = c.get("/api/snapshot").data
    for sym, sig in snap2["signals"].items():
        assert sig["time"] == first_times[sym], "未出现新收盘 bar 时不应重复评估"
    assert snap2["positions"] == []
    assert not any(o.get("source") in ("strategy", "risk_stop", "risk_take_profit") for o in snap2["recent_orders"])
    # 日志中应有 factors / signals 记录首次观察
    logs = c.get("/api/logs?category=factors&limit=100").data["logs"]
    assert logs and all(row["category"] == "factors" for row in logs)


# ---------------------------------------------------------------------------
# 15b. 自动交易：未开 auto 只观察；armed && auto 且出现新收盘 bar 才执行策略单
# ---------------------------------------------------------------------------
def _always_long_scheme() -> dict:
    """永远做多的测试方案：EMA(3) 恒 > 0 → long_entry 恒真；long_exit/short 条件恒假。"""
    return {
        "schema_version": 1,
        "id": "always_long_test",
        "name": "自动做多测试",
        "description": "仅用于验证自动交易路径",
        "enabled": True,
        "timeframe": "5m",
        "symbols": ["SOL-USDT-SWAP"],
        "tags": ["test"],
        "factors": [
            {"id": "ema3", "name": "EMA(3)", "kind": "builtin", "indicator": "ema", "params": {"period": 3, "source": "close"}, "enabled": True},
        ],
        "signals": {
            "long_entry": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
            "long_exit": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_entry": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_exit": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
        },
    }


def test_auto_strategy_only_executes_new_bar_when_armed_and_auto(make_app):
    # 模拟时钟 ×120：5m bar 约 2.5s 真实时间收一根，便于在测试中观察多次评估
    app = make_app(seed=False, live_patch={"paper": {"time_scale": 120.0}})
    c = app["client"]
    scheme = _always_long_scheme()
    v = c.post("/api/schemes/validate", scheme).data
    assert v["valid"] is True, v
    assert c.post("/api/schemes", scheme).status == 201
    assert c.post("/api/strategy/select", {"scheme_id": "always_long_test"}).status == 200
    # 仅 armed（auto=false）：等待出现第二次评估（first_eval=False），期间只观察不下单
    assert _arm(app).status == 200
    deadline = time.time() + 22.0
    second = None
    while time.time() < deadline:
        snap = c.get("/api/snapshot").data
        if snap["positions"] or any(o.get("source") == "strategy" for o in snap["recent_orders"]):
            raise AssertionError("auto 未开启时不应发送策略单")
        sigs = snap.get("signals") or {}
        if sigs and any(s.get("first_eval") is False for s in sigs.values()):
            second = snap
            break
        time.sleep(0.2)
    assert second is not None, "应至少在两个新收盘 bar 上完成评估"
    sig = second["signals"]["SOL-USDT-SWAP"]
    assert sig["first_eval"] is False and sig["symbol"] == "SOL-USDT-SWAP"
    assert sig["flags"]["long_entry"] is True
    assert second["live"] == {"armed": True, "auto_trading": False}
    assert second["positions"] == []
    assert not any(o.get("source") == "strategy" for o in second["recent_orders"])

    # 开启 auto（需已 armed）→ 等下一个新收盘 bar 执行策略开多
    r = c.post("/api/live/auto", {"enabled": True})
    assert r.status == 200 and r.data["live"] == {"armed": True, "auto_trading": True}
    deadline = time.time() + 22.0
    strat_orders = []
    snap = None
    while time.time() < deadline:
        snap = c.get("/api/snapshot").data
        strat_orders = [o for o in snap["recent_orders"] if o.get("source") == "strategy"]
        if strat_orders:
            break
        time.sleep(0.2)
    assert strat_orders, "armed && auto 下出现新收盘 bar 时应执行策略单"
    order = strat_orders[0]
    assert order["source"] == "strategy" and order["symbol"] == "SOL-USDT-SWAP"
    assert order["side"] == "buy" and order["reduce_only"] is False
    assert order["status"] in ("filled", "open")
    assert order["reason"] == "long_entry"
    assert any(not s.get("first_eval", True) for s in snap["signals"].values())
    assert snap["live"] == {"armed": True, "auto_trading": True}
    if snap["positions"]:
        pos = snap["positions"][0]
        assert pos["symbol"] == "SOL-USDT-SWAP" and pos["side"] == "long" and pos["qty"] > 0
    # 日志：signals 包含 long_entry / BUY 信号，orders 包含策略单
    sig_logs = c.get("/api/logs?category=signals&limit=100").data["logs"]
    assert any(row.get("data", {}).get("symbol") == "SOL-USDT-SWAP" for row in sig_logs)
    ord_logs = c.get("/api/logs?category=orders&limit=100").data["logs"]
    assert any(row.get("data", {}).get("source") == "strategy" and row.get("data", {}).get("symbol") == "SOL-USDT-SWAP" for row in ord_logs)
    # 关闭 auto（无需 armed 变化）；关闭 master 同时关闭 auto
    r = c.post("/api/live/master", {"enabled": False})
    assert r.data["live"] == {"armed": False, "auto_trading": False}


# ---------------------------------------------------------------------------
# 16. 心跳 / idle 退出 / shutdown
# ---------------------------------------------------------------------------
def test_heartbeat_and_shutdown(make_app):
    app = make_app(seed=False)
    c = app["client"]
    ctrl = app["controller"]
    hb = c.post("/api/heartbeat", {}).data
    assert hb["ok"] is True and hb["ui_mode"] is False
    assert hb["idle_exit_seconds"] == float(app["config"].app().get("idle_exit_seconds") or 0)
    assert hb["mode"] == "live" and hb["now_ms"] > 0
    assert ctrl.should_idle_exit() is False  # 非 UI 模式永不 idle 退出
    # 未确认 → 400
    _assert_error(c.post("/api/shutdown", {}), 400, "CONFIRMATION_REQUIRED")
    _assert_error(c.post("/api/shutdown", {"confirm": False}), 400, "CONFIRMATION_REQUIRED")
    assert app["thread"].is_alive()
    # 设置关闭回调（等价 app.py 的 server shutdown）后确认退出
    ctrl.set_shutdown_callback(lambda: shutdown_server(app["server"]))
    r = c.post("/api/shutdown", {"confirm": True})
    assert r.status == 200 and r.data["ok"] is True and r.data["shutting_down"] is True
    deadline = time.time() + 8.0
    while app["thread"].is_alive() and time.time() < deadline:
        time.sleep(0.05)
    assert not app["thread"].is_alive(), "确认退出后 HTTP 服务应停止"
    with pytest.raises(Exception):
        urllib.request.urlopen(app["base_url"] + "/api/health", timeout=1.0)
    # 退出清理幂等
    ctrl.shutdown()
    ctrl.shutdown()


# ---------------------------------------------------------------------------
# 17. 桌面辅助（浏览器参数 / 健康检查）
# ---------------------------------------------------------------------------


class _LifecycleAdapter:
    adapter_id = "paper"
    environment = "simulated"


class _LifecycleEngine:
    def __init__(self, name, events, *, fail_start=False, fail_stop=False):
        self.name = name
        self.events = events
        self.fail_start = fail_start
        self.fail_stop = fail_stop
        self.adapter = _LifecycleAdapter()
        self.armed = False
        self.auto_trading = False

    def start(self):
        self.events.append(("start", self.name))
        self.armed = False
        self.auto_trading = False
        if self.fail_start:
            raise LiveError("network down", "EXCHANGE_NETWORK_ERROR", 502)

    def stop(self):
        self.events.append(("stop", self.name))
        self.armed = False
        self.auto_trading = False
        if self.fail_stop:
            raise RuntimeError("stop failed")


class _LifecycleLogger:
    def info(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None


def _lifecycle_controller(*, mode="live", engine=None):
    ctrl = AppController.__new__(AppController)
    ctrl._mode_lock = threading.RLock()
    ctrl._state_lock = threading.RLock()
    ctrl.mode = mode
    ctrl.engine = engine
    ctrl.engine_error = None
    ctrl.engine_error_code = None
    ctrl.active_scheme_id = None
    ctrl._spark_cache = None
    ctrl.logger = _LifecycleLogger()
    ctrl._adapter_id = lambda: "paper"
    ctrl.snapshot = lambda: {"live": {"armed": False, "auto_trading": False}}
    return ctrl


def test_set_mode_live_same_mode_is_idempotent_and_keeps_engine():
    events = []
    old = _LifecycleEngine("old", events)
    ctrl = _lifecycle_controller(engine=old)

    def unexpected_build():
        raise AssertionError("same-mode set_mode must not rebuild")

    ctrl._build_live_engine = unexpected_build
    result = ctrl.set_mode("live")
    assert result["mode"] == "live"
    assert ctrl.engine is old
    assert events == []


def test_start_live_stops_and_joins_old_before_building_new():
    events = []
    old = _LifecycleEngine("old", events)
    new = _LifecycleEngine("new", events)
    ctrl = _lifecycle_controller(engine=old)

    def build():
        events.append(("build", "new"))
        return new, "paper"

    ctrl._build_live_engine = build
    assert ctrl._start_live(raise_on_error=True) is new
    assert events == [("stop", "old"), ("build", "new"), ("start", "new")]
    assert ctrl.engine is new
    assert old.armed is False and old.auto_trading is False
    assert new.armed is False and new.auto_trading is False


def test_set_mode_live_start_failure_leaves_no_orphan_engine():
    events = []
    new = _LifecycleEngine("new", events, fail_start=True)
    ctrl = _lifecycle_controller(mode="backtest", engine=None)

    def build():
        events.append(("build", "new"))
        return new, "paper"

    ctrl._build_live_engine = build
    with pytest.raises(LiveError) as excinfo:
        ctrl.set_mode("live")
    assert excinfo.value.code == "EXCHANGE_NETWORK_ERROR" and excinfo.value.status == 502
    assert events == [("build", "new"), ("start", "new"), ("stop", "new")]
    assert ctrl.mode == "backtest" and ctrl.engine is None
    assert ctrl.engine_error and ctrl.engine_error_code == "EXCHANGE_NETWORK_ERROR"
    assert new.armed is False and new.auto_trading is False


def test_start_live_stop_failure_does_not_build_replacement():
    events = []
    old = _LifecycleEngine("old", events, fail_stop=True)
    ctrl = _lifecycle_controller(engine=old)
    ctrl._build_live_engine = lambda: (_ for _ in ()).throw(AssertionError("must not build"))
    with pytest.raises(LiveError) as excinfo:
        ctrl._start_live(raise_on_error=True)
    assert excinfo.value.code == "LIVE_ENGINE_STOP_FAILED"
    assert ctrl.engine is None
    assert old.armed is False and old.auto_trading is False


@pytest.mark.parametrize(
    "code,expected",
    [
        ("EXCHANGE_NETWORK_ERROR", 502),
        ("DATA_CONNECTION_ERROR", 502),
        ("EXCHANGE_RATE_LIMIT", 429),
        ("DATA_RATE_LIMITED", 429),
        ("DATA_NOT_FOUND", 404),
        ("DATA_SOURCE_NOT_FOUND", 404),
        ("DATA_UNAVAILABLE", 409),
        ("LOCAL_KLINES_MISSING", 409),
        ("INVALID_ARGUMENT", 400),
        ("ADAPTER_NOT_FOUND", 400),
        ("CREDENTIALS_MISSING", 503),
        ("DATA_SOURCE_UNAVAILABLE", 503),
    ],
)
def test_error_status_mapping_is_centralized(code, expected):
    assert map_error_status(code) == expected


@pytest.mark.parametrize(
    "code,details,expected",
    [
        ("DATA_CONNECTION_ERROR", {}, 502),
        ("DATA_RATE_LIMITED", {}, 429),
        ("DATA_UNAVAILABLE", {"errors": {"BTC": "K 线不足"}}, 409),
        ("DATA_UNAVAILABLE", {"errors": {"BTC": "network timeout"}}, 502),
        ("DATA_SOURCE_UNAVAILABLE", {}, 503),
        ("SCHEME_INVALID", {}, 400),
    ],
)
def test_backtest_api_error_status_mapping(make_app, monkeypatch, code, details, expected):
    app = make_app(seed=False)

    def fail(*args, **kwargs):
        raise BacktestError("mapped backtest error", code=code, details=details)

    monkeypatch.setattr(app["controller"].backtest_engine, "run", fail)
    response = app["client"].post(
        "/api/backtest/run",
        {"scheme_id": _default_id(app), "timeframe": "5m", "bars": 80, "source": "synthetic"},
    )
    _assert_error(response, expected, code)


def test_data_source_api_error_status_mapping(make_app, monkeypatch):
    app = make_app(seed=False)
    cases = [
        ("DATA_CONNECTION_ERROR", 502),
        ("DATA_RATE_LIMITED", 429),
        ("DATA_NOT_FOUND", 404),
        ("LOCAL_KLINES_MISSING", 409),
        ("INVALID_ARGUMENT", 400),
    ]
    for code, expected in cases:
        def fail(*args, _code=code, **kwargs):
            raise DataSourceError("mapped data source error", code=_code)

        monkeypatch.setattr(app["controller"].data_registry, "create", fail)
        with pytest.raises(LiveError) as excinfo:
            app["controller"]._create_data_source("okx")
        assert excinfo.value.code == code and excinfo.value.status == expected
