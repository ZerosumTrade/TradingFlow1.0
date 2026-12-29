"""因子公式库（v5.0）：独立的“公式”收藏/编辑库（与因子库 ``factors.json`` 分离）。

存储
====
``<data_dir>/factor_library/formulas.json``（``paths.library_dir / "formulas.json"``）；
**与 ``factors.json`` 相互独立**，本模块绝不读写 ``factors.json``。目录不存在自动创建；UTF-8 JSON::

    {"schema_version": 1, "updated_at_ms": 1790000000000, "formulas": [
        {"id": "fl_supertrend", "name": "SuperTrend 趋势", "formula": "community(...)",
         "description": "...", "category": "trend", "tags": ["..."],
         "source": "manual", "created_at_ms": ..., "updated_at_ms": ...}, ...
    ]}

* **原子写**：复用 ``utils.atomic_write_json``（临时文件 + os.replace + fsync）；写失败抛
  ``FORMULA_LIBRARY_WRITE_FAILED``，内存与磁盘旧文件均保持不变。
* 线程安全：实例内 ``RLock`` 串行化读写；每次返回深拷贝。
* 文件不存在 → 空库；损坏（非法 JSON / 顶层结构非法）→ 原文件不动，复制为同目录
  ``formulas.json.corrupt-<ms>`` 备份，随后操作抛 ``FORMULA_LIBRARY_READ_FAILED``；
  ``schema_version != 1`` 亦 READ_FAILED（不备份）。修复/删除损坏文件后新建实例可恢复。
* 列表顺序：**最近更新在前**（``updated_at_ms`` 倒序；每次保存把条目移到最前；重启后保持）。
* 加载时只做结构清洗（不调用公式求值/社区模块），避免暂时缺少社区指标时整库不可读；
  保存时才对公式做严格校验。

公式校验
========
* ``formula`` 必填（更新时可省略表示仅改元数据）；``validate_formula_expr``（含 v5.0 ``community(...)``
  与 ``hl2/hlc3/ohlc4``）+ ``evaluate_formula_expr`` 在 600 根确定性合成 K 线上探针：必须可计算、
  长度一致、至少一个有效值（拒绝语法错误、未知社区指标/输出、参数个数错误、超长/恒 None 等）。
* ``id``：显式给出须匹配 ``^[a-z][a-z0-9_]{1,31}$``（2–32 位）；缺失时由 name 生成 ``fl_<slug>`` /
  ``fl_<sha1[:8]>`` 并去重（``_2``、``_3``…）；显式 id 已存在 → 更新（保留 created_at_ms）。
* ``name``：≤40 字符（缺省新条目为“未命名公式”或显式 id）；``description`` ≤300；``category`` ≤20
  （缺省 ``general``）；``tags`` ≤20 个、每个 ≤32 字符；``source`` 安全短标识（默认 manual）。
* 最多 ``MAX_FORMULAS = 200`` 条；公式表达式长度沿用 ``custom_formula.CUSTOM_FORMULA_MAX_EXPR_LEN``（300）。

公共 API（lead controller 直接调用）
===================================
* ``FactorFormulaLibrary(path=None, *, data_dir=None, logger=None)``：``path`` 可为库目录或
  ``.../formulas.json``；``data_dir`` 给出时定位 ``<data_dir>/factor_library/formulas.json``。
* ``list_formulas() -> List[dict]``（含 id/name/formula/description/category/tags/source/created_at_ms/updated_at_ms）
* ``save_formula(payload) -> {"formula": dict, "created": bool, "count": int, "updated_at_ms": int}``
  payload ``{formula}`` 或 ``{id?, name?, formula?, description?, category?, tags?, source?}``；
  新增或按 id 更新；非法抛 ``LiveError``（可读中文 + details.errors）。
* ``delete_formula(formula_id) -> {"removed": bool, "count": int}``（幂等）
* ``updated_at_ms() -> int``；``get_formula(formula_id) -> Optional[dict]``；``count()``；``summary()``。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..indicators.custom_formula import evaluate_formula_expr, validate_formula_expr
from ..live.errors import LiveError
from ..utils import atomic_write_json, now_ms
from .library import _clean_source, _clean_tags, _probe_bars

try:  # 沿用公式表达式长度上限（custom_formula 为 300；缺失时回退 300）
    from ..indicators.custom_formula import CUSTOM_FORMULA_MAX_EXPR_LEN as MAX_FORMULA_LEN
except Exception:  # pragma: no cover - 兼容旧版 custom_formula
    MAX_FORMULA_LEN = 300

__all__ = [
    "FactorFormulaLibrary",
    "SCHEMA_VERSION",
    "FORMULAS_FILENAME",
    "MAX_FORMULAS",
    "MAX_NAME_LEN",
    "MAX_DESCRIPTION_LEN",
    "MAX_CATEGORY_LEN",
    "MAX_FORMULA_LEN",
    "FORMULA_LIBRARY_INVALID",
    "FORMULA_LIBRARY_LIMIT",
    "FORMULA_LIBRARY_READ_FAILED",
    "FORMULA_LIBRARY_WRITE_FAILED",
    "FORMULA_LIBRARY_NOT_FOUND",
]

SCHEMA_VERSION = 1
FORMULAS_FILENAME = "formulas.json"
MAX_FORMULAS = 200
MAX_NAME_LEN = 40          # 需求“≤30/40 字”：取 40
MAX_DESCRIPTION_LEN = 300
MAX_CATEGORY_LEN = 20
DEFAULT_CATEGORY = "general"
DEFAULT_NAME = "未命名公式"
DEFAULT_SOURCE = "manual"
_MAX_TAGS = 20
_MAX_TAG_LEN = 32

FORMULA_LIBRARY_INVALID = "FORMULA_LIBRARY_INVALID"
FORMULA_LIBRARY_LIMIT = "FORMULA_LIBRARY_LIMIT"
FORMULA_LIBRARY_READ_FAILED = "FORMULA_LIBRARY_READ_FAILED"
FORMULA_LIBRARY_WRITE_FAILED = "FORMULA_LIBRARY_WRITE_FAILED"
FORMULA_LIBRARY_NOT_FOUND = "FORMULA_LIBRARY_NOT_FOUND"

_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_MISSING = object()


def _log(logger: Any, message: str, data: Optional[Dict[str, Any]] = None, level: str = "INFO") -> None:
    if logger is None:
        return
    try:
        logger.log("system", message, data or {}, level)
    except Exception:
        pass


def _invalid(message: str, errors: Optional[List[str]] = None) -> LiveError:
    return LiveError(message, FORMULA_LIBRARY_INVALID, 400, {"errors": list(errors or [message])})


def _limit(message: str) -> LiveError:
    return LiveError(message, FORMULA_LIBRARY_LIMIT, 400, {"errors": [message]})


def _clean_name(value: Any) -> str:
    return " ".join(str(value or "").split())


def _derive_id(name: str, used: Any) -> str:
    """由 name 生成 ``fl_<slug>`` / ``fl_<sha1[:8]>``，冲突加 ``_2``…；结果满足 id 正则且 ≤32。"""
    text = str(name or "")
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if not slug or not re.search(r"[a-z]", slug):
        base = "fl_" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    else:
        base = ("fl_" + slug)[:32].rstrip("_")
        if len(base) < 2:
            base = "fl_" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    if not base or not base[0].isalpha():
        base = "fl_" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    used_set = set(used or [])
    cand = base
    n = 2
    while cand in used_set:
        suffix = "_%d" % n
        cand = base[: 32 - len(suffix)].rstrip("_") + suffix
        n += 1
    return cand


def _as_ms(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    try:
        iv = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return iv if iv >= 0 else 0


class FactorFormulaLibrary:
    """因子公式库（独立于 ``FactorLibrary`` 的 formulas.json）。"""

    def __init__(
        self,
        path: Any = None,
        *,
        data_dir: Any = None,
        logger: Any = None,
        factor_engine: Any = None,
    ) -> None:
        if path is None:
            if data_dir is None:
                raise ValueError("FactorFormulaLibrary 需要 path 或 data_dir")
            file_path = Path(data_dir) / "factor_library" / FORMULAS_FILENAME
        else:
            p = Path(path)
            file_path = p if p.suffix.lower() == ".json" else p / FORMULAS_FILENAME
        self.path: Path = file_path
        self.library_dir: Path = file_path.parent
        self.logger = logger
        # 兼容 controller 的 FactorFormulaLibrary(path, factor_engine=..., logger=...) 构造（本库校验不依赖引擎）
        self.factor_engine = factor_engine
        self._lock = threading.RLock()
        self._formulas: List[Dict[str, Any]] = []
        self._updated_at_ms: int = 0
        self._load_error: Optional[LiveError] = None
        try:
            self.library_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass  # 目录不可建时由后续读/写抛出可读错误
        self._load()

    # ------------------------------------------------------------------ 加载 / 损坏
    def _reset_empty(self) -> None:
        self._formulas = []
        self._updated_at_ms = 0
        self._load_error = None

    def _mark_corrupt(self, raw_bytes: bytes, reason: str) -> None:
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
        except Exception:
            backup_path = None
        self._formulas = []
        self._updated_at_ms = 0
        self._load_error = LiveError(
            "公式库文件损坏，无法读取（已保留损坏备份，原文件未被覆盖）：%s" % reason,
            FORMULA_LIBRARY_READ_FAILED,
            500,
            {"path": str(self.path), "backup": backup_path, "reason": reason},
        )

    def _sanitize_loaded(self, item: Any, seen: set) -> Optional[Dict[str, Any]]:
        if not isinstance(item, dict):
            return None
        fid = item.get("id")
        if not isinstance(fid, str) or not _ID_RE.match(fid.strip()):
            return None
        fid = fid.strip()
        if fid in seen:
            return None
        formula = item.get("formula")
        if not isinstance(formula, str) or not formula.strip():
            return None
        formula = formula.strip()
        if len(formula) > MAX_FORMULA_LEN:
            return None
        name = _clean_name(item.get("name"))[:MAX_NAME_LEN] or fid
        desc = item.get("description")
        desc = desc[:MAX_DESCRIPTION_LEN] if isinstance(desc, str) else ""
        cat = item.get("category")
        cat = (cat.strip()[:MAX_CATEGORY_LEN] if isinstance(cat, str) and cat.strip() else DEFAULT_CATEGORY)
        tags, _err = _clean_tags(item.get("tags"), strict=False)
        source = _clean_source(item.get("source"), DEFAULT_SOURCE)
        created = _as_ms(item.get("created_at_ms"))
        updated = _as_ms(item.get("updated_at_ms"))
        if updated <= 0:
            updated = created
        if created <= 0:
            created = updated
        return {
            "id": fid,
            "name": name,
            "formula": formula,
            "description": desc,
            "category": cat,
            "tags": list(tags[: _MAX_TAGS]),
            "source": source,
            "created_at_ms": int(created),
            "updated_at_ms": int(updated),
        }

    def _load(self) -> None:
        self._formulas = []
        self._updated_at_ms = 0
        self._load_error = None
        try:
            raw_bytes = self.path.read_bytes()
        except FileNotFoundError:
            return
        except OSError as exc:
            self._load_error = LiveError(
                "无法读取公式库文件：%s（%s）；原文件未改动" % (self.path, type(exc).__name__),
                FORMULA_LIBRARY_READ_FAILED,
                500,
                {"path": str(self.path)},
            )
            return
        try:
            data = json.loads(raw_bytes.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._mark_corrupt(raw_bytes, "JSON 解析失败（%s）" % type(exc).__name__)
            return
        except Exception as exc:
            self._mark_corrupt(raw_bytes, "文件内容异常（%s）" % type(exc).__name__)
            return
        if not isinstance(data, dict) or not isinstance(data.get("formulas"), list):
            self._mark_corrupt(raw_bytes, "顶层结构非法（需对象且 formulas 为数组）")
            return
        sv = data.get("schema_version", 1)
        if sv != SCHEMA_VERSION:
            self._load_error = LiveError(
                "公式库文件版本不兼容（schema_version=%r，当前支持 %d）；未覆盖原文件" % (sv, SCHEMA_VERSION),
                FORMULA_LIBRARY_READ_FAILED,
                500,
                {"path": str(self.path), "schema_version": sv},
            )
            return
        formulas: List[Dict[str, Any]] = []
        seen = set()
        for item in data.get("formulas") or []:
            clean = self._sanitize_loaded(item, seen)
            if clean is None:
                continue
            seen.add(clean["id"])
            formulas.append(clean)
        formulas.sort(key=lambda f: (int(f["updated_at_ms"]), int(f["created_at_ms"])), reverse=True)
        self._formulas = formulas
        ts = data.get("updated_at_ms")
        ts_i = _as_ms(ts)
        if ts_i > 0:
            self._updated_at_ms = ts_i
        elif formulas:
            self._updated_at_ms = max(int(f["updated_at_ms"]) for f in formulas)
        else:
            self._updated_at_ms = 0

    def _ensure_readable(self) -> None:
        if self._load_error is not None:
            raise self._load_error

    # ------------------------------------------------------------------ 写盘
    def _write(self, formulas: List[Dict[str, Any]], updated: int) -> None:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "updated_at_ms": int(updated),
            "formulas": [copy.deepcopy(f) for f in formulas],
        }
        try:
            self.library_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, payload)
        except Exception as exc:
            raise LiveError(
                "写入公式库失败（%s）；原文件与内存状态均未改动" % type(exc).__name__,
                FORMULA_LIBRARY_WRITE_FAILED,
                500,
                {"path": str(self.path)},
            ) from exc

    def _next_updated(self) -> int:
        return max(int(now_ms()), int(self._updated_at_ms) + 1)

    # ------------------------------------------------------------------ 查询
    def _ensure_loaded(self) -> None:
        self._ensure_readable()

    def list_formulas(self) -> List[Dict[str, Any]]:
        """全部公式（深拷贝；最近更新在前）。"""
        with self._lock:
            self._ensure_readable()
            return copy.deepcopy(self._formulas)

    def get_formula(self, formula_id: Any) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._ensure_readable()
            if not isinstance(formula_id, str):
                return None
            for item in self._formulas:
                if item.get("id") == formula_id:
                    return copy.deepcopy(item)
            return None

    def count(self) -> int:
        with self._lock:
            self._ensure_readable()
            return len(self._formulas)

    def updated_at_ms(self) -> int:
        with self._lock:
            self._ensure_readable()
            return int(self._updated_at_ms)

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            self._ensure_readable()
            return {
                "count": len(self._formulas),
                "updated_at_ms": int(self._updated_at_ms),
                "path": str(self.path),
                "max_formulas": MAX_FORMULAS,
                "max_name_len": MAX_NAME_LEN,
                "max_description_len": MAX_DESCRIPTION_LEN,
                "max_category_len": MAX_CATEGORY_LEN,
                "max_formula_len": MAX_FORMULA_LEN,
                "schema_version": SCHEMA_VERSION,
            }

    # ------------------------------------------------------------------ 公式校验 / 保存
    def _validate_formula(self, raw: Any) -> Tuple[Optional[str], List[str]]:
        errors: List[str] = []
        if not isinstance(raw, str):
            return None, ["formula 必须为字符串表达式"]
        text = raw.strip()
        if not text:
            return None, ["formula 不能为空"]
        if len(text) > MAX_FORMULA_LEN:
            return None, ["公式表达式过长（上限 %d 字符）" % MAX_FORMULA_LEN]
        try:
            ferrs = validate_formula_expr(text) or []
        except Exception as exc:
            return None, ["公式校验异常：%s" % type(exc).__name__]
        if ferrs:
            return None, [str(e) for e in ferrs]
        # 可计算性探针：与 FactorLibrary 一致（600 根确定性合成 K 线；含社区指标默认 provider）
        bars = _probe_bars()
        try:
            values = evaluate_formula_expr(text, bars)
        except Exception as exc:
            msg = str(getattr(exc, "message", None) or exc or type(exc).__name__)
            return None, ["公式无法计算：%s" % msg[:240]]
        if not isinstance(values, (list, tuple)) or len(values) != len(bars):
            return None, ["公式无法完成计算（输出长度异常）"]
        if all(v is None for v in values):
            return None, ["公式在 600 根样例 K 线上均为空值（warmup 过长或恒为 None）"]
        return text, []

    def save_formula(self, payload: Any, *, source: Optional[str] = None) -> Dict[str, Any]:
        """新增（无 id）或按 id 更新（id 已存在）；返回 ``{formula, created, count, updated_at_ms}``。"""
        with self._lock:
            self._ensure_readable()
            if isinstance(payload, str):
                payload = {"formula": payload}
            if not isinstance(payload, dict):
                raise _invalid("公式数据必须为对象（或公式字符串）", ["payload 必须为 JSON 对象"])

            raw_id = payload.get("id", _MISSING)
            existing: Optional[Dict[str, Any]] = None
            candidate_id: Optional[str] = None
            if raw_id is not _MISSING and raw_id is not None and raw_id != "":
                if not isinstance(raw_id, str) or not _ID_RE.match(raw_id.strip()):
                    raise _invalid(
                        "公式 id 非法：需匹配 ^[a-z][a-z0-9_]{1,31}$（2–32 位小写字母/数字/下划线，字母开头）",
                        ["id 非法（需匹配 ^[a-z][a-z0-9_]{1,31}$）"],
                    )
                candidate_id = raw_id.strip()
                existing = next((f for f in self._formulas if f.get("id") == candidate_id), None)
            is_update = existing is not None
            if not is_update and len(self._formulas) >= MAX_FORMULAS:
                raise _limit(
                    "公式库已达上限 %d 条；请先删除不再使用的公式（本次未写入）" % MAX_FORMULAS
                )

            errors: List[str] = []
            # ---- formula（更新时可省略=保持原值）
            raw_formula = payload.get("formula", _MISSING)
            formula_text: Optional[str] = existing["formula"] if existing is not None else None
            if raw_formula is not _MISSING and raw_formula is not None:
                formula_text, ferrs = self._validate_formula(raw_formula)
                errors.extend(ferrs)
            elif not is_update:
                errors.append("缺少 formula 表达式（必填）")
            # ---- name
            raw_name = payload.get("name", _MISSING)
            name_text: str
            if raw_name is _MISSING or raw_name is None:
                if existing is not None:
                    name_text = existing["name"]
                elif candidate_id:
                    name_text = candidate_id[:MAX_NAME_LEN]
                else:
                    name_text = DEFAULT_NAME
            elif not isinstance(raw_name, str):
                name_text = ""
                errors.append("name 必须为字符串")
            else:
                name_text = _clean_name(raw_name)
                if not name_text:
                    errors.append("name 不能为空（或省略使用默认名）")
                elif len(name_text) > MAX_NAME_LEN:
                    errors.append("name 过长（上限 %d 字符）" % MAX_NAME_LEN)
                elif any(ord(ch) < 32 for ch in name_text):
                    errors.append("name 不得包含控制字符")
            # ---- description
            raw_desc = payload.get("description", _MISSING)
            desc_text: str = existing["description"] if existing is not None else ""
            if raw_desc is not _MISSING and raw_desc is not None:
                if not isinstance(raw_desc, str):
                    errors.append("description 必须为字符串")
                else:
                    desc_text = raw_desc.strip()
                    if len(desc_text) > MAX_DESCRIPTION_LEN:
                        errors.append("description 过长（上限 %d 字符）" % MAX_DESCRIPTION_LEN)
            # ---- category
            raw_cat = payload.get("category", _MISSING)
            cat_text: str = existing["category"] if existing is not None else DEFAULT_CATEGORY
            if raw_cat is not _MISSING and raw_cat is not None:
                if not isinstance(raw_cat, str):
                    errors.append("category 必须为字符串")
                else:
                    cat_text = raw_cat.strip() or DEFAULT_CATEGORY
                    if len(cat_text) > MAX_CATEGORY_LEN:
                        errors.append("category 过长（上限 %d 字符）" % MAX_CATEGORY_LEN)
            # ---- tags
            raw_tags = payload.get("tags", _MISSING)
            tags: List[str] = list(existing["tags"]) if existing is not None else []
            if raw_tags is not _MISSING and raw_tags is not None:
                clean_tags, tag_err = _clean_tags(raw_tags, strict=True)
                if tag_err:
                    errors.append(tag_err)
                else:
                    tags = clean_tags[:20]
            # ---- source（关键字参数 source 优先）
            raw_src = source if source is not None else payload.get("source", _MISSING)
            if raw_src is _MISSING or raw_src is None:
                src_text = existing["source"] if existing is not None else DEFAULT_SOURCE
            else:
                src_text = _clean_source(raw_src, DEFAULT_SOURCE)

            if errors:
                raise _invalid("公式校验失败：" + errors[0], errors)

            # ---- id / timestamps / entry
            used = {f["id"] for f in self._formulas}
            if candidate_id is None:
                formula_id = _derive_id(name_text, used)
            else:
                formula_id = candidate_id
            now = self._next_updated()
            created = int(existing["created_at_ms"]) if existing is not None else now
            entry: Dict[str, Any] = {
                "id": formula_id,
                "name": name_text,
                "formula": formula_text or "",
                "description": desc_text,
                "category": cat_text,
                "tags": [str(t) for t in tags],
                "source": src_text,
                "created_at_ms": created,
                "updated_at_ms": now,
            }
            if existing is not None:
                new_list = [entry] + [f for f in self._formulas if f.get("id") != formula_id]
            else:
                new_list = [entry] + list(self._formulas)
            self._write(new_list, now)
            # 写盘成功后才提交内存
            self._formulas = new_list
            self._updated_at_ms = now
            _log(
                self.logger,
                "公式库已%s：%s（%s）" % ("更新" if is_update else "保存", entry["name"], formula_id),
                {"formula_id": formula_id, "count": len(new_list), "source": src_text},
            )
            return {
                "formula": copy.deepcopy(entry),
                "created": not is_update,
                "count": len(new_list),
                "updated_at_ms": now,
            }

    def delete_formula(self, formula_id: Any) -> Dict[str, Any]:
        """删除公式；不存在/非法 id → ``removed=False``（幂等、不写盘）。"""
        with self._lock:
            self._ensure_readable()
            if not isinstance(formula_id, str) or not formula_id.strip():
                return {"removed": False, "count": len(self._formulas)}
            fid = formula_id.strip()
            target = next((f for f in self._formulas if f.get("id") == fid), None)
            if target is None:
                return {"removed": False, "count": len(self._formulas)}
            new_list = [f for f in self._formulas if f.get("id") != fid]
            now = self._next_updated()
            self._write(new_list, now)
            self._formulas = new_list
            self._updated_at_ms = now
            _log(self.logger, "公式库已删除：%s" % fid, {"formula_id": fid, "count": len(new_list)})
            return {"removed": True, "count": len(new_list)}
