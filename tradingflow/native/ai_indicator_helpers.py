"""AI 自定义指标共享纯函数与常量（从 ai_indicator_dialog 拆分；不依赖 native 视图模块）。

包含错误脱敏、基础校验、ID 生成、引擎判定、绘图摘要、社区规格转换与 Pine 校验兜底。
"""
from __future__ import annotations

import copy
import hashlib
import re
import time
from typing import Any, Dict, List, Optional, Tuple

KIND_LABELS: Dict[str, str] = {"overlay": "主图叠加", "oscillator": "副图"}


def sanitize_error(text: Any) -> str:
    """错误脱敏：不显示 API Key / URL 查询串等敏感细节。"""
    s = str(text or "")
    s = re.sub(r"https?://[^\s'\"<>，。；、)）]+", "[已隐藏链接]", s)
    s = re.sub(r"(?i)sk-[A-Za-z0-9_\-]{4,}", "sk-***", s)
    s = re.sub(r"(?i)\b(authorization)\s*[:=]\s*(?:Bearer\s+)?[^\s,;，；]+", r"\1=***", s)
    s = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{4,}", "Bearer ***", s)
    s = re.sub(r"(?i)(api[_-]?key|secret|passphrase|token|authorization)\s*[:=]\s*[^\s,;，；]+", r"\1=***", s)
    s = re.sub(r"[?&](?:api[_-]?key|key|token|secret)=[^\s&]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > 200:
        s = s[:197] + "…"
    return s


def basic_validate_spec(spec: Any) -> Tuple[bool, str]:
    """UI 基础校验（表达式语法由后端 custom_formula 校验，UI 不解析）。"""
    if not isinstance(spec, dict):
        return False, "返回格式无效（缺少 indicator 对象）"
    name = str(spec.get("name") or "").strip()
    if not name:
        return False, "生成结果缺少指标名称"
    kind = str(spec.get("kind") or "").strip().lower()
    if kind not in KIND_LABELS:
        return False, "生成结果的类别无效（仅支持 overlay 主图叠加 / oscillator 副图）"
    fs = spec.get("formulas")
    if not isinstance(fs, list) or not fs:
        return False, "生成结果缺少公式（formulas 为空）"
    for i, f in enumerate(fs):
        if not isinstance(f, dict):
            return False, "公式 #%d 格式无效" % (i + 1)
        if not str(f.get("expr") or "").strip():
            return False, "公式 #%d 缺少表达式" % (i + 1)
    return True, ""


def _safe_id_text(text: Any, fallback: str = "custom") -> str:
    s = re.sub(r"[^A-Za-z0-9_\-]", "_", str(text or "").strip())
    s = re.sub(r"_+", "_", s).strip("_")
    return s or fallback


def unique_indicator_id(base: Any, existing: List[str]) -> str:
    """生成不与现有列表冲突的 id（保留原 id 优先；冲突时追加 _2/_3…）。"""
    used = {str(x) for x in (existing or [])}
    b = str(base or "").strip()
    if not b:
        b = "ai_%d_%s" % (int(time.time() * 1000), hashlib.sha1(str(time.time()).encode()).hexdigest()[:6])
    b = re.sub(r"[^A-Za-z0-9_\-]", "_", b)[:56] or "custom"
    if b not in used:
        return b
    for i in range(2, 100):
        cand = "%s_%d" % (b[:52], i)
        if cand not in used:
            return cand
    return "%s_%d" % (b[:44], int(time.time() * 1000))


def spec_engine(spec: Any) -> str:
    """规格引擎：pine（Pine Script v6）/ formula（JSON 公式，默认兼容 v4）。"""
    if not isinstance(spec, dict):
        return "formula"
    eng = str(spec.get("engine") or "").strip().lower()
    if eng in ("pine", "pine_script", "pinescript", "v6"):
        return "pine"
    if str(spec.get("pine_code") or "").strip():
        return "pine"
    return "formula"


_DRAWING_KIND_LABELS = {
    "label": "label", "labels": "label",
    "box": "box", "boxes": "box",
    "line": "line", "lines": "line",
    "table": "table", "tables": "table",
    "bgcolor": "bgcolor", "bgcolors": "bgcolor",
    "plotshape": "plotshape", "plotshapes": "plotshape",
    "plotchar": "plotchar", "plotchars": "plotchar",
}


def editor_drawing_summary(spec: Any) -> Tuple[bool, List[str]]:
    """读取归一化 spec 的绘图信息（has_drawings / drawing_kinds）；字段缺失或类型异常时安全返回。"""
    if not isinstance(spec, dict):
        return False, []
    raw = spec.get("drawing_kinds")
    if isinstance(raw, str):
        parts = [x for x in re.split(r"[,，/、\s]+", raw) if x]
    elif isinstance(raw, (list, tuple, set)):
        parts = [str(x) for x in raw]
    else:
        parts = []
    kinds: List[str] = []
    for part in parts:
        key = str(part or "").strip().lower()
        if not key:
            continue
        label = _DRAWING_KIND_LABELS.get(key, key)
        if label not in kinds:
            kinds.append(label)
    has_drawings = bool(spec.get("has_drawings")) or bool(kinds)
    return has_drawings, kinds


def community_to_custom_spec(entry: Any, existing_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """社区指标条目 → 本地 custom_indicator spec（source=community；id 冲突自动 _2/_3…）。"""
    e = entry if isinstance(entry, dict) else {}
    eng = spec_engine(e)
    base_id = str(e.get("id") or e.get("community_id") or "community").strip() or "community"
    spec: Dict[str, Any] = {
        "id": unique_indicator_id("community_" + base_id, list(existing_ids or [])),
        "name": str(e.get("name") or base_id),
        "description": str(e.get("description") or ""),
        "kind": str(e.get("kind") or ("overlay" if eng == "pine" else "oscillator")),
        "engine": eng,
        "enabled": True,
        "source": "community",
        "community_id": base_id,
        "author": str(e.get("author") or ""),
        "version": str(e.get("version") or ""),
        "tags": list(e.get("tags") or []) if isinstance(e.get("tags"), list) else [],
        "created_at_ms": int(time.time() * 1000),
    }
    if eng == "pine":
        spec["pine_code"] = str(e.get("pine_code") or e.get("code") or "")
    else:
        spec["formulas"] = copy.deepcopy(e.get("formulas") if isinstance(e.get("formulas"), list) else [])
    return spec


def local_pine_validate(payload: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], List[str]]:
    """Pine 校验兜底：直接调用同仓库 pine_engine（仅当 bridge 路由尚未支持 engine=pine 时）。"""
    try:
        from ..indicators import pine_engine as _pe  # type: ignore
        code = str(payload.get("pine_code") or "")
        ok, errs = _pe.validate_pine(code)
        if not ok:
            return False, None, [str(x) for x in (errs or ["Pine 校验未通过"])]
        spec = _pe.normalize_pine_indicator(copy.deepcopy(payload))
        if not isinstance(spec, dict):
            return False, None, ["Pine 归一化失败"]
        spec["engine"] = "pine"
        return True, spec, []
    except Exception as exc:
        return False, None, ["Pine 校验失败：%s" % sanitize_error(str(exc))]
