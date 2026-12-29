"""Backend v2 测试（离线）：
1) 全量标的目录（2,135）读取/筛选/Paper 动态激活/持久化/非 tradable 禁下单；OKX 混合品种 tickers/klines/orderbook/trades（fake transport）。
2) 交易所 API 设置：get/save（secrets.local.json 原子写、掩码、不泄露、失败回滚）、live 重启/回测仅保存、
   test_connection（Paper 本地；OKX 用本地 loopback mock 服务器验证认证头/签名请求，不触网、不保存）。
3) 智能体 AI：ai.local.json 设置/掩码/env 覆盖、test_ai_connection、analyze_backtest 的 prompt 与返回；
   使用本地 loopback mock ``/chat/completions``，覆盖 401/超时/未配置/无回测结果。
4) API 延迟字段：Paper 本地 / 回测离线 / 未连接 / OKX REST（fake engine）。
全部不访问真实网络。
"""
from __future__ import annotations

import copy
import json
import math
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tradingflow.adapters import OkxExchange
from tradingflow.adapters.base import ExchangeError
from tradingflow.api import create_server, shutdown_server, start_server_thread
from tradingflow.config import ConfigStore
from tradingflow.live.errors import LiveError
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services import ai_analysis, exchange_settings
from tradingflow.services.controller import AppController
from tradingflow.services.instrument_catalog import InstrumentCatalog

NOW_MS = 1_790_000_000_000


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------
def _deep_merge(base, patch):
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class _Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def get(self, path: str):
        try:
            with urllib.request.urlopen(self.base + path, timeout=20) as r:
                raw = r.read()
                return r.status, json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw.decode("utf-8"))
            except Exception:
                return exc.code, {"raw": raw.decode("utf-8", errors="replace")}


def _wait_health(base_url: str, timeout: float = 12.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base_url + "/api/health", timeout=1.0) as r:
                if r.status == 200:
                    return
        except Exception:
            pass
        time.sleep(0.05)
    raise AssertionError("服务未就绪")


@pytest.fixture()
def make_app(tmp_path):
    created = []

    def _make(*, live_patch=None, exchanges_patch=None, app_patch=None, seed=False):
        data_dir = tmp_path / ("data_%d" % (len(created) + 1))
        paths = resolve_paths(str(data_dir))
        bootstrap_runtime(paths)
        config = ConfigStore(paths.config_dir)
        if exchanges_patch:
            ex = config.exchanges()
            config.save("exchanges", _deep_merge(ex, exchanges_patch))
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
        logger = StructuredLogger(paths.logs_dir, "INFO")
        controller = AppController(paths, config=config, logger=logger, ui_mode=False)
        controller.start()
        server = create_server(controller, host="127.0.0.1", port=0)
        thread = start_server_thread(server)
        _wait_health(server.base_url)
        app = {
            "controller": controller, "server": server, "thread": thread,
            "base_url": server.base_url, "paths": paths, "config": config, "logger": logger,
            "client": _Client(server.base_url),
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


class _MockServer:
    """本地 loopback HTTP mock（用于 AI chat/completions 与 OKX 轻量认证）。"""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                return

            def _handle(self):
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except (TypeError, ValueError):
                    length = 0
                raw = self.rfile.read(length) if length > 0 else b""
                parsed = None
                try:
                    if raw:
                        parsed = json.loads(raw.decode("utf-8"))
                except Exception:
                    parsed = None
                call = {"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": parsed, "raw": raw}
                outer.calls.append(call)
                try:
                    result = outer.handler(call)
                    status, payload = result if isinstance(result, tuple) else (200, result)
                except Exception as exc:  # pragma: no cover
                    status, payload = 500, {"error": {"message": str(exc)}}
                if isinstance(payload, bytes):
                    body = payload
                elif isinstance(payload, str):
                    body = payload.encode("utf-8")
                else:
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(int(status))
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if body:
                        self.wfile.write(body)
                        self.wfile.flush()
                except Exception:
                    pass

            do_GET = _handle
            do_POST = _handle

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = int(self.httpd.server_address[1])
        self.base = "http://127.0.0.1:%d" % self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def stop(self):
        try:
            self.httpd.shutdown()
        except Exception:
            pass
        try:
            self.httpd.server_close()
        except Exception:
            pass
        try:
            self.thread.join(timeout=3)
        except Exception:
            pass


def _clear_okx_env(monkeypatch):
    for name in ("OKX_DEMO_API_KEY", "OKX_DEMO_API_SECRET", "OKX_DEMO_API_PASSPHRASE", "OKX_API_KEY", "OKX_API_SECRET", "OKX_API_PASSPHRASE"):
        monkeypatch.delenv(name, raising=False)


def _clear_ai_env(monkeypatch):
    for name in ("TRADINGFLOW_AI_API_KEY", "TRADINGFLOW_AI_BASE_URL", "TRADINGFLOW_AI_MODEL"):
        monkeypatch.delenv(name, raising=False)


def _read_all_logs(paths) -> str:
    parts = []
    for f in paths.logs_dir.glob("*.jsonl*"):
        try:
            parts.append(f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    return "\n".join(parts)


# ===========================================================================
# 1. 全量标的目录 + 动态激活
# ===========================================================================
def test_catalog_summary_list_filters_and_http(make_app):
    app = make_app(seed=False)
    ctrl = app["controller"]
    # ---- 摘要
    summary = ctrl.catalog_summary
    assert summary["total"] == 2135
    assert summary["counts"]["SPOT"] == 1260 and summary["counts"]["SWAP"] == 573 and summary["counts"]["FUTURES"] == 302
    assert summary["counts"]["TOTAL"] == 2135 and summary["counts"]["TRADABLE_SWAP_USDT"] == 558
    assert summary["tradable"] == 558
    assert summary["schema"] == "tradingflow.instruments.v1"
    assert summary["captured_at"] and summary["source"] and summary["trading_scope"]
    assert len(ctrl.catalog_rows) == 2135 and len(ctrl.catalog_map) == 2135
    assert ctrl.catalog_map["TSLA-USDT-SWAP"]["tradable"] is True
    assert ctrl.catalog_map["BTC-USDT"]["tradable"] is False
    # 目录不加入 active symbols / 引擎
    assert len(ctrl.symbols) == 6 and len(ctrl.symbol_map) == 6
    assert "TSLA-USDT-SWAP" not in ctrl.symbol_map and "BTC-USDT" not in ctrl.symbol_map
    assert ctrl.engine is not None and len(ctrl.engine.symbol_list) == 6
    # bootstrap.catalog 是精简 summary（不含 2135 行）
    b = ctrl.bootstrap()
    assert set(("total", "counts", "tradable", "captured_at", "source", "schema", "trading_scope")) <= set(b["catalog"].keys())
    assert "instruments" not in b["catalog"]
    assert len(json.dumps(b["catalog"])) < 2000
    assert len(b["symbols"]) == 6

    # ---- list_instruments 返回形状
    li = ctrl.list_instruments()
    assert li["count"] == 2135 and li["total"] == 2135 and len(li["instruments"]) == 2135
    assert li["tradable"] == 558 and li["counts"]["SWAP"] == 573 and li["captured_at"] and li["source"]
    for key in ("symbol", "display", "base", "quote", "name", "inst_type", "type_label", "tradable", "contract_size", "price_precision", "tick_size", "lot_step", "min_lots", "max_lots", "reference_price", "volatility", "base_volume"):
        assert key in li["instruments"][0], key
    # ---- 筛选
    only_tr = ctrl.list_instruments({"tradable": True})
    assert only_tr["count"] == 558 and only_tr["matched"] == 558
    assert all(r["tradable"] is True and r["inst_type"] == "SWAP" for r in only_tr["instruments"])
    spot = ctrl.list_instruments({"inst_type": "SPOT"})
    assert spot["count"] == 1260 and all(r["inst_type"] == "SPOT" for r in spot["instruments"])
    fut = ctrl.list_instruments(inst_type="FUTURES")
    assert fut["count"] == 302 and all(r["inst_type"] == "FUTURES" for r in fut["instruments"])
    assert ctrl.list_instruments({"inst_type": "FUTURES", "tradable": True})["count"] == 0
    tsla = ctrl.list_instruments(search="tsla-usdt-swap")
    assert any(r["symbol"] == "TSLA-USDT-SWAP" for r in tsla["instruments"])
    assert tsla["count"] == tsla["matched"]
    page = ctrl.list_instruments({"limit": 7, "offset": 5})
    assert page["count"] == 7 and page["offset"] == 5 and page["total"] == 2135
    assert [r["symbol"] for r in page["instruments"]] == [r["symbol"] for r in li["instruments"][5:12]]
    assert ctrl.list_instruments({"limit": 10, "tradable": "false", "inst_type": "SPOT"})["count"] == 10

    # ---- HTTP /api/instruments
    st, data = app["client"].get("/api/instruments?tradable=true&limit=3")
    assert st == 200 and data["ok"] is True and data["count"] == 3 and data["total"] == 2135 and data["tradable"] == 558
    assert all(r["tradable"] is True for r in data["instruments"])
    st, data = app["client"].get("/api/instruments?search=TSLA&inst_type=SWAP")
    assert st == 200 and any(r["symbol"] == "TSLA-USDT-SWAP" for r in data["instruments"])


def test_catalog_missing_is_safe(tmp_path, monkeypatch):
    class FakePaths:
        config_dir = tmp_path / "config"
        resource_root = tmp_path / "resource"
        app_dir = tmp_path / "app"
        data_dir = tmp_path / "data"

    monkeypatch.setattr(InstrumentCatalog, "_candidate_paths", lambda self: [tmp_path / "nope" / "instruments.json"])
    cat = InstrumentCatalog(FakePaths(), logger=None)
    s = cat.summary()
    assert s["total"] == 0 and s["tradable"] == 0 and s["available"] is False and s["error"]
    assert cat.list()["count"] == 0 and cat.get("BTC-USDT-SWAP") is None


def test_activate_symbols_paper_persistence_and_non_tradable(make_app):
    app = make_app(seed=False)
    ctrl = app["controller"]
    c = app["client"]
    assert len(ctrl.symbol_list) == 6
    # ---- 激活可交易 SWAP
    r = ctrl.activate_symbol("TSLA-USDT-SWAP")
    assert r["activated"] is True and r["active_count"] == 7 and r["symbol"] == "TSLA-USDT-SWAP"
    assert r["meta"]["tradable"] is True and r["meta"]["inst_type"] == "SWAP"
    assert r["meta"]["reference_price"] == 420.0 and r["meta"]["contract_size"] == 1.0
    assert "TSLA-USDT-SWAP" in ctrl.symbol_map and "TSLA-USDT-SWAP" in ctrl.engine.symbol_map
    assert "TSLA-USDT-SWAP" in ctrl.engine.tickers, "激活后应尽快刷新 ticker"
    assert ctrl.engine.tickers["TSLA-USDT-SWAP"]["price"] == 420.0
    # 再次激活 → activated=False，不重复
    again = ctrl.activate_symbol("TSLA-USDT-SWAP")
    assert again["activated"] is False and again["active_count"] == 7
    # ---- 激活仅行情 SPOT
    r2 = ctrl.activate_symbol("BTC-USDT")
    assert r2["activated"] is True and r2["active_count"] == 8 and r2["meta"]["tradable"] is False
    assert r2["meta"]["inst_type"] == "SPOT"
    assert "BTC-USDT" in ctrl.engine.tickers
    # ---- bootstrap / runtime_state 持久化
    b = ctrl.bootstrap()
    assert [s["symbol"] for s in b["symbols"]][-2:] == ["TSLA-USDT-SWAP", "BTC-USDT"]
    assert len(b["symbols"]) == 8
    assert b["active_scheme"]["symbols"] == [s for s in b["active_scheme"]["symbols"] if s in ctrl.symbol_map][: len(b["active_scheme"]["symbols"])]
    assert "TSLA-USDT-SWAP" not in b["active_scheme"]["symbols"]
    state = json.loads((app["paths"].data_dir / "runtime_state.json").read_text(encoding="utf-8"))
    assert state["activated_symbols"] == ["TSLA-USDT-SWAP", "BTC-USDT"]
    assert state["active_scheme_id"] == ctrl.active_scheme_id
    # ---- 新标的行情链路（Paper 合成任意目录标的）：K线/盘口/逐笔/缩略图/ticker
    for sym in ("TSLA-USDT-SWAP", "BTC-USDT"):
        kl = ctrl.get_klines(sym, "15m", 40)
        assert kl["symbol"] == sym and len(kl["klines"]) == 40 and kl["mode"] == "live"
        assert all(b["close"] > 0 for b in kl["klines"])
        ob = ctrl.get_orderbook(sym, 5)
        assert len(ob["asks"]) == 5 and len(ob["bids"]) == 5 and ob["last_price"] > 0
        tr = ctrl.get_trades(sym, 10)
        assert len(tr["trades"]) == 10 and all(t["symbol"] == sym and t["price"] > 0 for t in tr["trades"])
        snap = ctrl.snapshot()
        assert sym in snap["tickers"] and snap["tickers"][sym]["price"] > 0
    sp = ctrl.get_sparklines()
    assert "TSLA-USDT-SWAP" in sp["sparklines"] and "BTC-USDT" in sp["sparklines"]
    # 原有 6 标的仍在
    assert len(ctrl.get_klines("BTC-USDT-SWAP", "15m", 20)["klines"]) == 20

    # ---- 非 tradable 禁下单（controller / engine / adapter 三层）
    assert ctrl.live_master({"enabled": True, "confirmation": "ARM LIVE TRADING"})["live"]["armed"] is True
    with pytest.raises(LiveError) as ei:
        ctrl.manual_order({"symbol": "BTC-USDT", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert ei.value.code == "INSTRUMENT_NOT_TRADABLE" and ei.value.status == 400
    assert "仅提供行情" in ei.value.message
    assert ctrl.engine is not None
    with pytest.raises(LiveError) as ei2:
        ctrl.engine.manual_order({"symbol": "BTC-USDT", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert ei2.value.code == "INSTRUMENT_NOT_TRADABLE"
    with pytest.raises(ExchangeError) as ei3:
        ctrl.engine.adapter.place_order({"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "qty": 0.001, "reduce_only": False})
    assert ei3.value.code == "INSTRUMENT_NOT_TRADABLE"
    assert ctrl.snapshot()["positions"] == []
    # 可交易 TSLA 正常开/平
    r = ctrl.manual_order({"symbol": "TSLA-USDT-SWAP", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r["order"]["status"] == "filled" and r["order"]["side"] == "buy"
    assert r["snapshot"]["positions"][0]["symbol"] == "TSLA-USDT-SWAP"
    assert r["snapshot"]["positions"][0]["qty"] == pytest.approx(1.0)
    r = ctrl.manual_order({"symbol": "TSLA-USDT-SWAP", "action": "close_long", "order_type": "market", "lots": 1, "confirm": True})
    assert r["snapshot"]["positions"] == []

    # ---- “重启”恢复已激活标的
    fresh = AppController(app["paths"], config=ConfigStore(app["paths"].config_dir), logger=StructuredLogger(app["paths"].logs_dir, "INFO"), ui_mode=False)
    try:
        assert len(fresh.symbols) == 8
        assert [s["symbol"] for s in fresh.symbols][-2:] == ["TSLA-USDT-SWAP", "BTC-USDT"]
        assert fresh._activated_symbols == ["TSLA-USDT-SWAP", "BTC-USDT"]
        assert fresh.catalog_summary["total"] == 2135
        assert not fresh.catalog_summary.get("error")
    finally:
        fresh.shutdown()


def test_activate_in_backtest_mode_and_backtest_new_symbol(make_app):
    app = make_app(seed=False)
    ctrl = app["controller"]
    r = ctrl.set_mode("backtest")
    assert r["mode"] == "backtest" and ctrl.engine is None
    r1 = ctrl.activate_symbol("TSLA-USDT-SWAP")
    r2 = ctrl.activate_symbol("BTC-USDT")
    assert r1["activated"] is True and r2["activated"] is True and r2["active_count"] == 8
    # 回测模式（数据源）对激活标的也能出 K 线/盘口/逐笔（合成）
    for sym in ("TSLA-USDT-SWAP", "BTC-USDT"):
        kl = ctrl.get_klines(sym, "15m", 30)
        assert kl["mode"] == "backtest" and len(kl["klines"]) == 30 and kl["source"]["id"] == "synthetic"
        ob = ctrl.get_orderbook(sym, 4)
        assert ob["mode"] == "backtest" and ob["simulated"] is True and len(ob["asks"]) == 4
        tr = ctrl.get_trades(sym, 6)
        assert tr["mode"] == "backtest" and len(tr["trades"]) == 6
    # 新激活标的使用合成数据源可真实回测（BacktestEngine known_symbols / 数据源 meta 已同步）
    scheme = {
        "schema_version": 1, "id": "tsla_always_long", "name": "TSLA 测试", "description": "", "enabled": True,
        "timeframe": "15m", "symbols": ["TSLA-USDT-SWAP"], "tags": [],
        "factors": [{"id": "ema3", "name": "EMA(3)", "kind": "builtin", "indicator": "ema", "params": {"period": 3, "source": "close"}, "enabled": True}],
        "signals": {
            "long_entry": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
            "long_exit": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_entry": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_exit": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
        },
    }
    val = ctrl.validate_scheme(scheme)
    assert val["valid"] is True, val
    ctrl.save_scheme(scheme)
    result = ctrl.run_backtest({"scheme_id": "tsla_always_long", "timeframe": "15m", "bars": 70})
    assert result["symbols"] == ["TSLA-USDT-SWAP"] and result["source"] == "synthetic"
    assert len(result["trades"]) >= 1
    assert all(t["symbol"] == "TSLA-USDT-SWAP" for t in result["trades"])
    # 新标的持久化仍生效
    state = json.loads((app["paths"].data_dir / "runtime_state.json").read_text(encoding="utf-8"))
    assert state["activated_symbols"] == ["TSLA-USDT-SWAP", "BTC-USDT"]


def test_favorites_accept_catalog_symbols(make_app):
    app = make_app(seed=False)
    ctrl = app["controller"]
    fav = {
        "groups": [{"id": "tech", "name": "科技"}, {"id": "spot", "name": "现货"}],
        "items": {"TSLA-USDT-SWAP": "tech", "BTC-USDT": "spot", "BTC-USDT-SWAP": "tech"},
    }
    saved = ctrl.update_favorites(fav)["favorites"]
    assert saved == fav
    # 非 active 的目录标的可以收藏，但不会自动激活
    assert "BTC-USDT" not in ctrl.symbol_map and "TSLA-USDT-SWAP" not in ctrl.symbol_map
    assert ctrl.bootstrap()["favorites"] == fav
    # 未知标的仍拒绝；非法分组仍拒绝
    with pytest.raises(LiveError) as ei:
        ctrl.update_favorites({"groups": [{"id": "g", "name": "G"}], "items": {"NOT-A-REAL-SYMBOL": "g"}})
    assert ei.value.code == "CONFIG_INVALID"
    with pytest.raises(LiveError):
        ctrl.update_favorites({"groups": [{"id": "g", "name": "G"}], "items": {"BTC-USDT": "missing-group"}})
    with pytest.raises(LiveError):
        ctrl.update_favorites({"groups": [{"id": "g", "name": "G"}, {"id": "g", "name": "H"}], "items": {}})
    # HTTP PUT 同样接受目录标的
    from urllib.request import Request, urlopen

    req = Request(app["base_url"] + "/api/favorites", data=json.dumps(fav).encode("utf-8"), method="PUT", headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    assert data["ok"] is True and data["favorites"] == fav


# ===========================================================================
# 2. OKX 混合品种公共数据（fake transport）
# ===========================================================================
class _OkxFakeTransport:
    def __init__(self):
        self.calls = []
        self.routes = {}
        self.fail_paths = set()

    def add(self, method, path, handler):
        self.routes[(method.upper(), path)] = handler

    def request(self, method, url, headers=None, body=None, timeout=None):
        import urllib.parse

        parts = urllib.parse.urlsplit(url)
        params = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
        call = {"method": method.upper(), "path": parts.path, "params": params, "url": url, "headers": dict(headers or {}), "body": body}
        self.calls.append(call)
        if parts.path in self.fail_paths:
            raise OSError("simulated transport failure")
        handler = self.routes.get((call["method"], parts.path))
        if handler is None:
            raise AssertionError("unexpected request %s %s" % (call["method"], url))
        result = handler(call)
        if isinstance(result, tuple):
            return result
        return (200, json.dumps(result))

    def calls_to(self, method, path):
        return [c for c in self.calls if c["method"] == method.upper() and c["path"] == path]


def _okx_ticker_row(inst_id, last, *, vol_ccy="100.0", vol="50.0", open24="0"):
    return {
        "instId": inst_id, "last": last, "lastPx": last, "bidPx": last, "askPx": last,
        "open24h": open24 or last, "high24h": last, "low24h": last,
        "volCcy24h": vol_ccy, "vol24h": vol, "ts": str(NOW_MS),
    }


def _sample_symbols():
    return [
        {"symbol": "BTC-USDT-SWAP", "inst_type": "SWAP", "contract_size": 0.01, "tradable": True, "reference_price": 68250.0, "price_precision": 1, "min_lots": 0.01, "lot_step": 0.01},
        {"symbol": "BTC-USDT", "inst_type": "SPOT", "contract_size": 1.0, "tradable": False, "reference_price": 68250.0, "price_precision": 1, "min_lots": 1e-05, "lot_step": 1e-08},
        {"symbol": "AAPL-USD_UM_XPERP-310711", "inst_type": "FUTURES", "contract_size": 1.0, "tradable": False, "reference_price": 420.0, "price_precision": 2, "min_lots": 0.01, "lot_step": 0.01},
    ]


def _make_okx(transport, symbols, tmp_path):
    cfg = {
        "environment": "demo",
        "endpoints": {"demo": {"rest": "https://openapi.okx.com"}},
        "credential_env": {"demo": {"api_key": "OKX_DEMO_API_KEY", "api_secret": "OKX_DEMO_API_SECRET", "passphrase": "OKX_DEMO_API_PASSPHRASE"}},
        "timeout_sec": 2, "instruments_ttl_sec": 60, "use_websocket": False,
    }
    return OkxExchange(cfg, symbols=symbols, logger=None, config_dir=str(tmp_path), transport=transport, clock=lambda: NOW_MS / 1000.0)


def test_okx_mixed_family_tickers_klines_orderbook_trades(tmp_path):
    SWAP, SPOT, FUT = "BTC-USDT-SWAP", "BTC-USDT", "AAPL-USD_UM_XPERP-310711"
    tr = _OkxFakeTransport()
    tr.add("GET", "/api/v5/market/tickers", lambda call: {"code": "0", "msg": "", "data": {
        "SWAP": [_okx_ticker_row(SWAP, "68250.5", vol_ccy="12345.6", vol="1234560", open24="68000")],
        "SPOT": [_okx_ticker_row(SPOT, "68250.0", vol_ccy="99999999", vol="1111", open24="68000")],
        "FUTURES": [_okx_ticker_row(FUT, "420.5", vol_ccy="2222", vol="999", open24="400")],
    }.get(call["params"].get("instType"), [])})
    tr.add("GET", "/api/v5/market/ticker", lambda call: {"code": "0", "msg": "", "data": [
        _okx_ticker_row(call["params"]["instId"], "420.5", vol_ccy="2222", vol="999", open24="400")
    ]})
    tr.add("GET", "/api/v5/market/candles", lambda call: {"code": "0", "msg": "", "data": [
        [str(NOW_MS), "100", "101", "99", "100.5", "123.4", "9999999", "0", "1"]
    ]})
    tr.add("GET", "/api/v5/market/books", lambda call: {"code": "0", "msg": "", "data": [
        {"asks": [["100.2", "3.5"], ["100.3", "4.5"]], "bids": [["100.1", "2.5"], ["100.0", "1.5"]], "ts": str(NOW_MS)}
    ]})
    tr.add("GET", "/api/v5/market/trades", lambda call: {"code": "0", "msg": "", "data": [
        {"instId": call["params"]["instId"], "tradeId": "1", "px": "100.2", "sz": "3.5", "side": "buy", "ts": str(NOW_MS)},
        {"instId": call["params"]["instId"], "tradeId": "2", "px": "100.1", "sz": "1.0", "side": "sell", "ts": str(NOW_MS + 1)},
    ]})
    ex = _make_okx(tr, _sample_symbols(), tmp_path)
    # _ctval / _inst_type
    assert ex._inst_type(SWAP) == "SWAP" and ex._inst_type(SPOT) == "SPOT" and ex._inst_type(FUT) == "FUTURES"
    assert ex._ctval(SWAP) == pytest.approx(0.01) and ex._ctval(SPOT) == 1.0 and ex._ctval(FUT) == 1.0

    # ---- 混合 tickers：按 instType 分组一次/类
    tickers = ex.get_tickers()
    assert set(tickers) == {SWAP, SPOT, FUT}
    assert tickers[SWAP]["price"] == pytest.approx(68250.5)
    assert tickers[SPOT]["price"] == pytest.approx(68250.0)
    assert tickers[FUT]["price"] == pytest.approx(420.5)
    # SPOT 的 24h 量取 base 币（vol24h），不取计价币 volCcy24h；SWAP/FUTURES 取 volCcy24h
    assert tickers[SPOT]["volume_24h"] == pytest.approx(1111.0)
    assert tickers[SWAP]["volume_24h"] == pytest.approx(12345.6)
    assert tickers[FUT]["volume_24h"] == pytest.approx(2222.0)
    assert tickers[SPOT]["change_pct_24h"] == pytest.approx((68250.0 / 68000.0 - 1) * 100, abs=1e-3)
    assert tickers[SWAP]["simulated"] is False
    calls = tr.calls_to("GET", "/api/v5/market/tickers")
    assert [c["params"]["instType"] for c in calls] == ["SWAP", "SPOT", "FUTURES"]
    # ---- 子集只请求对应 instType
    tr.calls.clear()
    only_spot = ex.get_tickers([SPOT])
    assert list(only_spot) == [SPOT]
    assert [c["params"]["instType"] for c in tr.calls_to("GET", "/api/v5/market/tickers")] == ["SPOT"]
    tr.calls.clear()
    only_swap = ex.get_tickers([SWAP])
    assert list(only_swap) == [SWAP]
    assert [c["params"]["instType"] for c in tr.calls_to("GET", "/api/v5/market/tickers")] == ["SWAP"]
    # 未知品种（注册表里没有）按 SPOT 分组请求；返回缺失 → OKX_ERROR
    with pytest.raises(ExchangeError) as ei:
        ex.get_tickers(["NOPE-USDT"])
    assert ei.value.code == "OKX_ERROR"

    # ---- SPOT K 线 volume 取 row[5]（base），不取 volCcy；非 SPOT 仍取 row[6]
    ex._klines_cache = {}
    bars_spot = ex.get_klines(SPOT, "15m", 5)
    assert len(bars_spot) == 1 and bars_spot[0]["volume"] == pytest.approx(123.4)
    bars_fut = ex.get_klines(FUT, "15m", 5)
    assert bars_fut[0]["volume"] == pytest.approx(9999999.0)
    # ---- 盘口/逐笔 SPOT 不乘合约面值（ctVal=1.0）
    ob = ex.get_orderbook(SPOT, 2)
    assert [a["size"] for a in ob["asks"]] == [pytest.approx(3.5), pytest.approx(4.5)]
    assert [b["size"] for b in ob["bids"]] == [pytest.approx(2.5), pytest.approx(1.5)]
    assert ob["asks"][0]["price"] == pytest.approx(100.2) and ob["bids"][0]["price"] == pytest.approx(100.1)
    trades = ex.get_recent_trades(SPOT, 10)
    assert [t["size"] for t in trades] == [pytest.approx(3.5), pytest.approx(1.0)]
    assert trades[0]["side"] == "buy" and trades[1]["side"] == "sell"
    # ---- 单标的 ticker 对 SPOT/FUTURES 可用
    t = ex.get_ticker(FUT)
    assert t["symbol"] == FUT and t["price"] == pytest.approx(420.5)

    # ---- 延迟记录：成功
    assert ex.last_latency_ms is not None and ex.last_latency_ms >= 0 and ex.last_latency_ms == round(ex.last_latency_ms, 1)
    assert ex.last_latency_at_ms > 0 and ex.last_latency_ok is True
    # ---- 延迟记录：传输失败 → ok False、ms 仍记录、抛 ExchangeConnectionError
    tr.fail_paths.add("/api/v5/market/ticker")
    with pytest.raises(ExchangeError) as ei2:
        ex.get_ticker(SPOT)
    assert ei2.value.code == "EXCHANGE_NETWORK_ERROR"
    assert ex.last_latency_ok is False and ex.last_latency_ms is not None and ex.last_latency_at_ms > 0

    # ---- register_symbols：只含 SWAP 起步 → 注册 SPOT/FUTURES 后混合 ticker 正常
    tr2 = _OkxFakeTransport()
    tr2.add("GET", "/api/v5/market/tickers", lambda call: {"code": "0", "msg": "", "data": {
        "SWAP": [_okx_ticker_row(SWAP, "68250.5")],
        "SPOT": [_okx_ticker_row(SPOT, "68250.0")],
        "FUTURES": [_okx_ticker_row(FUT, "420.5")],
    }.get(call["params"].get("instType"), [])})
    ex2 = _make_okx(tr2, [s for s in _sample_symbols() if s["symbol"] == SWAP], tmp_path)
    reg = ex2.register_symbols([s for s in _sample_symbols() if s["symbol"] != SWAP])
    assert sorted(reg["added"]) == sorted([SPOT, FUT]) and reg["count"] == 3
    tk2 = ex2.get_tickers()
    assert set(tk2) == {SWAP, SPOT, FUT}
    assert [c["params"]["instType"] for c in tr2.calls_to("GET", "/api/v5/market/tickers")] == ["SWAP", "SPOT", "FUTURES"]
    # 非 tradable 品种在适配器层禁下单
    with pytest.raises(ExchangeError) as ei3:
        ex2.place_order({"symbol": SPOT, "side": "buy", "order_type": "market", "qty": 0.01, "reduce_only": False})
    assert ei3.value.code == "INSTRUMENT_NOT_TRADABLE"


# ===========================================================================
# 3. 交易所 API 设置
# ===========================================================================
def _fake_secrets():
    return {
        "api_key": "FAKEKEY-1234567890abcdef",
        "api_secret": "FAKESECRET-1234567890abcdef",
        "passphrase": "FAKEPASS-1234567890abcdef",
    }


def test_exchange_settings_paper_masking_restart_and_save_rollback(make_app, monkeypatch):
    _clear_okx_env(monkeypatch)
    app = make_app(seed=False)
    ctrl = app["controller"]
    paths = app["paths"]
    # ---- 初始（Paper）
    s0 = ctrl.get_exchange_settings()
    assert s0["adapter"] == "paper" and s0["environment"] == "simulated" and s0["okx_environment"] == "demo"
    assert s0["configured"] is True and s0["has_api_key"] is False and s0["api_key_masked"] == ""
    assert s0["has_api_secret"] is False and s0["has_passphrase"] is False
    assert s0["base_url"].startswith("https://") and s0["adapter_name"] and s0["note"]
    assert "api_key" not in s0 or isinstance(s0.get("api_key"), str) is False  # 不暴露明文键
    assert "FAKEKEY" not in json.dumps(s0)

    # ---- 保存 Paper + 占位凭证：live 模式 → 重启 Paper，applied=True；掩码/不回显/落盘
    fake = _fake_secrets()
    res = ctrl.save_exchange_settings({"adapter": "paper", "environment": "simulated", **fake})
    assert res["ok"] is True and res["applied"] is True and res["engine_error"] is None
    assert res["saved"]["adapter"] == "paper" and res["saved"]["environment"] == "simulated"
    assert res["saved"]["secrets_changed"] is True and res["saved"]["adapter_changed"] is False
    s1 = res["settings"]
    assert s1["environment"] == "simulated" and s1["okx_environment"] == "demo"
    assert s1["has_api_key"] is True and s1["has_api_secret"] is True and s1["has_passphrase"] is True and s1["configured"] is True
    assert s1["api_key_masked"] == "FAKE…cdef"
    assert fake["api_key"] not in json.dumps(res, ensure_ascii=False)
    assert fake["api_secret"] not in json.dumps(res, ensure_ascii=False)
    assert fake["passphrase"] not in json.dumps(res, ensure_ascii=False)
    assert res["snapshot"]["live"] == {"armed": False, "auto_trading": False}, "保存设置重启后实盘闸门必须关闭"
    assert res["snapshot"]["adapter"]["adapter_id"] == "paper"
    # 文件：secrets.local.json 的 okx_demo 段；live.json adapter；exchanges.okx.environment 保持 demo
    secret_data = json.loads((paths.config_dir / "secrets.local.json").read_text(encoding="utf-8"))
    assert secret_data["okx_demo"]["api_key"] == fake["api_key"]
    assert secret_data["okx_demo"]["api_secret"] == fake["api_secret"]
    assert secret_data["okx_demo"]["passphrase"] == fake["passphrase"]
    assert json.loads((paths.config_dir / "live.json").read_text(encoding="utf-8"))["adapter"] == "paper"
    assert json.loads((paths.config_dir / "exchanges.json").read_text(encoding="utf-8"))["adapters"]["okx"]["environment"] == "demo"
    # 日志不泄露
    assert fake["api_key"] not in _read_all_logs(paths)

    # ---- 空 key 保留现有；只更新 model 等 → secrets_changed False
    res2 = ctrl.save_exchange_settings({"adapter": "paper", "environment": "demo", "api_key": "", "api_secret": None, "passphrase": ""})
    assert res2["ok"] is True and res2["applied"] is True
    assert res2["settings"]["api_key_masked"] == "FAKE…cdef" and res2["settings"]["environment"] == "simulated"
    assert res2["saved"]["secrets_changed"] is False
    assert res2["settings"]["okx_environment"] == "demo"
    assert json.loads((paths.config_dir / "secrets.local.json").read_text(encoding="utf-8"))["okx_demo"]["api_key"] == fake["api_key"]

    # ---- Paper 环境归一化：demo/空/simulated 均可；live 拒绝
    for env_value in ("demo", "", "simulated", None):
        payload = {"adapter": "paper", "api_key": "", "api_secret": "", "passphrase": ""}
        if env_value is not None:
            payload["environment"] = env_value
        r = ctrl.save_exchange_settings(payload)
        assert r["settings"]["environment"] == "simulated" and r["settings"]["okx_environment"] == "demo"
    with pytest.raises(LiveError) as ei:
        ctrl.save_exchange_settings({"adapter": "paper", "environment": "live"})
    assert ei.value.code == "INVALID_ARGUMENT" and ei.value.status == 400

    # ---- 非法参数
    for bad in (
        {"adapter": "binance"},
        {"adapter": "paper", "environment": "testnet"},
        {"adapter": "paper", "api_key": 123},
    ):
        with pytest.raises(LiveError) as ei:
            ctrl.save_exchange_settings(bad)
        assert ei.value.code == "INVALID_ARGUMENT" and ei.value.status == 400
    with pytest.raises(LiveError):
        ctrl.save_exchange_settings("not-a-dict")

    # ---- 清除凭证（Paper：归一化 simulated，清除当前 OKX demo 段）
    res3 = ctrl.save_exchange_settings({"adapter": "paper", "environment": "simulated", "clear_credentials": True})
    assert res3["ok"] is True and res3["saved"]["cleared"] is True
    assert res3["settings"]["has_api_key"] is False and res3["settings"]["api_key_masked"] == ""
    secret_after = json.loads((paths.config_dir / "secrets.local.json").read_text(encoding="utf-8"))
    assert "okx_demo" not in secret_after

    # ---- 回测模式只保存不重启（applied=False），可切到 OKX demo 并保存（不触网）
    assert ctrl.set_mode("backtest")["mode"] == "backtest"
    res4 = ctrl.save_exchange_settings({"adapter": "okx", "environment": "demo", **fake})
    assert res4["ok"] is True and res4["applied"] is False and res4["engine_error"] is None
    assert res4["saved"]["adapter_changed"] is True and res4["saved"]["environment_changed"] is False
    s4 = res4["settings"]
    assert s4["adapter"] == "okx" and s4["environment"] == "demo" and s4["configured"] is True
    assert s4["api_key_masked"] == "FAKE…cdef"
    assert fake["api_key"] not in json.dumps(res4, ensure_ascii=False)
    assert ctrl.engine is None and res4["snapshot"]["mode"] == "backtest"
    # 回测模式可切到 OKX live 环境（保存，不启动、不联网）
    res5 = ctrl.save_exchange_settings({"adapter": "okx", "environment": "live", "api_key": "", "api_secret": "", "passphrase": ""})
    assert res5["ok"] is True and res5["applied"] is False
    assert res5["settings"]["environment"] == "live" and res5["settings"]["okx_environment"] == "live"
    # 切到 live 但未填 live 凭证：不得复用 demo 段 → has=False/configured=False；demo 段原样保留
    assert res5["settings"]["has_api_key"] is False and res5["settings"]["configured"] is False
    assert res5["settings"]["api_key_masked"] == ""
    secret_live = json.loads((paths.config_dir / "secrets.local.json").read_text(encoding="utf-8"))
    assert set(secret_live) == {"okx_demo"}, "切换环境不应把 demo 凭证复制/迁移到 live 段"
    assert secret_live["okx_demo"]["api_key"] == fake["api_key"]
    assert "okx_live" not in secret_live
    assert json.loads((paths.config_dir / "exchanges.json").read_text(encoding="utf-8"))["adapters"]["okx"]["environment"] == "live"
    assert fake["api_key"] not in _read_all_logs(paths)

    # ---- 保存失败不得假装成功：配置写失败 → 回滚 secrets + 抛错
    app2 = make_app(seed=False)
    ctrl2 = app2["controller"]
    _clear_okx_env(monkeypatch)
    assert ctrl2.save_exchange_settings({"adapter": "paper", "environment": "simulated", "api_key": "OLDKEY-1234567890abcdef", "api_secret": "OLDSECRET-1234567890abcdef", "passphrase": "OLDPASS-1234567890abcdef"})["ok"] is True
    baseline = (app2["paths"].config_dir / "secrets.local.json").read_text(encoding="utf-8")
    orig_save = ctrl2.config.save

    def boom(name, data):
        if name == "live":
            raise OSError("disk full (simulated)")
        return orig_save(name, data)

    monkeypatch.setattr(ctrl2.config, "save", boom)
    with pytest.raises(LiveError) as ei2:
        # 切到 OKX 会改写 live.json → 模拟写失败；不得重启引擎/不得留下新凭证
        ctrl2.save_exchange_settings({"adapter": "okx", "environment": "demo", "api_key": "NEWKEY-1234567890abcdef", "api_secret": "NEWSECRET-1234567890abcdef", "passphrase": "NEWPASS-1234567890abcdef"})
    assert ei2.value.code == "EXCHANGE_SETTINGS_SAVE_FAILED" and ei2.value.status == 500
    assert (app2["paths"].config_dir / "secrets.local.json").read_text(encoding="utf-8") == baseline, "配置保存失败时应回滚 secrets"
    assert "NEWKEY-1234567890abcdef" not in _read_all_logs(app2["paths"])
    assert ctrl2.engine is not None, "保存失败不应停止正在运行的引擎"


def test_exchange_settings_test_connection_paper_and_missing_okx_creds(make_app, monkeypatch):
    _clear_okx_env(monkeypatch)
    app = make_app(seed=False)
    ctrl = app["controller"]
    r = ctrl.test_exchange_connection({"adapter": "paper"})
    assert r["ok"] is True and r["adapter"] == "paper" and r["environment"] == "simulated"
    assert r["latency_ms"] == 0.0 and "Paper" in r["message"]
    # OKX 缺少凭证：返回 ok=False + 中文提示（不抛异常），不写 secrets 文件
    r2 = ctrl.test_exchange_connection({"adapter": "okx", "environment": "demo"})
    assert r2["ok"] is False and r2["adapter"] == "okx" and r2["environment"] == "demo"
    assert r2["code"] == "CREDENTIALS_MISSING"
    assert "OKX_DEMO_API_KEY" in r2["message"] or "凭证" in r2["message"]
    assert not (app["paths"].config_dir / "secrets.local.json").exists(), "连接测试不得写 secrets 文件"
    assert ctrl.get_exchange_settings()["has_api_key"] is False
    # 非法 adapter / 环境
    assert ctrl.test_exchange_connection({"adapter": "nope"})["ok"] is False
    r3 = ctrl.test_exchange_connection({"adapter": "okx", "environment": "live", "api_key": "only-key"})
    assert r3["ok"] is False and r3["code"] == "CREDENTIALS_MISSING"
    assert "only-key" not in json.dumps(r3)


def test_exchange_test_connection_okx_loopback_mock(make_app, monkeypatch):
    _clear_okx_env(monkeypatch)
    app = make_app(seed=False)
    ctrl = app["controller"]
    state = {"mode": "ok"}

    def handler(call):
        if not call["path"].startswith("/api/v5/account/balance"):
            return 404, {"code": "404", "msg": "not found"}
        if state["mode"] == "auth_fail":
            return 200, {"code": "50102", "msg": "Invalid key", "data": []}
        if state["mode"] == "server_error":
            return 500, {"code": "50000", "msg": "server error", "data": []}
        return 200, {"code": "0", "msg": "", "data": [{"totalEq": "1000", "details": [{"ccy": "USDT", "eq": "1000", "cashBal": "990", "availBal": "900", "imr": "90", "upl": "10"}]}]}

    server = _MockServer(handler)
    try:
        ex = app["config"].exchanges()
        ex["adapters"]["okx"]["endpoints"]["demo"]["rest"] = server.base
        ex["adapters"]["okx"]["verify_on_connect"] = False
        app["config"].save("exchanges", ex)
        # 未保存凭证通过 payload 传入：临时适配器内存 overlay → 本地 mock 服务器；不写 secrets
        fake = {"api_key": "LOOPKEY-1234567890abcdef", "api_secret": "LOOPSECRET-1234567890abcdef", "passphrase": "LOOPPASS-1234567890abcdef"}
        r = ctrl.test_exchange_connection({"adapter": "okx", "environment": "demo", **fake})
        assert r["ok"] is True and r["adapter"] == "okx" and r["environment"] == "demo"
        assert isinstance(r["latency_ms"], float) and r["latency_ms"] >= 0
        assert "连接成功" in r["message"]
        assert len(server.calls) == 1
        hdrs = server.calls[0]["headers"]
        assert hdrs.get("ok-access-key") == fake["api_key"]
        assert hdrs.get("ok-access-sign") and hdrs.get("ok-access-timestamp") and hdrs.get("ok-access-passphrase") == fake["passphrase"]
        assert hdrs.get("x-simulated-trading") == "1"
        assert "OK-ACCESS-KEY" not in json.dumps(r)  # 只返回结果，不回显请求头
        assert fake["api_key"] not in json.dumps(r) and fake["api_secret"] not in json.dumps(r)
        assert not (app["paths"].config_dir / "secrets.local.json").exists(), "test_connection 不得写 secrets 文件"
        assert ctrl.get_exchange_settings()["has_api_key"] is False
        assert fake["api_key"] not in _read_all_logs(app["paths"])

        # 认证失败（OKX code 50102）→ ok False，错误消息不含密钥/原始头
        state["mode"] = "auth_fail"
        r2 = ctrl.test_exchange_connection({"adapter": "okx", "environment": "demo", **fake})
        assert r2["ok"] is False and r2["code"] == "EXCHANGE_AUTH_ERROR"
        assert isinstance(r2["latency_ms"], float)
        for v in fake.values():
            assert v not in json.dumps(r2, ensure_ascii=False)
        assert "认证失败" in r2["message"]

        # 服务端错误 → ok False（EXCHANGE_NETWORK_ERROR 或 OKX_ERROR），不抛异常
        state["mode"] = "server_error"
        r3 = ctrl.test_exchange_connection({"adapter": "okx", "environment": "demo", **fake})
        assert r3["ok"] is False and r3["code"] in ("EXCHANGE_NETWORK_ERROR", "OKX_ERROR")
        for v in fake.values():
            assert v not in json.dumps(r3, ensure_ascii=False)
    finally:
        server.stop()


# ===========================================================================
# 4. AI 设置 / 连接 / 回测分析
# ===========================================================================
def _ai_success(content="## ① 结论摘要\n- 测试分析。\n\n以上分析仅基于回测统计，不构成投资建议，不保证未来收益。"):
    def handler(call):
        body = call["body"] if isinstance(call["body"], dict) else {}
        return 200, {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "model": body.get("model", "mock-model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 123, "completion_tokens": 45, "total_tokens": 168},
        }
    return handler


def test_ai_settings_masking_env_override_and_save(make_app, monkeypatch):
    _clear_ai_env(monkeypatch)
    app = make_app(seed=False)
    ctrl = app["controller"]
    paths = app["paths"]
    s0 = ctrl.get_ai_settings()
    assert s0["base_url"] == "https://api.deepseek.com/v1" and s0["model"] == "deepseek-chat"
    assert s0["has_api_key"] is False and s0["configured"] is False and s0["api_key_masked"] == ""
    assert s0["timeout_sec"] == 60.0 and s0["temperature"] == 0.3 and s0["max_tokens"] == 1400
    assert s0["note"]
    # 未配置时 test_ai_connection 返回 ok=False（不抛异常），不发起请求
    r = ctrl.test_ai_connection({})
    assert r["ok"] is False and r["code"] == "AI_NOT_CONFIGURED" and r["latency_ms"] == 0.0
    assert not (paths.config_dir / "ai.local.json").exists()
    # 未配置时 analyze_backtest 抛 LiveError AI_NOT_CONFIGURED
    with pytest.raises(LiveError) as ei:
        ctrl.analyze_backtest({})
    assert ei.value.code == "AI_NOT_CONFIGURED" and ei.value.status == 400

    # ---- 保存设置（占位 key）→ 文件 0600 尽量、不回显
    key = "AIKEY-1234567890abcdef"
    res = ctrl.save_ai_settings({"base_url": "http://127.0.0.1:9/v1", "model": "mock-model", "api_key": key, "timeout_sec": 12, "temperature": 0.15, "max_tokens": 321})
    assert res["ok"] is True and res["changed"] is True
    s1 = res["settings"]
    assert s1["base_url"] == "http://127.0.0.1:9/v1" and s1["model"] == "mock-model"
    assert s1["has_api_key"] is True and s1["configured"] is True and s1["api_key_masked"] == "AIKE…cdef"
    assert s1["timeout_sec"] == 12.0 and s1["temperature"] == 0.15 and s1["max_tokens"] == 321
    assert key not in json.dumps(res, ensure_ascii=False) and key not in json.dumps(s1, ensure_ascii=False)
    ai_file = paths.config_dir / "ai.local.json"
    assert ai_file.is_file()
    on_disk = json.loads(ai_file.read_text(encoding="utf-8"))
    assert on_disk["api_key"] == key and on_disk["base_url"] == "http://127.0.0.1:9/v1" and on_disk["model"] == "mock-model"
    assert key not in _read_all_logs(paths)
    # ---- 空 key 保留旧 key；修改 model
    res2 = ctrl.save_ai_settings({"api_key": "", "model": "mock-model-2"})
    assert res2["ok"] is True and res2["settings"]["model"] == "mock-model-2"
    assert res2["settings"]["has_api_key"] is True and res2["settings"]["api_key_masked"] == "AIKE…cdef"
    assert json.loads(ai_file.read_text(encoding="utf-8"))["api_key"] == key
    assert key not in json.dumps(res2, ensure_ascii=False)
    # ---- 非法参数
    for bad in (
        {"base_url": "ftp://example.com"},
        {"base_url": "not-a-url"},
        {"model": ""},
        {"timeout_sec": 1},
        {"timeout_sec": 999},
        {"temperature": 3},
        {"max_tokens": 1},
        {"api_key": 123},
    ):
        with pytest.raises(LiveError) as ei:
            ctrl.save_ai_settings(bad)
        assert ei.value.code == "INVALID_ARGUMENT", bad
    with pytest.raises(LiveError):
        ctrl.save_ai_settings("not-a-dict")
    # ---- 环境变量覆盖文件（key/base/model），不回显明文
    monkeypatch.setenv("TRADINGFLOW_AI_API_KEY", "ENVKEY-1234567890abcdef")
    monkeypatch.setenv("TRADINGFLOW_AI_BASE_URL", "http://127.0.0.1:10/v1")
    monkeypatch.setenv("TRADINGFLOW_AI_MODEL", "env-model")
    se = ctrl.get_ai_settings()
    assert se["base_url"] == "http://127.0.0.1:10/v1" and se["model"] == "env-model"
    assert se["api_key_masked"] == "ENVK…cdef" and se["env_override"] is True
    assert "ENVKEY-1234567890abcdef" not in json.dumps(se, ensure_ascii=False)
    assert "AIKEY-1234567890abcdef" not in json.dumps(se, ensure_ascii=False)
    # clear_api_key 清文件 key（env 仍在 → 仍 configured）；删除 env 后 has=False
    ctrl.save_ai_settings({"clear_api_key": True})
    monkeypatch.delenv("TRADINGFLOW_AI_API_KEY", raising=False)
    s2 = ctrl.get_ai_settings()
    assert s2["has_api_key"] is False
    assert "api_key" not in json.loads(ai_file.read_text(encoding="utf-8"))


def test_ai_connection_and_analyze_with_loopback_mock(make_app, monkeypatch):
    _clear_ai_env(monkeypatch)
    app = make_app(seed=False)
    ctrl = app["controller"]
    content = "## ① 结论摘要\n- 模拟分析内容。\n\n## ⑤ 数据与验证局限\n- 合成数据，不构成投资建议。"
    server = _MockServer(_ai_success(content))
    try:
        key = "AIKEY-1234567890abcdef"
        res = ctrl.save_ai_settings({"base_url": server.base + "/v1", "model": "mock-model", "api_key": key, "timeout_sec": 8, "temperature": 0.2, "max_tokens": 300})
        assert res["ok"] is True
        # ---- test_ai_connection（不保存：payload 覆盖）
        r = ctrl.test_ai_connection({})
        assert r["ok"] is True and r["model"] == "mock-model" and isinstance(r["latency_ms"], float)
        assert "连接成功" in r["message"]
        call = server.calls[-1]
        assert call["path"] == "/v1/chat/completions"
        assert call["headers"].get("authorization") == "Bearer " + key
        assert call["body"]["model"] == "mock-model" and call["body"]["max_tokens"] == 8 and call["body"]["stream"] is False
        assert call["body"]["messages"] == [{"role": "user", "content": "回复 OK"}]
        assert key not in json.dumps(r, ensure_ascii=False)
        # payload 传入未保存配置（空字段用已存）：临时覆盖 base_url/key/model 不落盘
        before = json.loads((app["paths"].config_dir / "ai.local.json").read_text(encoding="utf-8"))
        r_override = ctrl.test_ai_connection({"base_url": server.base + "/v1", "model": "unsaved-model", "api_key": "UNSAVEDKEY-1234567890abcdef"})
        assert r_override["ok"] is True and r_override["model"] == "unsaved-model"
        assert server.calls[-1]["body"]["model"] == "unsaved-model"
        assert server.calls[-1]["headers"].get("authorization") == "Bearer UNSAVEDKEY-1234567890abcdef"
        after = json.loads((app["paths"].config_dir / "ai.local.json").read_text(encoding="utf-8"))
        assert before == after, "test_ai_connection 不得保存配置"
        assert "UNSAVEDKEY-1234567890abcdef" not in _read_all_logs(app["paths"])

        # ---- 准备真实回测结果
        result = ctrl.run_backtest({"scheme_id": "mean_reversion", "timeframe": "15m", "bars": 120})
        assert result["result_id"].startswith("bt_") and result["metrics"]["total_trades"] > 0
        scheme = ctrl.repository.get_scheme("mean_reversion")
        system_prompt, user_prompt = ai_analysis.build_analysis_prompt(result, scheme)
        assert "不构成投资建议" in system_prompt and "合成" in system_prompt
        assert "不构成投资建议" in user_prompt and "合成/演示数据" in user_prompt
        assert "① 结论摘要" in user_prompt and "⑤ 数据与验证局限" in user_prompt
        assert "收益与风险归因" in user_prompt and "交易行为" in user_prompt and "主要问题与改进建议" in user_prompt
        for key_name in ("total_return_pct", "max_drawdown_pct", "sharpe", "win_rate_pct", "profit_factor", "total_trades", "total_fees", "risk_halted"):
            assert key_name in user_prompt, key_name
        assert str(result["metrics"]["total_trades"]) in user_prompt
        assert result["scheme_name"] in user_prompt
        assert "mean_reversion" in user_prompt
        assert "equity" in user_prompt and "exit_reason" in user_prompt
        assert key not in user_prompt and key not in system_prompt
        assert len(user_prompt) < 20000

        # ---- analyze_backtest（显式 result）
        server.calls.clear()
        a = ctrl.analyze_backtest({"result": result})
        assert a["ok"] is True and a["analysis"] == content
        assert a["model"] == "mock-model" and isinstance(a["elapsed_ms"], int) and a["elapsed_ms"] >= 0
        assert a["result_id"] == result["result_id"] and a["scheme_id"] == "mean_reversion"
        assert a["usage"]["prompt_tokens"] == 123 and a["usage"]["completion_tokens"] == 45 and a["usage"]["total_tokens"] == 168
        assert a["generated_at"].endswith("Z")
        assert len(server.calls) == 1
        body = server.calls[0]["body"]
        assert body["max_tokens"] == 300 and body["temperature"] == pytest.approx(0.2)
        assert [m["role"] for m in body["messages"]] == ["system", "user"]
        assert body["messages"][1]["content"] == user_prompt
        assert key not in json.dumps(body, ensure_ascii=False)
        assert "模拟分析内容" not in _read_all_logs(app["paths"]), "不记录完整分析/prompt"
        # ---- analyze_backtest（无 result → latest active / scheme_id）
        server.calls.clear()
        a2 = ctrl.analyze_backtest({})
        assert a2["ok"] is True and a2["result_id"] == result["result_id"]
        a3 = ctrl.analyze_backtest({"scheme_id": "mean_reversion"})
        assert a3["ok"] is True and a3["result_id"] == result["result_id"]
        # 没有结果的方案 → AI_NO_BACKTEST_RESULT，不请求 AI
        server.calls.clear()
        with pytest.raises(LiveError) as ei:
            ctrl.analyze_backtest({"scheme_id": "liquidity_pulse"})
        assert ei.value.code == "AI_NO_BACKTEST_RESULT" and ei.value.status == 404
        assert server.calls == []
        # ---- 上游 401 → AI_REQUEST_FAILED，不泄露 key
        old_handler = server.handler
        server.handler = lambda call: (401, {"error": {"message": "Invalid API key: " + key}})
        with pytest.raises(LiveError) as ei2:
            ctrl.analyze_backtest({"result": result})
        assert ei2.value.code == "AI_REQUEST_FAILED" and ei2.value.status == 502
        assert key not in ei2.value.message and "Invalid API key" not in ei2.value.message
        assert "认证失败" in ei2.value.message
        assert key not in json.dumps(ei2.value.to_dict(), ensure_ascii=False)
        # ---- 连接测试对 401 返回 ok=False（不抛异常）
        rc = ctrl.test_ai_connection({})
        assert rc["ok"] is False and rc["code"] == "AI_REQUEST_FAILED" and key not in json.dumps(rc, ensure_ascii=False)
        # ---- 非 JSON 响应 → AI_INVALID_RESPONSE
        server.handler = lambda call: (200, "not-json-at-all")
        with pytest.raises(LiveError) as ei3:
            ctrl.analyze_backtest({"result": result})
        assert ei3.value.code == "AI_INVALID_RESPONSE"
        # ---- 超时 → AI_TIMEOUT（timeout_sec 最小 3s；mock 延迟 4s）
        def slow(call):
            time.sleep(4.0)
            return _ai_success(content)(call)

        server.handler = slow
        ctrl.save_ai_settings({"timeout_sec": 3, "api_key": "", "base_url": server.base + "/v1"})
        t0 = time.time()
        with pytest.raises(LiveError) as ei4:
            ctrl.analyze_backtest({"result": result})
        elapsed = time.time() - t0
        assert ei4.value.code == "AI_TIMEOUT" and ei4.value.status == 504
        assert 2.5 <= elapsed <= 7.0
        assert key not in ei4.value.message
        server.handler = old_handler
    finally:
        server.stop()


# ===========================================================================
# 5. API 延迟字段
# ===========================================================================
def test_api_latency_fields_paper_backtest_unconnected_and_okx(make_app, monkeypatch):
    _clear_okx_env(monkeypatch)
    app = make_app(seed=False)
    ctrl = app["controller"]
    # ---- Paper 本地
    s1 = ctrl.snapshot()
    for k in ("api_latency_ms", "api_latency_at_ms", "api_latency_source", "api_latency_ok"):
        assert k in s1, k
    assert s1["api_latency_source"] == "Paper 本地"
    assert isinstance(s1["api_latency_ms"], float) and s1["api_latency_ms"] >= 0 and s1["api_latency_ms"] == round(s1["api_latency_ms"], 1)
    assert isinstance(s1["api_latency_at_ms"], int) and s1["api_latency_at_ms"] > 0
    assert s1["api_latency_ok"] is True
    # 连续 snapshot 不额外触发 ticker 请求：短时间窗口内延迟时间戳不变
    s2 = ctrl.snapshot()
    s3 = ctrl.snapshot()
    assert s2["api_latency_at_ms"] == s3["api_latency_at_ms"]
    assert s2["api_latency_ms"] == s3["api_latency_ms"]
    # bootstrap.snapshot 同样带字段
    bs = ctrl.bootstrap()["snapshot"]
    assert bs["api_latency_source"] == "Paper 本地" and "api_latency_ms" in bs
    # ---- 回测模式：None + 回测离线 + ok False
    ctrl.set_mode("backtest")
    s4 = ctrl.snapshot()
    assert s4["api_latency_ms"] is None and s4["api_latency_at_ms"] is None
    assert s4["api_latency_source"] == "回测离线" and s4["api_latency_ok"] is False
    assert ctrl.bootstrap()["snapshot"]["api_latency_source"] == "回测离线"
    # ---- 切回 Paper
    ctrl.set_mode("live")
    s5 = ctrl.snapshot()
    assert s5["api_latency_source"] == "Paper 本地" and s5["api_latency_ok"] is True and s5["api_latency_ms"] is not None

    # ---- OKX REST（fake engine/adapter：验证来源与取值映射，不联网）
    class FakeAdapter:
        adapter_id = "okx"
        is_simulated = False
        is_real_money = False
        last_latency_ms = 12.34
        last_latency_at_ms = 1790000000123
        last_latency_ok = True

    class FakeEngine:
        adapter = FakeAdapter()

    snap = ctrl._apply_latency_fields({}, engine=FakeEngine(), mode="live")
    assert snap["api_latency_source"] == "OKX REST"
    assert snap["api_latency_ms"] == 12.3 and isinstance(snap["api_latency_ms"], float)
    assert snap["api_latency_at_ms"] == 1790000000123 and snap["api_latency_ok"] is True
    # 无数据 / 失败 → None + ok False
    class FakeAdapterNone(FakeAdapter):
        last_latency_ms = None
        last_latency_at_ms = 0
        last_latency_ok = False

    class FakeEngineNone:
        adapter = FakeAdapterNone()

    snap2 = ctrl._apply_latency_fields({}, engine=FakeEngineNone(), mode="live")
    assert snap2["api_latency_source"] == "OKX REST" and snap2["api_latency_ms"] is None and snap2["api_latency_at_ms"] is None and snap2["api_latency_ok"] is False

    # ---- 无引擎/未连接：live 但引擎启动失败（OKX 缺凭证）
    app2 = make_app(seed=False, live_patch={"adapter": "okx"}, exchanges_patch={"adapters": {"okx": {"environment": "demo", "verify_on_connect": False}}})
    ctrl2 = app2["controller"]
    s6 = ctrl2.snapshot()
    assert s6["mode"] == "live" and s6["adapter"]["adapter_id"] == "okx" and ctrl2.engine is None
    assert s6["api_latency_ms"] is None and s6["api_latency_at_ms"] is None
    assert s6["api_latency_source"] == "未连接" and s6["api_latency_ok"] is False
    assert ctrl2.bootstrap()["snapshot"]["api_latency_source"] == "未连接"
    # ---- 回测模式（引擎启动失败的应用）：回测离线
    ctrl2.set_mode("backtest")
    s7 = ctrl2.snapshot()
    assert s7["api_latency_source"] == "回测离线" and s7["api_latency_ms"] is None and s7["api_latency_ok"] is False
