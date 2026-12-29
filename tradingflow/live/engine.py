"""实盘 / Paper 运行时引擎。

职责
====
* 通过 ``ExchangeAdapter``（Paper / OKX / 插件）读取行情、账户、持仓与订单，并把结果缓存到内存；
  HTTP API 只读缓存，不在请求线程里慢等交易所（手动下单 / 撤单除外，它们本身必须调适配器）。
* 三个后台 daemon 线程：
    - ``market``     刷新 tickers / account / positions / open orders / recent orders（限频）；
    - ``strategy``   每 ``live.strategy.poll_interval_ms`` 用 active scheme 的最新**已收盘** bar 评估；
    - ``protective`` 用最新标记价检查止损 / 止盈并发出 reduce-only 市价平仓单。
* **安全闸门**：``armed``（实盘总开关）与 ``auto_trading``（自动交易）启动恒为 False。
  - 开仓（策略自动 / 手动）必须 ``armed``；``auto_trading`` 只在 ``armed`` 时才能开启；
  - 平仓 / 止损止盈 / 撤单 未 armed 时也允许（降低风险）；
  - 开启 / 关闭 master 都会强制 ``auto_trading=False``；
  - 策略启动后**第一次评估只记录信号/日志、不下单**，之后只在新收盘 bar 才考虑执行；
  - 策略单仅在 ``armed && auto_trading`` 时发送；所有订单（含 reduce_only）先过 ``RiskManager.check_order``。
* 止损 / 止盈：读 risk 配置，命中后发 reduce-only 市价单，source 为 ``risk_stop`` / ``risk_take_profit``；
  失败按 2s 退避重试；成功按平仓前 entry、成交均价、qty、fee 计算已实现盈亏并 ``on_trade_closed``。
* 所有适配器异常被捕获、记录到 ``errors`` 日志，缓存保留上次成功值；绝不向前端泄漏堆栈或密钥。
"""

from __future__ import annotations

import copy
import json
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional

from ..timeframes import TF_MS, is_valid_timeframe
from ..utils import new_id, now_ms, round_to_step, safe_float
from ..adapters.base import ExchangeAuthError  # noqa: F401  (保留旧导入路径；杠杆 mixin 亦使用)
from .engine_helpers import (
    _LEVERAGE_TTL_SEC,
    _client_order_id,
    _num,
    _to_float,
    map_error_status,
)
from .engine_orders import LiveEngineLeverageMixin
from .errors import LiveError
from ..risk.schema import compute_auto_order_lots

OPEN_ACTIONS = ("open_long", "open_short")
CLOSE_ACTIONS = ("close_long", "close_short")
ALL_ACTIONS = OPEN_ACTIONS + CLOSE_ACTIONS
MAX_RECENT_ORDERS = 50
PROTECTIVE_BACKOFF_SEC = 2.0


class LiveEngine(LiveEngineLeverageMixin):
    def __init__(
        self,
        adapter: Any,
        symbols: List[Dict[str, Any]],
        live_config: Optional[Dict[str, Any]] = None,
        risk_config: Optional[Dict[str, Any]] = None,
        factor_engine: Any = None,
        repository: Any = None,
        logger: Any = None,
        scheme_id: Optional[str] = None,
        scheme: Optional[Dict[str, Any]] = None,
        scheme_provider: Optional[Callable[[], Optional[Dict[str, Any]]]] = None,
        risk_manager: Any = None,
    ) -> None:
        self.adapter = adapter
        self.symbols: List[Dict[str, Any]] = [dict(row) for row in (symbols or []) if isinstance(row, dict)]
        self.symbol_map: Dict[str, Dict[str, Any]] = {row["symbol"]: row for row in self.symbols if row.get("symbol")}
        self.symbol_list: List[str] = [row["symbol"] for row in self.symbols if row.get("symbol")]
        self.live_config: Dict[str, Any] = dict(live_config or {})
        self.risk_config: Dict[str, Any] = dict(risk_config or {})
        self.factor_engine = factor_engine
        self.repository = repository
        self.logger = logger
        self.scheme_id = scheme_id
        self.scheme: Optional[Dict[str, Any]] = dict(scheme) if isinstance(scheme, dict) else None
        self.scheme_provider = scheme_provider

        # ---- 状态
        self._state_lock = threading.RLock()
        self._exec_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._started = False
        self.armed = False
        self.auto_trading = False
        self.tickers: Dict[str, Dict[str, Any]] = {}
        self.account: Optional[Dict[str, Any]] = None
        self.positions: List[Dict[str, Any]] = []
        self.open_orders: List[Dict[str, Any]] = []
        self.recent_orders: List[Dict[str, Any]] = []
        self.signals: Dict[str, Dict[str, Any]] = {}
        self.last_signal: Optional[Dict[str, Any]] = None
        self.updated_at_ms: int = 0
        self.last_error: Optional[str] = None
        self.clock_time_ms: int = 0

        # 主题缓存
        self._threads: List[threading.Thread] = []
        self._kline_cache: Dict[str, Any] = {}
        self._last_bar_time: Dict[str, int] = {}
        self._signal_scheme_id: Optional[str] = None
        self._last_ticker_at = 0.0
        self._last_account_at = 0.0
        self._last_market_log_at = 0.0
        self._stop_backoff: Dict[str, float] = {}
        self._realized_order_ids: "OrderedDict[str, None]" = OrderedDict()
        # reduce-only 订单可能先回执 open/submitted，成交由后续轮询补齐。
        # key=order id；value 保存平仓前持仓、fallback 价格与已结算累计数量/盈亏。
        self._pending_close_contexts: Dict[str, Dict[str, Any]] = {}
        self._error_throttle: Dict[str, float] = {}
        self._halt_logged = False
        self._last_strategy_eval_ms = 0
        self._fallback_equity = self._fallback_equity_value()

        # ---- 风控
        paper_cfg = self.live_config.get("paper") or {}
        self._risk_leverage = _num(paper_cfg.get("leverage"), 0.0) or 5.0
        if risk_manager is not None:
            self.risk = risk_manager
        else:
            from ..risk import RiskManager

            risk_cfg = dict(self.risk_config or {})
            risk_cfg.setdefault("leverage", self._risk_leverage)
            self.risk = RiskManager(risk_cfg, logger=self.logger)

        # ---- 账户实际杠杆（OKX：按标的、按多/空方向；Paper/无 get_leverages 的适配器保持旧行为）
        # leverage_map: symbol → {symbol,long,short,net,leverage,max_leverage,mgn_mode,source,updated_at_ms}
        # 无 map/未知标的 → 回退 _risk_leverage（Paper=paper leverage；旧行为不变）。
        self.leverage_map: Dict[str, Dict[str, Any]] = {}
        self.leverage_updated_at_ms: int = 0
        self._leverage_loaded_at: float = 0.0

    # ------------------------------------------------------------------ 基础
    def _fallback_equity_value(self) -> float:
        paper = self.live_config.get("paper") or {}
        val = _to_float(paper.get("initial_balance"), None)
        if val is not None and val > 0:
            return val
        return 0.0

    def _log(self, category: str, message: str, data: Optional[Dict[str, Any]] = None, level: str = "INFO") -> None:
        if self.logger is None:
            return
        try:
            self.logger.log(category, message, data, level)
        except Exception:
            pass

    def _throttled(self, key: str, message: str, data: Optional[Dict[str, Any]] = None, category: str = "errors", level: str = "WARNING", interval: float = 20.0) -> None:
        now = time.time()
        last = self._error_throttle.get(key, 0.0)
        if now - last < interval:
            return
        self._error_throttle[key] = now
        self._log(category, message, data, level)
        try:
            with self._state_lock:
                self.last_error = str(message)
        except Exception:
            pass

    def _ticker_interval(self) -> float:
        if str(getattr(self.adapter, "adapter_id", "")) == "okx":
            return 1.0
        paper = self.live_config.get("paper") or {}
        raw = _to_float(paper.get("tick_interval_ms"), 250.0) or 250.0
        return max(0.35, min(0.5, raw / 1000.0))

    def _account_interval(self) -> float:
        if str(getattr(self.adapter, "adapter_id", "")) == "okx":
            return 1.5
        return self._ticker_interval()

    def _poll_interval(self) -> float:
        strategy = self.live_config.get("strategy") or {}
        raw = _to_float(strategy.get("poll_interval_ms"), 500.0) or 500.0
        return max(0.05, min(5.0, raw / 1000.0))

    def _strategy_config(self) -> Dict[str, Any]:
        return self.live_config.get("strategy") or {}

    def _is_running(self) -> bool:
        with self._state_lock:
            return bool(self._started)

    # ------------------------------------------------------------------ 持仓模式（net / hedge）
    def _is_hedge_mode(self) -> bool:
        """OKX 双向持仓（long_short_mode）判定；net / Paper 等一律 False（保持旧行为）。

        lead 的 OKX 适配器在 connect 后把 ``pos_mode`` 设为 ``"long_short"`` 或 ``"net"``
        （原始值见 ``account_pos_mode``）；这里兼容 ``long_short_mode`` / ``hedge`` 别名。
        """
        raw = str(getattr(self.adapter, "pos_mode", "net") or "net").strip().lower()
        return raw in ("long_short", "long_short_mode", "hedge", "longshort")

    def _protective_key(self, sym: str, side: Any = "") -> str:
        """止损/止盈退避 key：net 模式沿用 symbol；hedge 模式按 (symbol, side) 独立退避。"""
        if self._is_hedge_mode():
            return "%s:%s" % (sym, str(side or ""))
        return sym

    def is_connected(self) -> bool:
        try:
            return bool(self.adapter.is_connected())
        except Exception:
            return False

    # ------------------------------------------------------------------ 动态激活标的
    def register_symbols(self, rows: Any) -> Dict[str, Any]:
        """按需把新激活标的加入引擎（线程安全）；同步适配器并尽快刷新 ticker。

        不重置账户/持仓/已有行情；新标的的 ticker 由 ``_refresh_tickers(force=True)`` 立即尝试获取。
        """
        if isinstance(rows, dict):
            rows = [rows]
        added: List[str] = []
        incoming: List[Dict[str, Any]] = []
        with self._state_lock:
            for row in rows or []:
                if not isinstance(row, dict) or not row.get("symbol"):
                    continue
                sym = str(row["symbol"])
                meta = dict(row)
                incoming.append(meta)
                if sym in self.symbol_map:
                    merged = dict(self.symbol_map.get(sym) or {})
                    merged.update(meta)
                    self.symbol_map[sym] = merged
                    for idx, old in enumerate(self.symbols):
                        if isinstance(old, dict) and old.get("symbol") == sym:
                            self.symbols[idx] = merged
                            break
                    continue
                self.symbol_map[sym] = meta
                self.symbols.append(meta)
                self.symbol_list.append(sym)
                added.append(sym)
        if not incoming:
            return {"added": [], "count": len(self.symbol_list)}
        try:
            reg = getattr(self.adapter, "register_symbols", None)
            if callable(reg):
                reg(incoming)
        except Exception as exc:
            self._log("errors", "适配器注册新标的失败（不影响已有标的）", {"symbols": [r.get("symbol") for r in incoming], "error": str(getattr(exc, "message", exc))}, "WARNING")
        if added:
            self._log("system", "实盘引擎已激活新标的：%s" % "、".join(added), {"added": added, "active_count": len(self.symbol_list), "adapter": getattr(self.adapter, "adapter_id", None)})
            # 尽快刷新 ticker（下一次轮询也会刷新；失败保留缓存/等待下一轮）
            try:
                self._refresh_tickers(force=True)
            except Exception as exc:
                self._throttled("reg_ticker", "激活新标的后刷新 ticker 失败，将由轮询重试", {"error": str(exc)})
            # 新激活标的立即补拉账户杠杆（失败不影响激活；下一轮 TTL 再试）
            try:
                self._refresh_leverages(force=True)
            except Exception as exc:
                self._throttled("reg_leverages", "激活新标的后刷新账户杠杆失败，将由轮询重试", {"error": str(exc)})
        return {"added": added, "count": len(self.symbol_list)}

    # ------------------------------------------------------------------ 生命周期
    def start(self) -> None:
        with self._state_lock:
            if self._started:
                return
            self._stop_event.clear()
            self.armed = False
            self.auto_trading = False
            self._halt_logged = False
            self._last_bar_time = {}
            self.signals = {}
            self.last_signal = None
            self._kline_cache = {}
            self._error_throttle = {}
            self._stop_backoff = {}
            self._signal_scheme_id = None
        self._log("system", "实盘引擎启动中（%s / %s）" % (getattr(self.adapter, "adapter_id", "?"), getattr(self.adapter, "environment", "?")), {"adapter": getattr(self.adapter, "adapter_id", None), "environment": getattr(self.adapter, "environment", None), "mode": "live"})
        try:
            self.adapter.connect()
        except Exception as exc:
            self._log("errors", "交易适配器连接失败", {"error": str(getattr(exc, "message", exc))}, "ERROR")
            raise
        # 初始权益：先用适配器余额，失败再用回退值
        initial_equity = self._fallback_equity
        try:
            bal = self.adapter.get_balance()
            if isinstance(bal, dict):
                eq = _to_float(bal.get("equity"), None)
                if eq is None:
                    eq = _to_float(bal.get("balance"), None)
                if eq is not None:
                    initial_equity = eq
                with self._state_lock:
                    self.account = dict(bal)
        except Exception as exc:
            self._throttled("balance_init", "启动时读取账户失败，使用配置初始权益", {"error": str(getattr(exc, "message", exc))})
        try:
            self.risk.start(initial_equity)
        except Exception as exc:
            self._log("risk", "风控会话初始化异常", {"error": str(exc)}, "ERROR")
        # 同步初始缓存（失败不阻塞启动，后台线程会重试）
        self._refresh_tickers(force=True)
        try:
            acct = self.adapter.get_balance()
            with self._state_lock:
                self.account = dict(acct)
            self._safe_risk_update(acct)
        except Exception as exc:
            self._throttled("balance_first", "首次读取账户失败", {"error": str(getattr(exc, "message", exc))})
        self._refresh_positions(force=True)
        self._refresh_orders(force=True)
        # 账户实际杠杆（OKX）：启动时同步一次；失败只记日志、保留旧值/回退，不阻塞启动。
        try:
            self._refresh_leverages(force=True)
        except Exception as exc:
            self._throttled("leverages_init", "启动时同步账户杠杆失败，稍后重试", {"error": str(getattr(exc, "message", exc))})
        with self._state_lock:
            self.updated_at_ms = now_ms()
            self._started = True
        self._threads = [
            threading.Thread(target=self._market_loop, name="tradingflow-market", daemon=True),
            threading.Thread(target=self._strategy_loop, name="tradingflow-strategy", daemon=True),
            threading.Thread(target=self._protective_loop, name="tradingflow-protective", daemon=True),
        ]
        for th in self._threads:
            th.start()
        self._log("system", "实盘引擎已启动（实盘总开关/自动交易恒为关闭）", {"adapter": getattr(self.adapter, "adapter_id", None), "armed": False, "auto_trading": False})

    def stop(self, *, disconnect_adapter: bool = True) -> None:
        was_started = False
        with self._state_lock:
            was_started = self._started
            self._started = False
            self.armed = False
            self.auto_trading = False
            self._stop_event.set()
            threads = list(self._threads)
            self._threads = []
        for th in threads:
            try:
                if th is not threading.current_thread() and th.is_alive():
                    th.join(timeout=2.5)
            except Exception:
                pass
        if disconnect_adapter:
            try:
                self.adapter.disconnect()
            except Exception as exc:
                self._log("errors", "断开交易适配器异常", {"error": str(getattr(exc, "message", exc))}, "WARNING")
        if was_started:
            self._log("system", "实盘引擎已停止（已解除武装并关闭自动交易）", {"adapter": getattr(self.adapter, "adapter_id", None), "mode": "live"})

    # ------------------------------------------------------------------ 闸门
    def live_state(self) -> Dict[str, bool]:
        with self._state_lock:
            return {"armed": bool(self.armed), "auto_trading": bool(self.auto_trading)}

    def set_armed(self, enabled: bool) -> Dict[str, bool]:
        enabled = bool(enabled)
        with self._state_lock:
            if enabled and not self._started:
                raise LiveError("实盘引擎未运行，无法开启实盘总开关", "LIVE_ENGINE_UNAVAILABLE", 503)
            self.armed = enabled
            self.auto_trading = False
            state = {"armed": bool(self.armed), "auto_trading": False}
        if enabled:
            self._log("system", "实盘总开关已开启（armed），自动交易保持关闭", {"armed": True, "auto_trading": False, "adapter": getattr(self.adapter, "adapter_id", None), "environment": getattr(self.adapter, "environment", None)}, "WARNING")
        else:
            self._log("system", "实盘总开关已关闭（disarmed），自动交易已关闭", {"armed": False, "auto_trading": False}, "WARNING")
        return state

    def set_auto(self, enabled: bool) -> Dict[str, bool]:
        enabled = bool(enabled)
        with self._state_lock:
            if enabled:
                if not self._started:
                    raise LiveError("实盘引擎未运行，无法开启自动交易", "LIVE_ENGINE_UNAVAILABLE", 503)
                if not self.armed:
                    raise LiveError("请先开启实盘总开关（armed），再开启自动交易", "LIVE_NOT_ARMED", 400)
                self.auto_trading = True
            else:
                self.auto_trading = False
            state = {"armed": bool(self.armed), "auto_trading": bool(self.auto_trading)}
        self._log("system", "自动交易已%s" % ("开启" if state["auto_trading"] else "关闭"), {"armed": state["armed"], "auto_trading": state["auto_trading"], "adapter": getattr(self.adapter, "adapter_id", None)})
        return state

    def reset_risk(self) -> Dict[str, Any]:
        equity: Optional[float] = None
        try:
            with self._state_lock:
                acct = dict(self.account) if self.account else None
            if acct is not None:
                equity = _to_float(acct.get("equity"), None)
        except Exception:
            equity = None
        try:
            if equity is None:
                self.risk.reset_halt()
            else:
                self.risk.reset_halt(equity)
        except Exception as exc:
            raise LiveError("重置风控状态失败：%s" % exc, "RISK_RESET_FAILED", 500) from exc
        self._halt_logged = False
        snap = self._risk_snapshot()
        self._log("risk", "风控熔断状态已手动重置", {"risk": {k: snap.get(k) for k in ("halted", "halt_code", "drawdown_pct", "consecutive_losses", "peak_equity", "current_equity")}})
        return snap

    def set_scheme(self, scheme_id: Optional[str], scheme: Optional[Dict[str, Any]] = None) -> None:
        with self._state_lock:
            self.scheme_id = scheme_id
            self.scheme = dict(scheme) if isinstance(scheme, dict) else None
            # 方案切换后重新观察：清空信号与已评估 bar，避免按旧方案信号立即下单
            self._last_bar_time = {}
            self.signals = {}
            self.last_signal = None
            self._kline_cache = {}
            self._signal_scheme_id = scheme_id

    # ------------------------------------------------------------------ 缓存刷新
    def _refresh_tickers(self, force: bool = False) -> bool:
        now = time.time()
        if not force and now - self._last_ticker_at < self._ticker_interval():
            return False
        self._last_ticker_at = now
        with self._state_lock:
            wanted = list(self.symbol_list)
        try:
            raw = self.adapter.get_tickers(wanted)
        except TypeError:
            try:
                raw = self.adapter.get_tickers()
            except Exception as exc:
                self._throttled("tickers", "刷新行情失败", {"error": str(getattr(exc, "message", exc))})
                return False
        except Exception as exc:
            self._throttled("tickers", "刷新行情失败", {"error": str(getattr(exc, "message", exc))})
            return False
        try:
            rows: Dict[str, Dict[str, Any]] = {}
            if isinstance(raw, dict):
                for sym, tk in raw.items():
                    if isinstance(tk, dict):
                        item = dict(tk)
                        item.setdefault("symbol", sym)
                        rows[str(item.get("symbol"))] = item
            elif isinstance(raw, list):
                for tk in raw:
                    if isinstance(tk, dict) and tk.get("symbol"):
                        rows[str(tk["symbol"])] = dict(tk)
            if rows:
                with self._state_lock:
                    merged = dict(self.tickers)
                    merged.update(rows)
                    self.tickers = merged
                    self.updated_at_ms = now_ms()
                return True
        except Exception as exc:
            self._throttled("tickers_parse", "行情数据解析失败", {"error": str(exc)})
        return False

    def _refresh_positions(self, force: bool = False) -> bool:
        try:
            rows = self.adapter.get_positions()
        except Exception as exc:
            self._throttled("positions", "刷新持仓失败", {"error": str(getattr(exc, "message", exc))})
            return False
        try:
            clean = [dict(p) for p in (rows or []) if isinstance(p, dict)]
            with self._state_lock:
                self.positions = clean
                self.updated_at_ms = now_ms()
            return True
        except Exception as exc:
            self._throttled("positions_parse", "持仓数据解析失败", {"error": str(exc)})
            return False

    def _refresh_orders(self, force: bool = False) -> bool:
        try:
            open_rows = self.adapter.get_open_orders()
        except Exception as exc:
            self._throttled("orders", "刷新委托失败", {"error": str(getattr(exc, "message", exc))})
            return False
        try:
            new_open = [dict(o) for o in (open_rows or []) if isinstance(o, dict)]
        except Exception:
            return False
        order_updates: Dict[str, Dict[str, Any]] = {}
        queried: set[str] = set()
        # Paper 等适配器提供最近订单（新→旧），用于 recent_orders 展示与撤单查找
        recent_getter = getattr(self.adapter, "get_recent_orders", None)
        if callable(recent_getter):
            try:
                recent_rows = recent_getter(limit=MAX_RECENT_ORDERS)
                for row in reversed(list(recent_rows or [])):
                    if isinstance(row, dict):
                        item = dict(row)
                        self._remember_order(item)
                        oid = str(item.get("id") or "")
                        if oid:
                            order_updates[oid] = item
            except Exception:
                pass
        with self._state_lock:
            prev = {str(o.get("id")): o for o in self.open_orders if o.get("id")}
        new_ids = {str(o.get("id")) for o in new_open if o.get("id")}
        for order in new_open:
            self._remember_order(order)
        # 之前挂单中消失的订单 → 查询最新状态（已成交/已撤销）
        for oid, old in prev.items():
            if oid in new_ids:
                continue
            latest: Optional[Dict[str, Any]] = None
            try:
                got = self.adapter.get_order(oid, old.get("symbol"))
                if isinstance(got, dict) and got:
                    latest = dict(got)
            except Exception:
                latest = None
            if latest is not None:
                latest.setdefault("symbol", old.get("symbol"))
                self._remember_order(latest)
                oid = str(latest.get("id") or oid)
                order_updates[oid] = latest
                queried.add(oid)
        # 已提交但尚未成交的平仓单必须主动按订单号查询；不能只依赖“挂单消失”事件。
        with self._state_lock:
            pending = dict(self._pending_close_contexts)
        for oid, ctx in pending.items():
            if oid in queried:
                continue
            try:
                got = self.adapter.get_order(oid, ctx.get("symbol"))
            except Exception:
                got = None
            if isinstance(got, dict) and got:
                latest = dict(got)
                latest.setdefault("id", oid)
                latest.setdefault("symbol", ctx.get("symbol"))
                self._remember_order(latest)
                order_updates[oid] = latest
        # 适配器没有 get_order 时，至少使用本轮 open/recent 快照中的累计成交回报。
        for order in new_open:
            oid = str(order.get("id") or "")
            if oid:
                order_updates.setdefault(oid, order)
        for oid, latest in order_updates.items():
            self._settle_close(oid, latest)
        with self._state_lock:
            self.open_orders = new_open
            self.updated_at_ms = now_ms()
        return True

    def refresh_accounts(self, force: bool = True) -> bool:
        """刷新账户/持仓/委托（行情由 market 线程刷新）。供测试与强制刷新使用。"""
        return self._refresh_accounts(force=force)

    def _refresh_accounts(self, force: bool = False) -> bool:
        now = time.time()
        if not force and now - self._last_account_at < self._account_interval():
            return False
        self._last_account_at = now
        ok_any = False
        try:
            bal = self.adapter.get_balance()
            if isinstance(bal, dict):
                with self._state_lock:
                    self.account = dict(bal)
                    self.updated_at_ms = now_ms()
                ok_any = True
                self._safe_risk_update(bal)
        except Exception as exc:
            self._throttled("balance", "刷新账户失败", {"error": str(getattr(exc, "message", exc))})
        if self._refresh_positions(force=True):
            ok_any = True
        if self._refresh_orders(force=True):
            ok_any = True
        # 账户杠杆（TTL 20s；无 get_leverages 的适配器为 no-op；失败保留旧值）
        try:
            self._refresh_leverages()
        except Exception:
            pass
        return ok_any

    def _safe_risk_update(self, account: Optional[Dict[str, Any]]) -> None:
        if not isinstance(account, dict):
            return
        equity = _to_float(account.get("equity"), None)
        if equity is None:
            equity = _to_float(account.get("balance"), None)
        if equity is None:
            return
        try:
            snap = self.risk.update_equity(equity) or {}
        except Exception as exc:
            self._log("risk", "更新权益时风控异常", {"error": str(exc)}, "ERROR")
            return
        try:
            snap = self.risk.snapshot() or snap
        except Exception:
            pass
        if snap.get("halted") and not self._halt_logged:
            self._halt_logged = True
            self._log(
                "risk",
                "风控熔断触发（%s）：%s" % (snap.get("halt_code") or "RISK_HALTED", snap.get("halt_reason") or "风控限制"),
                {"halted": True, "halt_code": snap.get("halt_code"), "halt_reason": snap.get("halt_reason"), "equity": equity, "drawdown_pct": snap.get("drawdown_pct"), "consecutive_losses": snap.get("consecutive_losses")},
                "WARNING",
            )
        elif not snap.get("halted") and self._halt_logged:
            self._halt_logged = False

    def _remember_order(self, order: Dict[str, Any]) -> None:
        if not isinstance(order, dict):
            return
        oid = str(order.get("id") or "")
        if not oid:
            return
        with self._state_lock:
            existing = None
            for row in self.recent_orders:
                if str(row.get("id")) == oid:
                    existing = row
                    break
            if existing is not None:
                self.recent_orders.remove(existing)
            item = dict(order)
            if existing is not None:
                merged = dict(existing)
                merged.update(item)
                item = merged
            self.recent_orders.insert(0, item)
            if len(self.recent_orders) > MAX_RECENT_ORDERS:
                del self.recent_orders[MAX_RECENT_ORDERS:]

    # ------------------------------------------------------------------ 异常转换
    def _adapt_exchange_error(self, exc: BaseException) -> LiveError:
        code = str(getattr(exc, "code", "") or "EXCHANGE_ERROR")
        message = str(getattr(exc, "message", "") or str(exc) or "交易所请求失败")
        details = getattr(exc, "details", None)
        status = map_error_status(code, default=400)
        name = type(exc).__name__
        if status == 400 and name in ("ExchangeConnectionError", "ExchangeAuthError"):
            status = 502
        elif name == "ExchangeRateLimitError":
            status = 429
        return LiveError(message, code=code, status=status, details=details)

    # ------------------------------------------------------------------ 订单公共层
    def _risk_inputs(self, mark_price: float, symbol: Optional[str] = None) -> Optional[Dict[str, float]]:
        with self._state_lock:
            acct = dict(self.account) if isinstance(self.account, dict) else None
        if acct is None or acct.get("equity") is None:
            # 尝试刷新一次；仍无则拒绝下单
            try:
                bal = self.adapter.get_balance()
                if isinstance(bal, dict):
                    with self._state_lock:
                        self.account = dict(bal)
                    acct = dict(bal)
            except Exception:
                acct = None
        if acct is None:
            return None
        equity = _to_float(acct.get("equity"), None)
        if equity is None:
            return None
        available = _to_float(acct.get("available"), None)
        if available is None:
            available = equity - _num(acct.get("margin_used"))
        return {"equity": equity, "available": available}

    def _submit(
        self,
        req: Dict[str, Any],
        *,
        equity: float,
        available: float,
        mark_price: float,
        position_qty: float,
        open_orders: Optional[List[Dict[str, Any]]] = None,
        pos_before: Optional[Dict[str, Any]] = None,
        fallback_price: Optional[float] = None,
    ) -> Dict[str, Any]:
        """校验风控 → 适配器下单 → 登记 → 记录 → 平仓盈亏 → 刷新缓存。调用方需持有 _exec_lock。"""
        reduce_only = bool(req.get("reduce_only"))
        symbol = str(req.get("symbol") or "")
        eff_leverage = _to_float(req.get("leverage"), None)
        if eff_leverage is None or eff_leverage <= 0:
            eff_leverage = self._leverage_for(symbol)
        try:
            self.risk.check_order(
                req,
                equity=float(equity),
                available=float(available),
                mark_price=float(mark_price or 0.0),
                position_qty=float(position_qty or 0.0),
                open_orders=list(open_orders or []),
                leverage=eff_leverage,
            )
        except Exception as exc:
            if hasattr(exc, "code") and str(getattr(exc, "code", "")).startswith("RISK_"):
                raise LiveError(str(getattr(exc, "message", "") or "风控拒绝订单"), code=str(getattr(exc, "code")), status=422, details=getattr(exc, "details", None)) from exc
            raise
        try:
            order = self.adapter.place_order(dict(req))
        except Exception as exc:
            err = self._adapt_exchange_error(exc)
            self._log("errors", "下单失败：%s %s（%s）" % (req.get("symbol"), req.get("side"), err.code), {"symbol": symbol, "side": req.get("side"), "reduce_only": reduce_only, "code": err.code, "message": err.message, "source": req.get("source")}, "ERROR")
            raise err from exc
        order = dict(order or {})
        order.setdefault("symbol", symbol)
        order.setdefault("side", req.get("side"))
        order.setdefault("order_type", req.get("order_type"))
        order.setdefault("reduce_only", reduce_only)
        order.setdefault("position_side", req.get("position_side"))
        order.setdefault("source", req.get("source") or "manual")
        order.setdefault("reason", req.get("reason") or "")
        if not reduce_only:
            try:
                self.risk.register_order(req)
            except Exception as exc:
                self._log("risk", "登记订单时风控异常", {"symbol": symbol, "error": str(exc)}, "WARNING")
        self._remember_order(order)
        is_close = reduce_only
        self._log(
            "orders",
            "%s %s %s %s @ %s（%s）" % (
                "平仓" if is_close else "开仓",
                symbol,
                req.get("side"),
                req.get("order_type"),
                ("%.6f" % float(order.get("avg_price") or order.get("price") or mark_price or 0.0)) if (order.get("avg_price") or order.get("price") or mark_price) else "市价",
                order.get("status") or "submitted",
            ),
            {
                "symbol": symbol,
                "side": req.get("side"),
                "order_type": req.get("order_type"),
                "qty": req.get("qty"),
                "lots": req.get("lots"),
                "price": req.get("price"),
                "reduce_only": reduce_only,
                "position_side": req.get("position_side"),
                "source": req.get("source"),
                "reason": req.get("reason"),
                "order_id": order.get("id"),
                "status": order.get("status"),
                "filled_qty": order.get("filled_qty"),
                "avg_price": order.get("avg_price"),
                "fee": order.get("fee"),
                "adapter": getattr(self.adapter, "adapter_id", None),
            },
        )
        if reduce_only and pos_before is not None:
            self._realize_close(pos_before, order, fallback_price if fallback_price is not None else mark_price, source=str(req.get("source") or "manual"))
        # 刷新缓存（失败保留旧值；Paper 立即生效）
        try:
            self._refresh_orders(force=True)
            self._refresh_positions(force=True)
            try:
                bal = self.adapter.get_balance()
                if isinstance(bal, dict):
                    with self._state_lock:
                        self.account = dict(bal)
                    self._safe_risk_update(bal)
            except Exception as exc:
                self._throttled("balance_after_order", "下单后刷新账户失败", {"error": str(getattr(exc, "message", exc))})
            if str(getattr(self.adapter, "adapter_id", "")) != "okx":
                self._refresh_tickers(force=True)
        except Exception as exc:
            self._log("errors", "下单后刷新缓存异常", {"error": str(exc)}, "WARNING")
        return order

    def _realize_close(self, pos_before: Dict[str, Any], order: Dict[str, Any], fallback_price: float, source: str) -> None:
        oid = str(order.get("id") or "")
        if not oid:
            return
        with self._state_lock:
            if oid in self._pending_close_contexts:
                ctx = self._pending_close_contexts[oid]
            elif oid in self._realized_order_ids:
                return
            else:
                pos_qty = _num(pos_before.get("qty"), 0.0)
                requested_qty = _num(order.get("qty"), 0.0) or pos_qty
                ctx = {
                    "pos_before": dict(pos_before),
                    "fallback_price": float(fallback_price or 0.0),
                    "source": source,
                    "symbol": pos_before.get("symbol") or order.get("symbol"),
                    "requested_qty": requested_qty,
                    "observed_qty": 0.0,
                    "observed_fee": 0.0,
                    "last_avg_price": None,
                }
                self._pending_close_contexts[oid] = ctx
        self._settle_close(oid, order)

    def _settle_close(self, oid: str, order: Dict[str, Any]) -> None:
        """reduce-only 终态按最终累计 filled_qty 结算一次；部分成交仅更新上下文。"""
        oid = str(oid or "")
        if not oid:
            return
        with self._state_lock:
            ctx = self._pending_close_contexts.get(oid)
            if ctx is None:
                return
            ctx = dict(ctx)
            pos_before = dict(ctx.get("pos_before") or {})
        status = str(order.get("status") or "").lower()
        terminal = status in ("filled", "canceled", "cancelled", "rejected", "mmp_canceled")
        filled = _num(order.get("filled_qty"), 0.0)
        pos_qty = _num(pos_before.get("qty"), 0.0)
        observed_qty = _num(ctx.get("observed_qty"), 0.0)
        filled = max(filled, observed_qty)
        if filled <= 0:
            if status == "filled":
                filled = _num(ctx.get("requested_qty"), 0.0) or pos_qty
        if not terminal:
            if filled > 0:
                with self._state_lock:
                    current = self._pending_close_contexts.get(oid)
                    if current is not None:
                        current["observed_qty"] = max(_num(current.get("observed_qty"), 0.0), filled)
                        if "fee" in order:
                            current["observed_fee"] = max(_num(current.get("observed_fee"), 0.0), _num(order.get("fee"), 0.0))
                        avg = _to_float(order.get("avg_price"), None)
                        if avg is not None and avg > 0:
                            current["last_avg_price"] = avg
            # open/submitted/partially_filled：只记录累计成交，终态前不得调用风控结算。
            return
        # 原子取出上下文：并发轮询即使同时看到终态，也只有一个线程会调用 on_trade_closed。
        with self._state_lock:
            ctx = self._pending_close_contexts.pop(oid, None)
            if ctx is None:
                return
            self._realized_order_ids[oid] = None
            while len(self._realized_order_ids) > 200:
                self._realized_order_ids.popitem(last=False)
        if filled <= 0:
            return
        pos_before = dict(ctx.get("pos_before") or {})
        entry = _num(pos_before.get("entry_price"), 0.0)
        avg = _to_float(order.get("avg_price"), None)
        if avg is None or avg <= 0:
            avg = _to_float(ctx.get("last_avg_price"), None)
        if avg is None or avg <= 0:
            avg = _to_float(order.get("price"), None)
        if avg is None or avg <= 0:
            avg = fallback_price
        if avg is None or avg <= 0:
            avg = entry
        is_long = str(pos_before.get("side")) == "long"
        gross = (avg - entry) * filled if is_long else (entry - avg) * filled
        previous_fee = _num(ctx.get("observed_fee"), 0.0)
        fee = max(previous_fee, _num(order.get("fee"), 0.0)) if "fee" in order else previous_fee
        pnl = gross - fee
        source = str(ctx.get("source") or source or "manual")
        try:
            self.risk.on_trade_closed(pnl)
        except Exception as exc:
            self._log("risk", "风控记录平仓盈亏异常", {"error": str(exc)}, "ERROR")
        self._log(
            "risk",
            "平仓已实现盈亏 %.4f（%s，%s）" % (pnl, source, "止损" if source == "risk_stop" else ("止盈" if source == "risk_take_profit" else "平仓")),
            {"symbol": pos_before.get("symbol"), "side": pos_before.get("side"), "entry_price": entry, "exit_price": avg, "qty": filled, "filled_qty_cumulative": filled, "fee": fee, "gross_pnl": round(gross, 8), "pnl": round(pnl, 8), "source": source, "order_id": oid or None},
        )
        try:
            snap = self.risk.snapshot() or {}
            if snap.get("halted") and not self._halt_logged:
                self._halt_logged = True
                self._log("risk", "风控熔断触发（%s）：%s" % (snap.get("halt_code") or "RISK_HALTED", snap.get("halt_reason") or "风控限制"), {"halted": True, "halt_code": snap.get("halt_code"), "halt_reason": snap.get("halt_reason"), "consecutive_losses": snap.get("consecutive_losses")}, "WARNING")
        except Exception:
            pass

    # ------------------------------------------------------------------ 手动下单 / 撤单
    def manual_order(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        if payload.get("confirm") is not True:
            raise LiveError("下单需要二次确认（confirm:true）", "CONFIRMATION_REQUIRED", 400)
        action = str(payload.get("action") or "").strip()
        if action not in ALL_ACTIONS:
            raise LiveError("不支持的下单动作：%s" % (action or "(空)"), "INVALID_ACTION", 400)
        symbol = str(payload.get("symbol") or "").strip()
        meta = self.symbol_map.get(symbol)
        if meta is None:
            raise LiveError("未知标的：%s" % (symbol or "(空)"), "INVALID_SYMBOL", 400)
        if meta.get("tradable", True) is False:
            raise LiveError("该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）", "INSTRUMENT_NOT_TRADABLE", 400, {"symbol": symbol, "inst_type": meta.get("inst_type")})
        order_type = str(payload.get("order_type") or "market").strip().lower()
        if order_type not in ("market", "limit"):
            raise LiveError("订单类型必须为 market 或 limit", "INVALID_ORDER_TYPE", 400)
        is_open = action in OPEN_ACTIONS
        is_long_action = action in ("open_long", "close_long")
        cs = _num(meta.get("contract_size"), 1.0) or 1.0
        lot_step = _num(meta.get("lot_step"), 0.01) or 0.01
        min_lots = _num(meta.get("min_lots"), lot_step) or lot_step
        max_lots = _num(meta.get("max_lots"), 1e9) or 1e9

        with self._exec_lock:
            if not self._is_running():
                raise LiveError("实盘引擎未运行（当前可能为回测模式）", "LIVE_ENGINE_UNAVAILABLE", 503)
            if is_open and not self.live_state()["armed"]:
                raise LiveError("实盘总开关未开启（未 armed），禁止开仓；请先开启实盘总开关", "LIVE_NOT_ARMED", 409)

            # 限价校验
            price: Optional[float] = None
            if order_type == "limit":
                raw_price = payload.get("price")
                price = _to_float(raw_price, None)
                if price is None or price <= 0:
                    raise LiveError("限价单必须提供大于 0 的价格", "INVALID_PRICE", 400)

            # 开仓手数校验
            lots: float
            if is_open:
                raw_lots = payload.get("lots")
                lots_in = _to_float(raw_lots, None)
                if lots_in is None or lots_in <= 0:
                    raise LiveError("手数必须为大于 0 的数字", "INVALID_LOTS", 400)
                if lots_in < min_lots - 1e-9:
                    raise LiveError("手数低于最小手数 %.6g" % min_lots, "INVALID_LOTS", 400)
                if lots_in > max_lots + 1e-9:
                    raise LiveError("手数超过最大手数 %.6g" % max_lots, "INVALID_LOTS", 400)
                steps = lots_in / lot_step
                if abs(steps - round(steps)) > 1e-6:
                    raise LiveError("手数必须为步进 %.6g 的整数倍" % lot_step, "INVALID_LOTS", 400)
                lots = round(lots_in, 10)
            else:
                lots = 0.0

            # 最新持仓（直接向适配器确认，避免用过期缓存做平仓方向判断）
            try:
                fresh_rows = self.adapter.get_positions()
                fresh = [dict(p) for p in (fresh_rows or []) if isinstance(p, dict)]
                with self._state_lock:
                    self.positions = fresh
            except Exception as exc:
                err = self._adapt_exchange_error(exc)
                raise LiveError("无法确认当前持仓，已拒绝下单：%s" % err.message, "POSITION_REFRESH_FAILED", 502) from exc
            hedge_mode = self._is_hedge_mode()
            symbol_positions = [p for p in fresh if p.get("symbol") == symbol]
            # net 模式：同一 symbol 至多一条；hedge 模式：long / short 各一条，按 side 选择目标腿
            pos = None if hedge_mode else next((p for p in symbol_positions), None)

            # 最新标记价（缓存优先，缺失时拉一次 ticker）
            with self._state_lock:
                ticker = dict(self.tickers.get(symbol) or {})
            mark = _to_float(ticker.get("price"), None)
            if mark is None or mark <= 0:
                try:
                    tk = self.adapter.get_ticker(symbol)
                    if isinstance(tk, dict):
                        ticker = dict(tk)
                        mark = _to_float(tk.get("price"), None)
                        with self._state_lock:
                            self.tickers[symbol] = dict(tk)
                except Exception as exc:
                    self._throttled("ticker_manual", "手动下单前读取行情失败", {"symbol": symbol, "error": str(getattr(exc, "message", exc))})
            if mark is None or mark <= 0:
                raise LiveError("无法获取 %s 的有效行情，已拒绝下单" % symbol, "MARKET_DATA_UNAVAILABLE", 503)

            if is_open:
                side = "buy" if is_long_action else "sell"
                qty = lots * cs
                reduce_only = False
                if hedge_mode:
                    # hedge：开/加多 → posSide=long；开/加空 → posSide=short；允许同时持多空
                    position_side: Optional[str] = "long" if is_long_action else "short"
                    # 风控 position_qty 传该 symbol 所有持仓 abs(qty) 之和（gross）
                    pos_qty_for_risk = sum(abs(_num(p.get("qty"), 0.0)) for p in symbol_positions)
                else:
                    # net：保持旧行为（不传 posSide；position_qty 为带符号单仓数量）
                    position_side = None
                    pos_qty_for_risk = 0.0
                    if pos is not None:
                        signed = _num(pos.get("qty"), 0.0)
                        pos_qty_for_risk = signed if pos.get("side") == "long" else -signed
                pos_before = None
            else:
                target_side = "long" if action == "close_long" else "short"
                if hedge_mode:
                    # hedge：按 (symbol, side) 精确选同侧腿；反向腿仍在也不影响
                    pos = next((p for p in symbol_positions if str(p.get("side")) == target_side), None)
                elif pos is not None and str(pos.get("side")) != target_side:
                    pos = None
                if pos is None:
                    raise LiveError("当前没有可平的%s持仓：%s" % ("多头" if target_side == "long" else "空头", symbol), "NO_POSITION", 400)
                qty = _num(pos.get("qty"), 0.0)
                if qty <= 0:
                    raise LiveError("当前持仓数量为 0，无法平仓", "NO_POSITION", 400)
                lots = _num(pos.get("lots"), qty / cs)
                side = "sell" if target_side == "long" else "buy"
                reduce_only = True
                position_side = target_side
                pos_qty_for_risk = 0.0
                pos_before = pos

            # 账户实际杠杆：开仓按方向（long/short）；平仓沿用目标腿方向
            lev_side = ("long" if is_long_action else "short") if is_open else target_side
            effective_leverage = self._leverage_for(symbol, lev_side)
            req = {
                "symbol": symbol,
                "side": side,
                "order_type": order_type,
                "qty": round(qty, 10),
                "price": price,
                "lots": lots,
                "reduce_only": reduce_only,
                "position_side": position_side,
                "client_order_id": _client_order_id(),
                "leverage": effective_leverage,
                "source": "manual",
                "reason": action,
            }
            inputs = self._risk_inputs(mark, symbol)
            if inputs is None:
                raise LiveError("无法获取账户权益/可用资金，已拒绝下单", "ACCOUNT_UNAVAILABLE", 503)
            with self._state_lock:
                open_orders = [dict(o) for o in self.open_orders]
            try:
                order = self._submit(
                    req,
                    equity=inputs["equity"],
                    available=inputs["available"],
                    mark_price=mark,
                    position_qty=pos_qty_for_risk,
                    open_orders=open_orders,
                    pos_before=pos_before,
                    fallback_price=mark,
                )
            except LiveError as exc:
                self._log("orders", "手动下单被拒绝：%s（%s）" % (exc.message, exc.code), {"symbol": symbol, "action": action, "order_type": order_type, "lots": lots, "code": exc.code, "source": "manual"}, "WARNING")
                raise
            return {"order": order, "snapshot": self.snapshot()}

    def manual_cancel(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        order_id = str(payload.get("order_id") or payload.get("id") or "").strip()
        if not order_id:
            raise LiveError("缺少订单号 order_id", "INVALID_ORDER_ID", 400)
        symbol = payload.get("symbol")
        symbol = str(symbol).strip() if symbol else None
        with self._exec_lock:
            if not self._is_running():
                raise LiveError("实盘引擎未运行（当前可能为回测模式）", "LIVE_ENGINE_UNAVAILABLE", 503)
            cached: Optional[Dict[str, Any]] = None
            with self._state_lock:
                for row in list(self.open_orders) + list(self.recent_orders):
                    if str(row.get("id")) == order_id:
                        cached = dict(row)
                        break
            if symbol is None and cached is not None:
                symbol = cached.get("symbol")
            try:
                order = self.adapter.cancel_order(order_id, symbol)
            except Exception as exc:
                err = self._adapt_exchange_error(exc)
                if err.status == 400 and any(k in (err.message or "").lower() for k in ("not exist", "not found", "不存在", "no such", "order_not_found")):
                    err = LiveError(err.message, "ORDER_NOT_FOUND", 404, err.details)
                elif (cached is not None and str(cached.get("status")) in ("filled", "canceled", "rejected")):
                    err = LiveError("订单已处于终态（%s），无法撤单" % cached.get("status"), "ORDER_NOT_CANCELABLE", 400)
                self._log("orders", "撤单失败：%s（%s）" % (err.message, err.code), {"order_id": order_id, "symbol": symbol, "code": err.code}, "WARNING")
                raise err from exc
            order = dict(order or {})
            order.setdefault("id", order_id)
            if symbol:
                order.setdefault("symbol", symbol)
            self._remember_order(order)
            self._refresh_orders(force=True)
            self._refresh_positions(force=True)
            try:
                bal = self.adapter.get_balance()
                if isinstance(bal, dict):
                    with self._state_lock:
                        self.account = dict(bal)
                    self._safe_risk_update(bal)
            except Exception:
                pass
            self._log("orders", "撤单成功：%s %s（%s）" % (order.get("symbol") or symbol or "", order_id, order.get("status") or "canceled"), {"order_id": order_id, "symbol": order.get("symbol") or symbol, "status": order.get("status"), "source": "manual"})
            return {"order": order, "snapshot": self.snapshot()}

    # ------------------------------------------------------------------ 策略线程
    def _current_scheme(self) -> Optional[Dict[str, Any]]:
        provider = self.scheme_provider
        if callable(provider):
            try:
                scheme = provider()
                if isinstance(scheme, dict) and scheme.get("id"):
                    return scheme
            except Exception as exc:
                self._throttled("scheme_provider", "读取当前方案失败，沿用上次方案", {"error": str(exc)})
        if isinstance(self.scheme, dict) and self.scheme.get("id"):
            return self.scheme
        return None

    def _klines_for(self, symbol: str, timeframe: str, force: bool = False) -> Optional[List[Dict[str, Any]]]:
        key = symbol + "|" + timeframe
        now = time.time()
        cached = self._kline_cache.get(key)
        if cached is not None and not force and now - cached[0] < 2.0:
            return cached[1]
        paper = self.live_config.get("paper") or {}
        warmup = _to_float(paper.get("history_warmup"), None)
        is_okx = str(getattr(self.adapter, "adapter_id", "")) == "okx"
        if is_okx:
            limit = 300
        else:
            limit = int(max(60, min(300, warmup or 200)))
        rows = self.adapter.get_klines(symbol, timeframe, limit=limit)
        clean = [dict(b) for b in (rows or []) if isinstance(b, dict)]
        clean.sort(key=lambda b: int(b.get("time") or 0))
        if len(clean) < 2:
            raise RuntimeError("K 线不足（%d 根）" % len(clean))
        self._kline_cache[key] = (now, clean)
        return clean

    def _strategy_loop(self) -> None:
        interval = self._poll_interval()
        while not self._stop_event.wait(interval):
            try:
                self._strategy_cycle()
            except Exception as exc:
                self._throttled("strategy_loop", "策略评估循环异常", {"error": str(exc)}, "errors", "ERROR", interval=5.0)

    def _strategy_cycle(self) -> None:
        scheme = self._current_scheme()
        if not isinstance(scheme, dict) or not scheme.get("id"):
            return
        scheme_id = str(scheme.get("id"))
        timeframe = str(scheme.get("timeframe") or "5m")
        if not is_valid_timeframe(timeframe):
            self._throttled("strategy_tf", "方案周期非法，跳过策略评估", {"timeframe": timeframe, "scheme_id": scheme_id})
            return
        with self._state_lock:
            if self._signal_scheme_id != scheme_id:
                self._signal_scheme_id = scheme_id
                self._last_bar_time = {}
                self.signals = {}
                self.last_signal = None
                self._kline_cache = {}
        scheme_symbols = [str(s) for s in (scheme.get("symbols") or [])]
        run_symbols = [s for s in scheme_symbols if s in self.symbol_map]
        self._last_strategy_eval_ms = now_ms()
        for sym in run_symbols:
            if self._stop_event.is_set():
                return
            try:
                klines = self._klines_for(sym, timeframe)
            except Exception as exc:
                self._throttled("kline_" + sym, "策略读取 K 线失败：%s" % sym, {"symbol": sym, "timeframe": timeframe, "error": str(getattr(exc, "message", exc))})
                continue
            try:
                evaluate = self.factor_engine.evaluate_latest_closed
                try:
                    res = evaluate(scheme, klines, symbol=sym)
                except TypeError:
                    res = evaluate(scheme, klines)
            except Exception as exc:
                self._throttled("eval_" + sym, "策略评估失败：%s" % sym, {"symbol": sym, "timeframe": timeframe, "error": str(getattr(exc, "message", exc))})
                continue
            if not isinstance(res, dict):
                continue
            res = dict(res)
            res.setdefault("symbol", sym)
            res.setdefault("timeframe", timeframe)
            if res.get("price") is None:
                try:
                    res["price"] = float(klines[-2].get("close"))
                except Exception:
                    res["price"] = None
            if res.get("time") is None:
                try:
                    res["time"] = int(klines[-2].get("time"))
                except Exception:
                    res["time"] = None
            try:
                bar_time = int(res.get("time"))
            except (TypeError, ValueError):
                continue
            with self._state_lock:
                last = self._last_bar_time.get(sym)
            if last is not None and bar_time <= last:
                continue
            first_eval = last is None
            record = {
                "symbol": sym,
                "scheme_id": scheme_id,
                "timeframe": timeframe,
                "time": bar_time,
                "price": res.get("price"),
                "action": str(res.get("action") or "HOLD"),
                "flags": dict(res.get("flags") or {}),
                "reasons": list(res.get("reasons") or []),
                "values": dict(res.get("values") or {}),
                "conflict": bool(res.get("conflict")),
                "evaluated_at_ms": now_ms(),
                "first_eval": bool(first_eval),
            }
            with self._state_lock:
                self._last_bar_time[sym] = bar_time
                self.signals[sym] = record
                if record["action"] != "HOLD":
                    self.last_signal = dict(record)
                self.updated_at_ms = now_ms()
            # 每根新 bar 记录一次因子与信号（首次评估也记录，仅不发单）
            strat = self._strategy_config()
            if bool(strat.get("log_factors_every_bar", True)):
                self._log(
                    "factors",
                    "因子评估 %s %s %s" % (sym, timeframe, record["action"]),
                    {
                        "mode": "live",
                        "symbol": sym,
                        "timeframe": timeframe,
                        "time": bar_time,
                        "price": record["price"],
                        "values": record["values"],
                        "flags": record["flags"],
                        "action": record["action"],
                        "reasons": record["reasons"],
                        "conflict": record["conflict"],
                        "scheme_id": scheme_id,
                        "first_eval": first_eval,
                    },
                )
            if record["action"] != "HOLD":
                self._log(
                    "signals",
                    "实盘信号 %s %s %s" % (sym, timeframe, record["action"]),
                    {
                        "mode": "live",
                        "symbol": sym,
                        "timeframe": timeframe,
                        "time": bar_time,
                        "price": record["price"],
                        "action": record["action"],
                        "flags": record["flags"],
                        "reasons": record["reasons"],
                        "conflict": record["conflict"],
                        "scheme_id": scheme_id,
                        "first_eval": first_eval,
                    },
                )
            if first_eval:
                # 启动后第一次评估只观察，避免按旧信号立刻交易
                continue
            state = self.live_state()
            if not (state["armed"] and state["auto_trading"]):
                continue
            if self._stop_event.is_set():
                return
            try:
                self._execute_signal(sym, record, scheme)
            except LiveError as exc:
                self._log("errors", "策略执行被拒绝：%s（%s）" % (sym, exc.code), {"symbol": sym, "code": exc.code, "message": exc.message, "source": "strategy"}, "WARNING")
            except Exception as exc:
                self._throttled("exec_" + sym, "策略执行异常：%s" % sym, {"symbol": sym, "error": str(exc)}, "errors", "ERROR", interval=5.0)

    def _fresh_position_rows(self, sym: str) -> Optional[tuple]:
        """直接向适配器确认某标的持仓。返回 (positions_list, position_or_None)。失败返回 None。"""
        try:
            rows = self.adapter.get_positions()
            fresh = [dict(p) for p in (rows or []) if isinstance(p, dict)]
            with self._state_lock:
                self.positions = fresh
            pos = next((p for p in fresh if p.get("symbol") == sym), None)
            return fresh, pos
        except Exception as exc:
            self._throttled("fresh_pos_" + sym, "策略执行前刷新持仓失败，跳过本轮", {"symbol": sym, "error": str(getattr(exc, "message", exc))})
            return None

    def _strategy_mark(self, sym: str) -> Optional[float]:
        with self._state_lock:
            tk = dict(self.tickers.get(sym) or {})
        mark = _to_float(tk.get("price"), None)
        if mark is not None and mark > 0:
            return mark
        try:
            tk = self.adapter.get_ticker(sym)
            if isinstance(tk, dict):
                with self._state_lock:
                    self.tickers[sym] = dict(tk)
                mark = _to_float(tk.get("price"), None)
                if mark is not None and mark > 0:
                    return mark
        except Exception:
            pass
        return None

    def _execute_signal(self, sym: str, record: Dict[str, Any], scheme: Dict[str, Any]) -> None:
        """按 flags 执行策略信号（仅 armed && auto 时由调用方进入）。"""
        flags = record.get("flags") or {}
        long_entry = bool(flags.get("long_entry"))
        short_entry = bool(flags.get("short_entry"))
        long_exit = bool(flags.get("long_exit"))
        short_exit = bool(flags.get("short_exit"))
        conflict = long_entry and short_entry
        allow_reversal = bool(self._strategy_config().get("allow_reversal", True))
        meta = self.symbol_map.get(sym)
        if meta is None:
            return
        if meta.get("tradable", True) is False:
            # 非可交易品种（SPOT/FUTURES/反向永续）仅提供行情；策略不得对其下单
            self._throttled("nontradable_" + sym, "非可交易品种，跳过策略执行：%s" % sym, {"symbol": sym, "inst_type": meta.get("inst_type")}, category="risk", level="WARNING")
            return
        with self._exec_lock:
            if self._stop_event.is_set() or not self._is_running():
                return
            state = self.live_state()
            if not (state["armed"] and state["auto_trading"]):
                return
            fresh = self._fresh_position_rows(sym)
            if fresh is None:
                return
            _rows, pos = fresh
            hedge_mode = self._is_hedge_mode()
            # hedge：同一 symbol 的 long / short 两条腿分别保存（按 side 索引）；net 保持单仓逻辑
            legs: Dict[str, Dict[str, Any]] = {}
            if hedge_mode:
                for _row in _rows:
                    if _row.get("symbol") != sym:
                        continue
                    _side = str(_row.get("side") or "")
                    if _side in ("long", "short") and _num(_row.get("qty"), 0.0) > 0:
                        legs[_side] = _row
            mark = self._strategy_mark(sym)
            if mark is None or mark <= 0:
                self._throttled("mark_" + sym, "策略执行缺少有效标记价，跳过", {"symbol": sym})
                return
            inputs = self._risk_inputs(mark, sym)
            if inputs is None:
                self._throttled("acct_" + sym, "策略执行缺少账户数据，跳过", {"symbol": sym})
                return
            with self._state_lock:
                open_orders = [dict(o) for o in self.open_orders]
            sig_kind = record.get("action") or "HOLD"

            def _sync_legs() -> None:
                """hedge：从适配器重新读取该 symbol 的 long/short 腿（平/开后更新 gross 与已存在判断）。"""
                if not hedge_mode:
                    return
                fr = self._fresh_position_rows(sym)
                if fr is None:
                    return
                new_legs: Dict[str, Dict[str, Any]] = {}
                for _row in fr[0]:
                    if _row.get("symbol") != sym:
                        continue
                    _side = str(_row.get("side") or "")
                    if _side in ("long", "short") and _num(_row.get("qty"), 0.0) > 0:
                        new_legs[_side] = _row
                legs.clear()
                legs.update(new_legs)

            def _close(pos_row: Dict[str, Any], reason: str) -> bool:
                qty = _num(pos_row.get("qty"), 0.0)
                if qty <= 0:
                    return False
                is_long = str(pos_row.get("side")) == "long"
                req = {
                    "symbol": sym,
                    "side": "sell" if is_long else "buy",
                    "order_type": "market",
                    "qty": round(qty, 10),
                    "price": None,
                    "lots": _num(pos_row.get("lots"), qty / (_num(meta.get("contract_size"), 1.0) or 1.0)),
                    "reduce_only": True,
                    "position_side": pos_row.get("side"),
                    "client_order_id": _client_order_id(),
                    "leverage": self._leverage_for(sym, pos_row.get("side")),
                    "source": "strategy",
                    "reason": reason,
                }
                self._submit(req, equity=inputs["equity"], available=inputs["available"], mark_price=mark, position_qty=0.0, open_orders=open_orders, pos_before=pos_row, fallback_price=mark)
                if hedge_mode:
                    legs.pop(str(pos_row.get("side") or ""), None)
                    _sync_legs()
                return True

            def _open(side: str, trigger: str) -> bool:
                nonlocal inputs
                # 防御：非可交易品种（仅行情）禁止任何策略开仓
                if meta.get("tradable", True) is False:
                    self._log("risk", "非可交易品种，跳过策略开仓：%s" % sym, {"symbol": sym, "side": side, "inst_type": meta.get("inst_type")}, "WARNING")
                    return False
                if hedge_mode and side in legs:
                    # hedge：已有同侧腿 → 不重复开/加仓
                    return False
                # 反手先平后开：以平仓后的最新权益/可用资金重新做风控与手数约束
                latest_inputs = self._risk_inputs(mark, sym)
                if latest_inputs is not None:
                    inputs = latest_inputs
                # v5.2 第 9 轮：自动交易订单类型使用 API 的市价 / 限价两种模式；
                # 限价开仓为可成交保护价（开多=标记价×(1+偏移%)，开空=标记价×(1−偏移%)）。
                auto_order_type = str(self.risk_config.get("auto_order_type") or "market").strip().lower()
                if auto_order_type not in ("market", "limit"):
                    auto_order_type = "market"
                limit_price: Optional[float] = None
                if auto_order_type == "limit":
                    off_pct = _num(self.risk_config.get("auto_limit_offset_pct"), 0.05)
                    off_pct = max(0.0, min(off_pct, 50.0))
                    cand = mark * (1.0 + off_pct / 100.0) if side == "long" else mark * (1.0 - off_pct / 100.0)
                    if cand > 0:
                        limit_price = round(cand, 10)
                    else:
                        auto_order_type = "market"
                ref_price = limit_price if limit_price is not None else mark
                cs = _num(meta.get("contract_size"), 1.0) or 1.0
                lot_step = _num(meta.get("lot_step"), 0.01) or 0.01
                min_lots = _num(meta.get("min_lots"), lot_step) or lot_step
                max_lots = _num(meta.get("max_lots"), 1e9) or 1e9
                # 按该标的该方向的账户实际杠杆估算可用保证金（OKX）/ 回退旧值（Paper=paper leverage）
                lev = self._leverage_for(sym, side)
                if lev <= 0:
                    lev = _num((self.live_config.get("paper") or {}).get("leverage"), 5.0) or 5.0
                avail = max(_num(inputs.get("available"), 0.0), 0.0)
                # hedge：已有两腿 gross；net：反手时先平后开，此处已无持仓
                existing_qty = sum(abs(_num(p.get("qty"), 0.0)) for p in legs.values()) if hedge_mode else 0.0
                # 每次下单仓位：4 种模式 + 单笔/持仓名义 + 最大可用仓位% + 可用保证金全部约束（纯函数，便于单测）
                plan = compute_auto_order_lots(
                    self.risk_config,
                    mark=mark, contract_size=cs, lot_step=lot_step, min_lots=min_lots, max_lots=max_lots,
                    leverage=lev, available=avail, equity=_num(inputs.get("equity"), 0.0),
                    existing_qty=existing_qty, ref_price=ref_price,
                    fallback_lots=_num(self._strategy_config().get("signal_order_lots"), 1.0),
                )
                raw_lots = float(plan.get("raw_lots") or 0.0)
                lots = float(plan.get("lots") or 0.0)
                if not plan.get("ok"):
                    self._log("risk", "策略开仓仓位不足最小手数/资金/上限，跳过：%s %s（%s）" % (sym, side, plan.get("reason") or ""), {"symbol": sym, "side": side, "order_size_mode": plan.get("mode"), "raw_lots": raw_lots, "lots": lots, "min_lots": min_lots, "available": avail, "leverage": lev, "max_available_position_pct": self.risk_config.get("max_available_position_pct"), "source": "strategy"}, "WARNING")
                    return False
                qty = round(lots * cs, 10)
                if hedge_mode:
                    # hedge：开多/开空分别用 posSide=long/short；风控 position_qty = 当前有效持仓 gross
                    # （此前的平腿已从 legs 移除；同侧已存在时上面已跳过）
                    position_side_for_order: Optional[str] = side
                    position_qty_for_risk = sum(abs(_num(p.get("qty"), 0.0)) for p in legs.values())
                else:
                    position_side_for_order = None
                    position_qty_for_risk = 0.0
                req = {
                    "symbol": sym,
                    "side": "buy" if side == "long" else "sell",
                    "order_type": auto_order_type,
                    "qty": qty,
                    "price": limit_price,
                    "lots": lots,
                    "reduce_only": False,
                    "position_side": position_side_for_order,
                    "client_order_id": _client_order_id(),
                    "leverage": lev,
                    "source": "strategy",
                    "reason": trigger,
                }
                try:
                    self._submit(req, equity=inputs["equity"], available=inputs["available"], mark_price=mark, position_qty=position_qty_for_risk, open_orders=open_orders, pos_before=None, fallback_price=mark)
                except LiveError as exc:
                    self._log("risk", "策略开仓被拒绝：%s %s（%s）%s" % (sym, side, exc.code, exc.message), {"symbol": sym, "side": side, "code": exc.code, "message": exc.message, "lots": lots, "price": mark, "source": "strategy"}, "WARNING")
                    return False
                if hedge_mode:
                    # 先乐观登记本腿（若随后的刷新失败仍能让后续腿的风控 gross 包含它），再以适配器真实持仓为准
                    legs[side] = {"symbol": sym, "side": side, "qty": qty, "entry_price": mark, "lots": lots}
                    _sync_legs()
                return True

            if hedge_mode:
                # ---- OKX 双向持仓：多空两条腿独立处理 ----
                # conflict（long_entry 与 short_entry 同时为真）→ 整体跳过（含离场），保持保守。
                if conflict:
                    return

                def _try_close(leg_side: str, reason: str) -> bool:
                    row = legs.get(leg_side)
                    if row is None:
                        return False
                    try:
                        return _close(row, reason)
                    except LiveError as exc:
                        self._log("errors", "策略平仓被拒绝：%s %s（%s）%s" % (sym, leg_side, exc.code, exc.message), {"symbol": sym, "side": leg_side, "code": exc.code, "message": exc.message, "source": "strategy"}, "WARNING")
                        return False

                # 1) 先按 long_exit / short_exit 分别平对应腿（不触碰另一条腿；不自动反手/平另一腿）
                if long_exit:
                    _try_close("long", "signal_exit")
                if short_exit:
                    _try_close("short", "signal_exit")
                # 2) 再按 long_entry / short_entry 开对应腿
                #    已有同侧 → 跳过；allow_reversal=false 且已有反向腿 → 跳过开新腿；
                #    allow_reversal=true → 反向腿可保留，允许同时持多空（对冲）。
                if long_entry and "long" not in legs:
                    if allow_reversal or "short" not in legs:
                        _open("long", "long_entry")
                    else:
                        self._log("signals", "策略跳过开多（allow_reversal=false 且已有空腿）：%s" % sym, {"symbol": sym, "side": "long", "existing": "short", "source": "strategy"})
                if short_entry and "short" not in legs:
                    if allow_reversal or "long" not in legs:
                        _open("short", "short_entry")
                    else:
                        self._log("signals", "策略跳过开空（allow_reversal=false 且已有多腿）：%s" % sym, {"symbol": sym, "side": "short", "existing": "long", "source": "strategy"})
                return

            # ---- net / Paper：保持旧版单仓逻辑（逐字节行为不变） ----
            if pos is not None:
                is_long = str(pos.get("side")) == "long"
                opposite = short_entry if is_long else long_entry
                same_exit = long_exit if is_long else short_exit
                if opposite and not conflict:
                    if allow_reversal:
                        self._log("signals", "策略反手：%s %s → %s" % (sym, pos.get("side"), "short" if is_long else "long"), {"symbol": sym, "from": pos.get("side"), "to": "short" if is_long else "long", "time": record.get("time"), "price": mark, "source": "strategy"})
                        if _close(pos, "reverse"):
                            if is_long:
                                _open("short", "short_entry")
                            else:
                                _open("long", "long_entry")
                    else:
                        _close(pos, "signal_exit")
                elif same_exit:
                    _close(pos, "signal_exit")
                return

            if conflict:
                return
            if long_entry and not short_entry:
                _open("long", "long_entry")
            elif short_entry and not long_entry:
                _open("short", "short_entry")

    # ------------------------------------------------------------------ 止损止盈线程
    def _protective_loop(self) -> None:
        is_okx = str(getattr(self.adapter, "adapter_id", "")) == "okx"
        interval = 0.5 if is_okx else 0.25
        while not self._stop_event.wait(interval):
            try:
                self._protective_cycle()
            except Exception as exc:
                self._throttled("protective_loop", "止损止盈循环异常", {"error": str(exc)}, "errors", "ERROR", interval=5.0)

    def _protective_cycle(self) -> None:
        with self._state_lock:
            positions = [dict(p) for p in self.positions]
        if not positions:
            return
        now_ts = time.time()
        for pos in positions:
            if self._stop_event.is_set():
                return
            sym = str(pos.get("symbol") or "")
            if not sym:
                continue
            # net：key=sym；hedge：按 (symbol, side) 独立退避，多空两腿互不阻塞
            backoff_key = self._protective_key(sym, pos.get("side"))
            if now_ts < self._stop_backoff.get(backoff_key, 0.0):
                continue
            with self._state_lock:
                tk = dict(self.tickers.get(sym) or {})
            mark = _to_float(tk.get("price"), None)
            if mark is None or mark <= 0:
                mark = _to_float(pos.get("mark_price"), None)
            if mark is None or mark <= 0:
                continue
            try:
                sl_hit = bool(self.risk.check_stop_loss(pos, mark))
                tp_hit = bool(self.risk.check_take_profit(pos, mark)) if not sl_hit else False
            except Exception as exc:
                self._throttled("protect_check_" + sym, "检查止损止盈异常", {"symbol": sym, "error": str(exc)})
                continue
            if not sl_hit and not tp_hit:
                continue
            source = "risk_stop" if sl_hit else "risk_take_profit"
            ok = self._protective_close(sym, pos, mark, source)
            if not ok:
                self._stop_backoff[backoff_key] = time.time() + PROTECTIVE_BACKOFF_SEC

    def _protective_close(self, sym: str, pos: Dict[str, Any], mark: float, source: str) -> bool:
        # hedge：按传入行的 side 精确选择同侧最新行（不能取任意第一条，否则可能误平另一腿）
        target_side = str(pos.get("side") or "")
        backoff_key = self._protective_key(sym, target_side)
        with self._exec_lock:
            if self._stop_event.is_set() or not self._is_running():
                return False
            # 以适配器最新持仓为准，避免对已平掉的仓位重复发单
            fresh = self._fresh_position_rows(sym)
            if fresh is None:
                return False
            rows, _first = fresh
            current = None
            for _row in rows:
                if _row.get("symbol") != sym:
                    continue
                if target_side and str(_row.get("side") or "") != target_side:
                    continue
                current = _row
                break
            if current is None:
                # 同侧持仓已消失：视为完成（无需再发单；另一腿不受影响）
                self._stop_backoff[backoff_key] = time.time() + 0.5
                return True
            pos = current
            mark2 = self._strategy_mark(sym) or mark
            inputs = self._risk_inputs(mark2, sym)
            if inputs is None:
                self._throttled("protect_acct_" + sym, "止损止盈缺少账户数据，稍后重试", {"symbol": sym})
                return False
            qty = _num(pos.get("qty"), 0.0)
            if qty <= 0:
                return True
            is_long = str(pos.get("side")) == "long"
            cs = _num((self.symbol_map.get(sym) or {}).get("contract_size"), 1.0) or 1.0
            req = {
                "symbol": sym,
                "side": "sell" if is_long else "buy",
                "order_type": "market",
                "qty": round(qty, 10),
                "price": None,
                "lots": _num(pos.get("lots"), qty / cs),
                "reduce_only": True,
                "position_side": pos.get("side"),
                "client_order_id": _client_order_id(),
                "leverage": self._leverage_for(sym, pos.get("side")),
                "source": source,
                "reason": "stop_loss" if source == "risk_stop" else "take_profit",
            }
            with self._state_lock:
                open_orders = [dict(o) for o in self.open_orders]
            try:
                order = self._submit(req, equity=inputs["equity"], available=inputs["available"], mark_price=mark2, position_qty=0.0, open_orders=open_orders, pos_before=pos, fallback_price=mark2)
            except LiveError as exc:
                self._log("errors", "风控%s下单失败：%s（%s）%s；%.1fs 后重试" % ("止损" if source == "risk_stop" else "止盈", sym, exc.code, exc.message, PROTECTIVE_BACKOFF_SEC), {"symbol": sym, "source": source, "code": exc.code, "message": exc.message, "price": mark2}, "ERROR")
                return False
            except Exception as exc:
                self._log("errors", "风控%s下单异常：%s %s；%.1fs 后重试" % ("止损" if source == "risk_stop" else "止盈", sym, exc, PROTECTIVE_BACKOFF_SEC), {"symbol": sym, "source": source, "error": str(exc)}, "ERROR")
                return False
            self._stop_backoff[backoff_key] = time.time() + 1.0
            self._log("risk", "风控%s已触发并提交平仓：%s @ %.6f" % ("止损" if source == "risk_stop" else "止盈", sym, mark2), {"symbol": sym, "side": pos.get("side"), "entry_price": pos.get("entry_price"), "mark_price": mark2, "qty": qty, "source": source, "order_id": order.get("id"), "status": order.get("status")}, "WARNING")
            return True

    # ------------------------------------------------------------------ 行情线程
    def _market_loop(self) -> None:
        while not self._stop_event.wait(0.2):
            try:
                self._refresh_tickers()
                self._refresh_accounts()
                self._refresh_leverages()  # TTL 20s；无 get_leverages 的适配器为 no-op
                self._log_market_if_due()
            except Exception as exc:
                self._throttled("market_loop", "行情/账户刷新循环异常", {"error": str(exc)}, "errors", "ERROR", interval=5.0)

    def _log_market_if_due(self) -> None:
        strat = self._strategy_config()
        every_ms = _to_float(strat.get("log_market_interval_ms"), 3000.0) or 3000.0
        now = now_ms()
        if self._last_market_log_at and now - self._last_market_log_at < every_ms:
            return
        self._last_market_log_at = now
        with self._state_lock:
            tickers = dict(self.tickers)
            acct = dict(self.account) if isinstance(self.account, dict) else None
        if not tickers:
            return
        prices = {sym: _to_float(tk.get("price"), None) for sym, tk in tickers.items()}
        self._log(
            "market",
            "行情刷新：%d 个标的" % len(tickers),
            {
                "mode": "live",
                "adapter": getattr(self.adapter, "adapter_id", None),
                "clock_time_ms": self._clock_time(),
                "prices": prices,
                "equity": (acct or {}).get("equity") if isinstance(acct, dict) else None,
            },
        )

    def _clock_time(self) -> int:
        try:
            value = int(self.adapter.server_time_ms())
            if value > 0:
                self.clock_time_ms = value
                return value
        except Exception:
            pass
        try:
            if self.clock_time_ms:
                return int(self.clock_time_ms)
        except Exception:
            pass
        return now_ms()

    # ------------------------------------------------------------------ 快照
    def _risk_snapshot(self) -> Dict[str, Any]:
        try:
            snap = self.risk.snapshot()
            return dict(snap) if isinstance(snap, dict) else {}
        except Exception:
            return {}

    def adapter_public(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "adapter_id": getattr(self.adapter, "adapter_id", None),
            "display_name": getattr(self.adapter, "display_name", None),
            "environment": getattr(self.adapter, "environment", None),
            "is_simulated": bool(getattr(self.adapter, "is_simulated", True)),
            "is_real_money": bool(getattr(self.adapter, "is_real_money", False)),
            "connected": self.is_connected(),
            "supports_websocket": bool(getattr(self.adapter, "supports_websocket", False)),
        }
        return info

    def snapshot(self) -> Dict[str, Any]:
        with self._state_lock:
            tickers = copy.deepcopy(self.tickers)
            account = copy.deepcopy(self.account) if isinstance(self.account, dict) else None
            positions = copy.deepcopy(self.positions)
            orders = copy.deepcopy(self.open_orders)
            recent = copy.deepcopy(self.recent_orders)
            signals = copy.deepcopy(self.signals)
            last_signal = copy.deepcopy(self.last_signal)
            live = {"armed": bool(self.armed), "auto_trading": bool(self.auto_trading)}
            # 账户实际杠杆（OKX）：仅当有数据时附加到 live；Paper/无 get_leverages 的适配器
            # 保持 live 旧形状 {"armed","auto_trading"}（不影响既有精确断言与旧客户端）。
            if self.leverage_map:
                live["leverage_map"] = copy.deepcopy(self.leverage_map)
                live["leverage_updated_at_ms"] = int(self.leverage_updated_at_ms or 0)
            scheme_id = self.scheme_id
            updated = self.updated_at_ms or now_ms()
            started = bool(self._started)
            last_error = self.last_error
            scheme = dict(self.scheme) if isinstance(self.scheme, dict) else None
        clock_ms = self._clock_time()
        try:
            clock_mode = "simulated" if bool(getattr(self.adapter, "is_simulated", True)) else "real"
        except Exception:
            clock_mode = "real"
        risk_snap = self._risk_snapshot()
        # ---- 最近一次 REST/本地行情请求延迟（不额外发请求，取适配器最近一次实测值）
        adapter_id = str(getattr(self.adapter, "adapter_id", "") or "")
        if adapter_id == "okx":
            lat_source = "OKX REST"
        elif adapter_id == "paper" or bool(getattr(self.adapter, "is_simulated", False)):
            lat_source = "Paper 本地"
        else:
            lat_source = "交易所 REST"
        raw_lat = getattr(self.adapter, "last_latency_ms", None)
        lat_ms: Optional[float] = None
        if raw_lat is not None:
            try:
                lat_ms = round(float(raw_lat), 1)
            except (TypeError, ValueError):
                lat_ms = None
        raw_at = getattr(self.adapter, "last_latency_at_ms", 0) or 0
        try:
            lat_at: Optional[int] = int(raw_at) if (lat_ms is not None and int(raw_at) > 0) else None
        except (TypeError, ValueError):
            lat_at = None
        lat_ok = bool(lat_ms is not None and getattr(self.adapter, "last_latency_ok", False))
        return {
            "mode": "live",
            "server_time_ms": now_ms(),
            "api_latency_ms": lat_ms,
            "api_latency_at_ms": lat_at,
            "api_latency_source": lat_source,
            "api_latency_ok": lat_ok,
            "clock_time_ms": clock_ms,
            "clock_mode": clock_mode,
            "live": live,
            "adapter": self.adapter_public(),
            "active_scheme_id": scheme_id,
            "active_scheme_name": (scheme or {}).get("name") if scheme else None,
            "tickers": tickers,
            "account": account,
            "positions": positions,
            "orders": orders,
            "recent_orders": recent,
            "risk": risk_snap,
            "signals": signals,
            "last_signal": last_signal,
            "updated_at_ms": updated,
            "engine_running": started,
            "strategy": {
                "timeframe": (scheme or {}).get("timeframe") if scheme else None,
                "symbols": list((scheme or {}).get("symbols") or []) if scheme else [],
                "auto_trading": live["auto_trading"],
                "armed": live["armed"],
                "poll_interval_ms": int(self._poll_interval() * 1000),
                "last_eval_ms": self._last_strategy_eval_ms,
            },
            "last_error": last_error,
        }
