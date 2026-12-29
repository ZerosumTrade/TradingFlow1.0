"""v4.3：回测模式同步实盘 OKX 行情 + K 线「全部历史」（controller 层）。

真实 OKX 公共网络探针在 ``.tools/native/backend/okx_data``；这里用 Fake 数据源/适配器
覆盖默认源解析、图表与回测同源、all-history 路由、缓存与结果来源元数据，离线可跑。
"""
from __future__ import annotations

import copy
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest

from tradingflow.config import ConfigStore
from tradingflow.live.errors import LiveError
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import (
    ALL_HISTORY_MAX_BARS,
    ALL_KLINES_TTL_SEC,
    AppController,
)

OKX_BLOCK = {
    "source_id": "okx",
    "display_name": "OKX 实盘行情（同步实盘）",
    "environment": "live",
    "proxy": "auto",
    "is_demo": False,
}
TF_MS = 15 * 60 * 1000


def _rows(n: int = 140, base: int = 1_700_000_000_000) -> List[Dict[str, float]]:
    out: List[Dict[str, float]] = []
    price = 100.0
    for i in range(n):
        price += 0.25 + (0.4 if i % 3 else -0.2)
        t = base + i * TF_MS
        out.append(
            {
                "time": t,
                "open": round(price - 0.1, 4),
                "high": round(price + 0.5, 4),
                "low": round(price - 0.5, 4),
                "close": round(price, 4),
                "volume": 100.0 + (i % 7) * 10.0,
            }
        )
    return out


class FakeDs:
    """最小 KlineDataSource；is_demo=False（模拟 OKX 同步源）。"""

    source_id = "okx"
    display_name = "OKX 实盘行情（同步实盘）"
    is_demo = False

    def __init__(self, n: int = 140) -> None:
        self.rows = _rows(n)
        self.calls: List[Dict[str, Any]] = []
        self.closed = False

    def get_realtime(self, symbol: str, timeframe: str, limit: Any = 100) -> List[Dict[str, float]]:
        self.calls.append({"kind": "realtime", "symbol": symbol, "timeframe": timeframe, "limit": limit})
        if isinstance(limit, str) or limit is None or (isinstance(limit, int) and limit <= 0):
            return [dict(r) for r in self.rows]
        return [dict(r) for r in self.rows[-int(limit):]]

    def get_historical(self, symbol: str, timeframe: str, limit: Any = 300, end_time: Any = None) -> List[Dict[str, float]]:
        self.calls.append({"kind": "historical", "symbol": symbol, "timeframe": timeframe, "limit": limit})
        if isinstance(limit, str) or limit is None or (isinstance(limit, int) and limit <= 0):
            return [dict(r) for r in self.rows]
        return [dict(r) for r in self.rows[-int(limit):]]

    def close(self) -> None:
        self.closed = True


class FakeLiveAdapter:
    adapter_id = "okx"
    display_name = "OKX 永续合约"
    is_simulated = False

    def __init__(self) -> None:
        self.rows = _rows(160)
        self.klines_calls: List[Any] = []
        self.history_calls: List[Dict[str, Any]] = []

    def get_klines(self, symbol: str, timeframe: str, limit: int = 300) -> List[Dict[str, float]]:
        self.klines_calls.append(limit)
        return [dict(r) for r in self.rows[-int(limit):]]

    def get_history_klines(self, symbol: str, timeframe: str, limit: Any = None, *, max_bars: int = 300000, **kw: Any) -> List[Dict[str, float]]:
        self.history_calls.append({"symbol": symbol, "timeframe": timeframe, "limit": limit, "max_bars": max_bars})
        return [dict(r) for r in self.rows]


def _make_ctrl(tmp_path: Path, *, adapter: str = "okx", active: str = "synthetic"):
    data_dir = tmp_path / "data"
    paths = resolve_paths(str(data_dir))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    ex = config.exchanges()
    ex["default"] = adapter
    ex.setdefault("adapters", {}).setdefault("okx", {"adapter_id": "okx"})["environment"] = "live"
    config.save("exchanges", ex)
    lv = config.live()
    lv["adapter"] = adapter
    config.save("live", lv)
    ds_cfg = config.data_sources()
    ds_cfg["active"] = active
    ds_cfg.setdefault("sources", {})["okx"] = copy.deepcopy(OKX_BLOCK)
    config.save("data_sources", ds_cfg)
    app = config.app()
    app["auto_run_first_backtest"] = False
    config.save("app", app)
    logger = StructuredLogger(paths.logs_dir, "INFO")
    ctrl = AppController(paths, config=config, logger=logger, ui_mode=False)
    return ctrl, paths, config


def _scheme() -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "id": "live_sync_test",
        "name": "实盘同步测试",
        "description": "",
        "enabled": True,
        "timeframe": "15m",
        "symbols": ["BTC-USDT-SWAP"],
        "tags": [],
        "factors": [
            {"id": "ema3", "name": "EMA3", "kind": "builtin", "indicator": "ema", "params": {"period": 3, "source": "close"}, "enabled": True},
        ],
        "signals": {
            "long_entry": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
            "long_exit": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_entry": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_exit": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
        },
    }


def _patch_ds(ctrl: AppController, monkeypatch: pytest.MonkeyPatch, fake: FakeDs) -> List[Dict[str, Any]]:
    captured: List[Dict[str, Any]] = []

    def _create(source_id=None):
        captured.append({"source": source_id})
        return fake, str(source_id or "synthetic"), {"source_id": str(source_id or "synthetic")}

    monkeypatch.setattr(ctrl, "_create_data_source", _create)
    return captured


def _close(ctrl: AppController) -> None:
    try:
        ctrl.shutdown()
    except Exception:
        pass


def test_okx_live_adapter_auto_sync_is_default(tmp_path):
    ctrl, _, config = _make_ctrl(tmp_path, adapter="okx", active="synthetic")
    try:
        st = ctrl.get_backtest_source()
        assert st["ok"] is True and st["source"] == "okx" and st["live_sync"] is True
        assert st["is_demo"] is False and st["auto"] is True and st["reason"] == "live_sync_okx"
        assert st["display_name"] == "OKX 实盘行情（同步实盘）"
        ids = [o["id"] for o in st["options"]]
        assert "okx" in ids and "synthetic" in ids
        # 用户配置的 backtest.source 可为显式指定，auto 恢复
        saved = ctrl.set_backtest_source({"source": "synthetic"})
        assert saved["source"] == "synthetic" and saved["is_demo"] is True and saved["auto"] is False
        assert config.backtest()["source"] == "synthetic"
        assert ctrl.get_backtest_source()["reason"] == "explicit"
        restored = ctrl.set_backtest_source({"source": "auto"})
        assert restored["source"] == "okx" and restored["auto"] is True
        assert config.backtest()["source"] is None
        with pytest.raises(LiveError) as ei:
            ctrl.set_backtest_source({"source": "no_such_source"})
        assert ei.value.code == "INVALID_SOURCE"
    finally:
        _close(ctrl)


def test_non_okx_adapter_falls_back_to_active_source(tmp_path):
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="paper", active="synthetic")
    try:
        st = ctrl.get_backtest_source()
        assert st["source"] == "synthetic" and st["is_demo"] is True
        assert st["live_sync"] is False and st["auto"] is True
    finally:
        _close(ctrl)


def test_backtest_chart_klines_route_to_okx_by_default(tmp_path, monkeypatch):
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="okx", active="synthetic")
    try:
        ctrl.set_mode("backtest")
        fake = FakeDs(140)
        captured = _patch_ds(ctrl, monkeypatch, fake)
        payload = ctrl.get_klines("BTC-USDT-SWAP", "15m", 30)
        assert captured and captured[-1]["source"] == "okx"
        assert payload["source"]["id"] == "okx" and payload["source"]["is_demo"] is False
        assert payload["source_is_demo"] is False and payload["mode"] == "backtest"
        assert len(payload["klines"]) == 30 and payload["limit"] == 30
        assert fake.calls and fake.calls[-1]["kind"] == "realtime" and fake.calls[-1]["limit"] == 30
        assert fake.closed is True
        # 显式指定 synthetic 时，图表与回测同源地走 synthetic
        ctrl.set_backtest_source({"source": "synthetic"})
        payload2 = ctrl.get_klines("BTC-USDT-SWAP", "15m", 30)
        assert captured[-1]["source"] == "synthetic"
        assert payload2["source"]["id"] == "synthetic"  # 路由到 synthetic，来源 id 随数据源
    finally:
        _close(ctrl)


def test_backtest_run_uses_okx_sync_and_result_metadata(tmp_path, monkeypatch):
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="okx", active="synthetic")
    try:
        ctrl.set_mode("backtest")
        scheme = _scheme()
        ctrl.save_scheme(scheme)
        fake = FakeDs(160)
        captured: List[Dict[str, Any]] = []

        def _fake_create(source_id: str, source_conf: Dict[str, Any]):
            captured.append({"source": source_id, "conf": source_conf})
            return fake

        monkeypatch.setattr(ctrl.backtest_engine, "_create_source", _fake_create)
        result = ctrl.run_backtest({"scheme_id": "live_sync_test", "timeframe": "15m", "bars": 80})
        assert captured and captured[-1]["source"] == "okx"
        assert result["source"] == "okx" and result["source_is_demo"] is False
        assert result["source_display_name"] == "OKX 实盘行情（同步实盘）"
        assert result["bars"] == 80
        assert fake.calls and fake.calls[-1]["kind"] == "historical" and fake.calls[-1]["limit"] == 80
        # 同一结果写入历史，latest 读回仍带来源展示名
        latest = ctrl.latest_result("live_sync_test")["result"]
        assert latest["source"] == "okx" and latest["source_display_name"] == "OKX 实盘行情（同步实盘）"
    finally:
        _close(ctrl)


def test_all_history_route_backtest_and_cache(tmp_path, monkeypatch):
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="okx", active="synthetic")
    try:
        ctrl.set_mode("backtest")
        fake = FakeDs(180)
        captured = _patch_ds(ctrl, monkeypatch, fake)
        payload = ctrl.get_klines("BTC-USDT-SWAP", "15m", "all")
        assert captured[-1]["source"] == "okx"
        assert payload["all_history"] is True and payload["limit"] == 180
        assert payload["bars_requested"] == ALL_HISTORY_MAX_BARS
        assert fake.calls[-1]["limit"] == ALL_HISTORY_MAX_BARS
        assert payload["source"]["id"] == "okx"
        # 二次请求命中 all-history 缓存（TTL 300s），不再拉取
        calls_before = len(fake.calls)
        payload2 = ctrl.get_klines("BTC-USDT-SWAP", "15m", "all")
        assert len(fake.calls) == calls_before and len(payload2["klines"]) == 180
        assert ALL_KLINES_TTL_SEC >= 60
        # "ALL" 同样按全部历史；普通大 limit（1500）允许并保持 all_history False
        payload3 = ctrl.get_klines("BTC-USDT-SWAP", "15m", "ALL")
        assert payload3["all_history"] is True and len(fake.calls) == calls_before
        p1500 = ctrl.get_klines("BTC-USDT-SWAP", "15m", 1500)
        assert p1500["all_history"] is False and p1500["limit"] == 1500
        assert fake.calls[-1]["limit"] == 1500
        # 超上限拒绝
        with pytest.raises(LiveError) as ei:
            ctrl.get_klines("BTC-USDT-SWAP", "15m", ALL_HISTORY_MAX_BARS + 1)
        assert ei.value.code == "INVALID_ARGUMENT"
    finally:
        _close(ctrl)


def test_all_history_live_okx_uses_adapter_history(tmp_path):
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="okx", active="synthetic")
    try:
        adapter = FakeLiveAdapter()
        current_bar = (int(time.time() * 1000) // TF_MS) * TF_MS
        adapter.rows = _rows(160, base=current_bar - 159 * TF_MS)
        ctrl.mode = "live"
        ctrl.engine = type("E", (), {"adapter": adapter})()
        payload = ctrl.get_klines("BTC-USDT-SWAP", "15m", "all")
        assert payload["all_history"] is True and payload["limit"] == 160
        assert payload["source"]["id"] == "okx" and payload["source_is_demo"] is False
        assert adapter.history_calls and adapter.history_calls[-1]["max_bars"] == ALL_HISTORY_MAX_BARS
        assert adapter.klines_calls == []
        # live 本地优先：普通请求不再同步 get_klines(40)；后台仅做 gap+2 近期增量。
        p2 = ctrl.get_klines("BTC-USDT-SWAP", "15m", 40)
        assert p2["all_history"] is False and len(p2["klines"]) == 40
        assert 40 not in adapter.klines_calls
        ctrl.wait_live_refresh(2.0)
        assert len(adapter.history_calls) == 1
        assert adapter.klines_calls == [2]
    finally:
        ctrl.engine = None
        _close(ctrl)


def test_all_history_non_okx_source_capped(tmp_path, monkeypatch):
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="paper", active="synthetic")
    try:
        ctrl.set_mode("backtest")
        ctrl.set_backtest_source({"source": "synthetic"})
        fake = FakeDs(20)
        _patch_ds(ctrl, monkeypatch, fake)
        payload = ctrl.get_klines("BTC-USDT-SWAP", "15m", "all")
        assert payload["all_history"] is True
        assert fake.calls[-1]["limit"] == 10_000
        assert len(payload["klines"]) == 20
    finally:
        _close(ctrl)


def test_backtest_bars_16000_accepted_and_16001_rejected(tmp_path, monkeypatch):
    """v4.4：回测范围提升到 16000 根；16001 仍被拒绝。"""
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="okx", active="synthetic")
    try:
        ctrl.set_mode("backtest")
        scheme = _scheme()
        ctrl.save_scheme(scheme)
        fake = FakeDs(16000)
        captured: List[Dict[str, Any]] = []

        def _fake_create(source_id: str, source_conf: Dict[str, Any]):
            captured.append({"source": source_id})
            return fake

        monkeypatch.setattr(ctrl.backtest_engine, "_create_source", _fake_create)
        t0 = time.time()
        result = ctrl.run_backtest({"scheme_id": "live_sync_test", "timeframe": "15m", "bars": 16000})
        elapsed = time.time() - t0
        assert result["bars"] == 16000 and result["source"] == "okx"
        assert fake.calls and fake.calls[-1]["kind"] == "historical" and fake.calls[-1]["limit"] == 16000
        assert len(result["trades"]) >= 1
        assert elapsed < 60.0
        with pytest.raises(LiveError) as ei:
            ctrl.run_backtest({"scheme_id": "live_sync_test", "timeframe": "15m", "bars": 16001})
        assert ei.value.code == "INVALID_ARGUMENT"
    finally:
        _close(ctrl)


def test_backtest_history_cache_reuses_klines(tmp_path, monkeypatch):
    """v4.5：同源/同标的/同周期/同根数的重复回测复用行情缓存，不重复取数。"""
    ctrl, _, _ = _make_ctrl(tmp_path, adapter="okx", active="synthetic")
    try:
        ctrl.set_mode("backtest")
        ctrl.save_scheme(_scheme())
        fake = FakeDs(1500)
        calls = []

        def _fake_create(source_id: str, source_conf: Dict[str, Any]):
            calls.append(source_id)
            return fake

        monkeypatch.setattr(ctrl.backtest_engine, "_create_source", _fake_create)
        r1 = ctrl.run_backtest({"scheme_id": "live_sync_test", "timeframe": "15m", "bars": 1500})
        fetches_after_first = len(fake.calls)
        assert fetches_after_first == 1 and r1["bars"] == 1500
        r2 = ctrl.run_backtest({"scheme_id": "live_sync_test", "timeframe": "15m", "bars": 1500})
        # 只创建一次数据源（BacktestEngine 每次 run 会创建并 close），但 get_historical 不再调用
        assert len(fake.calls) == fetches_after_first
        assert r2["bars"] == 1500 and len(r2["trades"]) == len(r1["trades"])
        assert r2["result_id"] != r1["result_id"]
        # 不同 bars 不复用旧缓存（缓存 key 含 bars）
        ctrl.run_backtest({"scheme_id": "live_sync_test", "timeframe": "15m", "bars": 1200})
        assert len(fake.calls) == fetches_after_first + 1
    finally:
        _close(ctrl)
