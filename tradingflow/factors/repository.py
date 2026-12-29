"""方案与回测结果仓库（文件持久化 + 自动热重载）。

目录布局::

    <schemes_dir>/<scheme_id>.json                 方案（结构见 docs/contracts.md §3.2）
    <results_dir>/<scheme_id>/<result_id>.json     回测结果（完整 result 对象）

热重载：每次读取都重新扫描目录、按文件内容摘要（sha1）判断是否变化，因此外部直接
新增 / 修改 / 删除文件后，下一次调用即可看到，无需重启或显式 refresh。

``save_scheme`` 只做最基本的 id / 结构检查（防止路径穿越）；完整的因子、参数、信号逻辑
校验由 :class:`tradingflow.factors.engine.FactorEngine` 负责。若构造仓库时传入 ``engine=``，
``save_scheme`` 与 ``import_scheme`` 会自动做完整校验并抛 ``FactorValidationError``。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..utils import atomic_write_json, new_id, utc_iso
from .engine import SCHEME_ID_RE
from .errors import (
    FactorValidationError,
    RepositoryError,
    SchemeExistsError,
    SchemeNotFoundError,
)

_SAFE_FILE_RE = re.compile(r"[^A-Za-z0-9_.-]+")
_RESULT_SUMMARY_KEYS = (
    "result_id",
    "scheme_id",
    "scheme_name",
    "created_at",
    "started_at",
    "finished_at",
    "duration_ms",
    "symbols",
    "timeframe",
    "bars",
    "source",
    "source_is_demo",
    "config",
    "metrics",
)


def _parse_time_ms(value: Any) -> Optional[int]:
    """把 ISO 字符串 / 秒 / 毫秒转成 UTC 毫秒；无法解析返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
        if numeric <= 0:
            return None
        if numeric >= 1e11:  # 毫秒时间戳
            return int(numeric)
        return int(numeric * 1000.0)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return _parse_time_ms(float(text))
        except ValueError:
            pass
        candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
        try:
            dt = datetime.fromisoformat(candidate)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000.0)
    return None


class FactorRepository:
    """方案 CRUD、导入导出、结果持久化；文件变更自动生效。"""

    def __init__(
        self,
        schemes_dir: Any,
        results_dir: Any,
        logger: Any = None,
        max_results_per_scheme: int = 20,
        engine: Any = None,
        known_symbols: Optional[List[str]] = None,
    ) -> None:
        self.schemes_dir = Path(schemes_dir)
        self.results_dir = Path(results_dir)
        self.logger = logger
        try:
            self.max_results_per_scheme = int(max_results_per_scheme)
        except (TypeError, ValueError):
            self.max_results_per_scheme = 20
        self.engine = engine
        self.known_symbols = list(known_symbols) if known_symbols is not None else None
        self._lock = threading.RLock()
        self._scheme_cache: Dict[str, Tuple[str, Any]] = {}
        self._result_cache: Dict[str, Tuple[str, Any]] = {}
        self._warned_bad: set = set()
        try:
            self.schemes_dir.mkdir(parents=True, exist_ok=True)
            self.results_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------------ 日志 / 基础
    def _log(
        self,
        level: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        category: str = "factors",
    ) -> None:
        logger = self.logger
        if logger is None:
            return
        fn = getattr(logger, level, None)
        if fn is None:
            return
        payload: Dict[str, Any] = {"module": "factors"}
        if data:
            payload.update(data)
        try:
            fn(category, message, payload)
        except TypeError:
            try:
                fn(message)
            except Exception:
                pass
        except Exception:
            pass

    @staticmethod
    def _valid_id(scheme_id: Any) -> bool:
        return isinstance(scheme_id, str) and bool(SCHEME_ID_RE.match(scheme_id))

    def _read_cached(
        self,
        cache: Dict[str, Tuple[str, Any]],
        path: Path,
        kind: str,
    ) -> Optional[Any]:
        """按内容摘要缓存读取 JSON；文件不存在 / 损坏返回 None。"""
        try:
            raw = path.read_bytes()
        except OSError:
            return None
        digest = hashlib.sha1(raw).hexdigest()
        key = str(path)
        cached = cache.get(key)
        if cached is not None and cached[0] == digest:
            return copy.deepcopy(cached[1])
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except Exception as exc:
            if digest not in self._warned_bad:
                self._warned_bad.add(digest)
                self._log(
                    "warning",
                    f"{kind}文件解析失败，已跳过：{path.name}",
                    {"error": str(exc), "file": path.name},
                )
            return None
        cache[key] = (digest, data)
        return copy.deepcopy(data)

    # ------------------------------------------------------------------ 方案扫描
    def _scan_schemes(self) -> Dict[str, Dict[str, Any]]:
        """扫描 schemes 目录 → {scheme_id: {path, data, mtime_ns}}（按文件名排序）。"""
        found: Dict[str, Dict[str, Any]] = {}
        try:
            paths = sorted(
                (p for p in self.schemes_dir.glob("*.json") if p.is_file()),
                key=lambda p: p.name.lower(),
            )
        except OSError:
            paths = []
        current = {str(path) for path in paths}
        with self._lock:
            for path in paths:
                data = self._read_cached(self._scheme_cache, path, "方案")
                if not isinstance(data, dict):
                    continue
                scheme_id = data.get("id")
                if not isinstance(scheme_id, str) or not scheme_id:
                    scheme_id = path.stem
                if scheme_id in found:
                    self._log(
                        "warning",
                        f"方案 id 重复，已忽略后出现的文件：{path.name}",
                        {"scheme_id": scheme_id},
                    )
                    continue
                try:
                    mtime_ns = path.stat().st_mtime_ns
                except OSError:
                    mtime_ns = 0
                found[scheme_id] = {"path": path, "data": data, "mtime_ns": int(mtime_ns)}
            for key in list(self._scheme_cache.keys()):
                if key not in current:
                    self._scheme_cache.pop(key, None)
        return found

    # ------------------------------------------------------------------ 方案 CRUD
    def list_schemes(self) -> List[Dict[str, Any]]:
        """方案摘要列表（不含 factors/signals），合并最新回测 metrics。"""
        schemes = self._scan_schemes()
        summaries: List[Dict[str, Any]] = []
        for scheme_id, entry in schemes.items():
            data = entry["data"]
            factors = data.get("factors") if isinstance(data.get("factors"), list) else []
            signals = data.get("signals") if isinstance(data.get("signals"), dict) else {}
            summary: Dict[str, Any] = {
                key: copy.deepcopy(value)
                for key, value in data.items()
                if key not in ("factors", "signals")
            }
            summary["id"] = scheme_id
            summary["factor_count"] = len(factors)
            summary["enabled_factor_count"] = sum(
                1
                for factor in factors
                if isinstance(factor, dict) and factor.get("enabled", True) is not False
            )
            summary["signal_count"] = len(signals)
            updated_ms = _parse_time_ms(data.get("updated_at"))
            file_ms = int(entry["mtime_ns"] // 1_000_000)
            if updated_ms is None:
                updated_ms = file_ms
            summary["updated_at"] = utc_iso(updated_ms)
            summary["updated_at_ms"] = updated_ms
            latest = self.latest_result(scheme_id)
            if latest is not None:
                metrics = latest.get("metrics")
                summary["latest_metrics"] = copy.deepcopy(metrics) if isinstance(metrics, dict) else None
                summary["latest_result_id"] = latest.get("result_id")
                summary["latest_result_at"] = latest.get("created_at")
            else:
                summary["latest_metrics"] = None
                summary["latest_result_id"] = None
                summary["latest_result_at"] = None
            summaries.append(summary)
        return summaries

    def _require_existing_scheme(self, scheme_id: Any) -> Dict[str, Any]:
        if not self._valid_id(scheme_id):
            raise SchemeNotFoundError(str(scheme_id))
        schemes = self._scan_schemes()
        entry = schemes.get(scheme_id)
        if entry is None:
            raise SchemeNotFoundError(str(scheme_id))
        return entry

    def get_scheme(self, scheme_id: str) -> Dict[str, Any]:
        """返回完整方案（含 factors/signals）；不存在或 id 非法 → SchemeNotFoundError。"""
        entry = self._require_existing_scheme(scheme_id)
        return copy.deepcopy(entry["data"])

    def scheme_exists(self, scheme_id: str) -> bool:
        if not self._valid_id(scheme_id):
            return False
        try:
            return scheme_id in self._scan_schemes()
        except OSError:
            return False

    def _validate_for_write(self, scheme: Any) -> Dict[str, Any]:
        if not isinstance(scheme, dict):
            raise FactorValidationError(["方案必须是 JSON 对象"])
        scheme_id = scheme.get("id")
        if not self._valid_id(scheme_id):
            raise FactorValidationError(
                ["方案 id 非法：需为 2–48 位小写字母、数字、下划线或连字符，且以字母或数字开头"]
            )
        if self.engine is not None:
            errors = self.engine.validate_scheme(scheme, self.known_symbols)
            if errors:
                raise FactorValidationError(errors)
        return scheme

    def save_scheme(self, scheme: Dict[str, Any]) -> Dict[str, Any]:
        """原子写入方案；返回存储后的副本。非法 id（或传入 engine 时校验失败）抛错。"""
        self._validate_for_write(scheme)
        scheme_id = str(scheme["id"])
        data = copy.deepcopy(scheme)
        path = self.schemes_dir / f"{scheme_id}.json"
        with self._lock:
            try:
                self.schemes_dir.mkdir(parents=True, exist_ok=True)
                atomic_write_json(path, data)
            except OSError as exc:
                raise RepositoryError(
                    f"保存方案失败：{exc}", code="SCHEME_WRITE_FAILED", details={"scheme_id": scheme_id}
                )
            self._scheme_cache.pop(str(path), None)
        self._log("info", "方案已保存", {"scheme_id": scheme_id})
        return copy.deepcopy(data)

    def delete_scheme(self, scheme_id: str) -> bool:
        """删除方案文件（关联回测结果保留，避免误删历史）；不存在 → SchemeNotFoundError。"""
        entry = self._require_existing_scheme(scheme_id)
        path: Path = entry["path"]
        with self._lock:
            try:
                path.unlink()
            except FileNotFoundError:
                raise SchemeNotFoundError(str(scheme_id))
            except OSError as exc:
                raise RepositoryError(
                    f"删除方案失败：{exc}", code="SCHEME_DELETE_FAILED", details={"scheme_id": scheme_id}
                )
            self._scheme_cache.pop(str(path), None)
        self._log("info", "方案已删除", {"scheme_id": scheme_id})
        return True

    # ------------------------------------------------------------------ 导入 / 导出
    def export_scheme(self, scheme_id: str) -> Dict[str, Any]:
        """导出为带格式标识的 wrapper：``{"format":"tradingflow.scheme.v1","exported_at":iso,"scheme":{...}}``。"""
        scheme = self.get_scheme(scheme_id)
        return {
            "format": "tradingflow.scheme.v1",
            "exported_at": utc_iso(),
            "scheme": scheme,
        }

    def import_scheme(self, payload: Any, overwrite: bool = False) -> Dict[str, Any]:
        """导入方案（wrapper 或裸 scheme）。已存在且 ``overwrite=False`` → SchemeExistsError。"""
        if not isinstance(payload, dict):
            raise RepositoryError("导入数据格式错误：必须是 JSON 对象", code="IMPORT_INVALID")
        if "scheme" in payload:
            fmt = payload.get("format")
            if fmt is not None and fmt != "tradingflow.scheme.v1":
                raise RepositoryError(
                    f"不支持的方案导出格式：{fmt!r}（需要 tradingflow.scheme.v1）",
                    code="IMPORT_INVALID",
                )
            raw_scheme: Any = payload.get("scheme")
            if not isinstance(raw_scheme, dict):
                raise RepositoryError(
                    "导入数据格式错误：scheme 必须是 JSON 对象", code="IMPORT_INVALID"
                )
        elif "format" in payload:
            raise RepositoryError("导入数据缺少 scheme 字段", code="IMPORT_INVALID")
        else:
            raw_scheme = payload
        if not isinstance(raw_scheme, dict):
            raise RepositoryError("导入数据格式错误：scheme 必须是 JSON 对象", code="IMPORT_INVALID")
        scheme = copy.deepcopy(raw_scheme)
        self._validate_for_write(scheme)
        scheme_id = str(scheme["id"])
        exists = self.scheme_exists(scheme_id) or (self.schemes_dir / f"{scheme_id}.json").exists()
        if exists and not overwrite:
            raise SchemeExistsError(scheme_id)
        self.save_scheme(scheme)
        self._log("info", "方案已导入", {"scheme_id": scheme_id, "overwrite": bool(overwrite)})
        return copy.deepcopy(scheme)

    # ------------------------------------------------------------------ 结果
    def _result_entries(self, scheme_id: Any) -> List[Dict[str, Any]]:
        """读取某方案的全部结果文件 → 按 created_at（回退 mtime）倒序。"""
        if not self._valid_id(scheme_id):
            return []
        directory = self.results_dir / str(scheme_id)
        try:
            paths = [p for p in directory.glob("*.json") if p.is_file()]
        except OSError:
            return []
        entries: List[Dict[str, Any]] = []
        current = {str(path) for path in paths}
        with self._lock:
            for path in paths:
                data = self._read_cached(self._result_cache, path, "回测结果")
                if not isinstance(data, dict):
                    continue
                try:
                    mtime_ns = path.stat().st_mtime_ns
                except OSError:
                    mtime_ns = 0
                entries.append({"path": path, "data": data, "mtime_ns": int(mtime_ns)})
            for key in list(self._result_cache.keys()):
                if key not in current:
                    self._result_cache.pop(key, None)

        def sort_key(entry: Dict[str, Any]) -> Tuple[int, int, str]:
            data = entry["data"]
            created = _parse_time_ms(data.get("created_at"))
            primary = created if created is not None else int(entry["mtime_ns"] // 1_000_000)
            result_id = str(data.get("result_id") or entry["path"].stem)
            return (primary, entry["mtime_ns"], result_id)

        entries.sort(key=sort_key, reverse=True)
        return entries

    def _result_summary(self, entry: Dict[str, Any], scheme_id: str) -> Dict[str, Any]:
        data = entry["data"]
        path: Path = entry["path"]
        summary: Dict[str, Any] = {}
        for key in _RESULT_SUMMARY_KEYS:
            if key in data:
                summary[key] = copy.deepcopy(data[key])
        summary["result_id"] = str(data.get("result_id") or path.stem)
        summary["scheme_id"] = str(data.get("scheme_id") or scheme_id)
        summary["scheme_name"] = data.get("scheme_name")
        summary["created_at"] = data.get("created_at")
        summary["started_at"] = data.get("started_at")
        summary["finished_at"] = data.get("finished_at")
        summary["duration_ms"] = data.get("duration_ms")
        summary["symbols"] = data.get("symbols")
        summary["timeframe"] = data.get("timeframe")
        summary["bars"] = data.get("bars")
        summary["source"] = data.get("source")
        summary["source_is_demo"] = data.get("source_is_demo")
        summary["config"] = data.get("config")
        summary["metrics"] = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
        warnings = data.get("warnings")
        summary["warnings_count"] = len(warnings) if isinstance(warnings, list) else 0
        trades = data.get("trades")
        summary["trade_count"] = len(trades) if isinstance(trades, list) else 0
        summary["file"] = path.name
        return summary

    def list_results(self, scheme_id: str) -> List[Dict[str, Any]]:
        """回测结果摘要列表（最新在前；不含 equity_curve/trades/markers 等大字段）。"""
        entries = self._result_entries(scheme_id)
        return [self._result_summary(entry, str(scheme_id)) for entry in entries]

    def latest_result(self, scheme_id: str) -> Optional[Dict[str, Any]]:
        """最新一份完整回测结果；没有结果 / 方案未知 → None。"""
        entries = self._result_entries(scheme_id)
        if not entries:
            return None
        return copy.deepcopy(entries[0]["data"])

    def get_result(self, scheme_id: str, result_id: str) -> Optional[Dict[str, Any]]:
        """按 result_id（或文件名）读取完整结果；不存在 → None。"""
        if not isinstance(result_id, str) or not result_id:
            return None
        for entry in self._result_entries(scheme_id):
            data = entry["data"]
            if str(data.get("result_id") or "") == result_id or entry["path"].stem == result_id:
                return copy.deepcopy(data)
        return None

    def save_result(self, scheme_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
        """持久化回测结果到 ``<results_dir>/<scheme_id>/<result_id>.json``，并裁剪旧结果。"""
        if not self._valid_id(scheme_id):
            raise RepositoryError(
                f"方案 id 非法：{scheme_id!r}", code="INVALID_SCHEME_ID", details={"scheme_id": scheme_id}
            )
        if not isinstance(result, dict):
            raise RepositoryError("回测结果必须是 JSON 对象", code="RESULT_INVALID")
        data = copy.deepcopy(result)
        result_id = data.get("result_id")
        if not isinstance(result_id, str) or not result_id.strip():
            result_id = new_id("bt")
        result_id = result_id.strip()
        data["result_id"] = result_id
        data["scheme_id"] = scheme_id
        safe_stem = _SAFE_FILE_RE.sub("_", result_id)[:120]
        if not safe_stem or not safe_stem.strip("."):
            safe_stem = new_id("bt")
            data["result_id"] = safe_stem
        directory = self.results_dir / scheme_id
        path = directory / f"{safe_stem}.json"
        with self._lock:
            try:
                directory.mkdir(parents=True, exist_ok=True)
                atomic_write_json(path, data)
            except (OSError, TypeError, ValueError) as exc:
                raise RepositoryError(
                    f"保存回测结果失败：{exc}",
                    code="RESULT_WRITE_FAILED",
                    details={"scheme_id": scheme_id, "result_id": result_id},
                )
            self._result_cache.pop(str(path), None)
            pruned = self._prune_results(scheme_id)
        self._log(
            "info",
            "回测结果已保存",
            {
                "scheme_id": scheme_id,
                "result_id": data["result_id"],
                "pruned": pruned,
            },
            category="backtest",
        )
        return copy.deepcopy(data)

    def _prune_results(self, scheme_id: str) -> int:
        """只保留最新的 max_results_per_scheme 份结果；返回删除数量。"""
        limit = self.max_results_per_scheme
        if limit is None or limit <= 0:
            return 0
        entries = self._result_entries(scheme_id)
        if len(entries) <= limit:
            return 0
        removed = 0
        for entry in entries[limit:]:
            path: Path = entry["path"]
            try:
                path.unlink()
                removed += 1
                self._result_cache.pop(str(path), None)
            except OSError:
                continue
        if removed:
            self._log(
                "info",
                f"已清理 {removed} 份过期回测结果",
                {"scheme_id": scheme_id, "limit": limit},
                category="backtest",
            )
        return removed


__all__ = ["FactorRepository", "_parse_time_ms"]
