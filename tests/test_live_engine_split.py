"""LiveEngine 拆分回归：helper 回导、杠杆 mixin 继承、无反向 import 与基础语义。

对应 ``tradingflow/live/engine.py`` 的保守拆分：
* 纯 helper → ``engine_helpers.py``（engine.py 回导，既有导入路径不变）；
* 账户杠杆方法 → ``engine_orders.py`` 的 ``LiveEngineLeverageMixin``（engine.py 继承）。

只验证拆分边界与既有语义入口（构造 / 错误映射 / 杠杆选择 / 杠杆刷新与设置），
不启动后台线程、不联网、不触碰真实凭证；成交核心的完整回归见 ``test_hedge_engine.py`` /
``test_leverage_sync.py`` / ``test_paper.py`` 等。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import tradingflow.live.engine as engine_mod
import tradingflow.live.engine_helpers as helpers_mod
import tradingflow.live.engine_orders as orders_mod
from tradingflow.live.engine import LiveEngine
from tradingflow.live.engine_helpers import (
    _LEVERAGE_TTL_SEC,
    _client_order_id,
    _num,
    _to_float,
    map_error_status,
)
from tradingflow.live.engine_orders import LiveEngineLeverageMixin
from tradingflow.live.errors import LiveError

ROOT = Path(__file__).resolve().parents[1]
LIVE_DIR = ROOT / "tradingflow" / "live"
SYM = "BTC-USDT-SWAP"
LEVERAGE_METHODS = (
    "_catalog_max_leverage",
    "_leverage_for",
    "_refresh_leverages",
    "set_symbol_leverage",
)


def _meta(symbol: str = SYM, **overrides):
    row = {
        "symbol": symbol,
        "display": "BTC/USDT",
        "base": "BTC",
        "quote": "USDT",
        "name": "BTC",
        "inst_type": "SWAP",
        "contract_size": 1.0,
        "contract_ccy": "BTC",
        "price_precision": 2,
        "tick_size": 0.01,
        "lot_step": 0.01,
        "min_lots": 0.01,
        "max_lots": 1000.0,
        "reference_price": 100.0,
        "volatility": 0.002,
        "base_volume": 1000.0,
        "tradable": True,
        "leverage": 5.0,
        "max_leverage": 20.0,
        "simulated": False,
    }
    row.update(overrides)
    return row


class _FakeAdapter:
    """最小杠杆适配器：只实现杠杆路径用到的方法，不联网、不启动线程。"""

    adapter_id = "fake"
    display_name = "Fake Leverage"
    environment = "demo"
    td_mode = "cross"
    pos_mode = "net"

    def __init__(self, leverages=None):
        self.leverages = dict(leverages or {})
        self.leverage_calls = []
        self.set_calls = []

    def get_leverages(self, symbols=None, *, force=False):
        self.leverage_calls.append({"symbols": list(symbols or []), "force": bool(force)})
        return {s: dict(self.leverages[s]) for s in (symbols or []) if s in self.leverages}

    def set_leverage(self, symbol, leverage):
        self.set_calls.append((symbol, leverage))
        return {"ok": True, "leverage": float(leverage)}


def _make_engine(adapter=None, *, symbols=None, live_config=None, risk_config=None):
    adapter = adapter if adapter is not None else _FakeAdapter()
    symbols = list(symbols) if symbols is not None else [_meta()]
    return LiveEngine(
        adapter=adapter,
        symbols=symbols,
        live_config=live_config if live_config is not None else {"paper": {"initial_balance": 100000.0, "leverage": 5.0}},
        risk_config=risk_config if risk_config is not None else {"leverage": 5.0},
        factor_engine=None,
        repository=None,
        logger=None,
        scheme_id="split_test",
        scheme={"id": "split_test", "name": "Split Test", "symbols": [row["symbol"] for row in symbols], "timeframe": "5m"},
    )


# ---------------------------------------------------------------------------
# 1. 拆分边界：回导、继承、无反向 import
# ---------------------------------------------------------------------------
def test_helper_reexports_are_the_same_objects():
    for name in ("map_error_status", "_client_order_id", "_to_float", "_num", "_LEVERAGE_TTL_SEC"):
        assert hasattr(engine_mod, name), name
        assert getattr(engine_mod, name) is getattr(helpers_mod, name), name
    assert engine_mod._LEVERAGE_TTL_SEC == 20.0


def test_engine_inherits_leverage_mixin_and_keeps_init_in_engine():
    assert LiveEngine.__bases__ == (LiveEngineLeverageMixin,)
    assert issubclass(LiveEngine, LiveEngineLeverageMixin)
    for name in LEVERAGE_METHODS:
        owner = getattr(LiveEngine, name)
        assert owner is getattr(LiveEngineLeverageMixin, name), name
        assert owner.__qualname__.startswith("LiveEngineLeverageMixin."), name
    assert LiveEngineLeverageMixin.__module__ == "tradingflow.live.engine_orders"
    # __init__ 与全部状态仍由 engine.py 的 LiveEngine 持有，mixin 不定义 __init__。
    assert "__init__" not in vars(LiveEngineLeverageMixin)
    assert LiveEngine.__init__.__qualname__ == "LiveEngine.__init__"
    assert LiveEngine.__init__.__module__ == "tradingflow.live.engine"


def test_engine_module_imports_split_modules():
    src = (LIVE_DIR / "engine.py").read_text(encoding="utf-8")
    assert "from .engine_helpers import (" in src
    assert "from .engine_orders import LiveEngineLeverageMixin" in src
    assert "class LiveEngine(LiveEngineLeverageMixin):" in src


@pytest.mark.parametrize("filename", ["engine_helpers.py", "engine_orders.py"])
def test_split_modules_do_not_import_engine(filename):
    path = LIVE_DIR / filename
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported += 1
                assert "engine" not in alias.name.split("."), (filename, alias.name)
        elif isinstance(node, ast.ImportFrom):
            imported += 1
            module = node.module or ""
            assert "engine" not in module.split("."), (filename, module)
            for alias in node.names:
                assert alias.name != "engine", (filename, module, alias.name)
    assert imported > 0  # 防止 AST 解析失败导致空断言
    text = path.read_text(encoding="utf-8")
    assert "from .engine import" not in text
    assert "from ..live.engine import" not in text
    assert "import tradingflow.live.engine" not in text


# ---------------------------------------------------------------------------
# 2. 纯 helper 语义（迁移后与迁移前一致）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "code, expected",
    [
        ("EXCHANGE_RATE_LIMIT", 429),
        ("DATA_RATE_LIMITED", 429),
        ("SOME_RATE_LIMIT_UPSTREAM", 429),
        ("ADAPTER_NOT_CONFIGURED", 400),
        ("ORDER_NOT_FOUND", 404),
        ("ANYTHING_NOT_FOUND", 404),
        ("RISK_LOCKED", 409),
        ("LIVE_ENGINE_UNAVAILABLE", 503),
        ("LEVERAGE_SET_FAILED", 503),
        ("EXCHANGE_NETWORK_ERROR", 502),
        ("CUSTOM_TIMEOUT_CODE", 502),
    ],
)
def test_map_error_status_explicit_codes(code, expected):
    assert map_error_status(code) == expected
    # 显式命中的规则不受 default 影响
    assert map_error_status(code, default=418) == expected


@pytest.mark.parametrize("code", ["SOMETHING_ELSE", "", None])
def test_map_error_status_falls_back_to_default(code):
    assert map_error_status(code) == 400
    assert map_error_status(code, default=418) == 418


def test_float_helpers_semantics():
    assert _to_float("1.5") == 1.5
    assert _to_float(None) is None
    assert _to_float("bad", 2.0) == 2.0
    assert _to_float(float("nan"), 2.0) == 2.0
    assert _to_float(float("inf"), 2.0) == 2.0
    assert _to_float(True) == 1.0
    assert _num(None) == 0.0
    assert _num("2.5") == 2.5
    assert _num("bad", 3.0) == 3.0
    assert _num(float("nan"), 4.0) == 4.0


def test_client_order_id_format_and_uniqueness():
    ids = {_client_order_id() for _ in range(50)}
    assert len(ids) == 50
    for oid in ids:
        assert re.fullmatch(r"pq[0-9a-f]{20}", oid)


# ---------------------------------------------------------------------------
# 3. 基础构造：__init__ 仍初始化全部杠杆状态，且构造不触发适配器请求
# ---------------------------------------------------------------------------
def test_engine_construction_initializes_leverage_state():
    adapter = _FakeAdapter()
    engine = _make_engine(adapter)
    assert engine.adapter is adapter
    assert engine.symbol_map == {SYM: _meta()}
    assert engine.symbol_list == [SYM]
    assert engine.leverage_map == {}
    assert engine.leverage_updated_at_ms == 0
    assert engine._leverage_loaded_at == 0.0
    assert engine._risk_leverage == 5.0
    assert engine._is_running() is False
    assert engine._state_lock is not None
    assert engine._exec_lock is not None
    assert engine.risk is not None
    assert adapter.leverage_calls == []
    assert adapter.set_calls == []


# ---------------------------------------------------------------------------
# 4. 杠杆纯函数 / 迁移后的杠杆方法
# ---------------------------------------------------------------------------
def test_leverage_for_side_then_aggregate_then_fallback():
    engine = _make_engine()
    engine._risk_leverage = 5.0
    # 无 map / 未知标的 → 回退 _risk_leverage
    assert engine._leverage_for(SYM, "long") == 5.0
    assert engine._leverage_for("UNKNOWN-USDT-SWAP", "short") == 5.0
    engine.leverage_map = {
        SYM: {"symbol": SYM, "long": 7.0, "short": 4.0, "leverage": 6.0},
        "ONLY_LONG": {"symbol": "ONLY_LONG", "long": 9.0, "leverage": 8.0},
        "BROKEN": {"symbol": "BROKEN", "long": "bad", "leverage": None},
    }
    assert engine._leverage_for(SYM, "long") == 7.0
    assert engine._leverage_for(SYM, "buy") == 7.0
    assert engine._leverage_for(SYM, "short") == 4.0
    assert engine._leverage_for(SYM, "sell") == 4.0
    assert engine._leverage_for(SYM) == 6.0
    assert engine._leverage_for(SYM, "net") == 6.0
    assert engine._leverage_for("ONLY_LONG", "short") == 8.0  # 该方向缺失 → 综合 leverage
    assert engine._leverage_for("BROKEN", "long") == 5.0  # 无效值 → 回退
    engine._risk_leverage = 3.0
    assert engine._leverage_for("UNKNOWN-USDT-SWAP", "long") == 3.0
    engine._risk_leverage = 0.0
    assert engine._leverage_for("UNKNOWN-USDT-SWAP", "long") == 5.0


def test_catalog_max_leverage_prefers_symbol_meta_then_adapter_helper():
    class _CatalogAdapter(_FakeAdapter):
        def __init__(self, value):
            super().__init__()
            self.catalog_value = value

        def _catalog_max_leverage(self, symbol):
            if isinstance(self.catalog_value, BaseException):
                raise self.catalog_value
            return self.catalog_value

    engine = _make_engine(_CatalogAdapter(50.0), symbols=[_meta(max_leverage=25.0)])
    assert engine._catalog_max_leverage(SYM) == 25.0
    engine.symbol_map[SYM]["max_leverage"] = None
    assert engine._catalog_max_leverage(SYM) == 50.0
    engine.adapter.catalog_value = "bad"
    assert engine._catalog_max_leverage(SYM) is None
    engine.adapter.catalog_value = RuntimeError("catalog down")
    assert engine._catalog_max_leverage(SYM) is None
    assert engine._catalog_max_leverage("UNKNOWN-USDT-SWAP") is None


def test_refresh_leverages_updates_map_and_respects_ttl():
    adapter = _FakeAdapter(
        {
            SYM: {
                "symbol": SYM,
                "long": 7.0,
                "short": 4.0,
                "net": None,
                "leverage": 7.0,
                "mgn_mode": "cross",
            }
        }
    )
    engine = _make_engine(adapter)
    assert engine._refresh_leverages(force=True) is True
    row = engine.leverage_map[SYM]
    assert row["long"] == 7.0 and row["short"] == 4.0 and row["leverage"] == 7.0
    assert row["max_leverage"] == 20.0  # 适配器未给 → symbols meta
    assert row["mgn_mode"] == "cross"
    assert row["source"] == "okx_account"
    assert engine.leverage_updated_at_ms > 0
    assert engine._leverage_loaded_at > 0
    assert engine._leverage_for(SYM, "long") == 7.0
    assert engine._leverage_for(SYM, "short") == 4.0
    calls = len(adapter.leverage_calls)
    assert engine._refresh_leverages() is False  # TTL 内节流，不打适配器
    assert len(adapter.leverage_calls) == calls
    assert adapter.leverage_calls[0] == {"symbols": [SYM], "force": True}


def test_refresh_leverages_failure_keeps_old_values():
    adapter = _FakeAdapter({SYM: {"symbol": SYM, "long": 7.0, "short": 4.0, "leverage": 7.0}})
    engine = _make_engine(adapter)
    assert engine._refresh_leverages(force=True) is True
    before = dict(engine.leverage_map[SYM])
    ts = engine.leverage_updated_at_ms

    def boom(symbols=None, *, force=False):
        raise RuntimeError("network down")

    adapter.get_leverages = boom
    assert engine._refresh_leverages(force=True) is False
    assert engine.leverage_map[SYM] == before
    assert engine.leverage_updated_at_ms == ts
    assert engine._leverage_for(SYM, "long") == 7.0


def test_refresh_leverages_noop_without_adapter_support():
    bare = _make_engine(object())  # 无 get_leverages（类似 Paper / 旧插件）
    assert bare._refresh_leverages(force=True) is False
    assert bare.leverage_map == {}
    assert bare.leverage_updated_at_ms == 0


def test_set_symbol_leverage_updates_map_after_adapter_success():
    adapter = _FakeAdapter({SYM: {"symbol": SYM, "long": 7.0, "short": 4.0, "leverage": 7.0, "max_leverage": 20.0}})
    engine = _make_engine(adapter)
    engine._started = True
    out = engine.set_symbol_leverage({"symbol": SYM, "leverage": 5})
    assert out["ok"] is True and out["symbol"] == SYM
    assert out["leverage"] == 5.0 and out["long"] == 5.0 and out["short"] == 5.0
    assert out["max_leverage"] == 20.0 and out["mgn_mode"] == "cross"
    assert out["leverage_map"]["leverage"] == 5.0
    assert adapter.set_calls == [(SYM, 5)]
    assert engine.leverage_map[SYM]["leverage"] == 5.0
    assert engine.leverage_map[SYM]["long"] == 5.0
    assert engine.leverage_updated_at_ms == out["leverage_updated_at_ms"] > 0
    assert engine._leverage_for(SYM, "long") == 5.0


@pytest.mark.parametrize(
    "payload",
    [
        {"symbol": "", "leverage": 3},
        {"symbol": "UNKNOWN-USDT-SWAP", "leverage": 3},
        {"symbol": SYM, "leverage": 0},
        {"symbol": SYM, "leverage": 21},
        {"symbol": SYM, "leverage": 2.5},
        {"symbol": SYM, "leverage": True},
        {"symbol": SYM, "leverage": "abc"},
        {"symbol": SYM},
        None,
    ],
)
def test_set_symbol_leverage_rejects_invalid_payload_without_side_effects(payload):
    adapter = _FakeAdapter()
    engine = _make_engine(adapter)
    engine._started = True
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage(payload)
    assert ei.value.status == 400
    assert adapter.set_calls == []
    assert engine.leverage_map == {}
    assert engine.leverage_updated_at_ms == 0


def test_set_symbol_leverage_requires_running_engine():
    adapter = _FakeAdapter()
    engine = _make_engine(adapter)
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage({"symbol": SYM, "leverage": 3})
    assert ei.value.code == "LIVE_ENGINE_UNAVAILABLE"
    assert ei.value.status == 503
    assert adapter.set_calls == []
    assert engine.leverage_map == {}


def test_set_symbol_leverage_not_supported_without_adapter_setter():
    adapter = _FakeAdapter()
    adapter.set_leverage = None  # 模拟 Paper：无 set_leverage
    engine = _make_engine(adapter)
    engine._started = True
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage({"symbol": SYM, "leverage": 3})
    assert ei.value.code == "LEVERAGE_NOT_SUPPORTED"
    assert ei.value.status == 400
    assert engine.leverage_map == {}
    assert engine.leverage_updated_at_ms == 0
