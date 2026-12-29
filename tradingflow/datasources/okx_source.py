"""OKX 公共行情数据源（内置 ``id="okx"``；回测同步实盘数据 + 全部历史分页）。

设计
====
* **只用公共行情**：``/api/v5/market/candles``、``/api/v5/market/history-candles``、
  ``/api/v5/public/instruments``；**不需要 API Key**，不调用任何私有/交易接口。
  适配器复用 :class:`tradingflow.adapters.okx.OkxExchange`（延迟导入；不调用其 ``connect()``，
  避免凭证校验/账户接口），仅复用它已有的公共 K 线/规格/代理/限速/错误映射能力。
* **配置**：``data_sources.sources.okx`` 优先（``environment`` / ``proxy`` / ``rest`` /
  ``base_url`` / ``endpoints`` / ``timeout_sec`` 等），缺失项回退
  ``<data_dir>/config/exchanges.json`` 的 ``adapters.okx``（保持 live 的 rest 端点与 live
  环境；用户 data 的 okx 配置没有 proxy → 适配器默认 ``auto``）。
* **回测语义（get_historical）**：只返回**已收盘** K 线（``bar.time + TF_MS <= now``；
  OKX ``/market/candles`` 最新一根可能未收盘）。普通 limit 请求 adapter ``limit+1`` 以抵消
  未收盘末根，cap 1000：因此 ``limit=1000`` 时最多 999 根已收盘；``limit>1000`` 走全量分页并
  取 ``limit+1``（cap 300000）。支持 ``end_time``（过滤 ``bar.time <= end_time``）。
* **实时语义（get_realtime）**：返回截至当前最近 K 线，**可含未收盘最后一根**（与实盘图一致）。
* **全部历史**：``limit`` 支持 ``None`` / ``"all"`` / ``"*"`` / ``""`` / ``0`` / 负数
  （大小写不敏感）→ 全量分页，默认安全上限 :data:`ALL_HISTORY_MAX_BARS` = 300000 根。
  1m/5m 全历史超限时取最近 300000 根；15m 约 25 万根可完整取回。
* **合约规格**：首次 ``get_historical/get_realtime`` 时 best-effort 调用
  ``adapter.get_instruments()`` 一次（SWAP ctVal 等；用于无 volCcy 行的 volume 回退换算）；
  失败则不重试并回退 symbols meta / 1.0。
* **关闭**：``close()`` 关闭/断开 adapter（幂等；下次读取会重新创建）。
"""
from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..klines_cache import KlineCacheStore, read_klines_cached, resolve_cache_settings
from ..timeframes import TF_MS
from ..utils import now_ms
from .base import DataSourceError, KlineDataSource

__all__ = ["OkxMarketDataSource", "ALL_HISTORY_MAX_BARS"]

#: 全量历史的安全上限（15m BTC 全历史约 25 万根；1m/5m 超限取最近 30 万根）。
ALL_HISTORY_MAX_BARS = 300_000
#: 普通 limit 的分页阈值（≤1000 走 adapter.get_klines 原行为；>1000 全量分页）。
_SMALL_LIMIT_MAX = 1000
#: data_sources.sources.okx 可覆盖 exchanges.json adapters.okx 的键。
_OKX_OVERRIDE_KEYS = (
    "environment",
    "proxy",
    "rest",
    "base_url",
    "endpoints",
    "api_region",
    "region_endpoints",
    "network_transport",
    "timeout_sec",
    "recv_window_ms",
    "instruments_ttl_sec",
    "history_page_interval_sec",
)


class OkxMarketDataSource(KlineDataSource):
    """OKX 公共行情（实盘同步数据源；``is_demo=False``、``supports_realtime=True``）。"""

    source_id = "okx"
    display_name = "OKX 实盘行情（同步实盘）"
    description = "通过 OKX 公共行情接口实时读取 K 线；回测使用已收盘 K 线；支持全部历史分页。"
    is_demo = False
    supports_realtime = True

    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        symbols: Optional[List[Dict[str, Any]]] = None,
        data_dir: Optional[Any] = None,
        logger: Any = None,
        *,
        config_dir: Optional[Any] = None,
        adapter: Any = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        super().__init__(config=config, symbols=symbols, data_dir=data_dir, logger=logger)
        # 复用 builtin 的 symbols 归一化（延迟导入避免与 builtin→okx_source 的循环导入）
        try:
            from .builtin import _normalize_symbols

            self.symbols = _normalize_symbols(self.symbols)
        except Exception:
            self.symbols = [dict(row) for row in (self.symbols or []) if isinstance(row, dict)]
        self.config_dir: Optional[Path] = Path(str(config_dir)) if config_dir else None
        if self.config_dir is None and self.data_dir is not None:
            self.config_dir = Path(self.data_dir) / "config"
        if self.config_dir is None and self.config.get("config_dir"):
            self.config_dir = Path(str(self.config.get("config_dir")))
        # 时钟可来自构造参数或配置（配置注入便于 registry/BacktestEngine 离线测试）
        cfg_clock = self.config.get("clock") if isinstance(self.config, dict) else None
        self._clock: Optional[Callable[[], float]] = (
            clock if callable(clock) else (cfg_clock if callable(cfg_clock) else None)
        )
        self._lock = threading.RLock()
        self._adapter: Any = adapter
        self._specs_loaded = False
        self._exchange_okx_cfg: Optional[Dict[str, Any]] = None
        self._last_error: Optional[str] = None
        # v5.0/v5.2.1：本地 K 线缓存（CSV 主格式；data_dir 为空时自动禁用，保持离线旧测试行为）
        self._kline_cache_store: Any = None
        self._kline_cache_ready = False

    # ------------------------------------------------------------ 本地 K 线缓存（v5.0；v5.2.1 CSV 主格式）
    def _kline_cache(self) -> Any:
        """懒加载本地缓存；data_dir 为空或配置 enabled=False → None（走原网络路径）。"""
        if self._kline_cache_ready:
            return self._kline_cache_store
        self._kline_cache_ready = True
        try:
            settings = resolve_cache_settings(self.data_dir, self.config if isinstance(self.config, dict) else None)
            if settings.get("enabled") and self.data_dir is not None:
                self._kline_cache_store = KlineCacheStore(
                    self.data_dir, config=settings, logger=self.logger, clock=self._now_ms,
                )
        except Exception:
            self._kline_cache_store = None
        return self._kline_cache_store

    def _try_tail_cached(
        self, store: Any, symbol: str, timeframe: str, lim: int, *, closed_only: bool, now: int
    ) -> Optional[List[Dict[str, Any]]]:
        """v5.2.1 快速路径：非 all、无 end_time 且缓存新鲜时只读 CSV 尾部（不解析 246k 全文）。

        返回 None → 回退 ``read_klines_cached``（全量/增量/补齐）。closed_only 多取 2 根余量，
        保证「恰好 limit 根且末根未收盘」时不会少 1 根。
        """
        try:
            n = int(lim)
            if n <= 0:
                return []
            meta = store.load_tail("okx", symbol, timeframe, limit=(n + 2 if closed_only else n))
            if not meta:
                return None
            tf_ms = TF_MS[timeframe]
            if not KlineCacheStore.is_fresh(meta, int(now), tf_ms, store.sync_interval_sec):
                return None
            # live hot 比全量新（尚未 flush）→ 交给 read_klines_cached 合并 hot 后再读
            live = store.load_live("okx", symbol, timeframe)
            if (
                live
                and int(live.get("last_time") or 0) >= int(meta.get("last_time") or 0)
                and int(live.get("updated_at_ms") or 0) > int(meta.get("updated_at_ms") or 0)
            ):
                return None
            bars = list(meta.get("bars") or [])
            if closed_only:
                bars = [b for b in bars if int(b["time"]) + tf_ms <= int(now)]
            if len(bars) >= n:
                return bars[-n:]
        except Exception:
            return None
        return None

    # ------------------------------------------------------------ 时钟 / 配置
    def _now_ms(self) -> int:
        if self._clock is not None:
            try:
                value = float(self._clock())
                if value == value and value not in (float("inf"), float("-inf")):
                    return int(value * 1000.0) if value < 1e11 else int(value)
            except Exception:
                pass
        return int(now_ms())

    def _exchanges_paths(self) -> List[Path]:
        out: List[Path] = []
        seen = set()
        for candidate in (
            (self.config_dir / "exchanges.json") if self.config_dir else None,
            (Path(self.data_dir) / "config" / "exchanges.json") if self.data_dir else None,
        ):
            if candidate is None:
                continue
            key = str(candidate)
            if key not in seen:
                seen.add(key)
                out.append(candidate)
        return out

    def _load_exchange_okx_config(self) -> Dict[str, Any]:
        """读取 ``<config_dir|data_dir/config>/exchanges.json`` 的 ``adapters.okx``（缓存）。"""
        if self._exchange_okx_cfg is not None:
            return self._exchange_okx_cfg
        result: Dict[str, Any] = {}
        for path in self._exchanges_paths():
            try:
                raw = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception:
                continue
            block = ((raw.get("adapters") or {}).get("okx")) if isinstance(raw, dict) else None
            if isinstance(block, dict):
                result = dict(block)
                break
        self._exchange_okx_cfg = result
        return result

    def _build_adapter_config(self) -> Dict[str, Any]:
        """exchanges.adapter.okx 为底 → data_sources.sources.okx 显式键覆盖；只做公共行情。"""
        merged: Dict[str, Any] = dict(self._load_exchange_okx_config())
        for key in _OKX_OVERRIDE_KEYS:
            value = self.config.get(key) if isinstance(self.config, dict) else None
            if value is None:
                continue
            if key == "endpoints" and isinstance(value, dict) and isinstance(merged.get("endpoints"), dict):
                eps = dict(merged.get("endpoints") or {})
                for env_key, env_val in value.items():
                    if isinstance(env_val, dict) and isinstance(eps.get(env_key), dict):
                        eps[env_key] = {**eps[env_key], **env_val}
                    else:
                        eps[env_key] = copy.deepcopy(env_val)
                merged["endpoints"] = eps
            else:
                merged[key] = copy.deepcopy(value)
        merged["use_websocket"] = False  # 数据源只走 REST 公共 K 线
        merged["verify_on_connect"] = False
        if not merged.get("environment"):
            merged["environment"] = "demo"
        return merged

    def _public_env(self) -> Tuple[Optional[str], Optional[str]]:
        """健康信息用：当前将使用的 environment / rest 端点（脱敏、不联网）。"""
        try:
            merged = self._build_adapter_config()
            env = str(merged.get("environment") or "demo")
            from ..adapters.okx import resolve_okx_endpoints
            endpoint = resolve_okx_endpoints(merged, env)["rest"]
            return env, (str(endpoint) if endpoint else None)
        except Exception:
            return None, None

    # ------------------------------------------------------------ adapter 生命周期
    def connect(self) -> None:
        """不建立网络连接（保持懒加载；真正读取时再创建适配器）。"""
        return None

    def _ensure_adapter(self) -> Any:
        with self._lock:
            if self._adapter is not None:
                return self._adapter
            try:
                from ..adapters.okx import OkxExchange  # 延迟导入
            except Exception as exc:
                raise DataSourceError(
                    "OKX 适配器不可用：%s" % type(exc).__name__, code="DATA_SOURCE_UNAVAILABLE"
                ) from exc
            try:
                cfg = self._build_adapter_config()
                kwargs: Dict[str, Any] = {
                    "symbols": list(self.symbols),
                    "logger": self.logger,
                    "config_dir": self.config_dir,
                    "data_dir": self.data_dir,
                }
                transport = self.config.get("transport") if isinstance(self.config, dict) else None
                injected_clock = self.config.get("clock") if isinstance(self.config, dict) else None
                if transport is not None:
                    kwargs["transport"] = transport
                if callable(injected_clock):
                    kwargs["clock"] = injected_clock
                elif self._clock is not None:
                    kwargs["clock"] = self._clock
                adapter = OkxExchange(cfg, **kwargs)
            except DataSourceError:
                raise
            except Exception as exc:
                raise DataSourceError(
                    "初始化 OKX 公共行情适配器失败：%s" % (getattr(exc, "message", None) or type(exc).__name__),
                    code="DATA_SOURCE_INIT_FAILED",
                    details={"error_type": type(exc).__name__},
                ) from exc
            self._adapter = adapter
            self._specs_loaded = False
            return adapter

    def _ensure_specs(self, adapter: Any) -> None:
        """首次读取 best-effort 加载合约规格（ctVal 等）；只尝试一次，失败回退 meta/1.0。"""
        with self._lock:
            if self._specs_loaded:
                return
            self._specs_loaded = True
        getter = getattr(adapter, "get_instruments", None)
        if callable(getter):
            try:
                getter()
            except Exception:
                # 规格加载失败不影响 K 线（adapter 会回退 symbols meta / 1.0）
                pass

    def close(self) -> None:
        """关闭/断开 adapter（幂等）；下次 get_* 会重新创建。"""
        with self._lock:
            adapter = self._adapter
            self._adapter = None
            self._specs_loaded = False
        if adapter is not None:
            for name in ("disconnect", "close"):
                fn = getattr(adapter, name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass

    # ------------------------------------------------------------ v5.0 本地只读 / 时间区间下载
    def _is_cache_only(self) -> bool:
        """engine 的 range/local 模式经 source_conf 注入 ``cache_only=True`` → 仅读本地缓存。"""
        try:
            if getattr(self, "cache_only", None):
                return True
            if isinstance(self.config, dict):
                if self.config.get("cache_only"):
                    return True
                block = self.config.get("klines_cache")
                if isinstance(block, dict) and block.get("cache_only"):
                    return True
        except Exception:
            pass
        return False

    def _local_missing(self, symbol: str, timeframe: str, *, need: int = 0, have: int = 0, end: Optional[int] = None) -> DataSourceError:
        return DataSourceError(
            "本地K线不足，请先下载/同步数据（%s %s）" % (symbol, timeframe),
            code="LOCAL_KLINES_MISSING",
            details={"symbol": symbol, "timeframe": timeframe, "need": int(need), "have": int(have), "end_time": end},
        )

    def _read_cache_only(self, symbol: str, timeframe: str, lim: int, all_mode: bool, end: Optional[int], *, closed_only: bool) -> List[Dict[str, Any]]:
        store = self._kline_cache()
        if store is None:
            raise self._local_missing(symbol, timeframe, need=lim, end=end)
        try:
            # cache-only 必须真正只读：仅在内存合并 full+hot，不修复 meta/迁移 JSON/写 CSV。
            meta = store.load_full_live_view("okx", symbol, timeframe)
        except Exception:
            meta = None
        if not meta:
            raise self._local_missing(symbol, timeframe, need=lim, end=end)
        now = self._now_ms()
        tf_ms = TF_MS[timeframe]
        bars = list(meta.get("bars") or [])
        if end is not None:
            bars = [b for b in bars if int(b["time"]) <= int(end)]
        if closed_only:
            bars = [b for b in bars if int(b["time"]) + tf_ms <= now]
        if all_mode:
            if not (meta.get("history_complete") or len(bars) >= ALL_HISTORY_MAX_BARS):
                raise self._local_missing(symbol, timeframe, need=ALL_HISTORY_MAX_BARS, have=len(bars), end=end)
            return bars
        if int(lim) <= 0:
            return []
        if len(bars) >= int(lim):
            return bars[-int(lim):]
        # engine 的 range 模式会多取 3 根边界余量（expected+3）；本地覆盖了区间时允许少量不足，
        # 由 engine 按 [start,end] 过滤。真正缺数据（缺超过余量）仍报错。
        if end is not None and len(bars) >= max(0, int(lim) - 4) and len(bars) > 0:
            return bars
        raise self._local_missing(symbol, timeframe, need=int(lim), have=len(bars), end=end)

    def get_history_range(self, symbol: str, timeframe: str, start_ms: Any, end_ms: Any) -> List[Dict[str, Any]]:
        """按时间区间下载 OKX 历史 K 线（升序；含未收盘，调用方按已收盘过滤；用于 prepare 下载）。"""
        from .builtin import _require_symbol, _require_timeframe

        symbol = _require_symbol(symbol)
        timeframe = _require_timeframe(timeframe)
        try:
            start = int(start_ms)
            end = int(end_ms)
        except (TypeError, ValueError):
            raise DataSourceError("start_ms/end_ms 必须为毫秒时间戳", code="INVALID_ARGUMENT")
        if end <= start:
            return []
        try:
            adapter = self._ensure_adapter()
            self._ensure_specs(adapter)
            fn = getattr(adapter, "get_history_klines_range", None)
            if not callable(fn):
                raise DataSourceError("当前适配器不支持按时间区间下载", code="DATA_SOURCE_ERROR")
            rows = fn(symbol, timeframe, start, end)
            return self._normalize_rows(rows)
        except DataSourceError:
            raise
        except Exception as exc:
            err = self._wrap_error(exc, symbol, timeframe)
            self._last_error = err.message
            raise err from exc

    # ------------------------------------------------------------ 解析 / 归一化
    @staticmethod
    def _parse_limit(limit: Any, *, default: int = 300) -> Tuple[bool, int]:
        """返回 ``(all_mode, limit_int)``。None/"all"/"*"/""/0/负数 → 全量（all_mode=True）。"""
        raw = limit
        if raw is None:
            return True, ALL_HISTORY_MAX_BARS
        if isinstance(raw, bool):
            raise DataSourceError("limit 必须为正整数、'all' 或 '*'", code="INVALID_LIMIT", details={"limit": raw})
        if isinstance(raw, str):
            text = raw.strip().lower()
            if text in ("", "all", "*"):
                return True, ALL_HISTORY_MAX_BARS
            try:
                num = float(text)
            except (TypeError, ValueError):
                raise DataSourceError(
                    "limit 必须为正整数、'all' 或 '*'，收到：%r" % (raw,), code="INVALID_LIMIT", details={"limit": raw}
                )
        else:
            try:
                num = float(raw)
            except (TypeError, ValueError):
                raise DataSourceError(
                    "limit 必须为正整数、'all' 或 '*'，收到：%r" % (raw,), code="INVALID_LIMIT", details={"limit": raw}
                )
        if num != num or num in (float("inf"), float("-inf")):
            raise DataSourceError("limit 必须为有限数字", code="INVALID_LIMIT", details={"limit": raw})
        if num <= 0:
            return True, ALL_HISTORY_MAX_BARS
        value = int(num)
        if value <= 0:
            return True, ALL_HISTORY_MAX_BARS
        return False, min(value, ALL_HISTORY_MAX_BARS)

    @staticmethod
    def _normalize_rows(rows: Any) -> List[Dict[str, Any]]:
        from .builtin import _normalize_klines

        norm = _normalize_klines(rows, "OKX 公共行情")
        by_time: Dict[int, Dict[str, Any]] = {}
        for bar in norm:
            by_time[int(bar["time"])] = bar
        return [by_time[t] for t in sorted(by_time.keys())]

    @staticmethod
    def _wrap_error(exc: Exception, symbol: str, timeframe: str) -> DataSourceError:
        if isinstance(exc, DataSourceError):
            return exc
        code = str(getattr(exc, "code", "") or "")
        message = str(getattr(exc, "message", None) or type(exc).__name__)
        if code == "EXCHANGE_NETWORK_ERROR":
            dcode = "DATA_CONNECTION_ERROR"
            head = "OKX 公共行情网络不可用"
        elif code == "EXCHANGE_RATE_LIMIT":
            dcode = "DATA_RATE_LIMITED"
            head = "OKX 公共行情请求过于频繁"
        elif code == "EXCHANGE_NOT_SUPPORTED":
            dcode = "DATA_SOURCE_ERROR"
            head = "OKX 公共行情不支持该请求"
        elif code in ("INVALID_TIMEFRAME", "INVALID_LIMIT"):
            dcode = code
            head = "OKX 公共行情参数错误"
        elif code:
            dcode = "DATA_SOURCE_ERROR"
            head = "OKX 公共行情请求失败"
        else:
            dcode = "DATA_SOURCE_ERROR"
            head = "读取 OKX 公共行情失败"
        return DataSourceError(
            "%s：%s" % (head, message),
            code=dcode,
            details={"symbol": symbol, "timeframe": timeframe, "upstream_code": code},
        )

    def _fetch(self, adapter: Any, symbol: str, timeframe: str, limit: Any, *, all_mode: bool) -> List[Any]:
        """调用 adapter 的全量分页方法（兼容仅实现 get_klines 的旧/假适配器）。"""
        hist = getattr(adapter, "get_history_klines", None)
        if callable(hist):
            if all_mode:
                return hist(symbol, timeframe, limit=None, max_bars=ALL_HISTORY_MAX_BARS)
            return hist(symbol, timeframe, limit=int(limit), max_bars=ALL_HISTORY_MAX_BARS)
        # 回退：旧 adapter / 轻量 FakeAdapter 只有 get_klines
        fallback = ALL_HISTORY_MAX_BARS if all_mode else int(limit)
        return adapter.get_klines(symbol, timeframe, min(int(fallback), _SMALL_LIMIT_MAX))

    # ------------------------------------------------------------ 读取接口
    def get_historical(
        self,
        symbol: str,
        timeframe: str,
        limit: Any = 300,
        end_time: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """截至当前（或 end_time 之前）的**已收盘** K 线（升序，最多 limit 根；all 支持见模块文档）。

        v5.0/v5.2.1：优先读本地缓存（``<data_dir>/klines_cache/okx/<symbol>/<tf>.csv``，
        旧 ``.json`` 自动兼容/首次懒迁移；``read_klines_cached`` 时间戳增量）；按时间戳只补新
        bar；历史不足时才走原全量/分页路径并落盘（CSV 全量读写，较旧 JSON 显著加速）。
        live 实时图不经过本方法（controller 走热缓存 + 后台增量，见 ``_cached_live_klines``）。
        """
        from .builtin import _coerce_end_time, _require_symbol, _require_timeframe

        symbol = _require_symbol(symbol)
        timeframe = _require_timeframe(timeframe)
        end = _coerce_end_time(end_time)
        all_mode, lim = self._parse_limit(limit)
        try:
            if self._is_cache_only():
                return self._read_cache_only(symbol, timeframe, lim, all_mode, end, closed_only=True)
            store = self._kline_cache()
            now = self._now_ms()
            if store is not None:
                if not all_mode and end is None:
                    fast = self._try_tail_cached(
                        store, symbol, timeframe, lim, closed_only=True, now=now
                    )
                    if fast is not None:
                        return fast
                _holder: Dict[str, Any] = {"adapter": None}

                def _get_adapter() -> Any:
                    # 延迟创建（缓存命中/仅本地读取 → 零网络、不请求 instruments）
                    if _holder["adapter"] is None:
                        ad = self._ensure_adapter()
                        self._ensure_specs(ad)
                        _holder["adapter"] = ad
                    return _holder["adapter"]

                def _recent(n: int) -> List[Dict[str, Any]]:
                    return self._normalize_rows(self._fetch(_get_adapter(), symbol, timeframe, int(n), all_mode=False))

                def _full(fetch_n: Optional[int], all_flag: bool) -> List[Dict[str, Any]]:
                    ad = _get_adapter()
                    if all_flag:
                        return self._normalize_rows(self._fetch(ad, symbol, timeframe, None, all_mode=True))
                    return self._normalize_rows(self._fetch(ad, symbol, timeframe, int(fetch_n or lim), all_mode=False))

                res = read_klines_cached(
                    store, source="okx", symbol=symbol, timeframe=timeframe,
                    limit=lim, all_mode=all_mode, closed_only=True, end_time=end,
                    now_ms=now, tf_ms=TF_MS[timeframe],
                    fetch_recent=_recent, fetch_full=_full,
                    max_bars=ALL_HISTORY_MAX_BARS,
                )
                return res["bars"]
            # ---- 缓存未启用（data_dir 为空）：保持 v4.x 原逻辑
            adapter = self._ensure_adapter()
            self._ensure_specs(adapter)
            if all_mode:
                rows = self._fetch(adapter, symbol, timeframe, None, all_mode=True)
            else:
                if lim <= _SMALL_LIMIT_MAX:
                    fetch_n = min(lim + 1, _SMALL_LIMIT_MAX)
                else:
                    fetch_n = min(lim + 1, ALL_HISTORY_MAX_BARS)
                rows = self._fetch(adapter, symbol, timeframe, fetch_n, all_mode=False)
            clean = self._normalize_rows(rows)
            tf_ms = TF_MS[timeframe]
            now = self._now_ms()
            closed = [bar for bar in clean if int(bar["time"]) + tf_ms <= now]
            if end is not None:
                closed = [bar for bar in closed if int(bar["time"]) <= end]
            if all_mode:
                return closed
            return closed[-lim:] if lim > 0 else []
        except DataSourceError:
            raise
        except Exception as exc:
            err = self._wrap_error(exc, symbol, timeframe)
            self._last_error = err.message
            raise err from exc

    def get_realtime(self, symbol: str, timeframe: str, limit: Any = 100) -> List[Dict[str, Any]]:
        """截至当前最近 K 线（**可含未收盘最后一根**；all 返回全量分页）。

        v5.0/v5.2.1：优先读本地缓存（CSV 主格式/旧 JSON 兼容）；新鲜命中零网络，过期只拉近期并按时间戳合并。
        live 实时图走 controller 热缓存路径，不触发全量 CSV 读写。
        """
        from .builtin import _require_symbol, _require_timeframe

        symbol = _require_symbol(symbol)
        timeframe = _require_timeframe(timeframe)
        all_mode, lim = self._parse_limit(limit)
        try:
            if self._is_cache_only():
                return self._read_cache_only(symbol, timeframe, lim, all_mode, None, closed_only=False)
            store = self._kline_cache()
            now = self._now_ms()
            if store is not None:
                if not all_mode:
                    fast = self._try_tail_cached(
                        store, symbol, timeframe, lim, closed_only=False, now=now
                    )
                    if fast is not None:
                        return fast
                _holder: Dict[str, Any] = {"adapter": None}

                def _get_adapter() -> Any:
                    # 延迟创建（缓存命中 → 零网络、不请求 instruments）
                    if _holder["adapter"] is None:
                        ad = self._ensure_adapter()
                        self._ensure_specs(ad)
                        _holder["adapter"] = ad
                    return _holder["adapter"]

                def _recent(n: int) -> List[Dict[str, Any]]:
                    return self._normalize_rows(self._fetch(_get_adapter(), symbol, timeframe, int(n), all_mode=False))

                def _full(fetch_n: Optional[int], all_flag: bool) -> List[Dict[str, Any]]:
                    ad = _get_adapter()
                    if all_flag:
                        return self._normalize_rows(self._fetch(ad, symbol, timeframe, None, all_mode=True))
                    return self._normalize_rows(self._fetch(ad, symbol, timeframe, int(fetch_n or lim), all_mode=False))

                res = read_klines_cached(
                    store, source="okx", symbol=symbol, timeframe=timeframe,
                    limit=lim, all_mode=all_mode, closed_only=False, end_time=None,
                    now_ms=now, tf_ms=TF_MS[timeframe],
                    fetch_recent=_recent, fetch_full=_full,
                    max_bars=ALL_HISTORY_MAX_BARS,
                )
                return res["bars"]
            # ---- 缓存未启用：原逻辑
            adapter = self._ensure_adapter()
            self._ensure_specs(adapter)
            if all_mode:
                rows = self._fetch(adapter, symbol, timeframe, None, all_mode=True)
                return self._normalize_rows(rows)
            rows = self._fetch(adapter, symbol, timeframe, lim, all_mode=False)
            clean = self._normalize_rows(rows)
            return clean[-lim:] if lim > 0 else []
        except DataSourceError:
            raise
        except Exception as exc:
            err = self._wrap_error(exc, symbol, timeframe)
            self._last_error = err.message
            raise err from exc

    # ------------------------------------------------------------ 元信息
    def health(self) -> Dict[str, Any]:
        info = super().health()
        env, endpoint = self._public_env()
        info.update(
            {
                "ok": True,
                "adapter": "okx_public",
                "environment": env,
                "endpoint": endpoint,
                "instruments_loaded": self._specs_loaded,
                "all_history_max_bars": ALL_HISTORY_MAX_BARS,
                "last_error": self._last_error,
            }
        )
        return info
