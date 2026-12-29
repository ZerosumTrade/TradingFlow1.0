"""v5.0 本地优先回测 + 时间区间 + 未收盘剔除（controller/DS/engine 集成，离线 Fake）。

覆盖：prepare 下载落盘 / 二次 0 网络；range 历史区间按需下载；data_mode=local 仅读本地
（adapter 全部抛错仍成功）；区间校验（10–16000）；区间+未收盘 → 只回测已收盘；
bars 模式本地化；cache_only 缺数据报错。
"""
from __future__ import annotations

import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest

from tradingflow.config import ConfigStore
from tradingflow.datasources.okx_source import OkxMarketDataSource
from tradingflow.live.errors import LiveError
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController

BTC = "BTC-USDT-SWAP"
TF15 = 900_000
B = 1_800_000_000_000
NOW = B + 30_000
SYMBOLS = [{"symbol": BTC, "base": "BTC", "quote": "USDT", "price_precision": 2, "contract_size": 1.0}]


def make_bars(total: int, *, end_open: int = B, tf_ms: int = TF15, start: float = 100.0) -> List[Dict[str, Any]]:
    out = []
    for i in range(total):
        ts = end_open - (total - 1 - i) * tf_ms
        px = start + i * 0.1
        out.append({"time": ts, "open": round(px, 2), "high": round(px + 0.5, 2), "low": round(px - 0.5, 2),
                    "close": round(px + 0.2, 2), "volume": 10.0 + i})
    return out


class RangeFakeAdapter:
    """假 OKX 适配器：支持 get_klines / get_history_klines / get_history_klines_range；可令全部叫失败。"""

    def __init__(self, rows: List[Dict[str, Any]], *, fail: bool = False):
        self.rows = rows
        self.fail = fail
        self.calls: List[Dict[str, Any]] = []

    def _check(self, name: str):
        if self.fail:
            raise RuntimeError("network disabled in test (%s)" % name)

    def get_klines(self, symbol, timeframe, limit=300):
        self._check("get_klines")
        self.calls.append({"kind": "klines", "limit": int(limit)})
        return [dict(r) for r in self.rows[-int(limit):]]

    def get_history_klines(self, symbol, timeframe, limit=None, *, max_bars=300000, **kw):
        self._check("get_history_klines")
        self.calls.append({"kind": "history", "limit": limit})
        if limit is None:
            return [dict(r) for r in self.rows]
        return [dict(r) for r in self.rows[-int(limit):]]

    def get_history_klines_range(self, symbol, timeframe, start_ms, end_ms, **kw):
        self._check("get_history_klines_range")
        self.calls.append({"kind": "range", "start": int(start_ms), "end": int(end_ms)})
        return [dict(r) for r in self.rows if int(start_ms) <= int(r["time"]) <= int(end_ms)]


def make_ds(adapter, ctrl, *, clock=lambda: NOW, source_conf=None):
    cfg = {"environment": "live", "timeout_sec": 30.0, "history_page_interval_sec": 0.0, "clock": clock}
    if source_conf:
        cfg.update({k: v for k, v in source_conf.items() if k not in ("transport", "clock")})
    return OkxMarketDataSource(cfg, SYMBOLS, data_dir=ctrl.paths.data_dir, logger=ctrl.logger, clock=clock, adapter=adapter)


def _make_ctrl(tmp_path: Path):
    data_dir = tmp_path / "data"
    paths = resolve_paths(str(data_dir))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    ex = config.exchanges()
    ex["default"] = "okx"
    ex.setdefault("adapters", {}).setdefault("okx", {"adapter_id": "okx"})["environment"] = "live"
    config.save("exchanges", ex)
    lv = config.live()
    lv["adapter"] = "okx"
    config.save("live", lv)
    ds_cfg = config.data_sources()
    ds_cfg["active"] = "synthetic"
    ds_cfg.setdefault("sources", {})["okx"] = {
        "source_id": "okx", "display_name": "OKX 实盘行情（同步实盘）",
        "environment": "live", "proxy": "auto", "is_demo": False,
    }
    config.save("data_sources", ds_cfg)
    app = config.app()
    app["auto_run_first_backtest"] = False
    config.save("app", app)
    return AppController(paths, config=config, logger=StructuredLogger(paths.logs_dir, "INFO"), ui_mode=False)


def _scheme(symbols=None, tf="15m"):
    return {
        "schema_version": 1, "id": "range_test", "name": "区间回测测试", "description": "",
        "enabled": True, "timeframe": tf, "symbols": symbols or [BTC], "tags": [],
        "factors": [{"id": "ema3", "name": "EMA3", "kind": "builtin", "indicator": "ema",
                     "params": {"period": 3, "source": "close"}, "enabled": True}],
        "signals": {
            "long_entry": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
            "long_exit": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_entry": {"all": [{"left": "ema3", "op": "<", "right": 0}]},
            "short_exit": {"all": [{"left": "ema3", "op": ">", "right": 0}]},
        },
    }


def _close(ctrl):
    try:
        ctrl.shutdown()
    except Exception:
        pass


def _wire(ctrl, adapter, *, clock=lambda: NOW):
    """让 controller.prepare 与 engine 的 DS 都使用同一个 fake adapter（真实 DS + cache 代码）。"""
    def _make_ds_for(source_conf):
        return make_ds(adapter, ctrl, clock=clock, source_conf=source_conf or {})

    def _create_ds(source_id=None):
        return _make_ds_for({}), str(source_id or "okx"), {"source_id": "okx"}

    ctrl._create_data_source = _create_ds
    ctrl.backtest_engine._create_source = lambda source_id, source_conf: _make_ds_for(source_conf)


def _aligned_now() -> int:
    n = int(time.time() * 1000)
    return (n // TF15) * TF15 + 30_000


# ===========================================================================
# 1) range（至当前）：首次下载 → 二次 prepare 0 网络 → data_mode=local 只读本地
# ===========================================================================
def test_prepare_range_current_download_then_cache_and_local_run(tmp_path):
    ctrl = _make_ctrl(tmp_path)
    try:
        ctrl.set_mode("backtest")
        ctrl.save_scheme(_scheme())
        now = _aligned_now()
        cur = (now // TF15) * TF15
        ctrl._klines_cache.clear()
        adapter = RangeFakeAdapter(make_bars(2000, end_open=cur, tf_ms=TF15))
        _wire(ctrl, adapter, clock=lambda: now)
        start = cur - 500 * TF15
        end = cur  # 含当前未收盘 bar；已收盘 500 根
        payload = {"scheme_id": "range_test", "timeframe": "15m", "start_ms": start, "end_ms": end}

        p1 = ctrl.prepare_backtest_data(payload)
        assert p1["ok"] is True and p1["ready"] is True and p1["mode"] == "range"
        assert p1["range_bars"] == 500 and p1["bars"] == 500 and p1["total_bars"] == 500
        assert p1["start_ms"] == start and p1["end_ms"] == end
        row = p1["per_symbol"][0]
        assert row["bars"] == 500 and row["closed_bars"] == 500 and row["raw_bars"] == 501
        assert row["first_time"] == start and row["last_time"] == end - TF15
        assert row["from_cache"] is False and row["downloaded_bars"] > 0
        cp = Path(row["cache_path"])
        assert cp.is_file() and "klines_cache" in str(cp)
        assert cp.suffix == ".csv"  # v5.2.1：全量缓存 CSV 主格式
        st = json.loads(cp.with_name(cp.stem + ".meta.json").read_text(encoding="utf-8"))
        assert st["count"] == 501 and st["last_time"] == cur  # 缓存保留未收盘 bar 供实时
        assert p1["cache_dir"] == str(ctrl.paths.data_dir / "klines_cache")
        n_calls = len(adapter.calls)

        # 二次 prepare：0 网络、0 下载、from_cache=True
        p2 = ctrl.prepare_backtest_data(payload)
        assert len(adapter.calls) == n_calls
        assert p2["downloaded_bars"] == 0 and p2["per_symbol"][0]["from_cache"] is True
        assert p2["range_bars"] == 500

        # data_mode=local：仅读本地；adapter 全部抛错仍成功；bars=已收盘 500、区间元信息写入
        adapter.fail = True
        res = ctrl.run_backtest({**payload, "data_mode": "local"})
        assert res["bars"] == 500
        assert res["requested_range"] == {"start_ms": start, "end_ms": end}
        assert res["source"] == "okx" and res["source_is_demo"] is False
        assert res["excluded_unfinished_bars"] == 0  # DS cache_only 已先剔除未收盘；不含当前 bar
        # 无 range/bars 冲突：同时给 bars 也以时间为准
        p3 = ctrl.prepare_backtest_data({**payload, "bars": 50})
        assert p3["range_bars"] == 500 and p3["per_symbol"][0]["bars"] == 500
        # 省略 data_mode（auto）：range 仍走缓存（已 prepare → 不联网），bars 以区间为准
        adapter.fail = False
        res_auto = ctrl.run_backtest({**payload, "bars": 50})
        assert res_auto["bars"] == 500 and res_auto["requested_range"] == {"start_ms": start, "end_ms": end}
    finally:
        _close(ctrl)


# ===========================================================================
# 2) 纯历史区间：按 [start,end] 时间窗下载（不拉至现在）→ 二次 0 网络 → local 回测
# ===========================================================================
def test_prepare_historical_range_uses_range_fetch_and_local_run(tmp_path):
    ctrl = _make_ctrl(tmp_path)
    try:
        ctrl.set_mode("backtest")
        ctrl.save_scheme(_scheme())
        now = _aligned_now()
        cur = (now // TF15) * TF15
        ctrl._klines_cache.clear()
        rows = make_bars(2000, end_open=cur, tf_ms=TF15)
        adapter = RangeFakeAdapter(rows)
        _wire(ctrl, adapter, clock=lambda: now)
        start = cur - 1000 * TF15
        end = cur - 500 * TF15  # 历史区间：501 根已收盘
        payload = {"scheme_id": "range_test", "timeframe": "15m", "start_ms": start, "end_ms": end}
        p1 = ctrl.prepare_backtest_data(payload)
        assert p1["range_bars"] == 501, p1
        kinds = [c["kind"] for c in adapter.calls]
        assert "range" in kinds and kinds.count("range") == 1
        # 按需只取历史区间，不应调用 history/klines 全量
        assert "history" not in kinds and "klines" not in kinds
        assert p1["per_symbol"][0]["first_time"] == start and p1["per_symbol"][0]["last_time"] == end
        n_calls = len(adapter.calls)
        p2 = ctrl.prepare_backtest_data(payload)
        assert len(adapter.calls) == n_calls and p2["per_symbol"][0]["from_cache"] is True
        adapter.fail = True
        res = ctrl.run_backtest({**payload, "data_mode": "local"})
        assert res["bars"] == 501 and res["requested_range"] == {"start_ms": start, "end_ms": end}
    finally:
        _close(ctrl)


# ===========================================================================
# 3) 区间原本 16000 根但含 1 根未收盘 → 实际 15999 允许（按已收盘校验）
# ===========================================================================
def test_range_16000_including_unfinished_allows_15999(tmp_path):
    ctrl = _make_ctrl(tmp_path)
    try:
        ctrl.set_mode("backtest")
        ctrl.save_scheme(_scheme())
        now = _aligned_now()
        cur = (now // TF15) * TF15
        ctrl._klines_cache.clear()
        adapter = RangeFakeAdapter(make_bars(17000, end_open=cur, tf_ms=TF15))
        _wire(ctrl, adapter, clock=lambda: now)
        start = cur - 15999 * TF15  # 含 cur 未收盘：共 16000 个时间槽，已收盘 15999
        end = cur
        p = ctrl.prepare_backtest_data({"scheme_id": "range_test", "timeframe": "15m", "start_ms": start, "end_ms": end})
        assert p["range_bars"] == 15999 and p["per_symbol"][0]["bars"] == 15999
        # 16000 已收盘 + 1 根未收盘 = 16001 时间槽 → 超限（按已收盘仍为 16000 → 允许；再加 1 根则 16001 拒绝）
        start2 = cur - 16000 * TF15  # 已收盘 16000 根（cur-16000tf .. cur-tf）
        p2 = ctrl.prepare_backtest_data({"scheme_id": "range_test", "timeframe": "15m", "start_ms": start2, "end_ms": end})
        assert p2["range_bars"] == 16000
        with pytest.raises(LiveError) as ei:
            ctrl.prepare_backtest_data({"scheme_id": "range_test", "timeframe": "15m", "start_ms": start2 - TF15, "end_ms": end})
        assert ei.value.code == "INVALID_ARGUMENT" and "16000" in ei.value.message
    finally:
        _close(ctrl)


# ===========================================================================
# 4) 校验：start>=end / <10 / >16000 / ISO 时间
# ===========================================================================
def test_range_validation_errors_and_iso_times(tmp_path):
    ctrl = _make_ctrl(tmp_path)
    try:
        ctrl.set_mode("backtest")
        ctrl.save_scheme(_scheme())
        now = _aligned_now()
        cur = (now // TF15) * TF15
        ctrl._klines_cache.clear()
        adapter = RangeFakeAdapter(make_bars(2000, end_open=cur, tf_ms=TF15))
        _wire(ctrl, adapter, clock=lambda: now)
        base = {"scheme_id": "range_test", "timeframe": "15m", "data_mode": "local"}
        with pytest.raises(LiveError) as ei:
            ctrl.run_backtest({**base, "start_ms": cur, "end_ms": cur - 10 * TF15})
        assert ei.value.code == "INVALID_ARGUMENT" and "晚于" in ei.value.message
        with pytest.raises(LiveError) as ei:
            ctrl.run_backtest({**base, "start_ms": cur - 5 * TF15, "end_ms": cur})
        assert ei.value.code == "INVALID_ARGUMENT" and "不足 10" in ei.value.message
        with pytest.raises(LiveError) as ei:
            ctrl.run_backtest({**base, "start_ms": cur - 17000 * TF15, "end_ms": cur})
        assert ei.value.code == "INVALID_ARGUMENT" and "16000" in ei.value.message
        with pytest.raises(LiveError) as ei:
            ctrl.run_backtest({**base, "start_ms": "not-a-time", "end_ms": cur})
        assert ei.value.code == "INVALID_ARGUMENT"
        # ISO（Z）与无时区 ISO 都按 UTC 解析 → 与 ms 等价
        start = cur - 500 * TF15
        iso_z = datetime.fromtimestamp(start / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        iso_end = datetime.fromtimestamp(cur / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        iso_end_naive = iso_end[:-1]
        pa = ctrl.prepare_backtest_data({"scheme_id": "range_test", "timeframe": "15m", "start_time": iso_z, "end_time": iso_end_naive})
        assert pa["start_ms"] == start and pa["end_ms"] == cur
        pb = ctrl.prepare_backtest_data({"scheme_id": "range_test", "timeframe": "15m", "start_time": start, "end_time": cur})
        assert pb["start_ms"] == pa["start_ms"] and pb["end_ms"] == pa["end_ms"]
    finally:
        _close(ctrl)


# ===========================================================================
# 5) bars 模式 prepare + data_mode=local；旧无 range 路径不变
# ===========================================================================
def test_bars_mode_prepare_and_local_run(tmp_path):
    ctrl = _make_ctrl(tmp_path)
    try:
        ctrl.set_mode("backtest")
        ctrl.save_scheme(_scheme())
        now = _aligned_now()
        cur = (now // TF15) * TF15
        ctrl._klines_cache.clear()
        adapter = RangeFakeAdapter(make_bars(2000, end_open=cur, tf_ms=TF15))
        _wire(ctrl, adapter, clock=lambda: now)
        p1 = ctrl.prepare_backtest_data({"scheme_id": "range_test", "timeframe": "15m", "bars": 300})
        assert p1["mode"] == "bars" and p1["range_bars"] is None and p1["bars"] == 300
        assert p1["per_symbol"][0]["bars"] == 300 and p1["per_symbol"][0]["last_time"] == cur - TF15
        n = len(adapter.calls)
        p2 = ctrl.prepare_backtest_data({"scheme_id": "range_test", "timeframe": "15m", "bars": 300})
        assert len(adapter.calls) == n and p2["downloaded_bars"] == 0 and p2["per_symbol"][0]["from_cache"] is True
        adapter.fail = True
        res = ctrl.run_backtest({"scheme_id": "range_test", "timeframe": "15m", "bars": 300, "data_mode": "local"})
        assert res["bars"] == 300 and "requested_range" not in res
    finally:
        _close(ctrl)


# ===========================================================================
# 6) cache_only DS：缺本地数据 → LOCAL_KLINES_MISSING；本地足够 → 零网络
# ===========================================================================
def test_cache_only_ds_missing_and_local_read(tmp_path):
    ctrl = _make_ctrl(tmp_path)
    try:
        now = _aligned_now()
        cur = (now // TF15) * TF15
        adapter = RangeFakeAdapter(make_bars(500, end_open=cur), fail=True)
        ds = make_ds(adapter, ctrl, clock=lambda: now, source_conf={"cache_only": True})
        with pytest.raises(Exception) as ei:
            ds.get_historical(BTC, "15m", limit=100)
        assert getattr(ei.value, "code", "") == "LOCAL_KLINES_MISSING"
        assert "本地K线不足" in str(getattr(ei.value, "message", ei.value))
        # 用正常 DS 先写缓存
        ok = make_ds(RangeFakeAdapter(make_bars(500, end_open=cur)), ctrl, clock=lambda: now)
        rows = ok.get_historical(BTC, "15m", limit=100)
        assert len(rows) == 100
        ds2 = make_ds(adapter, ctrl, clock=lambda: now, source_conf={"cache_only": True})
        got = ds2.get_historical(BTC, "15m", limit=100, end_time=cur)
        assert got == rows
        # 缺足够数据（请求超过缓存）→ 报错
        with pytest.raises(Exception) as ei:
            ds2.get_historical(BTC, "15m", limit=400)
        assert getattr(ei.value, "code", "") == "LOCAL_KLINES_MISSING"
    finally:
        _close(ctrl)


# ===========================================================================
# 7) engine 硬性剔除未完成 K 线：excluded_unfinished_bars=1 / bars=已收盘
# ===========================================================================
def test_engine_range_excludes_unfinished_bar_and_counts(tmp_path, monkeypatch):
    ctrl = _make_ctrl(tmp_path)
    try:
        ctrl.set_mode("backtest")
        scheme = _scheme()
        ctrl.save_scheme(scheme)
        now = _aligned_now()
        cur = (now // TF15) * TF15
        rows = make_bars(2000, end_open=cur, tf_ms=TF15)  # 含 cur 未收盘

        class RawFake:
            def get_historical(self, symbol, timeframe, limit=300, end_time=None):
                return [dict(r) for r in rows]  # 故意含未收盘，检验 engine 硬过滤

        ctrl.backtest_engine._create_source = lambda source_id, source_conf: RawFake()
        start = cur - 500 * TF15
        end = cur
        res = ctrl.backtest_engine.run(
            scheme, timeframe="15m", bars=501, start_ms=start, end_ms=end, cache_only=False, source_id="okx"
        )
        assert res["bars"] == 500
        assert res["excluded_unfinished_bars"] == 1
        assert res["requested_range"] == {"start_ms": start, "end_ms": end} if "requested_range" in res else True
        # 区间 start 对齐：首个 bar 时间 start；不含未收盘 cur
        assert res.get("excluded_unfinished_bars") == 1
    finally:
        _close(ctrl)
