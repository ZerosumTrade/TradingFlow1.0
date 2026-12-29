"""结构化 JSONL 日志模块。

* 按类别分文件：market / factors / signals / orders / risk / backtest / system / errors；
* 每行一条 JSON，UTF-8，落地磁盘后才返回；
* 单文件超过阈值自动轮转（保留 backup_count 个 .1/.2... 历史文件）；
* ``query`` 返回按时间倒序的最新记录，供 UI 日志面板读取。

日志中禁止写入 API Key / Secret / Passphrase 等敏感信息（由调用方负责脱敏）。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import atexit
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .utils import now_ms, utc_iso

LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
DEFAULT_CATEGORIES = [
    "system", "market", "factors", "signals", "orders", "risk", "backtest", "errors",
]


class StructuredLogger:
    def __init__(
        self,
        logs_dir: Any,
        level: str = "INFO",
        max_bytes: int = 4 * 1024 * 1024,
        backup_count: int = 2,
    ) -> None:
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.level = str(level or "INFO").upper()
        self.max_bytes = max(64 * 1024, int(max_bytes or 4 * 1024 * 1024))
        self.backup_count = max(0, int(backup_count or 0))
        self._lock = threading.RLock()
        self._seq = 0
        # v4.5：日志缓冲。回测 16k×4 每 bar 因子/信号日志约 18 万条，旧实现每条
        # open/stat/flush/close 一次 → 占回测时长 80%+；这里按类别复用文件句柄并
        # 批量缓冲（>=64 条或 0.5s 或 ERROR 即 flush；query/close 强制 flush），
        # 日志内容/格式/轮转不变。
        self._handles: Dict[Path, Any] = {}
        self._sizes: Dict[Path, int] = {}
        self._dirty = 0
        self._last_flush = time.monotonic()
        self._closed = False
        try:
            atexit.register(self.close)
        except Exception:
            pass

    # ---------------------------------------------------------------- 写入
    def _threshold(self) -> int:
        return LEVELS.get(self.level, 20)

    def _rotate_if_needed(self, path: Path, incoming: int) -> None:
        try:
            if not path.exists() or path.stat().st_size + incoming <= self.max_bytes:
                return
        except OSError:
            return
        if self.backup_count <= 0:
            try:
                path.unlink()
            except OSError:
                pass
            return
        for idx in range(self.backup_count, 0, -1):
            src = path.with_name(f"{path.name}.{idx - 1}") if idx > 1 else path
            dst = path.with_name(f"{path.name}.{idx}")
            try:
                if src.exists():
                    if dst.exists():
                        dst.unlink()
                    os.replace(src, dst)
            except OSError:
                pass

    def log(
        self,
        category: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        level: str = "INFO",
    ) -> Optional[Dict[str, Any]]:
        lvl = str(level or "INFO").upper()
        if LEVELS.get(lvl, 20) < self._threshold():
            return None
        category = str(category or "system").strip().lower().replace(" ", "_")
        # 防止路径穿越
        category = "".join(ch for ch in category if ch.isalnum() or ch in ("_", "-")) or "system"
        ts_ms = now_ms()
        record: Dict[str, Any] = {
            "ts": utc_iso(ts_ms),
            "ts_ms": ts_ms,
            "level": lvl,
            "category": category,
            "message": str(message),
            "data": data if isinstance(data, dict) else ({} if data is None else {"value": data}),
        }
        line = json.dumps(record, ensure_ascii=False, default=str, separators=(",", ":")) + "\n"
        raw = line.encode("utf-8")
        with self._lock:
            if self._closed:
                return record
            self._seq += 1
            day = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).strftime("%Y%m%d")
            path = self.logs_dir / f"{category}-{day}.jsonl"
            try:
                size = self._sizes.get(path)
                if size is None:
                    try:
                        size = path.stat().st_size
                    except OSError:
                        size = 0
                    self._sizes[path] = size
                if size + len(raw) > self.max_bytes:
                    self._close_handle(path)
                    self._rotate_if_needed(path, len(raw))
                    try:
                        size = path.stat().st_size
                    except OSError:
                        size = 0
                    self._sizes[path] = size
                fh = self._handles.get(path)
                if fh is None:
                    fh = path.open("ab", buffering=64 * 1024)
                    self._handles[path] = fh
                fh.write(raw)
                self._sizes[path] = size + len(raw)
                self._dirty += 1
                now_mono = time.monotonic()
                if lvl in ("ERROR", "CRITICAL") or self._dirty >= 64 or (now_mono - self._last_flush) >= 0.5:
                    self._flush_locked()
            except OSError as exc:
                # 日志失败不应导致交易/服务主流程崩溃；退回 stderr 提示一次。
                self._close_handle(path)
                try:
                    sys.stderr.write(f"[logger] 无法写入 {path}: {exc}\n")
                except Exception:
                    pass
        return record

    # ---------------------------------------------------------------- 缓冲刷新
    def _close_handle(self, path: Path) -> None:
        fh = self._handles.pop(path, None)
        if fh is not None:
            try:
                fh.flush()
            except Exception:
                pass
            try:
                fh.close()
            except Exception:
                pass

    def _flush_locked(self) -> None:
        for fh in list(self._handles.values()):
            try:
                fh.flush()
            except Exception:
                pass
        self._dirty = 0
        self._last_flush = time.monotonic()

    def flush(self) -> None:
        """强制把缓冲区写入磁盘（query/关闭/回测结束时调用）。"""
        with self._lock:
            self._flush_locked()

    def close(self) -> None:
        """刷新并关闭全部日志句柄（幂等；进程退出/AppController.shutdown 调用）。"""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for path in list(self._handles.keys()):
                self._close_handle(path)
            self._handles.clear()
            self._dirty = 0

    def debug(self, category: str, message: str, data: Optional[Dict[str, Any]] = None):
        return self.log(category, message, data, "DEBUG")

    def info(self, category: str, message: str, data: Optional[Dict[str, Any]] = None):
        return self.log(category, message, data, "INFO")

    def warning(self, category: str, message: str, data: Optional[Dict[str, Any]] = None):
        return self.log(category, message, data, "WARNING")

    def error(
        self,
        category: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        exc: Optional[BaseException] = None,
    ):
        payload: Dict[str, Any] = dict(data or {})
        if exc is not None:
            payload.setdefault("error_type", type(exc).__name__)
            payload.setdefault("error", str(exc))
        return self.log(category, message, payload, "ERROR")

    def exception(self, category: str, message: str, exc: BaseException, data: Optional[Dict[str, Any]] = None):
        return self.error(category, message, data, exc=exc)

    # ---------------------------------------------------------------- 读取
    def _read_records(self, path: Path, max_lines: int = 0) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
        except OSError:
            return rows
        if max_lines > 0:
            lines = lines[-max_lines:]
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    rows.append(item)
            except json.JSONDecodeError:
                continue
        return rows

    def _files_for(self, category: Optional[str]) -> List[Path]:
        if category and category not in ("all", "*"):
            patterns = [f"{category}-*.jsonl*"]
        else:
            patterns = ["*.jsonl*"]
        files: List[Path] = []
        for pat in patterns:
            files.extend(self.logs_dir.glob(pat))
        # 按修改时间升序，稍后倒序读取
        files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0)
        return files

    def query(
        self,
        category: Optional[str] = None,
        limit: int = 200,
        level: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """返回最新在前（ts_ms 降序）的日志记录。"""
        # 先刷新缓冲区，保证刚写入/刚回测的日志立即可读。
        with self._lock:
            self._flush_locked()
        limit = max(1, min(int(limit or 200), 2000))
        category = None if category in (None, "", "all", "*") else str(category).lower()
        files = self._files_for(category)
        min_level = LEVELS.get(str(level).upper(), 0) if level else 0
        collected: List[Dict[str, Any]] = []
        # 从最新文件向前读取，够 limit 条即可提前停（仍按 ts 排序）。
        per_file = limit * 2
        for path in reversed(files):
            name = path.name
            if category and not (name.startswith(category + "-")):
                continue
            rows = self._read_records(path, max_lines=per_file)
            for row in rows:
                if category and row.get("category") != category:
                    continue
                if min_level and LEVELS.get(str(row.get("level", "INFO")).upper(), 20) < min_level:
                    continue
                collected.append(row)
            if len(collected) >= limit * 3 and len(files) > 1:
                break
        collected.sort(key=lambda r: (int(r.get("ts_ms") or 0), str(r.get("ts") or "")), reverse=True)
        return collected[:limit]

    def categories(self) -> List[str]:
        found = set(DEFAULT_CATEGORIES)
        for path in self.logs_dir.glob("*.jsonl*"):
            stem = path.name.split("-", 1)[0]
            if stem:
                found.add(stem)
        return sorted(found)

    def stats(self) -> Dict[str, Any]:
        files = list(self.logs_dir.glob("*.jsonl*"))
        return {
            "dir": str(self.logs_dir),
            "files": len(files),
            "bytes": sum(p.stat().st_size for p in files if p.exists()),
            "categories": self.categories(),
        }
