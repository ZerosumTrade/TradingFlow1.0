"""AppController 的 K 线领域 mixin：本地缓存、live 热缓存与后台增量刷新。

从 ``controller.py`` 拆出；``ControllerKlinesMixin`` 不定义 ``__init__``，也不反向 import
controller 模块。它只使用宿主（AppController）在 ``__init__`` 中初始化的状态
（``_klines_cache``、``_kline_cache_store``、``_live_refresh_*``、``_cache_lock`` 等）
以及 controller 保留的方法。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ..contracts.strategy import parse_int_arg as _int_arg
from ..datasources import DataSourceError
from ..klines_cache import (
    LIVE_REFRESH_INTERVAL_SEC,
    LIVE_TAIL_BUFFER_BARS,
    LIVE_TAIL_MAX_BARS,
    KlineCacheStore,
    merge_klines,
    read_klines_cached,
    resolve_cache_settings,
)
from ..live.errors import LiveError
from ..timeframes import TIMEFRAMES, TF_MS, is_valid_timeframe
from ..utils import now_ms
from .controller_helpers import _clean_klines, _data_source_live_error

MAX_KLINES_LIMIT = 300_000  # v4.3：支持图表「全部历史」（OKX 最高 30 万根安全上限）
ALL_HISTORY_MAX_BARS = 300_000
ALL_HISTORY_OTHER_SOURCE_CAP = 10_000  # 非 OKX 数据源的全部历史安全上限
ALL_KLINES_TTL_SEC = 300.0
DEFAULT_KLINES_LIMIT = 420
KLINES_TTL_SEC = 1.5  # v5.2.1：≥ chart 1.2s 轮询；完成时再记缓存时间（不再 fetch 前取导致永不命中）


class ControllerKlinesMixin:
    """K 线加载 / 本地缓存 / live 实时刷新（混入 AppController）。"""

    # ------------------------------------------------------------------ 标的 / 周期 / 数据源
    def _require_symbol(self, symbol: Any) -> str:
        sym = str(symbol or "").strip()
        if not sym:
            raise LiveError("缺少 symbol 参数", "INVALID_ARGUMENT", 400)
        if sym not in self.symbol_map:
            raise LiveError("未知标的：%s" % sym, "INVALID_SYMBOL", 400)
        return sym

    def _require_timeframe(self, timeframe: Any, default: Optional[str] = None) -> str:
        tf = str(timeframe or default or "").strip()
        if not tf:
            raise LiveError("缺少 timeframe 参数", "INVALID_ARGUMENT", 400)
        if not is_valid_timeframe(tf):
            raise LiveError("不支持的周期：%s（可选 %s）" % (tf, ", ".join(TIMEFRAMES)), "INVALID_TIMEFRAME", 400)
        return tf

    def _create_data_source(self, source_id: Optional[str]) -> Tuple[Any, str, Dict[str, Any]]:
        data_cfg = self.config.data_sources() or {}
        sid = str(source_id or data_cfg.get("active") or "synthetic")
        sources = data_cfg.get("sources") or {}
        conf = dict(sources.get(sid) or {}) if isinstance(sources, dict) else {}
        if isinstance(data_cfg.get("klines_cache"), dict) and "klines_cache" not in conf:
            conf["klines_cache"] = dict(data_cfg.get("klines_cache") or {})
        try:
            ds = self.data_registry.create(sid, conf, symbols=self.symbols, data_dir=self.paths.data_dir)
        except DataSourceError as exc:
            raise _data_source_live_error(exc) from exc
        except Exception as exc:
            raise LiveError("数据源不可用：%s" % (getattr(exc, "message", None) or str(exc)), "DATA_SOURCE_ERROR", 503) from exc
        return ds, sid, conf

    # ------------------------------------------------------------------ v5.0 本地 K 线缓存
    def _kline_cache(self) -> Any:
        """懒加载控制器级缓存（仅用于 live 分支；回测/全部历史由 OKX DS 自身缓存）。"""
        if self._kline_cache_ready:
            return self._kline_cache_store
        self._kline_cache_ready = True
        try:
            data_cfg = self.config.data_sources() or {}
            settings = resolve_cache_settings(self.paths.data_dir, None, data_cfg)
            if settings.get("enabled"):
                self._kline_cache_store = KlineCacheStore(self.paths.data_dir, config=settings, logger=self.logger)
        except Exception:
            self._kline_cache_store = None
        return self._kline_cache_store

    # ------------------------------------------------------------------ v5.2.1 live 热缓存：本地优先 + 后台增量
    @staticmethod
    def _live_key(symbol: str, timeframe: str) -> str:
        return "okx/%s/%s" % (symbol, timeframe)

    def _live_key_lock(self, key: str) -> threading.RLock:
        with self._live_refresh_lock:
            lock = self._live_key_locks.get(key)
            if lock is None:
                lock = threading.RLock()
                self._live_key_locks[key] = lock
            return lock

    def _live_state(self, key: str) -> Dict[str, Any]:
        """调用方须持有 ``_live_refresh_lock``。"""
        st = self._live_refresh_state.get(key)
        if st is None:
            st = {
                "inflight": False, "last_attempt_ms": 0, "last_ok_ms": 0, "last_error": None,
                "refresh_count": 0, "last_n": 0, "last_fetched": 0, "last_fetch_ms": 0.0,
                "last_bars": 0, "last_last_time": 0, "thread": None,
                "since_flush": 0, "last_flush_ms": 0,
                "ok_seq": 0,
            }
            self._live_refresh_state[key] = st
        return st

    def _live_refresh_interval(self, store: Any = None) -> float:
        override = getattr(self, "_live_refresh_interval_sec", None)
        if override is not None:
            try:
                return max(0.0, float(override))
            except (TypeError, ValueError):
                pass
        if store is not None:
            try:
                return max(0.0, float(getattr(store, "live_refresh_interval_sec", LIVE_REFRESH_INTERVAL_SEC)))
            except (TypeError, ValueError):
                pass
        return LIVE_REFRESH_INTERVAL_SEC

    @staticmethod
    def _live_tail_target(eff_limit: int, store: Any = None) -> int:
        """热缓存保留目标：请求 limit+64，同时受 store.max_bars 与 live_tail_bars 约束。"""
        try:
            max_bars = int(getattr(store, "live_tail_bars", LIVE_TAIL_MAX_BARS) or LIVE_TAIL_MAX_BARS)
        except (TypeError, ValueError):
            max_bars = LIVE_TAIL_MAX_BARS
        try:
            max_bars = min(max_bars, int(getattr(store, "max_bars", max_bars) or max_bars))
        except (TypeError, ValueError):
            pass
        target = max(1, int(eff_limit)) + int(LIVE_TAIL_BUFFER_BARS)
        return max(1, min(target, max(1, max_bars)))

    def _live_health(
        self, store: Any, symbol: str, timeframe: str, live_meta: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """当前 live 缓存的新鲜度/离线状态（last_ok_ms 为 epoch 毫秒）。"""
        now = int(now_ms())
        meta = live_meta if isinstance(live_meta, dict) else {}
        with self._live_refresh_lock:
            st = dict(self._live_refresh_state.get(self._live_key(symbol, timeframe)) or {})
        last_ok = int(st.get("last_ok_ms") or meta.get("last_ok_ms") or meta.get("last_sync_ms") or 0)
        age = max(0, now - last_ok) if last_ok > 0 else None
        try:
            stale_after = max(5000, int(TF_MS[timeframe]) * 3)
        except Exception:
            stale_after = 5000
        stale = bool(age is not None and age > stale_after) or bool(st.get("last_error"))
        return {
            "offline": False,
            "stale": stale,
            "cache_age_ms": int(age) if age is not None else None,
            "last_ok_ms": int(last_ok) if last_ok > 0 else None,
        }

    def _live_fetch_rows(self, adapter: Any, symbol: str, timeframe: str, n: int, eff_limit: int) -> List[Dict[str, Any]]:
        """后台/冷启动抓取近期 bars（含未收盘）；测试可注入 ``_live_fetch_override``。"""
        override = getattr(self, "_live_fetch_override", None)
        if callable(override):
            rows = override(adapter, symbol, timeframe, int(n))
            return merge_klines(rows or [], [])
        count = max(2, min(int(n), ALL_HISTORY_MAX_BARS))
        if count <= 1000:
            rows = adapter.get_klines(symbol, timeframe, limit=count)
        else:
            # gap 很大（缓存久未同步）：仍只取 gap+2（含少量重叠），通过历史分页路径避免被单次 1000 截断
            hist = getattr(adapter, "get_history_klines", None)
            if callable(hist):
                rows = hist(symbol, timeframe, limit=count, max_bars=ALL_HISTORY_MAX_BARS)
            else:
                rows = adapter.get_klines(symbol, timeframe, limit=1000)
        return merge_klines(rows or [], [])

    def _seed_live_from_full(
        self,
        store: Any,
        symbol: str,
        timeframe: str,
        want: int,
        now: int,
        *,
        merge_existing: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """从全量缓存 CSV 尾部 seed/补齐 hot 热缓存（不解析全文；旧 JSON 首次由 load_tail 迁移）。"""
        meta = store.load_tail("okx", symbol, timeframe, limit=int(want))
        if not meta:
            return None
        full_bars = list(meta.get("bars") or [])
        if not full_bars:
            return None
        if merge_existing:
            bars = merge_klines(merge_existing, full_bars)[-int(want):]
        else:
            bars = full_bars[-int(want):]
        store.save_live(
            "okx", symbol, timeframe, bars,
            synced_at_ms=int(meta.get("last_sync_ms") or now), now_ms=now,
            history_complete=bool(meta.get("history_complete")),
        )
        out = {k: v for k, v in meta.items() if k != "bars"}
        out["bars"] = bars
        out["tail_count"] = len(bars)
        return out

    def _live_cold_fill(self, store: Any, adapter: Any, symbol: str, timeframe: str, eff_limit: int, now: int) -> List[Dict[str, Any]]:
        """完全无本地缓存（无 hot 且无全量可 seed）→ 首次允许同步网络 fetch；写全量+hot。"""
        rows = self._live_fetch_rows(adapter, symbol, timeframe, eff_limit, eff_limit)
        if not rows:
            return []
        tail_target = self._live_tail_target(eff_limit, store)
        tail = rows[-tail_target:]
        full_saved = store.save("okx", symbol, timeframe, rows, history_complete=False, now_ms=now, premerged=True)
        store.save_live("okx", symbol, timeframe, tail, synced_at_ms=now, now_ms=now, history_complete=False)
        with self._live_refresh_lock:
            st = self._live_state(self._live_key(symbol, timeframe))
            st["last_attempt_ms"] = int(now)
            st["last_ok_ms"] = int(now)
            st["last_error"] = None
            st["last_n"] = len(tail)
            st["last_fetched"] = len(rows)
            st["last_bars"] = len(tail)
            st["last_last_time"] = int(tail[-1]["time"]) if tail else 0
            st["full_save_failed"] = full_saved is None
            st["ok_seq"] = int(st.get("ok_seq") or 0) + 1
            self._live_refresh_stats["cold_fetches"] += 1
        if full_saved is None:
            try:
                self.logger.warning(
                    "market", "K 线全量缓存首次写入失败，已保留 hot 底稿等待恢复",
                    {"symbol": symbol, "timeframe": timeframe},
                )
            except Exception:
                pass
        return tail

    def _maybe_schedule_live_refresh(
        self, key: str, store: Any, adapter: Any, symbol: str, timeframe: str, eff_limit: int, now: int
    ) -> bool:
        """节流 + 单飞：满足间隔且无在途任务时启动 daemon 后台线程；绝不阻塞调用方。"""
        with self._live_refresh_lock:
            if self._live_refresh_stop.is_set():
                self._live_refresh_stats["skipped_stopped"] += 1
                return False
            st = self._live_state(key)
            if st.get("inflight"):
                self._live_refresh_stats["skipped_busy"] += 1
                return False
            interval_ms = int(self._live_refresh_interval(store) * 1000.0)
            last_attempt = int(st.get("last_attempt_ms") or 0)
            if last_attempt > 0 and (int(now) - last_attempt) < interval_ms:
                self._live_refresh_stats["skipped_throttle"] += 1
                return False
            st["inflight"] = True
            st["last_attempt_ms"] = int(now)
            if not st.get("last_flush_ms"):
                st["last_flush_ms"] = int(now)
            st["refresh_count"] = int(st.get("refresh_count") or 0) + 1
            self._live_refresh_stats["scheduled"] += 1
            thread = threading.Thread(
                target=self._live_refresh_worker,
                args=(key, store, adapter, symbol, timeframe, int(eff_limit), int(now)),
                name="tradingflow-live-kline",
                daemon=True,
            )
            self._live_refresh_threads[key] = thread
            st["thread"] = thread
        try:
            thread.start()
        except Exception as exc:
            with self._live_refresh_lock:
                st["inflight"] = False
                st["thread"] = None
                st["last_error"] = "thread start: %s" % str(exc)[:120]
                self._live_refresh_stats["failed"] += 1
            return False
        return True

    def _flush_live_to_full(self, store: Any, symbol: str, timeframe: str) -> bool:
        """后台把 hot 合并回全量 CSV；full 缺失时由 hot 恢复 hc=false 底稿。"""
        try:
            if not store.path_for("okx", symbol, timeframe).is_file():
                saved = store.ensure_full_from_live("okx", symbol, timeframe)
            else:
                saved = store.merge_live_into_full("okx", symbol, timeframe)
            return saved is not None
        except Exception:
            return False

    def _live_refresh_worker(
        self, key: str, store: Any, adapter: Any, symbol: str, timeframe: str, eff_limit: int, scheduled_at_ms: int
    ) -> None:
        """后台只拉 gap+2（必要时补齐到 eff_limit）近期 bars → 合并 hot → 原子写小 CSV；失败静默保留本地。"""
        t0 = time.perf_counter()
        n_fetch = 0
        fetched = 0
        ok = False
        err: Optional[str] = None
        new_last_time = 0
        new_count = 0
        new_bars_added = 0
        try:
            if self._live_refresh_stop.is_set():
                err = "stopped"
                return
            lock = self._live_key_lock(key)
            with lock:
                live = store.load_live("okx", symbol, timeframe)
            cur = list(live.get("bars") or []) if live else []
            tf_ms = int(TF_MS[timeframe])
            now = int(now_ms())
            now_bar = (now // tf_ms) * tf_ms
            last_t = int(cur[-1]["time"]) if cur else 0
            gap = max(0, (now_bar - last_t) // tf_ms) if last_t else 0
            need = int(gap) + 2
            if len(cur) < int(eff_limit):
                need = max(need, int(eff_limit))  # 本地不足请求 limit → 后台补齐（仅缺失段，非重复全量）
            n_fetch = max(2, min(int(need), ALL_HISTORY_MAX_BARS))
            rows = self._live_fetch_rows(adapter, symbol, timeframe, n_fetch, eff_limit)
            fetched = len(rows)
            if self._live_refresh_stop.is_set():
                err = "stopped"
                return
            if not rows:
                err = "empty"
                return
            with lock:
                live2 = store.load_live("okx", symbol, timeframe)
                base = list(live2.get("bars") or []) if live2 else cur
                merged = merge_klines(base, rows)
                tail = merged[-self._live_tail_target(eff_limit, store):]
                sync_at = int(now_ms())
                saved = store.save_live(
                    "okx", symbol, timeframe, tail,
                    synced_at_ms=sync_at, now_ms=sync_at,
                    history_complete=bool((live2 or live or {}).get("history_complete")),
                )
                if saved is None:
                    err = "save_failed"
                    return
                ok = True
                new_last_time = int(tail[-1]["time"]) if tail else 0
                new_count = len(tail)
                new_bars_added = sum(1 for b in merged if int(b["time"]) > int(last_t))
            # 热缓存累计 N 根 / 每 T 秒 → 后台把 hot 合并回全量 CSV（修复 hot 与全量脱节；不阻塞 live 返回）
            should_flush = False
            if not self._live_refresh_stop.is_set():
                with self._live_refresh_lock:
                    stf = self._live_state(key)
                    stf["since_flush"] = int(stf.get("since_flush") or 0) + int(new_bars_added)
                    try:
                        flush_bars = max(1, int(getattr(self, "_live_flush_bars", 64) or 64))
                    except (TypeError, ValueError):
                        flush_bars = 64
                    try:
                        flush_interval = max(0.0, float(getattr(self, "_live_flush_interval_sec", 300.0) or 0.0))
                    except (TypeError, ValueError):
                        flush_interval = 300.0
                    last_flush = int(stf.get("last_flush_ms") or 0)
                    now_f = int(now_ms())
                    if int(stf["since_flush"]) > 0 and (
                        int(stf["since_flush"]) >= flush_bars
                        or (last_flush > 0 and (now_f - last_flush) >= int(flush_interval * 1000.0))
                    ):
                        should_flush = True
            if should_flush:
                flushed = self._flush_live_to_full(store, symbol, timeframe)
                with self._live_refresh_lock:
                    stf = self._live_state(key)
                    if flushed:
                        stf["since_flush"] = 0
                        stf["last_flush_ms"] = int(now_ms())
                        stf["full_save_failed"] = False
                        self._live_refresh_stats["flushed"] += 1
                    else:
                        stf["full_save_failed"] = True
        except Exception as exc:
            err = str(getattr(exc, "message", None) or exc or type(exc).__name__)[:200]
        finally:
            try:
                with self._live_refresh_lock:
                    st = self._live_state(key)
                    st["inflight"] = False
                    st["thread"] = None
                    st["last_fetch_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
                    st["last_n"] = int(n_fetch)
                    st["last_fetched"] = int(fetched)
                    if ok:
                        st["last_ok_ms"] = int(now_ms())
                        st["last_error"] = None
                        st["last_bars"] = int(new_count)
                        st["last_last_time"] = int(new_last_time)
                        st["ok_seq"] = int(st.get("ok_seq") or 0) + 1
                        self._live_refresh_stats["ok"] += 1
                    elif err == "empty":
                        st["last_error"] = "empty"
                        self._live_refresh_stats["empty"] += 1
                    elif err == "stopped":
                        st["last_error"] = None
                    else:
                        st["last_error"] = err or "failed"
                        self._live_refresh_stats["failed"] += 1
            except Exception:
                pass

    def wait_live_refresh(self, timeout: float = 3.0, key: Optional[str] = None) -> bool:
        """等待后台 live 刷新线程结束（测试/退出用）；返回是否已无在途任务。"""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            with self._live_refresh_lock:
                items = (
                    list(self._live_refresh_threads.items())
                    if key is None
                    else [(key, self._live_refresh_threads.get(key))]
                )
                alive = [t for _k, t in items if t is not None and t.is_alive()]
                busy = any(
                    bool(self._live_refresh_state.get(k, {}).get("inflight"))
                    for k, _t in items
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return not alive and not busy
            for th in alive:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                try:
                    th.join(min(rem, 0.15))
                except Exception:
                    pass
            if not busy and not any(t.is_alive() for t in alive):
                with self._live_refresh_lock:
                    if key is None:
                        return not any(bool(st.get("inflight")) for st in self._live_refresh_state.values())
                    return not bool(self._live_refresh_state.get(key, {}).get("inflight"))

    def live_cache_stats(self) -> Dict[str, Any]:
        """调试计数器：后台调度/成功/失败/本地返回/冷启动 + store 统计（无敏感数据）。"""
        with self._live_refresh_lock:
            counters = dict(self._live_refresh_stats)
            keys = {
                k: {kk: vv for kk, vv in st.items() if kk != "thread"}
                for k, st in self._live_refresh_state.items()
            }
            alive = sum(1 for t in self._live_refresh_threads.values() if t is not None and t.is_alive())
        out: Dict[str, Any] = {"counters": counters, "keys": keys, "threads_alive": alive}
        try:
            store = self._kline_cache()
            out["store"] = store.stats_dict() if store is not None else None
        except Exception:
            out["store"] = None
        return out

    def _stop_live_refreshes(self, timeout: float = 0.8) -> None:
        """退出/测试清理：阻止新调度并尽量 join 在途 daemon 线程（有超时，不卡退出）。"""
        self._live_refresh_stop.set()
        with self._live_refresh_lock:
            threads = [t for t in self._live_refresh_threads.values() if t is not None and t.is_alive()]
        deadline = time.monotonic() + max(0.0, float(timeout))
        for th in threads:
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            try:
                th.join(rem)
            except Exception:
                pass

    def _cached_live_klines(
        self, adapter: Any, symbol: str, timeframe: str, limit: int, all_history: bool,
        with_token: bool = False,
    ) -> Any:
        """live 模式：OKX 本地优先（hot CSV → 全量尾部 seed → 冷启动网络）+ 后台节流增量刷新。

        * 非 all：**立即返回本地热缓存**（不足 eff_limit 时从全量 CSV 尾部本地补齐）；不等待网络；
          后台线程单飞、按 ~1s 节流、只拉 gap+2（必要时 eff_limit）近期 bars，写小 hot CSV；
          网络失败静默保留本地，下次节流后再试。**不再把 limit 截断为 1000**（支持 1500/2000；
          热缓存上限 store.live_tail_bars=5000，超过上限回退全量/缓存 tail 同步路径）。
        * all_history：保持原 read_klines_cached 全量/增量语义（CSV 加速）。
        * 仅 OKX 适配器启用；其它返回 None 走原逻辑。
        """
        store = self._kline_cache()
        if store is None or str(getattr(adapter, "adapter_id", "") or "") != "okx":
            return None
        source = "okx"

        if all_history:
            def _recent(n: int) -> List[Dict[str, Any]]:
                return adapter.get_klines(symbol, timeframe, limit=int(n))

            def _full_all(fetch_n: Optional[int], all_flag: bool) -> List[Dict[str, Any]]:
                hist = getattr(adapter, "get_history_klines", None)
                if all_flag or fetch_n is None:
                    if callable(hist):
                        return hist(symbol, timeframe, limit=None, max_bars=int(limit))
                    return adapter.get_klines(symbol, timeframe, limit=min(int(limit), ALL_HISTORY_OTHER_SOURCE_CAP))
                # 大缺口增量补 gap+2（不整段重拉全量）：按 fetch_n 取最近 N 根历史
                if callable(hist):
                    return hist(symbol, timeframe, limit=int(fetch_n), max_bars=ALL_HISTORY_MAX_BARS)
                return adapter.get_klines(symbol, timeframe, limit=min(int(fetch_n), 1000))

            res = read_klines_cached(
                store, source=source, symbol=symbol, timeframe=timeframe,
                limit=int(limit), all_mode=True, closed_only=False, end_time=None,
                now_ms=now_ms(), tf_ms=TF_MS[timeframe],
                fetch_recent=_recent, fetch_full=_full_all, max_bars=ALL_HISTORY_MAX_BARS,
                # v5.2.1：all 也遵循缓存新鲜度（30s）；hot 中更新的 bars 由 read 前 merge 保证最新，
                # 不再每次 all 都强拉 2 根近期（既快也不重复请求已缓存历史）。
                sync_interval_sec=store.sync_interval_sec,
            )
            if with_token:
                with self._live_refresh_lock:
                    token = int((self._live_refresh_state.get(self._live_key(symbol, timeframe)) or {}).get("ok_seq") or 0)
                return res["bars"], token, self._live_health(store, symbol, timeframe)
            return res["bars"]

        # ---- 非 all（live 热路径）
        req_limit = max(1, int(limit))
        live_max = int(getattr(store, "live_tail_bars", LIVE_TAIL_MAX_BARS) or LIVE_TAIL_MAX_BARS)
        if req_limit > live_max:
            # 超过热缓存上限（>5000）：回退全量/缓存 tail 同步路径（不截断请求 limit）
            def _recent_hi(n: int) -> List[Dict[str, Any]]:
                return adapter.get_klines(symbol, timeframe, limit=int(n))

            def _full_hi(fetch_n: Optional[int], all_flag: bool) -> List[Dict[str, Any]]:
                target = int(fetch_n) if (fetch_n is not None and not all_flag) else int(req_limit)
                hist = getattr(adapter, "get_history_klines", None)
                if callable(hist):
                    return hist(symbol, timeframe, limit=int(target), max_bars=ALL_HISTORY_MAX_BARS)
                return adapter.get_klines(symbol, timeframe, limit=min(int(target), 1000))

            res = read_klines_cached(
                store, source=source, symbol=symbol, timeframe=timeframe,
                limit=req_limit, all_mode=False, closed_only=False, end_time=None,
                now_ms=now_ms(), tf_ms=TF_MS[timeframe],
                fetch_recent=_recent_hi, fetch_full=_full_hi, max_bars=ALL_HISTORY_MAX_BARS,
                sync_interval_sec=store.sync_interval_sec,
            )
            if with_token:
                with self._live_refresh_lock:
                    token = int((self._live_refresh_state.get(self._live_key(symbol, timeframe)) or {}).get("ok_seq") or 0)
                return res["bars"], token, self._live_health(store, symbol, timeframe)
            return res["bars"]

        eff_limit = req_limit
        tail_target = self._live_tail_target(eff_limit, store)
        key = self._live_key(symbol, timeframe)
        lock = self._live_key_lock(key)
        now = int(now_ms())
        with lock:
            live = store.load_live(source, symbol, timeframe)
            bars = list(live.get("bars") or []) if live else []
            if not bars:
                # 首次 live：无 hot → 从全量 CSV 尾部 seed（旧 JSON 一次性迁移；零网络）
                seeded = self._seed_live_from_full(store, symbol, timeframe, tail_target, now)
                if seeded:
                    bars = list(seeded.get("bars") or [])
                    live = seeded
                    self._live_refresh_stats["seed_from_full"] += 1
            if not bars:
                # 完全无本地缓存（首次）：允许同步 full fetch（冷启动一次性）
                bars = self._live_cold_fill(store, adapter, symbol, timeframe, eff_limit, now)
                if not bars:
                    out: List[Dict[str, Any]] = []
                    return (out, 0, self._live_health(store, symbol, timeframe)) if with_token else out
                out = bars[-eff_limit:]
                with self._live_refresh_lock:
                    token = int((self._live_refresh_state.get(key) or {}).get("ok_seq") or 0)
                health = self._live_health(store, symbol, timeframe)
                return (out, token, health) if with_token else out
            # 热缓存不足（用户请求更大 limit）→ 从全量尾部本地补齐（不解析全文；零网络）
            if len(bars) < eff_limit:
                seeded = self._seed_live_from_full(
                    store, symbol, timeframe, tail_target, now, merge_existing=bars
                )
                if seeded and len(seeded.get("bars") or []) > len(bars):
                    bars = list(seeded["bars"])
                    live = seeded
                    self._live_refresh_stats["topup_from_full"] += 1
            self._live_refresh_stats["local_returns"] += 1
            # 本地立即返回；后台增量刷新（单飞/节流/daemon）不阻塞本次
            self._maybe_schedule_live_refresh(key, store, adapter, symbol, timeframe, eff_limit, now)
            out = bars[-eff_limit:]
            # token 必须与 bars 在同一 per-key 锁内读取，避免旧 bars 贴上后台刷新后的新 token。
            with self._live_refresh_lock:
                token = int((self._live_refresh_state.get(key) or {}).get("ok_seq") or 0)
            health = self._live_health(store, symbol, timeframe, live)
            return (out, token, health) if with_token else out

    def _offline_cached_klines(
        self, symbol: str, timeframe: str, limit: int, all_history: bool
    ) -> Optional[Tuple[List[Dict[str, Any]], Dict[str, Any]]]:
        """v5.2.1：实盘引擎不可用/网络失败时的本地 K 线兜底（OKX 缓存；零网络、不等待）。

        用户本地已有完整缓存时，即使交易所网络超时/凭证缺失/引擎启动失败，也应能立即看图：
        非 all 优先 hot CSV → 全量尾部 seed；all 用全量 CSV（读前合并 hot 新尾）。
        """
        store = self._kline_cache()
        if store is None:
            return None
        source = "okx"
        req = max(1, int(limit))
        now = int(now_ms())
        try:
            bars: List[Dict[str, Any]] = []
            cache_meta: Dict[str, Any] = {}
            if all_history:
                try:
                    store.merge_live_into_full(source, symbol, timeframe, now_ms=now)
                except Exception:
                    pass
                meta = store.load(source, symbol, timeframe)
                if meta:
                    bars = list(meta.get("bars") or [])
                    cache_meta = dict(meta)
            else:
                live_max = int(getattr(store, "live_tail_bars", LIVE_TAIL_MAX_BARS) or LIVE_TAIL_MAX_BARS)
                if req <= live_max:
                    live = store.load_live(source, symbol, timeframe)
                    bars = list(live.get("bars") or []) if live else []
                    cache_meta = dict(live or {})
                    if len(bars) < req:
                        seeded = self._seed_live_from_full(
                            store, symbol, timeframe, self._live_tail_target(req, store), now,
                            merge_existing=bars if bars else None,
                        )
                        if seeded and len(seeded.get("bars") or []) > len(bars):
                            bars = list(seeded["bars"])
                            cache_meta = dict(seeded)
                else:
                    meta = store.load_tail(source, symbol, timeframe, limit=req + 1) or store.load(source, symbol, timeframe)
                    if meta:
                        bars = list(meta.get("bars") or [])
                        cache_meta = dict(meta)
            if not bars:
                return None
            last_ok = int(cache_meta.get("last_ok_ms") or cache_meta.get("last_sync_ms") or 0)
            age = max(0, now - last_ok) if last_ok > 0 else None
            health = {
                "offline": True,
                "stale": True,
                "cache_age_ms": int(age) if age is not None else None,
                "last_ok_ms": int(last_ok) if last_ok > 0 else None,
            }
            return (bars if all_history else bars[-req:]), {
                "id": "okx_cache", "display_name": "OKX 本地缓存（离线）", "is_demo": False,
            }, health
        except Exception:
            return None

    def _load_klines(
        self,
        symbol: str,
        timeframe: str,
        limit: int,
        source: Optional[str] = None,
        all_history: bool = False,
    ) -> Dict[str, Any]:
        mode = self.mode
        engine = self.engine
        source_key = (source or self._resolve_backtest_source()) if mode == "backtest" else ""
        cache_key = (mode, source_key, symbol, timeframe, limit, bool(all_history))
        ttl = ALL_KLINES_TTL_SEC if all_history else KLINES_TTL_SEC
        now_mono = time.time()
        with self._cache_lock:
            cached = self._klines_cache.get(cache_key)
            if cached is not None and now_mono - cached[0] < ttl:
                if mode != "live":
                    return cached[1]
                # live：若内存缓存生成后后台已成功刷新 hot（last_ok_ms 更新）→ 视为 miss，
                # 立即走本地热缓存取新 bar（否则 1.2s 轮询会被旧内存缓存挡住）。
                live_key = self._live_key(symbol, timeframe)
                with self._live_refresh_lock:
                    st_live = self._live_refresh_state.get(live_key) or {}
                    ok_seq = int(st_live.get("ok_seq") or 0)
                token = int(cached[2]) if len(cached) > 2 else 0
                if ok_seq <= token:
                    payload = dict(cached[1])
                    try:
                        if str((payload.get("source") or {}).get("id") or "") == "okx_cache":
                            payload.update({"offline": True, "stale": True})
                        else:
                            payload.update(self._live_health(self._kline_cache(), symbol, timeframe))
                    except Exception:
                        pass
                    return payload
        live_token = 0
        health: Dict[str, Any] = {
            "offline": False, "stale": False, "cache_age_ms": 0, "last_ok_ms": int(now_ms()),
        }
        if mode == "live":
            from_offline = False
            rows = None
            adapter = engine.adapter if engine is not None else None
            if engine is None:
                from_offline = True
            else:
                try:
                    if str(getattr(adapter, "adapter_id", "") or "") == "okx":
                        cached_live = self._cached_live_klines(
                            adapter, symbol, timeframe, limit, all_history, with_token=True
                        )
                        if cached_live is not None:
                            rows, live_token, health = cached_live
                    if rows is None:
                        if all_history:
                            hist = getattr(adapter, "get_history_klines", None)
                            if callable(hist):
                                # OKX：读取全部可用历史（上限 ALL_HISTORY_MAX_BARS）；其它适配器安全回退。
                                rows = hist(symbol, timeframe, limit=None, max_bars=limit)
                            else:
                                rows = adapter.get_klines(
                                    symbol, timeframe, limit=min(limit, ALL_HISTORY_OTHER_SOURCE_CAP)
                                )
                        else:
                            rows = adapter.get_klines(symbol, timeframe, limit=limit)
                except Exception as exc:
                    # v5.2.1：交易所网络失败/超时但本地有缓存时，先出图（离线缓存），不整页失败。
                    off = self._offline_cached_klines(symbol, timeframe, limit, all_history)
                    if off is not None and off[0]:
                        rows, _off_source, health = off
                        from_offline = True
                    else:
                        err = engine._adapt_exchange_error(exc) if hasattr(engine, "_adapt_exchange_error") else LiveError(str(exc), "EXCHANGE_ERROR", 502)
                        raise LiveError(err.message, code=err.code, status=err.status, details=err.details)
            if from_offline:
                if rows is None:
                    off = self._offline_cached_klines(symbol, timeframe, limit, all_history)
                    if off is not None:
                        rows, _off_source, health = off
                if not rows:
                    raise LiveError("实盘引擎未运行（%s）" % (self.engine_error or "适配器不可用"), "LIVE_ENGINE_UNAVAILABLE", 503)
                is_sim = False
                is_demo = False
                source_info = {
                    "id": "okx_cache", "display_name": "OKX 本地缓存（离线）", "is_demo": False,
                }
                try:
                    self.logger.info(
                        "market", "实盘引擎不可用/网络失败，使用本地 K 线缓存：%s %s" % (symbol, timeframe),
                        {"symbol": symbol, "timeframe": timeframe, "offline_cache": True, "reason": self.engine_error or ""},
                    )
                except Exception:
                    pass
            else:
                is_sim = bool(getattr(adapter, "is_simulated", True))
                source_info = {
                    "id": getattr(adapter, "adapter_id", None),
                    "display_name": getattr(adapter, "display_name", None),
                    "is_demo": is_sim,
                }
                is_demo = is_sim
        else:
            ds, sid, conf = self._create_data_source(source_key)
            ds_limit = limit
            if all_history and sid != "okx":
                ds_limit = min(limit, ALL_HISTORY_OTHER_SOURCE_CAP)
            try:
                try:
                    rows = ds.get_realtime(symbol, timeframe, limit=ds_limit)
                except DataSourceError:
                    raise
                except Exception as exc:
                    # 不支持实时更新的数据源退化为历史查询
                    try:
                        rows = ds.get_historical(symbol, timeframe, limit=ds_limit)
                    except Exception:
                        raise exc
            except DataSourceError as exc:
                raise _data_source_live_error(exc) from exc
            except Exception as exc:
                raise LiveError("读取行情数据失败：%s" % (getattr(exc, "message", None) or str(exc)), "DATA_UNAVAILABLE", 502)
            finally:
                close = getattr(ds, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass
            is_demo = bool(getattr(ds, "is_demo", False) or conf.get("is_demo") or sid == "synthetic")
            source_info = {"id": sid, "display_name": getattr(ds, "display_name", sid), "is_demo": is_demo}
        klines = _clean_klines(rows, limit)
        if not klines:
            raise LiveError("行情数据为空：%s %s" % (symbol, timeframe), "DATA_NOT_FOUND", 404)
        payload = {
            "klines": klines,
            "source": source_info,
            "source_is_demo": bool(is_demo),
            "simulated": bool(is_demo),
            "all_history": bool(all_history),
            "limit": len(klines),
            **health,
        }
        cached_at = time.time()  # v5.2.1：完成时再记时间（fetch 前取会令 TTL 永不到期/永不命中）
        with self._cache_lock:
            self._klines_cache[cache_key] = (cached_at, payload, live_token)
            if len(self._klines_cache) > 128:
                # 简单淘汰最旧条目
                oldest = sorted(self._klines_cache.items(), key=lambda kv: kv[1][0])[:32]
                for k, _v in oldest:
                    self._klines_cache.pop(k, None)
        return payload

    def get_klines(self, symbol: Any, timeframe: Any, limit: Any = DEFAULT_KLINES_LIMIT, source: Any = None) -> Dict[str, Any]:
        sym = self._require_symbol(symbol)
        tf = self._require_timeframe(timeframe)
        requested_all = False
        if isinstance(limit, str):
            raw_s = limit.strip().lower()
            if raw_s in ("all", "*"):
                requested_all = True
        if requested_all:
            lim = ALL_HISTORY_MAX_BARS
        else:
            lim = _int_arg(limit, "limit", DEFAULT_KLINES_LIMIT, 1, MAX_KLINES_LIMIT)
        src = str(source).strip() if source else None
        if self.mode == "live":
            src = None  # source 参数仅回测支持
        payload = self._load_klines(sym, tf, lim, src, all_history=requested_all)
        return {
            "symbol": sym,
            "timeframe": tf,
            "limit": len(payload["klines"]) if requested_all else lim,
            "all_history": bool(requested_all),
            "bars_requested": lim,
            "mode": self.mode,
            "klines": payload["klines"],
            "source": payload["source"],
            "source_is_demo": payload["source_is_demo"],
            "simulated": payload["simulated"],
            "offline": bool(payload.get("offline", False)),
            "stale": bool(payload.get("stale", False)),
            "cache_age_ms": payload.get("cache_age_ms"),
            "last_ok_ms": payload.get("last_ok_ms"),
            "server_time_ms": now_ms(),
        }
