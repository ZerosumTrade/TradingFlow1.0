"""v4.5：StructuredLogger 缓冲写盘、轮转、query/close 刷新与线程安全。"""
from __future__ import annotations

import json
import threading

from tradingflow.logging import StructuredLogger


def _lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_buffer_query_reads_immediately_and_flushes(tmp_path):
    lg = StructuredLogger(tmp_path, "INFO")
    try:
        for i in range(150):
            lg.log("factors", "因子评估", {"i": i})
        # 未手动 flush：query 必须先刷新缓冲再读
        rows = lg.query("factors", limit=200)
        assert len(rows) == 150
        assert {r["data"]["i"] for r in rows} == set(range(150))
        files = list(tmp_path.glob("factors-*.jsonl"))
        assert len(files) == 1
        # query 已 flush → 磁盘行数完整
        assert len(_lines(files[0])) == 150
    finally:
        lg.close()


def test_close_flushes_small_buffer(tmp_path):
    lg = StructuredLogger(tmp_path, "INFO")
    for i in range(5):
        lg.log("system", "small", {"i": i})
    files = list(tmp_path.glob("system-*.jsonl"))
    assert files, "首次 log 即创建文件"
    lg.close()
    assert len(_lines(files[0])) == 5
    lg.close()  # 幂等
    # close 后不抛异常
    lg.log("system", "after close", {"x": 1})


def test_buffer_rotation_keeps_records_and_backups(tmp_path):
    # max_bytes 有 64KB 下限（既有设计）；发足够量触发轮转
    lg = StructuredLogger(tmp_path, "INFO", max_bytes=64 * 1024, backup_count=2)
    try:
        for i in range(1400):
            lg.log("factors", "x" * 80, {"i": i})
        rows = lg.query("factors", limit=2000)
        assert len(rows) >= 10  # 轮转只保留 backup_count 份 + 当前，不做全量断言
        assert max(r["data"]["i"] for r in rows) == 1399
        assert any(p.name.endswith(".1") for p in tmp_path.glob("factors-*.jsonl*"))
        # 每条已保留记录仍是合法 JSON（无半行/截断）
        for f in tmp_path.glob("factors-*.jsonl*"):
            _lines(f)
    finally:
        lg.close()


def test_concurrent_logs_not_lost_or_corrupted(tmp_path):
    lg = StructuredLogger(tmp_path, "INFO")

    def work(base):
        for i in range(60):
            lg.log("signals", "信号", {"i": base + i})

    try:
        ths = [threading.Thread(target=work, args=(k * 100,)) for k in range(4)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        rows = lg.query("signals", limit=500)
        assert len(rows) == 240
        assert {r["data"]["i"] for r in rows} == {k * 100 + i for k in range(4) for i in range(60)}
        for f in tmp_path.glob("signals-*.jsonl*"):
            _lines(f)
    finally:
        lg.close()
