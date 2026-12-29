"""Paper 模拟交易所（离线安全演示；不连接任何真实交易所）。

设计概览
========
* **模拟时钟**：``connect()`` 时以真实时间为起点，按 ``time_scale`` 倍率推进；
  ``server_time_ms()`` 返回模拟 UTC 毫秒。``tick_interval_ms`` 控制后台更新频率。
* **行情**：每个标的有一条由参考价、波动率驱动的均值回归价格路径（``tick`` 推进）；
  首次请求某个 ``(symbol, timeframe)`` 时按请求惰性生成 1000 根历史（时间对齐、
  OHLC 连续、末根收盘=当前价）并缓存，之后每次 tick 更新末根、跨周期追加。
  所有周期的末根收盘价与当前价严格同源（即 ticker.price），保证图表与报价一致。
* **账户**：初始 ``initial_balance``；手续费从 ``balance`` 扣除；保证金账户模型严格按
  契约：``equity = balance + unrealized_pnl``，``margin_used = Σ qty*entry/leverage``，
  ``available = equity - margin_used``。允许同向加仓（加权均价）；拒绝非 reduce_only
  的反向开仓（``OPPOSITE_POSITION``）。挂单不冻结保证金/余额（下单时仍校验可用资金）。
* **订单**：支持市价/限价、撤单、reduce_only 平仓、部分平仓（按 lots）、
  ``close_position``；市价单按 ask/bid 加不利滑点，限价单可立即成交（taker），
  或挂单等待后续 tick 触价（maker 费率、无滑点）。
* **线程安全**：所有公开方法在 RLock 内执行；tick 线程异常不会导致进程崩溃。

说明：本模块生成的行情完全由合成模型产生（``simulated=True``），仅用于演示/测试，
不代表真实市场。
"""
from __future__ import annotations

import hashlib
import math
import random
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

from .base import ExchangeAdapter, ExchangeError
from ..timeframes import TF_MS, TIMEFRAMES, align_time, is_valid_timeframe
from ..utils import new_id, now_ms, safe_float

__all__ = ["PaperExchange"]

_MAX_HISTORY = 1000
_MAX_TRADES = 500
_MAX_ORDERS_HISTORY = 3000
_HOUR_MS = 3_600_000
_DAY_MS = 24 * _HOUR_MS
_MINUTE_MS = 60_000
_EPS = 1e-9

_DEFAULT_PAPER_CONFIG: Dict[str, Any] = {
    "initial_balance": 100000.0,
    "leverage": 5.0,
    "taker_fee_rate": 0.0005,
    "maker_fee_rate": 0.0002,
    "time_scale": 12.0,
    "tick_interval_ms": 250,
    "slippage_bps": 0.8,
    "target_spread_bps": 1.6,
    "seed": 20261224,
}


def _to_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(out) or math.isinf(out):
        return default
    return out


def _to_bool(value: Any, default: bool = False) -> bool:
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


def _stable_seed(*parts: Any) -> int:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


def _emit(logger: Any, level: str, category: str, message: str, data: Optional[dict] = None) -> None:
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


class PaperExchange(ExchangeAdapter):
    """内置模拟交易所。构造后需 ``connect()`` 才会启动后台行情线程。"""

    adapter_id = "paper"
    display_name = "Paper 模拟交易所"
    environment = "simulated"
    is_simulated = True
    is_real_money = False
    supports_websocket = False

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        logger: Any = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        raw: Dict[str, Any] = dict(config) if isinstance(config, dict) else {}
        merged: Dict[str, Any] = dict(_DEFAULT_PAPER_CONFIG)
        nested = raw.get("paper")
        if isinstance(nested, dict):
            for key, value in nested.items():
                if value is not None:
                    merged[key] = value
        for key, value in raw.items():
            if key == "paper" or value is None:
                continue
            merged[key] = value
        super().__init__(merged, symbols if isinstance(symbols, list) else list(symbols or []), logger)

        # ---- 配置（全部做健壮解析）
        self.initial_balance = max(0.0, _to_float(merged.get("initial_balance"), 100000.0) or 0.0)
        lev = _to_float(merged.get("leverage"), 5.0) or 5.0
        self.leverage = lev if lev > 0 else 1.0
        self.taker_fee_rate = max(0.0, _to_float(merged.get("taker_fee_rate"), 0.0005) or 0.0)
        self.maker_fee_rate = max(0.0, _to_float(merged.get("maker_fee_rate"), 0.0002) or 0.0)
        self.time_scale = max(0.0, _to_float(merged.get("time_scale"), 12.0) or 0.0)
        self.tick_interval_ms = max(1, int(_to_float(merged.get("tick_interval_ms"), 250) or 250))
        self.slippage_bps = max(0.0, _to_float(merged.get("slippage_bps"), 0.8) or 0.0)
        self.target_spread_bps = max(0.0, _to_float(merged.get("target_spread_bps"), 1.6) or 0.0)
        self.seed = int(_to_float(merged.get("seed"), 20261224) or 20261224)
        self._clock_ms: Optional[Callable[[], float]] = clock if callable(clock) else None
        # ---- 最近一次本地行情批量请求耗时（供 UI 延迟指示；Paper 为本地合成，通常 < 几 ms）
        self.last_latency_ms: Optional[float] = None
        self.last_latency_at_ms: int = 0
        self.last_latency_ok: bool = False

        # ---- 标的元数据（保持配置顺序）
        self._symbol_order: List[str] = []
        self._meta: Dict[str, Dict[str, Any]] = {}
        for row in self.symbols:
            if not isinstance(row, dict) or not row.get("symbol"):
                continue
            sym = str(row["symbol"])
            if sym in self._meta:
                continue
            self._meta[sym] = dict(row)
            self._symbol_order.append(sym)

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._connected = False
        self._order_seq = 0
        self._trade_seq = 0
        self._tick_count = 0
        self._balance = self.initial_balance
        self._positions: Dict[str, Dict[str, Any]] = {}
        self._orders: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._open_orders: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._klines: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        self._trades: Dict[str, List[Dict[str, Any]]] = {}
        self._price: Dict[str, float] = {}
        self._price_rng: Dict[str, random.Random] = {}
        self._aux_rng: Dict[str, random.Random] = {}
        self._ref_price: Dict[str, float] = {}
        self._volatility: Dict[str, float] = {}
        self._base_volume: Dict[str, float] = {}
        self._phase1: Dict[str, float] = {}
        self._phase2: Dict[str, float] = {}
        self._sim_start_ms = now_ms()
        self._real_start = time.monotonic()
        self._last_sim_ms = self._sim_start_ms
        self._reset_state(self._wall_ms())

    # ================================================================ 基础元数据
    def _meta_for(self, symbol: str) -> Dict[str, Any]:
        meta = self._meta.get(symbol)
        if meta is None:
            raise ExchangeError(f"未知交易对: {symbol}", code="UNKNOWN_SYMBOL", details={"symbol": symbol})
        return meta

    def _precision(self, symbol: str) -> int:
        meta = self._meta.get(symbol) or {}
        value = _to_float(meta.get("price_precision"), 2.0)
        if value is None:
            return 2
        return max(0, min(10, int(value)))

    def _tick_size(self, symbol: str) -> float:
        return 10.0 ** (-self._precision(symbol))

    def _contract_size(self, symbol: str) -> float:
        meta = self._meta.get(symbol) or {}
        value = _to_float(meta.get("contract_size"), 1.0)
        return value if (value is not None and value > 0) else 1.0

    def _round_price(self, symbol: str, value: float) -> float:
        try:
            out = round(float(value), self._precision(symbol))
        except (TypeError, ValueError, OverflowError):
            out = 0.0
        return float(out)

    def _base_volume_for(self, symbol: str) -> float:
        meta = self._meta.get(symbol) or {}
        value = _to_float(meta.get("base_volume"), 1000.0)
        return value if (value is not None and value > 0) else 1000.0

    # ================================================================ 动态注册标的
    def _init_symbol_state(self, sym: str, start_ms: int) -> None:
        """为新注册标的初始化全部模拟状态（不触碰已有标的、账户或已有行情缓存）。"""
        meta = self._meta[sym]
        ref = _to_float(meta.get("reference_price"), 100.0)
        ref = ref if (ref is not None and ref > 0) else 100.0
        self._ref_price[sym] = ref
        vol = _to_float(meta.get("volatility"), 0.001)
        self._volatility[sym] = vol if (vol is not None and vol > 0) else 0.001
        self._base_volume[sym] = self._base_volume_for(sym)
        self._price[sym] = self._round_price(sym, ref)
        self._price_rng[sym] = random.Random(_stable_seed("paper-price", sym, self.seed))
        self._aux_rng[sym] = random.Random(_stable_seed("paper-aux", sym, self.seed))
        self._phase1[sym] = (_stable_seed("paper-phase1", sym, self.seed) % 100000) / 100000.0 * math.tau
        self._phase2[sym] = (_stable_seed("paper-phase2", sym, self.seed) % 100000) / 100000.0 * math.tau
        self._trades[sym] = self._seed_trades(sym, int(start_ms))

    def register_symbols(self, rows: Any) -> Dict[str, Any]:
        """按需注册新增标的（线程安全；只补该标的状态，不重置账户/已有行情/已有持仓）。

        用于全量 OKX 目录中用户激活的 SPOT / SWAP / FUTURES：Paper 用其元数据（reference_price、
        volatility、base_volume 等）生成合成行情、盘口、逐笔与 K 线。已注册的标的保持不变。
        """
        if isinstance(rows, dict):
            rows = [rows]
        added: List[str] = []
        updated: List[str] = []
        with self._lock:
            now = int(self.server_time_ms())
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                sym = str(row.get("symbol") or "").strip()
                if not sym:
                    continue
                if sym in self._meta:
                    # 已注册：仅补充缺失元数据，不重置其价格/随机状态/持仓
                    current = self._meta[sym]
                    for key, value in row.items():
                        if key not in current:
                            current[key] = value
                    updated.append(sym)
                    continue
                meta = dict(row)
                meta["symbol"] = sym
                self._meta[sym] = meta
                self._symbol_order.append(sym)
                # 确保后加入的标的也有安全的参考价/波动率等（目录行已带；防御异常元数据）
                if _to_float(meta.get("reference_price"), None) is None or _to_float(meta.get("reference_price"), 0.0) <= 0:
                    meta["reference_price"] = 100.0
                self._init_symbol_state(sym, now)
                added.append(sym)
            if added or updated:
                # 同步基类 symbols（保持 _symbol_order 顺序）
                self.symbols = [self._meta[s] for s in self._symbol_order if s in self._meta]
        if added or updated:
            self._log(
                "info",
                "Paper 已注册新标的：%s" % ("、".join(added) if added else "、".join(updated)),
                {"added": added, "updated": updated, "total": len(self._symbol_order)},
                category="system",
            )
        return {"added": added, "updated": updated, "count": len(self._symbol_order)}

    # ================================================================ 状态重置
    def _reset_state(self, start_ms: int) -> None:
        """重置全部模拟状态（调用方需持锁或处于构造期）。"""
        self._order_seq = 0
        self._trade_seq = 0
        self._tick_count = 0
        self._balance = self.initial_balance
        self._positions = {}
        self._orders = OrderedDict()
        self._open_orders = OrderedDict()
        self._klines = {}
        self._trades = {}
        self._price = {}
        self._price_rng = {}
        self._aux_rng = {}
        self._ref_price = {}
        self._volatility = {}
        self._base_volume = {}
        self._phase1 = {}
        self._phase2 = {}
        start = int(start_ms)
        self._sim_start_ms = start
        self._real_start = time.monotonic()
        self._last_sim_ms = start
        for sym in self._symbol_order:
            meta = self._meta[sym]
            ref = _to_float(meta.get("reference_price"), 100.0)
            ref = ref if (ref is not None and ref > 0) else 100.0
            self._ref_price[sym] = ref
            vol = _to_float(meta.get("volatility"), 0.001)
            self._volatility[sym] = vol if (vol is not None and vol > 0) else 0.001
            self._base_volume[sym] = self._base_volume_for(sym)
            self._price[sym] = self._round_price(sym, ref)
            self._price_rng[sym] = random.Random(_stable_seed("paper-price", sym, self.seed))
            self._aux_rng[sym] = random.Random(_stable_seed("paper-aux", sym, self.seed))
            self._phase1[sym] = (_stable_seed("paper-phase1", sym, self.seed) % 100000) / 100000.0 * math.tau
            self._phase2[sym] = (_stable_seed("paper-phase2", sym, self.seed) % 100000) / 100000.0 * math.tau
        for sym in self._symbol_order:
            self._trades[sym] = self._seed_trades(sym, start)

    def _seed_trades(self, symbol: str, start_ms: int) -> List[Dict[str, Any]]:
        """为每个标的预置 60 笔近期成交，保证 UI 盘口/逐笔一启动就有数据。"""
        aux = self._aux_rng[symbol]
        ref = self._ref_price[symbol]
        unit = self._base_volume[symbol] * 0.004
        trades: List[Dict[str, Any]] = []
        base = symbol.split("-")[0] if "-" in symbol else symbol
        for i in range(60):
            ts = int(start_ms - 180000 + i * 2900 + aux.uniform(0, 800))
            side = "buy" if aux.random() < 0.5 else "sell"
            sign = 1.0 if side == "buy" else -1.0
            raw_px = ref * (1.0 + sign * aux.uniform(0.0, 0.00012) + aux.gauss(0.0, 0.00018))
            px = self._round_price(symbol, raw_px)
            if px <= 0:
                px = self._round_price(symbol, ref)
            size = round(max(unit * aux.uniform(0.35, 2.4), 1e-8), 6)
            self._trade_seq += 1
            trades.append(
                {
                    "id": f"trd_{base}_{self._trade_seq}",
                    "symbol": symbol,
                    "price": px,
                    "size": size,
                    "side": side,
                    "ts": ts,
                }
            )
        return trades

    # ================================================================ 时钟 / 生命周期
    def _wall_ms(self) -> int:
        """真实当前时间（或注入的测试时钟）——仅用于会话起点，不随 time_scale 缩放。"""
        if self._clock_ms is not None:
            try:
                return int(self._clock_ms())
            except Exception:
                pass
        return int(now_ms())

    def server_time_ms(self) -> int:
        """模拟时间（UTC 毫秒）。注入 clock 时直接使用其返回值（测试用）。"""
        if self._clock_ms is not None:
            try:
                return int(self._clock_ms())
            except Exception:
                pass
        elapsed = max(0.0, time.monotonic() - self._real_start)
        return int(self._sim_start_ms + elapsed * 1000.0 * self.time_scale)

    def connect(self) -> None:
        """重置模拟账户/行情/订单并启动 daemon tick 线程。"""
        self.disconnect()
        with self._lock:
            self._reset_state(self._wall_ms())
            self._stop_event = threading.Event()
            self._connected = True
            thread = threading.Thread(target=self._run, name="tradingflow-paper-tick", daemon=True)
            self._thread = thread
            thread.start()
        self._log(
            "info",
            "Paper 模拟交易所已连接",
            {"initial_balance": self.initial_balance, "leverage": self.leverage, "symbols": len(self._symbol_order)},
            category="system",
        )

    def disconnect(self) -> None:
        """停止 tick 线程（幂等）。断开后仍可读取最后状态（行情不再自动推进）。"""
        self._stop_event.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            try:
                thread.join(timeout=3.0)
            except RuntimeError:
                pass
        was_connected = self._connected
        with self._lock:
            self._connected = False
        if was_connected:
            self._log("info", "Paper 模拟交易所已断开", {}, category="system")

    def _run(self) -> None:
        interval = max(1, self.tick_interval_ms) / 1000.0
        ev = self._stop_event
        while not ev.wait(interval):
            try:
                with self._lock:
                    if not self._connected:
                        break
                    self._simulate_to(self.server_time_ms())
            except Exception as exc:  # 后台线程绝不向外抛异常
                self._log("error", "Paper tick 更新失败", {"error": type(exc).__name__}, category="errors")

    def _log(self, level: str, message: str, data: Optional[dict] = None, category: str = "market") -> None:
        _emit(self.logger, level, category, message, data)

    # ================================================================ 行情模拟核心
    def _simulate_to(self, now_ms_value: int) -> None:
        """把模拟状态推进到指定模拟时间（内部/测试用；线程安全由调用方保证）。"""
        if self.time_scale <= 0:
            return
        dt_step = self.tick_interval_ms * self.time_scale
        if dt_step <= 0:
            return
        elapsed = int(now_ms_value) - self._last_sim_ms
        if elapsed < dt_step:
            return
        steps = int(elapsed // dt_step)
        if steps <= 0:
            return
        steps = min(steps, 1200)
        base = self._last_sim_ms
        for k in range(steps):
            t = int(base + (k + 1) * dt_step)
            self._step_all(t, dt_step)
        self._last_sim_ms = int(base + steps * dt_step)

    def _step_all(self, t_ms: int, dt_step_ms: float) -> None:
        for sym in self._symbol_order:
            self._step_symbol(sym, t_ms, dt_step_ms)
        self._tick_count += 1

    def _step_symbol(self, symbol: str, t_ms: int, dt_step_ms: float) -> None:
        rng = self._price_rng[symbol]
        ref = self._ref_price[symbol]
        vol = self._volatility[symbol]
        price = self._price[symbol]
        dt_min = max(float(dt_step_ms), 1e-6) / 60000.0
        sigma = min(max(vol * math.sqrt(dt_min), 1e-8), 0.05)
        logp = math.log(max(price, 1e-12))
        log_ref = math.log(ref)
        # 温和均值回归（半衰期约 150 分钟）+ 慢周期趋势 + 随机冲击
        kappa = 1.0 - math.exp(-math.log(2.0) * dt_min / 150.0)
        wave = 0.30 * math.sin(self._tick_count / 47.0 + self._phase1[symbol]) + 0.16 * math.sin(
            self._tick_count / 131.0 + self._phase2[symbol]
        )
        drift = kappa * (log_ref - logp) + sigma * 0.55 * wave
        ret = drift + rng.gauss(0.0, sigma)
        if rng.random() < 0.002:
            ret += rng.choice((-1.0, 1.0)) * sigma * rng.uniform(2.0, 4.0)
        new_log = max(log_ref - 0.4, min(log_ref + 0.4, logp + ret))
        new_price = self._round_price(symbol, math.exp(new_log))
        if new_price <= 0:
            new_price = self._round_price(symbol, ref)
        self._price[symbol] = new_price

        # 更新已缓存的各周期 K 线（末根 / 跨周期追加）
        for tf in TIMEFRAMES:
            if (symbol, tf) in self._klines:
                self._update_klines_step(symbol, tf, t_ms, new_price, float(dt_step_ms))
        # 逐笔成交
        self._append_step_trades(symbol, t_ms, float(dt_step_ms), new_price)
        # 挂单触价检查（使用最新价格对应的 bid/ask / 限价成交）
        self._process_open_orders(symbol, t_ms)

    def _sigma_for_tf(self, symbol: str, timeframe: str) -> float:
        tf_min = TF_MS[timeframe] / 60000.0
        sigma = self._volatility[symbol] * math.sqrt(tf_min)
        return max(1e-5, min(sigma, 0.075))

    def _generate_history(self, symbol: str, timeframe: str, count: int, end_price: float) -> List[Dict[str, Any]]:
        """生成 ``count`` 根已收盘 K 线：OU 路径 + 趋势波 + 偶发跳空，并平移使末根收盘=end_price。

        同一 (symbol, timeframe, seed) 的路径与请求时刻无关；因 end_price 通常是参考价，
        所以新会话/重连后历史一致，且历史与当前价无缝衔接。
        """
        if count <= 0:
            return []
        meta = self._meta[symbol]
        ref = self._ref_price[symbol]
        base_volume = self._base_volume[symbol]
        sigma = self._sigma_for_tf(symbol, timeframe)
        tf_min = TF_MS[timeframe] / 60000.0
        rng = random.Random(_stable_seed("paper-history", symbol, timeframe, self.seed))
        log_mu = math.log(ref)
        logp = log_mu + rng.gauss(0.0, sigma * 1.1)
        phase = rng.random() * math.tau
        phase2 = rng.random() * math.tau
        kappa = 1.0 - math.exp(-math.log(2.0) / 150.0)
        logps: List[float] = []
        ups: List[float] = []
        downs: List[float] = []
        volumes: List[float] = []
        for i in range(count):
            wave = 0.32 * math.sin(i / 41.0 + phase) + 0.20 * math.sin(i / 113.0 + phase2)
            drift = kappa * (log_mu - logp) + sigma * 0.55 * wave
            shock = rng.gauss(0.0, sigma)
            if rng.random() < 0.006:
                shock += rng.choice((-1.0, 1.0)) * sigma * rng.uniform(1.6, 3.2)
            new_log = max(log_mu - 0.38, min(log_mu + 0.38, logp + drift + shock))
            up = abs(rng.gauss(0.0, sigma * 0.5)) + sigma * 0.08
            down = abs(rng.gauss(0.0, sigma * 0.5)) + sigma * 0.08
            direction_boost = 1.0 + min(2.0, abs(new_log - logp) / max(sigma, 1e-9) * 0.30)
            volume = base_volume * tf_min * (0.55 + 0.85 * rng.random()) * direction_boost
            logps.append(new_log)
            ups.append(up)
            downs.append(down)
            volumes.append(volume)
            logp = new_log
        # 对数价格的"桥"：在整段历史上线性叠加一个修正量，使早期路径仍锚定参考价，
        # 而末根收盘恰好等于当前价（无跳空、无整体平移放大波动）。
        last_raw = logps[-1] if logps else log_mu
        gap = math.log(max(end_price, 1e-12)) - last_raw
        n = len(logps)
        out: List[Dict[str, Any]] = []
        tick = self._tick_size(symbol)
        for i in range(n):
            weight = (i / float(n - 1)) if n > 1 else 1.0
            c_raw = math.exp(logps[i] + gap * weight)
            o_raw = math.exp(logps[i - 1] + gap * ((i - 1) / float(n - 1))) if i > 0 else c_raw
            hi_raw = max(o_raw, c_raw) * (1.0 + ups[i])
            lo_raw = min(o_raw, c_raw) * (1.0 - downs[i])
            oo = self._round_price(symbol, o_raw)
            cc = self._round_price(symbol, c_raw)
            hh = self._round_price(symbol, hi_raw)
            ll = self._round_price(symbol, lo_raw)
            hh = max(hh, oo, cc)
            ll = min(ll, oo, cc)
            if ll <= 0:
                ll = tick
            out.append(
                {
                    "open": oo,
                    "high": hh,
                    "low": ll,
                    "close": cc,
                    "volume": round(max(volumes[i], 1e-8), 4),
                }
            )
        return out

    def _ensure_history(self, symbol: str, timeframe: str) -> List[Dict[str, Any]]:
        """惰性生成并缓存 (symbol, timeframe) 的 1000 根 K 线（999 已收盘 + 当前周期）。"""
        key = (symbol, timeframe)
        cached = self._klines.get(key)
        if cached is not None:
            return cached
        now = int(self.server_time_ms())
        tf_ms = TF_MS[timeframe]
        bucket = align_time(now, timeframe)
        count = _MAX_HISTORY
        n_closed = count - 1
        closed = self._generate_history(symbol, timeframe, n_closed, self._price[symbol])
        first_time = bucket - n_closed * tf_ms
        for i, bar in enumerate(closed):
            bar["time"] = int(first_time + i * tf_ms)
        prev_close = closed[-1]["close"] if closed else self._price[symbol]
        price = self._price[symbol]
        fraction = max(0.0, min(1.0, (now - bucket) / float(tf_ms)))
        tf_min = tf_ms / 60000.0
        volume = self._base_volume[symbol] * tf_min * fraction * 0.85
        live = {
            "time": int(bucket),
            "open": prev_close,
            "high": max(prev_close, price),
            "low": min(prev_close, price),
            "close": price,
            "volume": round(max(volume, 0.0), 4),
        }
        bars = closed + [live]
        self._klines[key] = bars
        return bars

    def _update_klines_step(self, symbol: str, timeframe: str, t_ms: int, new_price: float, dt_step_ms: float) -> None:
        key = (symbol, timeframe)
        bars = self._klines.get(key)
        if not bars:
            return
        tf_ms = TF_MS[timeframe]
        bucket = align_time(t_ms, timeframe)
        live = bars[-1]
        tf_min = tf_ms / 60000.0
        base_volume = self._base_volume[symbol]
        if bucket > live["time"]:
            prev_close = live["close"]
            missing = int((bucket - live["time"]) // tf_ms)
            # 若 tick 间隔导致跨过多个周期（罕见），用短随机路径补齐中间已收盘柱
            if missing > 1:
                aux = self._aux_rng[symbol]
                sigma = self._sigma_for_tf(symbol, timeframe)
                for k in range(1, missing):
                    bt = int(live["time"] + k * tf_ms)
                    o = prev_close
                    c_raw = o * math.exp(aux.gauss(0.0, sigma))
                    c = self._round_price(symbol, c_raw)
                    if c <= 0:
                        c = o
                    hi = max(o, c) * (1.0 + abs(aux.gauss(0.0, sigma * 0.5)) + sigma * 0.08)
                    lo = min(o, c) * (1.0 - abs(aux.gauss(0.0, sigma * 0.5)) - sigma * 0.08)
                    bars.append(
                        {
                            "time": bt,
                            "open": o,
                            "high": self._round_price(symbol, max(hi, o, c)),
                            "low": max(self._round_price(symbol, min(lo, o, c)), self._tick_size(symbol)),
                            "close": c,
                            "volume": round(max(base_volume * tf_min * (0.6 + 0.7 * aux.random()), 1e-8), 4),
                        }
                    )
                    prev_close = c
            o = prev_close
            c = new_price
            live_new = {
                "time": int(bucket),
                "open": o,
                "high": max(o, c),
                "low": min(o, c),
                "close": c,
                "volume": round(max(base_volume * tf_min * 0.02, 0.0), 4),
            }
            bars.append(live_new)
            if len(bars) > _MAX_HISTORY:
                del bars[: len(bars) - _MAX_HISTORY]
        else:
            if new_price > live["high"]:
                live["high"] = new_price
            if new_price < live["low"]:
                live["low"] = new_price
            live["close"] = new_price
            add = base_volume * (dt_step_ms / 60000.0) * (0.5 + 0.9 * self._aux_rng[symbol].random())
            live["volume"] = round(live["volume"] + max(add, 0.0), 4)

    # ================================================================ 逐笔 / 盘口
    def _append_step_trades(self, symbol: str, t_ms: int, dt_step_ms: float, price: float) -> None:
        aux = self._aux_rng[symbol]
        trades = self._trades.setdefault(symbol, [])
        base = symbol.split("-")[0] if "-" in symbol else symbol
        unit = self._base_volume[symbol] * max(dt_step_ms, 1.0) / 60000.0
        n = 1 + (1 if aux.random() < 0.55 else 0)
        for _ in range(n):
            side = "buy" if aux.random() < 0.52 else "sell"
            sign = 1.0 if side == "buy" else -1.0
            raw_px = price * (1.0 + sign * 0.00012 + aux.gauss(0.0, 0.00012))
            px = self._round_price(symbol, raw_px)
            if px <= 0:
                px = price
            size = round(max(unit * aux.uniform(0.02, 0.35), 1e-8), 6)
            ts = int(t_ms - aux.randint(0, 300))
            if trades and ts <= trades[-1]["ts"]:
                ts = int(trades[-1]["ts"]) + 1
            self._trade_seq += 1
            trades.append(
                {
                    "id": f"trd_{base}_{self._trade_seq}",
                    "symbol": symbol,
                    "price": px,
                    "size": size,
                    "side": side,
                    "ts": ts,
                }
            )
        if len(trades) > _MAX_TRADES:
            del trades[: len(trades) - _MAX_TRADES]

    def _bid_ask(self, symbol: str) -> Tuple[float, float]:
        price = self._price[symbol]
        prec = self._precision(symbol)
        tick = 10.0 ** (-prec)
        half = max(0.0, self.target_spread_bps) / 2.0 / 10000.0
        if half <= 0:
            return price, price
        bid = round(price * (1.0 - half), prec)
        ask = round(price * (1.0 + half), prec)
        if bid >= price:
            bid = round(price - tick, prec)
        if ask <= price:
            ask = round(price + tick, prec)
        if bid <= 0:
            bid = tick
        if ask <= bid:
            ask = round(bid + tick, prec)
        return float(bid), float(ask)

    def _ticker_stats(self, symbol: str) -> Dict[str, float]:
        """24h 变化/高低/量：用缓存（必要时惰性生成）的 1h K 线近似，保持与 1h 图一致。"""
        price = self._price[symbol]
        bars = self._klines.get((symbol, "1h"))
        if bars is None:
            bars = self._ensure_history(symbol, "1h")
        now = int(self.server_time_ms())
        horizon = now - _DAY_MS
        past = [b for b in bars if b["time"] + _HOUR_MS <= horizon]
        if past:
            open24 = float(past[-1]["close"])
        elif bars:
            open24 = float(bars[0]["open"])
        else:
            open24 = price
        window = [b for b in bars if b["time"] + _HOUR_MS > horizon]
        if window:
            high = max([float(b["high"]) for b in window] + [price])
            low = min([float(b["low"]) for b in window] + [price])
            volume = sum(float(b["volume"]) for b in window)
        else:
            high = low = price
            volume = 0.0
        change = ((price / open24 - 1.0) * 100.0) if open24 > 0 else 0.0
        return {"open24": open24, "high": high, "low": low, "volume": volume, "change_pct": change}

    # ================================================================ 行情读取
    def get_ticker(self, symbol: str) -> Dict[str, Any]:
        with self._lock:
            self._meta_for(symbol)
            price = self._price[symbol]
            bid, ask = self._bid_ask(symbol)
            stats = self._ticker_stats(symbol)
            return {
                "symbol": symbol,
                "price": price,
                "bid": bid,
                "ask": ask,
                "change_pct_24h": round(stats["change_pct"], 4),
                "high_24h": self._round_price(symbol, stats["high"]),
                "low_24h": self._round_price(symbol, stats["low"]),
                "volume_24h": round(stats["volume"], 4),
                "ts": int(self.server_time_ms()),
                "simulated": True,
            }

    def get_tickers(self, symbols: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
        t0 = time.perf_counter()
        ok = False
        try:
            with self._lock:
                if not symbols:
                    wanted = list(self._symbol_order)
                else:
                    if isinstance(symbols, (str, dict)):
                        symbols = [symbols]
                    wanted = []
                    for item in symbols:
                        if isinstance(item, dict):
                            item = item.get("symbol")
                        if item is None:
                            continue
                        sym = str(item)
                        if sym not in self._meta:
                            raise ExchangeError(f"未知交易对: {sym}", code="UNKNOWN_SYMBOL", details={"symbol": sym})
                        if sym not in wanted:
                            wanted.append(sym)
                out = {sym: self.get_ticker(sym) for sym in wanted}
            ok = True
            return out
        finally:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 1)
            with self._lock:
                self.last_latency_ms = elapsed
                self.last_latency_at_ms = int(now_ms())
                self.last_latency_ok = bool(ok)

    def get_klines(self, symbol: str, timeframe: str, limit: int = 300) -> List[Dict[str, Any]]:
        with self._lock:
            self._meta_for(symbol)
            if not is_valid_timeframe(timeframe):
                raise ExchangeError(f"不支持的周期: {timeframe}", code="INVALID_TIMEFRAME", details={"timeframe": timeframe})
            try:
                lim = int(limit)
            except (TypeError, ValueError):
                raise ExchangeError("limit 必须为整数", code="INVALID_LIMIT", details={"limit": limit})
            if lim <= 0:
                return []
            lim = min(lim, _MAX_HISTORY)
            bars = self._ensure_history(symbol, timeframe)
            return [dict(bar) for bar in bars[-lim:]]

    def get_orderbook(self, symbol: str, depth: int = 10) -> Dict[str, Any]:
        with self._lock:
            self._meta_for(symbol)
            try:
                dep = int(depth)
            except (TypeError, ValueError):
                dep = 10
            dep = max(1, min(dep, 50))
            price = self._price[symbol]
            bid, ask = self._bid_ask(symbol)
            prec = self._precision(symbol)
            tick = 10.0 ** (-prec)
            aux = self._aux_rng[symbol]
            base_vol = self._base_volume[symbol]
            cs = self._contract_size(symbol)
            unit = max(base_vol * 0.008, cs * 0.5)
            gap = self.target_spread_bps if self.target_spread_bps > 0 else 1.6
            asks: List[Dict[str, float]] = []
            bids: List[Dict[str, float]] = []
            last_a: Optional[float] = None
            last_b: Optional[float] = None
            for i in range(dep):
                if i == 0:
                    ap = ask
                    bp = bid
                else:
                    ap = ask * (1.0 + (i * gap + aux.uniform(0.05, gap * 0.7)) / 10000.0)
                    bp = bid * (1.0 - (i * gap + aux.uniform(0.05, gap * 0.7)) / 10000.0)
                ap = self._round_price(symbol, ap)
                bp = self._round_price(symbol, bp)
                if last_a is not None and ap <= last_a:
                    ap = round(last_a + tick, prec)
                if last_b is not None and bp >= last_b:
                    bp = round(last_b - tick, prec)
                if bp <= 0:
                    bp = tick
                if ap <= 0:
                    ap = tick
                a_size = unit * (0.35 + aux.random() * 1.3) * (1.0 + 0.22 * i)
                b_size = unit * (0.35 + aux.random() * 1.3) * (1.0 + 0.22 * i)
                asks.append({"price": float(ap), "size": round(max(a_size, 1e-8), 6)})
                bids.append({"price": float(bp), "size": round(max(b_size, 1e-8), 6)})
                last_a, last_b = ap, bp
            return {"symbol": symbol, "asks": asks, "bids": bids, "ts": int(self.server_time_ms()), "simulated": True}

    def get_recent_trades(self, symbol: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            self._meta_for(symbol)
            try:
                lim = int(limit)
            except (TypeError, ValueError):
                lim = 50
            if lim <= 0:
                return []
            lim = min(lim, 200)
            trades = self._trades.get(symbol) or []
            return [dict(t) for t in trades[-lim:]]

    # ================================================================ 账户 / 持仓
    def _unrealized_pnl_now(self) -> float:
        total = 0.0
        for sym, pos in self._positions.items():
            mark = self._price.get(sym, pos["entry_price"])
            qty = pos["qty"]
            if pos["side"] == "long":
                total += (mark - pos["entry_price"]) * qty
            else:
                total += (pos["entry_price"] - mark) * qty
        return total

    def _margin_used_now(self) -> float:
        total = 0.0
        for pos in self._positions.values():
            lev = pos.get("leverage") or self.leverage or 1.0
            total += pos["qty"] * pos["entry_price"] / lev
        return total

    def _available_now(self) -> float:
        return self._balance + self._unrealized_pnl_now() - self._margin_used_now()

    def _position_view(self, pos: Dict[str, Any]) -> Dict[str, Any]:
        symbol = pos["symbol"]
        qty = pos["qty"]
        entry = pos["entry_price"]
        mark = self._price.get(symbol, entry)
        lev = pos.get("leverage") or self.leverage or 1.0
        if pos["side"] == "long":
            upnl = (mark - entry) * qty
        else:
            upnl = (entry - mark) * qty
        margin = qty * entry / lev
        pct = (upnl / margin * 100.0) if margin > 0 else 0.0
        if pos["side"] == "long":
            liq = entry * (1.0 - 1.0 / lev + 0.005)
            if liq < 0:
                liq = 0.0
        else:
            liq = entry * (1.0 + 1.0 / lev - 0.005)
        cs = self._contract_size(symbol)
        return {
            "symbol": symbol,
            "side": pos["side"],
            "qty": round(qty, 10),
            "lots": round(qty / cs, 8) if cs > 0 else qty,
            "entry_price": round(entry, 10),
            "mark_price": mark,
            "unrealized_pnl": round(upnl, 8),
            "unrealized_pnl_pct": round(pct, 4),
            "leverage": lev,
            "margin": round(margin, 8),
            "opened_at": int(pos["opened_at"]),
            "liquidation_price": self._round_price(symbol, liq),
            "simulated": True,
        }

    def get_balance(self) -> Dict[str, Any]:
        with self._lock:
            unrealized = self._unrealized_pnl_now()
            equity = self._balance + unrealized
            margin_used = self._margin_used_now()
            available = equity - margin_used
            return {
                "balance": round(self._balance, 8),
                "equity": round(equity, 8),
                "available": round(available, 8),
                "margin_used": round(margin_used, 8),
                "unrealized_pnl": round(unrealized, 8),
                "currency": "USDT",
                "leverage": self.leverage,
                "simulated": True,
            }

    def get_positions(self) -> List[Dict[str, Any]]:
        with self._lock:
            out: List[Dict[str, Any]] = []
            for sym in self._symbol_order:
                pos = self._positions.get(sym)
                if pos and pos["qty"] > 1e-12:
                    out.append(self._position_view(pos))
            return out

    # ================================================================ 订单
    def _normalize_request(self, request: Any) -> Dict[str, Any]:
        if not isinstance(request, dict):
            raise ExchangeError("下单请求格式错误", code="INVALID_ORDER")
        raw_symbol = request.get("symbol")
        symbol = str(raw_symbol).strip() if raw_symbol is not None else ""
        if not symbol:
            raise ExchangeError("下单请求缺少 symbol", code="INVALID_ORDER", details={"symbol": raw_symbol})
        if symbol not in self._meta:
            raise ExchangeError(f"未知交易对: {symbol}", code="UNKNOWN_SYMBOL", details={"symbol": symbol})
        side = str(request.get("side") or "").strip().lower()
        if side not in ("buy", "sell"):
            raise ExchangeError("side 必须为 buy 或 sell", code="INVALID_ORDER", details={"side": request.get("side")})
        order_type = str(request.get("order_type") or request.get("type") or "market").strip().lower()
        if order_type not in ("market", "limit"):
            raise ExchangeError("order_type 必须为 market 或 limit", code="INVALID_ORDER", details={"order_type": order_type})
        reduce_only = _to_bool(request.get("reduce_only", request.get("reduceOnly", False)), False)
        raw_ps = request.get("position_side", request.get("posSide"))
        ps: Optional[str] = None
        if raw_ps is not None:
            text = str(raw_ps).strip().lower()
            if text not in ("", "none", "null"):
                if text not in ("long", "short"):
                    raise ExchangeError("position_side 必须为 long / short / null", code="INVALID_ORDER", details={"position_side": raw_ps})
                ps = text
        cs = self._contract_size(symbol)
        qty = _to_float(request.get("qty"), None)
        if qty is None:
            lots_in = _to_float(request.get("lots"), None)
            if lots_in is not None:
                qty = lots_in * cs
        if qty is None or qty <= 0 or not math.isfinite(qty):
            raise ExchangeError("下单数量必须为正数（qty，base 币）", code="INVALID_QUANTITY", details={"qty": request.get("qty")})
        price: Optional[float] = None
        if order_type == "limit":
            raw_price = request.get("price", request.get("px"))
            p = _to_float(raw_price, None)
            if p is None or p <= 0 or not math.isfinite(p):
                raise ExchangeError("限价单必须提供大于 0 的价格", code="INVALID_PRICE", details={"price": raw_price})
            price = self._round_price(symbol, p)
            if price <= 0:
                raise ExchangeError("限价按最小价位取整后无效（价格为 0）", code="INVALID_PRICE", details={"price": raw_price})
        source = str(request.get("source") or "manual")
        reason = str(request.get("reason") or "")
        raw_client = request.get("client_order_id") or request.get("clOrdId") or request.get("clientOrderId")
        client_id = str(raw_client) if raw_client else new_id("cli")
        return {
            "symbol": symbol,
            "side": side,
            "order_type": order_type,
            "qty": round(float(qty), 10),
            "price": price,
            "reduce_only": bool(reduce_only),
            "position_side": ps,
            "source": source,
            "reason": reason,
            "client_order_id": client_id,
        }

    def _resolve_reduce_target(self, req: Dict[str, Any]) -> str:
        """校验 reduce_only 的持仓方向，返回目标持仓方向（long/short）。"""
        symbol = req["symbol"]
        side = req["side"]
        ps = req["position_side"]
        pos = self._positions.get(symbol)
        if ps is not None:
            target = ps
            expected_side = "sell" if target == "long" else "buy"
            if side != expected_side:
                raise ExchangeError(
                    f"当前没有可平的{'多头' if target == 'long' else '空头'}持仓（reduce_only 方向不符）",
                    code="NO_POSITION",
                    details={"symbol": symbol, "side": side, "position_side": target},
                )
        else:
            target = "long" if side == "sell" else "short"
        if pos is None or pos["qty"] <= 1e-12 or pos["side"] != target:
            raise ExchangeError(
                f"当前没有可平的{'多头' if target == 'long' else '空头'}持仓",
                code="NO_POSITION",
                details={"symbol": symbol, "side": side, "target_side": target},
            )
        return target

    def _next_order_id(self) -> str:
        self._order_seq += 1
        return f"paper_{self._order_seq:08d}"

    def _build_order(self, req: Dict[str, Any], now: int, order_id: str) -> Dict[str, Any]:
        cs = self._contract_size(req["symbol"])
        qty = req["qty"]
        return {
            "id": order_id,
            "client_order_id": req["client_order_id"],
            "symbol": req["symbol"],
            "side": req["side"],
            "order_type": req["order_type"],
            "qty": round(qty, 10),
            "lots": round(qty / cs, 8) if cs > 0 else qty,
            "price": req["price"],
            "filled_qty": 0.0,
            "avg_price": 0.0,
            "fee": 0.0,
            "status": "open",
            "reduce_only": bool(req["reduce_only"]),
            "position_side": req["position_side"] if req["reduce_only"] else None,
            "source": req["source"],
            "reason": req["reason"],
            "created_at": int(now),
            "updated_at": int(now),
            "simulated": True,
            "realized_pnl": 0.0,
        }

    def _check_funds_for_open(self, symbol: str, qty: float, fill_price: float, fee_rate: float) -> None:
        """开仓/挂单前的保证金校验（保证金 + 手续费 不得超过可用资金）。"""
        notional = qty * fill_price
        margin = notional / (self.leverage or 1.0)
        fee = notional * fee_rate
        available = self._available_now()
        if margin + fee > available + 1e-7:
            raise ExchangeError(
                f"可用保证金不足：需 {margin + fee:.2f} USDT，可用 {available:.2f} USDT",
                code="INSUFFICIENT_MARGIN",
                details={
                    "symbol": symbol,
                    "required_margin": round(margin, 8),
                    "estimated_fee": round(fee, 8),
                    "available": round(available, 8),
                },
            )

    def _apply_fill(self, order: Dict[str, Any], fill_price: float, qty: float, fee_rate: float, now: int) -> float:
        """把一笔成交应用到余额/持仓/订单；返回本笔成交量。调用方需持锁。"""
        symbol = order["symbol"]
        side = order["side"]
        requested = float(qty)
        if requested <= 0:
            return 0.0
        notional = fill_price * requested
        fee = round(notional * fee_rate, 10)
        realized = 0.0
        if order["reduce_only"]:
            pos = self._positions.get(symbol)
            target = order.get("position_side")
            if pos is None or pos["qty"] <= 1e-12 or pos["side"] != target:
                raise ExchangeError("当前没有可平持仓", code="NO_POSITION", details={"symbol": symbol, "position_side": target})
            fill_qty = min(requested, pos["qty"])
            if fill_qty <= 1e-12:
                raise ExchangeError("当前没有可平持仓", code="NO_POSITION", details={"symbol": symbol})
            entry = pos["entry_price"]
            if target == "long":
                realized = (fill_price - entry) * fill_qty
            else:
                realized = (entry - fill_price) * fill_qty
            self._balance = round(self._balance + realized - fee, 10)
            remaining = round(pos["qty"] - fill_qty, 10)
            if remaining <= 1e-10:
                self._positions.pop(symbol, None)
            else:
                pos["qty"] = remaining
        else:
            # 反向开仓保护（与 reduce_only 相对；由引擎先平仓）
            pos = self._positions.get(symbol)
            want_side = "long" if side == "buy" else "short"
            if pos is not None and pos["qty"] > 1e-12 and pos["side"] != want_side:
                raise ExchangeError(
                    "已有反向持仓，请先平仓",
                    code="OPPOSITE_POSITION",
                    details={"symbol": symbol, "position_side": pos["side"], "side": side},
                )
            self._check_funds_for_open(symbol, requested, fill_price, fee_rate)
            fill_qty = requested
            self._balance = round(self._balance - fee, 10)
            if pos is not None and pos["qty"] > 1e-12 and pos["side"] == want_side:
                new_qty = round(pos["qty"] + fill_qty, 10)
                new_entry = (pos["qty"] * pos["entry_price"] + fill_qty * fill_price) / new_qty
                pos["qty"] = new_qty
                pos["entry_price"] = round(new_entry, 10)
            else:
                self._positions[symbol] = {
                    "symbol": symbol,
                    "side": want_side,
                    "qty": round(fill_qty, 10),
                    "entry_price": fill_price,
                    "leverage": self.leverage,
                    "opened_at": int(now),
                }
        prev_filled = float(order.get("filled_qty") or 0.0)
        prev_avg = float(order.get("avg_price") or 0.0)
        new_filled = round(prev_filled + fill_qty, 10)
        if new_filled > 0:
            new_avg = (prev_avg * prev_filled + fill_price * fill_qty) / new_filled
        else:
            new_avg = fill_price
        order["filled_qty"] = new_filled
        order["avg_price"] = round(new_avg, 10)
        order["fee"] = round(float(order.get("fee") or 0.0) + fee, 10)
        order["realized_pnl"] = round(float(order.get("realized_pnl") or 0.0) + realized, 10)
        order["updated_at"] = int(now)
        return fill_qty

    def _remember_order(self, order: Dict[str, Any], is_open: bool) -> None:
        oid = order["id"]
        self._orders[oid] = order
        if is_open:
            self._open_orders[oid] = order
        else:
            self._open_orders.pop(oid, None)
        while len(self._orders) > _MAX_ORDERS_HISTORY:
            old_id, old_order = next(iter(self._orders.items()))
            if old_order.get("status") == "open":
                break
            self._orders.pop(old_id, None)
            self._open_orders.pop(old_id, None)

    def place_order(self, request: Dict[str, Any]) -> Dict[str, Any]:
        """下市价/限价单。市价与可立即成交的限价单当场成交；否则挂 open 等待 tick 触价。"""
        with self._lock:
            req = self._normalize_request(request)
            symbol = req["symbol"]
            # 防御：目录中非可交易品种（SPOT/FUTURES/反向永续）仅提供行情，禁止下单
            _meta = self._meta.get(symbol) or {}
            if _meta.get("tradable", True) is False:
                raise ExchangeError(
                    "该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）",
                    code="INSTRUMENT_NOT_TRADABLE",
                    details={"symbol": symbol, "inst_type": _meta.get("inst_type")},
                )
            side = req["side"]
            order_type = req["order_type"]
            now = int(self.server_time_ms())
            bid, ask = self._bid_ask(symbol)
            prec = self._precision(symbol)

            if req["reduce_only"]:
                target = self._resolve_reduce_target(req)
                pos = self._positions.get(symbol)
                assert pos is not None
                qty = round(min(req["qty"], pos["qty"]), 10)
                if qty <= 1e-12:
                    raise ExchangeError("当前没有可平持仓", code="NO_POSITION", details={"symbol": symbol})
                req["qty"] = qty
                req["position_side"] = target
            else:
                pos = self._positions.get(symbol)
                want_side = "long" if side == "buy" else "short"
                if pos is not None and pos["qty"] > 1e-12 and pos["side"] != want_side:
                    raise ExchangeError(
                        "已有反向持仓，请先平仓",
                        code="OPPOSITE_POSITION",
                        details={"symbol": symbol, "position_side": pos["side"], "side": side},
                    )

            order_id = self._next_order_id()
            order = self._build_order(req, now, order_id)
            limit_price = req["price"]

            # ---- 是否立即成交
            if order_type == "market":
                marketable = True
                slip = self.slippage_bps / 10000.0
                if side == "buy":
                    fill = self._round_price(symbol, ask * (1.0 + slip))
                else:
                    fill = self._round_price(symbol, bid * (1.0 - slip))
                if fill <= 0:
                    fill = self._round_price(symbol, ask if side == "buy" else bid)
                fee_rate = self.taker_fee_rate
            else:
                assert limit_price is not None
                if side == "buy":
                    marketable = ask <= limit_price + 1e-12
                    fill = ask if marketable else 0.0
                else:
                    marketable = bid >= limit_price - 1e-12
                    fill = bid if marketable else 0.0
                if marketable:
                    fill = self._round_price(symbol, fill)
                    if fill <= 0:
                        fill = limit_price
                fee_rate = self.taker_fee_rate if marketable else self.maker_fee_rate

            if marketable:
                self._apply_fill(order, fill, order["qty"], fee_rate, now)
                order["status"] = "filled" if order["filled_qty"] >= order["qty"] - 1e-10 else "open"
                self._remember_order(order, is_open=(order["status"] == "open"))
                self._log(
                    "info",
                    "Paper 订单成交",
                    {
                        "order_id": order["id"],
                        "symbol": symbol,
                        "side": side,
                        "qty": order["qty"],
                        "avg_price": order["avg_price"],
                        "fee": order["fee"],
                        "reduce_only": order["reduce_only"],
                    },
                    category="orders",
                )
            else:
                # 挂单：不冻结保证金/余额；仅校验当前可用资金足够（非 reduce_only）
                if not req["reduce_only"]:
                    self._check_funds_for_open(symbol, order["qty"], float(limit_price or 0.0), self.maker_fee_rate)
                order["status"] = "open"
                self._remember_order(order, is_open=True)
                self._log(
                    "info",
                    "Paper 限价单已挂出",
                    {"order_id": order["id"], "symbol": symbol, "side": side, "price": limit_price, "qty": order["qty"]},
                    category="orders",
                )
            return dict(order)

    def _process_open_orders(self, symbol: str, now: int) -> None:
        """tick 中检查挂单是否触价；成交/撤单都会更新 get_order/get_open_orders 可见状态。"""
        if not self._open_orders:
            return
        bid, ask = self._bid_ask(symbol)
        for oid, order in list(self._open_orders.items()):
            if order["symbol"] != symbol:
                continue
            is_buy = order["side"] == "buy"
            limit_price = float(order["price"])
            if is_buy:
                trigger = ask <= limit_price + 1e-12
                fill = min(limit_price, ask)
            else:
                trigger = bid >= limit_price - 1e-12
                fill = max(limit_price, bid)
            if not trigger:
                continue
            fill = self._round_price(symbol, fill)
            if fill <= 0:
                fill = limit_price
            if order["reduce_only"]:
                pos = self._positions.get(symbol)
                target = order.get("position_side")
                if pos is None or pos["qty"] <= 1e-12 or pos["side"] != target:
                    order["status"] = "canceled"
                    order["cancel_reason"] = "NO_POSITION"
                    order["updated_at"] = int(now)
                    self._open_orders.pop(oid, None)
                    self._log("warning", "reduce_only 挂单因无对应持仓已撤销", {"order_id": oid, "symbol": symbol}, category="orders")
                    continue
                remaining = round(order["qty"] - order["filled_qty"], 10)
                fill_qty = min(remaining, pos["qty"])
                if fill_qty <= 1e-12:
                    order["status"] = "canceled"
                    order["cancel_reason"] = "NO_POSITION"
                    order["updated_at"] = int(now)
                    self._open_orders.pop(oid, None)
                    continue
                try:
                    self._apply_fill(order, fill, fill_qty, self.maker_fee_rate, now)
                except ExchangeError:
                    order["status"] = "canceled"
                    order["cancel_reason"] = "NO_POSITION"
                    order["updated_at"] = int(now)
                    self._open_orders.pop(oid, None)
                    continue
                remaining = round(order["qty"] - order["filled_qty"], 10)
                if remaining <= 1e-10:
                    order["status"] = "filled"
                    self._open_orders.pop(oid, None)
                else:
                    # 持仓不足以覆盖剩余挂单量：已成交部分保留，剩余撤销
                    order["status"] = "canceled"
                    order["cancel_reason"] = "NO_POSITION"
                    self._open_orders.pop(oid, None)
                self._log(
                    "info",
                    "Paper reduce_only 限价单成交",
                    {"order_id": oid, "symbol": symbol, "filled_qty": order["filled_qty"], "avg_price": order["avg_price"]},
                    category="orders",
                )
                continue
            # 非 reduce_only 挂单：若期间出现反向持仓则撤销；资金不足则撤销
            pos = self._positions.get(symbol)
            want_side = "long" if is_buy else "short"
            if pos is not None and pos["qty"] > 1e-12 and pos["side"] != want_side:
                order["status"] = "canceled"
                order["cancel_reason"] = "OPPOSITE_POSITION"
                order["updated_at"] = int(now)
                self._open_orders.pop(oid, None)
                self._log("warning", "挂单因出现反向持仓已撤销", {"order_id": oid, "symbol": symbol}, category="orders")
                continue
            try:
                self._apply_fill(order, fill, order["qty"], self.maker_fee_rate, now)
            except ExchangeError as exc:
                if exc.code == "INSUFFICIENT_MARGIN":
                    order["status"] = "canceled"
                    order["cancel_reason"] = "INSUFFICIENT_MARGIN"
                    order["updated_at"] = int(now)
                    self._open_orders.pop(oid, None)
                    self._log("warning", "挂单因可用保证金不足已撤销", {"order_id": oid, "symbol": symbol}, category="orders")
                    continue
                raise
            order["status"] = "filled" if order["filled_qty"] >= order["qty"] - 1e-10 else "open"
            if order["status"] != "open":
                self._open_orders.pop(oid, None)
            self._log(
                "info",
                "Paper 限价单成交",
                {"order_id": oid, "symbol": symbol, "qty": order["qty"], "avg_price": order["avg_price"], "fee": order["fee"]},
                category="orders",
            )

    def cancel_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            oid = str(order_id) if order_id is not None else ""
            if not oid:
                raise ExchangeError("缺少订单号", code="INVALID_ORDER")
            order: Optional[Dict[str, Any]] = self._open_orders.get(oid)
            if order is None:
                for candidate in self._open_orders.values():
                    if candidate.get("client_order_id") == oid:
                        order = candidate
                        break
            if order is None:
                hist = self._find_order(oid)
                if hist is not None and hist.get("status") in ("filled", "canceled", "rejected"):
                    raise ExchangeError(
                        f"订单已处于终态（{hist.get('status')}），无法撤单",
                        code="ORDER_NOT_CANCELABLE",
                        details={"order_id": hist.get("id"), "status": hist.get("status")},
                    )
                raise ExchangeError(f"未找到委托: {oid}", code="ORDER_NOT_FOUND", details={"order_id": oid})
            if symbol and order["symbol"] != symbol:
                raise ExchangeError(
                    "订单不属于指定交易对", code="ORDER_NOT_FOUND", details={"order_id": order["id"], "symbol": symbol}
                )
            now = int(self.server_time_ms())
            order["status"] = "canceled"
            order["updated_at"] = now
            self._open_orders.pop(order["id"], None)
            self._log("info", "Paper 订单已撤销", {"order_id": order["id"], "symbol": order["symbol"]}, category="orders")
            return dict(order)

    def _find_order(self, order_id: str) -> Optional[Dict[str, Any]]:
        order = self._orders.get(order_id)
        if order is not None:
            return order
        for candidate in reversed(list(self._orders.values())):
            if candidate.get("client_order_id") == order_id:
                return candidate
        return None

    def get_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            oid = str(order_id) if order_id is not None else ""
            order = self._find_order(oid)
            if order is None:
                raise ExchangeError(f"未找到委托: {oid}", code="ORDER_NOT_FOUND", details={"order_id": oid})
            if symbol and order["symbol"] != symbol:
                raise ExchangeError(
                    "订单不属于指定交易对", code="ORDER_NOT_FOUND", details={"order_id": order["id"], "symbol": symbol}
                )
            return dict(order)

    def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if symbol is not None and symbol not in self._meta:
                return []
            return [dict(order) for order in self._open_orders.values() if symbol is None or order["symbol"] == symbol]

    def get_recent_orders(self, limit: int = 50, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        """可选扩展：最近订单（新→旧），用于实盘引擎的 recent_orders 缓存。"""
        with self._lock:
            try:
                lim = int(limit)
            except (TypeError, ValueError):
                lim = 50
            if lim <= 0:
                return []
            orders = [o for o in self._orders.values() if symbol is None or o["symbol"] == symbol]
            return [dict(o) for o in list(reversed(orders))[:lim]]

    # ================================================================ 元信息
    def health(self) -> Dict[str, Any]:
        with self._lock:
            out = super().health()
            out.update(
                {
                    "clock_mode": "simulated",
                    "server_time_ms": int(self.server_time_ms()),
                    "time_scale": self.time_scale,
                    "tick_interval_ms": self.tick_interval_ms,
                    "tick_count": self._tick_count,
                    "tick_thread_alive": bool(self._thread is not None and self._thread.is_alive()),
                    "open_orders": len(self._open_orders),
                    "positions": len(self._positions),
                    "symbols": len(self._symbol_order),
                    "cached_series": len(self._klines),
                }
            )
            return out
