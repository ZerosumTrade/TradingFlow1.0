"""社区指标库（v5.0，只读静态 JSON：``community_library.json`` 与本模块同目录）。

23 个条目（16 个 Pine Script v6 子集 + 7 个 JSON formula），覆盖趋势/动量/波动/量价/通道/复合。
数据只读、无网络；每次返回深拷贝，调用方修改不会污染库。

公共 API（供 lead controller/bridge、FactorEngine、UI 使用）
==========================================================
``list_community_indicators(include_code=False) -> List[dict]``
    条目列表（文件 order 顺序）；每项含 ``id/name/description/category/tags/kind/engine/inputs/
    source/author/version/order/plot_names``；``include_code=False`` 时不含 ``pine_code``；
    formula 条目保留 ``formulas``（便于预览）。
``get_community_indicator(id, include_code=True) -> Optional[dict]``
    单条（副本）；未知/非法 id → None；``include_code=False`` 去掉 ``pine_code``。
``community_ids() -> List[str]``；``community_outputs(id) -> List[str]``（plot/formula 名称）；
``community_inputs(id) -> List[dict]``（输入元数据副本：name/title/type/default/min/max/step）。
``community_to_custom_spec(entry_or_id, existing_ids=None) -> dict``
    转成可加入 ``ui.chart.custom_indicators`` 的 normalized spec：
    * Pine：``{id:"cm_<entry id>", name, description, kind, engine:"pine", pine_code, inputs,
      formulas:[{name: plot_title, expr:"pine", color}], enabled:True, source:"community",
      community_id, created_at_ms}``；
    * formula：旧 9 键形（``id/name/description/kind/formulas/enabled/source/created_at_ms``）
      + ``community_id``（不新增 engine 键）；``source:"community"``。
    ``id`` 默认 ``cm_<entry id>``（≤32、合法）；若 ``existing_ids`` 已含该 id，追加 ``_2``…；
    也接受直接传条目 dict。未知 id → ValueError。
``evaluate_community_indicator(entry_or_id, bars, args=None) -> Dict[str, List[Optional[float]]]``
    执行社区指标；永不抛异常（未知/失败 → ``{}``）。Pine：``args`` 按条目 ``inputs`` 顺序位置覆盖
    默认值（int 四舍五入 + min/max clamp；float clamp；bool 布尔化；缺省用默认；多余忽略）；
    formula：直接走 custom_formula。返回键 = ``plot_names``，数组与 bars 等长。
"""
from __future__ import annotations

import copy
import json
import re
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import custom_formula as cf
from . import pine_engine as pe

__all__ = [
    "list_community_indicators",
    "get_community_indicator",
    "community_to_custom_spec",
    "evaluate_community_indicator",
    "community_outputs",
    "community_inputs",
    "community_ids",
    "COMMUNITY_LIBRARY_PATH",
]

def _resolve_community_library_path() -> Path:
    """定位只读社区库：源码时与模块同目录；PyInstaller 冻结时为 _MEIPASS/tradingflow/indicators。

    v5.1 打包修复：该 JSON 必须经 spec datas 显式随包（_internal/tradingflow/indicators/community_library.json）；
    这里同时做多候选兜底，避免 frozen 下 ``__file__`` 指向 PYZ 路径导致社区库为空。
    """
    candidates = [Path(__file__).with_name("community_library.json")]
    try:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "tradingflow" / "indicators" / "community_library.json")
    except Exception:
        pass
    try:
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_internal" / "tradingflow" / "indicators" / "community_library.json")
    except Exception:
        pass
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return candidates[0]


COMMUNITY_LIBRARY_PATH = _resolve_community_library_path()
_ID_RE = re.compile(r"^[a-z0-9_]{2,32}$")
_CUSTOM_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,31}$")
_LOCK = threading.RLock()
_STATE: Optional[Dict[str, Any]] = None
_PLOT_CACHE: Dict[str, List[str]] = {}
_NORM_CACHE: Dict[str, Dict[str, Any]] = {}


def _load(force: bool = False) -> Dict[str, Any]:
    global _STATE
    with _LOCK:
        if _STATE is not None and not force:
            return _STATE
        entries: List[Dict[str, Any]] = []
        by_id: Dict[str, Dict[str, Any]] = {}
        try:
            raw = json.loads(COMMUNITY_LIBRARY_PATH.read_text(encoding="utf-8"))
            rows = raw.get("entries") if isinstance(raw, dict) else raw
            if not isinstance(rows, list):
                rows = []
        except Exception:
            rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            eid = row.get("id")
            if not isinstance(eid, str) or not _ID_RE.match(eid) or eid in by_id:
                continue
            item = copy.deepcopy(row)
            item.setdefault("source", "community")
            item.setdefault("inputs", [])
            item.setdefault("plot_names", _compute_plot_names(item))
            entries.append(item)
            by_id[eid] = item
        _STATE = {"entries": entries, "by_id": by_id}
        return _STATE


def _compute_plot_names(entry: Dict[str, Any]) -> List[str]:
    engine = str(entry.get("engine") or "formula").lower()
    if engine == "pine":
        return pe.pine_plot_names(entry.get("pine_code") or "")
    names: List[str] = []
    formulas = entry.get("formulas")
    if isinstance(formulas, list):
        for f in formulas:
            if isinstance(f, dict) and isinstance(f.get("name"), str) and f["name"].strip():
                names.append(f["name"].strip())
    return names


def _plot_names(entry: Dict[str, Any]) -> List[str]:
    eid = str(entry.get("id") or "")
    with _LOCK:
        if eid in _PLOT_CACHE:
            return list(_PLOT_CACHE[eid])
    names = entry.get("plot_names") if isinstance(entry.get("plot_names"), list) else _compute_plot_names(entry)
    names = [str(x) for x in names]
    with _LOCK:
        if eid:
            _PLOT_CACHE[eid] = list(names)
    return names


def _resolve(entry_or_id: Any) -> Optional[Dict[str, Any]]:
    state = _load()
    if isinstance(entry_or_id, str):
        e = state["by_id"].get(entry_or_id)
        return copy.deepcopy(e) if e is not None else None
    if isinstance(entry_or_id, dict):
        eid = entry_or_id.get("id")
        if isinstance(eid, str) and eid in state["by_id"]:
            return copy.deepcopy(state["by_id"][eid])
        if "engine" in entry_or_id and ("pine_code" in entry_or_id or "formulas" in entry_or_id):
            return copy.deepcopy(entry_or_id)
    return None


def _public(entry: Dict[str, Any], include_code: bool) -> Dict[str, Any]:
    out = copy.deepcopy(entry)
    out["plot_names"] = _plot_names(entry)
    out["inputs"] = copy.deepcopy(entry.get("inputs") or [])
    if not include_code:
        out.pop("pine_code", None)
    return out


def list_community_indicators(include_code: bool = False) -> List[Dict[str, Any]]:
    """列出社区指标（按 order/文件顺序）；默认不含 pine_code 大字段。"""
    return [_public(e, bool(include_code)) for e in _load()["entries"]]


def get_community_indicator(eid: Any, include_code: bool = True) -> Optional[Dict[str, Any]]:
    if not isinstance(eid, str):
        return None
    e = _load()["by_id"].get(eid)
    if e is None:
        return None
    return _public(e, bool(include_code))


def community_ids() -> List[str]:
    return [str(e["id"]) for e in _load()["entries"]]


def community_outputs(eid: Any) -> List[str]:
    e = _resolve(eid)
    return _plot_names(e) if e is not None else []


def community_inputs(eid: Any) -> List[Dict[str, Any]]:
    e = _resolve(eid)
    if e is None:
        return []
    inputs = e.get("inputs")
    if isinstance(inputs, list) and inputs:
        return copy.deepcopy(inputs)
    if str(e.get("engine") or "").lower() == "pine":
        try:
            norm = pe.normalize_pine_indicator(e)
            return copy.deepcopy(norm.get("inputs") or [])
        except Exception:
            return []
    return []


# ---------------------------------------------------------------------------
# 社区条目 → 自定义指标 spec
# ---------------------------------------------------------------------------
def _candidate_ids(base: str, existing: Iterable[str]) -> str:
    used = {str(x) for x in (existing or [])}
    cand = base[:32]
    if not _CUSTOM_ID_RE.match(cand):
        cand = "cm_community"
    if cand not in used:
        return cand
    n = 2
    while n < 100:
        suffix = "_%d" % n
        c2 = (cand[: 32 - len(suffix)] + suffix)
        if _CUSTOM_ID_RE.match(c2) and c2 not in used:
            return c2
        n += 1
    return "cm_%d" % (abs(hash((base, tuple(sorted(used))))) % 1000000)


def community_to_custom_spec(entry_or_id: Any, existing_ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """把社区条目转换为可加入 ``ui.chart.custom_indicators`` 的 normalized spec（可直接 evaluate）。"""
    e = _resolve(entry_or_id)
    if e is None:
        raise ValueError("未知社区指标：%r" % (entry_or_id,))
    eid = str(e["id"])
    engine = str(e.get("engine") or "formula").lower()
    base_id = "cm_" + eid
    eid_out = _candidate_ids(base_id, existing_ids or [])
    if engine == "pine":
        raw: Dict[str, Any] = {
            "id": eid_out,
            "name": e.get("name") or eid,
            "description": e.get("description") or "",
            "kind": e.get("kind") or "overlay",
            "engine": "pine",
            "pine_code": e.get("pine_code") or "",
            "inputs": copy.deepcopy(e.get("inputs") or []),
            "enabled": True,
            "source": "community",
            "community_id": eid,
        }
    else:
        raw = {
            "id": eid_out,
            "name": e.get("name") or eid,
            "description": e.get("description") or "",
            "kind": e.get("kind") or "oscillator",
            "formulas": copy.deepcopy(e.get("formulas") or []),
            "enabled": True,
            "source": "community",
            "community_id": eid,
        }
    normalized = cf.normalize_custom_indicator(raw)
    # 社区条目输入的 name/title 以条目为准（normalize Pine 已保留同数量 inputs；这里兜底同步）
    if engine == "pine" and isinstance(e.get("inputs"), list) and e["inputs"]:
        normalized["inputs"] = copy.deepcopy(e["inputs"])
    return normalized


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------
def _coerce_args(entry: Dict[str, Any], args: Any) -> List[Any]:
    """按 inputs 顺序把位置参数转换为类型并 clamp；缺省位为 None（运行时用默认值）。"""
    inputs = copy.deepcopy(entry.get("inputs") or [])
    try:
        raw_args = list(args) if isinstance(args, (list, tuple)) else []
    except Exception:
        raw_args = []
    overrides: List[Any] = []
    for idx, spec_in in enumerate(inputs):
        if idx >= len(raw_args) or raw_args[idx] is None:
            overrides.append(None)
            continue
        val = raw_args[idx]
        typ = str(spec_in.get("type") or "float")
        try:
            if typ == "bool":
                out: Any = bool(val)
            elif isinstance(val, bool):
                overrides.append(None)
                continue
            elif typ == "int":
                fv = float(val)
                if fv != fv or fv in (float("inf"), float("-inf")):
                    overrides.append(None)
                    continue
                out = int(round(fv))
            elif typ == "float":
                fv = float(val)
                if fv != fv or fv in (float("inf"), float("-inf")):
                    overrides.append(None)
                    continue
                out = float(fv)
            else:
                overrides.append(None)
                continue
        except Exception:
            overrides.append(None)
            continue
        for key, cmp in (("min", lambda a, b: a < b), ("max", lambda a, b: a > b)):
            bound = spec_in.get(key)
            if isinstance(bound, (int, float)) and not isinstance(bound, bool) and isinstance(out, (int, float)) and not isinstance(out, bool):
                if cmp(out, bound):
                    out = int(bound) if typ == "int" else float(bound)
        overrides.append(out)
    return overrides


def evaluate_community_indicator(
    entry_or_id: Any, bars: Any, args: Optional[Sequence[Any]] = None
) -> Dict[str, List[Optional[float]]]:
    """执行社区指标：返回 ``{plot_name: [与 bars 等长]}`；不抛异常（未知/失败 → ``{}``）。"""
    try:
        e = _resolve(entry_or_id)
        if e is None:
            return {}
        names = _plot_names(e)
        engine = str(e.get("engine") or "formula").lower()
        if engine == "pine":
            overrides = _coerce_args(e, args)
            result = pe.evaluate_pine_indicator(e, bars, input_values=overrides)
        else:
            spec = {"name": e.get("name") or e.get("id") or "community", "kind": e.get("kind") or "oscillator", "formulas": copy.deepcopy(e.get("formulas") or [])}
            result = cf.evaluate_custom_indicator(spec, bars)
            # 名称以社区条目 plot_names 为准（与 formulas.name 相同；兜底重命名）
            if names and list(result.keys()) != names and len(result) == len(names):
                result = {names[i]: result[list(result.keys())[i]] for i in range(len(names))}
        if not isinstance(result, dict):
            return {}
        try:
            n = len(bars) if bars is not None and not isinstance(bars, (str, bytes, bytearray)) else 0
        except Exception:
            n = 0
        out: Dict[str, List[Optional[float]]] = {}
        for name in names:
            vals = result.get(name)
            if isinstance(vals, list) and len(vals) == n:
                out[name] = vals
            elif isinstance(vals, list) and n == 0:
                out[name] = []
            else:
                out[name] = [None] * n
        if not names:
            # 兜底：返回引擎原结果（若无可识别名称）
            for k, v in result.items():
                out[str(k)] = v if isinstance(v, list) else []
        return out
    except Exception:
        return {}
