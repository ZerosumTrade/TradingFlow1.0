# -*- coding: utf-8 -*-
"""TradingFlow 交易所适配器示例模板（可运行，不会自动加载）。

用途
====
把本文件复制到运行数据目录的 ``plugins/exchanges/`` 下并重启（或等注册表下一次
扫描）即可被识别为外部交易所适配器。**本文件放在 ``examples/`` 中不会自动加载。**

    <data_dir>/plugins/exchanges/template_exchange.py

其中 ``<data_dir>`` 在源码运行时是 ``var/``，绿色版是 ``<app>/data``，安装版是
``%LOCALAPPDATA%\\TradingFlow``。复制后，把 ``exchanges.json`` 的
``adapters.template`` 配置块加上、并在界面上选择它（或把 ``live.adapter`` 改为
``"template"``）即可试用。独立演示建议在 ``data_sources`` 中继续使用 synthetic。

设计要点（写真实交易所适配器时请逐条对照）
============================================
1. 继承 ``tradingflow.adapters.base.ExchangeAdapter``，设置唯一 ``adapter_id``。
   建议同时设置 ``display_name`` / ``environment`` / ``is_simulated`` /
   ``is_real_money``；真实资金适配器必须 ``is_real_money=True``（实盘总开关会
   额外要求环境变量闸门）。
2. TradingFlow 内部 **qty 一律是基础币数量**；OKX 等「张」计价交易所只在适配器内部
   用 ``contract_size`` / ``ctVal`` 换算。``lots`` 只是界面手数：
   ``qty = lots × symbol.contract_size``。
3. 时间统一为 UTC 毫秒；K 线按时间升序；订单/持仓/账户字段见
   ``docs/contracts.md`` 与 ``docs/03-extension-interfaces.md``。
4. 任何失败都抛 ``ExchangeError`` 子类（``ExchangeAuthError`` /
   ``ExchangeRateLimitError`` / ``ExchangeConnectionError`` / ...）；异常信息里
   **绝不能** 出现 API Key / Secret / Passphrase。
5. ``place_order`` 不要自动重试（尤其市价单）；下单结果不明确时让上层显示错误，
   由用户确认后再处理，避免重复成交。
6. 适配器方法会被后台刷新线程与 HTTP 线程并发调用，共享状态需加锁（本例用
   ``threading.RLock``）。
7. 不要在模块导入时做网络请求、写文件或读凭证；把初始化放到 ``connect()``。
8. 真实交易所：资金费率、持仓模式（net / long_short）、只减仓（reduceOnly）、
   最小下单量、价格/数量精度、限频都要按官方文档逐项处理并写离线测试。

本模板是一个"内存模拟所"：用 ``tradingflow.synthetic`` 生成确定性的演示行情，
自己维护余额 / 持仓 / 订单，**不联网、不接真实资金**。它足以在 UI 里完成
"开多 → 持仓 → 平多 → 撤单" 的完整流程，也可作为 ``tests`` 的对照实现。

免责声明：模板与合成行情仅用于演示和学习，不构成投资建议；接入真实交易所前
请阅读 ``RISK_DISCLOSURE.md``。
"""
from __future__ import annotations

import itertools
import math
import threading
from typing import Any, Dict, List, Optional

from tradingflow.adapters.base import ExchangeAdapter, ExchangeError
from tradingflow.synthetic import generate_for_symbol
from tradingflow.timeframes import TF_MS
from tradingflow.utils import now_ms, round_to_step

# 订单 id 计数器（进程内唯一即可；真实交易所应使用交易所返回的 ordId）
_ORDER_SEQ = itertools.count(1)


class TemplateExchange(ExchangeAdapter):
    """最小可运行的示例交易所适配器（模拟资金、模拟撮合，不联网）。"""

    # ---- 注册表通过类属性识别插件；adapter_id 不能是 paper / okx 等内置 id ----
    adapter_id = "template"
    display_name = "Template 示例模拟所"
    environment = "simulated"
    is_simulated = True
    is_real_money = False
    supports_websocket = False

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        logger: Any = None,
        **kwargs: Any,  # 兼容注册表未来传入的额外关键字参数
    ) -> None:
        super().__init__(config or {}, symbols or [], logger)
        cfg = dict(config or {})
        self.initial_balance = float(cfg.get("initial_balance", 50000.0))
        self.leverage_default = float(cfg.get("leverage", 5.0))
        self.taker_fee_rate = float(cfg.get("taker_fee_rate", 0.0005))
        self.slippage_bps = float(cfg.get("slippage_bps", 1.0))
        self.spread_bps = float(cfg.get("spread_bps", 2.0))
        self.seed = int(cfg.get("seed", 20261224))

        self._lock = threading.RLock()
        self._connected = False
        self._started_at = 0
        self._balance = self.initial_balance
        self._positions: Dict[str, Dict[str, Any]] = {}   # symbol -> 持仓
        self._orders: Dict[str, Dict[str, Any]] = {}      # order_id -> 订单
        self._order_symbols: Dict[str, str] = {}          # order_id -> symbol
        self._symbol_map: Dict[str, Dict[str, Any]] = {
            str(row.get("symbol")): row for row in self.symbols if row.get("symbol")
        }

    # ------------------------------------------------------------------ 生命周期
    def connect(self) -> None:
        """校验配置并重置模拟账户（每次 connect 都是全新模拟会话）。"""
        if not self._symbol_map:
            raise ExchangeError("Template 适配器没有可用标的，请检查 symbols.json", "NO_SYMBOLS")
        if self.initial_balance <= 0:
            raise ExchangeError("initial_balance 必须大于 0", "INVALID_CONFIG")
        with self._lock:
            self._connected = True
            self._started_at = now_ms()
            self._balance = self.initial_balance
            self._positions.clear()
            self._orders.clear()
            self._order_symbols.clear()
        self._log("info", "Template 示例模拟所已连接（模拟资金，不联网）")

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False
        self._log("info", "Template 示例模拟所已断开")

    def _require_connected(self) -> None:
        if not self._connected:
            raise ExchangeError("Template 示例模拟所未连接", "NOT_CONNECTED")

    # ------------------------------------------------------------------ 工具函数
    def _log(self, level: str, message: str, data: Optional[dict] = None) -> None:
        """使用宿主注入的 logger（``StructuredLogger``）；不记录任何凭证。"""
        if self.logger is None:
            return
        try:
            fn = getattr(self.logger, level, None)
            if callable(fn):
                fn("market", message, data or {})
        except Exception:
            # 日志失败绝不影响交易主流程
            pass

    def _meta(self, symbol: str) -> Dict[str, Any]:
        meta = self._symbol_map.get(symbol)
        if meta is None:
            raise ExchangeError(f"未知标的：{symbol}", "UNKNOWN_SYMBOL")
        return meta

    def _step(self, meta: Dict[str, Any], field: str, default: float) -> float:
        try:
            value = float(meta.get(field, default))
        except (TypeError, ValueError):
            value = float(default)
        return value if value > 0 else float(default)

    def _price_step(self, meta: Dict[str, Any]) -> float:
        # symbols.json 有 price_precision；没有时按 reference_price 量级取一个合理步长
        try:
            precision = int(meta.get("price_precision", 2))
        except (TypeError, ValueError):
            precision = 2
        return 10.0 ** (-max(0, precision))

    def _snapshot_price(self, symbol: str, timeframe: str = "1m") -> float:
        """当前模拟价格 = 最近一根 1m 合成 K 线的收盘价（随当前时间推进）。"""
        meta = self._meta(symbol)
        bars = generate_for_symbol(
            self.symbols,
            symbol,
            timeframe,
            2,
            seed=self.seed,
            end_time=now_ms(),
        )
        price = float(bars[-1]["close"]) if bars else float(meta.get("reference_price", 100.0))
        return price if price > 0 else float(meta.get("reference_price", 100.0))

    def _bid_ask(self, symbol: str) -> tuple:
        price = self._snapshot_price(symbol)
        half = price * self.spread_bps / 20000.0
        return round(price - half, 8), round(price + half, 8)

    def _contract_size(self, meta: Dict[str, Any]) -> float:
        try:
            cs = float(meta.get("contract_size", 1.0))
        except (TypeError, ValueError):
            cs = 1.0
        return cs if cs > 0 else 1.0

    def _make_order(
        self,
        *,
        symbol: str,
        side: str,
        order_type: str,
        qty: float,
        price: Optional[float],
        reduce_only: bool,
        position_side: Optional[str],
        source: str,
        reason: str,
        status: str,
        filled_qty: float = 0.0,
        avg_price: float = 0.0,
        fee: float = 0.0,
        client_order_id: Optional[str] = None,
        created_at: Optional[int] = None,
        updated_at: Optional[int] = None,
    ) -> Dict[str, Any]:
        ts = now_ms()
        oid = "tpl_%06d" % next(_ORDER_SEQ)
        meta = self._meta(symbol)
        order = {
            "id": oid,
            "client_order_id": client_order_id or "",
            "symbol": symbol,
            "side": side,
            "order_type": order_type,
            "qty": qty,
            "lots": qty / self._contract_size(meta),
            "price": price,
            "filled_qty": filled_qty,
            "avg_price": avg_price,
            "fee": fee,
            "status": status,
            "reduce_only": bool(reduce_only),
            "position_side": position_side,
            "source": source or "manual",
            "reason": reason or "",
            "created_at": created_at or ts,
            "updated_at": updated_at or ts,
            "simulated": True,
        }
        self._orders[oid] = order
        self._order_symbols[oid] = symbol
        return dict(order)

    # ------------------------------------------------------------------ 行情
    def get_ticker(self, symbol: str) -> Dict[str, Any]:
        meta = self._meta(symbol)
        bid, ask = self._bid_ask(symbol)
        price = round((bid + ask) / 2.0, 8)
        ref = float(meta.get("reference_price", price) or price)
        # 24h 涨跌：用 1h K 线往前 24 根粗略估算（演示用）
        try:
            hourly = generate_for_symbol(
                self.symbols, symbol, "1h", 26, seed=self.seed, end_time=now_ms()
            )
            base = float(hourly[0]["close"]) if hourly else ref
            high = max(float(b["high"]) for b in hourly) if hourly else price
            low = min(float(b["low"]) for b in hourly) if hourly else price
            vol = sum(float(b["volume"]) for b in hourly) if hourly else 0.0
        except Exception:
            base, high, low, vol = ref, price, price, 0.0
        change = (price / base - 1.0) * 100.0 if base > 0 else 0.0
        return {
            "symbol": symbol,
            "price": price,
            "bid": bid,
            "ask": ask,
            "change_pct_24h": round(change, 4),
            "high_24h": high,
            "low_24h": low,
            "volume_24h": round(vol, 2),
            "ts": now_ms(),
            "simulated": True,
        }

    def get_tickers(self, symbols: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
        wanted = list(symbols) if symbols else list(self._symbol_map.keys())
        return {symbol: self.get_ticker(symbol) for symbol in wanted}

    def get_klines(self, symbol: str, timeframe: str, limit: int = 300) -> List[Dict[str, Any]]:
        self._require_connected()
        self._meta(symbol)
        if timeframe not in TF_MS:
            raise ExchangeError(f"不支持的周期：{timeframe}", "INVALID_TIMEFRAME")
        limit = max(1, min(int(limit), 1000))
        return generate_for_symbol(
            self.symbols, symbol, timeframe, limit, seed=self.seed, end_time=now_ms()
        )

    def get_orderbook(self, symbol: str, depth: int = 10) -> Dict[str, Any]:
        self._require_connected()
        meta = self._meta(symbol)
        depth = max(1, min(int(depth), 50))
        bid, ask = self._bid_ask(symbol)
        step = self._price_step(meta)
        base_size = max(0.01, float(meta.get("base_volume", 1000.0)) / 5000.0)
        asks, bids = [], []
        for i in range(depth):
            ask_px = round(ask + step * i, 8)
            bid_px = round(max(step, bid - step * i), 8)
            # 用轻微确定性变化模拟深度分布
            asks.append({"price": ask_px, "size": round(base_size * (1.0 + 0.35 * (i % 3)), 4)})
            bids.append({"price": bid_px, "size": round(base_size * (1.0 + 0.25 * (i % 4)), 4)})
        return {"symbol": symbol, "asks": asks, "bids": bids, "ts": now_ms(), "simulated": True}

    def get_recent_trades(self, symbol: str, limit: int = 50) -> List[Dict[str, Any]]:
        self._require_connected()
        self._meta(symbol)
        limit = max(1, min(int(limit), 100))
        bid, ask = self._bid_ask(symbol)
        ts = now_ms()
        out = []
        for i in range(limit):
            mid = (bid + ask) / 2.0
            px = round(mid * (1.0 + 0.0002 * math.sin(i * 1.7)), 8)
            out.append(
                {
                    "id": "tpl-tr-%d-%d" % (ts, i),
                    "symbol": symbol,
                    "price": px,
                    "size": round(0.01 + 0.02 * (i % 5), 4),
                    "side": "buy" if i % 2 == 0 else "sell",
                    "ts": ts - i * 350,
                }
            )
        return out

    # ------------------------------------------------------------------ 账户与持仓
    def _equity_locked(self) -> float:
        """计算 (balance, unrealized, margin_used, equity)；调用方需持锁。"""
        unrealized = 0.0
        margin = 0.0
        for symbol, pos in self._positions.items():
            price = self._snapshot_price(symbol)
            qty = float(pos["qty"])
            entry = float(pos["entry_price"])
            if pos["side"] == "long":
                unrealized += (price - entry) * qty
            else:
                unrealized += (entry - price) * qty
            margin += qty * entry / max(1e-9, float(pos["leverage"]))
        equity = self._balance + unrealized
        return unrealized, margin, equity

    def get_balance(self) -> Dict[str, Any]:
        self._require_connected()
        with self._lock:
            unrealized, margin, equity = self._equity_locked()
            return {
                "balance": round(self._balance, 8),
                "equity": round(equity, 8),
                "available": round(equity - margin, 8),
                "margin_used": round(margin, 8),
                "unrealized_pnl": round(unrealized, 8),
                "currency": "USDT",
                "leverage": self.leverage_default,
                "simulated": True,
            }

    def get_positions(self) -> List[Dict[str, Any]]:
        self._require_connected()
        with self._lock:
            out: List[Dict[str, Any]] = []
            for symbol, pos in self._positions.items():
                meta = self._meta(symbol)
                qty = float(pos["qty"])
                if qty <= 0:
                    continue
                price = self._snapshot_price(symbol)
                entry = float(pos["entry_price"])
                lev = float(pos["leverage"])
                upnl = (price - entry) * qty if pos["side"] == "long" else (entry - price) * qty
                margin = qty * entry / max(1e-9, lev)
                pct = (upnl / margin * 100.0) if margin > 0 else 0.0
                # 示例简化：不计算真实强平价，返回 0 表示未提供（UI 只展示数值）
                out.append(
                    {
                        "symbol": symbol,
                        "side": pos["side"],
                        "qty": round(qty, 10),
                        "lots": qty / self._contract_size(meta),
                        "entry_price": entry,
                        "mark_price": price,
                        "unrealized_pnl": round(upnl, 8),
                        "unrealized_pnl_pct": round(pct, 4),
                        "leverage": lev,
                        "margin": round(margin, 8),
                        "opened_at": pos["opened_at"],
                        "liquidation_price": 0.0,
                        "simulated": True,
                    }
                )
            return out

    # ------------------------------------------------------------------ 订单
    def _validate_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(request, dict):
            raise ExchangeError("下单参数必须是对象", "INVALID_REQUEST")
        symbol = str(request.get("symbol") or "")
        meta = self._meta(symbol)
        side = str(request.get("side") or "").lower()
        if side not in ("buy", "sell"):
            raise ExchangeError("side 必须是 buy 或 sell", "INVALID_ORDER")
        order_type = str(request.get("order_type") or "market").lower()
        if order_type not in ("market", "limit"):
            raise ExchangeError("order_type 必须是 market 或 limit", "INVALID_ORDER")
        try:
            qty = float(request.get("qty") or 0.0)
        except (TypeError, ValueError):
            raise ExchangeError("qty 必须是正数", "INVALID_QUANTITY")
        if not math.isfinite(qty) or qty <= 0:
            raise ExchangeError("qty 必须大于 0", "INVALID_QUANTITY")
        price = request.get("price")
        if order_type == "limit":
            try:
                price = float(price)
            except (TypeError, ValueError):
                raise ExchangeError("限价单必须提供正数 price", "INVALID_PRICE")
            if not math.isfinite(price) or price <= 0:
                raise ExchangeError("限价单价格必须大于 0", "INVALID_PRICE")
            step = self._price_step(meta)
            price = round_to_step(price, step, mode="nearest")
        else:
            price = None
        return {
            "symbol": symbol,
            "side": side,
            "order_type": order_type,
            "qty": qty,
            "price": price,
            "reduce_only": bool(request.get("reduce_only")),
            "position_side": request.get("position_side"),
            "source": str(request.get("source") or "manual"),
            "reason": str(request.get("reason") or ""),
            "client_order_id": str(request.get("client_order_id") or "")[:32],
        }

    def _fill(self, symbol: str, side: str, qty: float, ref_price: float, reduce_only: bool) -> tuple:
        """模拟成交；返回 (fill_price, fee, position_side_to_close, closed_pnl)。调用方持锁。"""
        slip = ref_price * self.slippage_bps / 10000.0
        fill_price = ref_price + slip if side == "buy" else ref_price - slip
        fill_price = max(fill_price, 0.00000001)
        fee = qty * fill_price * self.taker_fee_rate
        closed_pnl = 0.0
        pos = self._positions.get(symbol)
        close_side: Optional[str] = None

        if reduce_only:
            if pos is None:
                raise ExchangeError("当前没有可平持仓", "NO_POSITION")
            close_side = pos["side"]
            want = "sell" if pos["side"] == "long" else "buy"
            if side != want:
                raise ExchangeError("平仓方向与持仓方向不匹配", "INVALID_REDUCE_ONLY")
            close_qty = min(qty, float(pos["qty"]))
            entry = float(pos["entry_price"])
            if pos["side"] == "long":
                closed_pnl = (fill_price - entry) * close_qty
            else:
                closed_pnl = (entry - fill_price) * close_qty
            remaining = float(pos["qty"]) - close_qty
            if remaining <= 1e-12:
                self._positions.pop(symbol, None)
            else:
                pos["qty"] = remaining
            self._balance += closed_pnl - fee
            return fill_price, fee, close_side, closed_pnl

        # 开仓 / 加仓：与现有持仓反向则拒绝（由上层先平仓）
        if pos is not None:
            pos_side = "long" if pos["side"] == "long" else "short"
            want_side = "long" if side == "buy" else "short"
            if pos_side != want_side:
                raise ExchangeError("已有反向持仓，请先平仓", "OPPOSITE_POSITION")
            # 同向加仓：加权均价
            old_qty = float(pos["qty"])
            old_entry = float(pos["entry_price"])
            new_qty = old_qty + qty
            pos["entry_price"] = (old_entry * old_qty + fill_price * qty) / new_qty
            pos["qty"] = new_qty
            pos["updated_at"] = now_ms()
            self._balance -= fee
            return fill_price, fee, None, 0.0

        # 保证金检查：名义价值 / 杠杆 不得超过可用权益
        equity = self._balance
        margin = qty * fill_price / max(1e-9, self.leverage_default)
        if margin > equity:
            raise ExchangeError("可用保证金不足", "INSUFFICIENT_MARGIN")
        self._positions[symbol] = {
            "side": "long" if side == "buy" else "short",
            "qty": qty,
            "entry_price": fill_price,
            "leverage": self.leverage_default,
            "opened_at": now_ms(),
            "updated_at": now_ms(),
        }
        self._balance -= fee
        return fill_price, fee, None, 0.0

    def place_order(self, request: Dict[str, Any]) -> Dict[str, Any]:
        self._require_connected()
        req = self._validate_request(request)
        with self._lock:
            symbol = req["symbol"]
            meta = self._meta(symbol)
            bid, ask = self._bid_ask(symbol)
            if req["order_type"] == "market":
                ref = ask if req["side"] == "buy" else bid
                fill_price, fee, pos_side, _pnl = self._fill(
                    symbol, req["side"], req["qty"], ref, req["reduce_only"]
                )
                order = self._make_order(
                    symbol=symbol,
                    side=req["side"],
                    order_type="market",
                    qty=req["qty"],
                    price=None,
                    reduce_only=req["reduce_only"],
                    position_side=req["position_side"] or pos_side,
                    source=req["source"],
                    reason=req["reason"],
                    status="filled",
                    filled_qty=req["qty"],
                    avg_price=round(fill_price, 8),
                    fee=round(fee, 8),
                    client_order_id=req["client_order_id"],
                )
                self._log(
                    "info",
                    "Template 模拟成交",
                    {
                        "order_id": order["id"],
                        "symbol": symbol,
                        "side": req["side"],
                        "qty": req["qty"],
                        "price": order["avg_price"],
                        "reduce_only": req["reduce_only"],
                    },
                )
                return order

            # 限价单：能立即成交则成交，否则挂单等待撤销（模板不模拟后续撮合）
            price = float(req["price"])
            marketable = (req["side"] == "buy" and price >= ask) or (
                req["side"] == "sell" and price <= bid
            )
            if marketable:
                ref = ask if req["side"] == "buy" else bid
                fill_price, fee, pos_side, _pnl = self._fill(
                    symbol, req["side"], req["qty"], ref, req["reduce_only"]
                )
                # 限价单成交价不劣于限价：买单取 min(ask, price)，卖单取 max(bid, price)
                # 这里为演示简单，直接使用对手价成交（已带滑点）。
                return self._make_order(
                    symbol=symbol,
                    side=req["side"],
                    order_type="limit",
                    qty=req["qty"],
                    price=price,
                    reduce_only=req["reduce_only"],
                    position_side=req["position_side"] or pos_side,
                    source=req["source"],
                    reason=req["reason"],
                    status="filled",
                    filled_qty=req["qty"],
                    avg_price=round(fill_price, 8),
                    fee=round(fee, 8),
                    client_order_id=req["client_order_id"],
                )
            # 不可立即成交：只是记录，不冻结保证金（与 Paper 的简化约定一致）
            return self._make_order(
                symbol=symbol,
                side=req["side"],
                order_type="limit",
                qty=req["qty"],
                price=price,
                reduce_only=req["reduce_only"],
                position_side=req["position_side"],
                source=req["source"],
                reason=req["reason"],
                status="open",
                client_order_id=req["client_order_id"],
            )

    def cancel_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        self._require_connected()
        oid = str(order_id or "")
        with self._lock:
            order = self._orders.get(oid)
            if order is None:
                raise ExchangeError("订单不存在", "ORDER_NOT_FOUND", {"order_id": oid})
            if symbol and order["symbol"] != symbol:
                raise ExchangeError("订单与标的不匹配", "ORDER_NOT_FOUND", {"order_id": oid})
            if order["status"] == "open":
                order["status"] = "canceled"
                order["updated_at"] = now_ms()
            elif order["status"] == "canceled":
                # 幂等：已撤销再撤一次直接返回终态
                pass
            else:
                raise ExchangeError("订单已成交，无法撤销", "ORDER_NOT_CANCELABLE", {"order_id": oid})
            return dict(order)

    def get_order(self, order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        self._require_connected()
        order = self._orders.get(str(order_id or ""))
        if order is None:
            raise ExchangeError("订单不存在", "ORDER_NOT_FOUND", {"order_id": str(order_id)})
        if symbol and order["symbol"] != symbol:
            raise ExchangeError("订单与标的不匹配", "ORDER_NOT_FOUND", {"order_id": str(order_id)})
        return dict(order)

    def get_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_connected()
        with self._lock:
            return [
                dict(o)
                for o in self._orders.values()
                if o["status"] == "open" and (symbol is None or o["symbol"] == symbol)
            ]

    def get_recent_orders(self, limit: int = 50) -> List[Dict[str, Any]]:
        """可选扩展：按创建时间倒序返回最近的订单（LiveEngine 若支持会使用）。"""
        self._require_connected()
        with self._lock:
            rows = sorted(self._orders.values(), key=lambda o: o["created_at"], reverse=True)
            return [dict(o) for o in rows[: max(1, int(limit))]]

    # ------------------------------------------------------------------ 元信息
    def server_time_ms(self) -> int:
        return now_ms()

    def health(self) -> Dict[str, Any]:
        info = super().health()
        info["simulated"] = True
        info["note"] = "示例模板：模拟资金与行情，不联网"
        return info


# 兼容更直观的命名；注册表按模块内定义的 ExchangeAdapter 子类扫描，不依赖类名。
TemplateExchangeAdapter = TemplateExchange
