"""controller 功能拆分回归：mixin 继承 / helper 回导 / 无反向依赖 / 关键缓存行为。

拆分目标：
* ``controller_klines.py``：K 线加载、本地缓存、live 热缓存与后台刷新（ControllerKlinesMixin）。
* ``controller_market.py``：盘口 / 逐笔 / 缩略图 / 标的目录 / 收藏（ControllerMarketMixin）。
* ``controller_helpers.py``：回测区间校验、数据源错误映射、K 线清洗（纯顶层 helper）。

本文件只做离线检查与 tmp_path 行为验证，不访问真实网络。
"""
from __future__ import annotations

import ast
import inspect
import threading
from pathlib import Path
from typing import Any, Dict, List, Set

import pytest

from tradingflow.datasources import DataSourceError
from tradingflow.live.errors import LiveError
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.services import controller as controller_module
from tradingflow.services import controller_helpers as helpers_module
from tradingflow.services import controller_klines as klines_module
from tradingflow.services import controller_market as market_module
from tradingflow.services.controller import (
    ALL_HISTORY_MAX_BARS,
    ALL_HISTORY_OTHER_SOURCE_CAP,
    ALL_KLINES_TTL_SEC,
    DEFAULT_KLINES_LIMIT,
    KLINES_TTL_SEC,
    MAX_KLINES_LIMIT,
    SPARKLINE_LIMIT,
    SPARKLINE_TTL_SEC,
    AppController,
)
from tradingflow.services.controller_helpers import (
    _bt_range_expected,
    _clean_klines,
    _data_source_live_error,
    _validate_bt_range,
)
from tradingflow.services.controller_klines import ControllerKlinesMixin
from tradingflow.services.controller_market import ControllerMarketMixin

MIGRATED_KLINES = (
    "_require_symbol",
    "_require_timeframe",
    "_create_data_source",
    "_kline_cache",
    "_live_key",
    "_live_key_lock",
    "_live_state",
    "_live_refresh_interval",
    "_live_tail_target",
    "_live_health",
    "_live_fetch_rows",
    "_seed_live_from_full",
    "_live_cold_fill",
    "_maybe_schedule_live_refresh",
    "_flush_live_to_full",
    "_live_refresh_worker",
    "wait_live_refresh",
    "live_cache_stats",
    "_stop_live_refreshes",
    "_cached_live_klines",
    "_offline_cached_klines",
    "_load_klines",
    "get_klines",
)
MIGRATED_MARKET = (
    "get_symbols",
    "list_instruments",
    "activate_symbol",
    "_last_price_for_symbol",
    "get_orderbook",
    "get_trades",
    "get_sparklines",
    "get_favorites",
    "update_favorites",
)
RETAINED_IN_CONTROLLER = (
    "__init__",
    "start",
    "shutdown",
    "set_mode",
    "snapshot",
    "bootstrap",
    "run_backtest",
    "prepare_backtest_data",
    "get_logs",
    "get_ui",
    "update_ui",
    "manual_order",
    "get_risk_settings",
)

SERVICE_DIR = Path(controller_module.__file__).resolve().parent
CONTROLLER_SRC = Path(controller_module.__file__).read_text(encoding="utf-8")
KLINES_SRC = Path(klines_module.__file__).read_text(encoding="utf-8")
MARKET_SRC = Path(market_module.__file__).read_text(encoding="utf-8")
HELPERS_SRC = Path(helpers_module.__file__).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _class_node(src: str, name: str) -> ast.ClassDef:
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError("class %s not found" % name)


def _self_attrs(node: ast.AST) -> Set[str]:
    out: Set[str] = set()
    for item in ast.walk(node):
        if (
            isinstance(item, ast.Attribute)
            and isinstance(item.value, ast.Name)
            and item.value.id == "self"
        ):
            out.add(item.attr)
    return out


def _module_imports(src: str) -> List[str]:
    tree = ast.parse(src)
    names: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.append("." * node.level + (node.module or ""))
    return names


def _param_names(fn: Any) -> List[str]:
    return list(inspect.signature(fn).parameters)


class _FakeDataSource:
    """离线假数据源：回测 get_klines / 合成盘口 / 逐笔 / 缩略图共用。"""

    display_name = "Fake"
    is_demo = False

    def __init__(self, rows: List[Dict[str, Any]]) -> None:
        self.rows = rows
        self.closed = False

    def get_realtime(self, symbol: str, timeframe: str, limit: int = 300) -> List[Dict[str, Any]]:
        return [dict(row) for row in self.rows[-int(limit):]]

    def close(self) -> None:
        self.closed = True


@pytest.fixture()
def ctrl(tmp_path: Path):
    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    controller = AppController(
        paths,
        logger=StructuredLogger(paths.logs_dir, "INFO"),
        ui_mode=False,
    )
    try:
        yield controller
    finally:
        try:
            controller._stop_live_refreshes(0.1)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 1) 继承关系 / 方法归属 / 构造签名
# ---------------------------------------------------------------------------
def test_app_controller_uses_mixins_in_declared_order():
    assert AppController.__mro__[:3] == (
        AppController,
        ControllerKlinesMixin,
        ControllerMarketMixin,
    )
    assert issubclass(AppController, ControllerKlinesMixin)
    assert issubclass(AppController, ControllerMarketMixin)
    # 两个 mixin 都不得定义 __init__/__new__，避免改变构造顺序与 super() 语义。
    assert "__init__" not in vars(ControllerKlinesMixin)
    assert "__new__" not in vars(ControllerKlinesMixin)
    assert "__init__" not in vars(ControllerMarketMixin)
    assert "__new__" not in vars(ControllerMarketMixin)
    # 构造仍由 controller.py 的 AppController.__init__ 负责（_run_lock 等状态在 __init__ 初始化）。
    assert AppController.__init__.__module__ == controller_module.__name__
    assert "__init__" in vars(AppController)


def test_constructor_signature_unchanged():
    sig = inspect.signature(AppController.__init__)
    assert list(sig.parameters) == ["self", "paths", "config", "logger", "ui_mode"]
    assert sig.parameters["config"].default is None
    assert sig.parameters["logger"].default is None
    assert sig.parameters["ui_mode"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig.parameters["ui_mode"].default is False
    # 类级别签名（实例化视角）：paths 必填，其余关键字/默认值不变。
    cls_sig = inspect.signature(AppController)
    assert list(cls_sig.parameters) == ["paths", "config", "logger", "ui_mode"]
    assert cls_sig.parameters["ui_mode"].kind is inspect.Parameter.KEYWORD_ONLY


def test_migrated_methods_resolve_to_expected_mixins():
    for name in MIGRATED_KLINES:
        fn = getattr(AppController, name)
        assert name not in vars(AppController), "%s 不应再定义在 controller.py 类体内" % name
        assert fn.__module__ == klines_module.__name__, name
    for name in MIGRATED_MARKET:
        fn = getattr(AppController, name)
        assert name not in vars(AppController), "%s 不应再定义在 controller.py 类体内" % name
        assert fn.__module__ == market_module.__name__, name
    # 未迁移的核心方法仍在 AppController 类体内。
    for name in RETAINED_IN_CONTROLLER:
        assert name in vars(AppController), name
        assert getattr(AppController, name).__module__ == controller_module.__name__, name


def test_public_method_signatures_unchanged():
    expected = {
        "get_klines": ["self", "symbol", "timeframe", "limit", "source"],
        "get_orderbook": ["self", "symbol", "depth"],
        "get_trades": ["self", "symbol", "limit"],
        "get_sparklines": ["self"],
        "get_symbols": ["self"],
        "list_instruments": ["self", "filters", "kwargs"],
        "activate_symbol": ["self", "symbol"],
        "get_favorites": ["self"],
        "update_favorites": ["self", "payload"],
        "wait_live_refresh": ["self", "timeout", "key"],
        "live_cache_stats": ["self"],
    }
    for name, params in expected.items():
        assert _param_names(getattr(AppController, name)) == params, name

    sig = inspect.signature(AppController.get_klines)
    assert sig.parameters["limit"].default == DEFAULT_KLINES_LIMIT
    assert sig.parameters["source"].default is None
    assert inspect.signature(AppController.get_trades).parameters["limit"].default == 50
    assert inspect.signature(AppController.wait_live_refresh).parameters["timeout"].default == 3.0
    assert inspect.signature(AppController.wait_live_refresh).parameters["key"].default is None
    assert inspect.signature(AppController.list_instruments).parameters["filters"].default is None
    assert inspect.signature(AppController.list_instruments).parameters["kwargs"].kind is inspect.Parameter.VAR_KEYWORD


def test_no_duplicate_method_definitions_in_controller_class():
    cls = _class_node(CONTROLLER_SRC, "AppController")
    names = [m.name for m in cls.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    assert duplicates == []


# ---------------------------------------------------------------------------
# 2) 原模块 helper / 常量回导与行为
# ---------------------------------------------------------------------------
def test_original_module_helpers_are_reexported():
    assert controller_module._bt_range_expected is helpers_module._bt_range_expected
    assert controller_module._validate_bt_range is helpers_module._validate_bt_range
    assert controller_module._data_source_live_error is helpers_module._data_source_live_error
    assert controller_module._clean_klines is helpers_module._clean_klines
    # 迁移到领域模块的常量仍可从 controller 导入（tests/test_backtest_live_sync.py 等依赖）。
    assert controller_module.ALL_HISTORY_MAX_BARS == ALL_HISTORY_MAX_BARS == 300_000
    assert controller_module.ALL_HISTORY_OTHER_SOURCE_CAP == ALL_HISTORY_OTHER_SOURCE_CAP
    assert controller_module.ALL_KLINES_TTL_SEC == ALL_KLINES_TTL_SEC == 300.0
    assert controller_module.DEFAULT_KLINES_LIMIT == DEFAULT_KLINES_LIMIT == 420
    assert controller_module.KLINES_TTL_SEC == KLINES_TTL_SEC == 1.5
    assert controller_module.MAX_KLINES_LIMIT == MAX_KLINES_LIMIT == 300_000
    assert controller_module.SPARKLINE_LIMIT == SPARKLINE_LIMIT == 40
    assert controller_module.SPARKLINE_TTL_SEC == SPARKLINE_TTL_SEC == 2.0
    assert controller_module.ALL_HISTORY_MAX_BARS is klines_module.ALL_HISTORY_MAX_BARS
    assert controller_module.SPARKLINE_LIMIT is market_module.SPARKLINE_LIMIT


def test_bt_range_helpers_behavior():
    # 已收盘口径：now - tf 为最后一根已收盘 K 线的开盘时间。
    assert _bt_range_expected(0, 600_000, 60_000, 600_000) == 10
    assert _bt_range_expected(600_000, 600_000, 60_000, 600_000) == 0
    assert _validate_bt_range(0, 600_000, 60_000, 600_000) == 10
    # 不足 10 根 → INVALID_ARGUMENT / 400。
    with pytest.raises(LiveError) as low:
        _validate_bt_range(0, 60_000, 60_000, 600_000)
    assert low.value.code == "INVALID_ARGUMENT" and low.value.status == 400
    assert "不足 10 根" in low.value.message
    # 超过 16000 根 → INVALID_ARGUMENT / 400。
    with pytest.raises(LiveError) as high:
        _validate_bt_range(0, 20_000 * 60_000, 60_000, 20_000 * 60_000)
    assert high.value.code == "INVALID_ARGUMENT" and high.value.status == 400
    assert "16000" in high.value.message


def test_data_source_live_error_mapping_behavior():
    mapped = _data_source_live_error(DataSourceError("限频", "RATE_LIMIT", {"upstream_code": "50011"}))
    assert isinstance(mapped, LiveError)
    assert mapped.code == "RATE_LIMIT"
    assert mapped.status == 429
    assert mapped.message == "限频"
    assert mapped.details == {"upstream_code": "50011"}
    timeout = _data_source_live_error(DataSourceError("上游超时", "TIMEOUT"))
    assert timeout.code == "TIMEOUT" and timeout.status == 502


def test_clean_klines_behavior():
    rows = [
        {"time": 2, "open": 1, "high": 1, "low": 1, "close": 1, "volume": -5},
        {"time": 1, "open": 2, "high": 1, "low": 3, "close": 2, "volume": 5},
        {"time": 3, "open": 0, "high": 1, "low": 1, "close": 1, "volume": 1},
        "not-a-dict",
        {"time": 4, "open": "bad", "high": 1, "low": 1, "close": 1},
    ]
    cleaned = _clean_klines(rows, 10)
    assert [bar["time"] for bar in cleaned] == [1, 2]
    # high/low 被 open/close 夹紧；volume 负数归零；无效行被丢弃。
    assert cleaned[0] == {"time": 1, "open": 2.0, "high": 2.0, "low": 2.0, "close": 2.0, "volume": 5.0}
    assert cleaned[1] == {"time": 2, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 0.0}
    assert [bar["time"] for bar in _clean_klines(rows, 1)] == [2]


# ---------------------------------------------------------------------------
# 3) mixin 无反向 import / 只使用宿主已定义状态与方法
# ---------------------------------------------------------------------------
def test_mixins_do_not_import_controller_module():
    for name, src in (
        ("controller_klines.py", KLINES_SRC),
        ("controller_market.py", MARKET_SRC),
        ("controller_helpers.py", HELPERS_SRC),
    ):
        imports = _module_imports(src)
        forbidden = [
            mod
            for mod in imports
            if mod in ("controller", ".controller", "..services.controller")
            or mod.endswith(".controller")
            or "services.controller" in mod
        ]
        assert forbidden == [], "%s 反向 import controller：%s" % (name, forbidden)
        # 允许依赖 controller_helpers，但不得 import controller 本体。
        assert "controller import" not in src, name


def test_mixin_self_attributes_are_initialized_in_init_or_defined():
    app_cls = _class_node(CONTROLLER_SRC, "AppController")
    init = next(
        m for m in app_cls.body if isinstance(m, ast.FunctionDef) and m.name == "__init__"
    )
    init_attrs = {
        node.attr
        for node in ast.walk(init)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
        and isinstance(node.ctx, ast.Store)
    }
    # 构造状态必须仍在 __init__ 初始化（拆分不搬走 _run_lock 等）。
    for required in (
        "_run_lock",
        "_mode_lock",
        "_state_lock",
        "_cache_lock",
        "_klines_cache",
        "_kline_cache_store",
        "_kline_cache_ready",
        "_live_refresh_lock",
        "_live_refresh_stop",
        "_live_refresh_threads",
        "_live_refresh_state",
        "_live_key_locks",
        "_live_refresh_stats",
        "_spark_cache",
        "_catalog_lock",
        "_activated_symbols",
    ):
        assert required in init_attrs, required

    klines_cls = _class_node(KLINES_SRC, "ControllerKlinesMixin")
    market_cls = _class_node(MARKET_SRC, "ControllerMarketMixin")
    klines_methods = [m for m in klines_cls.body if isinstance(m, ast.FunctionDef)]
    market_methods = [m for m in market_cls.body if isinstance(m, ast.FunctionDef)]
    defined_methods = {m.name for m in klines_methods} | {m.name for m in market_methods}
    host_methods = {
        m.name for m in app_cls.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    known = init_attrs | host_methods | defined_methods
    for method in klines_methods + market_methods:
        missing = _self_attrs(method) - known
        assert missing == set(), "%s 使用了未定义属性：%s" % (method.name, sorted(missing))


# ---------------------------------------------------------------------------
# 4) 关键缓存函数 / 状态仍可被调用且基本行为不变
# ---------------------------------------------------------------------------
def test_constructor_still_initializes_runtime_state(ctrl):
    # _run_lock 等仍是可用的锁对象，且初始未加锁。
    assert ctrl._run_lock.acquire(blocking=False) is True
    ctrl._run_lock.release()
    assert ctrl._cache_lock.acquire(blocking=False) is True
    ctrl._cache_lock.release()
    assert ctrl._mode_lock.acquire(blocking=False) is True
    ctrl._mode_lock.release()
    assert ctrl._klines_cache == {}
    assert ctrl._kline_cache_ready is False and ctrl._kline_cache_store is None
    assert ctrl._live_refresh_state == {}
    assert ctrl._live_refresh_threads == {}
    assert ctrl._live_refresh_stop.is_set() is False
    assert ctrl._live_refresh_interval_sec is None
    assert ctrl._live_flush_bars == 64
    assert ctrl._live_flush_interval_sec == 300.0
    assert ctrl._spark_cache is None
    assert isinstance(ctrl._live_refresh_lock, type(threading.Lock()))


def test_kline_cache_and_live_state_basic_behavior(ctrl):
    store = ctrl._kline_cache()
    assert store is not None
    assert ctrl._kline_cache() is store  # 懒加载单例
    assert ctrl._kline_cache_ready is True

    # 纯静态/无 IO 的 live 缓存辅助函数。
    assert ctrl._live_key("BTC-USDT-SWAP", "15m") == "okx/BTC-USDT-SWAP/15m"
    assert ctrl._live_tail_target(420, store) == 484  # 420 + LIVE_TAIL_BUFFER_BARS(64)
    assert ctrl._live_refresh_interval(store) == 1.0
    ctrl._live_refresh_interval_sec = 0.25
    assert ctrl._live_refresh_interval(store) == 0.25

    # _live_state(key) 仍按 key 懒建状态（原 controller 中同名无参 _live_state 已被移除，
    # 运行时一直以 kline 版为准；此处直接回归调用签名）。
    with ctrl._live_refresh_lock:
        state = ctrl._live_state("test/key")
        assert state["inflight"] is False and state["last_ok_ms"] == 0
        assert state["ok_seq"] == 0 and state["thread"] is None
        state["last_ok_ms"] = 123
    assert ctrl._live_state("test/key") is state
    assert ctrl._live_state("other/key") is not state
    health = ctrl._live_health(store, "BTC-USDT-SWAP", "15m")
    assert health["offline"] is False
    assert set(health) >= {"stale", "cache_age_ms", "last_ok_ms"}

    stats = ctrl.live_cache_stats()
    assert stats["threads_alive"] == 0
    assert set(stats["counters"]) >= {
        "scheduled", "ok", "failed", "empty", "local_returns", "cold_fetches", "flushed",
    }
    assert stats["keys"]["test/key"]["last_ok_ms"] == 123
    assert ctrl.wait_live_refresh(0.1) is True

    # 非 OKX 适配器 / 空缓存走原分支：返回 None。
    assert ctrl._cached_live_klines(object(), "BTC-USDT-SWAP", "15m", 10, False) is None
    assert ctrl._offline_cached_klines("BTC-USDT-SWAP", "15m", 10, False) is None

    ctrl._stop_live_refreshes(0.1)
    assert ctrl._live_refresh_stop.is_set() is True


def test_klines_and_market_paths_work_through_mixins(ctrl, tmp_path):
    ctrl.mode = "backtest"
    rows = [
        {
            "time": 1_800_000_000_000 + i * 900_000,
            "open": 100.0 + i,
            "high": 101.0 + i,
            "low": 99.0 + i,
            "close": 100.5 + i,
            "volume": 10.0,
        }
        for i in range(80)
    ]
    created: List[Any] = []

    def fake_create(source_id: Any):
        ds = _FakeDataSource(rows)
        created.append(ds)
        return ds, "fake", {}

    ctrl._create_data_source = fake_create  # 实例级注入（与原测试 monkeypatch 方式一致）

    # get_klines → _load_klines → _clean_klines；第二次命中控制器 TTL 缓存，不重复建 DS。
    out = ctrl.get_klines("BTC-USDT-SWAP", "15m", 5)
    assert out["symbol"] == "BTC-USDT-SWAP" and out["timeframe"] == "15m"
    assert out["limit"] == 5 and len(out["klines"]) == 5
    assert out["mode"] == "backtest" and out["all_history"] is False
    assert out["source"] == {"id": "fake", "display_name": "Fake", "is_demo": False}
    assert out["source_is_demo"] is False and out["simulated"] is False
    assert out["offline"] is False and out["stale"] is False
    assert "server_time_ms" in out
    again = ctrl.get_klines("BTC-USDT-SWAP", "15m", 5)
    assert again["klines"] == out["klines"]
    assert len(created) == 1 and created[0].closed is True

    # get_orderbook / get_trades → _last_price_for_symbol → _load_klines（跨 mixin 调用）。
    ob = ctrl.get_orderbook("BTC-USDT-SWAP", 3)
    assert ob["mode"] == "backtest" and ob["simulated"] is True and ob["ok"] is True
    assert ob["method"] == "synthetic"
    assert len(ob["asks"]) == 3 and len(ob["bids"]) == 3
    assert ob["last_price"] == 179.5  # 最新一根 close（100.5 + 79）

    trades = ctrl.get_trades("BTC-USDT-SWAP", 5)
    assert trades["symbol"] == "BTC-USDT-SWAP" and trades["mode"] == "backtest"
    assert trades["count"] == 5 and len(trades["trades"]) == 5
    assert trades["simulated"] is True and trades["limit"] == 5

    spark = ctrl.get_sparklines()
    assert spark["ok"] is True and spark["mode"] == "backtest"
    assert set(spark["sparklines"]) == set(ctrl.symbol_list)
    assert spark["source"] == {"id": "fake", "is_demo": False}
    assert spark["range"] == {"timeframe": "1m", "limit": SPARKLINE_LIMIT}

    # 标的列表 / 目录 / 收藏仍走 mixin 且返回结构不变。
    symbols = ctrl.get_symbols()
    assert symbols["count"] == len(ctrl.symbol_list)
    symbols["symbols"][0]["symbol"] = "MUTATED"
    assert ctrl.symbols[0]["symbol"] != "MUTATED"  # deepcopy 防外部修改

    instruments = ctrl.list_instruments(limit=3)
    assert instruments["ok"] is True and len(instruments["instruments"]) == 3
    assert ctrl.activate_symbol("BTC-USDT-SWAP")["activated"] is False

    saved = ctrl.update_favorites(
        {"favorites": {"groups": [{"id": "g1", "name": "G"}], "items": {"BTC-USDT-SWAP": "g1"}}}
    )
    assert saved["favorites"] == {"groups": [{"id": "g1", "name": "G"}], "items": {"BTC-USDT-SWAP": "g1"}}
    assert ctrl.get_favorites()["favorites"] == saved["favorites"]
