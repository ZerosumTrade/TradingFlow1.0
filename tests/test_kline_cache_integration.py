"""v5.0 历史 K 线本地缓存：DS / controller 集成（时间戳增量、命中、all、损坏回退）。

离线：使用计数 FakeAdapter / FakeLiveAdapter；无真实网络、无真实凭证。
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

from tradingflow.config import ConfigStore
from tradingflow.datasources.okx_source import ALL_HISTORY_MAX_BARS, OkxMarketDataSource
from tradingflow.klines_cache import KlineCacheStore
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services.controller import AppController

BTC = "BTC-USDT-SWAP"
TF15 = 900_000
B = 1_800_000_000_000  # 15m 对齐
NOW = B + 30_000  # 当前 bar（B）尚未收盘
SYMBOLS = [{"symbol": BTC, "base": "BTC", "quote": "USDT", "price_precision": 2, "contract_size": 1.0}]


class CountingAdapter:
    """记录 get_history_klines / get_klines 调用的假 OKX 适配器（含未收盘末根）。"""

    def __init__(self, rows: List[Dict[str, Any]]):
        self.rows = rows
        self.history_calls: List[Dict[str, Any]] = []
        self.klines_calls: List[int] = []

    def get_klines(self, symbol: str, timeframe: str, limit: int = 300) -> List[Dict[str, Any]]:
        self.klines_calls.append(int(limit))
        return [dict(r) for r in self.rows[-int(limit):]]

    def get_history_klines(self, symbol: str, timeframe: str, limit: Any = None, *, max_bars: int = 300000, **kw: Any) -> List[Dict[str, Any]]:
        self.history_calls.append({"limit": limit, "max_bars": max_bars})
        if limit is None:
            return [dict(r) for r in self.rows]
        return [dict(r) for r in self.rows[-int(limit):]]


def make_bars(total: int, *, end_open: int = B, tf_ms: int = TF15, start: float = 100.0) -> List[Dict[str, Any]]:
    out = []
    for i in range(total):
        ts = end_open - (total - 1 - i) * tf_ms
        px = start + i * 0.1
        out.append({"time": ts, "open": round(px, 2), "high": round(px + 0.5, 2), "low": round(px - 0.5, 2),
                    "close": round(px + 0.2, 2), "volume": 10.0 + i})
    return out


class CapLogger:
    def __init__(self):
        self.rows = []

    def warning(self, category, message, data=None):
        self.rows.append((category, message, data))


def make_ds(adapter: Any, data_dir: Any, clock=lambda: NOW, extra: Any = None, logger: Any = None):
    cfg = {"environment": "demo", "timeout_sec": 3.0, "history_page_interval_sec": 0.0, "clock": clock}
    if extra:
        cfg.update(extra)
    return OkxMarketDataSource(cfg, SYMBOLS, data_dir=data_dir, logger=logger, clock=clock, adapter=adapter)


def state(path: Path) -> Dict[str, Any]:
    """读取 JSON 元数据（v5.2.1：全量 CSV 的 meta 文件；旧 JSON fixture 仍可读）。"""
    return json.loads(path.read_text(encoding="utf-8"))


def cache_meta(ctrl_or_data_dir: Any, tf: str = "15m") -> Dict[str, Any]:
    """读取全量缓存 meta（CSV 主格式的 .meta.json；位于 klines_cache/okx/<symbol>/<tf>.meta.json）。"""
    data_dir = Path(ctrl_or_data_dir)
    return state(data_dir / "klines_cache" / "okx" / BTC / ("%s.meta.json" % tf))


# ===========================================================================
# 1) 冷启动 → 二次命中（有限 limit / 16k）
# ===========================================================================
def test_cold_then_warm_cache_zero_network_1500(tmp_path):
    data_dir = tmp_path / "data"
    rows = make_bars(2000)
    a1 = CountingAdapter(rows)
    ds1 = make_ds(a1, data_dir)
    first = ds1.get_historical(BTC, "15m", limit=1500)
    assert len(first) == 1500 and first[-1]["time"] == B - TF15  # 已收盘，不含未收盘 B
    assert len(a1.history_calls) == 1 and a1.history_calls[0]["limit"] == 1501
    p = data_dir / "klines_cache" / "okx" / BTC / "15m.csv"
    assert p.is_file() and p.read_text(encoding="utf-8").splitlines()[0] == "time,open,high,low,close,volume"
    assert not (data_dir / "klines_cache" / "okx" / BTC / "15m.json").exists()  # 新写不生成旧 JSON
    st = cache_meta(data_dir)
    assert st["schema_version"] == 1 and st["source"] == "okx" and st["timeframe"] == "15m"
    assert st["format"] == "csv" and st["csv_bytes"] == p.stat().st_size
    assert st["count"] == 1501 and st["last_time"] == B and st["last_sync_ms"] == NOW
    assert st["history_complete"] is False
    ds1.close()

    # 新 DS / 新 adapter，同一 data_dir + 同一时钟 → 完全命中本地，零请求
    a2 = CountingAdapter(rows)
    ds2 = make_ds(a2, data_dir)
    second = ds2.get_historical(BTC, "15m", limit=1500)
    assert second == first
    assert a2.history_calls == [] and a2.klines_calls == []
    # realtime 也直接切片缓存（含未收盘 B）
    rt = ds2.get_realtime(BTC, "15m", limit=100)
    assert len(rt) == 100 and rt[-1]["time"] == B
    assert a2.history_calls == [] and a2.klines_calls == []
    ds2.close()


def test_16k_second_read_zero_calls_and_cache_file(tmp_path):
    data_dir = tmp_path / "data"
    rows = make_bars(17000)
    a1 = CountingAdapter(rows)
    ds1 = make_ds(a1, data_dir)
    first = ds1.get_historical(BTC, "15m", limit=16000)
    assert len(first) == 16000 and first[-1]["time"] == B - TF15
    assert len(a1.history_calls) == 1 and a1.history_calls[0]["limit"] == 16001
    ds1.close()
    p = data_dir / "klines_cache" / "okx" / BTC / "15m.csv"
    assert p.is_file()
    st = cache_meta(data_dir)
    assert st["count"] == 16001 and st["last_time"] == B
    a2 = CountingAdapter(rows)
    ds2 = make_ds(a2, data_dir)
    t0 = time.perf_counter()
    second = ds2.get_historical(BTC, "15m", limit=16000)
    load_ms = (time.perf_counter() - t0) * 1000.0
    assert second == first
    assert a2.history_calls == [] and a2.klines_calls == []
    assert load_ms < 2000, load_ms  # 缓存热路径目标 <2s
    ds2.close()


# ===========================================================================
# 2) 缓存旧了：只拉近期（1 次）→ 覆盖未收盘 bar / 追加新 bar
# ===========================================================================
def test_stale_cache_fetches_recent_only_and_overrides_unclosed(tmp_path):
    data_dir = tmp_path / "data"
    now = [NOW]
    rows = make_bars(2000)
    a1 = CountingAdapter(rows)
    ds1 = make_ds(a1, data_dir, clock=lambda: now[0])
    first = ds1.get_historical(BTC, "15m", limit=1500)
    assert len(first) == 1500
    ds1.close()

    # 时间推进 2 个 15m：原未收盘 B 已收盘（close 更新为 999.0），新增 B+tf、B+2tf（未收盘）
    now[0] = NOW + 2 * TF15
    rows2 = make_bars(2002, end_open=B + 2 * TF15)
    rows2[-3]["close"] = 999.0  # 原 B 的最终收盘（应覆盖旧缓存里的未收盘值）
    a2 = CountingAdapter(rows2)
    ds2 = make_ds(a2, data_dir, clock=lambda: now[0])
    second = ds2.get_historical(BTC, "15m", limit=1500)
    # 仅 1 次近期请求（gap=2 → 4 根），绝不重跑 1501 分页
    assert len(a2.history_calls) == 1 and a2.history_calls[0]["limit"] <= 5
    assert a2.klines_calls == []
    assert len(second) == 1500 and second[-1]["time"] == B + TF15  # 新近已收盘；B+2tf 未收盘被剔除
    assert next(b for b in second if b["time"] == B)["close"] == 999.0  # 同时间戳覆盖（未收盘 bar 更新）
    assert second[0]["time"] == B + TF15 - 1499 * TF15
    st = cache_meta(data_dir)
    assert st["count"] == 1503 and st["last_time"] == B + 2 * TF15 and st["last_sync_ms"] == now[0]
    # realtime：新增未收盘 bar 已追加
    rt = ds2.get_realtime(BTC, "15m", limit=10)
    assert rt[-1]["time"] == B + 2 * TF15 and len(rt) == 10
    assert len(a2.history_calls) == 1  # 仍 fresh，零新增请求
    ds2.close()


def test_freshness_expiry_without_new_bar_triggers_one_small_sync(tmp_path):
    data_dir = tmp_path / "data"
    now = [NOW]
    a1 = CountingAdapter(make_bars(800))
    ds1 = make_ds(a1, data_dir, clock=lambda: now[0])
    ds1.get_realtime(BTC, "15m", limit=50)
    ds1.close()
    # 同一 bar 内但 sync_interval 过期（默认 30s）→ 只补近期（gap=0 → 2 根）
    now[0] = NOW + 40_000
    a2 = CountingAdapter(make_bars(800))
    ds2 = make_ds(a2, data_dir, clock=lambda: now[0])
    rows = ds2.get_realtime(BTC, "15m", limit=50)
    assert len(rows) == 50 and rows[-1]["time"] == B
    assert len(a2.history_calls) == 1 and a2.history_calls[0]["limit"] == 2
    assert a2.klines_calls == []
    ds2.close()


# ===========================================================================
# 3) all：首次全量落盘，二次只读盘 / 之后只补新
# ===========================================================================
def test_all_history_cached_then_read_only(tmp_path):
    data_dir = tmp_path / "data"
    now = [NOW]
    rows = make_bars(2500)
    a1 = CountingAdapter(rows)
    ds1 = make_ds(a1, data_dir, clock=lambda: now[0])
    rt = ds1.get_realtime(BTC, "15m", limit="all")
    assert len(rt) == 2500 and rt[-1]["time"] == B
    assert len(a1.history_calls) == 1 and a1.history_calls[0]["limit"] is None
    st = cache_meta(data_dir)
    assert st["history_complete"] is True and st["count"] == 2500
    ds1.close()

    a2 = CountingAdapter(rows)
    ds2 = make_ds(a2, data_dir, clock=lambda: now[0])
    hist = ds2.get_historical(BTC, "15m", limit="all")
    assert len(hist) == 2499 and hist[-1]["time"] == B - TF15  # 已收盘（剔除 B）
    assert a2.history_calls == [] and a2.klines_calls == []
    assert len(ds2.get_realtime(BTC, "15m", limit="all")) == 2500
    assert a2.history_calls == []
    # end_time 在缓存覆盖范围内 → 本地切片，零网络
    end = rows[100]["time"]
    part = ds2.get_historical(BTC, "15m", limit=50, end_time=end)
    assert len(part) == 50 and part[-1]["time"] == end
    assert a2.history_calls == []
    ds2.close()

    # 时间推进 2 个 bar：all 只补 1 次近期，不重跑全量
    now[0] = NOW + 2 * TF15
    rows2 = make_bars(2502, end_open=B + 2 * TF15)
    a3 = CountingAdapter(rows2)
    ds3 = make_ds(a3, data_dir, clock=lambda: now[0])
    all2 = ds3.get_historical(BTC, "15m", limit="all")
    assert len(a3.history_calls) == 1 and a3.history_calls[0]["limit"] <= 5
    assert len(all2) == 2501 and all2[-1]["time"] == B + TF15  # 2502 根含未收盘 B+2tf → 2501 已收盘
    st2 = cache_meta(data_dir)
    assert st2["history_complete"] is True and st2["last_time"] == B + 2 * TF15 and st2["count"] == 2502
    ds3.close()


# ===========================================================================
# 4) 损坏回退 / 关闭开关 / 参数边界
# ===========================================================================
def test_corrupt_cache_falls_back_to_network_with_warning(tmp_path):
    data_dir = tmp_path / "data"
    rows = make_bars(300)
    a1 = CountingAdapter(rows)
    ds1 = make_ds(a1, data_dir)
    ds1.get_historical(BTC, "15m", limit=100)
    ds1.close()
    p = data_dir / "klines_cache" / "okx" / BTC / "15m.csv"
    p.write_text("{broken", encoding="utf-8")
    logger = CapLogger()
    a2 = CountingAdapter(rows)
    ds2 = make_ds(a2, data_dir, logger=logger)
    out = ds2.get_historical(BTC, "15m", limit=100)
    assert len(out) == 100 and len(a2.history_calls) == 1
    assert logger.rows and logger.rows[0][0] == "klines_cache"
    # 修复后的缓存可再次命中
    a3 = CountingAdapter(rows)
    ds3 = make_ds(a3, data_dir)
    assert ds3.get_historical(BTC, "15m", limit=100) == out
    assert a3.history_calls == []
    ds3.close()


def test_disabled_cache_keeps_old_network_behaviour(tmp_path):
    data_dir = tmp_path / "data"
    rows = make_bars(300)
    a1 = CountingAdapter(rows)
    ds1 = make_ds(a1, data_dir, extra={"klines_cache": {"enabled": False}})
    ds1.get_historical(BTC, "15m", limit=100)
    a1b = CountingAdapter(rows)
    ds1._adapter = a1b
    ds1.get_historical(BTC, "15m", limit=100)
    assert len(a1.history_calls) == 1 and len(a1b.history_calls) == 1
    assert not (data_dir / "klines_cache").exists()
    ds1.close()
    # data_dir=None（旧离线单测路径）同样不启用缓存
    a2 = CountingAdapter(rows)
    ds2 = make_ds(a2, None)
    assert ds2._kline_cache() is None
    ds2.get_historical(BTC, "15m", limit=100)
    ds2.get_historical(BTC, "15m", limit=100)
    assert len(a2.history_calls) == 2
    ds2.close()


def test_limit_1000_keeps_999_closed_semantics_and_cache(tmp_path):
    data_dir = tmp_path / "data"
    rows = make_bars(1500)  # 末根 B 未收盘
    a1 = CountingAdapter(rows)
    ds1 = make_ds(a1, data_dir)
    out = ds1.get_historical(BTC, "15m", limit=1000)
    assert len(out) == 999 and out[-1]["time"] == B - TF15  # 旧语义：≤1000 最多 999 根已收盘
    assert a1.history_calls[0]["limit"] == 1000
    ds1.close()
    a2 = CountingAdapter(rows)
    ds2 = make_ds(a2, data_dir)
    assert len(ds2.get_historical(BTC, "15m", limit=1000)) == 999
    assert a2.history_calls == []
    ds2.close()


# ===========================================================================
# 5) controller live 分支：轮询每次都增量刷新未收盘 bar（不能 30s 冻结）
# ===========================================================================
class FakeLiveAdapter:
    adapter_id = "okx"
    display_name = "OKX 永续合约"
    is_simulated = False

    def __init__(self, rows):
        self.rows = rows
        self.klines_calls: List[int] = []
        self.history_calls: List[Any] = []

    def get_klines(self, symbol, timeframe, limit=300):
        self.klines_calls.append(int(limit))
        return [dict(r) for r in self.rows[-int(limit):]]

    def get_history_klines(self, symbol, timeframe, limit=None, *, max_bars=300000, **kw):
        self.history_calls.append(limit)
        return [dict(r) for r in self.rows] if limit is None else [dict(r) for r in self.rows[-int(limit):]]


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
    ctrl = AppController(paths, config=config, logger=StructuredLogger(paths.logs_dir, "INFO"), ui_mode=False)
    return ctrl


# ===========================================================================
# 6) v5.2.1 controller live：本地优先即时返回 + 后台节流增量（热缓存 + CSV tail）
# ===========================================================================
class AsyncLiveAdapter:
    """可控假 OKX 适配器：记录 get_klines / get_history_klines；可选 gate 阻塞网络、error 抛错。"""

    adapter_id = "okx"
    display_name = "OKX 永续合约"
    is_simulated = False

    def __init__(self, rows, *, gate=None, error=None):
        self.rows = rows
        self.gate = gate
        self.error = error
        self.klines_calls: List[int] = []
        self.history_calls: List[Any] = []
        self.started = threading.Event()

    def get_klines(self, symbol, timeframe, limit=300):
        self.klines_calls.append(int(limit))
        self.started.set()
        if self.gate is not None:
            self.gate.wait(3.0)
        if self.error is not None:
            raise self.error
        return [dict(r) for r in self.rows[-int(limit):]]

    def get_history_klines(self, symbol, timeframe, limit=None, *, max_bars=300000, **kw):
        self.history_calls.append(limit)
        self.started.set()
        if self.gate is not None:
            self.gate.wait(3.0)
        if self.error is not None:
            raise self.error
        if limit is None:
            return [dict(r) for r in self.rows]
        return [dict(r) for r in self.rows[-int(limit):]]


def _live_setup(tmp_path, rows, *, full=True, interval=60.0, gate=None, error=None, adapter_rows=None):
    """构造 live controller + 假适配器；可预置全量 CSV 缓存（含未收盘尾根）。"""
    ctrl = _make_ctrl(tmp_path)
    ctrl.mode = "live"
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    store = ctrl._kline_cache()
    assert store is not None
    if full and rows:
        store.save("okx", BTC, "15m", rows, history_complete=True, now_ms=now)
    adapter = AsyncLiveAdapter(adapter_rows if adapter_rows is not None else rows, gate=gate, error=error)
    ctrl.engine = SimpleNamespace(adapter=adapter, stop=lambda: None)
    ctrl._live_refresh_interval_sec = interval
    ctrl._klines_cache.clear()
    return ctrl, store, adapter, now, cur_bar


def _live_key():
    return "okx/%s/15m" % BTC


def _live_files(store):
    p = store.live_path_for("okx", BTC, "15m")
    return p, store.live_meta_path_for("okx", BTC, "15m")


def test_live_local_first_1500_not_capped_background_gap_refresh(tmp_path):
    """请求 1500 不再被 1000 截断：全量 CSV tail seed → 即时返回；后台只拉 gap+2；不重写全量。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(2000, end_open=cur_bar)
    updated = [dict(r) for r in rows]
    updated[-1]["close"] = 222.0  # 模拟后台拉到最新未收盘 close
    gate = threading.Event()
    ctrl, store, adapter, _, _ = _live_setup(
        tmp_path, rows, full=True, interval=60.0, gate=gate, adapter_rows=updated
    )
    full_csv = store.path_for("okx", BTC, "15m")
    full_meta = store.meta_path_for("okx", BTC, "15m")
    full_bytes, full_meta_bytes = full_csv.read_bytes(), full_meta.read_bytes()
    try:
        t0 = time.perf_counter()
        p1 = ctrl.get_klines(BTC, "15m", 1500)
        elapsed1 = time.perf_counter() - t0
        assert len(p1["klines"]) == 1500, "live 不应再被 1000 截断"
        assert p1["klines"][-1]["time"] == cur_bar
        assert p1["klines"][-1]["close"] == rows[-1]["close"]  # 立即返回本地（旧 close）
        assert elapsed1 < 1.0, elapsed1  # 后台 gate 阻塞，但本地返回不等待
        # 后台已启动且只请求 gap+2=2 根（不是全量/不是 1500）
        assert adapter.started.wait(1.0)
        assert adapter.klines_calls == [2]
        assert adapter.history_calls == []
        # 网络仍被 gate 卡住时，再轮询仍即时返回本地且不重复并发
        ctrl._klines_cache.clear()
        t1 = time.perf_counter()
        p2 = ctrl.get_klines(BTC, "15m", 1500)
        assert time.perf_counter() - t1 < 0.6
        assert len(p2["klines"]) == 1500 and p2["klines"][-1]["close"] == rows[-1]["close"]
        assert adapter.klines_calls == [2]
        # 只写小 hot 文件；全量 CSV/meta 原样未重写
        lp, lm = _live_files(store)
        assert lp.is_file() and lm.is_file()
        live_meta = json.loads(lm.read_text(encoding="utf-8"))
        assert live_meta["kind"] == "live" and 1500 <= live_meta["count"] <= 1564  # limit+64
        assert full_csv.read_bytes() == full_bytes
        assert full_meta.read_bytes() == full_meta_bytes
        # 放行后台 → 合并未收盘 bar 写 hot；下一次轮询拿到新 close
        gate.set()
        assert ctrl.wait_live_refresh(3.0) is True
        assert adapter.klines_calls == [2]  # 单飞：仅 1 次背景请求
        stats = ctrl.live_cache_stats()
        assert stats["counters"]["ok"] == 1 and stats["counters"]["scheduled"] == 1
        assert stats["keys"][_live_key()]["last_n"] == 2
        ctrl._klines_cache.clear()
        t2 = time.perf_counter()
        p3 = ctrl.get_klines(BTC, "15m", 1500)
        assert time.perf_counter() - t2 < 0.6
        assert len(p3["klines"]) == 1500
        assert p3["klines"][-1]["time"] == cur_bar and p3["klines"][-1]["close"] == 222.0
        assert full_csv.read_bytes() == full_bytes and full_meta.read_bytes() == full_meta_bytes
    finally:
        gate.set()
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_supports_limit_2000_and_tops_up_hot_from_full_tail(tmp_path):
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(2500, end_open=cur_bar)
    gate = threading.Event()
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=True, interval=60.0, gate=gate)
    try:
        p1500 = ctrl.get_klines(BTC, "15m", 1500)
        assert len(p1500["klines"]) == 1500 and p1500["klines"][-1]["time"] == cur_bar
        assert adapter.started.wait(1.0) and adapter.klines_calls == [2]
        # 热缓存当前约 1564 根；请求 2000 → 本地从全量尾部补齐（不联网、不截断、不解析全文）
        ctrl._klines_cache.clear()
        t0 = time.perf_counter()
        p2000 = ctrl.get_klines(BTC, "15m", 2000)
        assert time.perf_counter() - t0 < 0.8
        assert len(p2000["klines"]) == 2000
        assert p2000["klines"][-1]["time"] == cur_bar
        assert adapter.klines_calls == [2]  # 仍是那 1 个 gap+2 后台请求（gate 未放行）
        stats = ctrl.live_cache_stats()
        assert stats["counters"]["topup_from_full"] >= 1
        live_meta = json.loads(_live_files(store)[1].read_text(encoding="utf-8"))
        assert 2000 <= live_meta["count"] <= 2064
    finally:
        gate.set()
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_hot_only_gap_refresh_no_full_cache(tmp_path):
    """hot 缓存已有 → 不读/不建全量；后台只拉 gap+2；下一轮得到新 bar。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    old_rows = make_bars(300, end_open=cur_bar - 2 * TF15)  # 热缓存落后 2 根
    new_rows = make_bars(2000, end_open=cur_bar)
    ctrl, store, adapter, _, _ = _live_setup(
        tmp_path, old_rows, full=False, interval=60.0, adapter_rows=new_rows
    )
    store.save_live("okx", BTC, "15m", old_rows, synced_at_ms=now, now_ms=now, history_complete=False)
    try:
        assert not store.path_for("okx", BTC, "15m").exists()
        t0 = time.perf_counter()
        p1 = ctrl.get_klines(BTC, "15m", 200)
        assert time.perf_counter() - t0 < 0.6
        assert len(p1["klines"]) == 200 and p1["klines"][-1]["time"] == cur_bar - 2 * TF15
        assert adapter.started.wait(1.0)
        assert adapter.klines_calls == [4]  # gap=2 → 4 根（不是 300/全量）
        assert ctrl.wait_live_refresh(3.0) is True
        assert adapter.klines_calls == [4] and adapter.history_calls == []
        ctrl._klines_cache.clear()
        p2 = ctrl.get_klines(BTC, "15m", 200)
        assert len(p2["klines"]) == 200
        assert p2["klines"][-1]["time"] == cur_bar and p2["klines"][-1]["close"] == new_rows[-1]["close"]
        assert not store.path_for("okx", BTC, "15m").exists()  # 没有生成/重写全量
        live_meta = json.loads(_live_files(store)[1].read_text(encoding="utf-8"))
        assert live_meta["count"] <= 264  # limit 200 + 64，绝不写 246k/全量
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_seed_uses_csv_tail_not_full_parse(tmp_path):
    """全量 CSV 存在但 hot 缺失：seed 只走 load_tail，不调用全量 load()。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(1200, end_open=cur_bar)
    gate = threading.Event()
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=True, interval=60.0, gate=gate)

    def fail_load(*args, **kwargs):
        raise AssertionError("live seed 不应解析全量 CSV")

    store.load = fail_load  # type: ignore[assignment]
    try:
        p = ctrl.get_klines(BTC, "15m", 420)
        assert len(p["klines"]) == 420 and p["klines"][-1]["time"] == cur_bar
        assert ctrl.live_cache_stats()["counters"]["seed_from_full"] == 1
        assert adapter.started.wait(1.0) and adapter.klines_calls == [2]
    finally:
        gate.set()
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_network_failure_returns_local_and_throttles_retry(tmp_path):
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(800, end_open=cur_bar)
    ctrl, store, adapter, _, _ = _live_setup(
        tmp_path, rows, full=True, interval=60.0, error=RuntimeError("network boom")
    )
    try:
        t0 = time.perf_counter()
        p1 = ctrl.get_klines(BTC, "15m", 420)
        assert time.perf_counter() - t0 < 0.6
        assert len(p1["klines"]) == 420 and p1["klines"][-1]["time"] == cur_bar
        assert adapter.started.wait(1.0)
        assert ctrl.wait_live_refresh(3.0) is True
        stats = ctrl.live_cache_stats()
        assert stats["counters"]["failed"] == 1
        assert stats["counters"]["ok"] == 0
        assert "network boom" in (stats["keys"][_live_key()]["last_error"] or "")
        # 失败后仍返回本地；间隔未到（60s）不重复请求
        ctrl._klines_cache.clear()
        p2 = ctrl.get_klines(BTC, "15m", 420)
        assert len(p2["klines"]) == 420 and adapter.klines_calls == [2]
        assert ctrl.live_cache_stats()["counters"]["skipped_throttle"] >= 1
        assert ctrl.live_cache_stats()["counters"]["scheduled"] == 1
        # 网络恢复 + 强制可重试（间隔=0）→ 后台成功覆盖未收盘 bar
        adapter.error = None
        adapter.rows[-1]["close"] = 333.0
        ctrl._live_refresh_interval_sec = 0.0
        ctrl._klines_cache.clear()
        p3 = ctrl.get_klines(BTC, "15m", 420)
        assert len(p3["klines"]) == 420  # 本次仍即时返回本地旧值
        assert ctrl.wait_live_refresh(3.0) is True
        assert ctrl.live_cache_stats()["counters"]["ok"] == 1
        ctrl._klines_cache.clear()
        p4 = ctrl.get_klines(BTC, "15m", 420)
        assert p4["klines"][-1]["close"] == 333.0
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_single_flight_under_concurrent_polls(tmp_path):
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(600, end_open=cur_bar)
    gate = threading.Event()
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=True, interval=0.0, gate=gate)
    try:
        p1 = ctrl.get_klines(BTC, "15m", 300)
        assert len(p1["klines"]) == 300 and adapter.started.wait(1.0)
        # 后台在途且 interval=0：连续轮询仍返回本地、不并发第二个线程
        for _ in range(5):
            ctrl._klines_cache.clear()
            t0 = time.perf_counter()
            p = ctrl.get_klines(BTC, "15m", 300)
            assert len(p["klines"]) == 300 and time.perf_counter() - t0 < 0.6
        assert adapter.klines_calls == [2]
        stats = ctrl.live_cache_stats()
        assert stats["counters"]["scheduled"] == 1 and stats["counters"]["skipped_busy"] >= 1
        gate.set()
        assert ctrl.wait_live_refresh(3.0) is True
        assert adapter.klines_calls == [2] and ctrl.live_cache_stats()["counters"]["ok"] == 1
    finally:
        gate.set()
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_cold_start_fetches_once_then_local(tmp_path):
    """完全无本地缓存（首次）：允许同步 full fetch；写全量+hot；之后本地秒回。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(600, end_open=cur_bar)
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=False, interval=60.0)
    try:
        assert not store.live_path_for("okx", BTC, "15m").exists()
        p1 = ctrl.get_klines(BTC, "15m", 420)
        assert len(p1["klines"]) == 420 and p1["klines"][-1]["time"] == cur_bar
        assert adapter.klines_calls == [420]  # 仅冷启动一次同步 full fetch（非 1000 截断）
        assert store.path_for("okx", BTC, "15m").is_file()
        assert store.live_path_for("okx", BTC, "15m").is_file()
        assert ctrl.live_cache_stats()["counters"]["cold_fetches"] == 1
        # 第二次 → 本地 hot；无新增网络（节流 60s 内）
        ctrl._klines_cache.clear()
        t0 = time.perf_counter()
        p2 = ctrl.get_klines(BTC, "15m", 420)
        assert time.perf_counter() - t0 < 0.6
        assert len(p2["klines"]) == 420 and p2["klines"][-1]["time"] == cur_bar
        assert adapter.klines_calls == [420]
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_cold_start_1500_uses_history_path(tmp_path):
    """首次无缓存且请求 1500（>1000）：冷启动走 get_history_klines(limit=1500)，不再截断。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(1700, end_open=cur_bar)
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=False, interval=60.0)
    try:
        p1 = ctrl.get_klines(BTC, "15m", 1500)
        assert len(p1["klines"]) == 1500 and p1["klines"][-1]["time"] == cur_bar
        assert adapter.klines_calls == [] and adapter.history_calls == [1500]
        assert store.path_for("okx", BTC, "15m").is_file()
        assert json.loads((store.path_for("okx", BTC, "15m").parent / "15m.meta.json").read_text(encoding="utf-8"))["count"] == 1500
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_legacy_json_seed_and_migration_once(tmp_path):
    """旧 JSON 全量缓存：首次 live 经 tail seed（一次性迁移 CSV），不重写旧 JSON；之后读 hot/CSV。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(600, end_open=cur_bar)
    gate = threading.Event()
    ctrl, store, adapter, _, _ = _live_setup(
        tmp_path, rows, full=False, interval=60.0, gate=gate, adapter_rows=[dict(r) for r in rows]
    )
    legacy = store.legacy_json_path_for("okx", BTC, "15m")
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy_payload = {
        "schema_version": 1, "source": "okx", "symbol": BTC, "timeframe": "15m",
        "updated_at_ms": now, "last_sync_ms": now,
        "first_time": rows[0]["time"], "last_time": rows[-1]["time"], "count": len(rows),
        "history_complete": True,
        "bars": [[b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"]] for b in rows],
    }
    legacy.write_text(json.dumps(legacy_payload), encoding="utf-8")
    legacy_bytes = legacy.read_bytes()
    try:
        t0 = time.perf_counter()
        p1 = ctrl.get_klines(BTC, "15m", 420)
        assert time.perf_counter() - t0 < 1.5  # 旧 JSON 一次性迁移 + 本地返回（无同步网络）
        assert len(p1["klines"]) == 420 and p1["klines"][-1]["time"] == cur_bar
        assert adapter.started.wait(1.0) and adapter.klines_calls == [2]  # 仅后台 gap+2，未 full fetch
        assert not legacy.exists()  # 迁移成功后删除旧 JSON（避免 2× 磁盘；数据已在 CSV+meta+bak）
        assert store.meta_path_for("okx", BTC, "15m").is_file()
        assert store.path_for("okx", BTC, "15m").is_file()
        assert store.stats["migrations"] == 1
        assert store.load_live("okx", BTC, "15m") is not None
        gate.set()
        assert ctrl.wait_live_refresh(3.0) is True
        ctrl._klines_cache.clear()
        p2 = ctrl.get_klines(BTC, "15m", 420)
        assert len(p2["klines"]) == 420
        assert store.stats["migrations"] == 1  # 只迁移一次
        assert adapter.klines_calls == [2]  # 未重跑全量/历史
    finally:
        gate.set()
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_shutdown_stops_live_refresh_thread(tmp_path):
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(400, end_open=cur_bar)
    gate = threading.Event()
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=True, interval=0.0, gate=gate)
    p = ctrl.get_klines(BTC, "15m", 200)
    assert len(p["klines"]) == 200 and adapter.started.wait(1.0)
    th = ctrl._live_refresh_threads.get(_live_key())
    assert th is not None and th.is_alive()
    t0 = time.monotonic()
    ctrl.shutdown()
    elapsed = time.monotonic() - t0
    assert ctrl._live_refresh_stop.is_set()
    assert elapsed < 1.5, elapsed  # join 有超时，不卡退出
    gate.set()
    assert ctrl.wait_live_refresh(3.0) is True
    assert not th.is_alive()
    ctrl.engine = None


# ===========================================================================
# 7) v5.2.1 审计修复：hot→全量同步、内存 TTL、DS 尾读/closed_only 补 1
# ===========================================================================
def test_live_hot_flushes_back_to_full_csv_periodically(tmp_path):
    """hot 累计到阈值/定时 → 后台合并回全量 CSV（不重建历史），之后 all 不再全量重拉。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(800, end_open=cur_bar - 2 * TF15)  # 全量落后 2 根
    new_rows = make_bars(1200, end_open=cur_bar)
    ctrl, store, adapter, _, _ = _live_setup(
        tmp_path, rows, full=True, interval=60.0, adapter_rows=new_rows
    )
    ctrl._live_flush_bars = 1  # 测试阈值：1 根新 bar 即触发 flush
    ctrl._live_flush_interval_sec = 9999.0
    try:
        full_csv = store.path_for("okx", BTC, "15m")
        p1 = ctrl.get_klines(BTC, "15m", 420)
        assert len(p1["klines"]) == 420 and p1["klines"][-1]["time"] == cur_bar - 2 * TF15
        assert ctrl.wait_live_refresh(4.0) is True
        assert adapter.klines_calls == [4]  # gap=2 → 4 根
        stats = ctrl.live_cache_stats()
        assert stats["counters"]["flushed"] >= 1
        full_meta = json.loads((full_csv.with_name("15m.meta.json")).read_text(encoding="utf-8"))
        assert full_meta["count"] == 802 and full_meta["last_time"] == cur_bar
        assert full_meta["history_complete"] is True
        full_bars = store.load("okx", BTC, "15m")["bars"]
        ts = [b["time"] for b in full_bars]
        assert all(ts[i + 1] - ts[i] == TF15 for i in range(len(ts) - 1)), "hot→全量合并后不应有洞"
        # all-history（live all 含最新未收盘）：读前无需再历史重拉；全量已最新 → 直接连续 802 根
        ctrl._klines_cache.clear()
        p_all = ctrl.get_klines(BTC, "15m", "all")
        assert p_all["all_history"] is True and len(p_all["klines"]) == 802
        assert p_all["klines"][-1]["time"] == cur_bar  # live all 路径含最新未收盘（与既有语义一致）
        assert adapter.history_calls == []  # 未因全量过期而整段重拉
        assert adapter.klines_calls == [4]
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_payload_health_and_token_follow_atomic_hot_read(tmp_path):
    """health 元数据透传；bars 与 ok_seq 在同一锁内读取，后台刷新后 token/数据一起前进。"""
    now = int(time.time() * 1000)
    cur = (now // TF15) * TF15
    rows = make_bars(1800, end_open=cur)
    updated = [dict(r) for r in rows]
    updated[-1]["close"] = 333.0
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=True, interval=0.0, adapter_rows=updated)
    try:
        p1 = ctrl.get_klines(BTC, "15m", 1500)
        assert p1["offline"] is False and p1["stale"] is False
        assert p1["cache_age_ms"] is not None and p1["last_ok_ms"] is not None
        token1 = ctrl._klines_cache[("live", "", BTC, "15m", 1500, False)][2]
        assert ctrl.wait_live_refresh(3.0) is True
        ctrl._klines_cache.clear()
        p2 = ctrl.get_klines(BTC, "15m", 1500)
        token2 = ctrl._klines_cache[("live", "", BTC, "15m", 1500, False)][2]
        assert p2["klines"][-1]["close"] == 333.0
        assert token2 > token1 and p2["last_ok_ms"] >= p1["last_ok_ms"]
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_full_save_failure_recovers_full_from_hot(tmp_path, monkeypatch):
    """全量首次落盘失败不能永久丢历史：hot 仍可恢复 full 底稿（hc=false）。"""
    now = int(time.time() * 1000)
    cur = (now // TF15) * TF15
    rows = make_bars(1700, end_open=cur)
    ctrl, store, adapter, _, _ = _live_setup(tmp_path, rows, full=False, interval=60.0)
    try:
        real_save = store.save
        monkeypatch.setattr(store, "save", lambda *a, **k: None)
        p = ctrl.get_klines(BTC, "15m", 1500)
        assert len(p["klines"]) == 1500 and adapter.history_calls == [1500]
        assert store.live_path_for("okx", BTC, "15m").is_file()
        assert not store.path_for("okx", BTC, "15m").exists()
        monkeypatch.setattr(store, "save", real_save)
        assert ctrl._flush_live_to_full(store, BTC, "15m") is True
        meta = cache_meta(ctrl.paths.data_dir)
        assert meta["history_complete"] is False and meta["count"] >= 1500
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_offline_payload_marks_cache_stale_and_age(tmp_path):
    """引擎不可用时本地兜底 payload 必须明确 offline/stale/cache_age，不能伪装实时。"""
    now = int(time.time() * 1000)
    cur = (now // TF15) * TF15
    rows = make_bars(1600, end_open=cur)
    ctrl, store, _adapter, _, _ = _live_setup(tmp_path, rows, full=True, interval=60.0)
    try:
        ctrl.engine = None
        ctrl.engine_error = "offline-test"
        p = ctrl.get_klines(BTC, "15m", 1500)
        assert p["source"]["id"] == "okx_cache"
        assert p["offline"] is True and p["stale"] is True
        assert p["cache_age_ms"] is not None and p["last_ok_ms"] is not None
    finally:
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_backtest_memory_cache_key_separates_all_history_limit(tmp_path, monkeypatch):
    """普通 300k 与 all 不能共用内存缓存；非 OKX all 仍受 10k 上限约束。"""
    ctrl = _make_ctrl(tmp_path)
    ctrl.mode = "backtest"
    rows = make_bars(40)
    calls = []

    class FakeDS:
        is_demo = False
        def get_realtime(self, symbol, timeframe, limit=300):
            calls.append(int(limit))
            return [dict(r) for r in rows[-int(limit):]]
        get_historical = get_realtime
        def close(self):
            pass

    monkeypatch.setattr(ctrl, "_create_data_source", lambda _src: (FakeDS(), "jsonfile", {}))
    try:
        ctrl._load_klines(BTC, "15m", 300000, source="jsonfile", all_history=False)
        ctrl._load_klines(BTC, "15m", 300000, source="jsonfile", all_history=True)
        assert calls == [300000, 10000]
        assert len(ctrl._klines_cache) == 2
    finally:
        try:
            ctrl.shutdown()
        except Exception:
            pass
        except Exception:
            pass


def test_all_history_read_merges_hot_tail_before_reading(tmp_path):
    """未到 flush 阈值：all/回测读前先把 hot tail 合并回全量（读前 merge），不留洞、不重拉历史。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(800, end_open=cur_bar - 2 * TF15)
    new_rows = make_bars(1200, end_open=cur_bar)
    ctrl, store, adapter, _, _ = _live_setup(
        tmp_path, rows, full=True, interval=60.0, adapter_rows=new_rows
    )
    ctrl._live_flush_bars = 999  # 不触发周期 flush
    ctrl._live_flush_interval_sec = 99999.0
    try:
        full_csv = store.path_for("okx", BTC, "15m")
        p1 = ctrl.get_klines(BTC, "15m", 420)
        assert len(p1["klines"]) == 420 and p1["klines"][-1]["time"] == cur_bar - 2 * TF15
        assert ctrl.wait_live_refresh(4.0) is True
        assert ctrl.live_cache_stats()["counters"]["flushed"] == 0
        # 此时全量仍落后；all 读取会先 merge hot → 更新全量
        meta_before = json.loads(full_csv.with_name("15m.meta.json").read_text(encoding="utf-8"))
        assert meta_before["last_time"] == cur_bar - 2 * TF15
        ctrl._klines_cache.clear()
        p_all = ctrl.get_klines(BTC, "15m", "all")
        assert len(p_all["klines"]) == 802 and p_all["klines"][-1]["time"] == cur_bar
        assert adapter.history_calls == []  # 无整段重拉
        meta_after = json.loads(full_csv.with_name("15m.meta.json").read_text(encoding="utf-8"))
        assert meta_after["count"] == 802 and meta_after["last_time"] == cur_bar
        assert meta_after["history_complete"] is True
        ts = [b["time"] for b in store.load("okx", BTC, "15m")["bars"]]
        assert all(ts[i + 1] - ts[i] == TF15 for i in range(len(ts) - 1))
    finally:
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_live_memory_cache_ttl_and_background_invalidation(tmp_path):
    """TTL≥1.5s 且完成时记时；后台成功刷新后，即使内存 TTL 未过也立刻返回新 bar。"""
    from tradingflow.services.controller import KLINES_TTL_SEC

    assert KLINES_TTL_SEC >= 1.5
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(600, end_open=cur_bar)
    updated = [dict(r) for r in rows]
    updated[-1]["close"] = 222.0
    gate = threading.Event()
    ctrl, store, adapter, _, _ = _live_setup(
        tmp_path, rows, full=True, interval=60.0, gate=gate, adapter_rows=updated
    )
    try:
        p1 = ctrl.get_klines(BTC, "15m", 420)
        assert len(p1["klines"]) == 420 and p1["klines"][-1]["close"] == rows[-1]["close"]
        assert adapter.started.wait(1.0) and adapter.klines_calls == [2]
        lr1 = ctrl.live_cache_stats()["counters"]["local_returns"]
        # 同时刻第二次调用应命中 1.5s 内存 TTL（不再次走本地热缓存 / 不触发新后台）
        p1b = ctrl.get_klines(BTC, "15m", 420)
        assert len(p1b["klines"]) == 420
        assert ctrl.live_cache_stats()["counters"]["local_returns"] == lr1
        assert adapter.klines_calls == [2]
        # 放行后台并等待完成；**不清理内存缓存**，下一次调用必须绕过旧缓存拿到新 close
        gate.set()
        assert ctrl.wait_live_refresh(4.0) is True
        p2 = ctrl.get_klines(BTC, "15m", 420)
        assert p2["klines"][-1]["close"] == 222.0
        assert p2["klines"][-1]["time"] == cur_bar
        assert ctrl.live_cache_stats()["counters"]["local_returns"] == lr1 + 1
        assert adapter.klines_calls == [2]  # 后台只 1 次 gap+2；未因内存未过期而重跑
    finally:
        gate.set()
        ctrl.engine = None
        try:
            ctrl.shutdown()
        except Exception:
            pass


def test_ds_fresh_cache_reads_tail_without_full_load(tmp_path):
    """DS 非 all、无 end_time 且缓存新鲜 → load_tail 快路径（不调用全量 load；~数 ms）。"""
    data_dir = tmp_path / "data"
    rows = make_bars(2000)
    adapter = CountingAdapter(rows)
    ds = make_ds(adapter, data_dir)
    try:
        first = ds.get_historical(BTC, "15m", limit=1500)
        assert len(first) == 1500 and first[-1]["time"] == B - TF15
        assert len(adapter.history_calls) == 1
        store = ds._kline_cache()
        assert store is not None
        # 之后禁止全量 load：fresh 读应只走 load_tail
        def fail_load(*a, **k):
            raise AssertionError("DS fresh 读不应调用 store.load() 全量解析")

        store.load = fail_load  # type: ignore[assignment]
        t0 = time.perf_counter()
        again = ds.get_historical(BTC, "15m", limit=1500)
        elapsed = time.perf_counter() - t0
        assert len(again) == 1500 and again == first
        assert elapsed < 0.5
        assert len(adapter.history_calls) == 1  # 零网络
        rt = ds.get_realtime(BTC, "15m", limit=420)
        assert len(rt) == 420 and rt[-1]["time"] == B  # 含最新未收盘
        assert len(adapter.history_calls) == 1
        assert store.stats["hits_tail"] >= 2 and store.stats["csv_loads"] == 0
    finally:
        ds.close()


def test_ds_closed_only_refills_when_cache_exactly_limit_includes_unclosed(tmp_path):
    """缓存恰好 100 根且末根未收盘：get_historical(100) 必须补 1 根得 100 根已收盘（不再少 1 根）。"""
    data_dir = tmp_path / "data"
    rows = make_bars(2000)
    adapter = CountingAdapter(rows)
    ds = make_ds(adapter, data_dir)
    try:
        rt = ds.get_realtime(BTC, "15m", limit=100)
        assert len(rt) == 100 and rt[-1]["time"] == B
        assert len(adapter.history_calls) == 1 and adapter.history_calls[-1]["limit"] == 100
        hist = ds.get_historical(BTC, "15m", limit=100)
        assert len(hist) == 100, "缓存恰好 limit 且末根未收盘时应补 1 根，而不是返回 99 根"
        assert hist[-1]["time"] == B - TF15 and hist[0]["time"] == B - 100 * TF15
        assert len(adapter.history_calls) == 2 and adapter.history_calls[-1]["limit"] == 101  # +1 补未收盘
        # 缓存现已 101 根 → 再次请求零网络
        again = ds.get_historical(BTC, "15m", limit=100)
        assert again == hist and len(adapter.history_calls) == 2
    finally:
        ds.close()


def test_ds_cache_only_merges_hot_in_memory_without_any_write(tmp_path):
    """cache-only 在内存合并 hot，不读落后全量，也不改写/迁移任何缓存文件。"""
    now = int(time.time() * 1000)
    cur_bar = (now // TF15) * TF15
    rows = make_bars(800, end_open=cur_bar - 2 * TF15)
    hot = make_bars(1200, end_open=cur_bar)[-484:]
    data_dir = tmp_path / "data"
    store = KlineCacheStore(data_dir, clock=lambda: 1000.0)
    store.save("okx", BTC, "15m", rows, history_complete=True, now_ms=now, synced_at_ms=now, premerged=True)
    store.save_live("okx", BTC, "15m", hot, synced_at_ms=now, now_ms=now, history_complete=True)
    ds = make_ds(CountingAdapter([]), data_dir)
    files = [p for p in (data_dir / "klines_cache").rglob("*") if p.is_file()]
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    try:
        out = ds._read_cache_only(BTC, "15m", 420, False, None, closed_only=False)
        assert len(out) == 420 and out[-1]["time"] == cur_bar
        meta = json.loads((data_dir / "klines_cache" / "okx" / BTC / "15m.meta.json").read_text(encoding="utf-8"))
        assert meta["last_time"] == cur_bar - 2 * TF15 and meta["count"] == 800
        after = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        assert after == before
        view = store.load_full_live_view("okx", BTC, "15m")
        assert view["count"] == 802 and view["history_complete"] is True
        ts = [b["time"] for b in view["bars"]]
        assert all(ts[i + 1] - ts[i] == TF15 for i in range(len(ts) - 1))
    finally:
        ds.close()
