"""历史 K 线本地缓存 + CSV 主格式 + 尾部读取 + live 热缓存（v5.2.1）。

存储
====
* **全量缓存（CSV 主格式）**：``<data_dir>/klines_cache/<source>/<symbol>/<timeframe>.csv``
  （UTF-8，首行 ``time,open,high,low,close,volume``，每行一根，时间严格升序；紧凑无多余空格）。
* 小元数据：``<timeframe>.meta.json``（schema_version/format/source/symbol/timeframe/updated_at_ms/
  last_sync_ms/first_time/last_time/count/history_complete/csv_bytes）；元数据仅作索引，
  ``csv_bytes``/``last_time`` 与 CSV 不一致时自动回退全量解析并修复；可解析但截断的 CSV
  默认 ``history_complete=False``，原 meta 保存在 ``.meta.evidence.json``，匹配的 backup/legacy 才可佐证恢复。
* **旧 JSON 兼容/懒迁移**：``<timeframe>.json``（v5.0 旧格式）仍可读；CSV 不存在时回退读取旧 JSON，
  首次成功读取后自动写 CSV + meta(+bak)，**迁移成功后删除旧 JSON**（仅一次，stats.migrations 计数），
  避免两种格式长期双份占用磁盘。CSV 损坏时亦可回退旧 JSON（若存在）并修复 CSV；否则忽略并回退网络（warning）。
* **live 热缓存（小文件）**：``<timeframe>.live.csv`` + ``<timeframe>.live.meta.json``；
  仅保留最近 ``live_tail_bars`` 上限内（默认 5000；按请求 limit+64 动态裁剪）；live 刷新只原子写
  这两个小文件，**绝不重写全量 CSV**。损坏/缺失时回退全量缓存尾部 seed。

语义（与 v5.0 保持一致）
========================
* **读缓存**：``last_time >= 当前未收盘 bar 时间`` 且 ``now - last_sync_ms <= sync_interval_sec``
  → 直接用本地切片，**零网络**。
* **时间戳增量**：缓存新鲜度不足但历史覆盖足够 → **只拉近期**（``gap + 2`` 根），按 time 合并
  （新覆盖同时间戳，未收盘 bar 更新）→ 写入 CSV+meta。
* **历史不足**：走原 OKX 分页/并行路径取全量目标，合并进缓存；all 仅在一次有效、达到目标时间且
  内部连续的 fetch 后 ``history_complete=True``，空/不足 fetch 不刷新 ``last_sync_ms``。
* **并发完整性**：full 读改写与 live flush 共用进程级 per-key ``RLock``；hot 合并按 ``TF_MS`` 检查每一个
  内部时间槽，有洞即 ``history_complete=False``。full 缺失时可由 hot 恢复 ``history_complete=False`` 底稿。
* **离线状态**：load/load_live 返回可选 ``offline/stale/cache_age_ms/last_ok_ms``，并始终提供
  ``cache_age_ms/last_sync_ms``；cache-only 使用 ``load_full_live_view`` 纯内存合并，文件哈希不变。
* **原子写**：CSV/meta 写同目录唯一 tmp → ``os.replace``（先 CSV 后 meta；meta 带 csv_bytes 校验）。
* **上限**：单文件 bars ≤ ``max_bars``（默认 300000）；``max_total_mb``（默认 256MB）按 mtime 淘汰
  最旧缓存文件（CSV/meta/旧 JSON/live 均计入并清理，当前写入文件除外）；``enabled=False`` 关闭。
* **配置**：``data_sources.klines_cache`` 或数据源块 ``klines_cache``：
  ``enabled`` / ``sync_interval_sec``（别名 ``ttl``/``ttl_sec``）/ ``max_bars`` / ``max_total_mb`` /
  ``live_refresh_interval_sec``（默认 1.0）/ ``live_tail_bars``（默认 5000）。
* **性能**（release 15m 246,654 bars 实测见交付报告）：CSV 全量 load/save 显著快于旧 JSON 全量路径；
  ``load_tail(..., limit=1500)`` 只从文件尾 seek/分块解析最后 N 行，约数毫秒。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import weakref
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

__all__ = [
    "KlineCacheStore",
    "read_klines_cached",
    "merge_klines",
    "resolve_cache_settings",
    "safe_path_component",
    "CSV_HEADER",
    "DEFAULT_SYNC_INTERVAL_SEC",
    "DEFAULT_MAX_BARS",
    "DEFAULT_MAX_TOTAL_MB",
    "LIVE_REFRESH_INTERVAL_SEC",
    "LIVE_TAIL_MAX_BARS",
    "LIVE_TAIL_BUFFER_BARS",
]

SCHEMA_VERSION = 1
CSV_HEADER = "time,open,high,low,close,volume"
DEFAULT_SYNC_INTERVAL_SEC = 30.0
DEFAULT_MAX_BARS = 300_000
DEFAULT_MAX_TOTAL_MB = 256.0
_RECENT_FETCH_MAX = 1000  # 近期增量超过该数量则回退原全量/窗口路径
_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]")

# live 热缓存（v5.2.1）
LIVE_REFRESH_INTERVAL_SEC = 1.0  # 后台增量刷新节流（≈ chart 1.2s 轮询；单飞 per key）
LIVE_TAIL_MAX_BARS = 5000  # 热缓存硬上限（覆盖 history_bars 常用 1500/2000；超过走全量/缓存 tail）
LIVE_TAIL_BUFFER_BARS = 64  # 热缓存 = 请求 limit + 64（再受上限约束）
_LIVE_MIN_TAIL = 256

_KEY_LOCK_LIMIT = 4096
# 锁注册表只持弱引用：调用方离开 with 后即可回收。正常驻留数量受 _KEY_LOCK_LIMIT 限制；
# 极端情况下若超过上限个锁同时被持有，则暂不淘汰活锁，避免同一 key 出现两把锁。
_KEY_LOCKS: "OrderedDict[str, weakref.ReferenceType[threading.RLock]]" = OrderedDict()
_KEY_LOCKS_GUARD = threading.Lock()


def _key_lock(key: str) -> threading.RLock:
    with _KEY_LOCKS_GUARD:
        ref = _KEY_LOCKS.get(key)
        lock = ref() if ref is not None else None
        if lock is None:
            lock = threading.RLock()
            _KEY_LOCKS[key] = weakref.ref(lock)
        else:
            _KEY_LOCKS.move_to_end(key)
        # 先清理已死引用；仍有大量活锁时允许短暂超过软上限，正确性优先。
        for existing_key, existing_ref in list(_KEY_LOCKS.items()):
            if existing_ref() is None:
                _KEY_LOCKS.pop(existing_key, None)
        while len(_KEY_LOCKS) > _KEY_LOCK_LIMIT:
            oldest_key = next(iter(_KEY_LOCKS))
            if _KEY_LOCKS[oldest_key]() is not None:
                break
            _KEY_LOCKS.pop(oldest_key, None)
        return lock


def safe_path_component(value: Any) -> str:
    """把 symbol / timeframe 等映射成安全文件名（保留常见字符；变化时附短哈希防碰撞）。"""
    text = str(value if value is not None else "")
    safe = _SAFE_RE.sub("_", text)
    if safe != text or safe in ("", ".", "..") or len(safe) > 80:
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
        safe = (safe[:60] or "x") + "__" + digest
    if safe in ("", ".", ".."):
        safe = "x__" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    return safe


def _to_num(value: Any) -> Optional[float]:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return num


def _bar_from_compact(row: Any) -> Optional[Dict[str, Any]]:
    """[t,o,h,l,c,v] 或 dict → 标准 K 线 dict；非法返回 None。"""
    try:
        if isinstance(row, dict):
            t = int(float(row["time"]))
            o = _to_num(row.get("open"))
            h = _to_num(row.get("high"))
            l = _to_num(row.get("low"))
            c = _to_num(row.get("close"))
            v = _to_num(row.get("volume", 0.0))
        elif isinstance(row, (list, tuple)) and len(row) >= 5:
            t = int(float(row[0]))
            o = _to_num(row[1])
            h = _to_num(row[2])
            l = _to_num(row[3])
            c = _to_num(row[4])
            v = _to_num(row[5]) if len(row) > 5 else 0.0
        else:
            return None
        if o is None or h is None or l is None or c is None or v is None:
            return None
        return {"time": t, "open": o, "high": h, "low": l, "close": c, "volume": v}
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def merge_klines(existing_bars: Iterable[Any], new_bars: Iterable[Any]) -> List[Dict[str, Any]]:
    """按 ``time`` 合并：新数据覆盖同时间戳（未收盘 bar 更新），升序、去重。"""
    by_time: Dict[int, Dict[str, Any]] = {}
    for source in (existing_bars or [], new_bars or []):
        for row in source:
            parsed = row if isinstance(row, dict) else None
            if parsed is None:
                parsed = _bar_from_compact(row)
                if parsed is None:
                    continue
            else:
                parsed = _bar_from_compact(parsed)
                if parsed is None:
                    continue
            by_time[int(parsed["time"])] = parsed
    return [by_time[t] for t in sorted(by_time.keys())]


def _timeframe_ms(timeframe: str) -> int:
    """缓存层自行解析常见周期，避免与数据源层形成循环依赖。"""
    try:
        from .timeframes import TF_MS

        return int(TF_MS.get(str(timeframe)) or 0)
    except Exception:
        return 0


def _has_gaps(bars: Iterable[Dict[str, Any]], tf_ms: int) -> bool:
    """按 TF_MS 检查内部连续性（首尾之外的洞才算；单根/未知周期不判断）。"""
    if int(tf_ms or 0) <= 0:
        return False
    previous: Optional[int] = None
    for bar in bars:
        current = int(bar["time"])
        if previous is not None and current - previous != int(tf_ms):
            return True
        previous = current
    return False


# --------------------------------------------------------------------------- CSV 编解码/尾部读取
def _format_csv(bars: Iterable[Dict[str, Any]]) -> str:
    """标准 bars → CSV 文本（表头 + 每行 time,open,high,low,close,volume；repr 保证 float 往返精确）。"""
    lines: List[str] = [CSV_HEADER]
    extend = lines.extend
    extend(
        "%d,%r,%r,%r,%r,%r"
        % (
            int(b["time"]),
            float(b["open"]),
            float(b["high"]),
            float(b["low"]),
            float(b["close"]),
            float(b.get("volume", 0.0) or 0.0),
        )
        for b in bars
    )
    return "\n".join(lines) + "\n"


def _parse_csv_text(text: str) -> List[Dict[str, Any]]:
    """CSV 全文 → bars（严格校验：6 列、有限数值、time 严格升序、非空）。损坏抛 ValueError。"""
    lines = text.split("\n")
    start = 0
    if lines and lines[0].strip() == CSV_HEADER:
        start = 1
    out: List[Dict[str, Any]] = []
    prev = -1
    for idx in range(start, len(lines)):
        line = lines[idx]
        if not line:
            continue
        parts = line.split(",")
        if len(parts) != 6:
            raise ValueError("CSV 第 %d 行字段数异常" % (idx + 1))
        t = int(parts[0])
        o = float(parts[1])
        h = float(parts[2])
        lo = float(parts[3])
        c = float(parts[4])
        v = float(parts[5])
        if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(lo) and math.isfinite(c) and math.isfinite(v)):
            raise ValueError("CSV 第 %d 行含非有限数值" % (idx + 1))
        if t <= prev:
            raise ValueError("CSV 时间未严格升序（第 %d 行）" % (idx + 1))
        prev = t
        out.append({"time": t, "open": o, "high": h, "low": lo, "close": c, "volume": v})
    if not out:
        raise ValueError("CSV 无数据行")
    return out


def _parse_csv_tail_lines(lines: List[bytes]) -> List[Dict[str, Any]]:
    """解析尾部字节行（升序校验为相对顺序；不要求从 -1 开始）。"""
    out: List[Dict[str, Any]] = []
    prev = -1
    for idx, raw in enumerate(lines):
        try:
            line = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
        except Exception:
            raise ValueError("CSV 尾部编码异常")
        line = line.strip()
        if not line or line == CSV_HEADER:
            continue
        parts = line.split(",")
        if len(parts) != 6:
            raise ValueError("CSV 尾部第 %d 行字段数异常" % (idx + 1))
        t = int(parts[0])
        o = float(parts[1])
        h = float(parts[2])
        lo = float(parts[3])
        c = float(parts[4])
        v = float(parts[5])
        if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(lo) and math.isfinite(c) and math.isfinite(v)):
            raise ValueError("CSV 尾部含非有限数值")
        if prev >= 0 and t <= prev:
            raise ValueError("CSV 尾部时间未严格升序")
        prev = t
        out.append({"time": t, "open": o, "high": h, "low": lo, "close": c, "volume": v})
    if not out:
        raise ValueError("CSV 尾部无数据")
    return out


def _read_csv_tail_lines(path: Path, n: int) -> List[bytes]:
    """从文件尾 seek/分块，仅返回最后 n 条完整数据行（不读取/解析全文）。"""
    size = path.stat().st_size
    if size <= 0:
        return []
    header_b = CSV_HEADER.encode("utf-8")
    chunk = max(64 * 1024, min(1024 * 1024, int(n) * 160 + 4096))
    with path.open("rb") as fh:
        while True:
            start = max(0, size - chunk)
            fh.seek(start)
            data = fh.read(size - start)
            lines = data.split(b"\n")
            if lines and lines[-1] == b"":
                lines.pop()
            body = lines
            if start > 0:
                if body:
                    body = body[1:]  # 去掉可能被截断的首行（多读一行的余量由循环补足）
            elif body and body[0].strip() == header_b:
                body = body[1:]
            if len(body) >= int(n) or start == 0:
                return body[-int(n):]
            chunk *= 2


# --------------------------------------------------------------------------- 工具
def _read_json_file(path: Path) -> Optional[Any]:
    try:
        raw = path.read_text(encoding="utf-8")
        return json.loads(raw)
    except FileNotFoundError:
        return None
    except Exception:
        return None


def resolve_cache_settings(
    data_dir: Optional[Any] = None,
    source_conf: Optional[Dict[str, Any]] = None,
    data_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """合并默认值 → ``<data_dir>/config/data_sources.json`` 的 ``klines_cache`` →
    显式 ``data_cfg.klines_cache`` → 数据源块 ``klines_cache``。"""
    settings: Dict[str, Any] = {
        "enabled": True,
        "sync_interval_sec": DEFAULT_SYNC_INTERVAL_SEC,
        "max_bars": DEFAULT_MAX_BARS,
        "max_total_mb": DEFAULT_MAX_TOTAL_MB,
        "live_refresh_interval_sec": LIVE_REFRESH_INTERVAL_SEC,
        "live_tail_bars": LIVE_TAIL_MAX_BARS,
    }
    blocks: List[Any] = []
    if data_dir:
        try:
            data_file = Path(data_dir) / "config" / "data_sources.json"
            raw = _read_json_file(data_file)
            if isinstance(raw, dict):
                blocks.append(raw.get("klines_cache"))
        except Exception:
            pass
    if isinstance(data_cfg, dict):
        blocks.append(data_cfg.get("klines_cache"))
    if isinstance(source_conf, dict):
        blocks.append(source_conf.get("klines_cache"))
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if "enabled" in block:
            settings["enabled"] = bool(block.get("enabled"))
        interval = block.get("sync_interval_sec", block.get("ttl_sec", block.get("ttl")))
        if interval is not None:
            try:
                settings["sync_interval_sec"] = max(0.0, float(interval))
            except (TypeError, ValueError):
                pass
        mb = block.get("max_bars")
        if mb is not None:
            try:
                settings["max_bars"] = max(1, min(int(mb), DEFAULT_MAX_BARS))
            except (TypeError, ValueError):
                pass
        mt = block.get("max_total_mb")
        if mt is not None:
            try:
                settings["max_total_mb"] = max(0.0, float(mt))
            except (TypeError, ValueError):
                pass
        lr = block.get("live_refresh_interval_sec", block.get("live_interval_sec"))
        if lr is not None:
            try:
                settings["live_refresh_interval_sec"] = max(0.0, min(float(lr), 30.0))
            except (TypeError, ValueError):
                pass
        lt = block.get("live_tail_bars", block.get("live_max_bars"))
        if lt is not None:
            try:
                settings["live_tail_bars"] = max(_LIVE_MIN_TAIL, min(int(lt), 10_000))
            except (TypeError, ValueError):
                pass
    return settings


class KlineCacheStore:
    """本地 K 线缓存存储（CSV 全量 + meta + live 小热缓存 + 原子写 + 旧 JSON 兼容）。"""

    def __init__(
        self,
        data_dir: Optional[Any],
        *,
        config: Optional[Dict[str, Any]] = None,
        logger: Any = None,
        clock: Optional[Callable[[], float]] = None,
        enabled: Optional[bool] = None,
        sync_interval_sec: Optional[float] = None,
        max_bars: Optional[int] = None,
        max_total_mb: Optional[float] = None,
        cache_dir: Optional[Any] = None,
    ) -> None:
        self.data_dir: Optional[Path] = Path(data_dir) if data_dir else None
        cfg = config if isinstance(config, dict) else {}
        self.enabled: bool = bool(cfg.get("enabled", True)) if enabled is None else bool(enabled)
        if self.data_dir is None:
            self.enabled = False
        try:
            self.sync_interval_sec: float = max(
                0.0,
                float(sync_interval_sec if sync_interval_sec is not None else cfg.get("sync_interval_sec", DEFAULT_SYNC_INTERVAL_SEC)),
            )
        except (TypeError, ValueError):
            self.sync_interval_sec = DEFAULT_SYNC_INTERVAL_SEC
        try:
            self.max_bars: int = max(1, int(max_bars if max_bars is not None else cfg.get("max_bars", DEFAULT_MAX_BARS)))
        except (TypeError, ValueError):
            self.max_bars = DEFAULT_MAX_BARS
        self.max_bars = min(self.max_bars, DEFAULT_MAX_BARS)
        try:
            self.max_total_mb: float = max(
                0.0, float(max_total_mb if max_total_mb is not None else cfg.get("max_total_mb", DEFAULT_MAX_TOTAL_MB))
            )
        except (TypeError, ValueError):
            self.max_total_mb = DEFAULT_MAX_TOTAL_MB
        try:
            self.live_refresh_interval_sec: float = max(
                0.0, min(float(cfg.get("live_refresh_interval_sec", LIVE_REFRESH_INTERVAL_SEC)), 30.0)
            )
        except (TypeError, ValueError):
            self.live_refresh_interval_sec = LIVE_REFRESH_INTERVAL_SEC
        try:
            self.live_tail_bars: int = max(
                _LIVE_MIN_TAIL, min(int(cfg.get("live_tail_bars", LIVE_TAIL_MAX_BARS)), 10_000)
            )
        except (TypeError, ValueError):
            self.live_tail_bars = LIVE_TAIL_MAX_BARS
        self._clock: Optional[Callable[[], float]] = clock if callable(clock) else None
        self.logger = logger
        self.cache_dir: Optional[Path] = (
            Path(cache_dir) if cache_dir else (self.data_dir / "klines_cache" if self.data_dir else None)
        )
        self._warned: set = set()
        self._lock = threading.RLock()
        self.stats: Dict[str, int] = {
            "loads": 0, "hits": 0, "misses": 0, "corrupt": 0, "saves": 0,
            "migrations": 0, "tail_reads": 0, "hits_tail": 0,
            "live_loads": 0, "live_hits": 0, "live_misses": 0, "live_saves": 0,
            "csv_loads": 0, "json_loads": 0,
        }

    # ------------------------------------------------------------ 基础
    def _now_ms(self) -> int:
        if self._clock is not None:
            try:
                value = float(self._clock())
                if value == value and value not in (float("inf"), float("-inf")):
                    return int(value * 1000.0) if value < 1e11 else int(value)
            except Exception:
                pass
        return int(time.time() * 1000)

    def _warn(self, message: str, **data: Any) -> None:
        try:
            if self.logger is not None and hasattr(self.logger, "warning"):
                self.logger.warning("klines_cache", message, data or None)
        except Exception:
            pass

    def _warn_once(self, key: Any, message: str, **data: Any) -> None:
        if len(self._warned) >= 2048:
            # 防止极端多 symbol/损坏文件让告警去重集合无限增长。
            self._warned.clear()
        k = ("once", key)
        if k in self._warned:
            return
        self._warned.add(k)
        self._warn(message, **data)

    # ------------------------------------------------------------ 路径
    def key_lock(self, source: str, symbol: str, timeframe: str) -> threading.RLock:
        """返回全进程统一的 per-key 重入锁；full 读改写与 live flush 必须共用。"""
        if self.cache_dir is not None:
            key = str(self.path_for(source, symbol, timeframe))
        else:
            key = "%s/%s/%s" % (source, symbol, timeframe)
        return _key_lock(key)

    def path_for(self, source: str, symbol: str, timeframe: str) -> Path:
        """全量缓存 CSV 路径（主格式）。"""
        assert self.cache_dir is not None
        return self.cache_dir / safe_path_component(source) / safe_path_component(symbol) / (
            safe_path_component(timeframe) + ".csv"
        )

    def legacy_json_path_for(self, source: str, symbol: str, timeframe: str) -> Path:
        """v5.0 旧 JSON 路径（只读兼容；成功迁移到 CSV+meta(+bak) 后删除）。"""
        return self.path_for(source, symbol, timeframe).with_suffix(".json")

    def meta_path_for(self, source: str, symbol: str, timeframe: str) -> Path:
        return self.path_for(source, symbol, timeframe).with_name(safe_path_component(timeframe) + ".meta.json")

    def meta_backup_path_for(self, source: str, symbol: str, timeframe: str) -> Path:
        """meta 冗余备份（极小文件；主 meta 丢失时可恢复 history_complete 等标志）。"""
        return self.path_for(source, symbol, timeframe).with_name(safe_path_component(timeframe) + ".meta.bak.json")

    def live_path_for(self, source: str, symbol: str, timeframe: str) -> Path:
        return self.path_for(source, symbol, timeframe).with_name(safe_path_component(timeframe) + ".live.csv")

    def live_meta_path_for(self, source: str, symbol: str, timeframe: str) -> Path:
        return self.path_for(source, symbol, timeframe).with_name(safe_path_component(timeframe) + ".live.meta.json")

    def meta_evidence_path_for(self, source: str, symbol: str, timeframe: str) -> Path:
        """最近一次无效 meta 的只读证据（单文件覆盖，避免无限累积）。"""
        return self.path_for(source, symbol, timeframe).with_name(safe_path_component(timeframe) + ".meta.evidence.json")

    # ------------------------------------------------------------ 元数据
    @staticmethod
    def _meta_matches(raw: Any, source: str, symbol: str, timeframe: str, *, allow_live: bool = False) -> bool:
        if not isinstance(raw, dict):
            return False
        try:
            if int(raw.get("schema_version") or 0) != SCHEMA_VERSION:
                return False
        except Exception:
            return False
        if (
            str(raw.get("source") or "") != str(source)
            or str(raw.get("symbol") or "") != str(symbol)
            or str(raw.get("timeframe") or "") != str(timeframe)
        ):
            return False
        if not allow_live and str(raw.get("kind") or "") == "live":
            return False
        return True

    @staticmethod
    def _standard_meta(meta: Dict[str, Any]) -> Dict[str, Any]:
        out = {
            "schema_version": SCHEMA_VERSION,
            "source": str(meta.get("source") or ""),
            "symbol": str(meta.get("symbol") or ""),
            "timeframe": str(meta.get("timeframe") or ""),
            "updated_at_ms": int(meta.get("updated_at_ms") or 0),
            "last_sync_ms": int(meta.get("last_sync_ms") or meta.get("updated_at_ms") or 0),
            "first_time": int(meta.get("first_time") or 0),
            "last_time": int(meta.get("last_time") or 0),
            "count": int(meta.get("count") or 0),
            "history_complete": bool(meta.get("history_complete")),
        }
        last_sync = int(out["last_sync_ms"] or 0)
        out["last_ok_ms"] = int(meta.get("last_ok_ms") or last_sync or 0)
        out["cache_age_ms"] = max(0, int(meta.get("cache_age_ms") or 0))
        if "offline" in meta:
            out["offline"] = bool(meta.get("offline"))
        if "stale" in meta:
            out["stale"] = bool(meta.get("stale"))
        return out

    def _annotate_meta(self, meta: Dict[str, Any], now_ms: Optional[int] = None) -> Dict[str, Any]:
        """补充供 controller/UI 使用的缓存状态字段；不修改磁盘。"""
        out = dict(meta)
        now = int(now_ms if now_ms is not None else self._now_ms())
        last_sync = int(out.get("last_sync_ms") or out.get("last_ok_ms") or out.get("updated_at_ms") or 0)
        out["last_sync_ms"] = last_sync
        out["last_ok_ms"] = int(out.get("last_ok_ms") or last_sync or 0)
        out["cache_age_ms"] = max(0, now - last_sync) if last_sync > 0 else 0
        stale_by_age = last_sync <= 0 or out["cache_age_ms"] > int(self.sync_interval_sec * 1000.0)
        tf_ms = _timeframe_ms(str(out.get("timeframe") or ""))
        if tf_ms > 0:
            now_bar = (now // tf_ms) * tf_ms
            stale_by_age = stale_by_age or int(out.get("last_time") or 0) < now_bar
        out["stale"] = bool(out.get("stale")) or stale_by_age
        out.setdefault("offline", False)
        return out

    def _write_meta(self, meta_path: Path, meta: Dict[str, Any], *, write_backup: bool = True) -> None:
        text = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
        backup_path = meta_path.with_name(meta_path.name.replace(".meta.json", ".meta.bak.json"))
        tmp = meta_path.with_name("%s.tmp-%d-%d" % (meta_path.name, os.getpid(), threading.get_ident()))
        tmp_bak = backup_path.with_name("%s.tmp-%d-%d" % (backup_path.name, os.getpid(), threading.get_ident()))
        try:
            with self._lock:
                meta_path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(text, encoding="utf-8")
                os.replace(str(tmp), str(meta_path))
                if write_backup:
                    try:
                        tmp_bak.write_text(text, encoding="utf-8")
                        os.replace(str(tmp_bak), str(backup_path))
                    except Exception:
                        try:
                            if tmp_bak.exists():
                                tmp_bak.unlink()
                        except Exception:
                            pass
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass
            raise

    def _preserve_meta_evidence(
        self, source: str, symbol: str, timeframe: str, raw_meta: Any, reason: str
    ) -> None:
        """修复 meta 前保留原值，便于审计截断/损坏原因（每 key 仅一个证据文件）。"""
        if raw_meta is None:
            return
        try:
            path = self.meta_evidence_path_for(source, symbol, timeframe)
            entry = {"reason": str(reason), "observed_at_ms": self._now_ms(), "meta": raw_meta}
            history: List[Dict[str, Any]] = []
            existing = _read_json_file(path)
            if isinstance(existing, dict):
                prior = existing.get("history")
                if isinstance(prior, list):
                    history.extend([item for item in prior if isinstance(item, dict)][-3:])
                elif existing.get("meta") is not None:
                    history.append(existing)
            history.append(entry)
            payload = dict(entry)
            payload["history"] = history[-4:]
            with self._lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name("%s.tmp-%d-%d" % (path.name, os.getpid(), threading.get_ident()))
                tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                os.replace(str(tmp), str(path))
        except Exception:
            pass

    def _atomic_write_csv(
        self, csv_path: Path, meta_path: Path, bars: List[Dict[str, Any]], meta: Dict[str, Any]
    ) -> Dict[str, Any]:
        """原子写 CSV（先）→ meta（后）；meta.csv_bytes 用于尾部读取校验。"""
        data = _format_csv(bars).encode("utf-8")
        meta = dict(meta)
        meta["schema_version"] = SCHEMA_VERSION
        meta["format"] = "csv"
        meta["csv_bytes"] = len(data)
        tmp = csv_path.with_name("%s.tmp-%d-%d" % (csv_path.name, os.getpid(), threading.get_ident()))
        try:
            with self._lock:
                csv_path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(data)
                os.replace(str(tmp), str(csv_path))
                self._write_meta(meta_path, meta)
            return meta
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except Exception:
                pass
            raise

    # ------------------------------------------------------------ 全量读写
    def _load_legacy_json(
        self, path: Path, source: str, symbol: str, timeframe: str
    ) -> Optional[Dict[str, Any]]:
        """读取 v5.0 旧 JSON（本方法不改文件；调用方成功迁移后删除旧 JSON）。"""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            self.stats["corrupt"] += 1
            key = ("corrupt-json", str(path))
            if key not in self._warned:
                self._warned.add(key)
                self._warn("旧 JSON 缓存损坏，已忽略并回退网络：%s" % path.name, error=type(exc).__name__)
            return None
        try:
            if not isinstance(raw, dict) or int(raw.get("schema_version") or 0) != SCHEMA_VERSION:
                raise ValueError("schema_version")
            if (
                str(raw.get("source") or "") != str(source)
                or str(raw.get("symbol") or "") != str(symbol)
                or str(raw.get("timeframe") or "") != str(timeframe)
            ):
                raise ValueError("meta mismatch")
            bars: List[Dict[str, Any]] = []
            for row in raw.get("bars") or []:
                parsed = _bar_from_compact(row)
                if parsed is None:
                    raise ValueError("bad bar")
                bars.append(parsed)
            bars = merge_klines(bars, [])
            if not bars:
                raise ValueError("empty bars")
            if len(bars) > self.max_bars:
                bars = bars[-self.max_bars:]
            meta = {
                "schema_version": SCHEMA_VERSION,
                "source": str(source),
                "symbol": str(symbol),
                "timeframe": str(timeframe),
                "updated_at_ms": int(raw.get("updated_at_ms") or 0),
                "last_sync_ms": int(raw.get("last_sync_ms") or raw.get("updated_at_ms") or 0),
                "first_time": int(bars[0]["time"]),
                "last_time": int(bars[-1]["time"]),
                "count": len(bars),
                "history_complete": bool(raw.get("history_complete")),
                "bars": bars,
            }
            self.stats["json_loads"] += 1
            return meta
        except Exception as exc:
            self.stats["corrupt"] += 1
            key = ("invalid-json", str(path))
            if key not in self._warned:
                self._warned.add(key)
                self._warn("旧 JSON 缓存内容无效，已忽略并回退网络：%s" % path.name, error=str(exc)[:80])
            return None

    def _migrate_legacy(self, meta: Dict[str, Any]) -> None:
        """旧 JSON → CSV 懒迁移（只写一次；成功后删除旧 JSON，避免 2× 磁盘/预算）。"""
        bars = list(meta.get("bars") or [])
        if not bars:
            return
        source, symbol, timeframe = meta["source"], meta["symbol"], meta["timeframe"]
        csv_path = self.path_for(source, symbol, timeframe)
        meta_path = self.meta_path_for(source, symbol, timeframe)
        try:
            file_meta = self._standard_meta(meta)
            file_meta["kind"] = "full"
            self._atomic_write_csv(csv_path, meta_path, bars, file_meta)
            self.stats["migrations"] += 1
            # 数据已安全落到 CSV+meta(+bak)；迁移成功后移除旧 JSON（避免 12.66MB+13.77MB 双份计入预算）
            try:
                legacy = self.legacy_json_path_for(source, symbol, timeframe)
                if legacy.is_file():
                    legacy.unlink()
            except Exception:
                pass
        except Exception as exc:
            self._warn("旧 JSON 缓存迁移 CSV 失败（不影响读取）：%s" % csv_path.name, error=str(exc)[:100])

    def _read_meta_with_backup(
        self, source: str, symbol: str, timeframe: str
    ) -> Tuple[Optional[Dict[str, Any]], bool]:
        """读取 meta；主 meta 缺失/不匹配时回退 ``.meta.bak.json``；返回 (meta, 是否来自备份)。"""
        raw = _read_json_file(self.meta_path_for(source, symbol, timeframe))
        if self._meta_matches(raw, source, symbol, timeframe):
            return raw, False
        bak = _read_json_file(self.meta_backup_path_for(source, symbol, timeframe))
        if self._meta_matches(bak, source, symbol, timeframe):
            return bak, True
        return None, False

    @staticmethod
    def _meta_csv_matches(raw: Any, bars: List[Dict[str, Any]], csv_bytes: int) -> bool:
        if not isinstance(raw, dict) or not bars:
            return False
        try:
            return (
                int(raw.get("count") or -1) == len(bars)
                and int(raw.get("first_time") or -1) == int(bars[0]["time"])
                and int(raw.get("last_time") or -1) == int(bars[-1]["time"])
                and int(raw.get("csv_bytes") or -1) == int(csv_bytes)
            )
        except (TypeError, ValueError):
            return False

    def load(
        self, source: str, symbol: str, timeframe: str, *, persist: bool = True
    ) -> Optional[Dict[str, Any]]:
        """读取全量缓存（CSV 优先；旧 JSON 回退+懒迁移；损坏→None + warning）。

        ``persist=False`` 用于 cache-only：只读解析，不修复 meta、不迁移/删除旧 JSON。
        可解析但被截断的 CSV 只要 count/first/last/csv_bytes 任一不一致，默认
        ``history_complete=False``；只有与当前 CSV 完全匹配的 backup/legacy 才能恢复该标志。
        """
        if not self.enabled or self.cache_dir is None:
            return None
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            csv_path = self.path_for(source, symbol, timeframe)
            meta_path = self.meta_path_for(source, symbol, timeframe)
            legacy = self.legacy_json_path_for(source, symbol, timeframe)
            self.stats["loads"] += 1
            if csv_path.is_file():
                try:
                    bars = _parse_csv_text(csv_path.read_text(encoding="utf-8"))
                    actual_bytes = csv_path.stat().st_size
                    raw_primary = _read_json_file(meta_path)
                    raw_backup = _read_json_file(self.meta_backup_path_for(source, symbol, timeframe))
                    raw_meta: Optional[Dict[str, Any]] = None
                    from_backup = False
                    for candidate, is_backup in ((raw_primary, False), (raw_backup, True)):
                        if self._meta_matches(candidate, source, symbol, timeframe) and self._meta_csv_matches(
                            candidate, bars, actual_bytes
                        ):
                            raw_meta = candidate
                            from_backup = is_backup
                            break
                    now_ms = self._now_ms()
                    repaired = False
                    if raw_meta is not None:
                        if raw_primary is not None and raw_primary != raw_meta and persist:
                            self._preserve_meta_evidence(source, symbol, timeframe, raw_primary, "csv_meta_mismatch")
                        updated = int(raw_meta.get("updated_at_ms") or 0)
                        sync_at = int(raw_meta.get("last_sync_ms") or updated or 0)
                        hc = bool(raw_meta.get("history_complete"))
                        if hc and _has_gaps(bars, _timeframe_ms(timeframe)):
                            hc = False
                            repaired = True
                            if persist:
                                self._preserve_meta_evidence(source, symbol, timeframe, raw_meta, "csv_internal_gap")
                            self._warn_once(
                                ("csv-hole", str(csv_path)),
                                "CSV 缓存内部存在空洞，history_complete=False：%s" % csv_path.name,
                            )
                    else:
                        # 不以 count>=max_bars 推断完整：截断/写中断同样可能达到上限。
                        hc = False
                        updated = 0
                        sync_at = 0
                        src = "csv"
                        if legacy.is_file():
                            legacy_meta = self._load_legacy_json(legacy, source, symbol, timeframe)
                            if legacy_meta is not None:
                                legacy_bars = list(legacy_meta.get("bars") or [])
                                if legacy_bars == bars:
                                    hc = bool(legacy_meta.get("history_complete"))
                                    updated = int(legacy_meta.get("updated_at_ms") or 0) or now_ms
                                    sync_at = int(legacy_meta.get("last_sync_ms") or updated or 0)
                                    src = "legacy"
                        if src == "csv":
                            try:
                                updated = int(csv_path.stat().st_mtime * 1000) or now_ms
                            except Exception:
                                updated = now_ms
                            sync_at = updated
                        if persist and raw_primary is not None:
                            self._preserve_meta_evidence(source, symbol, timeframe, raw_primary, "csv_meta_mismatch")
                        if persist and raw_backup is not None and raw_backup != raw_primary:
                            self._preserve_meta_evidence(source, symbol, timeframe, raw_backup, "csv_backup_mismatch")
                        self._warn_once(
                            ("meta-lost", str(csv_path)),
                            "缓存 meta 缺失/无效，已按 CSV 修复（history_complete=%s，来源=%s）" % (hc, src),
                            path=csv_path.name, count=len(bars), history_complete=hc, source=src,
                        )
                        repaired = True
                    original_count = len(bars)
                    if len(bars) > self.max_bars:
                        bars = bars[-self.max_bars:]
                        repaired = True
                    meta = {
                        "schema_version": SCHEMA_VERSION,
                        "source": source,
                        "symbol": symbol,
                        "timeframe": timeframe,
                        "updated_at_ms": updated,
                        "last_sync_ms": sync_at,
                        "last_ok_ms": int(raw_meta.get("last_ok_ms") or sync_at or 0) if raw_meta else int(sync_at or 0),
                        "offline": bool(raw_meta.get("offline")) if raw_meta else False,
                        "first_time": int(bars[0]["time"]),
                        "last_time": int(bars[-1]["time"]),
                        "count": len(bars),
                        "history_complete": hc,
                        "bars": bars,
                    }
                    if persist and original_count != len(bars):
                        saved = self.save(
                            source, symbol, timeframe, bars,
                            history_complete=hc, now_ms=now_ms, synced_at_ms=sync_at, premerged=True,
                        )
                        if saved is not None:
                            out = dict(meta)
                            out.update(saved)
                            out["bars"] = bars
                            self.stats["csv_loads"] += 1
                            self.stats["hits"] += 1
                            return self._annotate_meta(out, now_ms)
                        self.stats["csv_loads"] += 1
                        self.stats["hits"] += 1
                        return self._annotate_meta(meta, now_ms)
                    if persist and (repaired or from_backup):
                        try:
                            fm = self._standard_meta(meta)
                            fm["kind"] = "full"
                            fm["format"] = "csv"
                            fm["csv_bytes"] = actual_bytes
                            self._write_meta(meta_path, fm)
                        except Exception:
                            pass
                    self.stats["csv_loads"] += 1
                    self.stats["hits"] += 1
                    return self._annotate_meta(meta, now_ms)
                except Exception as exc:
                    self.stats["corrupt"] += 1
                    key = ("corrupt-csv", str(csv_path))
                    if key not in self._warned:
                        self._warned.add(key)
                        self._warn("CSV 缓存损坏，已忽略并回退：%s" % csv_path.name, error=str(exc)[:80])
                    if legacy.is_file():
                        meta = self._load_legacy_json(legacy, source, symbol, timeframe)
                        if meta is not None:
                            csv_ts = 0
                            rm = _read_json_file(meta_path) or _read_json_file(self.meta_backup_path_for(source, symbol, timeframe))
                            if self._meta_matches(rm, source, symbol, timeframe):
                                csv_ts = int(rm.get("updated_at_ms") or 0)
                            if csv_ts <= 0:
                                try:
                                    csv_ts = int(csv_path.stat().st_mtime * 1000)
                                except Exception:
                                    csv_ts = 0
                            if int(meta.get("updated_at_ms") or 0) >= csv_ts:
                                if persist:
                                    self._migrate_legacy(meta)
                                self.stats["hits"] += 1
                                return self._annotate_meta(meta)
                            self._warn_once(
                                ("legacy-older", str(csv_path)),
                                "CSV 损坏且旧 JSON 更旧，拒绝用旧数据覆盖（回退网络重拉）：%s" % csv_path.name,
                                path=csv_path.name,
                            )
                    return None
            if legacy.is_file():
                meta = self._load_legacy_json(legacy, source, symbol, timeframe)
                if meta is not None:
                    if persist:
                        self._migrate_legacy(meta)
                    self.stats["hits"] += 1
                    return self._annotate_meta(meta)
            self.stats["misses"] += 1
            return None

    def save(
        self,
        source: str,
        symbol: str,
        timeframe: str,
        bars: Iterable[Any],
        *,
        history_complete: Optional[bool] = None,
        now_ms: Optional[int] = None,
        synced_at_ms: Optional[int] = None,
        premerged: bool = False,
        offline: bool = False,
        stale: Optional[bool] = None,
    ) -> Optional[Dict[str, Any]]:
        """原子写 CSV+meta（主格式）；返回标准 meta（不含 bars）。

        ``premerged=True``：调用方已 merge_klines 排序去重（避免重复 merge 开销；热路径用）。
        """
        if not self.enabled or self.cache_dir is None:
            return None
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            merged = list(bars) if premerged else merge_klines(bars, [])
            if not merged:
                return None
            if len(merged) > self.max_bars:
                merged = merged[-self.max_bars:]
            hc = bool(history_complete)
            if hc and _has_gaps(merged, _timeframe_ms(timeframe)):
                hc = False
                self._warn_once(
                    ("save-hole", source, symbol, timeframe),
                    "全量缓存内部存在空洞，history_complete=False：%s %s" % (symbol, timeframe),
                )
            now = int(now_ms if now_ms is not None else self._now_ms())
            sync_at = int(synced_at_ms if synced_at_ms is not None else now)
            csv_path = self.path_for(source, symbol, timeframe)
            meta_path = self.meta_path_for(source, symbol, timeframe)
            file_meta = {
                "schema_version": SCHEMA_VERSION,
                "kind": "full",
                "source": source,
                "symbol": symbol,
                "timeframe": timeframe,
                "updated_at_ms": now,
                "last_sync_ms": sync_at,
                "last_ok_ms": sync_at,
                "cache_age_ms": 0,
                "offline": bool(offline),
                "stale": bool(stale),
                "first_time": int(merged[0]["time"]),
                "last_time": int(merged[-1]["time"]),
                "count": len(merged),
                "history_complete": hc,
            }
            try:
                written = self._atomic_write_csv(csv_path, meta_path, merged, file_meta)
                self.stats["saves"] += 1
                with self._lock:
                    self._prune_locked(keep={
                        str(csv_path), str(meta_path),
                        str(self.meta_backup_path_for(source, symbol, timeframe)),
                        str(self.meta_evidence_path_for(source, symbol, timeframe)),
                    })
            except Exception as exc:
                self._warn("缓存写入失败（不影响本次行情返回）：%s" % csv_path.name, error=str(exc)[:120])
                return None
            return self._annotate_meta(self._standard_meta(written), now)

    # ------------------------------------------------------------ 尾部读取
    def load_tail(
        self, source: str, symbol: str, timeframe: str, limit: int = 1500, *, persist: bool = True
    ) -> Optional[Dict[str, Any]]:
        """只读最近 limit 根（CSV 尾部分块 seek；不解析全量）。返回 meta+bars（bars=尾部）。

        * meta 缺失/陈旧/csv_bytes 不匹配/尾部损坏 → 回退 ``load()``（一次全量；旧 JSON 也在此迁移）。
        * 文件尾部正常时**不调用** ``load()``，不读 246k 全文。
        """
        if not self.enabled or self.cache_dir is None:
            return None
        try:
            n = max(1, min(int(limit), self.max_bars))
        except (TypeError, ValueError):
            n = min(1500, self.max_bars)
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            csv_path = self.path_for(source, symbol, timeframe)
            meta_path = self.meta_path_for(source, symbol, timeframe)
            self.stats["tail_reads"] += 1
            if not csv_path.is_file():
                meta = self.load(source, symbol, timeframe, persist=persist)
                if meta is None:
                    return None
                bars = list(meta.get("bars") or [])[-n:]
                out = {k: v for k, v in meta.items() if k != "bars"}
                out["bars"] = bars
                out["tail_count"] = len(bars)
                return out
            try:
                raw_meta, from_backup = self._read_meta_with_backup(source, symbol, timeframe)
                size = csv_path.stat().st_size
                if raw_meta is None:
                    raise ValueError("meta missing/invalid")
                if int(raw_meta.get("csv_bytes") or -1) != int(size):
                    raise ValueError("meta csv_bytes mismatch")
                last_expected = int(raw_meta.get("last_time") or 0)
                if last_expected <= 0:
                    raise ValueError("meta last_time invalid")
                lines = _read_csv_tail_lines(csv_path, n)
                bars = _parse_csv_tail_lines(lines)
                if not bars or int(bars[-1]["time"]) != last_expected:
                    raise ValueError("tail last_time mismatch")
                meta_count = int(raw_meta.get("count") or 0)
                if meta_count <= 0 or meta_count < len(bars) or (n >= meta_count and len(bars) != meta_count):
                    raise ValueError("meta count mismatch")
                if meta_count == len(bars) and int(raw_meta.get("first_time") or -1) != int(bars[0]["time"]):
                    raise ValueError("meta first_time mismatch")
                hc = bool(raw_meta.get("history_complete"))
                if hc and _has_gaps(bars, _timeframe_ms(timeframe)):
                    raise ValueError("tail internal gap")
                meta = {
                    "schema_version": SCHEMA_VERSION,
                    "source": source,
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "updated_at_ms": int(raw_meta.get("updated_at_ms") or 0),
                    "last_sync_ms": int(raw_meta.get("last_sync_ms") or raw_meta.get("updated_at_ms") or 0),
                    "first_time": int(raw_meta.get("first_time") or bars[0]["time"]),
                    "last_time": last_expected,
                    "count": int(raw_meta.get("count") or 0),
                    "history_complete": hc,
                    "bars": bars,
                    "tail_count": len(bars),
                }
                self.stats["hits_tail"] += 1
                if from_backup and persist:
                    try:
                        self._write_meta(meta_path, raw_meta)
                    except Exception:
                        pass
                return self._annotate_meta(meta)
            except Exception:
                meta = self.load(source, symbol, timeframe, persist=persist)
                if meta is None:
                    return None
                bars = list(meta.get("bars") or [])[-n:]
                out = {k: v for k, v in meta.items() if k != "bars"}
                out["bars"] = bars
                out["tail_count"] = len(bars)
                return out

    def tail(
        self, source: str, symbol: str, timeframe: str, limit: int = 1500, *, persist: bool = True
    ) -> Optional[Dict[str, Any]]:
        """``load_tail`` 的别名。"""
        return self.load_tail(source, symbol, timeframe, limit, persist=persist)

    # ------------------------------------------------------------ live 热缓存（小 CSV）
    def load_live(self, source: str, symbol: str, timeframe: str) -> Optional[Dict[str, Any]]:
        """读取 live 热缓存（小 CSV 全读；缺失/损坏 → None，由调用方回退全量尾部 seed）。"""
        if not self.enabled or self.cache_dir is None:
            return None
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            self.stats["live_loads"] += 1
            path = self.live_path_for(source, symbol, timeframe)
            meta_path = self.live_meta_path_for(source, symbol, timeframe)
            if not path.is_file():
                self.stats["live_misses"] += 1
                return None
            try:
                bars = _parse_csv_text(path.read_text(encoding="utf-8"))
                raw_meta = _read_json_file(meta_path)
                raw_meta_ok = self._meta_matches(raw_meta, source, symbol, timeframe, allow_live=True)
                if raw_meta_ok:
                    updated = int(raw_meta.get("updated_at_ms") or 0)
                    sync_at = int(raw_meta.get("last_sync_ms") or updated or 0)
                    hc = bool(raw_meta.get("history_complete"))
                    if not self._meta_csv_matches(raw_meta, bars, path.stat().st_size):
                        hc = False
                        self._warn_once(
                            ("live-meta-mismatch", str(path)),
                            "live 元数据与 CSV 不一致，history_complete=False：%s" % path.name,
                        )
                    if hc and _has_gaps(bars, _timeframe_ms(timeframe)):
                        hc = False
                else:
                    st = path.stat()
                    updated = int(getattr(st, "st_mtime", 0) * 1000) or self._now_ms()
                    sync_at = updated
                    hc = False
                if len(bars) > self.max_bars:
                    bars = bars[-self.max_bars:]
                meta = {
                    "schema_version": SCHEMA_VERSION,
                    "source": source,
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "updated_at_ms": updated,
                    "last_sync_ms": sync_at,
                    "last_ok_ms": int(raw_meta.get("last_ok_ms") or sync_at or 0) if raw_meta_ok else int(sync_at or 0),
                    "offline": bool(raw_meta.get("offline")) if raw_meta_ok else False,
                    "first_time": int(bars[0]["time"]),
                    "last_time": int(bars[-1]["time"]),
                    "count": len(bars),
                    "history_complete": hc,
                    "bars": bars,
                    "live": True,
                }
                self.stats["live_hits"] += 1
                return self._annotate_meta(meta)
            except Exception as exc:
                self.stats["corrupt"] += 1
                key = ("corrupt-live", str(path))
                if key not in self._warned:
                    self._warned.add(key)
                    self._warn("live 热缓存损坏，回退全量缓存尾部：%s" % path.name, error=str(exc)[:80])
                return None

    def save_live(
        self,
        source: str,
        symbol: str,
        timeframe: str,
        bars: Iterable[Any],
        *,
        synced_at_ms: Optional[int] = None,
        now_ms: Optional[int] = None,
        history_complete: Optional[bool] = None,
        keep_bars: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """只原子写小热缓存 CSV+meta（≤ min(max_bars, live_tail_bars, keep_bars)）；不写全量。"""
        if not self.enabled or self.cache_dir is None:
            return None
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            merged = merge_klines(bars, [])
            if not merged:
                return None
            cap = max(1, min(int(self.max_bars), int(self.live_tail_bars)))
            if keep_bars is not None:
                try:
                    cap = max(1, min(cap, int(keep_bars)))
                except (TypeError, ValueError):
                    pass
            if len(merged) > cap:
                merged = merged[-cap:]
            hc = bool(history_complete)
            if hc and _has_gaps(merged, _timeframe_ms(timeframe)):
                hc = False
                self._warn_once(
                    ("live-hole", source, symbol, timeframe),
                    "live 热缓存内部存在空洞，history_complete=False：%s %s" % (symbol, timeframe),
                )
            now = int(now_ms if now_ms is not None else self._now_ms())
            sync_at = int(synced_at_ms if synced_at_ms is not None else now)
            path = self.live_path_for(source, symbol, timeframe)
            meta_path = self.live_meta_path_for(source, symbol, timeframe)
            file_meta = {
                "schema_version": SCHEMA_VERSION,
                "kind": "live",
                "source": source,
                "symbol": symbol,
                "timeframe": timeframe,
                "updated_at_ms": now,
                "last_sync_ms": sync_at,
                "last_ok_ms": sync_at,
                "cache_age_ms": 0,
                "offline": False,
                "stale": False,
                "first_time": int(merged[0]["time"]),
                "last_time": int(merged[-1]["time"]),
                "count": len(merged),
                "history_complete": hc,
                "tail_limit": cap,
            }
            try:
                written = self._atomic_write_csv(path, meta_path, merged, file_meta)
                self.stats["live_saves"] += 1
            except Exception as exc:
                self._warn("live 热缓存写入失败（不影响本地返回）：%s" % path.name, error=str(exc)[:100])
                return None
            return self._annotate_meta(self._standard_meta(written), now)

    def load_full_live_view(
        self, source: str, symbol: str, timeframe: str
    ) -> Optional[Dict[str, Any]]:
        """只读合并 full+live 视图（cache-only 用）：绝不修复 meta、迁移 JSON 或写 CSV。"""
        if not self.enabled or self.cache_dir is None:
            return None
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            full = self.load(source, symbol, timeframe, persist=False)
            live = self.load_live(source, symbol, timeframe)
            full_bars = list(full.get("bars") or []) if full else []
            live_bars = list(live.get("bars") or []) if live else []
            if full_bars:
                if not live_bars:
                    return full
                live_updated = int(live.get("updated_at_ms") or 0)
                full_updated = int(full.get("updated_at_ms") or 0)
                if int(live_bars[-1]["time"]) < int(full_bars[-1]["time"]) and live_updated <= full_updated:
                    return full
                merged = merge_klines(full_bars, live_bars)[-self.max_bars:]
                hc = bool(full.get("history_complete")) and not _has_gaps(merged, _timeframe_ms(timeframe))
                out = {k: v for k, v in full.items() if k != "bars"}
                out.update(
                    {
                        "updated_at_ms": max(full_updated, live_updated),
                        "last_sync_ms": max(int(full.get("last_sync_ms") or 0), int(live.get("last_sync_ms") or 0)),
                        "first_time": int(merged[0]["time"]),
                        "last_time": int(merged[-1]["time"]),
                        "count": len(merged),
                        "history_complete": hc,
                        "bars": merged,
                        "live_merged": True,
                    }
                )
                return self._annotate_meta(out)
            if live_bars:
                out = {k: v for k, v in live.items() if k != "bars"}
                out.update(
                    {
                        "history_complete": False,
                        "count": len(live_bars),
                        "first_time": int(live_bars[0]["time"]),
                        "last_time": int(live_bars[-1]["time"]),
                        "bars": live_bars[-self.max_bars:],
                        "full_available": False,
                        "live_merged": True,
                    }
                )
                return self._annotate_meta(out)
            return full

    def ensure_full_from_live(
        self, source: str, symbol: str, timeframe: str, *, now_ms: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """full 缺失/损坏时用 valid hot 创建全量底稿（``history_complete=False``）。

        已有可读 full 返回 None；成功返回标准 meta，失败返回 None。用于首次 full save 失败后的恢复。
        """
        if not self.enabled or self.cache_dir is None:
            return None
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            if self.load(source, symbol, timeframe) is not None:
                return None
            live = self.load_live(source, symbol, timeframe)
            if not live or not live.get("bars"):
                return None
            now = int(now_ms if now_ms is not None else self._now_ms())
            saved = self.save(
                source, symbol, timeframe, list(live["bars"]),
                history_complete=False, now_ms=now,
                synced_at_ms=int(live.get("last_sync_ms") or now), premerged=True,
            )
            if saved is not None:
                self._warn_once(
                    ("full-from-live", source, symbol, timeframe),
                    "全量缓存缺失，已用 live 热缓存恢复底稿（history_complete=False）：%s %s" % (symbol, timeframe),
                )
            return saved

    def merge_live_into_full(
        self, source: str, symbol: str, timeframe: str, *, now_ms: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        """把 hot 合并回全量 CSV（统一 per-key 锁；full 缺失时先由 hot 恢复底稿）。

        按 TF_MS 检查合并后的每一个内部时间槽；有洞则 ``history_complete=False`` 并告警。
        """
        if not self.enabled or self.cache_dir is None:
            return None
        source, symbol, timeframe = str(source), str(symbol), str(timeframe)
        with self.key_lock(source, symbol, timeframe):
            live_path = self.live_path_for(source, symbol, timeframe)
            if not live_path.is_file():
                return None
            try:
                live = self.load_live(source, symbol, timeframe)
                if not live or not live.get("bars"):
                    return None
                live_bars = list(live["bars"])
                meta = self.load(source, symbol, timeframe)
                if not meta or not meta.get("bars"):
                    return self.ensure_full_from_live(source, symbol, timeframe, now_ms=now_ms)
                full_bars = list(meta["bars"])
                merged = merge_klines(full_bars, live_bars)
                if len(merged) > self.max_bars:
                    merged = merged[-self.max_bars:]
                live_updated = int(live.get("updated_at_ms") or 0)
                if merged == full_bars and live_updated <= int(meta.get("updated_at_ms") or 0):
                    return None
                hc = bool(meta.get("history_complete"))
                if _has_gaps(merged, _timeframe_ms(timeframe)):
                    hc = False
                    self._warn_once(
                        ("hot-hole", str(self.path_for(source, symbol, timeframe))),
                        "热缓存合并后内部存在空洞，history_complete=False（all 将补齐）：%s %s" % (symbol, timeframe),
                        live_first=int(live_bars[0]["time"]), full_last=int(full_bars[-1]["time"]),
                    )
                now = int(now_ms if now_ms is not None else self._now_ms())
                sync_at = max(int(meta.get("last_sync_ms") or 0), int(live.get("last_sync_ms") or 0))
                return self.save(
                    source, symbol, timeframe, merged,
                    history_complete=hc, now_ms=now, synced_at_ms=sync_at, premerged=True,
                )
            except Exception as exc:
                self._warn("合并热缓存回全量失败（不影响读取）：%s" % str(exc)[:100])
                return None

    # ------------------------------------------------------------ 清理 / 裁剪
    def _cache_files(self) -> List[Path]:
        if self.cache_dir is None or not self.cache_dir.exists():
            return []
        out: List[Path] = []
        try:
            for p in self.cache_dir.rglob("*"):
                if p.is_file() and p.suffix in (".csv", ".json"):
                    out.append(p)
        except Exception:
            pass
        return out

    def _prune_locked(self, keep: Any = None) -> None:
        """按 cache-key 组（同 source/symbol/tf 的 CSV/meta/meta.bak/live/旧 JSON）整体淘汰。

        避免只删 meta 或 live 而留下半组文件；当前写入 key 同组全部保留。
        """
        if self.max_total_mb <= 0 or self.cache_dir is None:
            return
        keep_set: Set[str] = set()
        if isinstance(keep, str):
            keep_set = {keep}
        elif keep:
            try:
                keep_set = {str(x) for x in keep}
            except Exception:
                keep_set = set()
        try:
            files = self._cache_files()
            groups: Dict[Tuple[str, str], List[Path]] = {}
            for p in files:
                key = (str(p.parent), p.name.split(".", 1)[0])
                groups.setdefault(key, []).append(p)
            total = sum(p.stat().st_size for p in files)
            limit = int(self.max_total_mb * 1024 * 1024)
            if total <= limit:
                return
            keep_groups: Set[Tuple[str, str]] = set()
            for key, ps in groups.items():
                if any(str(p) in keep_set for p in ps):
                    keep_groups.add(key)

            def _group_mtime(item: Tuple[Tuple[str, str], List[Path]]) -> Tuple[float, str]:
                ps = item[1]
                try:
                    return (max(p.stat().st_mtime for p in ps), str(item[0]))
                except Exception:
                    return (0.0, str(item[0]))

            for key, ps in sorted(groups.items(), key=_group_mtime):
                if total <= limit:
                    break
                if key in keep_groups:
                    continue
                for old in ps:
                    try:
                        sz = old.stat().st_size
                        old.unlink()
                        total -= sz
                    except Exception:
                        pass
        except Exception:
            pass

    def clear(self) -> int:
        """删除全部缓存文件（CSV/meta/旧 JSON/live）；返回删除数量。"""
        removed = 0
        for p in self._cache_files():
            try:
                p.unlink()
                removed += 1
            except Exception:
                pass
        return removed

    def stats_dict(self) -> Dict[str, Any]:
        return dict(self.stats)

    # ------------------------------------------------------------ 判断工具
    @staticmethod
    def is_fresh(
        meta: Optional[Dict[str, Any]], now_ms: int, tf_ms: int, sync_interval_sec: float = DEFAULT_SYNC_INTERVAL_SEC
    ) -> bool:
        """缓存最新 bar ≥ 当前未收盘 bar 时间，且距上次同步 ≤ sync_interval_sec。"""
        if not meta or not tf_ms or tf_ms <= 0:
            return False
        try:
            now_bar = (int(now_ms) // int(tf_ms)) * int(tf_ms)
            last_time = int(meta.get("last_time") or 0)
            last_sync = int(meta.get("last_sync_ms") or 0)
            if last_time < now_bar:
                return False
            if bool(meta.get("stale")):
                return False
            if last_sync <= 0:
                return False
            age = int(now_ms) - last_sync
            return 0 <= age <= int(max(0.0, float(sync_interval_sec)) * 1000)
        except Exception:
            return False

    @staticmethod
    def needs_history_backfill(meta: Optional[Dict[str, Any]], bars_requested: int, *, all_mode: bool = False,
                               max_bars: int = DEFAULT_MAX_BARS) -> bool:
        """历史覆盖是否不足（需要走原全量/分页路径补历史）。"""
        if not meta:
            return True
        count = int(meta.get("count") or 0)
        if all_mode:
            return not (bool(meta.get("history_complete")) or count >= int(max_bars))
        return count < max(1, int(bars_requested))


def read_klines_cached(
    store: KlineCacheStore,
    *,
    source: str,
    symbol: str,
    timeframe: str,
    limit: int,
    all_mode: bool,
    closed_only: bool,
    end_time: Optional[int],
    now_ms: int,
    tf_ms: int,
    fetch_recent: Callable[[int], List[Any]],
    fetch_full: Callable[[Optional[int], bool], List[Any]],
    max_bars: int = DEFAULT_MAX_BARS,
    sync_interval_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """带本地缓存的时间戳增量读取（DS / controller all-history 共用；live 非 all 走 controller 热缓存）。

    ``fetch_recent(n)``：取最近 n 根（含未收盘）；``fetch_full(fetch_n_or_none, all_mode)``：
    走原来的全量/窗口/单请求路径（``all_mode=True`` 时参数为 None）。
    返回 ``{"bars": [...], "state": "cache"|"recent"|"full", "network": bool}``。
    """
    # v5.2.1：max_bars 入参真正参与截断/保存（有效上限 = min(入参, store.max_bars)）
    cap = max(1, min(max(1, int(max_bars)), int(store.max_bars)))
    limit = max(1, min(int(limit), cap))
    interval = store.sync_interval_sec if sync_interval_sec is None else float(sync_interval_sec)
    lock = store.key_lock(source, symbol, timeframe)
    tf_ms_i = int(tf_ms)
    now_bar = (int(now_ms) // tf_ms_i) * tf_ms_i
    target_time = now_bar
    if end_time is not None:
        target_time = min(now_bar, (int(end_time) // tf_ms_i) * tf_ms_i)

    # closed_only 所需原始根数：多留 1 根未收盘；≤1000 请求仍遵守旧上限（1000 根最多 999 已收盘）
    if closed_only:
        req_raw = min(limit + 1, 1000) if limit <= 1000 else limit + 1
    else:
        req_raw = limit

    def _view(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = bars
        if end_time is not None:
            out = [b for b in out if int(b["time"]) <= int(end_time)]
        if closed_only:
            out = [b for b in out if int(b["time"]) + tf_ms_i <= int(now_ms)]
        return out

    def _fresh(meta: Optional[Dict[str, Any]]) -> bool:
        if not meta:
            return False
        if end_time is not None:
            return False
        return KlineCacheStore.is_fresh(meta, now_ms, tf_ms, interval)

    def _complete(meta: Optional[Dict[str, Any]]) -> bool:
        if not meta:
            return False
        if all_mode:
            return bool(meta.get("history_complete")) or int(meta.get("count") or 0) >= cap
        return int(meta.get("count") or 0) >= int(req_raw)

    def _satisfied(v: List[Dict[str, Any]], raw_count: int) -> bool:
        """缓存/合并结果是否足以返回：all 恒可；否则需满 limit；1000 根上限场景允许 999 已收盘。"""
        if all_mode:
            return True
        if len(v) >= limit:
            return True
        if closed_only and limit <= 1000 and int(raw_count) >= 1000:
            return True
        return False

    def _trim(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return bars[-cap:] if len(bars) > cap else bars

    def _valid_fetch(rows: Any, previous_last: int = 0) -> List[Dict[str, Any]]:
        """空/不足/倒退 fetch 不得刷新 last_sync 或宣称 fresh/complete。"""
        parsed = merge_klines(rows or [], [])
        if not parsed:
            return []
        if int(parsed[-1]["time"]) < int(target_time):
            return []
        if previous_last > 0 and int(parsed[-1]["time"]) < int(previous_last):
            return []
        return parsed

    def _save_validated(
        merged: List[Dict[str, Any]],
        fetched: List[Dict[str, Any]],
        history_complete: bool,
        *,
        full_all: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """所有写盘路径的统一闸门：非空、达到目标时间、末根不倒退、连续性决定 hc。"""
        if not fetched or not merged:
            return None
        old_last = int(meta.get("last_time") or 0) if meta else 0
        if int(merged[-1]["time"]) < int(target_time) or int(merged[-1]["time"]) < old_last:
            return None
        hc = bool(history_complete)
        if _has_gaps(merged, tf_ms_i):
            hc = False
        if full_all:
            # 全量补拉若只覆盖缓存尾部，不能把原本不完整的历史升级为 complete。
            if cache_bars and int(fetched[0]["time"]) > int(cache_bars[0]["time"]):
                hc = False
            else:
                hc = not _has_gaps(merged, tf_ms_i)
        return store.save(
            source, symbol, timeframe, merged,
            history_complete=hc, now_ms=now_ms, synced_at_ms=now_ms, premerged=True,
        )

    def _fallback(rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        available = _view(cache_bars if cache_bars else (rows or []))
        return {"bars": available if all_mode else available[-limit:], "state": "cache", "network": True}

    with lock:
        # v5.2.1：读前把 hot 热缓存中较新的 bars 合并回全量（all/backtest 与 live 不脱节）
        try:
            store.merge_live_into_full(source, symbol, timeframe)
        except Exception:
            pass
        meta = store.load(source, symbol, timeframe)
        cache_bars: List[Dict[str, Any]] = list(meta["bars"]) if meta else []
        force_incomplete = False

        # 1) 离线可命中：新鲜（或历史区间 end_time 且覆盖够）
        if meta is not None:
            if end_time is not None:
                if all_mode and _complete(meta):
                    return {"bars": _view(cache_bars), "state": "cache", "network": False}
                if not all_mode:
                    v_end = _view(cache_bars)
                    if len(v_end) >= limit:
                        return {"bars": v_end[-limit:], "state": "cache", "network": False}
            elif _fresh(meta):
                v = _view(cache_bars)
                if all_mode:
                    # all：fresh 也不得返回不完整缓存（hc=False 且 count<cap 视为未完成，交给全量补齐）
                    if _complete(meta):
                        return {"bars": v, "state": "cache", "network": False}
                elif _satisfied(v, len(cache_bars)):
                    # closed_only：若缓存恰好 limit 根且末根未收盘 → v 少 1 根，不得直接返回；
                    # 仅 1000 根上限（最多 999）这一旧语义例外。
                    return {"bars": v[-limit:], "state": "cache", "network": False}

        # 2) 历史覆盖足够但需增量：只拉近期（gap + 2）；gap 大时增量补 gap+2（不整段重拉全量）
        if meta is not None and _complete(meta) and end_time is None:
            gap = max(0, (now_bar - int(meta.get("last_time") or 0)) // tf_ms_i)
            n_recent = int(gap) + 2
            if n_recent <= _RECENT_FETCH_MAX:
                fetched = _valid_fetch(fetch_recent(max(2, n_recent)), int(meta.get("last_time") or 0))
                rows = fetched
                merged = _trim(merge_klines(cache_bars, fetched))
                v = _view(merged)
                if fetched and _satisfied(v, len(merged)):
                    old_last = int(meta.get("last_time") or 0)
                    connected = int(fetched[0]["time"]) <= old_last + tf_ms_i
                    if all_mode and not connected:
                        fetched_all = _valid_fetch(fetch_full(None, True), old_last)
                        if not fetched_all:
                            return _fallback()
                        merged_all = _trim(merge_klines(cache_bars, fetched_all))
                        _save_validated(merged_all, fetched_all, True, full_all=True)
                        return {"bars": _view(merged_all), "state": "full", "network": True}
                    _save_validated(
                        merged, fetched,
                        bool(meta.get("history_complete")) if connected else False,
                    )
                    return {"bars": v if all_mode else v[-limit:], "state": "recent", "network": True}
                # 否则（如 closed_only 缓存恰好不足）落 step3 补足
            else:
                # 缺口 > _RECENT_FETCH_MAX：只增量取 gap+2（由 fetch_full 按其分页/并行能力取），
                # 不再用 limit+1 根覆盖旧段（那会留洞却仍标 history_complete=True）。
                fetch_target = min(int(gap) + 2, cap)
                fetched = _valid_fetch(fetch_full(fetch_target, False), int(meta.get("last_time") or 0))
                rows = fetched
                merged = _trim(merge_klines(cache_bars, fetched))
                parsed_rows = fetched
                oldest_new = int(parsed_rows[0]["time"]) if parsed_rows else None
                old_last = int(meta.get("last_time") or 0)
                connected = bool(
                    oldest_new is not None and (old_last <= 0 or oldest_new <= old_last + tf_ms_i)
                )
                v = _view(merged)
                if fetched and connected and _satisfied(v, len(merged)):
                    _save_validated(
                        merged, fetched,
                        bool(meta.get("history_complete")) if connected else False,
                    )
                    if not all_mode:
                        return {"bars": v[-limit:], "state": "recent", "network": True}
                    return {"bars": v if all_mode else v[-limit:], "state": "recent", "network": True}
                if all_mode:
                    # 增量结果不足以衔接缺口 → 回退一次完整 all fetch（不返回带洞的 all）
                    fetched_all = _valid_fetch(fetch_full(None, True), old_last)
                    if not fetched_all:
                        return _fallback()
                    merged2 = _trim(merge_klines(cache_bars, fetched_all))
                    _save_validated(merged2, fetched_all, True, full_all=True)
                    return {"bars": _view(merged2), "state": "full", "network": True}
                # 非 all：本次只补尾部；若没衔接上则不再宣称历史完整（下次 all 走全量补齐）
                force_incomplete = not connected
                if fetched and _satisfied(v, len(merged)):
                    _save_validated(merged, fetched, False)
                    return {"bars": v[-limit:], "state": "recent", "network": True}
                # 落入 step3 继续尝试满足当前 limit

        # 3) 历史不足 / 近期窗口过大：走原全量/窗口路径
        if all_mode:
            fetched = _valid_fetch(fetch_full(None, True), int(meta.get("last_time") or 0) if meta else 0)
            if not fetched:
                return _fallback()
            merged = _trim(merge_klines(cache_bars, fetched))
            _save_validated(merged, fetched, True, full_all=True)
            return {"bars": _view(merged), "state": "full", "network": True}

        if closed_only:
            if limit <= 1000:
                fetch_n = min(limit + 1, 1000)
            else:
                fetch_n = min(limit + 1, cap)
        else:
            fetch_n = min(limit, cap)
        fetched = _valid_fetch(fetch_full(int(fetch_n), False), int(meta.get("last_time") or 0) if meta else 0)
        rows = fetched
        merged = _trim(merge_klines(cache_bars, fetched))
        hc = bool(meta.get("history_complete")) if meta else False
        if force_incomplete:
            hc = False
        v = _view(merged)
        if not fetched or not _satisfied(v, len(merged)):
            return _fallback(fetched or None)
        _save_validated(merged, fetched, hc)
        return {"bars": v[-limit:], "state": "full", "network": True}
