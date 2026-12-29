"""v5.2.1 K 线缓存单元测试：CSV 主格式/尾部读取/旧 JSON 懒迁移/损坏回退/live 热缓存/prune。

全部在 tmp_path；不读写真实 data。
"""
from __future__ import annotations

import json
import gc
import hashlib
import threading
import time
from pathlib import Path

import tradingflow.klines_cache as cache_module
from tradingflow.klines_cache import (
    CSV_HEADER,
    DEFAULT_MAX_BARS,
    LIVE_TAIL_MAX_BARS,
    KlineCacheStore,
    merge_klines,
    read_klines_cached,
    resolve_cache_settings,
    safe_path_component,
)

TF = 900_000


class _CapLogger:
    def __init__(self):
        self.rows = []

    def warning(self, category, message, data=None):
        self.rows.append((category, message, data))


def _bars(n, *, start=1_000_000, tf=TF):
    return [
        {"time": start + i * tf, "open": 100.0 + i, "high": 101.0 + i, "low": 99.0 + i, "close": 100.5 + i, "volume": 10.0 + i}
        for i in range(n)
    ]


def _legacy_json(bars, *, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", **over):
    payload = {
        "schema_version": 1,
        "source": source,
        "symbol": symbol,
        "timeframe": timeframe,
        "updated_at_ms": 1_000_000,
        "last_sync_ms": 1_000_000,
        "first_time": bars[0]["time"] if bars else 0,
        "last_time": bars[-1]["time"] if bars else 0,
        "count": len(bars),
        "history_complete": False,
        "bars": [[b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"]] for b in bars],
    }
    payload.update(over)
    return payload


def _read_meta(store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m"):
    return json.loads(store.meta_path_for(source, symbol, timeframe).read_text(encoding="utf-8"))


# ===========================================================================
# 路径 / 配置
# ===========================================================================
def test_path_layout_rate_and_safe_symbol(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0, sync_interval_sec=30.0)
    p = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    assert p == tmp_path / "data" / "klines_cache" / "okx" / "BTC-USDT-SWAP" / "15m.csv"
    assert store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").name == "15m.meta.json"
    assert store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m").name == "15m.json"
    assert store.live_path_for("okx", "BTC-USDT-SWAP", "15m").name == "15m.live.csv"
    assert store.live_meta_path_for("okx", "BTC-USDT-SWAP", "15m").name == "15m.live.meta.json"
    # 路径穿越/特殊字符被清洗；仍在 cache_dir 内
    for bad in ("../../etc/passwd", "BTC/USDT:SWAP", "..", "", "a\\b"):
        out = store.path_for("okx", bad, "15m")
        assert store.cache_dir in out.parents
        assert ".." not in out.parts
    assert ".." not in Path(safe_path_component("../x")).parts
    assert store.enabled is True
    # data_dir 为空或 enabled=False → 关闭
    assert KlineCacheStore(None).enabled is False
    assert KlineCacheStore(tmp_path, enabled=False).enabled is False
    # live 配置默认值
    assert store.live_tail_bars == LIVE_TAIL_MAX_BARS == 5000
    assert store.live_refresh_interval_sec == 1.0


# ===========================================================================
# CSV roundtrip / 格式 / 原子写
# ===========================================================================
def test_save_load_roundtrip_csv_primary_format(tmp_path):
    data_dir = tmp_path / "data"
    store = KlineCacheStore(data_dir, clock=lambda: 1000.0)
    bars = _bars(5)
    bars[0]["close"] = 100.12345678901234  # float 往返精确
    meta = store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=False, now_ms=1_000_000)
    assert meta is not None
    p = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    assert p.name == "15m.csv" and p.is_file()
    text = p.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == CSV_HEADER and len(lines) == 6
    assert lines[1] == "%d,%r,%r,%r,%r,%r" % (
        bars[0]["time"], bars[0]["open"], bars[0]["high"], bars[0]["low"], bars[0]["close"], bars[0]["volume"]
    )
    # 无旧 JSON（新写入不生成 .json）；meta 小而完整
    assert not store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m").exists()
    raw_meta = _read_meta(store)
    assert raw_meta["schema_version"] == 1 and raw_meta["format"] == "csv" and raw_meta["kind"] == "full"
    assert raw_meta["source"] == "okx" and raw_meta["symbol"] == "BTC-USDT-SWAP" and raw_meta["timeframe"] == "15m"
    assert raw_meta["count"] == 5 and raw_meta["first_time"] == bars[0]["time"] and raw_meta["last_time"] == bars[-1]["time"]
    assert raw_meta["last_sync_ms"] == 1_000_000 and raw_meta["updated_at_ms"] == 1_000_000
    assert raw_meta["history_complete"] is False and raw_meta["csv_bytes"] == p.stat().st_size
    # 无临时文件残留
    assert not list(p.parent.glob("*.tmp-*"))

    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["count"] == 5
    assert loaded["bars"] == bars  # 精确往返
    assert loaded["history_complete"] is False
    assert loaded["last_sync_ms"] == 1_000_000
    assert store.stats["csv_loads"] == 1 and store.stats["json_loads"] == 0
    # 不存在 → None（不是错误）
    assert store.load("okx", "ETH-USDT-SWAP", "15m") is None


# ===========================================================================
# 旧 JSON 兼容 / 懒迁移（一次）
# ===========================================================================
def test_legacy_json_fallback_and_lazy_migration_once(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(50)
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    legacy.parent.mkdir(parents=True)
    raw_bytes = json.dumps(_legacy_json(bars, history_complete=True), ensure_ascii=False).encode("utf-8")
    legacy.write_bytes(raw_bytes)
    # 旧 JSON 有效 → 可读（CSV 尚无）并自动迁移；迁移成功后删除旧 JSON（数据已落 CSV+meta(+bak)），避免双份磁盘
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["count"] == 50 and loaded["bars"] == bars
    assert loaded["history_complete"] is True and loaded["last_sync_ms"] == 1_000_000
    csv_path = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    assert csv_path.is_file() and csv_path.read_text(encoding="utf-8").splitlines()[0] == CSV_HEADER
    assert not legacy.exists(), "迁移成功后应删除旧 JSON（避免 2× 磁盘计入 prune 预算）"
    assert store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").is_file()
    assert store.stats["migrations"] == 1 and store.stats["json_loads"] == 1
    # 第二次读取走 CSV，不再迁移/解析旧 JSON
    again = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert again["bars"] == bars and store.stats["migrations"] == 1
    assert store.stats["csv_loads"] == 1 and store.stats["json_loads"] == 1
    assert store.load("okx", "BTC-USDT-SWAP", "15m")["bars"] == bars


def test_corrupt_csv_falls_back_to_legacy_json_and_repairs(tmp_path):
    store = KlineCacheStore(tmp_path / "data", logger=_CapLogger(), clock=lambda: 1000.0)
    bars = _bars(20)
    csv_path = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    store.save("okx", "BTC-USDT-SWAP", "15m", bars[:5], history_complete=False)  # 旧 CSV+meta（updated_at=1_000_000）
    csv_path.write_text("time,open\n1,2\n", encoding="utf-8")  # 损坏 CSV
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    # legacy 比损坏 CSV 更新（updated_at_ms=2_000_000）→ 允许回退并用它修复；修复后删除旧 JSON
    legacy.write_text(json.dumps(_legacy_json(bars, updated_at_ms=2_000_000, last_sync_ms=2_000_000), ensure_ascii=False), encoding="utf-8")
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["bars"] == bars
    assert not legacy.exists()  # 修复成功后退回单份 CSV
    # 用旧 JSON 修复 CSV 后可正常从 CSV 读
    again = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert again["bars"] == bars and store.stats["csv_loads"] == 1
    assert store.logger.rows and store.logger.rows[0][0] == "klines_cache"


def test_corrupt_csv_does_not_overwrite_with_older_legacy_json(tmp_path):
    """CSV 损坏但旧 JSON 更旧 → 拒绝回退覆盖，返回 None 让调用方网络重拉（不静默丢新数据）。"""
    store = KlineCacheStore(tmp_path / "data", logger=_CapLogger(), clock=lambda: 1000.0)
    bars = _bars(20)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)  # meta.updated_at=1_000_000
    csv_path = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    corrupt = b"time,open\n1,2\n"
    csv_path.write_bytes(corrupt)
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    legacy.write_text(json.dumps(_legacy_json(_bars(10), updated_at_ms=500_000, last_sync_ms=500_000), ensure_ascii=False), encoding="utf-8")
    assert store.load("okx", "BTC-USDT-SWAP", "15m") is None
    assert csv_path.read_bytes() == corrupt  # 不用旧数据覆盖损坏 CSV
    assert legacy.is_file()  # 旧文件不动
    assert any("旧 JSON 更旧" in m for _c, m, _d in store.logger.rows)


# ===========================================================================
# 合并 / 新鲜度 / 损坏 / 上限
# ===========================================================================
def test_merge_dedupe_override_and_sort():
    a = _bars(3)  # t0,t1,t2
    b = [
        {"time": a[1]["time"], "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 3.0},  # 覆盖同时间戳
        {"time": a[0]["time"] - TF, "open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0, "volume": 9.0},  # 更早
        {"time": a[2]["time"] + TF, "open": 8.0, "high": 8.0, "low": 8.0, "close": 8.0, "volume": 8.0},  # 更新
    ]
    out = merge_klines(a, b)
    assert [x["time"] for x in out] == [a[0]["time"] - TF, a[0]["time"], a[1]["time"], a[2]["time"], a[2]["time"] + TF]
    assert next(x for x in out if x["time"] == a[1]["time"])["close"] == 1.5  # 新覆盖旧（未收盘 bar 更新）
    assert len({x["time"] for x in out}) == len(out)
    # 支持紧凑数组 / 乱序 / 重复；空输入
    compact = [[a[2]["time"] + 2 * TF, 1, 2, 0.5, 1.5, 7], [a[0]["time"], 1, 2, 0.5, 1.5, 7]]
    out2 = merge_klines(compact, [])
    assert [x["time"] for x in out2] == [a[0]["time"], a[2]["time"] + 2 * TF]
    assert merge_klines([], []) == []
    assert merge_klines(None, None) == []


def test_freshness_and_history_backfill():
    now = 10_000_000_000
    now_bar = (now // TF) * TF
    meta = {"last_time": now_bar, "last_sync_ms": now - 5_000, "count": 10, "history_complete": False}
    assert KlineCacheStore.is_fresh(meta, now, TF, 30.0) is True
    assert KlineCacheStore.is_fresh(meta, now, TF, 1.0) is False  # 超出 sync_interval
    assert KlineCacheStore.is_fresh({**meta, "last_time": now_bar - TF}, now, TF, 30.0) is False  # 缺当前 bar
    assert KlineCacheStore.is_fresh({**meta, "last_sync_ms": now + 60_000}, now, TF, 30.0) is False  # 未来时间不认
    assert KlineCacheStore.is_fresh(None, now, TF, 30.0) is False

    assert KlineCacheStore.needs_history_backfill(None, 10) is True
    assert KlineCacheStore.needs_history_backfill(meta, 10) is False
    assert KlineCacheStore.needs_history_backfill(meta, 11) is True
    assert KlineCacheStore.needs_history_backfill(meta, 10, all_mode=True) is True
    assert KlineCacheStore.needs_history_backfill({**meta, "history_complete": True}, 10, all_mode=True) is False
    assert KlineCacheStore.needs_history_backfill({"count": 300_000}, 1, all_mode=True) is False


def test_corrupt_cache_schema_mismatch_and_empty_fallback_with_warning(tmp_path):
    store = KlineCacheStore(tmp_path / "data", logger=_CapLogger())
    p = store.path_for("okx", "BTC-USDT-SWAP", "15m")  # CSV
    p.parent.mkdir(parents=True)
    p.write_text("not,a,valid\ncsv", encoding="utf-8")
    assert store.load("okx", "BTC-USDT-SWAP", "15m") is None
    assert store.stats["corrupt"] == 1 and store.logger.rows
    # 无 CSV → 旧 JSON 路径：schema / symbol / 空 bars 均拒绝
    p.unlink()
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    legacy.write_text(json.dumps({"schema_version": 999, "source": "okx", "symbol": "BTC-USDT-SWAP", "timeframe": "15m", "bars": []}), encoding="utf-8")
    assert store.load("okx", "BTC-USDT-SWAP", "15m") is None
    legacy.write_text(json.dumps({"schema_version": 1, "source": "okx", "symbol": "ETH-USDT-SWAP", "timeframe": "15m", "bars": [[1, 1, 1, 1, 1, 1]]}), encoding="utf-8")
    assert store.load("okx", "BTC-USDT-SWAP", "15m") is None
    legacy.write_text(json.dumps({"schema_version": 1, "source": "okx", "symbol": "BTC-USDT-SWAP", "timeframe": "15m", "bars": []}), encoding="utf-8")
    assert store.load("okx", "BTC-USDT-SWAP", "15m") is None
    # 损坏/缺失后仍可正常写入新 CSV 缓存
    store.save("okx", "BTC-USDT-SWAP", "15m", _bars(2))
    assert store.load("okx", "BTC-USDT-SWAP", "15m")["count"] == 2
    assert store.logger.rows and all(cat == "klines_cache" for cat, _m, _d in store.logger.rows)


def test_max_bars_cap_and_history_complete_flag(tmp_path):
    store = KlineCacheStore(tmp_path / "data", max_bars=3, clock=lambda: 5.0)
    bars = _bars(10)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded["count"] == 3 and loaded["bars"] == bars[-3:]
    assert loaded["history_complete"] is True
    # max_bars 受全局 300000 安全上限限制
    assert KlineCacheStore(tmp_path, max_bars=10**9).max_bars == DEFAULT_MAX_BARS
    # 清理（CSV + meta 均删除）
    assert store.clear() >= 2
    assert store.load("okx", "BTC-USDT-SWAP", "15m") is None
    assert not store.path_for("okx", "BTC-USDT-SWAP", "15m").exists()
    assert not store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").exists()


# ===========================================================================
# 尾部读取（v5.2.1）：只解析最后 N 行，不读全文
# ===========================================================================
def test_tail_reads_only_last_n_rows_fast_and_correct(tmp_path, monkeypatch):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1_800_000_000.0)
    bars = _bars(20_000)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True, premerged=True)
    # 关键：尾读不得调用 load()/全文解析
    orig_load = store.load

    def fail_load(*args, **kwargs):
        raise AssertionError("load_tail 不应解析全量 CSV / 调用 load()")

    monkeypatch.setattr(store, "load", fail_load)
    tail = store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=1500)
    assert tail is not None and len(tail["bars"]) == 1500
    assert tail["bars"] == bars[-1500:]
    assert tail["last_time"] == bars[-1]["time"] and tail["count"] == 20_000
    assert tail["history_complete"] is True and tail["tail_count"] == 1500
    assert store.stats["tail_reads"] == 1 and store.stats["hits_tail"] == 1 and store.stats["csv_loads"] == 0
    # limit 大于总数 → 返回全部；limit=1 → 最后 1 根
    monkeypatch.setattr(store, "load", orig_load)
    assert len(store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=999999)["bars"]) == 20_000
    assert store.tail("okx", "BTC-USDT-SWAP", "15m", limit=1)["bars"] == bars[-1:]
    # tail 别名/接口
    assert store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=10)["bars"] == bars[-10:]


def test_tail_falls_back_to_full_when_meta_missing_or_stale(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(500)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars)
    # meta 缺失 → 回退一次全量解析并修复 meta；结果仍为最后 N 根
    meta_path = store.meta_path_for("okx", "BTC-USDT-SWAP", "15m")
    meta_path.unlink()
    tail = store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=100)
    assert tail is not None and tail["bars"] == bars[-100:]
    # v5.2.1：主 meta 丢失时从小型 .meta.bak.json 恢复（不解析全文、保留 history_complete）
    assert meta_path.is_file() and store.stats["csv_loads"] == 0
    assert json.loads(meta_path.read_text(encoding="utf-8"))["csv_bytes"] == store.path_for("okx", "BTC-USDT-SWAP", "15m").stat().st_size
    # meta 陈旧（csv_bytes 不匹配，模拟写入中断）→ 回退全量并按 CSV 修复，默认不保留 hc
    raw = _read_meta(store)
    raw["history_complete"] = True
    raw["csv_bytes"] = 123
    meta_path.write_text(json.dumps(raw), encoding="utf-8")
    tail2 = store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=100)
    assert tail2["bars"] == bars[-100:]
    assert _read_meta(store)["csv_bytes"] == store.path_for("okx", "BTC-USDT-SWAP", "15m").stat().st_size
    assert _read_meta(store)["history_complete"] is False
    evidence = json.loads(store.meta_evidence_path_for("okx", "BTC-USDT-SWAP", "15m").read_text(encoding="utf-8"))
    assert evidence["meta"]["history_complete"] is True and evidence["meta"]["csv_bytes"] == 123
    # CSV 尾部损坏 → 回退全量（解析失败→None 或修复）；不崩溃
    csv_path = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    csv_path.write_text(csv_path.read_text(encoding="utf-8") + "not-a-row\n", encoding="utf-8")
    assert store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=10) is None


def test_tail_on_legacy_json_migrates_once(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(800)
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps(_legacy_json(bars, history_complete=True), ensure_ascii=False), encoding="utf-8")
    out = store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=120)
    assert out is not None and out["bars"] == bars[-120:] and out["history_complete"] is True
    assert store.path_for("okx", "BTC-USDT-SWAP", "15m").is_file()
    assert store.stats["migrations"] == 1
    out2 = store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=120)
    assert out2["bars"] == bars[-120:] and store.stats["migrations"] == 1
    assert store.stats["hits_tail"] >= 1


def test_meta_and_backup_missing_recovers_only_with_legacy_evidence(tmp_path):
    """主 meta + 备份都丢失：仅完全匹配的旧 JSON 可恢复 hc；否则默认 False。"""
    logger = _CapLogger()
    store = KlineCacheStore(tmp_path / "data", logger=logger, clock=lambda: 1000.0)
    bars = _bars(50)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)
    store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").unlink()
    store.meta_backup_path_for("okx", "BTC-USDT-SWAP", "15m").unlink()
    # 旧 JSON 元数据残留（count/last 与 CSV 一致）→ 恢复 history_complete=True
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    legacy.write_text(json.dumps(_legacy_json(bars, history_complete=True), ensure_ascii=False), encoding="utf-8")
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["count"] == 50 and loaded["bars"] == bars
    assert loaded["history_complete"] is True  # 从旧 JSON 恢复
    assert store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").is_file()
    assert store.meta_backup_path_for("okx", "BTC-USDT-SWAP", "15m").is_file()
    assert any("meta 缺失" in m for _c, m, _d in logger.rows)
    # 无旧 JSON 时即使 count >= max_bars 也不能推断完整（截断/写中断同样可能达到上限）
    logger2 = _CapLogger()
    store2 = KlineCacheStore(tmp_path / "data2", logger=logger2, max_bars=5, clock=lambda: 1000.0)
    store2.save("okx", "BTC-USDT-SWAP", "15m", _bars(8), history_complete=False)
    assert store2.load("okx", "BTC-USDT-SWAP", "15m")["count"] == 5
    store2.meta_path_for("okx", "BTC-USDT-SWAP", "15m").unlink()
    store2.meta_backup_path_for("okx", "BTC-USDT-SWAP", "15m").unlink()
    loaded2 = store2.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded2 is not None and loaded2["count"] == 5 and loaded2["history_complete"] is False
    assert any("来源=csv" in m for _c, m, _d in logger2.rows)


# ===========================================================================
# live 热缓存存储层
# ===========================================================================
def test_live_cache_save_load_cap_and_no_full_write(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(300)
    full = store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)
    full_path = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    full_bytes = full_path.read_bytes()
    full_meta_bytes = store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").read_bytes()
    # save_live 只写 .live.csv/.live.meta.json，不重写全量 CSV/meta
    live = _bars(120, start=bars[-1]["time"] - 119 * TF)
    saved = store.save_live("okx", "BTC-USDT-SWAP", "15m", live, synced_at_ms=123456, now_ms=234567, keep_bars=100)
    assert saved is not None
    assert full_path.read_bytes() == full_bytes
    assert store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").read_bytes() == full_meta_bytes
    lp = store.live_path_for("okx", "BTC-USDT-SWAP", "15m")
    assert lp.is_file() and lp.name == "15m.live.csv" and lp.stat().st_size < full_path.stat().st_size
    assert store.load_live("okx", "BTC-USDT-SWAP", "15m")["count"] == 100  # keep_bars 裁剪
    loaded = store.load_live("okx", "BTC-USDT-SWAP", "15m")
    assert loaded["bars"] == live[-100:] and loaded["live"] is True
    assert loaded["last_sync_ms"] == 123456 and loaded["updated_at_ms"] == 234567
    # 重新写 live 超过上限 → 最多 live_tail_bars（默认 5000）
    store.save_live("okx", "BTC-USDT-SWAP", "15m", _bars(6000))
    assert store.load_live("okx", "BTC-USDT-SWAP", "15m")["count"] == LIVE_TAIL_MAX_BARS == 5000
    # live 损坏 → None（调用方回退全量尾部 seed），不抛
    lp.write_text("bad,live\n", encoding="utf-8")
    assert store.load_live("okx", "BTC-USDT-SWAP", "15m") is None
    # 全量缓存仍完好
    assert store.load("okx", "BTC-USDT-SWAP", "15m")["bars"] == bars


# ===========================================================================
# prune / clear（CSV 也计入/清理）
# ===========================================================================
def test_prune_counts_csv_and_removes_oldest(tmp_path):
    store = KlineCacheStore(tmp_path / "data")
    # 3 个 key，各写 CSV+meta；限制很小 → 保留当前写入，淘汰旧的 CSV/meta/live
    for i, sym in enumerate(("AAA-USDT-SWAP", "BBB-USDT-SWAP", "CCC-USDT-SWAP")):
        store.save("okx", sym, "15m", _bars(80, start=1_000_000 + i))
        store.save_live("okx", sym, "15m", _bars(20, start=1_000_000 + i))
        # 让 mtime 有区分
        import os, time as _t
        for p in (store.path_for("okx", sym, "15m"), store.meta_path_for("okx", sym, "15m")):
            try:
                os.utime(p, (1_700_000_000 + i, 1_700_000_000 + i))
            except Exception:
                pass
    all_files = store._cache_files()
    assert sum(p.suffix == ".csv" for p in all_files) >= 3
    total_before = sum(p.stat().st_size for p in all_files)
    # max_total_mb=0 不裁剪（旧语义：0=关闭）；小限额 → 触发裁剪，当前写入文件保留
    store2 = KlineCacheStore(tmp_path / "data", max_total_mb=0.001)
    keep_path = store2.path_for("okx", "CCC-USDT-SWAP", "15m")
    store2.save("okx", "CCC-USDT-SWAP", "15m", _bars(80, start=1_000_000 + 2), premerged=True)
    after = store2._cache_files()
    total_after = sum(p.stat().st_size for p in after)
    assert keep_path.is_file() and keep_path.parent.is_dir()
    assert total_after <= total_before
    # 多次写入后旧 key 的 CSV 应被淘汰（至少有一个旧 CSV 消失）
    # 用明确限额：在 3 个 key 中仅保留最新；旧文件 mtime 已设置
    store3 = KlineCacheStore(tmp_path / "data3")
    for i, sym in enumerate(("DDD-USDT-SWAP", "EEE-USDT-SWAP")):
        store3.save("okx", sym, "15m", _bars(1000, start=1_000_000 + i))
        store3.save_live("okx", sym, "15m", _bars(20, start=1_000_000 + i))
        import os
        for p in (
            store3.path_for("okx", sym, "15m"), store3.meta_path_for("okx", sym, "15m"),
            store3.meta_backup_path_for("okx", sym, "15m"),
            store3.live_path_for("okx", sym, "15m"), store3.live_meta_path_for("okx", sym, "15m"),
        ):
            if p.is_file():
                os.utime(p, (1_700_000_000 + i, 1_700_000_000 + i))
    size_one = store3.path_for("okx", "DDD-USDT-SWAP", "15m").stat().st_size
    # 强制限额：仅够容纳当前文件 + meta（不裁剪当前 keep）；先把 limit 设很小 → 写完 EEE 后会淘汰 DDD 的 CSV
    store3.max_total_mb = (size_one * 1.1) / (1024 * 1024)
    store3.save("okx", "EEE-USDT-SWAP", "15m", _bars(1000, start=1_000_000 + 1), premerged=True)
    assert store3.path_for("okx", "EEE-USDT-SWAP", "15m").is_file()
    # v5.2.1：按 cache-key 组整体淘汰 → 旧 key 的 CSV+meta(+bak/live) 同组一起清理，不留半组
    assert not store3.path_for("okx", "DDD-USDT-SWAP", "15m").exists()
    assert not store3.meta_path_for("okx", "DDD-USDT-SWAP", "15m").exists()
    assert not store3.meta_backup_path_for("okx", "DDD-USDT-SWAP", "15m").exists()
    assert not store3.live_path_for("okx", "DDD-USDT-SWAP", "15m").exists()
    assert not store3.live_meta_path_for("okx", "DDD-USDT-SWAP", "15m").exists()
    assert store3.path_for("okx", "EEE-USDT-SWAP", "15m").is_file()
    assert store3.meta_path_for("okx", "EEE-USDT-SWAP", "15m").is_file()
    assert store3.live_path_for("okx", "EEE-USDT-SWAP", "15m").is_file()
    # clear 删除所有 CSV/meta/旧 JSON/live
    store3.clear()
    assert store3._cache_files() == []


def test_resolve_cache_settings_precedence(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "config").mkdir(parents=True)
    (data_dir / "config" / "data_sources.json").write_text(
        json.dumps({"klines_cache": {"sync_interval_sec": 10, "max_total_mb": 0, "live_refresh_interval_sec": 0.5, "live_tail_bars": 2400}}),
        encoding="utf-8",
    )
    s0 = resolve_cache_settings(data_dir)
    assert s0["enabled"] is True and s0["sync_interval_sec"] == 10.0 and s0["max_total_mb"] == 0.0
    assert s0["live_refresh_interval_sec"] == 0.5 and s0["live_tail_bars"] == 2400
    s1 = resolve_cache_settings(data_dir, {"klines_cache": {"enabled": False}}, {"klines_cache": {"ttl": 5}})
    assert s1["enabled"] is False and s1["sync_interval_sec"] == 5.0
    s2 = resolve_cache_settings(None, {"klines_cache": {"sync_interval_sec": 1}})
    assert s2["sync_interval_sec"] == 1.0
    assert resolve_cache_settings(None)["enabled"] is True
    assert resolve_cache_settings(None)["live_tail_bars"] == LIVE_TAIL_MAX_BARS


# ===========================================================================
# read_klines_cached 审计修复（v5.2.1）：大 gap 不留洞/不假 complete、closed_only 少 1 根、max_bars
# ===========================================================================
def _seq_bars(n, *, end_open, tf=TF, start_price=100.0):
    out = []
    for i in range(n):
        ts = end_open - (n - 1 - i) * tf
        px = start_price + i * 0.1
        out.append({"time": ts, "open": px, "high": px + 0.5, "low": px - 0.5, "close": px + 0.2, "volume": 10.0 + i})
    return out


def test_read_cached_large_gap_fills_incrementally_no_hole_no_false_complete(tmp_path):
    """meta history_complete=True、last_time 1600 根前、请求 limit=10：增量补 gap+2（1702），不留洞且 hc=True。"""
    tf = TF
    now_bar = (2_000_000_000_000 // TF) * TF  # TF 对齐（当前未收盘 bar 开盘时间）
    now = now_bar + 30_000
    all_rows = _seq_bars(1702, end_open=now_bar)  # 0..1701; 1701 为当前未收盘
    old_full = all_rows[:102]  # last = now_bar - 1600*tf（1600 根缺口）
    assert old_full[-1]["time"] == now_bar - 1600 * tf
    store = KlineCacheStore(tmp_path / "data", clock=lambda: now / 1000.0)
    store.save("okx", "BTC-USDT-SWAP", "15m", old_full, history_complete=True, now_ms=now - 100_000, synced_at_ms=now - 100_000, premerged=True)
    full_calls = []
    recent_calls = []

    def fetch_recent(n):
        recent_calls.append(int(n))
        return [dict(r) for r in all_rows[-int(n):]]

    def fetch_full(fetch_n, all_flag):
        full_calls.append((fetch_n, all_flag))
        if all_flag or fetch_n is None:
            return [dict(r) for r in all_rows]
        return [dict(r) for r in all_rows[-int(fetch_n):]]

    res = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=10, all_mode=False,
        closed_only=True, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert res["state"] == "recent" and res["network"] is True
    assert len(res["bars"]) == 10
    assert res["bars"][-1]["time"] == now_bar - tf  # 最后一根已收盘（now_bar 未收盘被剔除）
    assert recent_calls == [] and full_calls == [(1602, False)]  # 只增量取 gap+2，不整段 all
    saved = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert saved["history_complete"] is True and saved["count"] == 1702
    ts = [b["time"] for b in saved["bars"]]
    assert all(ts[i + 1] - ts[i] == tf for i in range(len(ts) - 1)), "合并后不应有空洞"
    assert saved["last_time"] == now_bar
    # 之后 all：fresh 命中，完整连续（无洞）；无需任何网络
    full_calls.clear()
    res_all = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=300_000, all_mode=True,
        closed_only=True, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert len(res_all["bars"]) == 1701 and res_all["network"] is False and full_calls == []
    ts2 = [b["time"] for b in res_all["bars"]]
    assert all(ts2[i + 1] - ts2[i] == tf for i in range(len(ts2) - 1))
    assert res_all["bars"][-1]["time"] == now_bar - tf


def test_read_cached_large_gap_partial_fetch_marks_incomplete_then_all_refills(tmp_path):
    """fetch_full 不按 fetch_n 返回（只给 limit+1 根）时：不得留洞却标 history_complete=True；
    非 all 标 False，all 走完整重拉补齐。"""
    tf = TF
    now_bar = (2_000_000_000_000 // TF) * TF
    now = now_bar + 30_000
    all_rows = _seq_bars(1702, end_open=now_bar)
    old_full = all_rows[:102]
    store = KlineCacheStore(tmp_path / "data", clock=lambda: now / 1000.0)
    store.save("okx", "BTC-USDT-SWAP", "15m", old_full, history_complete=True, now_ms=now - 100_000, synced_at_ms=now - 100_000, premerged=True)
    full_calls = []

    def fetch_recent(n):
        return [dict(r) for r in all_rows[-int(n):]]

    def fetch_full(fetch_n, all_flag):
        full_calls.append((fetch_n, all_flag))
        if all_flag or fetch_n is None:
            return [dict(r) for r in all_rows]  # all → 完整
        # 模拟“只按请求 limit 返回”的 fetch_full：忽略 gap，只给 11 根 → 与旧段不衔接
        return [dict(r) for r in all_rows[-11:]]

    res = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=10, all_mode=False,
        closed_only=True, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert len(res["bars"]) == 10 and res["bars"][-1]["time"] == now_bar - tf
    saved = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert saved["history_complete"] is False, "缺口未衔接时不得标 history_complete=True"
    # all：hc=False → 走完整 fetch_full(None, True) 补齐，结果连续且 hc=True
    full_calls.clear()
    res_all = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=300_000, all_mode=True,
        closed_only=True, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert any(c == (None, True) for c in full_calls)
    assert len(res_all["bars"]) == 1701 and res_all["bars"][-1]["time"] == now_bar - tf
    ts = [b["time"] for b in res_all["bars"]]
    assert all(ts[i + 1] - ts[i] == tf for i in range(len(ts) - 1))
    saved2 = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert saved2["history_complete"] is True and saved2["count"] == 1702


def test_read_cached_closed_only_no_off_by_one_when_cache_exactly_limit(tmp_path):
    tf = TF
    now_bar = (2_000_000_000_000 // TF) * TF
    now = now_bar + 30_000
    bars = _seq_bars(1200, end_open=now_bar)  # 末根 now_bar 未收盘
    store = KlineCacheStore(tmp_path / "data", clock=lambda: now / 1000.0)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars[-100:], history_complete=False, now_ms=now, synced_at_ms=now, premerged=True)
    calls = []

    def fetch_full(fetch_n, all_flag):
        calls.append((fetch_n, all_flag))
        return [dict(r) for r in bars[-int(fetch_n):]]

    def fetch_recent(n):
        return [dict(r) for r in bars[-int(n):]]

    # 缓存恰好 100 根且末根未收盘、fresh：不能返回 99 根；应补拉 101 根 → 100 根已收盘
    res = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=100, all_mode=False,
        closed_only=True, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert len(res["bars"]) == 100, "closed_only 缓存恰好 limit 根（末根未收盘）时应补 1 根而不是少 1 根"
    assert res["bars"][-1]["time"] == now_bar - tf
    assert calls and calls[0] == (101, False)
    saved = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert saved["count"] == 101
    # 再调：缓存 101 根 → fresh 直接返回 100 根，零网络
    calls.clear()
    res2 = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=100, all_mode=False,
        closed_only=True, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert len(res2["bars"]) == 100 and calls == []
    # closed_only=False（realtime）：100 根含未收盘可直接返回，无需补
    store2 = KlineCacheStore(tmp_path / "data2", clock=lambda: now / 1000.0)
    store2.save("okx", "BTC-USDT-SWAP", "15m", bars[-100:], now_ms=now, synced_at_ms=now, premerged=True)
    rt = read_klines_cached(
        store2, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=100, all_mode=False,
        closed_only=False, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert len(rt["bars"]) == 100 and rt["bars"][-1]["time"] == now_bar and calls == []
    # 旧语义：limit=1000、缓存 1000 根含未收盘 → 999 已收盘可接受、零网络（不无限重拉）
    store3 = KlineCacheStore(tmp_path / "data3", clock=lambda: now / 1000.0)
    store3.save("okx", "BTC-USDT-SWAP", "15m", bars[-1000:], now_ms=now, synced_at_ms=now, premerged=True)
    calls.clear()
    r1000 = read_klines_cached(
        store3, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=1000, all_mode=False,
        closed_only=True, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert len(r1000["bars"]) == 999 and calls == []


def test_read_cached_respects_max_bars_cap(tmp_path):
    """max_bars 入参真正截断返回并保存（有效上限=min(入参,store.max_bars)）。"""
    tf = TF
    now_bar = (2_000_000_000_000 // TF) * TF
    now = now_bar + 30_000
    rows = _seq_bars(30, end_open=now_bar)
    calls = []

    def fetch_full(fetch_n, all_flag):
        calls.append((fetch_n, all_flag))
        if all_flag:
            return [dict(r) for r in rows]
        return [dict(r) for r in rows[-int(fetch_n):]]

    def fetch_recent(n):
        return [dict(r) for r in rows[-int(n):]]

    # 非 all：limit=15, max_bars=5 → 返回 ≤5，落盘 ≤5
    store = KlineCacheStore(tmp_path / "d1", clock=lambda: now / 1000.0)
    res = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=15, all_mode=False,
        closed_only=False, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=5,
    )
    assert len(res["bars"]) == 5 and res["bars"][-1]["time"] == now_bar
    assert calls == [(5, False)]
    assert store.load("okx", "BTC-USDT-SWAP", "15m")["count"] == 5
    # all：max_bars=5 → 返回/保存均 5
    store2 = KlineCacheStore(tmp_path / "d2", clock=lambda: now / 1000.0)
    res_all = read_klines_cached(
        store2, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=300_000, all_mode=True,
        closed_only=False, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=5,
    )
    assert len(res_all["bars"]) == 5 and res_all["bars"][-1]["time"] == now_bar
    assert store2.load("okx", "BTC-USDT-SWAP", "15m")["count"] == 5
    # store.max_bars 更小 → 取 min
    store3 = KlineCacheStore(tmp_path / "d3", max_bars=3, clock=lambda: now / 1000.0)
    res3 = read_klines_cached(
        store3, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=15, all_mode=False,
        closed_only=False, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
    )
    assert len(res3["bars"]) == 3 and store3.load("okx", "BTC-USDT-SWAP", "15m")["count"] == 3


# ===========================================================================
# 完整性加固：并发锁、截断证据、热缓存空洞、空 fetch、恢复与只读
# ===========================================================================
def _tree_hashes(store):
    return {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in store._cache_files()
        if p.is_file()
    }


def test_key_lock_is_shared_reentrant_and_registry_is_bounded():
    store = KlineCacheStore("unused")
    lock = store.key_lock("okx", "BTC-USDT-SWAP", "15m")
    assert lock is store.key_lock("okx", "BTC-USDT-SWAP", "15m")
    with lock:
        with store.key_lock("okx", "BTC-USDT-SWAP", "15m"):
            pass
    for i in range(cache_module._KEY_LOCK_LIMIT + 128):
        tmp_lock = cache_module._key_lock("bounded/%d" % i)
        del tmp_lock
    gc.collect()
    assert len(cache_module._KEY_LOCKS) <= cache_module._KEY_LOCK_LIMIT


def test_concurrent_full_read_and_live_flush_preserve_union(tmp_path, monkeypatch):
    tf = TF
    now_bar = (2_000_000_000_000 // tf) * tf
    now = now_bar + 30_000
    final = _seq_bars(150, end_open=now_bar)
    initial = final[:100]
    hot = final[-25:]
    store = KlineCacheStore(tmp_path / "data", clock=lambda: now / 1000.0)
    store.save("okx", "BTC-USDT-SWAP", "15m", initial, history_complete=True, now_ms=now - 100_000, premerged=True)
    store.save_live("okx", "BTC-USDT-SWAP", "15m", hot, now_ms=now, synced_at_ms=now, history_complete=True)
    original_merge = store.merge_live_into_full
    merge_calls = [0]

    def merge_once_skipped(*args, **kwargs):
        merge_calls[0] += 1
        # 模拟读前 hot 尚不可见；随后让 read 的网络增量与后台 flush 竞争同一把锁。
        if merge_calls[0] == 1:
            return None
        return original_merge(*args, **kwargs)

    monkeypatch.setattr(store, "merge_live_into_full", merge_once_skipped)
    fetch_started = threading.Event()
    release_fetch = threading.Event()
    errors = []

    def fetch_recent(n):
        fetch_started.set()
        assert release_fetch.wait(3.0)
        return [dict(r) for r in final[-int(n):]]

    def fetch_full(fetch_n, all_flag):
        return [dict(r) for r in final[-int(fetch_n):]]

    def reader():
        try:
            read_klines_cached(
                store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=10,
                all_mode=False, closed_only=False, end_time=None, now_ms=now, tf_ms=tf,
                fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
            )
        except Exception as exc:
            errors.append(exc)

    def flusher():
        try:
            store.merge_live_into_full("okx", "BTC-USDT-SWAP", "15m", now_ms=now)
        except Exception as exc:
            errors.append(exc)

    t_reader = threading.Thread(target=reader)
    t_flush = threading.Thread(target=flusher)
    t_reader.start()
    assert fetch_started.wait(2.0)
    t_flush.start()
    time.sleep(0.05)
    release_fetch.set()
    t_reader.join(3.0)
    t_flush.join(3.0)
    assert not t_reader.is_alive() and not t_flush.is_alive() and not errors
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["count"] == 150
    assert loaded["bars"] == final
    assert loaded["history_complete"] is True


def test_parseable_truncated_csv_drops_complete_and_preserves_meta_evidence(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(10)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)
    csv_path = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    csv_path.write_text("\n".join(csv_path.read_text(encoding="utf-8").splitlines()[:-2]) + "\n", encoding="utf-8")
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["count"] == 8 and loaded["bars"] == bars[:8]
    assert loaded["history_complete"] is False
    repaired = _read_meta(store)
    assert repaired["count"] == 8 and repaired["history_complete"] is False
    assert repaired["csv_bytes"] == csv_path.stat().st_size
    evidence = json.loads(store.meta_evidence_path_for("okx", "BTC-USDT-SWAP", "15m").read_text(encoding="utf-8"))
    assert evidence["meta"]["count"] == 10 and evidence["meta"]["history_complete"] is True


def test_valid_backup_can_verify_complete_but_invalid_primary_is_preserved(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(10)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)
    primary = store.meta_path_for("okx", "BTC-USDT-SWAP", "15m")
    raw = _read_meta(store)
    raw["count"] = 9
    raw["history_complete"] = True
    primary.write_text(json.dumps(raw), encoding="utf-8")
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["count"] == 10 and loaded["history_complete"] is True
    evidence = json.loads(store.meta_evidence_path_for("okx", "BTC-USDT-SWAP", "15m").read_text(encoding="utf-8"))
    assert evidence["meta"]["count"] == 9


def test_hot_full_overlap_with_internal_hole_marks_incomplete_and_warns(tmp_path):
    logger = _CapLogger()
    store = KlineCacheStore(tmp_path / "data", logger=logger, clock=lambda: 1000.0)
    full = _bars(20)
    store.save("okx", "BTC-USDT-SWAP", "15m", full, history_complete=True)
    # 与 full 重叠，但 hot 内部少一个时间槽；旧逻辑仅比较 hot_first/full_last 会漏报。
    hot = [full[-3], full[-1], full[-1] | {"time": full[-1]["time"] + 2 * TF}]
    store.save_live("okx", "BTC-USDT-SWAP", "15m", hot, history_complete=True)
    saved = store.merge_live_into_full("okx", "BTC-USDT-SWAP", "15m")
    assert saved is not None and saved["history_complete"] is False
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded["history_complete"] is False
    assert any("空洞" in message for _cat, message, _data in logger.rows)


def test_empty_or_short_all_fetch_never_refreshes_or_completes_cache(tmp_path):
    tf = TF
    now_bar = (2_000_000_000_000 // tf) * tf
    now = now_bar + 30_000
    rows = _seq_bars(30, end_open=now_bar)
    for name, fetched in (("empty", []), ("short", rows[:-1])):
        store = KlineCacheStore(tmp_path / name, clock=lambda: now / 1000.0)
        store.save(
            "okx", "BTC-USDT-SWAP", "15m", rows, history_complete=True,
            now_ms=now - 100_000, synced_at_ms=now - 100_000, premerged=True,
        )
        before = _tree_hashes(store)
        calls = []

        def fetch_full(fetch_n, all_flag):
            calls.append((fetch_n, all_flag))
            return [dict(r) for r in fetched]

        def fetch_recent(n):
            return [dict(r) for r in fetched[-int(n):]]

        out = read_klines_cached(
            store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=300_000,
            all_mode=True, closed_only=False, end_time=None, now_ms=now, tf_ms=tf,
            fetch_recent=fetch_recent, fetch_full=fetch_full, max_bars=300_000,
        )
        assert out["network"] is True and out["state"] == "cache"
        assert out["bars"] == rows and calls == [(None, True)]
        assert _tree_hashes(store) == before
        meta = _read_meta(store)
        assert meta["history_complete"] is True and meta["last_sync_ms"] == now - 100_000


def test_empty_non_all_fetch_preserves_old_sync_and_files(tmp_path):
    tf = TF
    now_bar = (2_000_000_000_000 // tf) * tf
    now = now_bar + 30_000
    rows = _seq_bars(30, end_open=now_bar)
    store = KlineCacheStore(tmp_path / "data", clock=lambda: now / 1000.0)
    store.save(
        "okx", "BTC-USDT-SWAP", "15m", rows, history_complete=True,
        now_ms=now - 100_000, synced_at_ms=now - 100_000, premerged=True,
    )
    before = _tree_hashes(store)
    out = read_klines_cached(
        store, source="okx", symbol="BTC-USDT-SWAP", timeframe="15m", limit=10,
        all_mode=False, closed_only=False, end_time=None, now_ms=now, tf_ms=tf,
        fetch_recent=lambda n: [], fetch_full=lambda n, all_flag: [], max_bars=300_000,
    )
    assert len(out["bars"]) == 10 and out["network"] is True
    assert _tree_hashes(store) == before
    assert _read_meta(store)["last_sync_ms"] == now - 100_000


def test_full_missing_is_recovered_from_hot_as_incomplete(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    hot = _bars(30)
    store.save_live("okx", "BTC-USDT-SWAP", "15m", hot, history_complete=True)
    assert not store.path_for("okx", "BTC-USDT-SWAP", "15m").exists()
    recovered = store.ensure_full_from_live("okx", "BTC-USDT-SWAP", "15m")
    assert recovered is not None and recovered["history_complete"] is False
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded["bars"] == hot and loaded["history_complete"] is False
    assert store.ensure_full_from_live("okx", "BTC-USDT-SWAP", "15m") is None

    store2 = KlineCacheStore(tmp_path / "data2", clock=lambda: 1000.0)
    store2.save_live("okx", "BTC-USDT-SWAP", "15m", hot, history_complete=True)
    merged = store2.merge_live_into_full("okx", "BTC-USDT-SWAP", "15m")
    assert merged is not None and merged["history_complete"] is False
    assert store2.load("okx", "BTC-USDT-SWAP", "15m")["bars"] == hot


def test_full_live_view_and_load_persist_false_never_write(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    full = _bars(20)
    hot = _bars(5, start=full[-1]["time"] - 2 * TF)
    store.save("okx", "BTC-USDT-SWAP", "15m", full, history_complete=True)
    store.save_live("okx", "BTC-USDT-SWAP", "15m", hot, history_complete=True)
    before = _tree_hashes(store)
    view = store.load_full_live_view("okx", "BTC-USDT-SWAP", "15m")
    assert view is not None and view["bars"][-1]["time"] == hot[-1]["time"]
    assert view["history_complete"] is True
    assert _tree_hashes(store) == before
    # 即使 meta 损坏，persist=False 也只能返回降级视图，不能写证据/修复文件。
    meta_path = store.meta_path_for("okx", "BTC-USDT-SWAP", "15m")
    meta_path.write_text("{broken", encoding="utf-8")
    before = _tree_hashes(store)
    assert store.load("okx", "BTC-USDT-SWAP", "15m", persist=False) is not None
    assert _tree_hashes(store) == before


def test_cache_only_legacy_json_is_read_without_migration_or_delete(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(10)
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps(_legacy_json(bars, history_complete=True)), encoding="utf-8")
    before = _tree_hashes(store)
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m", persist=False)
    assert loaded is not None and loaded["bars"] == bars
    view = store.load_full_live_view("okx", "BTC-USDT-SWAP", "15m")
    assert view is not None and view["bars"] == bars
    assert legacy.is_file() and not store.path_for("okx", "BTC-USDT-SWAP", "15m").exists()
    assert _tree_hashes(store) == before


def test_tail_count_mismatch_falls_back_and_drops_complete(tmp_path):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(10)
    store.save("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)
    csv_path = store.path_for("okx", "BTC-USDT-SWAP", "15m")
    csv_path.write_text("\n".join(csv_path.read_text(encoding="utf-8").splitlines()[:-2]) + "\n", encoding="utf-8")
    # 让 bytes/last_time 仍匹配，但 count 保留 10；tail 请求覆盖全文件时应发现数量不一致。
    raw = _read_meta(store)
    raw["last_time"] = bars[-3]["time"]
    raw["csv_bytes"] = csv_path.stat().st_size
    store.meta_path_for("okx", "BTC-USDT-SWAP", "15m").write_text(json.dumps(raw), encoding="utf-8")
    tail = store.load_tail("okx", "BTC-USDT-SWAP", "15m", limit=100)
    assert tail is not None and tail["count"] == 8 and tail["history_complete"] is False


def test_live_and_recovered_full_respect_unified_max_bars(tmp_path):
    store = KlineCacheStore(tmp_path / "data", max_bars=5, clock=lambda: 1000.0)
    bars = _bars(20)
    saved_live = store.save_live("okx", "BTC-USDT-SWAP", "15m", bars, history_complete=True)
    assert saved_live["count"] == 5
    assert store.load_live("okx", "BTC-USDT-SWAP", "15m")["count"] == 5
    recovered = store.ensure_full_from_live("okx", "BTC-USDT-SWAP", "15m")
    assert recovered["count"] == 5 and recovered["history_complete"] is False
    assert store.load("okx", "BTC-USDT-SWAP", "15m")["bars"] == bars[-5:]


def test_legacy_migration_failure_keeps_old_json(tmp_path, monkeypatch):
    store = KlineCacheStore(tmp_path / "data", clock=lambda: 1000.0)
    bars = _bars(10)
    legacy = store.legacy_json_path_for("okx", "BTC-USDT-SWAP", "15m")
    legacy.parent.mkdir(parents=True)
    legacy.write_text(json.dumps(_legacy_json(bars, history_complete=True)), encoding="utf-8")
    original = legacy.read_bytes()

    def fail_write(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_atomic_write_csv", fail_write)
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded is not None and loaded["bars"] == bars
    assert legacy.read_bytes() == original
    assert not store.path_for("okx", "BTC-USDT-SWAP", "15m").exists()


def test_cache_status_metadata_exposes_age_last_ok_and_stale(tmp_path):
    now = [1_000_000]
    store = KlineCacheStore(tmp_path / "data", clock=lambda: now[0] / 1000.0, sync_interval_sec=30.0)
    store.save("okx", "BTC-USDT-SWAP", "15m", _bars(5), history_complete=True, now_ms=now[0], offline=True)
    now[0] += 40_000
    loaded = store.load("okx", "BTC-USDT-SWAP", "15m")
    assert loaded["cache_age_ms"] == 40_000 and loaded["last_ok_ms"] == 1_000_000
    assert loaded["stale"] is True and loaded["offline"] is True
    store.save_live("okx", "BTC-USDT-SWAP", "15m", _bars(5), now_ms=now[0], synced_at_ms=now[0])
    live = store.load_live("okx", "BTC-USDT-SWAP", "15m")
    assert live["last_sync_ms"] == now[0] and live["last_ok_ms"] == now[0]
    assert live["cache_age_ms"] == 0 and live["count"] == 5 and live["last_time"] > 0
