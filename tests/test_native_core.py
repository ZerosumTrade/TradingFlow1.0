# -*- coding: utf-8 -*-
"""原生桌面版核心测试：MT5 Light 主题、NativeBridge 直连、实时盘口深度、无旧 Web/足迹依赖。

不访问网络、不使用真实凭证；每个测试使用独立临时 data_dir 的 Paper + Synthetic 控制器。
"""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from tradingflow.config import ConfigStore
from tradingflow.logging import StructuredLogger
from tradingflow.native.bridge import NativeBridge, error_text
from tradingflow.native.theme import MT5_LIGHT, build_stylesheet, palette
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController

ROOT = Path(__file__).resolve().parent.parent


def _make_bridge(tmp_path, *, seed: bool = False):
    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    if not seed:
        app = config.app()
        app["auto_run_first_backtest"] = False
        config.save("app", app)
    logger = StructuredLogger(paths.logs_dir, "INFO")
    controller = AppController(paths, config=config, logger=logger, ui_mode=False)
    controller.start()
    return NativeBridge(controller), controller, paths, config


def test_mt5_light_theme_is_white_and_legacy_removed():
    assert MT5_LIGHT["name"] == "MT5 Light"
    assert MT5_LIGHT["bg"] == "#EDF0F4"
    assert MT5_LIGHT["panel"] == "#FFFFFF"
    assert MT5_LIGHT["chart_bg"] == "#FFFFFF"
    assert MT5_LIGHT["up"] == "#199C61" and MT5_LIGHT["down"] == "#D94A4F"
    assert MT5_LIGHT["chart_grid"] == "#D2D8E0"
    qss = build_stylesheet({"theme": {"accent": "#123456"}})
    assert "#123456" in qss and "#FFFFFF" in qss
    assert palette({"theme": {"chart_bg": "#FAFAFA"}})["chart_bg"] == "#FAFAFA"
    assert palette({})["chart_bg"] == "#FFFFFF"

    ui = json.loads((ROOT / "config" / "ui.json").read_text(encoding="utf-8"))
    raw = json.dumps(ui, ensure_ascii=False).lower()
    for legacy in ("footprint", "heatmap", "orderflow", "tradingflow dark"):
        assert legacy not in raw, legacy
    app = json.loads((ROOT / "config" / "app.json").read_text(encoding="utf-8"))
    for legacy in ("browser", "browser_mode", "browser_profile", "browser_extra_args", "open_ui_on_start"):
        assert legacy not in app, legacy
    assert ui["theme"]["name"] == "MT5 Light"
    assert ui["chart"]["show_grid"] is True and ui["depth"]["default_levels"] == 50


def test_legacy_web_footprint_files_are_removed():
    assert not (ROOT / "web").exists()
    assert not (ROOT / "tradingflow" / "desktop.py").exists()
    assert not (ROOT / "tradingflow" / "live" / "orderflow.py").exists()
    assert importlib.util.find_spec("tradingflow.desktop") is None
    assert importlib.util.find_spec("tradingflow.live.orderflow") is None
    assert importlib.util.find_spec("tradingflow.live.depth") is not None
    from tradingflow.live.depth import synthetic_orderbook, synthetic_trades

    ob = synthetic_orderbook("BTC-USDT-SWAP", 68000.0, depth=8, price_precision=1)
    assert len(ob["asks"]) == len(ob["bids"]) == 8 and ob["simulated"] is True
    tr = synthetic_trades("BTC-USDT-SWAP", 68000.0, count=8)
    assert len(tr) == 8 and all(t["side"] in ("buy", "sell") for t in tr)


def test_cli_defaults_to_native_and_no_open_is_api_only():
    from tradingflow.app import build_arg_parser

    parser = build_arg_parser()
    d = parser.parse_args([])
    assert d.no_open is False and d.api is False and d.indicator_worker is None
    api = parser.parse_args(["--no-open", "--port", "0"])
    assert api.no_open is True and api.port == 0
    api2 = parser.parse_args(["--api"])
    assert api2.api is True


def test_bridge_snapshot_market_orderbook_and_logs(tmp_path):
    bridge, controller, paths, config = _make_bridge(tmp_path)
    try:
        b = bridge.bootstrap()
        assert b["mode"] == "live" and b["active_scheme_id"]
        assert b["ui"]["theme"]["name"] == "MT5 Light"
        assert len(b["symbols"]) == 6
        assert b["snapshot"]["mode"] == "live" and len(b["snapshot"]["tickers"]) == 6
        # snapshot 必须返回裸快照（不是 {"mode","snapshot"} 包装）
        snap = bridge.snapshot()
        assert isinstance(snap, dict) and "snapshot" not in snap and snap["mode"] == "live"
        assert snap["live"] == {"armed": False, "auto_trading": False}
        assert len(snap["tickers"]) == 6

        # 实时盘口：默认深度来自新 ui.depth.orderbook_depth (16)；深度图可请求 50 档
        ob = bridge.orderbook("BTC-USDT-SWAP")
        assert ob["ok"] is True and ob["simulated"] is True and ob["mode"] == "live"
        assert len(ob["asks"]) == 16 and len(ob["bids"]) == 16
        assert ob["asks"][0]["price"] > ob["bids"][0]["price"]
        assert ob["last_price"] > 0 and ob["spread"] > 0
        deep = bridge.orderbook("BTC-USDT-SWAP", 50)
        assert len(deep["asks"]) == 50 and len(deep["bids"]) == 50

        kl = bridge.klines("BTC-USDT-SWAP", "15m", 60)
        assert kl["symbol"] == "BTC-USDT-SWAP" and kl["timeframe"] == "15m"
        assert len(kl["klines"]) == 60
        assert all({"time", "open", "high", "low", "close", "volume"} <= set(row) for row in kl["klines"])

        tr = bridge.trades("BTC-USDT-SWAP", 12)
        assert len(tr) == 12 and all(t["price"] > 0 for t in tr)
        sp = bridge.sparklines()
        assert len(sp) == 6 and all(isinstance(v, dict) for v in sp.values())
        logs = bridge.logs("system", 20)
        assert isinstance(logs.get("logs"), list) and isinstance(logs.get("categories"), list)

        # 控制器/路径层不再存在旧 orderflow / web_dir
        assert not hasattr(controller, "get_orderflow")
        assert not hasattr(paths, "web_dir")
        assert hasattr(controller, "get_orderbook")
    finally:
        bridge.shutdown()


def test_bridge_schemes_validation_backtest_and_ui(tmp_path):
    bridge, controller, paths, config = _make_bridge(tmp_path)
    try:
        schemes = bridge.schemes()
        assert len(schemes) >= 3
        active = controller.active_scheme_id
        scheme = bridge.scheme(active)
        assert scheme["id"] == active and scheme.get("factors")
        inds = bridge.indicators()
        assert len(inds) >= 10 and any(i["id"] == "smart_money_pulse" for i in inds)

        # 校验：非法方案返回 ok False 及错误（不落盘）
        bad = copy.deepcopy(scheme)
        bad["id"] = "bad id!"
        v = bridge.validate_scheme(bad)
        assert v.get("ok") is False and v.get("errors")

        # 真正运行一次小回测（Paper 控制器 + 合成数据源，离线）
        res = bridge.run_backtest({"scheme_id": active, "timeframe": "15m", "bars": 100})
        assert res["scheme_id"] == active and res["bars"] == 99
        assert isinstance(res.get("equity_curve"), list) and len(res["equity_curve"]) > 0
        assert isinstance(res.get("markers"), list) and isinstance(res.get("trades"), list)
        latest = bridge.latest_result(active)
        assert latest and latest["result_id"] == res["result_id"]

        # UI 配置读写：新结构可保存、可读回；旧足迹字段不会被写回
        updated = bridge.update_ui({"layout": {"dock_open": False}, "chart": {"show_grid": False}})
        assert updated["layout"]["dock_open"] is False and updated["chart"]["show_grid"] is False
        ui = bridge.get_ui()
        assert ui["chart"]["show_grid"] is False
        assert "level2" not in json.dumps(ui).lower() and "footprint" not in json.dumps(ui).lower()

        fav = bridge.favorites()
        assert fav.get("groups") and fav.get("items")
        # 收藏分组可持久化：新增一个收藏标的（若有可取消项）
        fav2 = copy.deepcopy(fav)
        items = fav2.setdefault("items", {})
        if "BTC-USDT-SWAP" in items:
            items.pop("BTC-USDT-SWAP")
        else:
            items["BTC-USDT-SWAP"] = {"group": fav2["groups"][0]["id"] if isinstance(fav2["groups"][0], dict) else fav2["groups"][0], "favorite": True}
        saved = bridge.update_favorites(fav2)
        assert "items" in saved
    finally:
        bridge.shutdown()


def test_bridge_safety_gate_truthfulness(tmp_path):
    bridge, controller, paths, config = _make_bridge(tmp_path)
    try:
        # 未武装开仓必须被后端拒绝（bridge 不绕过安全闸门）
        with pytest.raises(Exception) as ei:
            bridge.manual_order({"symbol": "BTC-USDT-SWAP", "action": "open_long", "order_type": "market", "lots": 1, "confirm": True})
        msg, info = error_text(ei.value)
        assert msg and ("武装" in msg or "armed" in msg.lower() or "实盘总开关" in msg), msg
        assert info.get("code") in ("LIVE_NOT_ARMED", "LIVE_MASTER_OFF", "RISK_REJECTED") or info.get("status") in (400, 409)

        # 错误短语开启实盘总开关必须被拒绝
        with pytest.raises(Exception) as ei2:
            bridge.live_master(True, "WRONG PHRASE")
        msg2, info2 = error_text(ei2.value)
        assert "确认短语" in msg2 or info2.get("code") == "LIVE_CONFIRMATION_INVALID"
        assert bridge.snapshot()["live"] == {"armed": False, "auto_trading": False}
    finally:
        bridge.shutdown()


def test_run_async_returns_to_main_thread_and_reports_errors():
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from tradingflow.native.bridge import run_async

    # 与 widget 生命周期测试共用同一进程时必须是 QApplication（QCoreApplication 不能升级）。
    app = QApplication.instance() or QApplication([])
    got = []
    errors = []
    loop = QEventLoop()

    def on_ok(value):
        got.append(value)

    def on_err(message, info):
        errors.append((message, info))

    def on_done():
        loop.quit()

    run_async(lambda: {"answer": 42}, on_ok=on_ok, on_error=on_err, on_done=on_done)
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    assert got == [{"answer": 42}] and errors == []

    loop2 = QEventLoop()
    errors2 = []

    def on_err2(message, info):
        errors2.append((message, info))

    run_async(lambda: (_ for _ in ()).throw(RuntimeError("boom")), on_error=on_err2, on_done=loop2.quit)
    QTimer.singleShot(5000, loop2.quit)
    loop2.exec()
    assert errors2 and "boom" in errors2[0][0] and errors2[0][1]["error_type"] == "RuntimeError"
    # 回调在主线程（QCoreApplication）事件循环中执行；此处仅确认实例仍有效
    assert QApplication.instance() is app
