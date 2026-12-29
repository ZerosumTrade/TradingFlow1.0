"""Strategy workshop application service.

The controller remains a thin public facade; scheme resolution, payload
normalization, backend dispatch, locking, persistence and error translation live
here.  Domain rules shared with backend/native adapters live in
:mod:`tradingflow.contracts.strategy`.
"""
from __future__ import annotations

import copy
import importlib
import math
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple

from ..backtest import BacktestError, BacktestValidationError
from ..contracts.strategy import (
    BACKEND_ERROR_STATUS,
    BACKTEST_LOCK_TIMEOUT_MSG,
    COMPARISON_RISK_KEYS,
    MAX_OPTIMIZATION_TRIALS,
    MAX_PORTFOLIO_LEGS,
    MAX_REPLAY_EVENTS,
    MAX_SEARCH_SPACE_VALUES,
    STRATEGY_OBJECTIVES,
    SearchSpaceError,
    StrategyErrorCode,
    is_finite_number,
    parse_int_arg,
    payload_range_ms,
    resolve_strategy_scheme,
    validate_position_size_pct,
    validate_save_result_flag,
    validate_search_space,
)
from ..datasources import DataSourceError
from ..live.engine import map_error_status
from ..live.errors import LiveError
from ..timeframes import is_valid_timeframe
from ..utils import now_ms

def backtest_live_error(exc: BacktestError) -> LiveError:
    """Map backend errors without losing business codes or upstream status."""
    code = str(getattr(exc, "code", "") or StrategyErrorCode.BACKTEST_ERROR)
    status = map_error_status(code, default=400)
    if code == "DATA_UNAVAILABLE":
        text = str(getattr(exc, "details", "") or "").lower()
        if any(token in text for token in ("rate_limit", "rate limited", "too many requests", "过于频繁", "限频")):
            status = 429
        elif any(token in text for token in ("network", "connection", "timeout", "timed out", "网络", "连接", "超时")):
            status = 502
        else:
            status = 409
    cause = exc.__cause__
    if isinstance(cause, DataSourceError):
        cause_code = str(getattr(cause, "code", "") or "DATA_SOURCE_ERROR")
        details = getattr(cause, "details", None)
        upstream = details.get("upstream_code") if isinstance(details, dict) else None
        status = map_error_status(upstream or cause_code, default=map_error_status(cause_code, default=status))
    return LiveError(
        str(getattr(exc, "message", None) or exc),
        code=code,
        status=status,
        details=getattr(exc, "details", None),
    )


class StrategyService:
    """Coordinate strategy workflows for an :class:`AppController` protocol."""

    def __init__(self, controller: Any) -> None:
        self._controller = controller

    @property
    def controller(self) -> Any:
        return self._controller

    @staticmethod
    def strategy_backend(module_name: str, function_name: str) -> Any:
        """Load an optional strategy backend with an explicit 503 boundary."""
        try:
            module = importlib.import_module("..backtest." + module_name, package=__package__)
        except (ImportError, ModuleNotFoundError) as exc:
            raise LiveError(
                "策略后端模块尚未加载：%s" % module_name,
                StrategyErrorCode.STRATEGY_BACKEND_UNAVAILABLE,
                503,
            ) from exc
        function = getattr(module, function_name, None)
        if not callable(function):
            raise LiveError(
                "策略后端接口不可用：%s.%s" % (module_name, function_name),
                StrategyErrorCode.STRATEGY_BACKEND_UNAVAILABLE,
                503,
            )
        return function

    def resolve_scheme(self, payload: Any) -> Dict[str, Any]:
        return resolve_strategy_scheme(self._controller, payload)

    def comparison_context(
        self,
        payload: Dict[str, Any],
        scheme: Dict[str, Any],
        *,
        symbols: Optional[List[str]] = None,
        timeframe: Optional[str] = None,
        source: Optional[str] = None,
        bars: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Snapshot the effective market/risk context for comparable runs."""
        controller = self._controller
        backtest_config = controller.config.backtest() or {}
        engine = getattr(controller, "backtest_engine", None)
        effective = getattr(engine, "effective_backtest_config", None)
        engine_config = effective() if callable(effective) else dict(getattr(engine, "backtest_config", None) or {})
        if not isinstance(engine_config, dict):
            engine_config = {}

        raw_symbols = symbols if symbols is not None else payload.get("symbols")
        if raw_symbols is None:
            raw_symbols = scheme.get("symbols") or []
        if not isinstance(raw_symbols, list):
            raw_symbols = []
        locked_symbols: List[str] = []
        for raw in raw_symbols:
            symbol = str(raw or "").strip()
            if symbol and symbol not in locked_symbols:
                locked_symbols.append(symbol)

        locked_timeframe = str(
            timeframe or payload.get("timeframe") or scheme.get("timeframe")
            or engine_config.get("default_timeframe") or backtest_config.get("default_timeframe") or "5m"
        )
        raw_bars = bars if bars is not None else payload.get("bars")
        if raw_bars is None:
            raw_bars = engine_config.get("bars", backtest_config.get("bars", 600))
        try:
            locked_bars = int(raw_bars)
        except (TypeError, ValueError, OverflowError):
            locked_bars = int(backtest_config.get("bars") or 600)

        locked_source = source or payload.get("source")
        if locked_source is None or str(locked_source).strip().lower() in ("", "auto"):
            locked_source = controller._resolve_backtest_source(locked_source)
        locked_source = str(locked_source).strip()
        start_ms, end_ms = payload_range_ms(payload)
        risk = {
            key: copy.deepcopy(engine_config[key])
            for key in COMPARISON_RISK_KEYS
            if engine_config.get(key) is not None
        }
        risk["config"] = copy.deepcopy(controller.config.risk() or {})
        return {
            "symbols": locked_symbols,
            "timeframe": locked_timeframe,
            "bars": locked_bars,
            "source": locked_source,
            "range": {
                "start_ms": int(start_ms) if start_ms is not None else None,
                "end_ms": int(end_ms) if end_ms is not None else None,
                "data_mode": str(payload.get("data_mode") or "auto").strip().lower(),
            },
            "risk": risk,
        }

    @staticmethod
    def assert_comparison_context(expected: Any, actual: Dict[str, Any]) -> None:
        if expected is None:
            return
        if not isinstance(expected, dict):
            raise LiveError("comparison_context 必须是对象", StrategyErrorCode.INVALID_ARGUMENT, 400)
        if expected != actual:
            raise LiveError(
                "回测比较上下文已变化，禁止混用不同行情/风控结果",
                StrategyErrorCode.COMPARISON_CONTEXT_MISMATCH,
                409,
                {"expected": expected, "actual": actual},
            )

    def strategy_symbols(self, raw: Any) -> List[str]:
        if not isinstance(raw, list) or not raw:
            raise LiveError("symbols 必须为非空数组", StrategyErrorCode.INVALID_ARGUMENT, 400)
        symbols: List[str] = []
        for item in raw:
            symbol = str(item or "").strip()
            if symbol not in self._controller.symbol_map:
                raise LiveError("未知标的：%s" % (symbol or "(空)"), StrategyErrorCode.INVALID_SYMBOL, 400)
            if symbol not in symbols:
                symbols.append(symbol)
        return symbols

    def strategy_payload(
        self,
        payload: Dict[str, Any],
        scheme: Dict[str, Any],
        *,
        replay: bool = False,
    ) -> Dict[str, Any]:
        """Normalize shared market arguments without mutating the caller."""
        controller = self._controller
        out = copy.deepcopy(payload)
        out.pop("scheme", None)
        out.pop("scheme_id", None)
        validate_save_result_flag(out)
        timeframe = str(
            out.get("timeframe") or scheme.get("timeframe")
            or (controller.config.backtest() or {}).get("default_timeframe") or "5m"
        )
        if not is_valid_timeframe(timeframe):
            raise LiveError("不支持的周期：%s" % timeframe, StrategyErrorCode.INVALID_TIMEFRAME, 400)
        out["timeframe"] = timeframe
        if not replay and out.get("bars") is not None:
            out["bars"] = parse_int_arg(
                out.get("bars"), "bars", int((controller.config.backtest() or {}).get("bars") or 600), 50, 16000,
            )
        if out.get("symbols") is not None:
            out["symbols"] = self.strategy_symbols(out.get("symbols"))
        if replay:
            # Replay source is a mode label, not a market data source.  Real
            # events always use "events"; synthetic mode is explicitly selected.
            source = out.get("source")
            if source is None:
                out["source"] = "events"
            elif not isinstance(source, str) or not source.strip():
                raise LiveError("source 必须为非空字符串", StrategyErrorCode.INVALID_ARGUMENT, 400)
            else:
                out["source"] = source.strip()
        else:
            source = controller._resolve_backtest_source(out.get("source"))
            try:
                valid_sources = {
                    str(row.get("id") or row.get("source_id"))
                    for row in controller.data_registry.list_sources()
                }
            except Exception:
                valid_sources = set()
            if valid_sources and source not in valid_sources:
                raise LiveError("未知数据源：%s" % source, StrategyErrorCode.INVALID_SOURCE, 400)
            out["source"] = source
        start_ms, end_ms = payload_range_ms(out)
        if start_ms is not None:
            out["start_ms"] = int(start_ms)
            out["end_ms"] = int(end_ms)
        return out

    def optimization_payload(self, payload: Dict[str, Any], scheme: Dict[str, Any]) -> Dict[str, Any]:
        out = self.strategy_payload(payload, scheme)
        try:
            out["search_space"] = validate_search_space(
                scheme, out.get("search_space"), max_values=MAX_SEARCH_SPACE_VALUES,
            )
        except SearchSpaceError as exc:
            raise LiveError(
                "参数搜索空间无效：" + "；".join(exc.errors[:3]),
                StrategyErrorCode.OPTIMIZATION_INVALID,
                400,
                {"errors": exc.errors},
            ) from exc
        objective = str(out.get("objective") or "total_return_pct").strip()
        if objective not in STRATEGY_OBJECTIVES:
            raise LiveError(
                "objective 仅支持 %s" % " / ".join(STRATEGY_OBJECTIVES),
                StrategyErrorCode.OPTIMIZATION_INVALID,
                400,
            )
        out["objective"] = objective
        out["max_trials"] = parse_int_arg(out.get("max_trials"), "max_trials", 50, 1, MAX_OPTIMIZATION_TRIALS)
        ratio_raw = out.get("train_ratio", 0.7)
        if isinstance(ratio_raw, bool):
            raise LiveError("train_ratio 必须为 0–1 之间的数字", StrategyErrorCode.OPTIMIZATION_INVALID, 400)
        try:
            ratio = float(ratio_raw)
        except (TypeError, ValueError, OverflowError):
            raise LiveError("train_ratio 必须为 0–1 之间的数字", StrategyErrorCode.OPTIMIZATION_INVALID, 400)
        if not math.isfinite(ratio) or not 0.0 < ratio < 1.0:
            raise LiveError("train_ratio 必须为 0–1 之间的数字", StrategyErrorCode.OPTIMIZATION_INVALID, 400)
        out["train_ratio"] = ratio
        if "forward" in out and not isinstance(out.get("forward"), bool):
            raise LiveError("forward 必须为布尔值", StrategyErrorCode.OPTIMIZATION_INVALID, 400)
        out.setdefault("forward", False)
        sampling = str(out.get("sampling") or "auto").strip().lower()
        if sampling not in ("auto", "grid", "random"):
            raise LiveError("sampling 仅支持 auto / grid / random", StrategyErrorCode.OPTIMIZATION_INVALID, 400)
        out["sampling"] = sampling
        if out.get("seed") is not None:
            out["seed"] = parse_int_arg(out.get("seed"), "seed", 42, 0, 2_147_483_647)
        if out.get("position_size_pct") is not None:
            try:
                out["position_size_pct"] = validate_position_size_pct(out["position_size_pct"])
            except ValueError as exc:
                raise LiveError(str(exc), StrategyErrorCode.OPTIMIZATION_INVALID, 400) from exc
        return out

    @staticmethod
    def result_or_error(
        result: Any,
        *,
        default_code: str = StrategyErrorCode.STRATEGY_FAILED,
        default_status: int = 400,
    ) -> Dict[str, Any]:
        if not isinstance(result, dict):
            raise LiveError("策略后端返回格式异常", StrategyErrorCode.STRATEGY_INVALID_RESPONSE, 502)
        if result.get("ok") is False:
            error = result.get("error")
            if isinstance(error, dict):
                code = str(error.get("code") or default_code)
                message = str(error.get("message") or "策略运行失败")
                details = error.get("details")
            else:
                code = default_code
                message = str(error or result.get("message") or "策略运行失败")
                details = result.get("details")
            status = BACKEND_ERROR_STATUS.get(code, map_error_status(code, default=default_status))
            raise LiveError(message, code, status, details)
        return result

    def save_best(
        self,
        payload: Dict[str, Any],
        scheme: Dict[str, Any],
        result: Dict[str, Any],
        *,
        include_forward: bool = False,
    ) -> Dict[str, Any]:
        """Persist best results only after an explicit ``save_result=true``."""
        result = dict(result)
        if payload.get("save_result") is not True:
            result["saved"] = False
            result["saved_result_ids"] = []
            return result
        candidates: List[Dict[str, Any]] = []
        best = result.get("best")
        if isinstance(best, dict) and isinstance(best.get("result"), dict):
            candidates.append(best["result"])
        if include_forward:
            forward = result.get("forward")
            forward_best = forward.get("best") if isinstance(forward, dict) else None
            if isinstance(forward_best, dict) and isinstance(forward_best.get("result"), dict):
                candidates.append(forward_best["result"])
        saved_ids: List[str] = []
        seen: set = set()
        for item in candidates:
            marker = str(item.get("result_id") or id(item))
            if marker in seen:
                continue
            seen.add(marker)
            try:
                saved = self._controller.repository.save_result(str(scheme["id"]), item)
            except Exception as exc:
                self._controller.logger.error(
                    "backtest", "策略寻优结果保存失败", {"scheme_id": scheme.get("id"), "error": str(exc)},
                )
                raise LiveError("策略结果保存失败：%s" % exc, StrategyErrorCode.RESULT_SAVE_FAILED, 500) from exc
            if isinstance(saved, dict) and saved.get("result_id"):
                saved_ids.append(str(saved["result_id"]))
        result["saved"] = bool(saved_ids)
        result["saved_result_ids"] = saved_ids
        return result

    @contextmanager
    def _run_locked(self) -> Iterator[None]:
        lock = self._controller._run_lock
        if not lock.acquire(blocking=False):
            raise LiveError(BACKTEST_LOCK_TIMEOUT_MSG, StrategyErrorCode.BACKTEST_RUNNING, 409)
        try:
            yield
        finally:
            try:
                lock.release()
            except Exception:
                pass

    def _execute_backend(
        self,
        function: Any,
        arguments: Tuple[Any, ...],
        *,
        validation_code: str,
        failure_code: str,
        failure_message: str,
        log_message: str,
        log_data: Optional[Dict[str, Any]] = None,
        failure_status: int = 500,
    ) -> Dict[str, Any]:
        """Run one backend under the shared lock and translate its errors."""
        with self._run_locked():
            try:
                return function(*arguments)
            except BacktestValidationError as exc:
                raise LiveError(
                    getattr(exc, "message", str(exc)),
                    code=str(getattr(exc, "code", "") or validation_code),
                    status=400,
                    details=getattr(exc, "details", None),
                ) from exc
            except BacktestError as exc:
                raise backtest_live_error(exc) from exc
            except LiveError:
                raise
            except Exception as exc:
                self._controller.logger.error("backtest", log_message, dict(log_data or {}, error=str(exc)))
                raise LiveError(failure_message, failure_code, failure_status) from exc

    def _run_optimization(self, payload: Any, *, force_forward: bool) -> Dict[str, Any]:
        scheme = self.resolve_scheme(payload)
        request = self.optimization_payload(payload, scheme)
        if force_forward:
            request["forward"] = True
        context = self.comparison_context(request, scheme)
        self.assert_comparison_context(request.get("comparison_context"), context)
        run = self.strategy_backend("optimization", "run_parameter_optimization")
        label = "前向验证" if force_forward else "参数寻优"
        result = self._execute_backend(
            run,
            (self._controller.backtest_engine, scheme, request),
            validation_code=StrategyErrorCode.OPTIMIZATION_INVALID,
            failure_code=StrategyErrorCode.FORWARD_VALIDATION_FAILED if force_forward else StrategyErrorCode.OPTIMIZATION_FAILED,
            failure_message="%s执行失败，请查看运行日志" % label,
            log_message="%s执行异常" % label,
            log_data={"scheme_id": scheme.get("id")},
        )
        result = dict(self.result_or_error(result, default_code=StrategyErrorCode.OPTIMIZATION_INVALID))
        result.setdefault("comparison_context", context)
        return self.save_best(payload, scheme, result, include_forward=True)

    def optimize_strategy(self, payload: Any) -> Dict[str, Any]:
        return self._run_optimization(payload, force_forward=False)

    def forward_validate_strategy(self, payload: Any) -> Dict[str, Any]:
        return self._run_optimization(payload, force_forward=True)

    def _portfolio_legs(self, payload: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        controller = self._controller
        raw_legs = payload.get("legs")
        if not isinstance(raw_legs, list) or not raw_legs:
            raise LiveError("legs 必须为非空数组", StrategyErrorCode.PORTFOLIO_INVALID, 400)
        if len(raw_legs) > MAX_PORTFOLIO_LEGS:
            raise LiveError("组合腿过多（上限 %d）" % MAX_PORTFOLIO_LEGS, StrategyErrorCode.PORTFOLIO_INVALID, 400)
        base_scheme = (
            self.resolve_scheme(payload)
            if payload.get("scheme") is not None or payload.get("scheme_id") is not None else None
        )
        request = self.strategy_payload(
            payload,
            base_scheme or {"timeframe": (controller.config.backtest() or {}).get("default_timeframe") or "5m"},
        )
        legs: List[Dict[str, Any]] = []
        for index, raw in enumerate(raw_legs):
            if not isinstance(raw, dict):
                raise LiveError("legs[%d] 必须为对象" % index, StrategyErrorCode.PORTFOLIO_INVALID, 400)
            leg = copy.deepcopy(raw)
            if isinstance(leg.get("scheme"), dict):
                scheme = self.resolve_scheme({"scheme": leg["scheme"]})
            else:
                scheme_id = str(leg.get("scheme_id") or "").strip()
                if not scheme_id:
                    raise LiveError("legs[%d] 缺少 scheme 或 scheme_id" % index, StrategyErrorCode.PORTFOLIO_INVALID, 400)
                scheme = controller._get_scheme_or_404(scheme_id)
                errors = controller._validate_scheme_errors(scheme)
                if errors:
                    raise LiveError(
                        "legs[%d] 方案校验失败" % index,
                        StrategyErrorCode.SCHEME_INVALID,
                        400,
                        {"errors": errors},
                    )
            weight = leg.get("weight")
            if not is_finite_number(weight):
                raise LiveError("legs[%d].weight 必须为有限数字" % index, StrategyErrorCode.PORTFOLIO_INVALID, 400)
            if leg.get("symbols") is not None:
                leg["symbols"] = self.strategy_symbols(leg.get("symbols"))
            if leg.get("timeframe") is not None and not is_valid_timeframe(str(leg.get("timeframe"))):
                raise LiveError("legs[%d].timeframe 非法" % index, StrategyErrorCode.INVALID_TIMEFRAME, 400)
            leg["scheme"] = scheme
            legs.append(leg)
        return legs, request

    def run_portfolio_backtest(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", StrategyErrorCode.INVALID_ARGUMENT, 400)
        legs, request = self._portfolio_legs(payload)
        run = self.strategy_backend("portfolio", "run_portfolio_backtest")
        result = self._execute_backend(
            run,
            (self._controller.backtest_engine, legs, request),
            validation_code=StrategyErrorCode.PORTFOLIO_INVALID,
            failure_code=StrategyErrorCode.PORTFOLIO_FAILED,
            failure_message="组合回测执行失败，请查看运行日志",
            log_message="组合回测执行异常",
        )
        return self.result_or_error(result, default_code=StrategyErrorCode.PORTFOLIO_INVALID)

    @staticmethod
    def _provided_replay_events(payload: Dict[str, Any], event_source: str) -> Optional[Tuple[List[Dict[str, Any]], str]]:
        if payload.get("events") is None:
            return None
        raw = payload.get("events")
        if not isinstance(raw, list):
            raise LiveError("events 必须为数组", StrategyErrorCode.REPLAY_INVALID, 400)
        if len(raw) > MAX_REPLAY_EVENTS:
            raise LiveError("回放事件过多（上限 %d）" % MAX_REPLAY_EVENTS, StrategyErrorCode.REPLAY_EVENTS_LIMIT, 400)
        events = [copy.deepcopy(item) for item in raw]
        if event_source == "synthetic" and not events:
            return [], "synthetic"
        return events, "provided"

    @staticmethod
    def _normalise_live_trades(raw: Any, symbol: str, limit: int) -> List[Dict[str, Any]]:
        if isinstance(raw, dict):
            raw = raw.get("trades") or raw.get("data") or []
        events: List[Dict[str, Any]] = []
        if not isinstance(raw, (list, tuple)):
            return events
        for item in raw:
            if not isinstance(item, dict):
                continue
            event = copy.deepcopy(item)
            event["kind"] = "trade"
            if event.get("time") is None:
                event["time"] = event.get("ts", event.get("timestamp", now_ms()))
            if event.get("price") is None:
                event["price"] = item.get("price")
            if event.get("qty") is None:
                event["qty"] = item.get("qty", item.get("size", item.get("amount")))
            event.setdefault("symbol", symbol)
            events.append(event)
        return events[-limit:]

    def _live_orderbook_event(self, adapter: Any, symbol: str) -> Optional[Dict[str, Any]]:
        get_orderbook = getattr(adapter, "get_orderbook", None)
        if not callable(get_orderbook):
            return None
        try:
            orderbook = get_orderbook(symbol)
        except Exception as exc:
            self._controller._log_throttled(
                "replay_orderbook_" + symbol,
                "读取实时盘口失败",
                {"symbol": symbol, "error": str(getattr(exc, "message", exc))},
            )
            return None
        if not isinstance(orderbook, dict):
            return None
        try:
            bid = float((orderbook.get("bids") or [])[0]["price"])
            ask = float((orderbook.get("asks") or [])[0]["price"])
        except Exception:
            return None
        if not (bid > 0 and ask >= bid and math.isfinite(bid) and math.isfinite(ask)):
            return None
        return {
            "time": orderbook.get("ts") or orderbook.get("time") or now_ms(),
            "price": (bid + ask) / 2.0,
            "qty": 0.0,
            "side": None,
            "kind": "orderbook",
            "bid": bid,
            "ask": ask,
            "symbol": symbol,
        }

    def _live_replay_events(self, payload: Dict[str, Any], scheme: Dict[str, Any], event_source: str, limit: int) -> Tuple[List[Dict[str, Any]], str]:
        controller = self._controller
        engine = controller.engine
        adapter = getattr(engine, "adapter", None) if engine is not None else None
        if adapter is None:
            raise LiveError(
                "实盘引擎未运行且没有足够真实回放事件；合成回放必须显式 event_source=synthetic",
                StrategyErrorCode.REPLAY_INSUFFICIENT_REAL_EVENTS,
                409,
                {"event_source": event_source, "reason": "live_engine_unavailable"},
            )
        raw_symbol = payload.get("symbol") or (scheme.get("symbols") or [None])[0]
        symbol = controller._require_symbol(raw_symbol)
        get_trades = getattr(adapter, "get_recent_trades", None)
        raw: Any = []
        if callable(get_trades):
            try:
                raw = get_trades(symbol, limit=limit)
            except Exception as exc:
                controller._log_throttled(
                    "replay_trades_" + symbol,
                    "读取实时逐笔失败，尝试盘口快照",
                    {"symbol": symbol, "error": str(getattr(exc, "message", exc))},
                )
        events = self._normalise_live_trades(raw, symbol, limit)
        if events:
            return events, "live", limit
        orderbook_event = self._live_orderbook_event(adapter, symbol)
        if orderbook_event is not None:
            return [orderbook_event], "live_orderbook", limit
        raise LiveError(
            "实时逐笔与盘口均为空，真实回放事件不足；合成回放必须显式 event_source=synthetic",
            StrategyErrorCode.REPLAY_INSUFFICIENT_REAL_EVENTS,
            409,
            {"event_source": event_source, "reason": "no_real_events"},
        )

    def resolve_replay_events(
        self,
        payload: Dict[str, Any],
        scheme: Dict[str, Any],
    ) -> Tuple[List[Dict[str, Any]], str, int]:
        """Resolve explicit events first, then live trades/orderbook; synthetic is opt-in."""
        event_source = str(payload.get("event_source") or "provided").strip().lower()
        if event_source not in ("provided", "live", "synthetic", "auto"):
            raise LiveError(
                "event_source 仅支持 provided / live / synthetic / auto",
                StrategyErrorCode.INVALID_ARGUMENT,
                400,
            )
        synthetic = payload.get("synthetic_if_empty", False)
        if not isinstance(synthetic, bool):
            raise LiveError("synthetic_if_empty 必须为布尔值", StrategyErrorCode.INVALID_ARGUMENT, 400)
        limit = parse_int_arg(payload.get("limit", payload.get("event_limit", 200)), "limit", 200, 1, MAX_REPLAY_EVENTS)
        provided = self._provided_replay_events(payload, event_source)
        if provided is not None:
            return provided[0], provided[1], limit
        if event_source == "synthetic":
            return [], "synthetic", limit
        if event_source not in ("live", "auto"):
            return [], "provided", limit
        return self._live_replay_events(payload, scheme, event_source, limit)

    def _save_replay_result(
        self,
        payload: Dict[str, Any],
        scheme: Dict[str, Any],
        result: Dict[str, Any],
    ) -> Dict[str, Any]:
        replay_result = result.get("result") if isinstance(result.get("result"), dict) else result
        if payload.get("save_result") is not True or not isinstance(replay_result.get("metrics"), dict):
            result["saved"] = False
            return result
        try:
            saved = self._controller.repository.save_result(str(scheme["id"]), replay_result)
        except Exception as exc:
            raise LiveError("回放结果保存失败：%s" % exc, StrategyErrorCode.RESULT_SAVE_FAILED, 500) from exc
        result["saved"] = True
        result["saved_result_id"] = saved.get("result_id") if isinstance(saved, dict) else None
        if result.get("saved_result_id"):
            result["result_id"] = result["saved_result_id"]
        return result

    def run_event_replay(self, payload: Any) -> Dict[str, Any]:
        scheme = self.resolve_scheme(payload)
        request = self.strategy_payload(payload, scheme, replay=True)
        events, event_source, limit = self.resolve_replay_events(payload, scheme)
        request["events"] = events
        request["event_source"] = event_source
        request["limit"] = limit
        # A stale UI source="synthetic" must never override explicit real events.
        request["synthetic_if_empty"] = event_source == "synthetic"
        request["source"] = "synthetic" if event_source == "synthetic" else "events"
        run = self.strategy_backend("replay", "run_event_replay")
        result = self._execute_backend(
            run,
            (self._controller.backtest_engine, scheme, events, request),
            validation_code=StrategyErrorCode.REPLAY_INVALID,
            failure_code=StrategyErrorCode.REPLAY_FAILED,
            failure_message="事件回放执行失败，请查看运行日志",
            log_message="事件回放执行异常",
            log_data={"scheme_id": scheme.get("id")},
            failure_status=502,
        )
        try:
            result = self.result_or_error(result, default_code=StrategyErrorCode.REPLAY_INVALID)
        except LiveError as exc:
            if event_source in ("live", "auto", "live_orderbook", "provided") and exc.code in (
                StrategyErrorCode.EVENTS_INSUFFICIENT, StrategyErrorCode.REPLAY_INSUFFICIENT_REAL_EVENTS,
            ):
                raise LiveError(
                    "真实回放事件不足，禁止静默合成；请显式使用 event_source=synthetic",
                    StrategyErrorCode.REPLAY_INSUFFICIENT_REAL_EVENTS,
                    409,
                    exc.details,
                ) from exc
            raise
        result = dict(result)
        result.setdefault("event_source", event_source)
        result.setdefault("event_count", len(events))
        return self._save_replay_result(payload, scheme, result)

    def ai_auto_optimize_strategy(self, payload: Any) -> Dict[str, Any]:
        from .strategy_ai import auto_optimize_scheme

        return auto_optimize_scheme(self._controller, payload)


__all__ = ["StrategyService", "backtest_live_error"]
