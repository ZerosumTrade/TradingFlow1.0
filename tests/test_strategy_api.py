"""Offline integration tests for strategy workshop controller/bridge/API endpoints.

The optimization/portfolio/replay backends are replaced with deterministic in-memory
stubs so these tests remain runnable before the optional core modules are installed.
No external network or live application is started; only the existing test HTTP server
pattern is used on a random loopback port.
"""
from __future__ import annotations

import copy
import json
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from tradingflow.api import create_server, shutdown_server, start_server_thread
from tradingflow.backtest.engine import BacktestValidationError
from tradingflow.config import ConfigStore
from tradingflow.live.errors import LiveError
from tradingflow.logging import StructuredLogger
from tradingflow.native.bridge import NativeBridge
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController


class Client:
    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")

    def post(self, path: str, body=None) -> tuple[int, dict]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
                status = int(resp.status)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            status = int(exc.code)
        return status, json.loads(raw.decode("utf-8"))


@pytest.fixture()
def app(tmp_path):
    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    app_cfg = config.app()
    app_cfg.update({"auto_run_first_backtest": False, "mode": "backtest"})
    config.save("app", app_cfg)
    logger = StructuredLogger(paths.logs_dir, "INFO")
    controller = AppController(paths, config=config, logger=logger, ui_mode=True)
    server = create_server(controller, host="127.0.0.1", port=0)
    thread = start_server_thread(server)
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(server.base_url + "/api/health", timeout=0.5) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.02)
    else:
        raise AssertionError("test API server did not become ready")
    yield {"controller": controller, "paths": paths, "config": config, "client": Client(server.base_url)}
    shutdown_server(server)
    thread.join(timeout=3)
    controller.shutdown()


def _install_backend(monkeypatch, module_name: str, function_name: str, fn) -> None:
    module = types.ModuleType("tradingflow.backtest." + module_name)
    setattr(module, function_name, fn)
    monkeypatch.setitem(sys.modules, module.__name__, module)


def _scheme(controller: AppController, scheme_id: str = "mean_reversion") -> dict:
    return copy.deepcopy(controller.repository.get_scheme(scheme_id))


def _search_space() -> list[dict]:
    return [{"factor_id": "rsi7", "param": "period", "values": [7, 9]}]


def _optimization_result(scheme_id: str, *, forward: bool = False) -> dict:
    result = {
        "result_id": "bt_opt_best",
        "scheme_id": scheme_id,
        "metrics": {"total_return_pct": 12.5, "max_drawdown_pct": 4.0},
        "trades": [],
        "equity_curve": [],
    }
    out = {
        "ok": True,
        "objective": "total_return_pct",
        "trials": [{"params": {"rsi7": {"period": 9}}, "metrics": result["metrics"], "result_id": result["result_id"]}],
        "best": {"params": {"rsi7": {"period": 9}}, "metrics": result["metrics"], "result": result},
        "forward": {"enabled": False, "best": None},
        "elapsed_ms": 1,
    }
    if forward:
        forward_result = dict(result, result_id="bt_forward_best", metrics={"total_return_pct": 8.0})
        out["forward"] = {
            "enabled": True,
            "best": {"params": {"rsi7": {"period": 9}}, "metrics": forward_result["metrics"], "result": forward_result},
        }
    return out


def test_optimize_resolves_scheme_and_save_result_is_opt_in(app, monkeypatch):
    controller = app["controller"]
    calls = []

    def fake_run(engine, scheme, payload):
        calls.append({"engine": engine, "scheme": copy.deepcopy(scheme), "payload": copy.deepcopy(payload)})
        return _optimization_result(scheme["id"], forward=bool(payload.get("forward")))

    _install_backend(monkeypatch, "optimization", "run_parameter_optimization", fake_run)
    payload = {"scheme_id": "mean_reversion", "search_space": _search_space(), "max_trials": 2, "source": "synthetic"}
    result = controller.optimize_strategy(payload)
    assert result["ok"] is True and result["saved"] is False and result["saved_result_ids"] == []
    assert calls[0]["engine"] is controller.backtest_engine
    assert calls[0]["scheme"]["id"] == "mean_reversion"
    assert calls[0]["payload"]["max_trials"] == 2
    assert controller.repository.latest_result("mean_reversion") is None

    saved = controller.optimize_strategy(dict(payload, save_result=True))
    assert saved["saved"] is True and saved["saved_result_ids"] == ["bt_opt_best"]
    assert controller.repository.get_result("mean_reversion", "bt_opt_best")["metrics"]["total_return_pct"] == 12.5


def test_forward_validation_forces_forward_and_saves_both_best_results(app, monkeypatch):
    controller = app["controller"]
    seen = []

    def fake_run(engine, scheme, payload):
        seen.append(copy.deepcopy(payload))
        return _optimization_result(scheme["id"], forward=True)

    _install_backend(monkeypatch, "optimization", "run_parameter_optimization", fake_run)
    result = controller.forward_validate_strategy({
        "scheme": _scheme(controller), "search_space": _search_space(), "save_result": True, "source": "synthetic",
    })
    assert seen[0]["forward"] is True
    assert result["saved"] is True
    assert set(result["saved_result_ids"]) == {"bt_opt_best", "bt_forward_best"}


def test_optimization_validation_and_error_mapping(app, monkeypatch):
    controller = app["controller"]
    with pytest.raises(LiveError) as ei:
        controller.optimize_strategy({"scheme_id": "mean_reversion"})
    assert ei.value.code == "OPTIMIZATION_INVALID" and ei.value.status == 400

    with pytest.raises(LiveError) as ei:
        controller.optimize_strategy({"scheme_id": "mean_reversion", "search_space": [{"factor_id": "ghost", "param": "period", "values": [1]}]})
    assert ei.value.code == "OPTIMIZATION_INVALID"

    with pytest.raises(LiveError) as ei:
        controller.optimize_strategy({"scheme_id": "does_not_exist", "search_space": _search_space()})
    assert ei.value.code == "SCHEME_NOT_FOUND" and ei.value.status == 404

    def invalid(engine, scheme, payload):
        raise BacktestValidationError("bad space", ["values"], code="OPTIMIZATION_INVALID")

    _install_backend(monkeypatch, "optimization", "run_parameter_optimization", invalid)
    with pytest.raises(LiveError) as ei:
        controller.optimize_strategy({"scheme_id": "mean_reversion", "search_space": _search_space()})
    assert ei.value.code == "OPTIMIZATION_INVALID" and ei.value.status == 400


def test_portfolio_resolves_leg_schemes_and_maps_backend_failure(app, monkeypatch):
    controller = app["controller"]
    calls = []

    def fake_run(engine, legs, payload):
        calls.append({"engine": engine, "legs": copy.deepcopy(legs), "payload": copy.deepcopy(payload)})
        return {"ok": True, "allocation_mode": "weighted_independent", "legs": [], "portfolio": {"metrics": {}}, "elapsed_ms": 1}

    _install_backend(monkeypatch, "portfolio", "run_portfolio_backtest", fake_run)
    draft = _scheme(controller, "trend_momentum")
    result = controller.run_portfolio_backtest({
        "legs": [
            {"scheme_id": "mean_reversion", "weight": 1},
            {"scheme": draft, "weight": 3, "timeframe": "15m"},
        ],
        "bars": 80,
        "source": "synthetic",
    })
    assert result["ok"] is True
    assert calls[0]["engine"] is controller.backtest_engine
    assert [leg["scheme"]["id"] for leg in calls[0]["legs"]] == ["mean_reversion", "trend_momentum"]
    assert calls[0]["legs"][1]["timeframe"] == "15m"

    def invalid(engine, legs, payload):
        return {"ok": False, "error": {"code": "PORTFOLIO_INVALID", "message": "bad legs", "details": {"index": 0}}, "elapsed_ms": 0}

    _install_backend(monkeypatch, "portfolio", "run_portfolio_backtest", invalid)
    with pytest.raises(LiveError) as ei:
        controller.run_portfolio_backtest({"legs": [{"scheme_id": "mean_reversion", "weight": 1}]})
    assert ei.value.code == "PORTFOLIO_INVALID" and ei.value.status == 400
    assert ei.value.details == {"index": 0}


def test_replay_explicit_events_take_priority_over_live(app, monkeypatch):
    controller = app["controller"]

    class ForbiddenAdapter:
        def get_recent_trades(self, *args, **kwargs):
            raise AssertionError("explicit events must take priority")

        def get_orderbook(self, *args, **kwargs):
            raise AssertionError("explicit events must take priority")

    controller.engine = types.SimpleNamespace(adapter=ForbiddenAdapter())
    calls = []

    def fake_run(engine, scheme, events, payload):
        calls.append({"events": copy.deepcopy(events), "payload": copy.deepcopy(payload)})
        return {"ok": True, "event_count": len(events), "metrics": {}, "trades": []}

    _install_backend(monkeypatch, "replay", "run_event_replay", fake_run)
    events = [{"kind": "trade", "time": 1_700_000_000_000, "price": 100.0, "qty": 2.0, "side": "buy"}]
    result = controller.run_event_replay({
        "scheme_id": "mean_reversion", "events": events, "event_source": "live", "source": "synthetic",
    })
    assert result["ok"] is True and result["event_source"] == "provided"
    assert calls[0]["events"] == events
    assert calls[0]["payload"]["source"] == "events"
    assert calls[0]["payload"]["synthetic_if_empty"] is False


def test_replay_live_trades_are_normalised_and_limited(app, monkeypatch):
    controller = app["controller"]

    class Adapter:
        def __init__(self) -> None:
            self.calls = []

        def get_recent_trades(self, symbol, limit):
            self.calls.append((symbol, limit))
            return [
                {"ts": 1_700_000_000_000 + index, "price": 100.0 + index, "size": 1.0 + index, "side": "buy"}
                for index in range(4)
            ]

        def get_orderbook(self, symbol):
            raise AssertionError("trade source should not fall back to orderbook")

    adapter = Adapter()
    controller.engine = types.SimpleNamespace(adapter=adapter)
    calls = []

    def fake_run(engine, scheme, events, payload):
        calls.append(copy.deepcopy(events))
        return {"ok": True, "metrics": {}, "trades": []}

    _install_backend(monkeypatch, "replay", "run_event_replay", fake_run)
    controller.run_event_replay({
        "scheme_id": "mean_reversion", "event_source": "live", "symbol": "BTC-USDT-SWAP", "limit": 2, "source": "synthetic",
    })
    assert adapter.calls == [("BTC-USDT-SWAP", 2)]
    assert len(calls[0]) == 2
    assert calls[0][0] == {
        "ts": 1_700_000_000_002, "price": 102.0, "size": 3.0, "side": "buy",
        "kind": "trade", "time": 1_700_000_000_002, "qty": 3.0, "symbol": "BTC-USDT-SWAP",
    }


def test_replay_live_orderbook_fallback_and_synthetic_without_engine(app, monkeypatch):
    controller = app["controller"]

    class Adapter:
        def get_recent_trades(self, symbol, limit):
            return []

        def get_orderbook(self, symbol):
            return {"ts": 1_700_000_000_000, "bids": [{"price": 99.0}], "asks": [{"price": 101.0}]}

    controller.engine = types.SimpleNamespace(adapter=Adapter())
    calls = []

    def fake_run(engine, scheme, events, payload):
        calls.append({"events": copy.deepcopy(events), "payload": copy.deepcopy(payload)})
        return {"ok": True, "metrics": {}, "trades": []}

    _install_backend(monkeypatch, "replay", "run_event_replay", fake_run)
    result = controller.run_event_replay({
        "scheme_id": "mean_reversion", "event_source": "live", "symbol": "BTC-USDT-SWAP", "source": "synthetic",
    })
    assert result["event_source"] == "live_orderbook"
    assert calls[0]["events"][0]["kind"] == "orderbook"
    assert calls[0]["events"][0]["price"] == 100.0
    assert calls[0]["events"][0]["qty"] == 0.0

    controller.engine = None
    bars = [
        {"time": 1_700_000_000_000, "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10},
        {"time": 1_700_000_300_000, "open": 101, "high": 103, "low": 100, "close": 102, "volume": 12},
    ]
    result = controller.run_event_replay({
        "scheme_id": "mean_reversion", "event_source": "synthetic", "bars": bars, "source": "synthetic",
    })
    assert result["ok"] is True and result["event_source"] == "synthetic"
    assert calls[-1]["events"] == [] and calls[-1]["payload"]["synthetic_if_empty"] is True
    assert calls[-1]["payload"]["source"] == "synthetic"


@pytest.mark.parametrize("event_source", ["live", "auto"])
def test_live_replay_never_silently_synthesizes_when_real_events_are_missing(app, monkeypatch, event_source):
    controller = app["controller"]
    controller.engine = None
    called = []

    def fake_run(engine, scheme, events, payload):
        called.append(payload)
        return {"ok": True, "metrics": {}, "trades": []}

    _install_backend(monkeypatch, "replay", "run_event_replay", fake_run)
    with pytest.raises(LiveError) as ei:
        controller.run_event_replay({
            "scheme_id": "mean_reversion",
            "event_source": event_source,
            "symbol": "BTC-USDT-SWAP",
            "synthetic_if_empty": True,
            "bars": [{"time": 1_700_000_000_000, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1}],
        })
    assert ei.value.code == "REPLAY_INSUFFICIENT_REAL_EVENTS" and ei.value.status == 409
    assert called == []


def test_live_replay_empty_adapter_returns_explicit_insufficient_error(app, monkeypatch):
    controller = app["controller"]

    class EmptyAdapter:
        def get_recent_trades(self, symbol, limit):
            return []

        def get_orderbook(self, symbol):
            return None

    controller.engine = types.SimpleNamespace(adapter=EmptyAdapter())
    with pytest.raises(LiveError) as ei:
        controller.run_event_replay({
            "scheme_id": "mean_reversion", "event_source": "live", "symbol": "BTC-USDT-SWAP",
            "synthetic_if_empty": True,
        })
    assert ei.value.code == "REPLAY_INSUFFICIENT_REAL_EVENTS"


def test_provided_empty_replay_cannot_opt_into_synthetic_fallback(app, monkeypatch):
    controller = app["controller"]
    calls = []

    def fake_run(engine, scheme, events, payload):
        calls.append(copy.deepcopy(payload))
        return {"ok": False, "error": {"code": "EVENTS_INSUFFICIENT", "message": "insufficient"}}

    _install_backend(monkeypatch, "replay", "run_event_replay", fake_run)
    with pytest.raises(LiveError) as ei:
        controller.run_event_replay({
            "scheme_id": "mean_reversion", "events": [], "synthetic_if_empty": True,
            "source": "synthetic", "bars": [{"time": 1_700_000_000_000, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1}],
        })
    assert ei.value.code == "REPLAY_INSUFFICIENT_REAL_EVENTS"
    assert calls[0]["source"] == "events" and calls[0]["synthetic_if_empty"] is False


def test_live_replay_maps_backend_insufficient_bars_to_explicit_error(app, monkeypatch):
    controller = app["controller"]

    class OneTradeAdapter:
        def get_recent_trades(self, symbol, limit):
            return [{"ts": 1_700_000_000_000, "price": 100.0, "size": 1.0, "side": "buy"}]

    controller.engine = types.SimpleNamespace(adapter=OneTradeAdapter())

    def fake_run(engine, scheme, events, payload):
        return {"ok": False, "error": {"code": "EVENTS_INSUFFICIENT", "message": "one bar"}}

    _install_backend(monkeypatch, "replay", "run_event_replay", fake_run)
    with pytest.raises(LiveError) as ei:
        controller.run_event_replay({
            "scheme_id": "mean_reversion", "event_source": "live", "symbol": "BTC-USDT-SWAP",
            "synthetic_if_empty": True,
        })
    assert ei.value.code == "REPLAY_INSUFFICIENT_REAL_EVENTS"


@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_run_backtest_save_result_requires_strict_bool(app, value):
    controller = app["controller"]
    with pytest.raises(LiveError) as ei:
        controller.run_backtest({"scheme_id": "mean_reversion", "save_result": value})
    assert ei.value.code == "INVALID_ARGUMENT" and ei.value.status == 400


def test_controller_replay_event_limit_error_is_explicit(app, monkeypatch):
    controller = app["controller"]
    monkeypatch.setattr("tradingflow.services.strategy_service.MAX_REPLAY_EVENTS", 2)
    events = [{"kind": "trade", "time": 1_700_000_000_000 + index, "price": 100.0, "qty": 1.0, "side": "buy"} for index in range(3)]
    with pytest.raises(LiveError) as ei:
        controller.run_event_replay({"scheme_id": "mean_reversion", "events": events, "limit": 1})
    assert ei.value.code == "REPLAY_EVENTS_LIMIT" and ei.value.status == 400


def test_run_lock_blocks_all_strategy_runners(app, monkeypatch):
    controller = app["controller"]
    called = []

    def fake_run(engine, scheme, payload):
        called.append(1)
        return _optimization_result(scheme["id"])

    _install_backend(monkeypatch, "optimization", "run_parameter_optimization", fake_run)
    assert controller._run_lock.acquire(blocking=False)
    try:
        with pytest.raises(LiveError) as ei:
            controller.optimize_strategy({"scheme_id": "mean_reversion", "search_space": _search_space()})
        assert ei.value.code == "BACKTEST_RUNNING" and ei.value.status == 409
    finally:
        controller._run_lock.release()
    assert called == []


def test_run_backtest_save_result_false_never_writes_repository(app, monkeypatch):
    controller = app["controller"]
    scheme = _scheme(controller)

    def fake_engine_run(run_scheme, **kwargs):
        assert run_scheme["factors"][2]["params"]["period"] == 9
        return {"result_id": "bt_unsaved", "scheme_id": run_scheme["id"], "metrics": {}, "trades": [], "equity_curve": []}

    def forbidden_save(*args, **kwargs):
        raise AssertionError("save_result=false must not write repository")

    monkeypatch.setattr(controller.backtest_engine, "run", fake_engine_run)
    monkeypatch.setattr(controller.repository, "save_result", forbidden_save)
    draft = copy.deepcopy(scheme)
    next(f for f in draft["factors"] if f["id"] == "rsi7")["params"]["period"] = 9
    result = controller.run_backtest({"scheme": draft, "bars": 60, "source": "synthetic", "save_result": False})
    assert result["result_id"] == "bt_unsaved"
    assert controller.repository.latest_result("mean_reversion") is None


@pytest.mark.parametrize(
    "path,method,marker",
    [
        ("/api/strategy/optimize", "optimize_strategy", "optimize"),
        ("/api/strategy/forward", "forward_validate_strategy", "forward"),
        ("/api/strategy/portfolio", "run_portfolio_backtest", "portfolio"),
        ("/api/strategy/replay", "run_event_replay", "replay"),
        ("/api/strategy/ai-auto", "ai_auto_optimize_strategy", "ai-auto"),
    ],
)
def test_strategy_api_routes_dispatch_direct_result(app, monkeypatch, path, method, marker):
    called = []

    def fake(payload):
        called.append(copy.deepcopy(payload))
        return {"ok": True, "route": marker, "trials": []}

    monkeypatch.setattr(app["controller"], method, fake)
    status, body = app["client"].post(path, {"scheme_id": "mean_reversion"})
    assert status == 200 and body["ok"] is True and body["route"] == marker
    assert called == [{"scheme_id": "mean_reversion"}]


def test_strategy_api_validation_errors_are_json(app):
    status, body = app["client"].post("/api/strategy/optimize", {"scheme_id": "mean_reversion"})
    assert status == 400 and body["error"] == "OPTIMIZATION_INVALID"
    status, body = app["client"].post("/api/strategy/optimize", [])
    assert status == 400 and body["error"] == "INVALID_ARGUMENT"
    status, body = app["client"].post("/api/strategy/optimize", {"scheme_id": "nope", "search_space": _search_space()})
    assert status == 404 and body["error"] == "SCHEME_NOT_FOUND"


def test_native_bridge_exposes_strategy_methods():
    calls = []

    class Controller:
        def optimize_strategy(self, payload):
            calls.append(("optimize", payload))
            return {"ok": True}

        def forward_validate_strategy(self, payload):
            calls.append(("forward", payload))
            return {"ok": True}

        def run_portfolio_backtest(self, payload):
            calls.append(("portfolio", payload))
            return {"ok": True}

        def run_event_replay(self, payload):
            calls.append(("replay", payload))
            return {"ok": True}

        def ai_auto_optimize_strategy(self, payload):
            calls.append(("ai", payload))
            return {"ok": True}

    bridge = NativeBridge(Controller())
    assert bridge.optimize_strategy({"x": 1})["ok"] is True
    assert bridge.forward_validate_strategy({"x": 2})["ok"] is True
    assert bridge.run_portfolio_backtest({"x": 3})["ok"] is True
    assert bridge.run_event_replay({"x": 4})["ok"] is True
    assert bridge.ai_auto_optimize_strategy({"x": 5})["ok"] is True
    assert [name for name, _payload in calls] == ["optimize", "forward", "portfolio", "replay", "ai"]


def test_real_optimization_backend_controller_smoke(app):
    result = app["controller"].optimize_strategy({
        "scheme_id": "mean_reversion",
        "search_space": _search_space(),
        "max_trials": 2,
        "bars": 60,
        "source": "synthetic",
    })
    assert result["ok"] is True and len(result["trials"]) == 2
    assert result["best"]["result"]["scheme_id"] == "mean_reversion"
    assert result["saved"] is False
    assert app["controller"].repository.latest_result("mean_reversion") is None

    forward = app["controller"].forward_validate_strategy({
        "scheme_id": "mean_reversion",
        "search_space": _search_space(),
        "max_trials": 2,
        "train_ratio": 0.6,
        "bars": 80,
        "source": "synthetic",
    })
    assert forward["ok"] is True and forward["forward"]["enabled"] is True
    assert forward["forward"]["best"]["result"]["scheme_id"] == "mean_reversion"
    assert forward["saved"] is False


def test_factor_search_space_is_preserved_by_validation_and_save(app):
    controller = app["controller"]
    scheme = _scheme(controller)
    target = next(f for f in scheme["factors"] if f["id"] == "rsi7")
    target["search_space"] = [{"param": "period", "min": 5, "max": 12, "step": 1, "values": [7, 9]}]
    assert controller.validate_scheme({"scheme": scheme})["valid"] is True
    saved = controller.save_scheme(scheme)
    assert saved["scheme"]["factors"][2]["search_space"] == target["search_space"]
    assert controller.repository.get_scheme("mean_reversion")["factors"][2]["search_space"] == target["search_space"]


def test_real_portfolio_and_replay_backend_controller_smoke(app):
    controller = app["controller"]
    portfolio = controller.run_portfolio_backtest({
        "legs": [
            {"scheme_id": "mean_reversion", "weight": 1},
            {"scheme_id": "trend_momentum", "weight": 1},
        ],
        "bars": 60,
        "source": "synthetic",
    })
    assert portfolio["ok"] is True and len(portfolio["legs"]) == 2
    assert portfolio["portfolio"]["metrics"]["final_equity"] > 0

    events = [
        {"kind": "trade", "time": 1_700_000_100_000 + index * 300_000, "price": 100.0 + index * 0.2, "qty": 1.0, "side": "buy"}
        for index in range(20)
    ]
    replay = controller.run_event_replay({
        "scheme_id": "mean_reversion",
        "events": events,
        "symbol": "BTC-USDT-SWAP",
        "timeframe": "5m",
    })
    assert replay["ok"] is True and replay["event_count"] == 20
    assert replay["metrics"]["final_equity"] > 0
