"""通用小工具：时间、JSON 原子写入、数值取整等。

这里刻意只依赖 Python 标准库，保证离线环境与打包后的可移植性。
"""
from __future__ import annotations

import copy
import json
import math
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


def now_ms() -> int:
    """当前 UTC 时间（毫秒）。"""
    return int(time.time() * 1000)


def utc_iso(ts_ms: Optional[int] = None) -> str:
    """毫秒时间戳 → ISO-8601 UTC 字符串（带 Z，毫秒精度）。"""
    ms = now_ms() if ts_ms is None else int(ts_ms)
    dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id(prefix: str = "id") -> str:
    """生成短小、可读、基本唯一的 ID。"""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def safe_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    """宽松地把交易所返回的字符串数字转成 float。"""
    try:
        if value is None or value == "":
            return default
        out = float(value)
        if math.isnan(out) or math.isinf(out):
            return default
        return out
    except (TypeError, ValueError):
        return default


def deep_merge(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    """递归合并 dict，返回新对象（不修改入参）。用于 UI 配置 PATCH。"""
    result = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def atomic_write_json(path: Any, data: Any, *, indent: int = 2) -> None:
    """先写同目录临时文件再 os.replace，避免断电/并发读到半截 JSON。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            # allow_nan=False：绝不把 NaN / Infinity 写成非法 JSON（否则下次启动会白屏）。
            json.dump(data, fh, ensure_ascii=False, indent=indent, allow_nan=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def read_json(path: Any, default: Any = None) -> Any:
    """读取 JSON；文件不存在或损坏时返回 default。"""
    target = Path(path)
    try:
        with target.open("r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return copy.deepcopy(default)
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(default)


def round_to_step(value: float, step: float, mode: str = "nearest") -> float:
    """按步长取整；下单数量用向下取整（down），避免放大敞口。"""
    if not step or step <= 0:
        return float(value)
    quotient = float(value) / float(step)
    if mode == "down":
        units = math.floor(quotient + 1e-9)
    elif mode == "up":
        units = math.ceil(quotient - 1e-9)
    else:
        units = round(quotient)
    return round(units * float(step), 12)


def decimals_for_step(step: Optional[float], fallback: int = 2) -> int:
    """由步长推断小数位数（例如 0.01 → 2）。"""
    if step is None or step <= 0:
        return fallback
    text = format(float(step), ".12f").rstrip("0")
    if "." not in text:
        return 0
    return len(text.split(".", 1)[1])


def pick(mapping: Any, keys: Iterable[str], default: Any = None) -> Any:
    """从 dict 里按顺序取第一个存在的键（兼容不同数据源字段名）。"""
    if not isinstance(mapping, dict):
        return default
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return default


def tail_list(items: List[Any], limit: int) -> List[Any]:
    if limit <= 0:
        return []
    return items[-limit:]
