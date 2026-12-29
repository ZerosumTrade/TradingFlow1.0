"""本地因子库（v4.2）：持久化用户保存的因子（formula / builtin / external）。

存储
====
``<data_dir>/factor_library/factors.json``（即 ``paths.library_dir / "factors.json"``；同目录的
``results/`` 归回测结果使用，本模块**不触碰**）。目录自动创建；UTF-8 JSON（无 BOM、无 NaN）::

    {"schema_version": 1, "factors": [ ... ], "updated_at_ms": 1790000000000}

* 原子写：先写同目录临时文件再 ``os.replace``（复用 ``utils.atomic_write_json``）；写失败时
  **内存状态与磁盘旧文件保持不变**（rollback），并抛 ``FACTOR_LIBRARY_WRITE_FAILED``。
* 线程安全：实例内 ``RLock`` 串行化所有读写。
* 文件不存在 → 空库（``count()==0``）。
* 文件损坏（非法 JSON / 顶层结构非法）→ **不覆盖原文件**、不静默丢数据：复制为同目录
  ``factors.json.corrupt-<毫秒时间戳>`` 备份；随后任何操作抛可读的
  ``FACTOR_LIBRARY_READ_FAILED``（500，details 带 path/backup/reason）。修复或删除损坏文件后
  新建实例即可恢复。schema_version 非 1 同样 READ_FAILED（不备份，属版本不兼容）。
* 每次读取返回深拷贝；未知/危险字段（如 api_key/password/secret/任意嵌套对象）一律不写入、
  不读回；持久化仅保留安全白名单字段。

库条目（saved factor）
======================
因子定义（与 scheme.factors 的因子可直接互用）::

    {"id": "ai_smc_momentum", "name": "SMC动量", "kind": "formula",
     "formula": "(ema(close,9)-ema(close,21))/close*100",
     "description": "...", "params": {...}?          # formula 无 indicator/params
     "indicator": "ema"?,                              # builtin/external 必有
     }
    + 元数据: "enabled": true, "source": "ai"|"local-demo"|"manual"|"builtin"|...,
      "tags": ["..."], "created_at_ms": int, "updated_at_ms": int

* ``source`` 默认 ``"manual"``；``save_factor(..., source=...)`` 优先级最高（自动入库传
  ``"local-demo"`` 等）；仅安全短标识（1–32 位 `[A-Za-z0-9_.:-]`）保留，否则回落 manual。
* ``created_at_ms`` 新建时 now；upsert 更新保留；``updated_at_ms`` 每次保存刷新。
* 单条序列化后 ≤ ``MAX_ENTRY_BYTES``（4096 字节）；库 ≤ ``MAX_FACTORS``（500 条）。
* 未知 payload 字段（含密钥/时间戳/任意对象）忽略；时间戳/来源由服务端生成/白名单化。

校验
====
* ``id``：``^[a-z][a-z0-9_]{1,31}$``；非法 → ``FACTOR_LIBRARY_INVALID``。未给 id → 由 name 生成
  ``lib_<slug>`` 或 ``lib_<sha1[:8]>``（唯一，冲突加 ``_2``…）。显式 id 已存在 → upsert 更新。
* ``name`` 1–80 字符；``kind`` ∈ {"formula","builtin","external"}（缺省：有非空 formula → formula；
  否则按 indicator 元数据或 builtin）。
* formula：``validate_formula_expr`` + ``evaluate_formula_expr`` 在 600 根确定性合成 K 线上
  至少产生一个有效值（拒绝空/恒零/全 None/超长/未知函数等）；不得同时提供非空 indicator/params。
* builtin/external：若构造时传入 ``factor_engine`` → 用 ``FactorEngine.validate_scheme`` 探针校验
  指标存在、kind 匹配、params 名称/范围/选项（``params`` 必须为 dict 且值为 JSON 标量）；
  未传 engine 时仅做结构校验（indicator 非空字符串、params 为 dict），由调用方自行保证。
* formula 因子与 engine 的既有规则一致；同时提供 formula 与非空 indicator/params → INVALID。

公共 API
========
``FactorLibrary(path, *, factor_engine=None, logger=None)``
    ``path`` 可为库目录（推荐，如 ``paths.library_dir``）或 ``.../factors.json`` 文件路径；
    最终文件路径见 ``lib.path``（Path）。构造不联网、不抛（损坏文件错误延迟到操作时抛出）。
``list_factors() -> List[dict]`` 稳定顺序：**最近更新在前**（保存/更新移到最前；重启保持文件顺序）；
   返回深拷贝。``get_factor(factor_id) -> Optional[dict]``（副本）。
``save_factor(factor, *, source=None) -> dict``
    ``{"ok": True, "factor": saved, "created": bool, "updated": bool, "count": int}``
    upsert：显式 id 已存在 → 更新（保留 created_at_ms，刷 updated_at_ms，可局部更新字段，如仅
    ``{"id": ..., "enabled": false}``）；未给 id → 新建并自动生成 id；显式 id 不存在 → 新建。
    ``source`` 关键字参数覆盖 payload 的 source（自动入库用）。
``delete_factor(factor_id) -> dict``
    ``{"ok": True, "id": factor_id, "removed": bool, "count": int}``；不存在/非法 id →
    ``removed=False``（幂等，不写盘）；存在则写盘后返回 removed=True。
``count() -> int``；``updated_at_ms() -> int``（空库 0）；``summary() -> dict``
    （count/updated_at_ms/path/max_factors/max_entry_bytes/schema_version）。

错误（均抛 :class:`tradingflow.live.errors.LiveError`，lead 在 controller 直接透传）
====================================
``FACTOR_LIBRARY_INVALID`` 400（因子/字段/DSL/engine 校验失败；details.errors）
``FACTOR_LIBRARY_LIMIT`` 400（超过 500 条或单条 > 4096 字节）
``FACTOR_LIBRARY_READ_FAILED`` 500（文件损坏/不可读/版本不兼容；details 带 backup 等）
``FACTOR_LIBRARY_WRITE_FAILED`` 500（原子写失败；内存/旧文件未变）
``FACTOR_LIBRARY_NOT_FOUND`` 404（保留错误码；当前 get→None、delete→removed=False 幂等）
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..indicators.custom_formula import evaluate_formula_expr, validate_formula_expr
from ..live.errors import LiveError
from ..utils import atomic_write_json, now_ms
from .engine import FACTOR_ID_RE

__all__ = [
    "FactorLibrary",
    "SCHEMA_VERSION",
    "LIBRARY_FILENAME",
    "MAX_FACTORS",
    "MAX_ENTRY_BYTES",
    "FACTOR_LIBRARY_INVALID",
    "FACTOR_LIBRARY_LIMIT",
    "FACTOR_LIBRARY_READ_FAILED",
    "FACTOR_LIBRARY_WRITE_FAILED",
    "FACTOR_LIBRARY_NOT_FOUND",
]

SCHEMA_VERSION = 1
LIBRARY_FILENAME = "factors.json"
MAX_FACTORS = 500
MAX_ENTRY_BYTES = 4096

FACTOR_LIBRARY_INVALID = "FACTOR_LIBRARY_INVALID"
FACTOR_LIBRARY_LIMIT = "FACTOR_LIBRARY_LIMIT"
FACTOR_LIBRARY_READ_FAILED = "FACTOR_LIBRARY_READ_FAILED"
FACTOR_LIBRARY_WRITE_FAILED = "FACTOR_LIBRARY_WRITE_FAILED"
FACTOR_LIBRARY_NOT_FOUND = "FACTOR_LIBRARY_NOT_FOUND"

_SAFE_SOURCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,31}$")
_SAFE_PARAM_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_MAX_TAGS = 20
_MAX_TAG_LEN = 32
_MISSING = object()
_PROBE_BARS: Optional[List[Dict[str, Any]]] = None


def _log(logger: Any, message: str, data: Optional[Dict[str, Any]] = None, level: str = "INFO", category: str = "system") -> None:
    if logger is None:
        return
    try:
        logger.log(category, message, data or {}, level)
    except Exception:
        pass


def _probe_bars() -> List[Dict[str, Any]]:
    """600 根确定性合成 K 线：覆盖全部合法周期（≤500）的 warmup，用于 formula 因子可计算性校验。"""
    global _PROBE_BARS
    if _PROBE_BARS is None:
        bars: List[Dict[str, Any]] = []
        for i in range(600):
            close = 100.0 + 8.0 * math.sin(i / 7.0) + 0.08 * i + (i % 5 - 2) * 0.25
            open_ = close - 0.35 * math.sin(i / 4.0) - 0.05 * math.cos(i / 3.0)
            high = max(open_, close) + 0.8 + 0.3 * abs(math.sin(i / 5.0))
            low = min(open_, close) - 0.8 - 0.3 * abs(math.cos(i / 6.0))
            volume = 1000.0 + 250.0 * math.sin(i / 9.0) + (i % 7) * 35.0 + i * 0.5
            bars.append({
                "time": 1_790_000_000_000 + i * 300_000,
                "open": round(open_, 6), "high": round(high, 6), "low": round(low, 6),
                "close": round(close, 6), "volume": round(volume, 6),
            })
        _PROBE_BARS = bars
    return _PROBE_BARS


def _clean_source(value: Any, default: str = "manual") -> str:
    if isinstance(value, str):
        text = value.strip()
        if text and _SAFE_SOURCE_RE.match(text):
            return text
    return default


def _clean_tag_text(value: Any) -> str:
    text = " ".join(str(value or "").split())
    return text[:_MAX_TAG_LEN]


def _clean_tags(raw: Any, *, strict: bool = True) -> Tuple[List[str], Optional[str]]:
    """tags 安全子集：list[str] → 去空/去重/≤20 个/每个 ≤32 字符。"""
    if raw is None:
        return [], None
    if not isinstance(raw, (list, tuple)):
        return [], ("tags 必须为字符串数组" if strict else None)
    out: List[str] = []
    for item in list(raw)[:200]:
        if not isinstance(item, str):
            return [], ("tags 只能包含字符串" if strict else None)
        text = _clean_tag_text(item)
        if not text or text in out:
            continue
        out.append(text)
        if len(out) >= _MAX_TAGS:
            break
    return out, None


def _clean_params(raw: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """params 安全子集：str 键 + JSON 标量值（str/int/float/bool/None，float 必须有限）。"""
    if raw is None:
        return {}, None
    if not isinstance(raw, dict):
        return None, "params 必须为对象"
    out: Dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not _SAFE_PARAM_NAME_RE.match(key):
            return None, "params 键非法：%r" % (key,)
        if isinstance(value, bool) or value is None or isinstance(value, str):
            if isinstance(value, str) and len(value) > 500:
                return None, "params.%s 字符串过长（上限 500）" % key
            out[key] = value
        elif isinstance(value, (int, float)):
            if not math.isfinite(float(value)):
                return None, "params.%s 必须为有限数字" % key
            out[key] = value
        else:
            return None, "params.%s 只能为标量（数字/字符串/布尔/空）" % key
    return out, None


def _entry_bytes(entry: Dict[str, Any]) -> int:
    try:
        return len(json.dumps(entry, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except Exception:
        return MAX_ENTRY_BYTES + 1


def _derive_id(name: str, used: Sequence[str]) -> str:
    """由 name 生成合法唯一 id：``lib_`` + slug / hash（≤32，冲突追加 _2…）。"""
    used_set = set(str(x) for x in used)
    text = str(name or "").strip().lower()
    slug = re.sub(r"[^a-z0-9_]+", "_", text)
    slug = re.sub(r"_+", "_", slug).strip("_")
    digest = hashlib.sha1(str(name or "").encode("utf-8")).hexdigest()[:8]
    if slug and slug[0].isalpha():
        base = ("lib_" + slug)[:32].rstrip("_")
    else:
        base = "lib_" + digest
    if not FACTOR_ID_RE.match(base):
        base = "lib_" + digest
    if not FACTOR_ID_RE.match(base):
        base = ("lib_" + hashlib.sha1((str(name) + str(now_ms())).encode("utf-8")).hexdigest()[:10])[:32]
    candidate = base
    n = 2
    while candidate in used_set and n < 100:
        suffix = "_%d" % n
        candidate = base[: 32 - len(suffix)] + suffix
        n += 1
    if candidate in used_set:
        candidate = ("lib_" + hashlib.sha1((str(name) + str(now_ms())).encode("utf-8")).hexdigest()[:12])[:32]
    return candidate


class FactorLibrary:
    """本地因子库：校验 + upsert/delete/list + 原子持久化（线程安全）。"""

    def __init__(self, path: Any, *, factor_engine: Any = None, logger: Any = None) -> None:
        self._lock = threading.RLock()
        self.factor_engine = factor_engine
        self.logger = logger
        raw_path = Path(path)
        file_path = raw_path
        try:
            if raw_path.exists() and raw_path.is_dir():
                file_path = raw_path / LIBRARY_FILENAME
            elif raw_path.suffix.lower() != ".json":
                file_path = raw_path / LIBRARY_FILENAME
        except OSError:
            if raw_path.suffix.lower() != ".json":
                file_path = raw_path / LIBRARY_FILENAME
        self.path: Path = file_path
        self.file_path: Path = file_path
        self.library_dir: Path = file_path.parent
        self._factors: List[Dict[str, Any]] = []
        self._updated_at_ms: int = 0
        self._load_error: Optional[LiveError] = None
        try:
            self.library_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            # 目录创建失败不阻塞构造；真正写入时抛 FACTOR_LIBRARY_WRITE_FAILED
            pass
        self._load()

    # ------------------------------------------------------------------ 读取/加载
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw_bytes = self.path.read_bytes()
        except OSError as exc:
            self._load_error = LiveError(
                "无法读取因子库文件：%s（%s）；原文件未改动" % (self.path, type(exc).__name__),
                FACTOR_LIBRARY_READ_FAILED, 500, {"path": str(self.path)},
            )
            return
        try:
            text = raw_bytes.decode("utf-8-sig")
            data = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._mark_corrupt(raw_bytes, "JSON 解析失败（%s）" % type(exc).__name__)
            return
        except Exception as exc:
            self._mark_corrupt(raw_bytes, "文件内容异常（%s）" % type(exc).__name__)
            return
        if not isinstance(data, dict) or not isinstance(data.get("factors"), list):
            self._mark_corrupt(raw_bytes, "顶层结构非法（需对象且 factors 为数组）")
            return
        sv = data.get("schema_version", 1)
        if sv != SCHEMA_VERSION:
            self._load_error = LiveError(
                "不支持的因子库 schema_version：%r（当前仅支持 %d）；文件未改动：%s" % (sv, SCHEMA_VERSION, self.path),
                FACTOR_LIBRARY_READ_FAILED, 500, {"path": str(self.path), "schema_version": sv},
            )
            return
        factors: List[Dict[str, Any]] = []
        seen = set()
        for item in data.get("factors") or []:
            safe = self._sanitize_loaded(item)
            if safe is None or safe["id"] in seen:
                continue
            seen.add(safe["id"])
            factors.append(safe)
        self._factors = factors
        ts = data.get("updated_at_ms")
        if isinstance(ts, int) and not isinstance(ts, bool) and ts >= 0:
            self._updated_at_ms = int(ts)
        elif factors:
            self._updated_at_ms = max(int(f.get("updated_at_ms") or 0) for f in factors)
        else:
            self._updated_at_ms = 0

    def _mark_corrupt(self, raw_bytes: bytes, reason: str) -> None:
        """保留损坏副本（复制，不覆盖/不改名原文件），设置可读 READ_FAILED。"""
        backup_path: Optional[str] = None
        try:
            base = str(self.path) + ".corrupt-" + str(now_ms())
            backup = Path(base)
            n = 2
            while backup.exists():
                backup = Path(base + "-%d" % n)
                n += 1
            backup.write_bytes(raw_bytes)
            backup_path = str(backup)
        except OSError:
            backup_path = None
        if backup_path:
            msg = (
                "因子库文件损坏（%s）：%s；已保留损坏副本：%s。"
                "请修复或删除损坏的原文件后重试（不会静默覆盖/丢弃数据）"
                % (reason, self.path, backup_path)
            )
        else:
            msg = (
                "因子库文件损坏（%s）：%s；且备份损坏副本失败。"
                "请手动备份并修复/删除原文件后重试（不会静默覆盖数据）"
                % (reason, self.path)
            )
        self._load_error = LiveError(
            msg, FACTOR_LIBRARY_READ_FAILED, 500,
            {"path": str(self.path), "backup": backup_path, "reason": reason},
        )
        _log(self.logger, msg, {"path": str(self.path), "backup": backup_path}, "WARNING", "errors")

    @staticmethod
    def _sanitize_loaded(item: Any) -> Optional[Dict[str, Any]]:
        """从磁盘条目提取安全子集（未知/危险字段丢弃）；非法条目返回 None（跳过）。"""
        if not isinstance(item, dict):
            return None
        fid = item.get("id")
        name = item.get("name")
        if not isinstance(fid, str) or not FACTOR_ID_RE.match(fid):
            return None
        if not isinstance(name, str) or not name.strip():
            return None
        name = name.strip()[:80]
        kind = item.get("kind")
        raw_formula = item.get("formula")
        raw_indicator = item.get("indicator")
        if kind in (None, ""):
            # 缺少 kind：有非空 formula → formula；否则有 indicator → builtin；否则视为非法条目跳过
            if raw_formula not in (None, ""):
                kind = "formula"
            elif isinstance(raw_indicator, str) and raw_indicator.strip():
                kind = "builtin"
            else:
                return None
        if kind not in ("formula", "builtin", "external"):
            return None
        if kind == "formula":
            if not isinstance(raw_formula, str) or not raw_formula.strip():
                return None
            formula = raw_formula.strip()
            if validate_formula_expr(formula):
                return None
            saved: Dict[str, Any] = {"id": fid, "name": name, "kind": "formula", "formula": formula}
        else:
            ind = raw_indicator
            if not isinstance(ind, str) or not ind.strip():
                return None
            saved = {"id": fid, "name": name, "kind": kind, "indicator": ind.strip()}
            params, _perr = _clean_params(item.get("params"))
            if params:
                saved["params"] = params
        desc = item.get("description")
        if isinstance(desc, str) and desc.strip():
            saved["description"] = desc.strip()
        enabled = item.get("enabled", True)
        saved["enabled"] = enabled if isinstance(enabled, bool) else True
        saved["source"] = _clean_source(item.get("source"), "manual")
        tags, _terr = _clean_tags(item.get("tags"), strict=False)
        if tags:
            saved["tags"] = tags
        created = item.get("created_at_ms")
        updated = item.get("updated_at_ms")
        now = now_ms()
        if not isinstance(created, int) or isinstance(created, bool) or created < 0:
            created = now
        if not isinstance(updated, int) or isinstance(updated, bool) or updated < 0:
            updated = created
        saved["created_at_ms"] = int(created)
        saved["updated_at_ms"] = int(updated)
        if _entry_bytes(saved) > MAX_ENTRY_BYTES:
            return None
        return saved

    def _ensure_readable(self) -> None:
        if self._load_error is not None:
            raise self._load_error

    # ------------------------------------------------------------------ 只读 API
    def list_factors(self) -> List[Dict[str, Any]]:
        """返回全部因子（深拷贝）；顺序：最近更新在前（重启保持文件顺序）。"""
        with self._lock:
            self._ensure_readable()
            return [copy.deepcopy(f) for f in self._factors]

    def get_factor(self, factor_id: Any) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._ensure_readable()
            if not isinstance(factor_id, str):
                return None
            for f in self._factors:
                if f.get("id") == factor_id:
                    return copy.deepcopy(f)
            return None

    def count(self) -> int:
        with self._lock:
            self._ensure_readable()
            return len(self._factors)

    def updated_at_ms(self) -> int:
        with self._lock:
            self._ensure_readable()
            return int(self._updated_at_ms)

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            self._ensure_readable()
            return {
                "count": len(self._factors),
                "updated_at_ms": int(self._updated_at_ms),
                "path": str(self.path),
                "max_factors": MAX_FACTORS,
                "max_entry_bytes": MAX_ENTRY_BYTES,
                "schema_version": SCHEMA_VERSION,
            }

    # ------------------------------------------------------------------ 校验
    def _probe_factor(self, candidate: Dict[str, Any]) -> List[str]:
        """用 factor_engine.validate_scheme 探针做完整因子校验（formula 也适用）。"""
        fe = self.factor_engine
        if fe is None:
            return []
        fn = getattr(fe, "validate_scheme", None)
        if not callable(fn):
            return []
        probe = {
            "id": "factor_probe",
            "name": "Factor Probe",
            "symbols": ["BTC-USDT-SWAP"],
            "timeframe": "5m",
            "factors": [copy.deepcopy(candidate)],
            "signals": {"long_entry": {"all": [{"left": candidate.get("id"), "op": ">", "right": 0}]}},
        }
        try:
            errs = fn(probe) or []
        except Exception as exc:
            return ["因子引擎校验异常：%s" % type(exc).__name__]
        return [str(e) for e in errs]

    @staticmethod
    def _probe_formula(formula: str) -> List[str]:
        ferrs = validate_formula_expr(formula)
        if ferrs:
            return ferrs
        bars = _probe_bars()
        try:
            values = evaluate_formula_expr(formula, bars)
        except Exception:
            values = []
        if len(values) != len(bars):
            return ["formula 无法完成计算（输出长度异常）"]
        if not any(v is not None for v in values):
            return ["formula 在小样本上无法产生有效数值（可能 warmup 过长、恒除零或结果非有限）"]
        return []

    def _infer_kind(self, factor: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
        raw_kind = factor.get("kind", _MISSING)
        if raw_kind is not _MISSING and raw_kind not in (None, ""):
            if not isinstance(raw_kind, str) or raw_kind not in ("builtin", "external", "formula"):
                return None, "kind 必须为 formula / builtin / external（当前 %r）" % (raw_kind,)
            return raw_kind, None
        raw_formula = factor.get("formula")
        if raw_formula not in (None, ""):
            return "formula", None
        ind = factor.get("indicator")
        if isinstance(ind, str) and ind.strip():
            fe = self.factor_engine
            getter = getattr(getattr(fe, "indicators", None), "get_indicator", None)
            if callable(getter):
                try:
                    meta = getter(ind.strip())
                except Exception:
                    meta = None
                if isinstance(meta, dict):
                    k = meta.get("kind")
                    if k in ("builtin", "external", "formula"):
                        return k, None
            return "builtin", None
        return None, "缺少 kind（需为 formula / builtin / external）与 formula/indicator"

    def _prepare(
        self,
        factor: Any,
        *,
        existing: Optional[Dict[str, Any]],
        source_override: Optional[str],
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str], List[str]]:
        """合并/校验并构造 saved 条目（不写盘）。返回 (saved, error_code, errors)。

        error_code 为 None 表示进入下一阶段（还需 formula/engine 探针与大小/数量检查）。
        """
        errors: List[str] = []
        if not isinstance(factor, dict):
            return None, FACTOR_LIBRARY_INVALID, ["factor 必须为对象"]

        # ---- id：显式 id 必须合法；缺失/空 → 由 name 自动生成（新建时）
        incoming_id = factor.get("id")
        has_id = incoming_id not in (None, "")
        if has_id:
            if not isinstance(incoming_id, str) or not FACTOR_ID_RE.match(incoming_id):
                return None, FACTOR_LIBRARY_INVALID, ["id 非法：需为 2–32 位小写字母、数字、下划线，且以字母开头（当前 %r）" % (incoming_id,)]
            fid = incoming_id
        else:
            fid = ""

        existing_same = existing if (existing is not None and (not fid or existing.get("id") == fid)) else None
        is_update = existing_same is not None

        # ---- kind（更新时若未给 kind 且未提供 formula/indicator → 沿用旧 kind，支持局部更新）
        raw_kind_in = factor.get("kind", _MISSING)
        has_kind_in = raw_kind_in is not _MISSING and raw_kind_in not in (None, "")
        has_def_in = factor.get("formula") not in (None, "") or factor.get("indicator") not in (None, "")
        if not has_kind_in and existing_same is not None and not has_def_in:
            kind = existing_same.get("kind")
            kind_err = None
        else:
            kind, kind_err = self._infer_kind(factor)
        if kind_err:
            errors.append(kind_err)

        # ---- name（更新时允许省略 → 保留原值）
        if "name" in factor:
            raw_name = factor.get("name")
            if not isinstance(raw_name, str) or not raw_name.strip():
                errors.append("name 必须为非空字符串")
                name = ""
            else:
                name = raw_name.strip()
                if len(name) > 80:
                    errors.append("name 过长（上限 80 字符）")
        elif existing_same is not None:
            name = str(existing_same.get("name") or "")
        else:
            errors.append("缺少 name（因子名，1–80 字符）")
            name = ""

        # 自动 id：由 name 生成（仅新建且未提供 id）
        if not fid:
            if name:
                fid = _derive_id(name, [f.get("id") for f in self._factors])
            else:
                return None, FACTOR_LIBRARY_INVALID, errors or ["缺少 id 与 name"]

        # ---- 数量上限（仅新增；更新不增加条数）
        if not is_update and len(self._factors) >= MAX_FACTORS:
            return None, FACTOR_LIBRARY_LIMIT, [
                "因子库已达上限 %d 条；请先删除不再使用的因子（本次未写入）" % MAX_FACTORS
            ]

        # ---- 定义字段（formula 与 builtin/external 严格互斥；更新时允许切换并丢弃旧类型字段）
        saved: Dict[str, Any] = {"id": fid, "name": name, "kind": kind or ""}
        if kind == "formula":
            p_ind = factor.get("indicator")
            if p_ind not in (None, ""):
                errors.append("formula 因子不得同时提供 indicator")
            if "params" in factor and factor.get("params") is not None:
                p_params = factor.get("params")
                if not isinstance(p_params, dict):
                    errors.append("formula 因子的 params 必须省略或为空对象")
                elif p_params:
                    errors.append("formula 因子不得提供非空 params（周期等常量直接写在 formula 里）")
            raw_formula = factor.get("formula", _MISSING)
            if raw_formula is _MISSING:
                formula_value: Any = existing_same.get("formula") if existing_same and existing_same.get("kind") == "formula" else None
            else:
                formula_value = raw_formula
            if not isinstance(formula_value, str) or not formula_value.strip():
                errors.append("formula 因子缺少 formula 表达式（非空字符串）")
            else:
                saved["formula"] = formula_value.strip()
        else:
            p_formula = factor.get("formula")
            if p_formula not in (None, ""):
                errors.append("kind=%r 的因子不能提供 formula（formula 因子需 kind='formula'）" % (kind,))
            raw_ind = factor.get("indicator", _MISSING)
            if raw_ind is _MISSING:
                ind_value: Any = existing_same.get("indicator") if existing_same and existing_same.get("kind") in ("builtin", "external") else None
            else:
                ind_value = raw_ind
            if not isinstance(ind_value, str) or not ind_value.strip():
                errors.append("因子缺少 indicator（指标 id；公式因子请用 kind='formula' + formula）")
            else:
                saved["indicator"] = ind_value.strip()
            if "params" in factor:
                raw_params = factor.get("params")
                if raw_params is None:
                    raw_params = {}
                clean_params, perr = _clean_params(raw_params)
                if perr:
                    errors.append(perr)
                elif clean_params:
                    saved["params"] = clean_params
            else:
                old_params = existing_same.get("params") if existing_same and existing_same.get("kind") in ("builtin", "external") else None
                if isinstance(old_params, dict) and old_params:
                    saved["params"] = copy.deepcopy(old_params)

        # ---- description
        if "description" in factor:
            raw_desc = factor.get("description")
            if raw_desc is None:
                desc = ""
            elif not isinstance(raw_desc, str):
                errors.append("description 必须为字符串或省略")
                desc = ""
            else:
                desc = raw_desc.strip()
        elif existing_same is not None:
            desc = str(existing_same.get("description") or "")
        else:
            desc = ""
        if desc:
            saved["description"] = desc

        # ---- enabled
        if "enabled" in factor:
            raw_enabled = factor.get("enabled")
            if not isinstance(raw_enabled, bool):
                errors.append("enabled 必须为布尔值")
                enabled = True
            else:
                enabled = raw_enabled
        elif existing_same is not None:
            enabled = existing_same.get("enabled", True) is not False
        else:
            enabled = True
        saved["enabled"] = bool(enabled)

        # ---- source（关键字 source 优先；其次 payload；再旧值；默认 manual）
        if source_override is not None:
            source = _clean_source(source_override, "manual")
        elif "source" in factor:
            source = _clean_source(factor.get("source"), "manual")
        elif existing_same is not None:
            source = _clean_source(existing_same.get("source"), "manual")
        else:
            source = "manual"
        saved["source"] = source

        # ---- tags
        if "tags" in factor:
            raw_tags = factor.get("tags")
            if raw_tags is None:
                tags: List[str] = []
            else:
                tags, terr = _clean_tags(raw_tags, strict=True)
                if terr:
                    errors.append(terr)
        elif existing_same is not None:
            old_tags = existing_same.get("tags")
            tags = list(old_tags) if isinstance(old_tags, list) else []
        else:
            tags = []
        if tags:
            saved["tags"] = tags

        # ---- 时间戳（不信任 payload；新建 now；更新保留 created）
        now = now_ms()
        if existing_same is not None:
            old_created = existing_same.get("created_at_ms")
            created = int(old_created) if isinstance(old_created, int) and not isinstance(old_created, bool) and old_created >= 0 else now
        else:
            created = now
        saved["created_at_ms"] = int(created)
        saved["updated_at_ms"] = int(now)

        if errors:
            return None, FACTOR_LIBRARY_INVALID, errors

        # ---- 探针：formula DSL + 可计算性（非全空）
        if saved.get("kind") == "formula":
            for ferr in self._probe_formula(str(saved.get("formula") or "")):
                errors.append("formula 非法：%s" % ferr)

        # ---- 探针：真实因子引擎（indicator 存在/kind/params 范围；formula 也复核）
        if self.factor_engine is not None:
            for perr in self._probe_factor(saved):
                errors.append(perr)

        if errors:
            return None, FACTOR_LIBRARY_INVALID, errors

        # ---- 单条大小限制（序列化 UTF-8 字节数）
        size = _entry_bytes(saved)
        if size > MAX_ENTRY_BYTES:
            return None, FACTOR_LIBRARY_LIMIT, [
                "单条因子数据过大（%d 字节，上限 %d 字节）；请缩短 description/tags/formula" % (size, MAX_ENTRY_BYTES)
            ]
        return saved, None, []

    # ------------------------------------------------------------------ 写盘
    def _write(self, new_factors: List[Dict[str, Any]], new_updated: int) -> None:
        """原子写盘；失败抛 WRITE_FAILED（不修改内存）。成功后由调用方提交内存。"""
        payload = {
            "schema_version": SCHEMA_VERSION,
            "factors": new_factors,
            "updated_at_ms": int(new_updated),
        }
        try:
            self.library_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, payload)
        except Exception as exc:
            _log(self.logger, "因子库写入失败（内存/旧文件未变）", {"path": str(self.path), "error": type(exc).__name__}, "WARNING", "errors")
            detail = " ".join(str(exc).split())[:120]
            reason = "%s%s" % (type(exc).__name__, (": " + detail) if detail else "")
            raise LiveError(
                "因子库写入失败（%s）：%s；内存状态与现有文件保持不变" % (reason, self.path),
                FACTOR_LIBRARY_WRITE_FAILED, 500, {"path": str(self.path)},
            ) from exc

    # ------------------------------------------------------------------ 写 API
    def save_factor(self, factor: Any, *, source: Optional[str] = None) -> Dict[str, Any]:
        """新建或 upsert 因子；立即原子写盘。返回 {ok, factor, created, updated, count}。"""
        with self._lock:
            self._ensure_readable()
            if not isinstance(factor, dict):
                raise LiveError("因子数据必须为对象", FACTOR_LIBRARY_INVALID, 400, {"errors": ["factor 必须为对象"]})
            incoming_id = factor.get("id")
            existing: Optional[Dict[str, Any]] = None
            if isinstance(incoming_id, str) and incoming_id:
                for f in self._factors:
                    if f.get("id") == incoming_id:
                        existing = f
                        break
            saved, err_code, errors = self._prepare(factor, existing=existing, source_override=source)
            if saved is None:
                code = err_code or FACTOR_LIBRARY_INVALID
                status = 400 if code in (FACTOR_LIBRARY_INVALID, FACTOR_LIBRARY_LIMIT) else 500
                short = "；".join(str(e) for e in errors[:3]) if errors else "因子校验失败"
                prefix = "因子库限制：" if code == FACTOR_LIBRARY_LIMIT else "因子校验失败："
                raise LiveError(prefix + short, code, status, {"errors": [str(e) for e in errors[:40]]})
            is_update = existing is not None
            now = int(saved["updated_at_ms"])
            if is_update:
                new_factors = [saved] + [f for f in self._factors if f.get("id") != saved["id"]]
            else:
                new_factors = [saved] + list(self._factors)
            self._write(new_factors, now)
            # 写盘成功后才提交内存（失败已在上方抛出，内存/旧文件不变）
            self._factors = new_factors
            self._updated_at_ms = now
            out_factor = copy.deepcopy(saved)
            _log(self.logger, "因子库已%s：%s（%s）" % ("更新" if is_update else "保存", saved.get("name"), saved.get("id")), {"factor_id": saved.get("id"), "kind": saved.get("kind"), "source": saved.get("source"), "count": len(new_factors)}, "INFO", "system")
            return {
                "ok": True,
                "factor": out_factor,
                "created": not is_update,
                "updated": is_update,
                "count": len(new_factors),
            }

    def delete_factor(self, factor_id: Any) -> Dict[str, Any]:
        """删除因子；不存在/非法 id → removed=False（幂等，不写盘）；存在则写盘。"""
        with self._lock:
            self._ensure_readable()
            if not isinstance(factor_id, str) or not factor_id:
                return {"ok": True, "id": factor_id, "removed": False, "count": len(self._factors)}
            target = None
            for f in self._factors:
                if f.get("id") == factor_id:
                    target = f
                    break
            if target is None:
                return {"ok": True, "id": factor_id, "removed": False, "count": len(self._factors)}
            new_factors = [f for f in self._factors if f.get("id") != factor_id]
            now = now_ms()
            self._write(new_factors, now)
            self._factors = new_factors
            self._updated_at_ms = now
            _log(self.logger, "因子库已删除：%s（%s）" % (target.get("name"), factor_id), {"factor_id": factor_id, "count": len(new_factors)}, "INFO", "system")
            return {"ok": True, "id": factor_id, "removed": True, "count": len(new_factors)}
