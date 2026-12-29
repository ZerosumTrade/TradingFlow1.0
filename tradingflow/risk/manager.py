"""账户级风控规则（下单前校验、回撤/连亏熔断、止盈止损）。

设计要点
========
* **纯内存、线程安全**；状态在 ``start(equity)`` 时重置。
* ``check_order`` 只负责"是否放行"（通过返回 ``None``，拒绝抛 ``RiskError``），
  不修改订单/持仓；成功下单后由调用方调用 ``register_order`` 记录频率窗口。
* 规则顺序严格按契约 §4.2：非 reduce_only 依次校验
  halted → 单笔名义 → 最小名义 → 持仓名义 → 频率（每秒滑窗 + 每分钟滑窗）→ 价格偏离 → 保证金；
  reduce_only 只校验基本数量（放过熔断/名义/频率/偏离），便于始终可以平仓降险。
* ``clock`` 可注入（返回 **秒** 的可调用对象，默认 ``time.time``），便于测试。
* 保证金规则需要杠杆：解析顺序为 ``check_order(..., leverage=)`` →
  ``request["leverage"]`` → 构造配置里的 ``leverage``（默认 1.0）。调用方应传入
  实际杠杆（如 live.paper.leverage），否则保证金校验按 1 倍计算。
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .schema import DEFAULT_MAX_ORDERS_PER_SECOND, OKX_ORDER_LIMITS

__all__ = ["RiskManager", "RiskError", "DEFAULT_RISK_CONFIG", "RISK_ERROR_CODES"]

DEFAULT_RISK_CONFIG: Dict[str, Any] = {
    "max_order_notional": 30000.0,
    "max_position_notional": 60000.0,
    "max_drawdown_pct": 12.0,
    "stop_loss_enabled": True,
    "stop_loss_pct": 1.2,
    "take_profit_enabled": False,
    "take_profit_pct": 2.4,
    "circuit_breaker_enabled": True,
    "max_consecutive_losses": 3,
    "max_orders_per_minute": 12,
    "max_orders_per_second": DEFAULT_MAX_ORDERS_PER_SECOND,
    "max_price_deviation_pct": 1.5,
    "min_order_notional": 5.0,
    "breaker_cooldown_seconds": 300,
    # v5.2 第 9 轮：每次下单仓位 / 最大可用仓位百分比 / 自动订单类型
    "order_size_mode": "lots",
    "order_size_lots": 1.0,
    "order_size_notional": 100.0,
    "order_size_available_pct": 10.0,
    "order_size_equity_pct": 10.0,
    "max_available_position_pct": 100.0,
    "auto_order_type": "market",
    "auto_limit_offset_pct": 0.05,
}

#: 本模块会抛出的 ``RiskError.code`` 取值（供 API 层映射/文档使用）。
RISK_ERROR_CODES = (
    "RISK_HALTED",
    "RISK_ORDER_NOTIONAL",
    "RISK_MIN_NOTIONAL",
    "RISK_POSITION_NOTIONAL",
    "RISK_POSITION_PCT",
    "RISK_RATE_LIMIT",
    "RISK_PRICE_DEVIATION",
    "RISK_INSUFFICIENT_MARGIN",
    "RISK_INVALID_QUANTITY",
)

_RATE_WINDOW_SECONDS = 60.0
_RATE_SECOND_WINDOW_SECONDS = 1.0
_EPS = 1e-9


class RiskError(Exception):
    """风控拒绝（或数量非法）。``to_dict()`` 可直接作为 API 错误体。"""

    def __init__(self, message: str, code: str = "RISK_ERROR", details: Any = None) -> None:
        super().__init__(message)
        self.message = str(message)
        self.code = str(code or "RISK_ERROR")
        self.details = details

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "details": self.details}

    def __str__(self) -> str:  # pragma: no cover - 便于日志
        return self.message


# ---------------------------------------------------------------- 小工具
def _as_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(out) or math.isinf(out):
        return default
    return out


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "y", "t"):
        return True
    if text in ("0", "false", "no", "off", "n", "f", ""):
        return False
    return default


def _req_get(request: Any, key: str, default: Any = None) -> Any:
    """request 既支持 dict 也支持带同名属性的对象。"""
    if request is None:
        return default
    if isinstance(request, dict):
        return request.get(key, default)
    try:
        if key in request:  # type: ignore[operator]
            return request[key]
    except Exception:
        pass
    return getattr(request, key, default)


def _emit(logger: Any, level: str, category: str, message: str, data: Optional[dict] = None) -> None:
    """尽量兼容 StructuredLogger，同时不因日志问题影响风控主流程。"""
    if logger is None:
        return
    payload = data or {}
    try:
        log_fn = getattr(logger, "log", None)
        if callable(log_fn):
            try:
                log_fn(category, message, payload, level=level)
            except TypeError:
                log_fn(category, message, payload)
            return
        fn = getattr(logger, str(level).lower(), None)
        if callable(fn):
            try:
                fn(category, message, payload)
            except TypeError:
                fn(message, payload)
    except Exception:
        pass


class RiskManager:
    """账户级风控。所有公开方法均线程安全。"""

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        logger: Any = None,
        clock: Optional[Callable[[], float]] = None,
        leverage: Optional[float] = None,
    ) -> None:
        raw: Dict[str, Any] = dict(config) if isinstance(config, dict) else {}
        # 兼容直接传整个 risk.json 或 {"risk": {...}} 的包装；不破坏扁平配置。
        if isinstance(raw.get("risk"), dict) and not any(k in raw for k in DEFAULT_RISK_CONFIG):
            raw = dict(raw["risk"])
        if leverage is not None:
            raw["leverage"] = leverage
        self.config: Dict[str, Any] = dict(DEFAULT_RISK_CONFIG)
        self.config.update(raw)
        self.logger = logger
        self._clock: Callable[[], float] = clock if callable(clock) else time.time
        self._lock = threading.RLock()

        self.max_order_notional = _as_float(self.config.get("max_order_notional"), DEFAULT_RISK_CONFIG["max_order_notional"])
        self.max_position_notional = _as_float(self.config.get("max_position_notional"), DEFAULT_RISK_CONFIG["max_position_notional"])
        self.max_drawdown_pct = _as_float(self.config.get("max_drawdown_pct"), DEFAULT_RISK_CONFIG["max_drawdown_pct"])
        self.stop_loss_enabled = _as_bool(self.config.get("stop_loss_enabled"), DEFAULT_RISK_CONFIG["stop_loss_enabled"])
        self.stop_loss_pct = _as_float(self.config.get("stop_loss_pct"), DEFAULT_RISK_CONFIG["stop_loss_pct"])
        self.take_profit_enabled = _as_bool(self.config.get("take_profit_enabled"), DEFAULT_RISK_CONFIG["take_profit_enabled"])
        self.take_profit_pct = _as_float(self.config.get("take_profit_pct"), DEFAULT_RISK_CONFIG["take_profit_pct"])
        self.circuit_breaker_enabled = _as_bool(self.config.get("circuit_breaker_enabled"), DEFAULT_RISK_CONFIG["circuit_breaker_enabled"])
        self.max_consecutive_losses = _as_float(self.config.get("max_consecutive_losses"), DEFAULT_RISK_CONFIG["max_consecutive_losses"])
        self.max_orders_per_minute = _as_float(self.config.get("max_orders_per_minute"), DEFAULT_RISK_CONFIG["max_orders_per_minute"])
        self.max_orders_per_second = _as_float(self.config.get("max_orders_per_second"), DEFAULT_RISK_CONFIG["max_orders_per_second"])
        self.max_price_deviation_pct = _as_float(self.config.get("max_price_deviation_pct"), DEFAULT_RISK_CONFIG["max_price_deviation_pct"])
        self.min_order_notional = _as_float(self.config.get("min_order_notional"), DEFAULT_RISK_CONFIG["min_order_notional"])
        self.breaker_cooldown_seconds = _as_float(self.config.get("breaker_cooldown_seconds"), DEFAULT_RISK_CONFIG["breaker_cooldown_seconds"])
        self.max_available_position_pct = _as_float(self.config.get("max_available_position_pct"), DEFAULT_RISK_CONFIG["max_available_position_pct"])
        self.order_size_mode = str(self.config.get("order_size_mode") or DEFAULT_RISK_CONFIG["order_size_mode"])
        self.order_size_lots = _as_float(self.config.get("order_size_lots"), DEFAULT_RISK_CONFIG["order_size_lots"])
        self.order_size_notional = _as_float(self.config.get("order_size_notional"), DEFAULT_RISK_CONFIG["order_size_notional"])
        self.order_size_available_pct = _as_float(self.config.get("order_size_available_pct"), DEFAULT_RISK_CONFIG["order_size_available_pct"])
        self.order_size_equity_pct = _as_float(self.config.get("order_size_equity_pct"), DEFAULT_RISK_CONFIG["order_size_equity_pct"])
        self.auto_order_type = str(self.config.get("auto_order_type") or DEFAULT_RISK_CONFIG["auto_order_type"])
        self.auto_limit_offset_pct = _as_float(self.config.get("auto_limit_offset_pct"), DEFAULT_RISK_CONFIG["auto_limit_offset_pct"])
        self.leverage = _as_float(self.config.get("leverage"), 1.0) or 1.0
        if self.leverage <= 0:
            self.leverage = 1.0

        # ---- 会话状态（未经 start 时也保持安全默认）
        self._peak_equity: float = 0.0
        self._current_equity: float = 0.0
        self._drawdown_pct: float = 0.0
        self._max_drawdown_seen_pct: float = 0.0
        self._halted: bool = False
        self._halt_code: Optional[str] = None
        self._halt_reason: Optional[str] = None
        self._halted_at: Optional[float] = None
        self._halt_equity: Optional[float] = None
        self._consecutive_losses: int = 0
        self._order_times: List[float] = []
        self._started_at: Optional[float] = None
        self._has_equity: bool = False
        self._total_realized_pnl: float = 0.0
        self._trades_closed: int = 0

    def apply_config(self, config: Optional[Dict[str, Any]] = None) -> dict:
        """运行期热更新风控参数（v5.2）：保留熔断/连亏/订单时间窗/权益等会话状态。

        仅更新配置型限额；不重置 ``_halted``、``_order_times``、``_consecutive_losses`` 等状态。
        锁（locked）由 controller 管理，不在 RiskManager 内。
        """
        with self._lock:
            raw = dict(config or {}) if isinstance(config, dict) else {}
            if isinstance(raw.get("risk"), dict) and not any(k in raw for k in DEFAULT_RISK_CONFIG):
                raw = dict(raw["risk"])
            self.config = dict(DEFAULT_RISK_CONFIG)
            self.config.update(raw)
            c = self.config
            self.max_order_notional = _as_float(c.get("max_order_notional"), DEFAULT_RISK_CONFIG["max_order_notional"])
            self.max_position_notional = _as_float(c.get("max_position_notional"), DEFAULT_RISK_CONFIG["max_position_notional"])
            self.max_drawdown_pct = _as_float(c.get("max_drawdown_pct"), DEFAULT_RISK_CONFIG["max_drawdown_pct"])
            self.stop_loss_enabled = _as_bool(c.get("stop_loss_enabled"), DEFAULT_RISK_CONFIG["stop_loss_enabled"])
            self.stop_loss_pct = _as_float(c.get("stop_loss_pct"), DEFAULT_RISK_CONFIG["stop_loss_pct"])
            self.take_profit_enabled = _as_bool(c.get("take_profit_enabled"), DEFAULT_RISK_CONFIG["take_profit_enabled"])
            self.take_profit_pct = _as_float(c.get("take_profit_pct"), DEFAULT_RISK_CONFIG["take_profit_pct"])
            self.circuit_breaker_enabled = _as_bool(c.get("circuit_breaker_enabled"), DEFAULT_RISK_CONFIG["circuit_breaker_enabled"])
            self.max_consecutive_losses = _as_float(c.get("max_consecutive_losses"), DEFAULT_RISK_CONFIG["max_consecutive_losses"])
            self.max_orders_per_minute = _as_float(c.get("max_orders_per_minute"), DEFAULT_RISK_CONFIG["max_orders_per_minute"])
            self.max_orders_per_second = _as_float(c.get("max_orders_per_second"), DEFAULT_RISK_CONFIG["max_orders_per_second"])
            self.max_price_deviation_pct = _as_float(c.get("max_price_deviation_pct"), DEFAULT_RISK_CONFIG["max_price_deviation_pct"])
            self.min_order_notional = _as_float(c.get("min_order_notional"), DEFAULT_RISK_CONFIG["min_order_notional"])
            self.breaker_cooldown_seconds = _as_float(c.get("breaker_cooldown_seconds"), DEFAULT_RISK_CONFIG["breaker_cooldown_seconds"])
            self.max_available_position_pct = _as_float(c.get("max_available_position_pct"), DEFAULT_RISK_CONFIG["max_available_position_pct"])
            self.order_size_mode = str(c.get("order_size_mode") or DEFAULT_RISK_CONFIG["order_size_mode"])
            self.order_size_lots = _as_float(c.get("order_size_lots"), DEFAULT_RISK_CONFIG["order_size_lots"])
            self.order_size_notional = _as_float(c.get("order_size_notional"), DEFAULT_RISK_CONFIG["order_size_notional"])
            self.order_size_available_pct = _as_float(c.get("order_size_available_pct"), DEFAULT_RISK_CONFIG["order_size_available_pct"])
            self.order_size_equity_pct = _as_float(c.get("order_size_equity_pct"), DEFAULT_RISK_CONFIG["order_size_equity_pct"])
            self.auto_order_type = str(c.get("auto_order_type") or DEFAULT_RISK_CONFIG["auto_order_type"])
            self.auto_limit_offset_pct = _as_float(c.get("auto_limit_offset_pct"), DEFAULT_RISK_CONFIG["auto_limit_offset_pct"])
            # leverage 不在 UI 可调参数中；仅当配置显式带正数时更新，否则保留当前杠杆。
            lev = _as_float(c.get("leverage"), None)
            if lev is not None and lev > 0:
                self.leverage = lev
            return self.snapshot()

    # ------------------------------------------------------------ 时钟 / 工具
    def _now(self) -> float:
        try:
            value = float(self._clock())
            if math.isnan(value) or math.isinf(value):
                return time.time()
            return value
        except Exception:
            return time.time()

    def _prune_orders(self, now: Optional[float] = None) -> int:
        ts = self._now() if now is None else now
        cutoff = ts - _RATE_WINDOW_SECONDS
        self._order_times = [t for t in self._order_times if t > cutoff and t <= ts + _RATE_WINDOW_SECONDS]
        return len(self._order_times)

    def _log(self, level: str, message: str, data: Optional[dict] = None) -> None:
        _emit(self.logger, level, "risk", message, data)

    def _maybe_release_cooldown_locked(self, now: Optional[float] = None) -> bool:
        """冷却到期后自动解除熔断，并以当前权益重建峰值/回撤基线。

        语义：``breaker_cooldown_seconds <= 0`` 表示禁用自动解除（只能手动
        ``reset_halt``）；正数对最大回撤与连续亏损熔断均生效，且必须同时满足
        “权益已高于熔断触发时权益”。该检查是惰性的，由权益更新、下单校验、
        平仓结算与快照读取触发，无需额外后台线程。
        """
        if not self._halted or self._halted_at is None:
            return False
        cooldown = self.breaker_cooldown_seconds
        if cooldown is None or cooldown <= 0:
            return False
        ts = self._now() if now is None else now
        if ts + 1e-9 < self._halted_at + cooldown:
            return False
        if self._halt_equity is not None and self._current_equity <= self._halt_equity + 1e-9:
            return False
        old_code = self._halt_code
        old_reason = self._halt_reason
        self._halted = False
        self._halt_code = None
        self._halt_reason = None
        self._halted_at = None
        self._halt_equity = None
        self._peak_equity = self._current_equity
        self._drawdown_pct = 0.0
        self._max_drawdown_seen_pct = 0.0
        self._consecutive_losses = 0
        self._order_times = []
        self._started_at = ts
        self._log(
            "info",
            "熔断冷却结束且权益已恢复，已自动解除并重置峰值/连亏/订单窗口",
            {
                "halt_code": old_code,
                "halt_reason": old_reason,
                "cooldown_seconds": cooldown,
                "equity": self._current_equity,
            },
        )
        return True

    # ------------------------------------------------------------ 会话生命周期
    def start(self, equity: float) -> None:
        """开始新会话：重置权益峰值、回撤、熔断、连亏与频率窗口。"""
        with self._lock:
            eq = _as_float(equity, 0.0)
            assert eq is not None
            self._peak_equity = eq
            self._current_equity = eq
            self._drawdown_pct = 0.0
            self._max_drawdown_seen_pct = 0.0
            self._halted = False
            self._halt_code = None
            self._halt_reason = None
            self._halted_at = None
            self._halt_equity = None
            self._consecutive_losses = 0
            self._order_times = []
            self._started_at = self._now()
            self._has_equity = True
            self._total_realized_pnl = 0.0
            self._trades_closed = 0

    def update_equity(self, equity: float) -> dict:
        """更新当前权益/峰值/回撤；启用熔断保护且回撤达到上限时触发熔断。返回 snapshot。"""
        with self._lock:
            self._maybe_release_cooldown_locked()
            eq = _as_float(equity, None)
            if eq is None:
                return self.snapshot()
            if not self._has_equity:
                # 未显式 start 时首次 update 视为会话起点。
                self._peak_equity = eq
                self._has_equity = True
                self._started_at = self._now()
            self._current_equity = eq
            if eq > self._peak_equity:
                self._peak_equity = eq
            peak = self._peak_equity
            if peak > 0:
                dd = (peak - eq) / peak * 100.0
            else:
                dd = 0.0
            if dd < 0:
                dd = 0.0
            self._drawdown_pct = dd
            if dd > self._max_drawdown_seen_pct:
                self._max_drawdown_seen_pct = dd
            limit = self.max_drawdown_pct
            if self.circuit_breaker_enabled and (not self._halted) and limit is not None and limit > 0 and dd + 1e-9 >= limit:
                self._halted = True
                self._halt_code = "MAX_DRAWDOWN"
                self._halt_reason = f"账户回撤 {dd:.2f}% 达到上限 {limit:.2f}%，已触发最大回撤熔断"
                self._halted_at = self._now()
                self._halt_equity = eq
                self._log(
                    "warning",
                    self._halt_reason,
                    {"halt_code": self._halt_code, "drawdown_pct": round(dd, 4), "peak_equity": peak, "current_equity": eq},
                )
            return self.snapshot()

    def reset_halt(self, equity: Optional[float] = None) -> None:
        """解除熔断。传入 equity 时以该权益开启新的峰值/回撤基线。"""
        with self._lock:
            had_halt = self._halted
            self._halted = False
            self._halt_code = None
            self._halt_reason = None
            self._halted_at = None
            self._halt_equity = None
            self._consecutive_losses = 0
            self._order_times = []
            if equity is not None:
                eq = _as_float(equity, None)
                if eq is not None:
                    self._peak_equity = eq
                    self._current_equity = eq
                    self._drawdown_pct = 0.0
                    self._max_drawdown_seen_pct = 0.0
                    self._started_at = self._now()
                    self._has_equity = True
            if had_halt:
                self._log("info", "风控熔断已手动解除", {"equity": self._current_equity})

    # ------------------------------------------------------------ 下单前校验
    def _lever(self, request: Any, override: Optional[float]) -> float:
        candidates = [override, _req_get(request, "leverage", None), self.leverage]
        for candidate in candidates:
            value = _as_float(candidate, None)
            if value is not None and value > 0:
                return value
        return 1.0

    def _halt_details(self) -> dict:
        return {
            "halt_code": self._halt_code,
            "halt_reason": self._halt_reason,
            "drawdown_pct": round(self._drawdown_pct, 4),
            "consecutive_losses": self._consecutive_losses,
            "halted_at": self._halted_at,
        }

    def check_order(
        self,
        request: Any,
        *,
        equity: float,
        available: float,
        mark_price: float,
        position_qty: float = 0.0,
        open_orders: Any = None,
        leverage: Optional[float] = None,
    ) -> None:
        """下单前风控。放行返回 ``None``；拒绝抛 ``RiskError``。

        ``request`` 需要 ``qty``（base 币数量）、``order_type``（market/limit）、
        ``price``（限价单）与 ``reduce_only``；``side/symbol`` 仅用于错误详情。
        ``open_orders`` 目前仅作为预留参数（挂单不冻结保证金，契约未要求计入名义）。
        """
        with self._lock:
            self._maybe_release_cooldown_locked()
            req = request
            reduce_only = _as_bool(_req_get(req, "reduce_only", False), False)
            raw_qty = _req_get(req, "qty", None)
            qty = _as_float(raw_qty, None)
            symbol = _req_get(req, "symbol", None)
            side = _req_get(req, "side", None)

            # ---- reduce_only：只校验基本数量，始终允许降险平仓
            if reduce_only:
                if qty is None or qty <= 0:
                    err = RiskError(
                        "reduce_only 平仓数量必须为正数",
                        code="RISK_INVALID_QUANTITY",
                        details={"qty": raw_qty, "symbol": symbol, "side": side},
                    )
                    self._log("warning", err.message, {"code": err.code, "symbol": symbol})
                    raise err
                return None

            # ---- 1) 熔断
            if self._halted:
                err = RiskError(
                    f"风控熔断中，禁止开仓：{self._halt_reason or self._halt_code}",
                    code="RISK_HALTED",
                    details=self._halt_details(),
                )
                self._log("warning", err.message, {"code": err.code, "symbol": symbol})
                raise err

            mark = _as_float(mark_price, 0.0)
            assert mark is not None
            if mark <= 0:
                mark = 0.0
            order_type = str(_req_get(req, "order_type", "market") or "market").strip().lower()
            raw_price = _req_get(req, "price", None)
            limit_price = _as_float(raw_price, None) if order_type == "limit" else None
            # 契约：ref = 限价或 mark（限价单取限价；市价取 mark）
            ref_price = limit_price if (order_type == "limit" and limit_price is not None) else mark
            qty_for_notional = qty if (qty is not None and qty > 0) else 0.0
            order_notional = qty_for_notional * ref_price
            base_details = {
                "symbol": symbol,
                "side": side,
                "order_type": order_type,
                "qty": qty,
                "ref_price": ref_price,
                "mark_price": mark,
                "order_notional": round(order_notional, 8),
            }
            # 杠杆与可用资金同时用于「最大可用仓位百分比」与保证金校验（沿用原 _lever 规则）。
            lev = self._lever(req, leverage)
            avail = _as_float(available, 0.0)
            if avail is None:
                avail = 0.0

            # ---- 2) 单笔名义上限
            if self.max_order_notional is not None and self.max_order_notional > 0 and order_notional > self.max_order_notional + _EPS:
                err = RiskError(
                    f"单笔委托名义 {order_notional:.2f} 超过上限 {self.max_order_notional:.2f} USDT",
                    code="RISK_ORDER_NOTIONAL",
                    details={**base_details, "limit": self.max_order_notional},
                )
                self._log("warning", err.message, {"code": err.code, "symbol": symbol, "notional": round(order_notional, 4)})
                raise err

            # ---- 3) 最小名义
            if self.min_order_notional is not None and self.min_order_notional > 0 and order_notional < self.min_order_notional - _EPS:
                err = RiskError(
                    f"单笔委托名义 {order_notional:.2f} 低于最小下单金额 {self.min_order_notional:.2f} USDT",
                    code="RISK_MIN_NOTIONAL",
                    details={**base_details, "limit": self.min_order_notional},
                )
                self._log("warning", err.message, {"code": err.code, "symbol": symbol, "notional": round(order_notional, 4)})
                raise err

            # ---- 4) 持仓名义上限（同标的现有持仓 + 本单）
            pos_qty = abs(_as_float(position_qty, 0.0) or 0.0)
            position_notional = pos_qty * mark + order_notional
            if (
                self.max_position_notional is not None
                and self.max_position_notional > 0
                and position_notional > self.max_position_notional + _EPS
            ):
                err = RiskError(
                    f"持仓名义 {position_notional:.2f} 超过上限 {self.max_position_notional:.2f} USDT",
                    code="RISK_POSITION_NOTIONAL",
                    details={
                        **base_details,
                        "limit": self.max_position_notional,
                        "position_qty": pos_qty,
                        "position_notional": round(position_notional, 8),
                    },
                )
                self._log("warning", err.message, {"code": err.code, "symbol": symbol, "position_notional": round(position_notional, 4)})
                raise err

            # ---- 5) 频率限制（v5.2：最近 1s 滑窗 + 最近 60s 滑窗；均只统计已成功登记的非 reduce_only 订单）
            now = self._now()
            count = self._prune_orders(now)
            sec_limit = self.max_orders_per_second
            if sec_limit is not None and sec_limit > 0:
                sec_count = sum(
                    1 for t in self._order_times if t > (now - _RATE_SECOND_WINDOW_SECONDS - _EPS)
                )
                if sec_count >= int(math.floor(sec_limit + _EPS)):
                    err = RiskError(
                        "最近 1 秒订单数 %d 已达到上限 %d 笔（OKX 单标的单笔下单极限 %d 次/秒；本地阈值已留安全余量），请稍后再试"
                        % (sec_count, int(math.floor(sec_limit + _EPS)), int(OKX_ORDER_LIMITS["single_order_per_second"])),
                        code="RISK_RATE_LIMIT",
                        details={
                            **base_details,
                            "scope": "second",
                            "limit": int(math.floor(sec_limit + _EPS)),
                            "orders_last_second": sec_count,
                            "window_seconds": _RATE_SECOND_WINDOW_SECONDS,
                            "okx_single_order_limit_per_second": OKX_ORDER_LIMITS["single_order_per_second"],
                        },
                    )
                    self._log("warning", err.message, {"code": err.code, "scope": "second", "orders_last_second": sec_count})
                    raise err
            if self.max_orders_per_minute is not None and self.max_orders_per_minute > 0 and count >= int(self.max_orders_per_minute):
                err = RiskError(
                    f"最近 60 秒订单数 {count} 已达到上限 {int(self.max_orders_per_minute)} 笔，请稍后再试",
                    code="RISK_RATE_LIMIT",
                    details={**base_details, "scope": "minute", "limit": int(self.max_orders_per_minute), "orders_last_minute": count, "window_seconds": _RATE_WINDOW_SECONDS},
                )
                self._log("warning", err.message, {"code": err.code, "orders_last_minute": count})
                raise err

            # ---- 6) 限价偏离
            if (
                order_type == "limit"
                and limit_price is not None
                and mark > 0
                and self.max_price_deviation_pct is not None
                and self.max_price_deviation_pct >= 0
            ):
                deviation = abs(limit_price / mark - 1.0) * 100.0
                if deviation > self.max_price_deviation_pct + _EPS:
                    err = RiskError(
                        f"限价 {limit_price} 偏离标记价 {mark} 达 {deviation:.2f}%，超过上限 {self.max_price_deviation_pct:.2f}%",
                        code="RISK_PRICE_DEVIATION",
                        details={**base_details, "deviation_pct": round(deviation, 4), "limit": self.max_price_deviation_pct},
                    )
                    self._log("warning", err.message, {"code": err.code, "symbol": symbol, "deviation_pct": round(deviation, 4)})
                    raise err

            # ---- 7) 保证金充足性：order_notional / leverage > available
            margin_needed = order_notional / lev
            if margin_needed > avail + _EPS:
                err = RiskError(
                    f"可用保证金不足：本单需 {margin_needed:.2f} USDT，可用仅 {avail:.2f} USDT",
                    code="RISK_INSUFFICIENT_MARGIN",
                    details={
                        **base_details,
                        "leverage": lev,
                        "margin_required": round(margin_needed, 8),
                        "available": avail,
                    },
                )
                self._log("warning", err.message, {"code": err.code, "symbol": symbol, "margin_required": round(margin_needed, 4), "available": avail})
                raise err

            # ---- 8) 最大可用仓位百分比（v5.2 第 9 轮）：本单名义 ≤ 可用资金 × 杠杆 × 百分比
            # 放在保证金校验之后，保持既有错误优先级（保证金不足仍报 RISK_INSUFFICIENT_MARGIN）；
            # 手动与自动、市价与限价、net/hedge 两腿的每一笔开仓均强制校验。
            pct_limit = self.max_available_position_pct
            if pct_limit is not None and pct_limit > 0:
                cap_notional = max(0.0, avail) * lev * pct_limit / 100.0
                if order_notional > cap_notional + _EPS:
                    err = RiskError(
                        "本单名义 %.2f 超过「最大可用仓位百分比」上限 %.2f USDT（可用 %.2f × 杠杆 %g × %g%%）；请减小手数或调大百分比"
                        % (order_notional, cap_notional, avail, lev, pct_limit),
                        code="RISK_POSITION_PCT",
                        details={
                            **base_details,
                            "limit": pct_limit,
                            "max_available_position_pct": pct_limit,
                            "available": avail,
                            "leverage": lev,
                            "cap_notional": round(cap_notional, 8),
                            "position_qty": pos_qty,
                            "position_notional": round(position_notional, 8),
                        },
                    )
                    self._log("warning", err.message, {"code": err.code, "symbol": symbol, "order_notional": round(order_notional, 4), "cap_notional": round(cap_notional, 4), "pct": pct_limit})
                    raise err
            return None

    def register_order(self, request: Any = None) -> None:
        """记录一笔已成功提交的订单时间戳（仅非 reduce_only；``None`` 视为普通开仓单）。"""
        with self._lock:
            if request is not None and _as_bool(_req_get(request, "reduce_only", False), False):
                return None
            now = self._now()
            self._order_times.append(now)
            self._prune_orders(now)
            return None

    def on_trade_closed(self, pnl: float) -> None:
        """一笔已平仓交易结算后更新连亏计数；达到阈值触发连续亏损熔断。"""
        with self._lock:
            self._maybe_release_cooldown_locked()
            value = _as_float(pnl, 0.0)
            if value is None:
                value = 0.0
            self._trades_closed += 1
            self._total_realized_pnl += value
            if value < 0:
                self._consecutive_losses += 1
            else:
                # 盈亏平衡/盈利均打断"连续亏损"
                self._consecutive_losses = 0
            limit = self.max_consecutive_losses
            if (
                self.circuit_breaker_enabled
                and value < 0
                and (not self._halted)
                and limit is not None
                and limit > 0
                and self._consecutive_losses >= int(limit)
            ):
                self._halted = True
                self._halt_code = "CONSECUTIVE_LOSSES"
                self._halt_reason = f"连续亏损 {self._consecutive_losses} 笔，达到上限 {int(limit)} 笔，已触发连续亏损熔断"
                self._halted_at = self._now()
                self._halt_equity = self._current_equity
                self._log(
                    "warning",
                    self._halt_reason,
                    {"halt_code": self._halt_code, "consecutive_losses": self._consecutive_losses, "last_pnl": value},
                )
            return None

    # ------------------------------------------------------------ 止盈止损
    def _thresholds(self, position: Any) -> Optional[tuple]:
        if not isinstance(position, dict):
            try:
                position = dict(position)
            except Exception:
                return None
        side = str(position.get("side") or position.get("position_side") or "").strip().lower()
        if side not in ("long", "short"):
            return None
        entry = _as_float(position.get("entry_price", position.get("entry")), None)
        if entry is None or entry <= 0:
            return None
        return side, entry

    def check_stop_loss(self, position: dict, mark_price: float) -> bool:
        """是否触发止损（多：mark<=entry*(1-pct/100)；空：mark>=entry*(1+pct/100)）。"""
        with self._lock:
            if not self.stop_loss_enabled:
                return False
            pct = self.stop_loss_pct
            if pct is None or pct < 0:
                return False
            parsed = self._thresholds(position)
            mark = _as_float(mark_price, None)
            if parsed is None or mark is None or mark <= 0:
                return False
            side, entry = parsed
            eps = 1e-9 * max(entry, 1.0)
            if side == "long":
                return mark <= entry * (1.0 - pct / 100.0) + eps
            return mark >= entry * (1.0 + pct / 100.0) - eps

    def check_take_profit(self, position: dict, mark_price: float) -> bool:
        """是否触发止盈（多：mark>=entry*(1+pct/100)；空：mark<=entry*(1-pct/100)）。"""
        with self._lock:
            if not self.take_profit_enabled:
                return False
            pct = self.take_profit_pct
            if pct is None or pct < 0:
                return False
            parsed = self._thresholds(position)
            mark = _as_float(mark_price, None)
            if parsed is None or mark is None or mark <= 0:
                return False
            side, entry = parsed
            eps = 1e-9 * max(entry, 1.0)
            if side == "long":
                return mark >= entry * (1.0 + pct / 100.0) - eps
            return mark <= entry * (1.0 - pct / 100.0) + eps

    # ------------------------------------------------------------ 快照
    def snapshot(self) -> dict:
        with self._lock:
            now = self._now()
            self._maybe_release_cooldown_locked(now)
            count = self._prune_orders(now)
            second_count = sum(1 for t in self._order_times if t > (now - _RATE_SECOND_WINDOW_SECONDS - _EPS))
            remaining = 0.0
            if self._halted and self._halted_at is not None and self.breaker_cooldown_seconds is not None and self.breaker_cooldown_seconds > 0:
                remaining = max(0.0, self._halted_at + self.breaker_cooldown_seconds - now)
            return {
                "halted": bool(self._halted),
                "halt_code": self._halt_code,
                "halt_reason": self._halt_reason,
                "halted_at": self._halted_at,
                "drawdown_pct": round(self._drawdown_pct, 6),
                "max_drawdown_seen_pct": round(self._max_drawdown_seen_pct, 6),
                "peak_equity": self._peak_equity,
                "current_equity": self._current_equity,
                "consecutive_losses": self._consecutive_losses,
                "orders_last_minute": count,
                "orders_last_second": second_count,
                "stop_loss_enabled": bool(self.stop_loss_enabled),
                "stop_loss_pct": self.stop_loss_pct,
                "take_profit_enabled": bool(self.take_profit_enabled),
                "take_profit_pct": self.take_profit_pct,
                "circuit_breaker_enabled": bool(self.circuit_breaker_enabled),
                "breaker_cooldown_seconds": self.breaker_cooldown_seconds,
                "breaker_cooldown_remaining_seconds": round(remaining, 6),
                "leverage": self.leverage,
                "limits": {
                    "max_order_notional": self.max_order_notional,
                    "max_position_notional": self.max_position_notional,
                    "max_available_position_pct": self.max_available_position_pct,
                    "order_size_mode": self.order_size_mode,
                    "order_size_lots": self.order_size_lots,
                    "order_size_notional": self.order_size_notional,
                    "order_size_available_pct": self.order_size_available_pct,
                    "order_size_equity_pct": self.order_size_equity_pct,
                    "auto_order_type": self.auto_order_type,
                    "auto_limit_offset_pct": self.auto_limit_offset_pct,
                    "max_drawdown_pct": self.max_drawdown_pct,
                    "max_orders_per_minute": self.max_orders_per_minute,
                    "max_orders_per_second": self.max_orders_per_second,
                    "max_price_deviation_pct": self.max_price_deviation_pct,
                    "max_consecutive_losses": self.max_consecutive_losses,
                    "min_order_notional": self.min_order_notional,
                    "breaker_cooldown_seconds": self.breaker_cooldown_seconds,
                },
            }
