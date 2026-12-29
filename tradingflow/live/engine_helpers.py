"""LiveEngine 的纯顶层 helper（无状态，不 import engine.py）。

从 ``tradingflow.live.engine`` 拆出，供 ``engine.py`` 与 ``engine_orders.py`` 的
mixin 共用；``engine.py`` 继续回导这些名字，保持既有导入路径
（``from tradingflow.live.engine import map_error_status`` 等）不变。
"""

from __future__ import annotations

import math
import uuid
from typing import Any, Optional


#: 账户杠杆（OKX /account/leverage-info）刷新 TTL：正常轮询 ≤ 每 20s 才打一轮（逐标的并发）。
_LEVERAGE_TTL_SEC = 20.0


def map_error_status(code: Any, *, default: int = 400) -> int:
    """把业务错误码集中映射为 HTTP 状态码。

    controller 的回测/数据源边界与 LiveEngine 的交易所边界共用此函数，避免同一
    网络/限频/缺数错误在不同入口返回 400、404 或 500 等相互矛盾的状态码。
    """
    value = str(code or "").strip().upper()
    if not value:
        return int(default)
    if value in ("EXCHANGE_RATE_LIMIT", "DATA_RATE_LIMITED", "RATE_LIMIT", "RATE_LIMITED", "TOO_MANY_REQUESTS") or "RATE_LIMIT" in value:
        return 429
    if value in ("ADAPTER_NOT_CONFIGURED", "ADAPTER_NOT_FOUND", "EXCHANGE_NOT_SUPPORTED"):
        return 400
    if value in ("DATA_NOT_FOUND", "DATA_SOURCE_NOT_FOUND", "ORDER_NOT_FOUND", "RESULT_NOT_FOUND", "SCHEME_NOT_FOUND", "INSTRUMENT_NOT_FOUND") or value.endswith("_NOT_FOUND"):
        return 404
    if value in ("DATA_UNAVAILABLE", "LOCAL_KLINES_MISSING", "BACKTEST_RUNNING", "WRONG_MODE", "ACTIVE_SCHEME", "LAST_SCHEME", "SCHEME_EXISTS", "RISK_LOCKED"):
        return 409
    if value in (
        "LIVE_ENGINE_UNAVAILABLE",
        "SERVICE_UNAVAILABLE",
        "DATA_SOURCE_UNAVAILABLE",
        "ADAPTER_CREATE_FAILED",
        "CREDENTIALS_MISSING",
        "LEVERAGE_SET_FAILED",
        "RISK_UNAVAILABLE",
        "FACTOR_ENGINE_UNAVAILABLE",
    ):
        return 503
    if value in (
        "EXCHANGE_NETWORK_ERROR",
        "EXCHANGE_AUTH_ERROR",
        "EXCHANGE_TIMEOUT",
        "DATA_CONNECTION_ERROR",
        "NETWORK_ERROR",
        "CONNECTION_ERROR",
        "TIMEOUT",
        "UPSTREAM_ERROR",
    ) or any(token in value for token in ("NETWORK", "CONNECTION", "TIMEOUT", "UPSTREAM")):
        return 502
    return int(default)


def _client_order_id() -> str:
    """OKX clOrdId：仅字母数字且 ≤32；Paper 亦可用。"""
    return "pq" + uuid.uuid4().hex[:20]


def _to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(out) or math.isinf(out):
        return default
    return out


def _num(value: Any, default: float = 0.0) -> float:
    out = _to_float(value, default)
    return default if out is None else out
