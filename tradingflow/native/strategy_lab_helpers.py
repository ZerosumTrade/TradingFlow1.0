"""策略实验室共享纯函数与常量（从 strategy_lab 拆分；不依赖任何 native 视图模块）。

包含数值/时间格式化、方案应用、合成 OHLCV 展开、表格填充与结果解析等纯 helper。
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

from .strategy_search import finite_number as _number
from ..timeframes import TF_MS, align_time

_TIMEFRAMES = ("1m", "5m", "15m", "1h", "4h", "1d")
_OBJECTIVES = (
    ("total_return_pct", "总收益率"),
    ("sharpe", "Sharpe"),
    ("profit_factor", "盈利因子"),
    ("max_drawdown_pct", "最大回撤（越小越好）"),
)
_SOURCES = (("auto", "自动"), ("okx", "OKX 本地数据"), ("synthetic", "合成样例"))
_METRICS = (
    ("total_return_pct", "总收益率", "%"),
    ("max_drawdown_pct", "最大回撤", "%"),
    ("sharpe", "Sharpe", ""),
    ("profit_factor", "盈利因子", ""),
    ("win_rate_pct", "胜率", "%"),
    ("total_trades", "交易数", ""),
    ("net_profit", "净收益", ""),
    ("final_equity", "期末权益", ""),
)
_MAX_REPLAY_EVENTS = 5000


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _dialog_geometry(preferred_width: int, preferred_height: int, minimum_width: int, minimum_height: int) -> Tuple[int, int, int, int]:
    width, height = preferred_width, preferred_height
    min_w, min_h = minimum_width, minimum_height
    try:
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            min_w = min(minimum_width, max(320, avail.width() - 32))
            min_h = min(minimum_height, max(240, avail.height() - 32))
            width = min(preferred_width, max(min_w, avail.width() - 48))
            height = min(preferred_height, max(min_h, avail.height() - 48))
    except Exception:
        pass
    return width, height, min_w, min_h


def _fmt(value: Any, suffix: str = "", digits: int = 2) -> str:
    number = _number(value)
    if number is None:
        return "—"
    if abs(number - round(number)) < 1e-9:
        text = str(int(round(number)))
    else:
        text = ("%.*f" % (digits, number)).rstrip("0").rstrip(".")
    return text + suffix


def _fmt_time(value: Any) -> str:
    if value in (None, ""):
        return "—"
    if isinstance(value, str):
        return value
    number = _number(value)
    if number is None:
        return str(value)
    try:
        seconds = number / 1000.0 if number > 10_000_000_000 else number
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seconds))
    except Exception:
        return str(value)


def _escape(value: Any) -> str:
    return str(value if value is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _compact_json(value: Any, limit: int = 500) -> str:
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except Exception:
        text = str(value)
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


def _canonical_hash(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _leg_key(leg: Dict[str, Any]) -> str:
    scheme_id = str(leg.get("scheme_id") or "").strip()
    if scheme_id:
        return "id:" + scheme_id
    scheme = leg.get("scheme")
    if isinstance(scheme, dict):
        return "scheme:" + _canonical_hash(scheme)
    return ""


def _expand_synthetic_ohlcv(bars: Any, timeframe: str) -> List[Dict[str, Any]]:
    """Expand OHLCV exactly like the backend replay synthetic-event rule."""
    if not isinstance(bars, list) or len(bars) < 2 or timeframe not in TF_MS:
        return []
    step = int(TF_MS[timeframe])
    offsets = (0, step // 4, step // 2, (step * 3) // 4)
    events: List[Dict[str, Any]] = []
    seen_times: set = set()
    ordered: List[Tuple[int, List[float], float]] = []
    for raw in bars:
        if not isinstance(raw, dict):
            return []
        timestamp = _number(raw.get("time"))
        if timestamp is None or not float(timestamp).is_integer():
            return []
        timestamp_ms = int(timestamp)
        if timestamp_ms in seen_times:
            return []
        seen_times.add(timestamp_ms)
        prices = [_number(raw.get(key)) for key in ("open", "high", "low", "close")]
        if any(price is None or price <= 0 for price in prices):
            return []
        open_price, high, low, close = prices
        if high < max(open_price, close) or low > min(open_price, close) or high < low:
            return []
        volume = _number(raw.get("volume", 0.0))
        if volume is None or volume < 0:
            return []
        ordered.append((timestamp_ms, prices, volume))
    ordered.sort(key=lambda item: item[0])
    for timestamp, prices, volume in ordered:
        quantities = (volume * 0.4, volume * 0.2, volume * 0.2, max(0.0, volume - volume * 0.8))
        bucket_start = align_time(timestamp, timeframe)
        for offset, price, qty in zip(offsets, prices, quantities):
            events.append({
                "time": bucket_start + offset,
                "price": price,
                "qty": qty,
                "side": None,
                "kind": "trade",
                "bid": None,
                "ask": None,
                "bid_qty": 0.0,
                "ask_qty": 0.0,
            })
    events.sort(key=lambda item: item["time"])
    for index, event in enumerate(events):
        event["index"] = index
    return events


def _flatten_params(params: Any, prefix: str = "") -> List[Tuple[str, str, Any]]:
    out: List[Tuple[str, str, Any]] = []
    if isinstance(params, list):
        for item in params:
            if not isinstance(item, dict):
                continue
            factor_id = str(item.get("factor_id") or item.get("factor") or "")
            param = str(item.get("param") or item.get("name") or "")
            if param and "value" in item:
                out.append((factor_id, param, item.get("value")))
        return out
    if not isinstance(params, dict):
        return out
    for key, value in params.items():
        name = str(key)
        if isinstance(value, dict):
            out.extend(_flatten_params(value, name))
        elif "." in name:
            factor_id, param = name.split(".", 1)
            out.append((factor_id, param, value))
        elif "::" in name:
            factor_id, param = name.split("::", 1)
            out.append((factor_id, param, value))
        else:
            out.append((prefix, name, value))
    return out


def apply_best_to_scheme(scheme: Any, best: Any) -> Optional[Dict[str, Any]]:
    """把 best.params / best.scheme 应用到当前方案副本，始终保留当前方案 ID。"""
    if not isinstance(scheme, dict) or not isinstance(best, dict):
        return None
    out = copy.deepcopy(scheme)
    proposed = best.get("scheme")
    if isinstance(proposed, dict):
        out = copy.deepcopy(proposed)
        out["id"] = str(scheme.get("id") or proposed.get("id") or "")
        return out
    params = best.get("params")
    if not isinstance(params, (dict, list)) or not params:
        return None
    factors = [factor for factor in (out.get("factors") or []) if isinstance(factor, dict)]
    by_id = {str(factor.get("id") or ""): factor for factor in factors}
    applied = 0
    for factor_id, param, value in _flatten_params(params):
        targets: List[Dict[str, Any]] = []
        if factor_id:
            factor = by_id.get(factor_id)
            if factor is not None:
                targets = [factor]
        else:
            targets = [factor for factor in factors if isinstance(factor.get("params"), dict) and param in factor["params"]]
        if len(targets) != 1:
            continue
        factor = targets[0]
        if not isinstance(factor.get("params"), dict):
            factor["params"] = {}
        current = factor["params"].get(param)
        if isinstance(current, bool):
            factor["params"][param] = bool(value)
        elif isinstance(current, int):
            try:
                factor["params"][param] = int(round(float(value)))
            except (TypeError, ValueError, OverflowError):
                continue
        elif isinstance(current, float):
            number = _number(value)
            if number is None:
                continue
            factor["params"][param] = number
        else:
            factor["params"][param] = value
        applied += 1
    return out if applied else None


def _response_error(response: Any) -> str:
    if not isinstance(response, dict):
        return "后端返回格式异常（非对象）"
    if response.get("ok") is False:
        error = response.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or "后端执行失败")
        return str(response.get("message") or error or "后端执行失败")
    return ""


def _metrics_dict(value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    metrics = value.get("metrics")
    return metrics if isinstance(metrics, dict) else value


def _set_table(table: QTableWidget, headers: Sequence[str], rows: Sequence[Sequence[Any]], widths: Optional[Sequence[int]] = None) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels([str(item) for item in headers])
    table.setRowCount(len(rows))
    for row_index, row in enumerate(rows):
        for col_index in range(len(headers)):
            value = row[col_index] if col_index < len(row) else ""
            item = QTableWidgetItem(str(value if value is not None else "—"))
            item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
            table.setItem(row_index, col_index, item)
    if widths:
        for index, width in enumerate(widths):
            if index < table.columnCount():
                table.setColumnWidth(index, width)


def _metric_rows(metrics: Any, *, include_params: bool = False, params: Any = None) -> List[List[str]]:
    data = _metrics_dict(metrics)
    rows = [[label, _fmt(data.get(key), suffix)] for key, label, suffix in _METRICS if key in data]
    if include_params:
        rows.insert(0, ["参数", _compact_json(params or {}, 900) or "—"])
    return rows or [["指标", "暂无"]]


def _local_trials(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = result.get("local_trials") or result.get("trials")
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    history = result.get("history")
    if isinstance(history, list):
        local = [item for item in history if isinstance(item, dict) and str(item.get("stage") or item.get("source") or "").lower() in ("local", "local_best", "baseline")]
        if local:
            return local
    best = result.get("local_best")
    return [best] if isinstance(best, dict) else []
