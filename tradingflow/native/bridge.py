"""原生 UI ↔ AppController 的同进程桥接与后台任务工具。

设计要点
========
* 原生 Qt 界面不经过 HTTP、不依赖浏览器/静态网页；直接调用 AppController 的公开方法。
* 阻塞操作（回测、K 线/盘口/逐笔请求、方案读写）通过 ``run_async`` 放到 QThreadPool，
  回调在 Qt 主线程执行，保证界面不卡顿；轮询用 QTimer + in-flight 标记。
* 所有异常统一由 ``error_text`` 转成可读中文；错误回调收到 ``(message, info)``。
"""
from __future__ import annotations

import sys
import traceback
import weakref
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from ..live.errors import LiveError


def error_text(exc: BaseException) -> Tuple[str, Dict[str, Any]]:
    """将业务/未知异常转为 (中文可读消息, 结构化信息)。"""
    info: Dict[str, Any] = {"error_type": type(exc).__name__}
    try:
        if isinstance(exc, LiveError):
            info.update({"code": exc.code, "status": exc.status, "details": exc.details})
            return str(exc.message or exc), info
        msg = getattr(exc, "message", None)
        code = getattr(exc, "code", None)
        if code:
            info["code"] = code
        details = getattr(exc, "details", None)
        if details is not None:
            info["details"] = details
        if msg:
            return str(msg), info
        return str(exc) or type(exc).__name__, info
    except Exception:
        return type(exc).__name__, info


class _TaskSignals(QObject):
    ok = Signal(object)
    err = Signal(object)
    done = Signal()


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any], signals: _TaskSignals, state: Dict[str, Any]) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._fn = fn
        self._signals = signals
        self._state = state

    @Slot()
    def run(self) -> None:  # noqa: D401
        try:
            if self._state["cancelled"]:
                return
            result = self._fn()
        except BaseException as exc:  # noqa: BLE001 - 所有异常交回主线程处理
            msg, info = error_text(exc)
            info["traceback"] = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-1500:]
            try:
                self._signals.err.emit((msg, info))
            except Exception:
                pass
        else:
            try:
                self._signals.ok.emit(result)
            except Exception:
                pass
        finally:
            try:
                self._signals.done.emit()
            except Exception:
                pass


_PENDING: set = set()
_TASKS: Dict[_TaskSignals, Dict[str, Any]] = {}


def _cancel_owner_tasks(owner_ref: Any) -> None:
    """owner 已销毁：立即摘除 pending，并抑制仍在运行任务的 UI 回调。"""
    for signals, state in list(_TASKS.items()):
        if state.get("owner_ref") is owner_ref:
            state["cancelled"] = True
            _PENDING.discard(signals)


def pending_async_count() -> int:
    """尚未完成、仍可能向 UI 回调的任务数（owner 销毁/shutdown 后立即归零）。"""
    return len(_PENDING)


def shutdown_async(*, timeout_ms: int = 0) -> None:
    """取消所有排队/运行任务的 UI 回调并清空 ``_PENDING``。

    Qt 线程池不能安全强杀正在执行的 Python I/O；``cancelled`` 同时阻止任务开始和结果回调。
    ``timeout_ms > 0`` 时可有限等待当前任务退出，主窗口关闭使用短上限避免卡住 UI。
    """
    for signals, state in list(_TASKS.items()):
        state["cancelled"] = True
    _PENDING.clear()
    try:
        timeout_ms = max(0, int(timeout_ms))
    except (TypeError, ValueError):
        timeout_ms = 0
    if timeout_ms > 0:
        QThreadPool.globalInstance().waitForDone(timeout_ms)


def run_async(
    fn: Callable[[], Any],
    on_ok: Optional[Callable[[Any], None]] = None,
    on_error: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    on_done: Optional[Callable[[], None]] = None,
    *,
    owner: Optional[QObject] = None,
) -> _TaskSignals:
    """在 QThreadPool 执行 ``fn``；结果/错误回调在 Qt 主线程被调用。

    ``on_error(message: str, info: dict)``；signals 不绑定 owner（避免 owner 销毁时 C++ 对象失效），
    由模块级注册表持有引用。owner 销毁会立即取消回调并清理 pending，无需手动持有 signals。
    """
    signals = _TaskSignals()
    state: Dict[str, Any] = {"cancelled": False, "owner_ref": None}
    if owner is not None:
        owner_ref = weakref.ref(owner)
        state["owner_ref"] = owner_ref

        def _owner_destroyed(_obj: Any = None, ref: Any = owner_ref) -> None:
            _cancel_owner_tasks(ref)

        try:
            owner.destroyed.connect(_owner_destroyed)
        except Exception:
            state["owner_ref"] = None
    _TASKS[signals] = state
    _PENDING.add(signals)

    def _ok(result: Any) -> None:
        if state["cancelled"]:
            return
        try:
            if on_ok is not None:
                on_ok(result)
        except Exception:
            pass

    def _err(payload: Any) -> None:
        if state["cancelled"]:
            return
        try:
            msg, info = payload if isinstance(payload, tuple) else (str(payload), {})
            if on_error is not None:
                on_error(msg, info)
        except Exception:
            pass

    def _done() -> None:
        _PENDING.discard(signals)
        _TASKS.pop(signals, None)
        try:
            signals.disconnect()  # 断开 Python 闭包环，及时释放 owner/业务回调引用
        except Exception:
            pass
        if state["cancelled"]:
            return
        try:
            if on_done is not None:
                on_done()
        except Exception:
            pass

    signals.ok.connect(_ok)
    signals.err.connect(_err)
    signals.done.connect(_done)
    try:
        QThreadPool.globalInstance().start(_Task(fn, signals, state))
    except Exception:
        _PENDING.discard(signals)
        _TASKS.pop(signals, None)
        raise
    return signals


def _pick(d: Any, *keys: str, default: Any = None) -> Any:
    if not isinstance(d, dict):
        return default
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


class NativeBridge:
    """原生 UI 使用的控制器门面（同步方法；请用 ``run_async(b.xxx, ...)`` 调耗时方法）。"""

    def __init__(self, controller: Any) -> None:
        self.controller = controller
        self.paths = getattr(controller, "paths", None)
        self.config = getattr(controller, "config", None)

    # ---------------------------------------------------------- 基础快照
    def bootstrap(self) -> Dict[str, Any]:
        return self.controller.bootstrap()

    def snapshot(self) -> Dict[str, Any]:
        # HTTP 层返回 {"mode","snapshot"} 包装；原生 UI 直接用裸快照（与 bootstrap["snapshot"] 同形）。
        raw = self.controller.get_snapshot()
        if isinstance(raw, dict) and isinstance(raw.get("snapshot"), dict):
            return raw["snapshot"]
        return raw if isinstance(raw, dict) else {}

    def get_ui(self) -> Dict[str, Any]:
        return self.controller.get_ui().get("ui") or {}

    def update_ui(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.update_ui(patch).get("ui") or {}

    # ---------------------------------------------------------- 全量标的目录（OKX：现货/永续/交割）
    def catalog(self) -> List[Dict[str, Any]]:
        """返回随包/最新 OKX 全量产品目录（约 2,135 行：SPOT/SWAP/FUTURES）。"""
        raw = self.controller.list_instruments()
        if isinstance(raw, dict):
            return list(raw.get("instruments") or [])
        return list(raw or [])

    def catalog_summary(self) -> Dict[str, Any]:
        raw = self.controller.list_instruments()
        if not isinstance(raw, dict):
            return {"total": 0, "counts": {}, "tradable": 0}
        out = dict(raw)
        out.pop("instruments", None)
        return out

    def activate_symbol(self, symbol: str) -> Dict[str, Any]:
        """按目录元数据激活一个标的（Paper 合成 / OKX 真实行情/盘口/K线）。"""
        return self.controller.activate_symbol(symbol)

    # ---------------------------------------------------------- 交易所 API 设置
    def exchange_settings(self) -> Dict[str, Any]:
        return self.controller.get_exchange_settings()

    def save_exchange_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.save_exchange_settings(payload or {})

    def test_exchange_connection(self, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.controller.test_exchange_connection(payload or {})

    # ---------------------------------------------------------- 智能体 API（回测分析）
    def ai_settings(self) -> Dict[str, Any]:
        return self.controller.get_ai_settings()

    def save_ai_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.save_ai_settings(payload or {})

    def test_ai_connection(self, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.controller.test_ai_connection(payload or {})

    def analyze_backtest(self, result: Optional[Dict[str, Any]] = None, scheme_id: Optional[str] = None) -> Dict[str, Any]:
        """调用已配置的智能体 API 生成回测报表分析（Markdown）；失败抛 LiveError。"""
        payload: Dict[str, Any] = {}
        if isinstance(result, dict):
            payload["result"] = result
        if scheme_id:
            payload["scheme_id"] = scheme_id
        return self.controller.analyze_backtest(payload)

    def ai_generate_indicator(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """AI 自定义指标：自然语言描述 → 校验后的指标 spec（不自动加入图表；由 UI 持久化）。"""
        return self.controller.generate_custom_indicator(payload or {})

    def ai_optimize_scheme(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """AI 因子优化：当前方案草稿 → 拟议方案（不自动保存/应用）。"""
        return self.controller.optimize_scheme(payload or {})

    def ai_generate_factor(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """AI 生成自定义因子（formula DSL）：描述 → 因子对象（不自动加入方案）。"""
        return self.controller.generate_custom_factor(payload or {})

    # ---------------------------------------------------------- 本地因子库（v4.2）
    def list_factor_library(self) -> Dict[str, Any]:
        return self.controller.list_factor_library()

    def save_factor_library(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.save_factor_library(payload or {})

    def delete_factor_library(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.delete_factor_library(payload or {})

    # ---------------------------------------------------------- v5.0 社区指标 / 自定义指标 / 因子公式库
    def community_indicators(self, include_code: bool = False) -> Dict[str, Any]:
        raw = self.controller.list_community_indicators(include_code=include_code)
        return raw if isinstance(raw, dict) else {"ok": True, "indicators": list(raw or []), "count": len(raw or [])}

    def community_indicator(self, indicator_id: str, include_code: bool = True) -> Dict[str, Any]:
        return self.controller.get_community_indicator(indicator_id, include_code=include_code)

    def validate_custom_indicator(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.validate_custom_indicator(payload or {})

    def list_factor_formulas(self) -> Dict[str, Any]:
        return self.controller.list_factor_formulas()

    def save_factor_formula(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.save_factor_formula(payload or {})

    def delete_factor_formula(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.delete_factor_formula(payload or {})

    def validate_factor_formula(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.validate_factor_formula(payload or {})

    def preview_factor_formula(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.preview_factor_formula(payload or {})

    # ---------------------------------------------------------- v5.0 回测本地数据 / 时间区间
    def prepare_backtest_data(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """先把回测所需 K 线下到本地 cache（按时间戳只补缺失）；不执行回测。"""
        fn = getattr(self.controller, "prepare_backtest_data", None)
        if fn is None:
            return {"ok": False, "ready": False, "errors": ["后端尚未提供本地数据准备接口"]}
        return fn(payload or {})

    def set_symbol_leverage(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """设置当前标的杠杆（OKX 账户级；只读 Key 会返回权限错误）。"""
        return self.controller.set_symbol_leverage(payload or {})

    # ---------------------------------------------------------- 行情 / 深度 / 逐笔
    def klines(self, symbol: str, timeframe: str, limit: int = 420) -> Dict[str, Any]:
        """返回 ``{"klines": [...], "symbol","timeframe","source","simulated",...}``。"""
        raw = self.controller.get_klines(symbol, timeframe, limit, None)
        if isinstance(raw, dict) and "klines" not in raw:
            raw = dict(raw)
            raw["klines"] = raw.get("data") or []
        return raw

    # ---------------------------------------------------------- 回测数据源（v4.3）
    def get_backtest_source(self) -> Dict[str, Any]:
        """回测/回测图表当前使用的数据源（OKX 实盘自动同步 / 合成回退）。"""
        return self.controller.get_backtest_source()

    def set_backtest_source(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        """设置回测数据源；空/auto 恢复自动（OKX 实盘时自动 okx）。"""
        return self.controller.set_backtest_source(payload or {})

    def orderbook(self, symbol: str, depth: Optional[int] = None) -> Dict[str, Any]:
        """实时盘口（OKX live 为真实 OKX 盘口；Paper 为模拟所盘口；回测为合成盘口）。"""
        # depth=None 时由 controller 读取 ui.depth.orderbook_depth 默认（16）；
        # 主图深度图会显式传 50 档。
        return self.controller.get_orderbook(symbol, depth)

    def trades(self, symbol: str, limit: int = 30) -> List[Dict[str, Any]]:
        raw = self.controller.get_trades(symbol, limit)
        return list((raw or {}).get("trades") or []) if isinstance(raw, dict) else []

    def sparklines(self) -> Dict[str, Any]:
        """返回 {symbol: {"closes": [...], "last": ..., "change_pct": ...}}。"""
        raw = self.controller.get_sparklines()
        if isinstance(raw, dict) and isinstance(raw.get("sparklines"), dict):
            return raw["sparklines"]
        return raw if isinstance(raw, dict) else {}

    # ---------------------------------------------------------- 日志 / 收藏 / 账户
    def logs(self, category: Optional[str] = None, limit: int = 150) -> Dict[str, Any]:
        raw = self.controller.get_logs(category, limit, None)
        return raw if isinstance(raw, dict) else {"logs": [], "categories": []}

    def favorites(self) -> Dict[str, Any]:
        raw = self.controller.get_favorites()
        return raw.get("favorites", raw) if isinstance(raw, dict) else {"groups": [], "items": {}}

    def update_favorites(self, favorites: Dict[str, Any]) -> Dict[str, Any]:
        raw = self.controller.update_favorites(favorites)
        return raw.get("favorites", raw) if isinstance(raw, dict) else favorites

    # ---------------------------------------------------------- 方案 / 指标
    def schemes(self) -> List[Dict[str, Any]]:
        raw = self.controller.list_schemes()
        return list((raw or {}).get("schemes") or [])

    def scheme(self, scheme_id: str) -> Dict[str, Any]:
        raw = self.controller.get_scheme(scheme_id)
        return raw.get("scheme", raw) if isinstance(raw, dict) else {}

    def indicators(self) -> List[Dict[str, Any]]:
        raw = self.controller.list_indicators()
        return list((raw or {}).get("indicators") or [])

    def validate_scheme(self, scheme: Dict[str, Any]) -> Dict[str, Any]:
        try:
            raw = self.controller.validate_scheme({"scheme": scheme})
            if isinstance(raw, dict):
                out = dict(raw)
                # controller 返回 {"valid": bool, "errors": [...], "warnings": [...]}；统一为 ok/errors。
                out["ok"] = bool(raw.get("valid", raw.get("ok", not raw.get("errors"))))
                out["errors"] = list(raw.get("errors") or [])
                return out
            return {"ok": True, "errors": []}
        except Exception as exc:
            msg, info = error_text(exc)
            return {"ok": False, "errors": [msg], "details": info}

    def save_scheme(self, scheme: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.save_scheme(scheme)

    def delete_scheme(self, scheme_id: str) -> Dict[str, Any]:
        return self.controller.delete_scheme(scheme_id)

    def import_scheme(self, payload: Any, overwrite: bool = False) -> Dict[str, Any]:
        return self.controller.import_scheme({"payload": payload, "overwrite": bool(overwrite)})

    def export_scheme(self, scheme_id: str) -> Dict[str, Any]:
        return self.controller.export_scheme(scheme_id)

    # ---------------------------------------------------------- 回测 / 策略切换
    def run_backtest(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """返回完整回测结果（controller.run_backtest 直接返回 result）。"""
        return self.controller.run_backtest(payload)

    # ---------------------------------------------------------- 策略工坊：寻优 / 前向验证 / 组合 / 回放 / AI 自动对照
    def optimize_strategy(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """本地参数寻优（save_result=true 时保存 best.result）。"""
        return self.controller.optimize_strategy(payload or {})

    def forward_validate_strategy(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """本地寻优 + 前向验证。"""
        return self.controller.forward_validate_strategy(payload or {})

    def run_portfolio_backtest(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """多方案独立资金分配组合回测。"""
        return self.controller.run_portfolio_backtest(payload or {})

    def run_event_replay(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """逐笔/订单流事件回放（显式事件或实时引擎数据）。"""
        return self.controller.run_event_replay(payload or {})

    def ai_auto_optimize_strategy(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """本地寻优与 AI 提案自动对照；绝不自动保存或下单。"""
        return self.controller.ai_auto_optimize_strategy(payload or {})

    def latest_result(self, scheme_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        raw = self.controller.latest_result(scheme_id)
        return raw.get("result") if isinstance(raw, dict) else None

    def select_scheme(self, scheme_id: str) -> Dict[str, Any]:
        return self.controller.select_strategy({"scheme_id": scheme_id})

    # ---------------------------------------------------------- 运行模式 / 交易 / 风控
    def set_mode(self, mode: str) -> Dict[str, Any]:
        return self.controller.set_mode(mode)

    def manual_order(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.manual_order(payload)

    def cancel_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        body: Dict[str, Any] = {"order_id": order_id}
        if symbol:
            body["symbol"] = symbol
        return self.controller.cancel_order(body)

    def live_master(self, enabled: bool, confirmation: Optional[str] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"enabled": bool(enabled)}
        if enabled and confirmation is not None:
            payload["confirmation"] = confirmation
        return self.controller.live_master(payload)

    def live_auto(self, enabled: bool) -> Dict[str, Any]:
        return self.controller.live_auto({"enabled": bool(enabled)})

    def reset_risk(self) -> Dict[str, Any]:
        return self.controller.reset_risk({"confirm": True})

    # ---------------------------------------------------------- v5.2 风控设置 / 锁定
    def get_risk_settings(self) -> Dict[str, Any]:
        return self.controller.get_risk_settings()

    def update_risk_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.controller.update_risk_settings(payload)

    def set_risk_lock(self, payload: Any) -> Dict[str, Any]:
        body = {"locked": bool(payload)} if isinstance(payload, bool) else payload
        return self.controller.set_risk_lock(body)

    # ---------------------------------------------------------- 生命周期
    def shutdown(self) -> None:
        try:
            self.controller.shutdown()
        except Exception:
            pass

    def data_dir(self) -> str:
        return str(getattr(self.paths, "data_dir", ""))

    def paths_public(self) -> Dict[str, Any]:
        try:
            return self.paths.to_public_dict()
        except Exception:
            return {}


__all__ = ["NativeBridge", "run_async", "shutdown_async", "pending_async_count", "error_text", "LiveError"]
