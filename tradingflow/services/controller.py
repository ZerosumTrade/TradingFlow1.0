"""TradingFlow 应用控制器：把回测 / 实盘 / 数据源 / 因子库 / 配置 / 日志组装为可供 HTTP API 调用的服务。

设计原则
========
* **模式隔离**：``mode`` 仅取 ``live`` / ``backtest``。回测只调用 ``BacktestEngine`` 与数据源；
  实盘才创建适配器与 ``LiveEngine``。切到回测会停止实盘引擎并断开适配器、强制 master/auto off；
  切回实盘会创建全新引擎，master/auto 恒为 off。
* **安全闸门**：master（armed）与 auto 的校验全部在此层完成；手动下单/策略/风控单在 ``LiveEngine``
  内再次校验；所有订单先过 ``RiskManager``。
* **UI 只读缓存**：``snapshot`` 只读引擎缓存；K 线/盘口/逐笔/缩略图有短 TTL 缓存，避免前端轮询压垮适配器。
* 所有异常向上抛 ``LiveError``（带 HTTP 状态码），由 API 层统一转换；不暴露堆栈与密钥。
"""
from __future__ import annotations

import copy
import math
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ..adapters import ExchangeRegistry
from ..backtest import BacktestEngine, BacktestError, BacktestValidationError
from ..config import ConfigError, ConfigStore
from ..contracts.strategy import (
    BACKTEST_LOCK_TIMEOUT_MSG,
    MAX_OPTIMIZATION_TRIALS,
    MAX_PORTFOLIO_LEGS,
    MAX_REPLAY_EVENTS,
    SCHEME_ID_RE,
    STRATEGY_OBJECTIVES,
    parse_int_arg as _int_arg,
    parse_time_ms as _parse_time_ms,
    payload_range_ms as _payload_range_ms,
    validate_save_result_flag as _validate_save_result_flag,
)
from ..datasources import DataSourceError, DataSourceRegistry
from ..factors import (
    FactorEngine,
    FactorRepository,
    FactorValidationError,
    RepositoryError,
    SchemeExistsError,
    SchemeNotFoundError,
)
from ..factors.library import FactorLibrary
from ..indicators import IndicatorService
from ..live.engine import LiveEngine, map_error_status
from ..live.errors import LiveError
from ..logging import StructuredLogger
from ..paths import AppPaths, bootstrap_runtime
from ..risk import (
    OKX_ORDER_LIMITS,
    RISK_PARAM_SPECS,
    RiskManager,
    merge_risk_settings,
    validate_risk_params,
)
from ..risk.schema import RISK_LOCKED_KEY, risk_param_error_text
from ..secrets import SecretStore
from ..timeframes import TF_MS, is_valid_timeframe
from ..utils import atomic_write_json, new_id, now_ms, read_json, utc_iso
from ..version import APP_NAME, APP_TAGLINE, RELEASE_NAME, __version__
from . import ai_analysis, exchange_settings
# 拆分后的领域 mixin 与顶层 helper；回导保持既有 controller.* 导入路径兼容。
from .controller_helpers import (
    _bt_range_expected,
    _clean_klines,
    _data_source_live_error,
    _validate_bt_range,
)
from .controller_klines import (
    ALL_HISTORY_MAX_BARS,
    ALL_HISTORY_OTHER_SOURCE_CAP,
    ALL_KLINES_TTL_SEC,
    DEFAULT_KLINES_LIMIT,
    KLINES_TTL_SEC,
    MAX_KLINES_LIMIT,
    ControllerKlinesMixin,
)
from .controller_market import (
    SPARKLINE_LIMIT,
    SPARKLINE_TTL_SEC,
    ControllerMarketMixin,
)
from .instrument_catalog import InstrumentCatalog
from .strategy_service import StrategyService, backtest_live_error as _backtest_live_error
DEFAULT_CONFIRM_PHRASE = "ARM LIVE TRADING"
DEFAULT_REAL_MONEY_ENV_VAR = "TRADINGFLOW_LIVE_CONFIRM"
DEFAULT_REAL_MONEY_ENV_VALUE = "YES"


class AppController(ControllerKlinesMixin, ControllerMarketMixin):
    """应用服务总控。构造时只组装服务；``start()`` 启动实盘引擎并触发首次 seed 回测。"""

    def __init__(
        self,
        paths: AppPaths,
        config: Optional[ConfigStore] = None,
        logger: Optional[StructuredLogger] = None,
        *,
        ui_mode: bool = False,
    ) -> None:
        self.paths = paths
        # 幂等：确保目录与配置模板就绪（main 已调用；测试可直接构造）
        try:
            bootstrap_runtime(paths)
        except Exception:
            pass
        self.config: ConfigStore = config or ConfigStore(paths.config_dir)
        self._mode_lock = threading.RLock()
        self._state_lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._cache_lock = threading.RLock()
        # v2：标的目录激活锁、交易所设置锁、共享 SecretStore（读取 env/secrets.local.json）
        self._catalog_lock = threading.RLock()
        self._settings_lock = threading.RLock()
        self._secrets = SecretStore(paths.config_dir)
        app_cfg = self.config.app() or {}
        self.app_config: Dict[str, Any] = app_cfg
        self.logger: StructuredLogger = logger or StructuredLogger(
            paths.logs_dir,
            level=str(app_cfg.get("log_level") or "INFO").upper(),
            max_bytes=int(app_cfg.get("log_max_bytes") or 4 * 1024 * 1024),
            backup_count=int(app_cfg.get("log_backup_count") or 2),
        )

        self.symbols: List[Dict[str, Any]] = self.config.symbols()
        self.symbol_map: Dict[str, Dict[str, Any]] = {row["symbol"]: row for row in self.symbols if row.get("symbol")}
        self.symbol_list: List[str] = [row["symbol"] for row in self.symbols if row.get("symbol")]

        # ---- v2 全量标的目录（只读 2,135 行；不全部加入 active symbols）
        self.catalog = InstrumentCatalog(paths, logger=self.logger)
        self.catalog_rows: List[Dict[str, Any]] = self.catalog.rows
        self.catalog_map: Dict[str, Dict[str, Any]] = self.catalog.map
        self.catalog_summary: Dict[str, Any] = self.catalog.summary()
        # 从 runtime_state 恢复上次激活的额外标的（active 仍 = 核心 6 个 + 已激活目录标的）
        self._activated_symbols: List[str] = []
        self._restore_activated_symbols()
        self.symbol_map = {row["symbol"]: row for row in self.symbols if row.get("symbol")}
        self.symbol_list = [row["symbol"] for row in self.symbols if row.get("symbol")]
        # v4：核心标的补 OKX 目录元数据（max_leverage 等）；实际账户杠杆由引擎按标的同步到 snapshot.live.leverage_map
        self._enrich_symbol_leverage_meta()

        # ---- 因子 / 指标 / 仓库
        search_dirs = [
            str(paths.plugins_dir / "indicators"),
            str(paths.data_dir),
            str(paths.resource_root),
            str(paths.app_dir),
        ]
        self.indicators = IndicatorService(
            config_path=str(paths.config_dir / "indicators.json"),
            search_dirs=search_dirs,
            logger=self.logger,
        )
        self.factor_engine = FactorEngine(self.indicators)
        self.repository = FactorRepository(
            paths.schemes_dir,
            paths.results_dir,
            logger=self.logger,
            engine=self.factor_engine,
        )
        # v4.2 本地因子库（data/factor_library/factors.json；与 results/ 同目录）
        self.factor_library = FactorLibrary(
            paths.library_dir / "factors.json",
            factor_engine=self.factor_engine,
            logger=self.logger,
        )

        # ---- 数据源 / 适配器注册表
        try:
            self.data_registry = DataSourceRegistry(
                plugin_dirs=[str(paths.plugins_dir / "datasources")], logger=self.logger
            )
        except TypeError:
            self.data_registry = DataSourceRegistry()
        try:
            self.adapter_registry = ExchangeRegistry(
                plugin_dirs=[str(paths.plugins_dir / "exchanges")],
                logger=self.logger,
                config_dir=paths.config_dir,
                data_dir=paths.data_dir,
            )
        except TypeError:
            self.adapter_registry = ExchangeRegistry(plugin_dirs=[str(paths.plugins_dir / "exchanges")], logger=self.logger)

        # ---- 回测引擎（无状态配置；每次 run 新建运行态）
        self.backtest_engine = BacktestEngine(
            data_registry=self.data_registry,
            factor_engine=self.factor_engine,
            risk_config=self.config.risk(),
            backtest_config=self.config.backtest(),
            data_config=self.config.data_sources(),
            symbols=self.symbols,
            logger=self.logger,
            data_dir=paths.data_dir,
            live_config=self.config.live(),
        )
        self._strategy_service = StrategyService(self)

        # ---- 运行状态
        self.mode: str = "backtest" if str(app_cfg.get("mode") or "live") == "backtest" else "live"
        self.engine: Optional[LiveEngine] = None
        self.engine_error: Optional[str] = None
        self.engine_error_code: Optional[str] = None
        self._started = False
        self._shutdown_requested = False
        self._shutdown_done = False
        self._shutdown_callback = None
        self._shutdown_timer: Optional[threading.Timer] = None
        self._risk_stub: Optional[RiskManager] = None
        self._klines_cache: Dict[Tuple[Any, ...], Tuple[Any, ...]] = {}
        # v5.0：本地历史 K 线缓存（live 轮询也落盘，供后续回测/历史复用）
        self._kline_cache_store: Any = None
        self._kline_cache_ready = False
        # v5.2.1 live 热缓存：本地优先即时返回 + 后台增量刷新（单飞 per key / 节流）
        self._live_refresh_lock = threading.Lock()
        self._live_refresh_stop = threading.Event()
        self._live_refresh_threads: Dict[str, threading.Thread] = {}
        self._live_refresh_state: Dict[str, Dict[str, Any]] = {}
        self._live_key_locks: Dict[str, threading.RLock] = {}
        self._live_refresh_stats: Dict[str, int] = {
            "scheduled": 0, "skipped_busy": 0, "skipped_throttle": 0, "skipped_stopped": 0,
            "ok": 0, "failed": 0, "empty": 0, "local_returns": 0, "cold_fetches": 0,
            "seed_from_full": 0, "topup_from_full": 0, "flushed": 0,
        }
        # None → 使用 KlineCacheStore.live_refresh_interval_sec（默认 1.0s）；测试可覆写
        self._live_refresh_interval_sec: Optional[float] = None
        # 热缓存累计 N 根 / 每 T 秒把 hot 合并回全量（后台线程，均不阻塞 live 返回）
        self._live_flush_bars = 64
        self._live_flush_interval_sec = 300.0
        # 测试可注入：callable(adapter, symbol, timeframe, n) -> rows（替代 adapter.get_klines）
        self._live_fetch_override: Any = None
        self._spark_cache: Optional[Tuple[float, Dict[str, Any]]] = None
        self._throttle: Dict[str, float] = {}
        self.ui_mode = bool(ui_mode)
        self._last_heartbeat_ms = 0
        self._heartbeat_seen = False

        # ---- active scheme（持久化于 runtime_state.json）
        self.active_scheme_id: Optional[str] = self._resolve_active_scheme(app_cfg)
        try:
            self._persist_runtime_state()
        except Exception:
            pass

    # ------------------------------------------------------------------ 初始化辅助
    def _resolve_active_scheme(self, app_cfg: Dict[str, Any]) -> Optional[str]:
        ids: List[str] = []
        try:
            for row in self.repository.list_schemes():
                if isinstance(row, dict) and row.get("id"):
                    ids.append(str(row["id"]))
        except Exception:
            ids = []
        stored = None
        try:
            state = read_json(self.paths.data_dir / "runtime_state.json", {}) or {}
            if isinstance(state, dict):
                stored = state.get("active_scheme_id")
        except Exception:
            stored = None
        default = app_cfg.get("default_scheme")
        if stored and str(stored) in ids:
            return str(stored)
        if default and str(default) in ids:
            return str(default)
        return ids[0] if ids else None

    def _restore_activated_symbols(self) -> None:
        """从 runtime_state.json 的 ``activated_symbols`` 恢复上次激活的目录标的（启动引擎前）。"""
        try:
            state = read_json(self.paths.data_dir / "runtime_state.json", {}) or {}
        except Exception:
            state = {}
        if not isinstance(state, dict):
            return
        raw = state.get("activated_symbols")
        if not isinstance(raw, list):
            raw = state.get("active_symbols") if isinstance(state.get("active_symbols"), list) else []
        restored: List[str] = []
        for item in raw or []:
            sym = str(item or "").strip()
            if not sym or sym in self.symbol_map or sym in restored:
                continue
            row = self.catalog_map.get(sym)
            if row is None:
                continue
            meta = dict(row)
            self.symbols.append(meta)
            self.symbol_map[sym] = meta
            restored.append(sym)
        self._activated_symbols = restored
        if restored:
            try:
                self.logger.info("system", "已恢复上次激活的目录标的：%s" % "、".join(restored), {"activated_symbols": restored, "active_count": len(self.symbol_map)})
            except Exception:
                pass

    def _enrich_symbol_leverage_meta(self) -> None:
        """把 OKX 目录的 max_leverage / inst_type / tradable 等补进 active 标的元数据（不覆盖已有字段）。"""
        for row in self.symbols:
            if not isinstance(row, dict):
                continue
            sym = str(row.get("symbol") or "")
            cr = self.catalog_map.get(sym) if sym else None
            if not isinstance(cr, dict):
                continue
            if row.get("max_leverage") in (None, "", 0):
                if cr.get("max_leverage") is not None:
                    row["max_leverage"] = cr.get("max_leverage")
            if not row.get("inst_type") and cr.get("inst_type"):
                row["inst_type"] = cr.get("inst_type")
            if "tradable" not in row and "tradable" in cr:
                row["tradable"] = cr.get("tradable")
            if row.get("leverage") in (None, "", 0) and cr.get("leverage") is not None:
                row["leverage"] = cr.get("leverage")

    def _persist_runtime_state(self) -> None:
        try:
            atomic_write_json(
                self.paths.data_dir / "runtime_state.json",
                {
                    "active_scheme_id": self.active_scheme_id,
                    "activated_symbols": list(getattr(self, "_activated_symbols", []) or []),
                    "updated_at": utc_iso(),
                    "updated_at_ms": now_ms(),
                },
            )
        except Exception as exc:
            self._log_throttled("persist_state", "保存运行状态失败", {"error": str(exc)}, category="errors", level="WARNING")

    def _log_throttled(self, key: str, message: str, data: Optional[Dict[str, Any]] = None, *, category: str = "errors", level: str = "WARNING", interval: float = 30.0) -> None:
        now = time.time()
        last = self._throttle.get(key, 0.0)
        if now - last < interval:
            return
        self._throttle[key] = now
        try:
            self.logger.log(category, message, data, level)
        except Exception:
            pass

    def _active_scheme(self) -> Optional[Dict[str, Any]]:
        sid = self.active_scheme_id
        if not sid:
            return None
        try:
            return self.repository.get_scheme(sid)
        except SchemeNotFoundError:
            return None
        except Exception as exc:
            self._log_throttled("active_scheme", "读取当前方案失败", {"scheme_id": sid, "error": str(exc)})
            return None

    @staticmethod
    def _valid_scheme_id(scheme_id: Any) -> str:
        sid = str(scheme_id or "").strip()
        if not SCHEME_ID_RE.match(sid):
            raise LiveError("方案不存在：%s" % (sid or "(空)"), "SCHEME_NOT_FOUND", 404)
        return sid

    def _get_scheme_or_404(self, scheme_id: Any) -> Dict[str, Any]:
        sid = str(scheme_id or "").strip()
        if not sid:
            raise LiveError("缺少方案 ID", "INVALID_ARGUMENT", 400)
        self._valid_scheme_id(sid)
        try:
            return self.repository.get_scheme(sid)
        except SchemeNotFoundError:
            raise LiveError("方案不存在：%s" % sid, "SCHEME_NOT_FOUND", 404)
        except RepositoryError as exc:
            raise LiveError("读取方案失败：%s" % exc, "SCHEME_READ_FAILED", 500)
        except Exception as exc:
            self.logger.error("errors", "读取方案异常", {"scheme_id": sid, "error": str(exc)})
            raise LiveError("读取方案失败", "SCHEME_READ_FAILED", 500)

    def _known_symbols(self) -> List[str]:
        return list(self.symbol_list)

    # ------------------------------------------------------------------ 启动 / 停止
    def start(self) -> "AppController":
        with self._mode_lock:
            if self._started:
                return self
            self._started = True
            self.logger.info(
                "system",
                "TradingFlow 启动（v%s，模式 %s，数据源 %s）" % (__version__, self.mode, self._data_source_active()),
                {"mode": self.mode, "data_dir": str(self.paths.data_dir), "active_scheme_id": self.active_scheme_id, "version": __version__},
            )
            if self.mode == "live":
                self._start_live(raise_on_error=False)
            self._auto_seed_backtest()
            return self

    def _auto_seed_backtest(self) -> None:
        try:
            if not bool(self.app_config.get("auto_run_first_backtest", True)):
                return
            sid = self.active_scheme_id
            if not sid:
                return
            try:
                latest = self.repository.latest_result(sid)
            except Exception:
                latest = None
            if latest is not None:
                return
            self.logger.info("backtest", "首次启动：当前方案无回测结果，自动运行一次 seed 回测", {"scheme_id": sid, "source": "auto_seed"})
            try:
                result = self.run_backtest({"scheme_id": sid, "source": None})
                self.logger.info("backtest", "首次启动 seed 回测完成", {"scheme_id": sid, "result_id": (result or {}).get("result_id"), "metrics": (result or {}).get("metrics")})
            except Exception as exc:
                self.logger.error("errors", "首次启动 seed 回测失败（不影响启动）", {"scheme_id": sid, "error": str(getattr(exc, "message", exc))})
        except Exception as exc:
            self.logger.error("errors", "首次启动 seed 回测异常（不影响启动）", {"error": str(exc)})

    # ------------------------------------------------------------------ 实盘引擎管理
    def _live_cfg(self) -> Dict[str, Any]:
        return self.config.live() or {}

    def _exchanges_cfg(self) -> Dict[str, Any]:
        return self.config.exchanges() or {}

    def _adapter_id(self) -> str:
        live_cfg = self._live_cfg()
        exch = self._exchanges_cfg()
        return str(live_cfg.get("adapter") or exch.get("default") or "paper")

    def _adapter_static_info(self) -> Dict[str, Any]:
        adapter_id = self._adapter_id()
        exch = self._exchanges_cfg()
        cfg = ((exch.get("adapters") or {}).get(adapter_id) or {}) if isinstance(exch.get("adapters"), dict) else {}
        info: Dict[str, Any] = {
            "adapter_id": adapter_id,
            "display_name": cfg.get("display_name") or adapter_id,
            "environment": "simulated",
            "is_simulated": True,
            "is_real_money": False,
            "connected": False,
            "supports_websocket": bool(cfg.get("use_websocket", False)),
        }
        if adapter_id == "okx":
            env = str(cfg.get("environment") or "demo").lower()
            info["environment"] = env
            info["is_simulated"] = False
            info["is_real_money"] = env == "live"
        elif cfg.get("environment"):
            info["environment"] = str(cfg.get("environment"))
        if self.engine_error:
            info["error"] = self.engine_error
        return info

    def _adapter_is_real_money(self) -> bool:
        engine = self.engine
        if engine is not None:
            try:
                return bool(getattr(engine.adapter, "is_real_money", False))
            except Exception:
                pass
        return bool(self._adapter_static_info().get("is_real_money"))

    def _env_gate_status(self) -> Tuple[bool, str, str, str]:
        """返回 (gate_ok, env_var, env_value, reason)。非真实资金恒 True。"""
        safety = (self._live_cfg().get("safety") or {}) if isinstance(self._live_cfg().get("safety"), dict) else {}
        env_var = str(safety.get("real_money_env_var") or DEFAULT_REAL_MONEY_ENV_VAR)
        env_value = str(safety.get("real_money_env_value") or DEFAULT_REAL_MONEY_ENV_VALUE)
        if not self._adapter_is_real_money():
            return True, env_var, env_value, "not_real_money"
        if os.environ.get(env_var) == env_value:
            return True, env_var, env_value, "env_gate_satisfied"
        return False, env_var, env_value, "env_gate_missing"

    def _build_live_engine(self) -> Tuple[LiveEngine, str]:
        live_cfg = self._live_cfg()
        exch = self._exchanges_cfg()
        adapter_id = self._adapter_id()
        adapters_cfg = exch.get("adapters") or {}
        adapter_cfg = adapters_cfg.get(adapter_id) if isinstance(adapters_cfg, dict) else None
        if adapter_cfg is None:
            raise LiveError("未配置的交易适配器：%s" % adapter_id, "ADAPTER_NOT_CONFIGURED", 400)
        if adapter_id == "paper":
            merged: Dict[str, Any] = dict(adapter_cfg)
            merged.update(live_cfg.get("paper") or {})
            adapter_config = merged
        else:
            adapter_config = dict(adapter_cfg)
        try:
            adapter = self.adapter_registry.create(adapter_id, adapter_config, self.symbols, logger=self.logger)
        except Exception as exc:
            raise LiveError("创建交易适配器失败：%s" % (getattr(exc, "message", None) or str(exc)), code=str(getattr(exc, "code", "") or "ADAPTER_CREATE_FAILED"), status=503) from exc
        self.logger.info("system", "创建实盘引擎（%s）" % adapter_id, {"adapter": adapter_id, "environment": getattr(adapter, "environment", None), "is_real_money": bool(getattr(adapter, "is_real_money", False))})
        try:
            engine = LiveEngine(
                adapter=adapter,
                symbols=self.symbols,
                live_config=live_cfg,
                risk_config=self.config.risk(),
                factor_engine=self.factor_engine,
                repository=self.repository,
                logger=self.logger,
                scheme_id=self.active_scheme_id,
                scheme=self._active_scheme(),
                scheme_provider=self._active_scheme,
            )
        except Exception:
            try:
                adapter.disconnect()
            except Exception:
                pass
            raise
        return engine, adapter_id

    def _start_live(self, *, raise_on_error: bool = False) -> Optional[LiveEngine]:
        """启动（或重启）实盘引擎；master/auto 恒为 off。调用方需持有 _mode_lock。"""
        old = self.engine
        if old is not None:
            try:
                old.stop()
            except Exception as exc:
                # 旧引擎无法可靠停止时不得再创建新引擎，避免两个引擎并行操作同一账户。
                try:
                    old.armed = False
                    old.auto_trading = False
                    old.adapter.disconnect()
                except Exception:
                    pass
                self.logger.error("errors", "停止旧实盘引擎异常", {"error": str(exc)})
                message = "停止旧实盘引擎失败，未创建新引擎：%s" % exc
                with self._state_lock:
                    self.engine = None
                    self.engine_error = message
                    self.engine_error_code = "LIVE_ENGINE_STOP_FAILED"
                if raise_on_error:
                    raise LiveError(message, "LIVE_ENGINE_STOP_FAILED", 503) from exc
                return None
            with self._state_lock:
                self.engine = None
        self.engine_error = None
        self.engine_error_code = None
        new_engine: Optional[LiveEngine] = None
        adapter_id = self._adapter_id()
        try:
            new_engine, adapter_id = self._build_live_engine()
            new_engine.start()
            with self._state_lock:
                self.engine = new_engine
                self.engine_error = None
                self.engine_error_code = None
            self._spark_cache = None
            return new_engine
        except Exception as exc:
            message = str(getattr(exc, "message", None) or str(exc) or "实盘引擎启动失败")
            code = str(getattr(exc, "code", "") or "LIVE_ENGINE_UNAVAILABLE")
            if new_engine is not None:
                try:
                    new_engine.armed = False
                    new_engine.auto_trading = False
                    new_engine.stop()
                except Exception:
                    pass
            with self._state_lock:
                self.engine = None
                self.engine_error = message
                self.engine_error_code = code
            self.logger.error("errors", "实盘引擎启动失败（已降级为仅缓存/只读，未开启任何交易）", {"adapter": adapter_id, "code": code, "error": message})
            if raise_on_error:
                status = map_error_status(code, default=503)
                raise LiveError(message, code=code, status=status)
            return None

    def _stop_live(self) -> None:
        with self._state_lock:
            old = self.engine
            self.engine = None
        if old is not None:
            try:
                old.stop()
            except Exception as exc:
                self.logger.error("errors", "停止实盘引擎异常", {"error": str(exc)})
        self._spark_cache = None

    # ------------------------------------------------------------------ 模式切换
    def set_mode(self, mode: Any) -> Dict[str, Any]:
        mode = str(mode or "").strip().lower()
        if mode not in ("live", "backtest"):
            raise LiveError("不支持的模式：%s（仅 live / backtest）" % (mode or "(空)"), "INVALID_MODE", 400)
        with self._mode_lock:
            if mode == "backtest":
                if self.mode == "backtest" and self.engine is None:
                    return {"mode": self.mode, "active_scheme_id": self.active_scheme_id, "snapshot": self.snapshot()}
                old = self.engine
                with self._state_lock:
                    self.engine = None
                    self.mode = "backtest"
                if old is not None:
                    try:
                        old.stop()
                    except Exception as exc:
                        try:
                            old.armed = False
                            old.auto_trading = False
                            old.adapter.disconnect()
                        except Exception:
                            pass
                        self.logger.error("errors", "切换到回测模式时停止实盘引擎异常", {"error": str(exc)})
                self.engine_error = None
                self.engine_error_code = None
                self._spark_cache = None
                self.logger.info("system", "已切换到回测模式：实盘引擎已停止、适配器已断开，实盘总开关/自动交易已复位关闭", {"mode": "backtest"})
                return {"mode": self.mode, "active_scheme_id": self.active_scheme_id, "snapshot": self.snapshot()}
            # 同模式重复调用是幂等的：不得停止/重建正在运行的引擎。
            if self.mode == "live" and self.engine is not None:
                return {"mode": self.mode, "active_scheme_id": self.active_scheme_id, "snapshot": self.snapshot()}
            # mode == "live"：确需启动时统一走 _start_live，保证先 stop+join 旧引擎。
            was_mode = self.mode
            try:
                engine = self._start_live(raise_on_error=True)
                adapter_id = str(getattr(getattr(engine, "adapter", None), "adapter_id", "") or self._adapter_id())
            except Exception as exc:
                if isinstance(exc, LiveError):
                    raise
                message = str(getattr(exc, "message", None) or str(exc) or "实盘引擎启动失败")
                code = str(getattr(exc, "code", "") or "LIVE_ENGINE_UNAVAILABLE")
                self.logger.error("errors", "切换到实盘模式失败", {"adapter": self._adapter_id(), "code": code, "error": message})
                raise LiveError(message, code=code, status=map_error_status(code, default=503)) from exc
            with self._state_lock:
                self.mode = "live"
                self.engine_error = None
                self.engine_error_code = None
            self._spark_cache = None
            self.logger.info("system", "已切换到实盘模式（%s）：实盘总开关/自动交易保持关闭" % adapter_id, {"mode": "live", "adapter": adapter_id, "environment": getattr(engine.adapter, "environment", None), "was_mode": was_mode})
            return {"mode": self.mode, "active_scheme_id": self.active_scheme_id, "snapshot": self.snapshot()}

    # ------------------------------------------------------------------ 快照 / bootstrap
    def _data_source_active(self) -> str:
        try:
            return str((self.config.data_sources() or {}).get("active") or "synthetic")
        except Exception:
            return "synthetic"

    # ------------------------------------------------------------------ 回测数据源（v4.3：默认同步实盘 OKX 行情）
    def _data_source_rows(self) -> List[Dict[str, Any]]:
        try:
            rows = self.data_registry.list_sources()
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
        except Exception:
            pass
        return []

    def _resolve_backtest_source(self, explicit: Any = None) -> str:
        """回测数据源解析：显式参数 → backtest.json.source →（OKX 实盘）自动 okx → active。"""
        if isinstance(explicit, str) and explicit.strip():
            return explicit.strip()
        try:
            src = str((self.config.backtest() or {}).get("source") or "").strip()
            if src:
                return src
        except Exception:
            pass
        try:
            sources = (self.config.data_sources() or {}).get("sources") or {}
            if isinstance(sources, dict) and "okx" in sources and self._adapter_id() == "okx":
                return "okx"
        except Exception:
            pass
        return self._data_source_active()

    def get_backtest_source(self) -> Dict[str, Any]:
        """回测/回测图表当前使用的行情数据源（v4.3：OKX 实盘行情自动同步）。"""
        selected = self._resolve_backtest_source()
        rows = self._data_source_rows()
        options = []
        row: Optional[Dict[str, Any]] = None
        for item in rows:
            rid = str(item.get("id") or item.get("source_id") or "")
            if not rid:
                continue
            opt = {
                "id": rid,
                "display_name": str(item.get("display_name") or rid),
                "is_demo": bool(item.get("is_demo") or rid == "synthetic"),
            }
            options.append(opt)
            if rid == selected:
                row = opt
        if row is None:
            display = "OKX 实盘行情（同步实盘）" if selected == "okx" else ("合成演示数据" if selected == "synthetic" else selected)
            row = {"id": selected, "display_name": display, "is_demo": selected == "synthetic"}
        try:
            adapter_id = self._adapter_id()
        except Exception:
            adapter_id = ""
        try:
            cfg_src = str((self.config.backtest() or {}).get("source") or "").strip()
        except Exception:
            cfg_src = ""
        is_demo = bool(row.get("is_demo")) or selected == "synthetic"
        live_sync = bool(selected == "okx" and adapter_id == "okx")
        reason = "explicit" if cfg_src else ("live_sync_okx" if live_sync else "active_fallback")
        return {
            "ok": True,
            "source": selected,
            "display_name": row.get("display_name") or selected,
            "is_demo": is_demo,
            "live_sync": live_sync,
            "auto": not bool(cfg_src),
            "reason": reason,
            "adapter_id": adapter_id,
            "options": options,
        }

    def set_backtest_source(self, payload: Any) -> Dict[str, Any]:
        """设置回测/回测图表数据源（空或 auto 表示恢复自动：OKX 实盘时自动 okx）。"""
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        raw = str(payload.get("source") or "").strip()
        source = "" if raw.lower() in ("", "auto") else raw
        if source:
            valid = {str(row.get("id") or row.get("source_id")) for row in self._data_source_rows()}
            if source not in valid:
                raise LiveError("未知数据源：%s" % source, "INVALID_SOURCE", 400)
        try:
            cfg = dict(self.config.backtest() or {})
            cfg["source"] = source or None
            self.config.save("backtest", cfg)
        except Exception as exc:
            raise LiveError("保存回测数据源设置失败：%s" % type(exc).__name__, "CONFIG_SAVE_FAILED", 500) from exc
        with self._cache_lock:
            self._klines_cache.clear()
        self.logger.info("system", "回测数据源已设置：%s" % (source or "自动（跟随实盘 OKX）"), {"source": source or "", "mode": self.mode})
        out = self.get_backtest_source()
        out["saved"] = True
        return out

    def _risk_stub_snapshot(self) -> Dict[str, Any]:
        if self._risk_stub is None:
            try:
                cfg = dict(self.config.risk() or {})
                paper = self._live_cfg().get("paper") or {}
                cfg.setdefault("leverage", float(paper.get("leverage") or 5.0))
                stub = RiskManager(cfg, logger=self.logger)
                stub.start(0.0)
                self._risk_stub = stub
            except Exception as exc:
                self._log_throttled("risk_stub", "构造风控只读快照失败", {"error": str(exc)})
                return {
                    "halted": False,
                    "halt_code": None,
                    "halt_reason": None,
                    "drawdown_pct": 0.0,
                    "peak_equity": 0.0,
                    "current_equity": 0.0,
                    "consecutive_losses": 0,
                    "orders_last_minute": 0,
                    "stop_loss_enabled": bool((self.config.risk() or {}).get("stop_loss_enabled", False)),
                    "stop_loss_pct": float((self.config.risk() or {}).get("stop_loss_pct") or 0.0),
                    "take_profit_enabled": bool((self.config.risk() or {}).get("take_profit_enabled", False)),
                    "take_profit_pct": float((self.config.risk() or {}).get("take_profit_pct") or 0.0),
                    "limits": {},
                }
        try:
            snap = self._risk_stub.snapshot()
            return dict(snap) if isinstance(snap, dict) else {}
        except Exception:
            return {}

    def _snapshot_backtest(self) -> Dict[str, Any]:
        now = now_ms()
        scheme = self._active_scheme()
        adapter = self._adapter_static_info()
        adapter["connected"] = False
        return {
            "mode": "backtest",
            "server_time_ms": now,
            "clock_time_ms": now,
            "clock_mode": "real",
            "live": {"armed": False, "auto_trading": False},
            "adapter": adapter,
            "active_scheme_id": self.active_scheme_id,
            "active_scheme_name": (scheme or {}).get("name") if scheme else None,
            "tickers": {},
            "account": None,
            "positions": [],
            "orders": [],
            "recent_orders": [],
            "risk": self._risk_stub_snapshot(),
            "signals": {},
            "last_signal": None,
            "updated_at_ms": now,
            "engine_running": False,
            "strategy": {
                "timeframe": (scheme or {}).get("timeframe") if scheme else None,
                "symbols": list((scheme or {}).get("symbols") or []) if scheme else [],
                "auto_trading": False,
                "armed": False,
                "poll_interval_ms": int((self._live_cfg().get("strategy") or {}).get("poll_interval_ms") or 500),
                "last_eval_ms": 0,
            },
            "last_error": None,
            # API 延迟统一字段（无引擎/回测时明确为 None + 离线来源）
            "api_latency_ms": None,
            "api_latency_at_ms": None,
            "api_latency_source": "回测离线",
            "api_latency_ok": False,
        }

    def _apply_latency_fields(self, snap: Dict[str, Any], *, engine: Any = None, mode: str = "live") -> Dict[str, Any]:
        """统一填充 snapshot 的 API 延迟字段。

        * live + engine：取适配器最近一次实测延迟（OKX REST / Paper 本地），不额外发请求；
        * backtest：ms=None，来源「回测离线」；live 但引擎不可用：ms=None，来源「未连接」。
        """
        if mode == "live" and engine is not None:
            adapter = getattr(engine, "adapter", None)
            aid = str(getattr(adapter, "adapter_id", "") or "")
            if aid == "okx":
                src = "OKX REST"
            elif aid == "paper" or bool(getattr(adapter, "is_simulated", False)):
                src = "Paper 本地"
            else:
                src = "交易所 REST"
            raw = getattr(adapter, "last_latency_ms", None)
            ms: Optional[float] = None
            if raw is not None:
                try:
                    ms = round(float(raw), 1)
                except (TypeError, ValueError):
                    ms = None
            raw_at = getattr(adapter, "last_latency_at_ms", 0) or 0
            at: Optional[int] = None
            if ms is not None:
                try:
                    at = int(raw_at) if int(raw_at) > 0 else None
                except (TypeError, ValueError):
                    at = None
            ok = bool(ms is not None and getattr(adapter, "last_latency_ok", False))
            snap["api_latency_ms"] = ms
            snap["api_latency_at_ms"] = at
            snap["api_latency_source"] = src
            snap["api_latency_ok"] = ok
        else:
            snap["api_latency_ms"] = None
            snap["api_latency_at_ms"] = None
            snap["api_latency_source"] = "回测离线" if mode == "backtest" else "未连接"
            snap["api_latency_ok"] = False
        return snap

    def snapshot(self) -> Dict[str, Any]:
        with self._state_lock:
            mode = self.mode
            engine = self.engine
            active_id = self.active_scheme_id
        if mode == "live" and engine is not None:
            snap_engine = engine
            try:
                snap = engine.snapshot()
            except Exception as exc:
                self.logger.error("errors", "生成实盘快照异常", {"error": str(exc)})
                snap = self._snapshot_backtest()
                snap["mode"] = "live"
                snap_engine = None
            snap["mode"] = "live"
            snap["active_scheme_id"] = active_id
            scheme = self._active_scheme()
            if scheme is not None:
                snap["active_scheme_name"] = scheme.get("name")
                if isinstance(snap.get("strategy"), dict):
                    snap["strategy"]["timeframe"] = scheme.get("timeframe")
                    snap["strategy"]["symbols"] = list(scheme.get("symbols") or [])
            return self._annotate_risk_snapshot(self._apply_latency_fields(snap, engine=snap_engine, mode="live"))
        snap = self._snapshot_backtest()
        snap["mode"] = mode
        snap["active_scheme_id"] = active_id
        if mode == "live":
            # 实盘模式但引擎启动失败（如 OKX 缺凭证/网络不可达）：保留模式与错误信息，不崩溃
            if self.engine_error:
                snap["adapter"]["error"] = self.engine_error
                snap["last_error"] = self.engine_error
            snap["engine_running"] = False
            snap["live"] = {"armed": False, "auto_trading": False}
        return self._annotate_risk_snapshot(self._apply_latency_fields(snap, engine=None, mode=mode))

    def _annotate_risk_snapshot(self, snap: Dict[str, Any]) -> Dict[str, Any]:
        """v5.2：给 snapshot.risk 注入 locked / 新限速字段 / OKX 极限元数据（只读视图）。"""
        try:
            risk = snap.get("risk") if isinstance(snap, dict) else None
            if not isinstance(risk, dict):
                return snap
            cfg = self.config.risk() or {}
            settings = merge_risk_settings(cfg)
            risk["locked"] = bool(cfg.get(RISK_LOCKED_KEY, False))
            risk["okx_order_limits"] = copy.deepcopy(OKX_ORDER_LIMITS)
            limits = risk.get("limits") if isinstance(risk.get("limits"), dict) else {}
            limits.setdefault("max_orders_per_second", settings.get("max_orders_per_second"))
            limits.setdefault("max_orders_per_minute", settings.get("max_orders_per_minute"))
            limits.setdefault("breaker_cooldown_seconds", settings.get("breaker_cooldown_seconds"))
            risk["limits"] = limits
            risk.setdefault("orders_last_second", 0)
        except Exception:
            pass
        return snap

    def get_snapshot(self) -> Dict[str, Any]:
        return {"mode": self.mode, "snapshot": self.snapshot()}

    def bootstrap(self) -> Dict[str, Any]:
        live_cfg = self._live_cfg()
        safety = live_cfg.get("safety") if isinstance(live_cfg.get("safety"), dict) else {}
        paper = live_cfg.get("paper") if isinstance(live_cfg.get("paper"), dict) else {}
        gate_ok, env_var, env_value, gate_reason = self._env_gate_status()
        snap = self.snapshot()
        live_state = snap.get("live") or {"armed": False, "auto_trading": False}
        adapter_info = snap.get("adapter") or self._adapter_static_info()
        scheme = self._active_scheme()
        schemes = self._safe_list_schemes()
        latest = None
        if self.active_scheme_id:
            try:
                latest = self.repository.latest_result(self.active_scheme_id)
            except Exception:
                latest = None
        indicators: List[Dict[str, Any]] = []
        try:
            indicators = self.indicators.list_indicators()
        except Exception as exc:
            self._log_throttled("bootstrap_indicators", "读取指标列表失败", {"error": str(exc)})
        try:
            adapters = self._decorate_adapters(self.adapter_registry.list_adapters())
        except Exception as exc:
            self._log_throttled("bootstrap_adapters", "读取适配器列表失败", {"error": str(exc)})
            adapters = []
        try:
            data_sources = self.data_registry.list_sources()
        except Exception as exc:
            self._log_throttled("bootstrap_sources", "读取数据源列表失败", {"error": str(exc)})
            data_sources = []
        try:
            ui = self.config.ui()
        except Exception:
            ui = {}
        try:
            favorites = self.config.favorites()
        except Exception:
            favorites = {"groups": [], "items": {}}
        return {
            "version": __version__,
            "release_name": RELEASE_NAME,
            "app": {"name": APP_NAME, "tagline": APP_TAGLINE, "version": __version__, "release_name": RELEASE_NAME},
            "mode": self.mode,
            "active_scheme_id": self.active_scheme_id,
            "active_scheme": scheme,
            "schemes": schemes,
            "ui": ui,
            "favorites": favorites,
            "symbols": copy.deepcopy(self.symbols),
            "catalog": copy.deepcopy(self.catalog.summary()),
            "indicators": indicators,
            "adapters": adapters,
            "data_sources": data_sources,
            "data_source": {"active": self._data_source_active(), "is_demo": self._data_source_active() == "synthetic"},
            "backtest_source": self.get_backtest_source(),
            "backtest": self.config.backtest(),
            "risk": merge_risk_settings(self.config.risk()),
            "live": {
                "confirm_phrase": str(safety.get("confirm_phrase") or DEFAULT_CONFIRM_PHRASE),
                "require_typed_confirmation": bool(safety.get("require_typed_confirmation", True)),
                "real_money_env_var": env_var,
                "real_money_env_value": env_value,
                "env_gate_ok": bool(gate_ok),
                "env_gate_reason": gate_reason,
                "adapter": adapter_info.get("adapter_id") or self._adapter_id(),
                "environment": adapter_info.get("environment"),
                "is_real_money": bool(adapter_info.get("is_real_money", False)),
                "is_simulated": bool(adapter_info.get("is_simulated", True)),
                "armed": bool(live_state.get("armed", False)),
                "auto_trading": bool(live_state.get("auto_trading", False)),
                "strategy": copy.deepcopy(live_cfg.get("strategy") or {}),
                "safety": copy.deepcopy(safety),
                "paper": {k: paper.get(k) for k in ("initial_balance", "leverage", "taker_fee_rate", "maker_fee_rate", "time_scale") if k in paper},
            },
            "fee_defaults": {
                "taker_fee_rate": float(paper.get("taker_fee_rate") or 0.0005),
                "maker_fee_rate": float(paper.get("maker_fee_rate") or 0.0002),
                "leverage": float(paper.get("leverage") or 5.0),
                "slippage_bps": float(paper.get("slippage_bps") or 0.8),
            },
            "latest_result": latest,
            "snapshot": snap,
            "paths": self.paths.to_public_dict(),
            "server_time_ms": now_ms(),
            "clock_mode": snap.get("clock_mode", "real"),
            "data_dir": str(self.paths.data_dir),
            "server": {"host": str(self.app_config.get("host") or "127.0.0.1"), "port": int(self.app_config.get("port") or 8765)},
        }

    def _safe_list_schemes(self) -> List[Dict[str, Any]]:
        try:
            return list(self.repository.list_schemes() or [])
        except Exception as exc:
            self._log_throttled("list_schemes", "读取方案列表失败", {"error": str(exc)})
            return []

    # ------------------------------------------------------------------ 元信息列表
    def list_indicators(self) -> Dict[str, Any]:
        try:
            rows = list(self.indicators.list_indicators() or [])
        except Exception as exc:
            self.logger.error("errors", "读取指标列表失败", {"error": str(exc)})
            raise LiveError("读取指标列表失败", "INDICATORS_UNAVAILABLE", 500)
        return {"indicators": rows, "items": rows, "count": len(rows)}

    def list_adapters(self) -> Dict[str, Any]:
        try:
            rows = self._decorate_adapters(self.adapter_registry.list_adapters() or [])
        except Exception as exc:
            self._log_throttled("list_adapters", "读取适配器列表失败", {"error": str(exc)})
            rows = []
        exch = self._exchanges_cfg()
        return {
            "adapters": rows,
            "exchanges": rows,
            "default": exch.get("default") or "paper",
            "active": self._adapter_id(),
            "mode": self.mode,
            "count": len(rows),
        }

    def _decorate_adapters(self, rows: Any) -> List[Dict[str, Any]]:
        """把 exchanges.json 中当前 environment 覆盖到适配器元信息（bootstrap / 列表 / UI 一致）。

        注册表只能看到适配器类的默认环境（如 OKX 默认 demo），当用户把 environment 改为 live 时，
        列表接口也应如实显示 live / is_real_money，否则会误导安全确认界面。
        """
        exch = self._exchanges_cfg()
        adapters_cfg = exch.get("adapters") if isinstance(exch.get("adapters"), dict) else {}
        out: List[Dict[str, Any]] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            info = dict(row)
            aid = str(info.get("id") or info.get("adapter_id") or "")
            cfg = adapters_cfg.get(aid) if isinstance(adapters_cfg.get(aid), dict) else {}
            if aid == "okx":
                env = str(cfg.get("environment") or info.get("environment") or "demo").lower()
                info["environment"] = env
                info["is_simulated"] = False
                info["is_real_money"] = env == "live"
            elif aid == "paper":
                info["environment"] = "simulated"
                info["is_simulated"] = True
                info["is_real_money"] = False
            elif cfg.get("environment"):
                info["environment"] = str(cfg.get("environment"))
            out.append(info)
        return out

    def list_data_sources(self) -> Dict[str, Any]:
        try:
            rows = list(self.data_registry.list_sources() or [])
        except Exception as exc:
            self._log_throttled("list_data_sources", "读取数据源列表失败", {"error": str(exc)})
            rows = []
        return {"data_sources": rows, "items": rows, "active": self._data_source_active(), "count": len(rows)}

    # ------------------------------------------------------------------ 方案 CRUD / 导入导出
    @staticmethod
    def _extract_scheme(payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        inner = payload.get("scheme")
        if isinstance(inner, dict):
            return dict(inner)
        return dict(payload)

    def _validate_scheme_errors(self, scheme: Dict[str, Any]) -> List[str]:
        try:
            validate = getattr(self.factor_engine, "validate_scheme", None)
            if validate is None:
                return []
            try:
                errors = validate(scheme, self._known_symbols())
            except TypeError:
                errors = validate(scheme)
            return [str(e) for e in (errors or [])]
        except FactorValidationError as exc:
            return [str(e) for e in (getattr(exc, "errors", None) or [str(exc)])]
        except Exception as exc:
            return ["方案校验异常：%s" % exc]

    def validate_scheme(self, payload: Any) -> Dict[str, Any]:
        scheme = self._extract_scheme(payload)
        errors = self._validate_scheme_errors(scheme)
        return {"valid": len(errors) == 0, "errors": errors, "warnings": []}

    @staticmethod
    def _stamp_scheme(scheme: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(scheme)
        now = now_ms()
        out["updated_at"] = utc_iso(now)
        out["updated_at_ms"] = now
        out.setdefault("schema_version", 1)
        return out

    def _rebaseline_engine_scheme(self, scheme_id: str, scheme: Dict[str, Any]) -> None:
        engine = self.engine
        if engine is None or scheme_id != self.active_scheme_id:
            return
        try:
            engine.set_scheme(scheme_id, scheme)
        except Exception as exc:
            self.logger.error("errors", "更新引擎当前方案失败", {"scheme_id": scheme_id, "error": str(exc)})

    def list_schemes(self) -> Dict[str, Any]:
        return {"schemes": self._safe_list_schemes(), "active_scheme_id": self.active_scheme_id}

    def get_scheme(self, scheme_id: Any) -> Dict[str, Any]:
        scheme = self._get_scheme_or_404(scheme_id)
        return {"scheme": scheme, "active_scheme_id": self.active_scheme_id}

    def save_scheme(self, payload: Any) -> Dict[str, Any]:
        scheme = self._extract_scheme(payload)
        errors = self._validate_scheme_errors(scheme)
        if errors:
            raise LiveError("方案校验失败：" + "；".join(errors[:3]), "SCHEME_INVALID", 400, {"errors": errors})
        sid = str(scheme.get("id") or "").strip()
        existing = False
        try:
            self.repository.get_scheme(sid)
            existing = True
        except SchemeNotFoundError:
            existing = False
        except Exception:
            existing = False
        stamped = self._stamp_scheme(scheme)
        try:
            saved = self.repository.save_scheme(stamped)
        except FactorValidationError as exc:
            errs = [str(e) for e in (getattr(exc, "errors", None) or [str(exc)])]
            raise LiveError("方案校验失败：" + "；".join(errs[:3]), "SCHEME_INVALID", 400, {"errors": errs})
        except RepositoryError as exc:
            raise LiveError("保存方案失败：%s" % exc, "SCHEME_SAVE_FAILED", 400)
        if not isinstance(saved, dict):
            saved = stamped
        if sid == self.active_scheme_id:
            self._rebaseline_engine_scheme(sid, saved)
        self.logger.info("system", "方案已%s：%s" % ("创建" if not existing else "更新", saved.get("name") or sid), {"scheme_id": sid, "name": saved.get("name"), "new": not existing, "active": sid == self.active_scheme_id})
        return {
            "scheme": saved,
            "schemes": self._safe_list_schemes(),
            "active_scheme_id": self.active_scheme_id,
            "created": not existing,
        }

    def delete_scheme(self, scheme_id: Any) -> Dict[str, Any]:
        sid = self._valid_scheme_id(scheme_id)
        try:
            self.repository.get_scheme(sid)
        except SchemeNotFoundError:
            raise LiveError("方案不存在：%s" % sid, "SCHEME_NOT_FOUND", 404)
        if sid == self.active_scheme_id:
            raise LiveError("当前激活方案不能删除，请先切换到其他方案", "ACTIVE_SCHEME", 409)
        if len(self._safe_list_schemes()) <= 1:
            raise LiveError("至少保留一个方案，无法删除最后一个方案", "LAST_SCHEME", 409)
        try:
            self.repository.delete_scheme(sid)
        except SchemeNotFoundError:
            raise LiveError("方案不存在：%s" % sid, "SCHEME_NOT_FOUND", 404)
        except RepositoryError as exc:
            raise LiveError("删除方案失败：%s" % exc, "SCHEME_DELETE_FAILED", 500)
        self.logger.info("system", "方案已删除：%s" % sid, {"scheme_id": sid})
        return {"deleted": sid, "schemes": self._safe_list_schemes(), "active_scheme_id": self.active_scheme_id}

    def export_scheme(self, scheme_id: Any) -> Dict[str, Any]:
        sid = self._valid_scheme_id(scheme_id)
        try:
            payload = self.repository.export_scheme(sid)
        except SchemeNotFoundError:
            raise LiveError("方案不存在：%s" % sid, "SCHEME_NOT_FOUND", 404)
        except Exception as exc:
            raise LiveError("导出方案失败：%s" % exc, "SCHEME_EXPORT_FAILED", 500)
        if not isinstance(payload, dict):
            raise LiveError("导出方案失败：仓库返回格式异常", "SCHEME_EXPORT_FAILED", 500)
        return payload

    def import_scheme(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        raw = payload.get("payload", payload) if "payload" in payload else payload
        overwrite = bool(payload.get("overwrite", False)) if "payload" in payload else False
        scheme = self._extract_scheme(raw)
        errors = self._validate_scheme_errors(scheme)
        if errors:
            raise LiveError("导入方案校验失败：" + "；".join(errors[:3]), "SCHEME_INVALID", 400, {"errors": errors})
        sid = str(scheme.get("id") or "").strip()
        existed = False
        try:
            self.repository.get_scheme(sid)
            existed = True
        except SchemeNotFoundError:
            existed = False
        except Exception:
            existed = False
        stamped = self._stamp_scheme(scheme)
        try:
            saved = self.repository.import_scheme(stamped, overwrite=overwrite)
        except SchemeExistsError:
            raise LiveError("方案 %s 已存在；如需覆盖请传 overwrite=true" % sid, "SCHEME_EXISTS", 409, {"scheme_id": sid})
        except FactorValidationError as exc:
            errs = [str(e) for e in (getattr(exc, "errors", None) or [str(exc)])]
            raise LiveError("导入方案校验失败：" + "；".join(errs[:3]), "SCHEME_INVALID", 400, {"errors": errs})
        except RepositoryError as exc:
            raise LiveError("导入方案失败：%s" % exc, "SCHEME_IMPORT_FAILED", 400)
        if not isinstance(saved, dict):
            saved = stamped
        if sid == self.active_scheme_id:
            self._rebaseline_engine_scheme(sid, saved)
        overwritten = bool(existed and overwrite)
        self.logger.info("system", "方案已导入：%s%s" % (saved.get("name") or sid, "（覆盖）" if overwritten else ""), {"scheme_id": sid, "overworked": overwritten, "overwritten": overwritten})
        return {
            "scheme": saved,
            "overwritten": overwritten,
            "id": sid,
            "schemes": self._safe_list_schemes(),
            "active_scheme_id": self.active_scheme_id,
        }

    def select_strategy(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        sid = str(payload.get("scheme_id") or payload.get("id") or payload.get("active_scheme_id") or "").strip()
        if not sid:
            raise LiveError("缺少 scheme_id", "INVALID_ARGUMENT", 400)
        scheme = self._get_scheme_or_404(sid)
        engine = self.engine
        # live 下切换方案：先关闭自动交易（保持既有 armed 状态，由用户决定），再切换并重新观察
        if engine is not None:
            try:
                if engine.live_state().get("auto_trading"):
                    engine.set_auto(False)
            except Exception as exc:
                self.logger.error("errors", "切换方案时关闭自动交易异常", {"error": str(exc)})
        with self._state_lock:
            self.active_scheme_id = sid
        self._persist_runtime_state()
        if engine is not None:
            try:
                engine.set_scheme(sid, scheme)
            except Exception as exc:
                self.logger.error("errors", "切换引擎方案异常", {"scheme_id": sid, "error": str(exc)})
        self.logger.info("system", "当前方案已切换：%s（%s）" % (scheme.get("name") or sid, sid), {"scheme_id": sid, "mode": self.mode, "auto_trading": False if engine is not None else None})
        return {
            "active_scheme_id": sid,
            "scheme": scheme,
            "live": engine.live_state() if engine is not None else {"armed": False, "auto_trading": False},
            "snapshot": self.snapshot(),
        }

    # ------------------------------------------------------------------ 回测
    def prepare_backtest_data(self, payload: Any) -> Dict[str, Any]:
        """v5.0：本地优先回测的数据准备（下载/补齐 → 落盘 → 返回就绪信息）。

        payload 与 run_backtest 同源：``scheme_id/timeframe/bars/source/symbols`` +
        ``start_time/end_time``（或 ``start_ms/end_ms``；ms 或 ISO UTC）。range 模式覆盖
        ``[start_ms, end_ms]`` 的已收盘 K 线；bars 模式确保最新 bars 根已收盘。
        本地已有足够数据 → 直接使用（0 网络）；不足 → 仅下载所需（历史区间用
        ``get_history_range`` 时间窗；至当前区间用既有缓存/并行路径）并合并写入 cache。
        """
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        t_start = time.perf_counter()
        sid = str(payload.get("scheme_id") or self.active_scheme_id or "").strip()
        if not sid:
            raise LiveError("没有可回测的方案，请先选择或创建方案", "NO_ACTIVE_SCHEME", 400)
        scheme = self._get_scheme_or_404(sid)
        bt_cfg = self.config.backtest() or {}
        timeframe = str(payload.get("timeframe") or scheme.get("timeframe") or bt_cfg.get("default_timeframe") or "5m")
        if not is_valid_timeframe(timeframe):
            raise LiveError("不支持的周期：%s" % timeframe, "INVALID_TIMEFRAME", 400)
        tf_ms = int(TF_MS[timeframe])
        start_ms, end_ms = _payload_range_ms(payload)
        range_mode = start_ms is not None
        now = now_ms()
        bars_arg = _int_arg(payload.get("bars") if payload.get("bars") is not None else bt_cfg.get("bars", 600), "bars", int(bt_cfg.get("bars") or 600), 50, 16000)
        expected = 0
        if range_mode:
            expected = _validate_bt_range(int(start_ms), int(end_ms), tf_ms, now)
        symbols_arg = payload.get("symbols")
        if symbols_arg is not None:
            if not isinstance(symbols_arg, list) or not symbols_arg:
                raise LiveError("symbols 必须为非空数组", "INVALID_ARGUMENT", 400)
            symbols: List[str] = []
            for s in symbols_arg:
                sym = str(s or "").strip()
                if sym not in self.symbol_map:
                    raise LiveError("未知标的：%s" % (sym or "(空)"), "INVALID_SYMBOL", 400)
                if sym not in symbols:
                    symbols.append(sym)
        elif scheme.get("symbols"):
            symbols = [str(s) for s in scheme.get("symbols") if str(s) in self.symbol_map]
        else:
            symbols = list(self.symbol_map.keys())
        if not symbols:
            raise LiveError("没有可准备数据的标的", "INVALID_ARGUMENT", 400)
        source = self._resolve_backtest_source(payload.get("source"))
        try:
            valid_sources = {str(row.get("id") or row.get("source_id")) for row in self.data_registry.list_sources()}
        except Exception:
            valid_sources = set()
        if valid_sources and source not in valid_sources:
            raise LiveError("未知数据源：%s" % source, "INVALID_SOURCE", 400)
        if source != "okx":
            raise LiveError("本地K线缓存仅支持 OKX 公共行情源（当前 source=%s）" % source, "INVALID_ARGUMENT", 400)
        store = self._kline_cache()
        if store is None or store.cache_dir is None:
            raise LiveError("本地K线缓存未启用或数据目录不可用", "DATA_UNAVAILABLE", 503)

        def _ds_error(exc: DataSourceError) -> LiveError:
            return _data_source_live_error(exc)

        def _close_ds(ds: Any) -> None:
            close = getattr(ds, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

        per_symbol: List[Dict[str, Any]] = []
        total_downloaded = 0
        for sym in symbols:
            before = store.load("okx", sym, timeframe)
            before_count = int(before.get("count") or 0) if before else 0
            was_covered = False
            cache_path = str(store.path_for("okx", sym, timeframe))
            if range_mode:
                closed_upper = min(int(end_ms), now - tf_ms)
                was_covered = bool(
                    before
                    and int(before.get("first_time") or 0) <= int(start_ms)
                    and int(before.get("last_time") or 0) >= closed_upper
                    and before_count >= expected
                )
                if not was_covered:
                    if int(end_ms) >= now - tf_ms:
                        # 至当前/未来：既有 DS 路径（缓存不足→并行/全量；足够→本地）
                        ds, _sid, _conf = self._create_data_source(source)
                        try:
                            try:
                                rows = ds.get_historical(sym, timeframe, limit=expected, end_time=int(end_ms))
                            except DataSourceError as exc:
                                raise _ds_error(exc)
                        finally:
                            _close_ds(ds)
                    else:
                        # 纯历史区间：只按 [start,end] 时间窗下载（不拉最新全量）
                        ds, _sid2, _conf2 = self._create_data_source(source)
                        try:
                            try:
                                rows = ds.get_history_range(sym, timeframe, int(start_ms), int(end_ms))
                            except DataSourceError as exc:
                                raise _ds_error(exc)
                        finally:
                            _close_ds(ds)
                        rows = [b for b in (rows or []) if int(b["time"]) + tf_ms <= now_ms()]
                        if not rows:
                            raise LiveError("时间区间内未获取到已收盘 K 线：%s %s" % (sym, timeframe), "DATA_UNAVAILABLE", 409)
                        prev_bars = before["bars"] if before else []
                        try:
                            store.save("okx", sym, timeframe, prev_bars + list(rows),
                                       history_complete=bool(before and before.get("history_complete")))
                        except Exception:
                            pass
            else:
                was_covered = bool(before and before_count >= bars_arg + 1)
                if not was_covered:
                    ds, _sid3, _conf3 = self._create_data_source(source)
                    try:
                        try:
                            ds.get_historical(sym, timeframe, limit=bars_arg)
                        except DataSourceError as exc:
                            raise _ds_error(exc)
                    finally:
                        _close_ds(ds)

            after = store.load("okx", sym, timeframe)
            if after is None:
                raise LiveError("本地K线不足，请先下载/同步数据（%s %s）" % (sym, timeframe), "DATA_UNAVAILABLE", 409)
            now2 = now_ms()
            downloaded = max(0, int(after.get("count") or 0) - before_count)
            total_downloaded += downloaded
            raw_bars = [b for b in after["bars"] if (not range_mode or int(start_ms) <= int(b["time"]) <= int(end_ms))]
            closed_bars = [b for b in raw_bars if int(b["time"]) + tf_ms <= now2]
            if range_mode:
                if len(closed_bars) < 10 or len(closed_bars) > 16000:
                    raise LiveError(
                        "所选时间区间内已收盘 K 线 %d 根（需 10–16000 根），请调整区间或周期" % len(closed_bars),
                        "INVALID_ARGUMENT", 400,
                    )
                use_bars = closed_bars
            else:
                use_bars = closed_bars[-bars_arg:] if bars_arg > 0 else []
            if not use_bars:
                raise LiveError("本地K线不足，请先下载/同步数据（%s %s）" % (sym, timeframe), "DATA_UNAVAILABLE", 409)
            per_symbol.append({
                "symbol": sym,
                "bars": len(use_bars),
                "closed_bars": len(use_bars),
                "raw_bars": len(raw_bars),
                "first_time": int(use_bars[0]["time"]),
                "last_time": int(use_bars[-1]["time"]),
                "from_cache": bool(was_covered and downloaded == 0),
                "downloaded_bars": int(downloaded),
                "cache_path": cache_path,
            })
        range_bars = min(int(row["bars"]) for row in per_symbol) if range_mode else None
        payload_out: Dict[str, Any] = {
            "ok": True,
            "ready": True,
            "mode": "range" if range_mode else "bars",
            "source": source,
            "timeframe": timeframe,
            "symbols": list(symbols),
            "bars": int(range_bars) if range_mode else min(int(row["bars"]) for row in per_symbol),
            "range_bars": range_bars,
            "start_ms": int(start_ms) if range_mode else None,
            "end_ms": int(end_ms) if range_mode else None,
            "per_symbol": per_symbol,
            "total_bars": int(sum(int(row["bars"]) for row in per_symbol)),
            "downloaded_bars": int(total_downloaded),
            "duration_ms": int((time.perf_counter() - t_start) * 1000),
            "cache_dir": str(store.cache_dir),
        }
        return payload_out

    def run_backtest(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        _validate_save_result_flag(payload)
        if payload.get("scheme") is not None:
            scheme = self._resolve_strategy_scheme(payload)
            sid = str(scheme.get("id") or "")
        else:
            sid = str(payload.get("scheme_id") or self.active_scheme_id or "").strip()
            if not sid:
                raise LiveError("没有可回测的方案，请先选择或创建方案", "NO_ACTIVE_SCHEME", 400)
            scheme = self._get_scheme_or_404(sid)
        bt_cfg = self.config.backtest() or {}
        timeframe = str(payload.get("timeframe") or scheme.get("timeframe") or bt_cfg.get("default_timeframe") or "5m")
        if not is_valid_timeframe(timeframe):
            raise LiveError("不支持的周期：%s" % timeframe, "INVALID_TIMEFRAME", 400)
        bars_raw = payload.get("bars")
        bars = _int_arg(bars_raw if bars_raw is not None else bt_cfg.get("bars", 600), "bars", int(bt_cfg.get("bars") or 600), 50, 16000)
        symbols_arg = payload.get("symbols")
        symbols: Optional[List[str]] = None
        if symbols_arg is not None:
            if not isinstance(symbols_arg, list) or not symbols_arg:
                raise LiveError("symbols 必须为非空数组", "INVALID_ARGUMENT", 400)
            symbols = []
            for s in symbols_arg:
                sym = str(s or "").strip()
                if sym not in self.symbol_map:
                    raise LiveError("未知标的：%s" % (sym or "(空)"), "INVALID_SYMBOL", 400)
                if sym not in symbols:
                    symbols.append(sym)
        # v4.3：回测默认自动同步实盘 OKX 行情（active=okx）；显式 payload.source / backtest.json.source 优先。
        source = self._resolve_backtest_source(payload.get("source"))
        try:
            valid_sources = {str(row.get("id") or row.get("source_id")) for row in self.data_registry.list_sources()}
        except Exception:
            valid_sources = set()
        if valid_sources and source not in valid_sources:
            raise LiveError("未知数据源：%s" % source, "INVALID_SOURCE", 400)
        # ---- v5.0：时间区间 / 本地优先回测（range 或 data_mode=local → 先 prepare 本地数据）
        start_ms, end_ms = _payload_range_ms(payload)
        range_mode = start_ms is not None
        data_mode = str(payload.get("data_mode") or "auto").strip().lower()
        local_mode = data_mode == "local"
        prep: Optional[Dict[str, Any]] = None
        if range_mode:
            _validate_bt_range(int(start_ms), int(end_ms), int(TF_MS[timeframe]), now_ms())
        if local_mode and source != "okx":
            raise LiveError("本地优先回测（data_mode=local）仅支持 OKX 公共行情源", "INVALID_ARGUMENT", 400)
        if range_mode or local_mode:
            prep = self.prepare_backtest_data(payload)
        engine_bars = bars
        if range_mode:
            engine_bars = int((prep or {}).get("range_bars") or 0)
            if engine_bars < 10 or engine_bars > 16000:
                raise LiveError("所选时间区间内已收盘 K 线 %d 根（需 10–16000 根）" % engine_bars, "INVALID_ARGUMENT", 400)
        elif local_mode:
            # 使用用户请求的 bars（与旧版一致）：不同标的可用历史长度可不同（如 XAU 4h 短于 BTC），
            # 长历史标的用请求根数、短历史标的用其本地可用全部；结果 bars 取实际最大值。
            engine_bars = int(bars)
            if not isinstance(prep, dict) or prep.get("ready") is False:
                raise LiveError("本地已收盘 K 线不足 10 根，请先下载/同步更多数据", "DATA_UNAVAILABLE", 409)
        comparison_context = self._strategy_comparison_context(
            payload,
            scheme,
            symbols=symbols,
            timeframe=timeframe,
            source=source,
            bars=bars,
        )
        self._assert_comparison_context(payload.get("comparison_context"), comparison_context)
        if not self._run_lock.acquire(blocking=False):
            raise LiveError(BACKTEST_LOCK_TIMEOUT_MSG, "BACKTEST_RUNNING", 409)
        try:
            self.logger.info("backtest", "收到回测请求：%s（%s，%d 根，%s）" % (scheme.get("name") or sid, timeframe, bars, "合成数据" if source == "synthetic" else ("OKX 实盘行情（同步实盘）" if source == "okx" else source)), {"scheme_id": sid, "timeframe": timeframe, "bars": bars, "symbols": symbols, "source": source, "mode": self.mode})
            try:
                engine_kwargs: Dict[str, Any] = {
                    "symbols": symbols,
                    "timeframe": timeframe,
                    "bars": engine_bars,
                    "source_id": source,
                }
                if range_mode:
                    engine_kwargs["start_ms"] = int(start_ms)
                    engine_kwargs["end_ms"] = int(end_ms)
                    engine_kwargs["cache_only"] = bool(local_mode)
                elif local_mode:
                    engine_kwargs["cache_only"] = True
                result = self.backtest_engine.run(scheme, **engine_kwargs)
            except BacktestValidationError as exc:
                raise LiveError(exc.message, code="SCHEME_INVALID", status=400, details=exc.details)
            except BacktestError as exc:
                raise _backtest_live_error(exc) from exc
            except Exception as exc:
                self.logger.error("backtest", "回测执行异常", {"scheme_id": sid, "error": str(exc)})
                raise LiveError("回测执行失败，请查看运行日志", "BACKTEST_FAILED", 500)
            if range_mode and isinstance(result, dict):
                result["requested_range"] = {"start_ms": int(start_ms), "end_ms": int(end_ms)}
            if isinstance(result, dict):
                result.setdefault("comparison_context", comparison_context)
            # 普通回测保持历史行为（默认落盘）；AI 自动对照寻优等只读研究流程可显式
            # 传 save_result=false，确保试验结果不污染方案 latest、也不产生任何隐式保存。
            if payload.get("save_result", True) is False:
                saved = result
                self.logger.info("backtest", "回测完成（按请求未保存结果）", {"scheme_id": sid, "result_id": result.get("result_id"), "metrics": result.get("metrics")})
            else:
                try:
                    saved = self.repository.save_result(sid, result)
                except Exception as exc:
                    self.logger.error("backtest", "回测结果保存失败", {"scheme_id": sid, "result_id": result.get("result_id"), "error": str(exc)})
                    raise LiveError("回测结果保存失败：%s" % exc, "RESULT_SAVE_FAILED", 500)
                if not isinstance(saved, dict):
                    saved = result
            self.logger.info("backtest", "回测结果已保存：%s" % saved.get("result_id"), {"scheme_id": sid, "result_id": saved.get("result_id"), "metrics": saved.get("metrics"), "duration_ms": saved.get("duration_ms")})
            return saved
        finally:
            try:
                self._run_lock.release()
            except Exception:
                pass

    # ------------------------------------------------------------------ 策略工坊薄门面：实现位于 StrategyService
    @staticmethod
    def _strategy_backend(module_name: str, function_name: str) -> Any:
        return StrategyService.strategy_backend(module_name, function_name)

    def _resolve_strategy_scheme(self, payload: Any) -> Dict[str, Any]:
        return self._strategy_service.resolve_scheme(payload)

    def _strategy_comparison_context(
        self,
        payload: Dict[str, Any],
        scheme: Dict[str, Any],
        *,
        symbols: Optional[List[str]] = None,
        timeframe: Optional[str] = None,
        source: Optional[str] = None,
        bars: Optional[int] = None,
    ) -> Dict[str, Any]:
        return self._strategy_service.comparison_context(
            payload, scheme, symbols=symbols, timeframe=timeframe, source=source, bars=bars,
        )

    @staticmethod
    def _assert_comparison_context(expected: Any, actual: Dict[str, Any]) -> None:
        return StrategyService.assert_comparison_context(expected, actual)

    def _strategy_symbols(self, raw: Any) -> List[str]:
        return self._strategy_service.strategy_symbols(raw)

    def _strategy_payload(self, payload: Dict[str, Any], scheme: Dict[str, Any], *, replay: bool = False) -> Dict[str, Any]:
        return self._strategy_service.strategy_payload(payload, scheme, replay=replay)

    def _optimization_payload(self, payload: Dict[str, Any], scheme: Dict[str, Any]) -> Dict[str, Any]:
        return self._strategy_service.optimization_payload(payload, scheme)

    @staticmethod
    def _strategy_result_or_error(result: Any, *, default_code: str = "STRATEGY_FAILED", default_status: int = 400) -> Dict[str, Any]:
        return StrategyService.result_or_error(result, default_code=default_code, default_status=default_status)

    def _save_strategy_best(self, payload: Dict[str, Any], scheme: Dict[str, Any], result: Dict[str, Any], *, include_forward: bool = False) -> Dict[str, Any]:
        return self._strategy_service.save_best(payload, scheme, result, include_forward=include_forward)

    def optimize_strategy(self, payload: Any) -> Dict[str, Any]:
        return self._strategy_service.optimize_strategy(payload)

    def forward_validate_strategy(self, payload: Any) -> Dict[str, Any]:
        return self._strategy_service.forward_validate_strategy(payload)

    def run_portfolio_backtest(self, payload: Any) -> Dict[str, Any]:
        return self._strategy_service.run_portfolio_backtest(payload)

    def run_event_replay(self, payload: Any) -> Dict[str, Any]:
        return self._strategy_service.run_event_replay(payload)

    def ai_auto_optimize_strategy(self, payload: Any) -> Dict[str, Any]:
        return self._strategy_service.ai_auto_optimize_strategy(payload)

    def latest_result(self, scheme_id: Any = None) -> Dict[str, Any]:
        sid = str(scheme_id or self.active_scheme_id or "").strip()
        if not sid:
            return {"scheme_id": None, "has_result": False, "result": None}
        self._get_scheme_or_404(sid)
        try:
            result = self.repository.latest_result(sid)
        except Exception as exc:
            raise LiveError("读取最新回测结果失败：%s" % exc, "RESULT_READ_FAILED", 500)
        return {"scheme_id": sid, "has_result": result is not None, "result": result}

    def list_results(self, scheme_id: Any = None) -> Dict[str, Any]:
        sid = str(scheme_id or self.active_scheme_id or "").strip()
        if not sid:
            return {"scheme_id": None, "results": []}
        self._get_scheme_or_404(sid)
        try:
            rows = self.repository.list_results(sid) or []
            # 去掉内部文件路径，避免暴露服务器绝对路径
            clean = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = dict(row)
                item.pop("file", None)
                clean.append(item)
            return {"scheme_id": sid, "results": clean}
        except Exception as exc:
            raise LiveError("读取回测结果列表失败：%s" % exc, "RESULT_READ_FAILED", 500)

    def get_result(self, result_id: Any, scheme_id: Any = None) -> Dict[str, Any]:
        rid = str(result_id or "").strip()
        if not rid:
            raise LiveError("缺少 result_id", "INVALID_ARGUMENT", 400)
        sid = str(scheme_id or self.active_scheme_id or "").strip()
        if not sid:
            raise LiveError("缺少 scheme_id", "INVALID_ARGUMENT", 400)
        self._get_scheme_or_404(sid)
        try:
            result = self.repository.get_result(sid, rid)
        except Exception as exc:
            raise LiveError("读取回测结果失败：%s" % exc, "RESULT_READ_FAILED", 500)
        if result is None:
            raise LiveError("回测结果不存在：%s" % rid, "RESULT_NOT_FOUND", 404)
        return {"scheme_id": sid, "result": result}

    # ------------------------------------------------------------------ 行情 / K 线 / 市场快照
    # 已拆分：K 线加载 / 缓存 / live 刷新见 controller_klines.py；盘口 / 逐笔 / 缩略图 /
    # 标的目录 / 收藏见 controller_market.py。AppController 通过 mixin 继承，方法名与签名不变。

    # ------------------------------------------------------------------ 日志
    def get_logs(self, category: Any = None, limit: Any = 150, level: Any = None) -> Dict[str, Any]:
        lim = _int_arg(limit, "limit", 150, 1, 500)
        cat = str(category).strip().lower() if category else None
        if cat in ("", "all", "*"):
            cat = None
        rows: List[Dict[str, Any]] = []
        try:
            rows = self.logger.query(category=cat, limit=lim, level=(str(level).upper() if level else None)) or []
        except Exception as exc:
            self._log_throttled("logs_query", "读取日志失败", {"error": str(exc)})
            rows = []
        try:
            cats = self.logger.categories()
        except Exception:
            cats = []
        return {"logs": rows, "categories": cats, "count": len(rows), "limit": lim, "category": cat or "all"}

    # ------------------------------------------------------------------ UI
    def get_ui(self) -> Dict[str, Any]:
        return {"ui": self.config.ui()}

    def update_ui(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("UI 配置必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        patch = payload.get("ui") if isinstance(payload.get("ui"), dict) else payload
        if not isinstance(patch, dict):
            raise LiveError("UI 配置必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        try:
            saved = self.config.update_ui(patch)
        except ConfigError as exc:
            raise LiveError("UI 配置保存失败：%s" % exc, "CONFIG_INVALID", 400)
        except Exception as exc:
            raise LiveError("UI 配置保存失败：%s" % exc, "CONFIG_INVALID", 400)
        return {"ui": saved}

    # ------------------------------------------------------------------ 交易所 API 设置（v2）
    def get_exchange_settings(self) -> Dict[str, Any]:
        """交易所 API 设置（只含掩码/存在性；Paper 时 environment=simulated）。"""
        try:
            return exchange_settings.get_settings(self)
        except Exception as exc:
            self._log_throttled("get_exchange_settings", "读取交易所设置失败", {"error": str(exc)})
            raise LiveError("读取交易所设置失败", "EXCHANGE_SETTINGS_READ_FAILED", 500)

    def save_exchange_settings(self, payload: Any) -> Dict[str, Any]:
        """保存适配器/环境/凭证（secrets.local.json + live.json + exchanges.json）；live 下自动重启引擎。"""
        with self._settings_lock:
            try:
                info = exchange_settings.save_settings_files(self, payload)
            except LiveError:
                raise
            except Exception as exc:
                try:
                    self.logger.error("errors", "保存交易所设置异常", {"error_type": type(exc).__name__})
                except Exception:
                    pass
                raise LiveError("保存交易所设置失败", "EXCHANGE_SETTINGS_SAVE_FAILED", 500)
            applied = False
            engine_error: Optional[str] = None
            if self.mode == "live":
                with self._mode_lock:
                    eng = self._start_live(raise_on_error=False)
                applied = eng is not None and self.engine is not None
                engine_error = None if applied else (self.engine_error or "实盘引擎启动失败")
                if applied:
                    try:
                        self.logger.info(
                            "system",
                            "交易所设置已保存并应用：实盘引擎已按新配置重启（实盘总开关/自动交易保持关闭）",
                            {"adapter": info.get("adapter"), "environment": info.get("environment"), "adapter_changed": info.get("adapter_changed"), "environment_changed": info.get("environment_changed"), "secrets_changed": info.get("secrets_changed"), "applied": True},
                        )
                    except Exception:
                        pass
                else:
                    try:
                        self.logger.warning("errors", "交易所设置已保存，但实盘引擎重启失败", {"adapter": info.get("adapter"), "environment": info.get("environment"), "error": engine_error, "applied": False})
                    except Exception:
                        pass
            else:
                try:
                    self.logger.info("system", "交易所设置已保存（当前为回测模式，切换实盘后生效）", {"adapter": info.get("adapter"), "environment": info.get("environment"), "adapter_changed": info.get("adapter_changed"), "secrets_changed": info.get("secrets_changed"), "applied": False})
                except Exception:
                    pass
            try:
                settings = self.get_exchange_settings()
            except Exception:
                settings = {}
            out = {
                "ok": True,
                "applied": bool(applied),
                "settings": settings,
                "engine_error": engine_error,
                "snapshot": self.snapshot(),
                "saved": {
                    "adapter": info.get("adapter"),
                    "environment": info.get("environment"),
                    "adapter_changed": info.get("adapter_changed"),
                    "environment_changed": info.get("environment_changed"),
                    "secrets_changed": info.get("secrets_changed"),
                    "config_changed": info.get("config_changed"),
                    "cleared": info.get("cleared"),
                },
            }
            return out

    def test_exchange_connection(self, payload: Any = None) -> Dict[str, Any]:
        """测试适配器连接/凭证（不保存、不写 secrets 文件；Paper 本地成功；OKX 发一次轻量认证请求）。"""
        try:
            return exchange_settings.test_connection(self, payload or {})
        except Exception as exc:
            try:
                self.logger.error("errors", "交易所连接测试异常", {"error_type": type(exc).__name__})
            except Exception:
                pass
            return {"ok": False, "message": "连接测试失败：%s" % type(exc).__name__, "latency_ms": None, "adapter": None, "environment": None}

    # ------------------------------------------------------------------ 智能体 API 设置 / 回测分析（v2）
    def get_ai_settings(self) -> Dict[str, Any]:
        """AI 设置（只含掩码/存在性；绝不返回明文 key）。"""
        try:
            return ai_analysis.get_ai_settings(self.paths.config_dir)
        except Exception as exc:
            self._log_throttled("get_ai_settings", "读取 AI 设置失败", {"error": str(exc)})
            raise LiveError("读取 AI 设置失败", "AI_SETTINGS_READ_FAILED", 500)

    def save_ai_settings(self, payload: Any) -> Dict[str, Any]:
        """保存 AI 设置到 ai.local.json（空 key 保留现有；原子写、尽量 0600；不返回明文）。"""
        try:
            res = ai_analysis.save_ai_settings(self.paths.config_dir, payload)
        except LiveError:
            raise
        except Exception as exc:
            try:
                self.logger.error("errors", "保存 AI 设置异常", {"error_type": type(exc).__name__})
            except Exception:
                pass
            raise LiveError("保存 AI 设置失败", "AI_SETTINGS_SAVE_FAILED", 500)
        try:
            st = res.get("settings") or {}
            self.logger.info("system", "AI 设置已保存", {"base_url": st.get("base_url"), "model": st.get("model"), "has_api_key": st.get("has_api_key"), "changed": res.get("changed")})
        except Exception:
            pass
        return res

    def test_ai_connection(self, payload: Any = None) -> Dict[str, Any]:
        """测试 AI 连接（不保存；失败返回 {ok:False, message} 不抛异常）。"""
        try:
            return ai_analysis.test_ai_connection(self.paths.config_dir, payload or {}, logger=self.logger)
        except Exception as exc:
            return {"ok": False, "message": "AI 连接测试失败：%s" % type(exc).__name__, "latency_ms": None, "model": None, "code": "AI_REQUEST_FAILED"}

    def analyze_backtest(self, payload: Any) -> Dict[str, Any]:
        """对回测结果生成 AI 分析（Markdown）；payload {result?, scheme?, scheme_id?}。失败抛 LiveError。"""
        return ai_analysis.analyze_backtest(self, payload)

    # ------------------------------------------------------------------ 智能体：AI 自定义指标 / AI 因子优化（v4）
    def generate_custom_indicator(self, payload: Any) -> Dict[str, Any]:
        """自然语言 → 自定义 K 线指标（安全公式 DSL）；payload {description, name?}。失败抛 LiveError。"""
        from . import ai_studio

        return ai_studio.generate_custom_indicator(self.paths.config_dir, payload)

    def optimize_scheme(self, payload: Any) -> Dict[str, Any]:
        """AI 因子优化：输入当前方案草稿（+可选目标/回测摘要），返回拟议方案（不自动保存）。"""
        from . import ai_studio

        return ai_studio.optimize_scheme(self, payload)

    def generate_custom_factor(self, payload: Any) -> Dict[str, Any]:
        """AI 生成自定义因子（formula DSL 因子，v4.1）：描述 → 因子对象（不自动加入方案）。"""
        from . import ai_studio

        req: Any = dict(payload) if isinstance(payload, dict) else payload
        if isinstance(req, dict):
            # 生成 id 时避开已存库因子，避免自动入库覆盖旧条目。
            try:
                lib_ids = [str(f.get("id")) for f in self.factor_library.list_factors() if f.get("id")]
            except Exception:
                lib_ids = []
            base_ids = req.get("existing_factor_ids")
            merged: List[str] = []
            for item in list(base_ids or []) + lib_ids:
                text = str(item or "")
                if text and text not in merged:
                    merged.append(text)
            if merged:
                req["existing_factor_ids"] = merged
        result = ai_studio.generate_factor(self, req)
        # v4.2：AI 生成成功即自动保存到本地因子库（用户需求：生成因子保存在本地库）。
        factor = result.get("factor") if isinstance(result, dict) else None
        if isinstance(factor, dict):
            try:
                saved = self.factor_library.save_factor(
                    factor,
                    source=("local-demo" if result.get("demo") is True else None),
                )
                result["library_saved"] = True
                result["library_factor"] = saved.get("factor")
                result["library_count"] = saved.get("count")
                result["library_created"] = bool(saved.get("created"))
            except Exception as exc:
                result["library_saved"] = False
                result["library_error"] = str(getattr(exc, "message", exc))[:200]
                try:
                    warnings = list(result.get("warnings") or [])
                    warnings.append("因子已生成，但保存到本地因子库失败：%s" % result["library_error"])
                    result["warnings"] = warnings
                except Exception:
                    pass
        return result

    # ------------------------------------------------------------------ 本地因子库（v4.2）
    def list_factor_library(self) -> Dict[str, Any]:
        """列出本地因子库（data/factor_library/factors.json）。"""
        try:
            rows = self.factor_library.list_factors()
            return {
                "ok": True,
                "factors": rows,
                "count": len(rows),
                "updated_at_ms": self.factor_library.updated_at_ms(),
            }
        except LiveError:
            raise
        except Exception as exc:
            raise LiveError("读取本地因子库失败：%s" % type(exc).__name__, "FACTOR_LIBRARY_READ_FAILED", 500) from exc

    def save_factor_library(self, payload: Any) -> Dict[str, Any]:
        """保存/更新一个因子到本地因子库（payload: {factor} 或直接 factor）。"""
        factor = payload.get("factor") if isinstance(payload, dict) and "factor" in payload else payload
        return self.factor_library.save_factor(factor)

    def delete_factor_library(self, payload: Any) -> Dict[str, Any]:
        """从本地因子库删除（payload: {id}）；不存在时 removed=False。"""
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        fid = str(payload.get("id") or payload.get("factor_id") or "").strip()
        if not fid:
            raise LiveError("缺少因子 id", "INVALID_ARGUMENT", 400)
        return self.factor_library.delete_factor(fid)

    # ------------------------------------------------------------------ v5.0 社区指标 / 自定义指标校验 / 因子公式库
    def list_community_indicators(self, include_code: bool = False) -> Dict[str, Any]:
        """社区指标库（随包内置；Pine v6 / JSON 公式条目）。"""
        try:
            from ..indicators import community as _community

            rows = _community.list_community_indicators(include_code=bool(include_code))
            return {"ok": True, "indicators": rows, "count": len(rows)}
        except Exception as exc:
            raise LiveError("读取社区指标库失败：%s" % type(exc).__name__, "COMMUNITY_LIBRARY_ERROR", 500) from exc

    def get_community_indicator(self, indicator_id: Any, include_code: bool = True) -> Dict[str, Any]:
        """单个社区指标详情（含代码/公式/输入参数）。"""
        try:
            from ..indicators import community as _community

            row = _community.get_community_indicator(str(indicator_id or ""), include_code=bool(include_code))
            if not row:
                raise LiveError("社区指标不存在：%s" % indicator_id, "COMMUNITY_INDICATOR_NOT_FOUND", 404)
            return {"ok": True, "indicator": row}
        except LiveError:
            raise
        except Exception as exc:
            raise LiveError("读取社区指标失败：%s" % type(exc).__name__, "COMMUNITY_LIBRARY_ERROR", 500) from exc

    def validate_custom_indicator(self, payload: Any) -> Dict[str, Any]:
        """校验 Pine v6 / JSON(formula) 自定义指标（不保存）；payload 可为 spec 或 {indicator: spec}。"""
        from ..indicators import custom_formula as cf

        raw: Any = payload
        if isinstance(payload, dict) and isinstance(payload.get("indicator"), dict):
            raw = payload.get("indicator")
        if not isinstance(raw, dict):
            return {"ok": False, "errors": ["指标定义必须是 JSON 对象"]}
        try:
            ok, errors = cf.validate_custom_indicator(raw)
        except Exception as exc:
            return {"ok": False, "errors": ["校验异常：%s" % str(exc)[:300]]}
        out: Dict[str, Any] = {"ok": bool(ok), "errors": [str(e) for e in (errors or [])]}
        if ok:
            try:
                spec = cf.normalize_custom_indicator(raw)
                out["indicator"] = spec
                out["engine"] = spec.get("engine") or ("pine" if spec.get("pine_code") else "formula")
                out["plots"] = [str(f.get("name")) for f in (spec.get("formulas") or []) if isinstance(f, dict)]
            except Exception as exc:
                out["ok"] = False
                out["errors"] = ["归一化失败：%s" % str(exc)[:300]]
        return out

    def _factor_formula_library(self) -> Any:
        """惰性获取 v5.0 因子公式库（data/factor_library/formulas.json；独立于 factors.json）。"""
        lib = getattr(self, "factor_formula_library", None)
        if lib is not None:
            return lib
        from ..factors.formula_library import FactorFormulaLibrary

        path = self.paths.library_dir / "formulas.json"
        try:
            lib = FactorFormulaLibrary(path, logger=self.logger)
        except TypeError:
            try:
                lib = FactorFormulaLibrary(path, factor_engine=self.factor_engine, logger=self.logger)
            except TypeError:
                lib = FactorFormulaLibrary(path)
        self.factor_formula_library = lib
        return lib

    def list_factor_formulas(self) -> Dict[str, Any]:
        """列出因子公式库（data/factor_library/formulas.json）。"""
        try:
            lib = self._factor_formula_library()
            rows = lib.list_formulas()
            return {"ok": True, "formulas": rows, "count": len(rows), "updated_at_ms": lib.updated_at_ms()}
        except LiveError:
            raise
        except Exception as exc:
            raise LiveError("读取因子公式库失败：%s" % type(exc).__name__, "FORMULA_LIBRARY_READ_FAILED", 500) from exc

    def save_factor_formula(self, payload: Any) -> Dict[str, Any]:
        """保存/更新一个因子公式（payload: {name, formula, description?, category?, id?}）。"""
        try:
            return self._factor_formula_library().save_formula(payload)
        except LiveError:
            raise
        except Exception as exc:
            raise LiveError("保存因子公式失败：%s" % str(getattr(exc, "message", exc))[:300], "FORMULA_LIBRARY_INVALID", 400) from exc

    def delete_factor_formula(self, payload: Any) -> Dict[str, Any]:
        """删除因子公式（payload: {id}）。"""
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        fid = str(payload.get("id") or payload.get("formula_id") or "").strip()
        if not fid:
            raise LiveError("缺少公式 id", "INVALID_ARGUMENT", 400)
        try:
            return self._factor_formula_library().delete_formula(fid)
        except LiveError:
            raise
        except Exception as exc:
            raise LiveError("删除因子公式失败：%s" % type(exc).__name__, "FORMULA_LIBRARY_WRITE_FAILED", 500) from exc

    def validate_factor_formula(self, payload: Any) -> Dict[str, Any]:
        """校验因子公式（含 community()/hl2/hlc3/ohlc4）；不保存。"""
        raw = payload.get("formula") if isinstance(payload, dict) else payload
        formula = str(raw or "").strip()
        if not formula:
            return {"ok": False, "errors": ["缺少公式（formula）"], "formula": ""}
        from ..indicators.custom_formula import validate_formula_expr

        try:
            errs = validate_formula_expr(formula)
        except Exception as exc:
            errs = ["校验异常：%s" % str(exc)[:200]]
        return {"ok": not errs, "errors": [str(e) for e in (errs or [])], "formula": formula}

    def preview_factor_formula(self, payload: Any) -> Dict[str, Any]:
        """在当前/指定标的 K 线上预览因子公式（300 根，失败回退合成样例并标注）。"""
        if not isinstance(payload, dict):
            return {"ok": False, "errors": ["请求体必须是 JSON 对象"]}
        raw_formula = payload.get("formula")
        formula = str(raw_formula or "").strip()
        checked = self.validate_factor_formula({"formula": formula})
        if not checked.get("ok"):
            return {"ok": False, "errors": checked.get("errors") or ["公式无效"]}
        symbol = str(payload.get("symbol") or "BTC-USDT-SWAP").strip()
        timeframe = str(payload.get("timeframe") or "15m").strip()
        try:
            n = int(payload.get("bars") or 300)
        except (TypeError, ValueError):
            n = 300
        n = max(60, min(600, n))
        rows: List[Dict[str, Any]] = []
        data_source = "synthetic"
        try:
            raw = self.get_klines(symbol, timeframe, n, None)
            if isinstance(raw, dict):
                rows = list(raw.get("klines") or raw.get("data") or [])
                if rows:
                    data_source = str(raw.get("source") or "okx")
        except Exception:
            rows = []
        if len(rows) < 30:
            # 行情不可用（网络/模式限制）时提供稳定的合成样例，保证公式编辑器可预览
            tf_map = {"1m": 60000, "5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "1d": 86400000}
            step = tf_map.get(str(timeframe).lower(), 900000)
            base = 100.0
            now_t = int(now_ms())
            synth: List[Dict[str, Any]] = []
            for i in range(n):
                px = base + 6.0 * math.sin(i / 23.0) + 2.5 * math.sin(i / 7.0) + 0.02 * i
                o = px + 0.2 * math.sin(i * 1.7)
                hi = max(o, px) + 0.55 + 0.15 * abs(math.sin(i * 0.7))
                lo = min(o, px) - 0.55 - 0.15 * abs(math.cos(i * 0.9))
                synth.append({
                    "time": now_t - (n - 1 - i) * step,
                    "open": round(o, 4), "high": round(hi, 4), "low": round(lo, 4),
                    "close": round(px, 4), "volume": round(1000.0 + 350.0 * (1.0 + math.sin(i / 5.0)), 2),
                })
            rows = synth
            data_source = "synthetic"
        rows = rows[-n:]
        from ..indicators.custom_formula import evaluate_formula_expr

        try:
            vals = evaluate_formula_expr(formula, rows)
        except Exception as exc:
            return {"ok": False, "errors": ["公式计算失败：%s" % str(exc)[:300]], "data_source": data_source}
        clean: List[Optional[float]] = []
        for v in vals or []:
            try:
                fv = float(v)
                clean.append(fv if math.isfinite(fv) else None)
            except (TypeError, ValueError):
                clean.append(None)
        finite = [v for v in clean if v is not None]
        if not finite:
            return {"ok": False, "errors": ["公式在该样例上未产生有效数值（可能 warmup 过长/恒除零/无有效数据）"], "data_source": data_source}
        first_valid = next((i for i, v in enumerate(clean) if v is not None), 0)
        show = clean[-80:] if len(clean) > 80 else clean
        return {
            "ok": True,
            "formula": formula,
            "symbol": symbol,
            "timeframe": timeframe,
            "bars": len(rows),
            "data_source": "synthetic" if data_source == "synthetic" else data_source,
            "values": show,
            "offset": max(0, len(clean) - len(show)),
            "latest": finite[-1],
            "min": min(finite),
            "max": max(finite),
            "valid_count": len(finite),
            "warmup": first_valid,
        }

    # ------------------------------------------------------------------ 标的杠杆（v4.1）
    def set_symbol_leverage(self, payload: Any) -> Dict[str, Any]:
        """设置当前标的杠杆（OKX 账户级；只读 Key/Paper/回测会如实报错）。"""
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        if self.mode != "live":
            raise LiveError("回测模式不支持调整杠杆；请切回实盘模式", "WRONG_MODE", 409)
        engine = self.engine
        if engine is None:
            raise LiveError("实盘引擎未运行（%s），无法调整杠杆" % (self.engine_error or "适配器不可用"), "LIVE_ENGINE_UNAVAILABLE", 503)
        setter = getattr(engine, "set_symbol_leverage", None)
        if not callable(setter):
            raise LiveError("当前版本不支持设置标的杠杆", "LEVERAGE_NOT_SUPPORTED", 400)
        return setter(payload)

    # ------------------------------------------------------------------ 手动交易 / 安全闸门
    def manual_order(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        # v2：目录中非可交易品种（SPOT/FUTURES/反向永续）仅提供行情，禁止下单（controller 层第一道防御）
        order_symbol = str(payload.get("symbol") or "").strip()
        order_meta = self.symbol_map.get(order_symbol) if order_symbol else None
        if isinstance(order_meta, dict) and order_meta.get("tradable", True) is False:
            raise LiveError(
                "该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）",
                "INSTRUMENT_NOT_TRADABLE",
                400,
                {"symbol": order_symbol, "inst_type": order_meta.get("inst_type")},
            )
        if self.mode != "live":
            raise LiveError("当前为回测模式，不能下单；请先切换到实盘模式", "WRONG_MODE", 409)
        engine = self.engine
        if engine is None:
            raise LiveError("实盘引擎未运行（%s），无法下单" % (self.engine_error or "适配器不可用"), "LIVE_ENGINE_UNAVAILABLE", 503)
        return engine.manual_order(payload)

    def cancel_order(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        if self.mode != "live":
            raise LiveError("当前为回测模式，没有可撤的实盘委托", "WRONG_MODE", 409)
        engine = self.engine
        if engine is None:
            raise LiveError("实盘引擎未运行（%s），无法撤单" % (self.engine_error or "适配器不可用"), "LIVE_ENGINE_UNAVAILABLE", 503)
        return engine.manual_cancel(payload)

    def get_orders(self) -> Dict[str, Any]:
        snap = self.snapshot()
        return {
            "orders": snap.get("orders") or [],
            "recent_orders": snap.get("recent_orders") or [],
            "positions": snap.get("positions") or [],
            "account": snap.get("account"),
            "mode": snap.get("mode"),
        }

    def live_master(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            raise LiveError("enabled 必须为布尔值", "INVALID_ARGUMENT", 400)
        if not enabled:
            engine = self.engine if self.mode == "live" else None
            if engine is not None:
                state = engine.set_armed(False)
            else:
                state = {"armed": False, "auto_trading": False}
            self.logger.info("system", "实盘总开关已关闭（auto 同步关闭）", {"armed": False, "auto_trading": False, "mode": self.mode})
            return {"live": state, "snapshot": self.snapshot()}
        if self.mode != "live":
            raise LiveError("当前为回测模式，实盘总开关不可用；请先切换到实盘模式", "WRONG_MODE", 409)
        engine = self.engine
        if engine is None:
            raise LiveError("实盘引擎未运行（%s），无法开启实盘总开关" % (self.engine_error or "适配器不可用"), "LIVE_ENGINE_UNAVAILABLE", 503)
        safety = self._live_cfg().get("safety") or {}
        phrase = str(safety.get("confirm_phrase") or DEFAULT_CONFIRM_PHRASE)
        confirmation = payload.get("confirmation")
        if confirmation is None or str(confirmation) == "":
            raise LiveError("请输入确认短语后再开启实盘总开关", "CONFIRMATION_REQUIRED", 400)
        if str(confirmation) != phrase:
            self.logger.warning("risk", "开启实盘总开关失败：确认短语不正确", {"enabled": True, "source": "manual"})
            raise LiveError("确认短语不正确，实盘总开关未开启", "LIVE_CONFIRMATION_INVALID", 400)
        gate_ok, env_var, env_value, reason = self._env_gate_status()
        if not gate_ok:
            self.logger.warning("risk", "真实资金环境闸门未满足，拒绝开启实盘总开关", {"env_var": env_var, "reason": reason})
            raise LiveError("真实资金交易需要先在系统环境变量中设置 %s=%s 并重启程序" % (env_var, env_value), "LIVE_ENV_GATE", 403, {"env_var": env_var})
        try:
            state = engine.set_armed(True)
        except LiveError:
            raise
        except Exception as exc:
            raise LiveError("开启实盘总开关失败：%s" % exc, "LIVE_ARM_FAILED", 500)
        return {"live": state, "snapshot": self.snapshot()}

    def live_auto(self, payload: Any) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            raise LiveError("请求体必须是 JSON 对象", "INVALID_ARGUMENT", 400)
        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            raise LiveError("enabled 必须为布尔值", "INVALID_ARGUMENT", 400)
        if not enabled:
            engine = self.engine if self.mode == "live" else None
            if engine is not None:
                state = engine.set_auto(False)
            else:
                state = {"armed": False, "auto_trading": False}
            self.logger.info("system", "自动交易已关闭", {"armed": state.get("armed", False), "auto_trading": False, "mode": self.mode})
            return {"live": state, "snapshot": self.snapshot()}
        if self.mode != "live":
            raise LiveError("当前为回测模式，不能开启自动交易", "WRONG_MODE", 409)
        engine = self.engine
        if engine is None:
            raise LiveError("实盘引擎未运行（%s），无法开启自动交易" % (self.engine_error or "适配器不可用"), "LIVE_ENGINE_UNAVAILABLE", 503)
        if not engine.live_state().get("armed"):
            raise LiveError("请先开启实盘总开关（armed）再开启自动交易", "LIVE_NOT_ARMED", 400)
        state = engine.set_auto(True)
        return {"live": state, "snapshot": self.snapshot()}

    # ------------------------------------------------------------------ v5.2 风控设置（可编辑 / 锁定 / 热更新）
    def _apply_risk_config_runtime(self, cfg: Dict[str, Any]) -> Tuple[bool, bool]:
        """把新风控参数热更新到实盘 RiskManager 与回测引擎（保留会话状态/熔断/连亏/频率窗口）。"""
        applied_live = False
        applied_backtest = False
        self._risk_stub = None
        try:
            be = getattr(self, "backtest_engine", None)
            if be is not None:
                be.risk_config = dict(cfg)
                applied_backtest = True
        except Exception:
            pass
        eng = getattr(self, "engine", None)
        if eng is not None:
            try:
                eng.risk_config = dict(cfg)
            except Exception:
                pass
            risk = getattr(eng, "risk", None)
            if risk is not None and hasattr(risk, "apply_config"):
                try:
                    risk.apply_config(cfg)
                    applied_live = True
                except Exception as exc:
                    self.logger.error("errors", "热更新实盘风控参数失败", {"error": str(exc)})
        return applied_live, applied_backtest

    def get_risk_settings(self) -> Dict[str, Any]:
        """v5.2：返回可编辑风控设置 + 默认值/范围/OKX 限速依据 + 当前风控快照。"""
        cfg = self.config.risk() or {}
        settings = merge_risk_settings(cfg)
        # v5.2 第 9 轮：旧 risk.json 没有 order_size_lots 时，风控页显示旧 live.strategy.signal_order_lots
        # 的实际生效值（避免打开页面/保存一次就悄悄改掉用户原来的自动交易手数）。
        try:
            if "order_size_lots" not in cfg:
                _legacy_lots = float((((self.config.live() or {}).get("strategy") or {}).get("signal_order_lots")) or 0.0)
                if _legacy_lots > 0:
                    settings["order_size_lots"] = round(_legacy_lots, 6)
        except Exception:
            pass
        locked = bool(cfg.get(RISK_LOCKED_KEY, False))
        risk_snap: Dict[str, Any] = {}
        try:
            risk_snap = self.snapshot().get("risk") or {}
        except Exception:
            risk_snap = {}
        return {
            "ok": True,
            "settings": settings,
            "locked": locked,
            "defaults": {spec["key"]: spec["default"] for spec in RISK_PARAM_SPECS},
            "specs": copy.deepcopy(RISK_PARAM_SPECS),
            "okx_limits": copy.deepcopy(OKX_ORDER_LIMITS),
            "risk": risk_snap,
        }

    def update_risk_settings(self, payload: Any = None) -> Dict[str, Any]:
        """v5.2：校验并保存 risk.json（写盘）+ 运行期热更新；风控锁定期间拒绝修改参数。"""
        if not isinstance(payload, dict):
            raise LiveError("风控设置更新必须为 JSON 对象", "INVALID_ARGUMENT", 400)
        if "locked" in payload:
            raise LiveError("风控锁定状态请使用独立接口（/api/risk/lock 或 set_risk_lock）", "INVALID_ARGUMENT", 400)
        raw = payload.get("params") if isinstance(payload.get("params"), dict) else payload
        if not isinstance(raw, dict) or not raw:
            raise LiveError("请提供要修改的风控参数（params）", "INVALID_ARGUMENT", 400)
        current = dict(self.config.risk() or {})
        if bool(current.get(RISK_LOCKED_KEY, False)):
            raise LiveError("风控已锁定：无法调整风险参数，请先解除风控锁定。", "RISK_LOCKED", 409)
        normalized, errors = validate_risk_params(raw)
        if errors:
            text = risk_param_error_text(errors)
            raise LiveError("风控参数校验失败：" + text, "INVALID_ARGUMENT", 400, details={"errors": errors})
        merged = dict(current)
        merged.update(normalized)
        # 跨字段约束
        try:
            if float(merged.get("min_order_notional", 0)) > float(merged.get("max_order_notional", 0)):
                msg = "最小下单名义（%s）不能大于单笔最大名义（%s）" % (
                    merged.get("min_order_notional"), merged.get("max_order_notional"))
                raise LiveError("风控参数校验失败：" + msg, "INVALID_ARGUMENT", 400, details={"errors": [msg]})
            if str(merged.get("auto_order_type") or "market") == "limit":
                off = float(merged.get("auto_limit_offset_pct", 0.05) or 0.0)
                dev = float(merged.get("max_price_deviation_pct", 1.5) or 0.0)
                if off > dev + 1e-9:
                    msg = "自动限价滑点保护（%s%%）不能大于限价偏离上限（%s%%）；请调小滑点保护或调大限价偏离上限" % (
                        ("%g" % off), ("%g" % dev))
                    raise LiveError("风控参数校验失败：" + msg, "INVALID_ARGUMENT", 400, details={"errors": [msg]})
        except LiveError:
            raise
        except (TypeError, ValueError):
            pass
        merged[RISK_LOCKED_KEY] = False
        try:
            self.config.save("risk", merged)
        except Exception as exc:
            raise LiveError("保存风控配置失败：%s" % (getattr(exc, "message", None) or str(exc)), "CONFIG_SAVE_FAILED", 500) from exc
        # v5.2 第 9 轮：把「每次下单手数」同步回 live.strategy.signal_order_lots（旧 API/旧对话框/文档兼容），
        # 真正的自动下单以 risk.json 的 4 种仓位模式为准。
        try:
            if "order_size_lots" in merged:
                _lots_sync = float(merged.get("order_size_lots"))
                _live_cfg = dict(self.config.live() or {})
                _strat = dict(_live_cfg.get("strategy") or {})
                if abs(float(_strat.get("signal_order_lots") or 0.0) - _lots_sync) > 1e-12:
                    _strat["signal_order_lots"] = _lots_sync
                    _live_cfg["strategy"] = _strat
                    self.config.save("live", _live_cfg)
                _eng = getattr(self, "engine", None)
                if _eng is not None and isinstance(getattr(_eng, "live_config", None), dict):
                    _ls = _eng.live_config.setdefault("strategy", {})
                    _ls["signal_order_lots"] = _lots_sync
        except Exception:
            pass
        applied_live, applied_backtest = self._apply_risk_config_runtime(merged)
        try:
            self.logger.info(
                "risk",
                "风控参数已更新（%d 项）" % len(normalized),
                {"updated": sorted(normalized.keys()), "applied_live": applied_live, "applied_backtest": applied_backtest, "mode": self.mode},
            )
        except Exception:
            pass
        settings = merge_risk_settings(merged)
        return {
            "ok": True,
            "saved": True,
            "updated": normalized,
            "settings": settings,
            "locked": False,
            "applied_live": bool(applied_live),
            "applied_backtest": bool(applied_backtest),
            "risk": (self.snapshot().get("risk") or {}),
        }

    def set_risk_lock(self, payload: Any = None) -> Dict[str, Any]:
        """v5.2：开启/解除风控锁定（持久化到 risk.json）。锁定后 update_risk_settings 一律拒绝。"""
        if not isinstance(payload, dict) or "locked" not in payload:
            raise LiveError("缺少 locked 字段（true/false）", "INVALID_ARGUMENT", 400)
        val = payload.get("locked")
        if not isinstance(val, bool):
            raise LiveError("locked 必须为布尔值 true/false", "INVALID_ARGUMENT", 400)
        cfg = dict(self.config.risk() or {})
        prev = bool(cfg.get(RISK_LOCKED_KEY, False))
        cfg[RISK_LOCKED_KEY] = bool(val)
        try:
            self.config.save("risk", cfg)
        except Exception as exc:
            raise LiveError("保存风控锁定状态失败：%s" % (getattr(exc, "message", None) or str(exc)), "CONFIG_SAVE_FAILED", 500) from exc
        # 锁只影响参数修改；新参数未来启动时由新 RiskManager 读取当前 cfg 即可；这里同步 risk_config 字典便于快照/审计。
        try:
            if getattr(self, "backtest_engine", None) is not None:
                self.backtest_engine.risk_config = dict(cfg)
            if getattr(self, "engine", None) is not None:
                self.engine.risk_config = dict(cfg)
        except Exception:
            pass
        try:
            self.logger.info("risk", "风控锁定已%s" % ("开启" if val else "解除"), {"locked": bool(val), "previous": prev})
        except Exception:
            pass
        settings = merge_risk_settings(cfg)
        return {
            "ok": True,
            "locked": bool(val),
            "changed": prev != bool(val),
            "settings": settings,
            "risk": (self.snapshot().get("risk") or {}),
        }

    def reset_risk(self, payload: Any = None) -> Dict[str, Any]:
        engine = self.engine if self.mode == "live" else None
        if engine is not None:
            risk_snap = engine.reset_risk()
        else:
            try:
                if self._risk_stub is not None:
                    self._risk_stub.reset_halt(0.0)
                    risk_snap = dict(self._risk_stub.snapshot())
                else:
                    risk_snap = self._risk_stub_snapshot()
            except Exception as exc:
                raise LiveError("重置风控状态失败：%s" % exc, "RISK_RESET_FAILED", 500)
            self.logger.info("risk", "回测模式下重置风控只读状态", {"mode": self.mode})
        return {"risk": risk_snap, "snapshot": self.snapshot()}

    # ------------------------------------------------------------------ 心跳 / 退出
    def heartbeat(self) -> Dict[str, Any]:
        now = now_ms()
        self._last_heartbeat_ms = now
        self._heartbeat_seen = True
        idle_sec = float(self.app_config.get("idle_exit_seconds") or 0)
        return {
            "now_ms": now,
            "idle_exit_seconds": idle_sec,
            "ui_mode": bool(self.ui_mode),
            "mode": self.mode,
            "last_heartbeat_ms": now,
        }

    def should_idle_exit(self) -> bool:
        if not self.ui_mode or not self._heartbeat_seen:
            return False
        try:
            idle_sec = float(self.app_config.get("idle_exit_seconds") or 0)
        except (TypeError, ValueError):
            idle_sec = 0.0
        if idle_sec <= 0:
            return False
        return (now_ms() - self._last_heartbeat_ms) >= idle_sec * 1000.0

    def set_shutdown_callback(self, callback: Any) -> None:
        self._shutdown_callback = callback

    def request_shutdown(self) -> Dict[str, Any]:
        with self._state_lock:
            if self._shutdown_requested:
                return {"already_requested": True}
            self._shutdown_requested = True
        self.logger.info("system", "收到退出请求，服务即将关闭", {"source": "api_or_idle"})
        timer = threading.Timer(0.35, self._fire_shutdown)
        timer.daemon = True
        self._shutdown_timer = timer
        timer.start()
        return {"already_requested": False}

    def _fire_shutdown(self) -> None:
        try:
            cb = self._shutdown_callback
            if callable(cb):
                try:
                    cb()
                except Exception as exc:
                    try:
                        self.logger.error("errors", "关闭回调异常", {"error": str(exc)})
                    except Exception:
                        pass
        finally:
            try:
                self.shutdown()
            except Exception:
                pass

    def shutdown(self) -> None:
        try:
            self._stop_live_refreshes()  # v5.2.1：退出时停止/回收后台 live 增量线程（有超时，不阻塞退出）
        except Exception:
            pass
        with self._mode_lock:
            if self._shutdown_done:
                return
            self._shutdown_done = True
            self._shutdown_requested = True
            old = self.engine
            with self._state_lock:
                self.engine = None
                self.mode = "backtest" if self.mode == "backtest" else self.mode
            if old is not None:
                try:
                    old.stop()
                except Exception as exc:
                    try:
                        self.logger.error("errors", "退出时停止实盘引擎异常", {"error": str(exc)})
                    except Exception:
                        pass
            try:
                self.indicators.close()
            except Exception:
                pass
            try:
                self.logger.info("system", "TradingFlow 已退出", {"version": __version__})
            except Exception:
                pass
            try:
                self.logger.flush()
            except Exception:
                pass
            try:
                self.logger.close()
            except Exception:
                pass

    def close(self) -> None:
        self.shutdown()
