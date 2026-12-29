"""AppController 的市场行情 / 快照 / 标的领域 mixin。

覆盖：标的列表与全量目录按需激活、回测合成盘口 / 逐笔 / 缩略图、收藏。
从 ``controller.py`` 拆出；``ControllerMarketMixin`` 不定义 ``__init__``，也不反向 import
controller 模块。它只使用宿主（AppController）在 ``__init__`` 中初始化的状态以及
controller / ControllerKlinesMixin 提供的方法（如 ``_load_klines``、``_create_data_source``）。
"""
from __future__ import annotations

import copy
import time
from typing import Any, Dict, List, Optional

from ..contracts.strategy import parse_int_arg as _int_arg
from ..live.depth import synthetic_orderbook, synthetic_trades
from ..live.errors import LiveError
from ..timeframes import is_valid_timeframe
from ..utils import now_ms
from .controller_helpers import _clean_klines

SPARKLINE_LIMIT = 40
SPARKLINE_TTL_SEC = 2.0


class ControllerMarketMixin:
    """市场行情 / 快照 / 标的目录 / 收藏（混入 AppController）。"""

    # ------------------------------------------------------------------ 标的列表 / 全量目录 / 按需激活
    def get_symbols(self) -> Dict[str, Any]:
        return {"symbols": copy.deepcopy(self.symbols), "count": len(self.symbols)}

    # ------------------------------------------------------------------ 全量标的目录 / 按需激活
    def list_instruments(self, filters: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Dict[str, Any]:
        """返回全量 OKX 目录（可按 search / inst_type / tradable / quote / limit / offset 筛选）。"""
        f: Dict[str, Any] = {}
        if isinstance(filters, dict):
            f.update(filters)
        f.update(kwargs)
        search = f.get("search")
        if search in (None, ""):
            search = f.get("q") or f.get("query")
        inst_type = f.get("inst_type") or f.get("type") or f.get("instType") or f.get("instType".lower())
        tradable_raw = f.get("tradable")
        tradable: Optional[bool] = None
        if isinstance(tradable_raw, bool):
            tradable = tradable_raw
        elif isinstance(tradable_raw, str) and tradable_raw.strip().lower() in ("1", "true", "yes", "on"):
            tradable = True
        elif isinstance(tradable_raw, str) and tradable_raw.strip().lower() in ("0", "false", "no", "off"):
            tradable = False
        quote = f.get("quote")
        offset = f.get("offset", 0)
        limit = f.get("limit")
        if limit in ("", None):
            limit = None
        try:
            result = self.catalog.list(
                search=str(search).strip() if search not in (None, "") else None,
                inst_type=str(inst_type).strip() if inst_type not in (None, "") else None,
                tradable=tradable,
                quote=str(quote).strip() if quote not in (None, "") else None,
                offset=offset if offset not in (None, "") else 0,
                limit=limit,
            )
        except Exception as exc:
            self._log_throttled("list_instruments", "读取标的目录失败", {"error": str(exc)})
            raise LiveError("读取标的目录失败：%s" % type(exc).__name__, "CATALOG_UNAVAILABLE", 500)
        result["ok"] = True
        return result

    def activate_symbol(self, symbol: Any) -> Dict[str, Any]:
        """把目录中的某标的按需激活到 active 列表（核心 6 个不受影响），并持久化到 runtime_state。

        * 已激活：``activated=False`` 返回现有 meta。
        * live 且有引擎：同步 engine/adapter（Paper 合成任意目录标的；OKX 注册 meta）并尽快刷新 ticker。
        * 非可交易品种（SPOT/FUTURES/反向永续）可激活用于行情，但下单会被拒绝（INSTRUMENT_NOT_TRADABLE）。
        """
        if isinstance(symbol, dict):
            symbol = symbol.get("symbol")
        sym = str(symbol or "").strip()
        if not sym:
            raise LiveError("缺少 symbol 参数", "INVALID_ARGUMENT", 400)
        with self._catalog_lock:
            existing = self.symbol_map.get(sym)
            if existing is not None:
                return {
                    "symbol": sym,
                    "meta": copy.deepcopy(existing),
                    "activated": False,
                    "active_count": len(self.symbol_list),
                    "tradable": bool(existing.get("tradable", True)),
                }
            row = self.catalog_map.get(sym) or self.catalog.get(sym)
            if row is None:
                raise LiveError("标的目录中不存在该品种：%s" % sym, "INSTRUMENT_NOT_FOUND", 404)
            meta = copy.deepcopy(row)
            self.symbols.append(meta)
            self.symbol_map[sym] = meta
            self.symbol_list.append(sym)
            if sym not in self._activated_symbols:
                self._activated_symbols.append(sym)
            # 回测引擎的 known_symbols / 数据源 meta 同步（若处于回测模式后用该标的也能校验/合成）
            bt_engine = getattr(self, "backtest_engine", None)
            if bt_engine is not None:
                try:
                    if sym not in getattr(bt_engine, "symbol_meta", {}):
                        bt_engine.symbol_meta[sym] = meta
                    if not any(isinstance(r, dict) and r.get("symbol") == sym for r in getattr(bt_engine, "symbols", [])):
                        bt_engine.symbols.append(meta)
                except Exception:
                    pass
            self._spark_cache = None
            try:
                self._persist_runtime_state()
            except Exception as exc:
                self._log_throttled("persist_activate", "保存已激活标的失败", {"symbol": sym, "error": str(exc)})
            engine = self.engine if self.mode == "live" else None
            ticker_ok = False
            if engine is not None:
                try:
                    engine.register_symbols([meta])
                    snap = None
                    try:
                        snap = engine.snapshot()
                    except Exception:
                        snap = None
                    if isinstance(snap, dict):
                        ticker_ok = sym in (snap.get("tickers") or {})
                except Exception as exc:
                    self.logger.error("errors", "激活标的时同步实盘引擎失败（下一次轮询将重试 ticker）", {"symbol": sym, "error": str(exc)})
            self.logger.info(
                "system",
                "标的已激活：%s（%s，%s，active=%d）" % (sym, meta.get("inst_type"), "可交易" if meta.get("tradable") else "仅行情", len(self.symbol_list)),
                {"symbol": sym, "inst_type": meta.get("inst_type"), "tradable": bool(meta.get("tradable")), "active_count": len(self.symbol_list), "ticker_ready": ticker_ok},
            )
            return {
                "symbol": sym,
                "meta": copy.deepcopy(meta),
                "activated": True,
                "active_count": len(self.symbol_list),
                "tradable": bool(meta.get("tradable", True)),
            }

    # ------------------------------------------------------------------ 行情 / 订单流（盘口 / 逐笔 / 缩略图）
    def _last_price_for_symbol(self, symbol: str, timeframe: Optional[str] = None) -> Optional[float]:
        """回测模式下用最新 K 线收盘价作为合成盘口/逐笔/标记价基准。"""
        scheme = self._active_scheme() or {}
        tf = timeframe or str(scheme.get("timeframe") or (self.config.backtest() or {}).get("default_timeframe") or "5m")
        if not is_valid_timeframe(tf):
            tf = "5m"
        try:
            payload = self._load_klines(symbol, tf, 2, None)
            klines = payload["klines"]
            if klines:
                return float(klines[-1]["close"])
        except Exception:
            return None
        return None

    def get_orderbook(self, symbol: Any, depth: Any = None) -> Dict[str, Any]:
        sym = self._require_symbol(symbol)
        ui = self.config.ui() or {}
        depth_cfg = ui.get("depth") if isinstance(ui.get("depth"), dict) else {}
        level2 = ui.get("level2") if isinstance(ui.get("level2"), dict) else {}
        default_depth = int(depth_cfg.get("orderbook_depth") or level2.get("orderbook_depth") or 10)
        d = _int_arg(depth, "depth", default_depth, 1, 50)
        meta = self.symbol_map.get(sym) or {}
        if self.mode == "live":
            engine = self.engine
            if engine is None:
                raise LiveError("实盘引擎未运行（%s）" % (self.engine_error or "适配器不可用"), "LIVE_ENGINE_UNAVAILABLE", 503)
            try:
                ob = engine.adapter.get_orderbook(sym, depth=d)
            except Exception as exc:
                err = engine._adapt_exchange_error(exc) if hasattr(engine, "_adapt_exchange_error") else LiveError(str(exc), "EXCHANGE_ERROR", 502)
                raise LiveError(err.message, code=err.code, status=err.status, details=err.details)
            if not isinstance(ob, dict):
                raise LiveError("盘口数据格式异常", "ORDERBOOK_UNAVAILABLE", 502)
            ob = dict(ob)
            ob.setdefault("symbol", sym)
            ob.setdefault("asks", [])
            ob.setdefault("bids", [])
            ob.setdefault("ts", now_ms())
            if "simulated" not in ob:
                ob["simulated"] = bool(getattr(engine.adapter, "is_simulated", True))
            ob["simulated"] = bool(ob.get("simulated"))
            ob["mode"] = "live"
            # 补充 last_price / spread / spread_pct
            try:
                asks = ob.get("asks") or []
                bids = ob.get("bids") or []
                best_ask = float(asks[0]["price"]) if asks else None
                best_bid = float(bids[0]["price"]) if bids else None
                with self._state_lock:
                    ticker = dict(engine.tickers.get(sym) or {})
                last = ticker.get("price")
                if last is None:
                    if best_ask is not None and best_bid is not None:
                        last = (best_ask + best_bid) / 2.0
                    else:
                        last = best_ask if best_ask is not None else best_bid
                last = float(last) if last is not None else 0.0
                spread = (best_ask - best_bid) if (best_ask is not None and best_bid is not None) else 0.0
                ob.setdefault("last_price", last)
                ob.setdefault("spread", round(spread, 10))
                ob.setdefault("spread_pct", round(spread / last * 100.0, 6) if last else 0.0)
            except Exception:
                ob.setdefault("last_price", 0.0)
                ob.setdefault("spread", 0.0)
                ob.setdefault("spread_pct", 0.0)
            ob["ok"] = True
            return ob
        # backtest / 非 live：由最新收盘价合成
        last = self._last_price_for_symbol(sym)
        if last is None or last <= 0:
            last = float(meta.get("reference_price") or 0.0)
        if last <= 0:
            raise LiveError("无法获取合成盘口基准价", "ORDERBOOK_UNAVAILABLE", 503)
        paper = (self._live_cfg().get("paper") or {}) if isinstance(self._live_cfg().get("paper"), dict) else {}
        ob = synthetic_orderbook(
            sym,
            last,
            depth=d,
            price_precision=int(meta.get("price_precision") or 4),
            spread_bps=float(paper.get("target_spread_bps") or 1.6),
            time_ms=now_ms(),
            seed_extra="bt",
        )
        ob["mode"] = self.mode
        ob["simulated"] = True
        ob["method"] = "synthetic"
        ob["source"] = {"id": self._data_source_active(), "is_demo": self._data_source_active() == "synthetic"}
        ob["ok"] = True
        return ob

    def get_trades(self, symbol: Any, limit: Any = 50) -> Dict[str, Any]:
        sym = self._require_symbol(symbol)
        lim = _int_arg(limit, "limit", 50, 1, 200)
        rows: List[Dict[str, Any]] = []
        simulated = True
        if self.mode == "live" and self.engine is not None:
            engine = self.engine
            adapter = engine.adapter
            simulated = bool(getattr(adapter, "is_simulated", True))
            try:
                got = adapter.get_recent_trades(sym, limit=lim)
                rows = [dict(t) for t in (got or []) if isinstance(t, dict)]
            except Exception as exc:
                self._log_throttled("trades_" + sym, "读取逐笔成交失败，使用合成数据兜底", {"symbol": sym, "error": str(getattr(exc, "message", exc))})
                rows = []
            if not rows:
                with self._state_lock:
                    tk = dict(engine.tickers.get(sym) or {})
                price = float(tk.get("price") or 0.0)
                if price <= 0:
                    price = float((self.symbol_map.get(sym) or {}).get("reference_price") or 0.0)
                rows = synthetic_trades(sym, price, count=lim, time_ms=now_ms(), seed_extra="live_fallback")
                simulated = True
            rows = rows[-lim:]
        else:
            last = self._last_price_for_symbol(sym)
            if last is None:
                last = float((self.symbol_map.get(sym) or {}).get("reference_price") or 0.0)
            rows = synthetic_trades(sym, last, count=lim, time_ms=now_ms(), seed_extra="bt") if last > 0 else []
            simulated = True
        return {
            "symbol": sym,
            "trades": rows,
            "simulated": bool(simulated),
            "mode": self.mode,
            "limit": lim,
            "count": len(rows),
        }

    def get_sparklines(self) -> Dict[str, Any]:
        now_mono = time.time()
        with self._cache_lock:
            cached = self._spark_cache
            if cached is not None and now_mono - cached[0] < SPARKLINE_TTL_SEC:
                payload = dict(cached[1])
                payload["ok"] = True
                return payload
        mode = self.mode
        out: Dict[str, Dict[str, Any]] = {}

        def _add(sym: str, rows: Any) -> None:
            clean = _clean_klines(rows, SPARKLINE_LIMIT)
            if not clean:
                return
            closes = [float(b["close"]) for b in clean]
            times = [int(b["time"]) for b in clean]
            first = closes[0]
            out[sym] = {
                "symbol": sym,
                "closes": closes,
                "times": times,
                "last": closes[-1],
                "change_pct": round((closes[-1] - first) / first * 100.0, 4) if first else 0.0,
            }

        if mode == "live" and self.engine is not None:
            engine = self.engine
            for sym in self.symbol_list:
                try:
                    rows = engine.adapter.get_klines(sym, "1m", limit=SPARKLINE_LIMIT)
                    _add(sym, rows)
                except Exception as exc:
                    self._log_throttled("spark_" + sym, "读取缩略图行情失败，已跳过", {"symbol": sym, "error": str(getattr(exc, "message", exc))}, interval=30.0)
            source_info: Optional[Dict[str, Any]] = {"id": getattr(engine.adapter, "adapter_id", None), "is_demo": bool(getattr(engine.adapter, "is_simulated", True))}
        elif mode == "backtest":
            source_info = None
            try:
                # v4.3：回测缩略图与回测/图表同源（OKX 实盘同步；非 OKX 回退 active）
                ds, sid, conf = self._create_data_source(self._resolve_backtest_source())
            except Exception as exc:
                self._log_throttled("spark_ds", "创建缩略图数据源失败", {"error": str(exc)})
                ds = None
                sid = self._data_source_active()
            try:
                if ds is not None:
                    is_demo = bool(getattr(ds, "is_demo", False) or conf.get("is_demo") or sid == "synthetic")
                    source_info = {"id": sid, "is_demo": is_demo}
                    for sym in self.symbol_list:
                        try:
                            rows = ds.get_realtime(sym, "1m", limit=SPARKLINE_LIMIT)
                            _add(sym, rows)
                        except Exception as exc:
                            self._log_throttled("spark_" + sym, "读取缩略图行情失败，已跳过", {"symbol": sym, "error": str(getattr(exc, "message", exc))}, interval=30.0)
            finally:
                if ds is not None:
                    close = getattr(ds, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass
        else:
            source_info = None
        payload = {
            "mode": mode,
            "sparklines": out,
            "range": {"timeframe": "1m", "limit": SPARKLINE_LIMIT},
            "source": source_info,
            "updated_at_ms": now_ms(),
        }
        with self._cache_lock:
            self._spark_cache = (now_mono, payload)
        result = dict(payload)
        result["ok"] = True
        return result

    # ------------------------------------------------------------------ 收藏
    def get_favorites(self) -> Dict[str, Any]:
        return {"favorites": self.config.favorites()}

    def update_favorites(self, payload: Any) -> Dict[str, Any]:
        """保存收藏分组/映射。v2：允许目录内任意标的（不必先激活/不必在核心 6 个内）。

        校验规则与 ConfigStore.update_favorites 保持一致（分组 id/name、去重、items 必须指向已有分组），
        但已知标的集合扩展为 active symbols ∪ 全量标的目录。
        """
        if not isinstance(payload, dict):
            raise LiveError("收藏数据必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        data = payload.get("favorites") if isinstance(payload.get("favorites"), dict) else payload
        groups = data.get("groups", [])
        items = data.get("items", {})
        if not isinstance(groups, list) or not isinstance(items, dict):
            raise LiveError("收藏保存失败：favorites 结构错误：需要 groups 数组与 items 对象", "CONFIG_INVALID", 400)
        known_symbols = set(self.symbol_map.keys()) | set(self.catalog_map.keys())
        clean_groups: List[Dict[str, str]] = []
        seen_ids = set()
        for group in groups:
            if not isinstance(group, dict):
                raise LiveError("收藏保存失败：收藏分组必须是对象", "CONFIG_INVALID", 400)
            gid = str(group.get("id") or "").strip()
            name = str(group.get("name") or "").strip()
            if not gid or not name:
                raise LiveError("收藏保存失败：收藏分组需要 id 与 name", "CONFIG_INVALID", 400)
            if len(gid) > 32 or len(name) > 24:
                raise LiveError("收藏保存失败：收藏分组 id/name 过长", "CONFIG_INVALID", 400)
            if gid in seen_ids:
                raise LiveError("收藏保存失败：收藏分组 id 重复: %s" % gid, "CONFIG_INVALID", 400)
            seen_ids.add(gid)
            clean_groups.append({"id": gid, "name": name})
        clean_items: Dict[str, str] = {}
        for symbol, gid in items.items():
            sym = str(symbol)
            if sym not in known_symbols:
                raise LiveError("收藏保存失败：收藏包含未知标的: %s" % sym, "CONFIG_INVALID", 400)
            if gid is not None and gid not in seen_ids:
                raise LiveError("收藏保存失败：标的 %s 指向不存在的分组: %s" % (sym, gid), "CONFIG_INVALID", 400)
            if gid is not None:
                clean_items[sym] = gid
        final = {"groups": clean_groups, "items": clean_items}
        try:
            saved = self.config.save("favorites", final)
        except Exception as exc:
            raise LiveError("收藏保存失败：%s" % exc, "CONFIG_INVALID", 400)
        if not isinstance(saved, dict):
            saved = final
        self.logger.info("system", "收藏分组已更新", {"groups": len(saved.get("groups") or []), "items": len(saved.get("items") or {})})
        return {"favorites": saved}
