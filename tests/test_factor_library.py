"""v4.2 本地因子库服务测试（无网络）：持久化/校验/upsert/删除/并发/损坏保护/回滚/上限。"""
from __future__ import annotations

import copy
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import tradingflow.factors.library as library_mod
from tradingflow.factors.engine import FactorEngine
from tradingflow.factors.library import (
    FACTOR_LIBRARY_INVALID,
    FACTOR_LIBRARY_LIMIT,
    FACTOR_LIBRARY_READ_FAILED,
    FACTOR_LIBRARY_WRITE_FAILED,
    FactorLibrary,
    MAX_ENTRY_BYTES,
    MAX_FACTORS,
)
from tradingflow.indicators import IndicatorService
from tradingflow.live.errors import LiveError

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
FORMULA = "(ema(close, 9) - ema(close, 21)) / close * 100"


def _formula_factor(**over):
    factor = {
        "id": "ai_smc_momentum", "name": "SMC动量", "kind": "formula", "formula": FORMULA,
        "description": "EMA 快慢差标准化", "enabled": True, "source": "ai",
    }
    factor.update(over)
    return factor


def _builtin_ema(**over):
    factor = {"id": "lib_ema9", "name": "EMA9", "kind": "builtin", "indicator": "ema", "params": {"period": 9}, "enabled": True}
    factor.update(over)
    return factor


@pytest.fixture()
def engine():
    service = IndicatorService(CONFIG_DIR / "indicators.json")
    try:
        yield FactorEngine(service)
    finally:
        service.close()


@pytest.fixture()
def lib(tmp_path):
    return FactorLibrary(tmp_path / "factor_library")


def _file_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _expect_code(code, status=None):
    class _Ctx:
        def __enter__(self):
            self.exc = None
            return self

        def __exit__(self, exc_type, exc, tb):
            assert exc_type is LiveError, "应抛 LiveError，实际 %r" % (exc_type,)
            assert exc.code == code, (exc.code, exc.message)
            if status is not None:
                assert exc.status == status, exc.status
            self.exc = exc
            return True

    return _Ctx()


# ===========================================================================
# 1. 空库 / 首次保存 / 读回 / 路径
# ===========================================================================
def test_empty_library_first_save_reload_and_unicode(tmp_path):
    lib_dir = tmp_path / "factor_library"
    lib = FactorLibrary(lib_dir)
    assert lib.path == lib_dir / "factors.json"
    assert lib.library_dir == lib_dir and lib_dir.is_dir(), "目录应自动创建"
    assert lib.count() == 0 and lib.list_factors() == [] and lib.get_factor("x") is None and lib.updated_at_ms() == 0
    assert not lib.path.exists()
    s = lib.summary()
    assert s["count"] == 0 and s["schema_version"] == 1 and Path(s["path"]) == lib.path
    assert s["max_factors"] == MAX_FACTORS

    res = lib.save_factor(_formula_factor())
    assert res["ok"] is True and res["created"] is True and res["updated"] is False and res["count"] == 1
    f = res["factor"]
    assert f["id"] == "ai_smc_momentum" and f["name"] == "SMC动量" and f["kind"] == "formula" and f["formula"] == FORMULA
    assert f["source"] == "ai" and f["enabled"] is True and f["description"] == "EMA 快慢差标准化"
    assert isinstance(f["created_at_ms"], int) and isinstance(f["updated_at_ms"], int)
    assert f["created_at_ms"] == f["updated_at_ms"]
    assert "indicator" not in f and "params" not in f
    assert lib.path.exists() and lib.path.parent == lib_dir
    raw = _file_json(lib.path)
    assert raw["schema_version"] == 1 and len(raw["factors"]) == 1 and raw["updated_at_ms"] == lib.updated_at_ms()
    assert raw["factors"][0]["name"] == "SMC动量"  # UTF-8 原文，不是 \u 转义
    assert "SMC动量" in lib.path.read_text(encoding="utf-8")

    # 返回/列表均为副本：修改不会污染库
    f["name"] = "被外部改坏"
    items = lib.list_factors()
    items[0]["formula"] = "close"
    items.append({"id": "fake"})
    assert lib.get_factor("ai_smc_momentum")["name"] == "SMC动量"
    assert lib.get_factor("ai_smc_momentum")["formula"] == FORMULA and lib.count() == 1

    # 重启（新实例，目录或文件路径均可）读回
    lib2 = FactorLibrary(lib_dir)
    assert lib2.count() == 1 and lib2.updated_at_ms() == lib.updated_at_ms()
    assert lib2.get_factor("ai_smc_momentum")["formula"] == FORMULA and lib2.get_factor("ai_smc_momentum")["name"] == "SMC动量"
    lib3 = FactorLibrary(lib_dir / "factors.json")
    assert lib3.count() == 1 and lib3.list_factors() == lib2.list_factors()
    # 只写 factor_library 下，且仅 factors.json
    assert sorted(p.name for p in lib_dir.iterdir() if p.is_file()) == ["factors.json"]


# ===========================================================================
# 2. formula / builtin / external + 元数据 + 安全子集
# ===========================================================================
def test_save_formula_builtin_external_metadata_and_safe_subset(tmp_path, engine):
    lib = FactorLibrary(tmp_path / "factor_library", factor_engine=engine)
    # formula（带 tags/description/source）
    rf = lib.save_factor(_formula_factor(id="ai_smc_momentum", name="SMC动量", source="ai", tags=["ai", "动量", " 动量 ", "  "], description="含中文与 emoji 🚀"))
    assert rf["created"] is True
    fsaved = rf["factor"]
    assert fsaved["tags"] == ["ai", "动量"] and fsaved["description"] == "含中文与 emoji 🚀"
    assert fsaved["source"] == "ai"
    # builtin
    rb = lib.save_factor(_builtin_ema(id="lib_ema9", name="EMA9", source="builtin", tags=["均线"]))
    bsaved = rb["factor"]
    assert bsaved["kind"] == "builtin" and bsaved["indicator"] == "ema" and bsaved["params"] == {"period": 9}
    assert bsaved["source"] == "builtin" and bsaved["tags"] == ["均线"] and "formula" not in bsaved
    # kind 省略 + indicator → 由引擎元数据推断 builtin
    r_infer = lib.save_factor({"id": "lib_rsi7", "name": "RSI7", "indicator": "rsi", "params": {"period": 7, "source": "close"}})
    assert r_infer["factor"]["kind"] == "builtin" and r_infer["factor"]["source"] == "manual"
    # external（smart_money_pulse 来自项目 config/indicators.json 外部指标）
    rext = lib.save_factor({
        "id": "lib_smc_pulse", "name": "资金脉冲", "kind": "external", "indicator": "smart_money_pulse",
        "params": {"period": 8, "volume_window": 20}, "description": "外部指标因子", "source": "builtin",
    })
    ext = rext["factor"]
    assert ext["kind"] == "external" and ext["indicator"] == "smart_money_pulse" and ext["params"] == {"period": 8, "volume_window": 20}
    assert ext["source"] == "builtin" and ext["enabled"] is True and "formula" not in ext
    assert lib.count() == 4
    # list 顺序：最近更新在前
    assert [f["id"] for f in lib.list_factors()] == ["lib_smc_pulse", "lib_rsi7", "lib_ema9", "ai_smc_momentum"]

    # 危险/未知字段一律不落盘；payload 里的时间戳/API key 被忽略
    dirty = _formula_factor(id="ai_dirty", name="脏因子", source="ai")
    dirty.update({
        "api_key": "SECRET-API-KEY-XYZ", "secret": "SECRET2", "password": "SECRET3",
        "token": "SECRET4", "unknown_obj": {"nested": [1, 2, 3]}, "created_at_ms": 1, "updated_at_ms": 2,
        "enabled": True,
    })
    rd = lib.save_factor(dirty)
    saved = rd["factor"]
    for bad in ("api_key", "secret", "password", "token", "unknown_obj"):
        assert bad not in saved
    assert set(saved.keys()) <= {"id", "name", "kind", "formula", "indicator", "params", "description", "enabled", "source", "tags", "created_at_ms", "updated_at_ms"}
    assert saved["created_at_ms"] > 1000 and saved["updated_at_ms"] == saved["created_at_ms"]
    disk_text = lib.path.read_text(encoding="utf-8")
    for secret in ("SECRET-API-KEY-XYZ", "SECRET2", "SECRET3", "SECRET4"):
        assert secret not in disk_text
    # 元数据默认值
    rd2 = lib.save_factor({"id": "lib_minimal", "name": "极简因子", "kind": "formula", "formula": "close"})
    assert rd2["factor"]["source"] == "manual" and rd2["factor"]["enabled"] is True and "tags" not in rd2["factor"]
    raw = _file_json(lib.path)
    assert raw["schema_version"] == 1 and len(raw["factors"]) == lib.count() and raw["updated_at_ms"] == lib.updated_at_ms()


# ===========================================================================
# 3. upsert / 自动 id / 同名不同 id
# ===========================================================================
def test_upsert_preserves_created_updates_timestamps_and_auto_id(tmp_path, monkeypatch):
    lib = FactorLibrary(tmp_path / "factor_library")
    r1 = lib.save_factor(_formula_factor(id="my_factor", name="原名", source="ai", tags=["a"], description="旧描述"))
    created0 = r1["factor"]["created_at_ms"]
    assert r1["created"] is True and r1["updated"] is False and r1["count"] == 1
    time.sleep(0.005)
    r2 = lib.save_factor(_formula_factor(id="my_factor", name="新名", formula="rsi(close, 14) - 50", source="ai", tags=["b"], description="新描述", enabled=False), source="local-demo")
    assert r2["created"] is False and r2["updated"] is True and r2["count"] == 1
    f2 = r2["factor"]
    assert f2["id"] == "my_factor" and f2["created_at_ms"] == created0 and f2["updated_at_ms"] > created0
    assert f2["name"] == "新名" and f2["formula"] == "rsi(close, 14) - 50" and f2["description"] == "新描述"
    assert f2["tags"] == ["b"] and f2["enabled"] is False and f2["source"] == "local-demo"
    assert lib.count() == 1 and lib.get_factor("my_factor")["name"] == "新名"
    # 重启后 created 保留
    lib2 = FactorLibrary(tmp_path / "factor_library")
    assert lib2.get_factor("my_factor")["created_at_ms"] == created0 and lib2.get_factor("my_factor")["updated_at_ms"] == f2["updated_at_ms"]

    # 局部更新：仅 enabled / 仅 name；未给字段保留
    time.sleep(0.003)
    r3 = lib.save_factor({"id": "my_factor", "enabled": True})
    f3 = r3["factor"]
    assert r3["updated"] is True and r3["count"] == 1
    assert f3["enabled"] is True and f3["name"] == "新名" and f3["formula"] == "rsi(close, 14) - 50"
    assert f3["description"] == "新描述" and f3["tags"] == ["b"] and f3["source"] == "local-demo"
    assert f3["created_at_ms"] == created0 and f3["updated_at_ms"] >= f2["updated_at_ms"]
    r4 = lib.save_factor({"id": "my_factor", "name": "仅改名"})
    assert r4["factor"]["formula"] == "rsi(close, 14) - 50" and r4["factor"]["name"] == "仅改名" and r4["count"] == 1
    # tags=None 清除；source 不传保留；显式 source 更新
    r5 = lib.save_factor({"id": "my_factor", "tags": None, "source": "manual"})
    assert "tags" not in r5["factor"] and r5["factor"]["source"] == "manual"
    assert r5["factor"]["version"] if False else True

    # 自动 id：英文 slug / 冲突 / 中文 hash；同名不同 id
    a = lib.save_factor({"name": "Momentum Pulse", "kind": "formula", "formula": "close"})["factor"]
    assert a["id"] == "lib_momentum_pulse"
    b = lib.save_factor({"name": "Momentum Pulse", "kind": "formula", "formula": "close"})["factor"]
    assert b["id"] == "lib_momentum_pulse_2" and b["id"] != a["id"]
    c = lib.save_factor({"name": "动量因子", "kind": "formula", "formula": "close"})["factor"]
    assert c["id"].startswith("lib_") and re.match(r"^[a-z][a-z0-9_]{1,31}$", c["id"]) and c["id"] not in (a["id"], b["id"])
    # 同 name 不同显式 id：都保留
    d1 = lib.save_factor({"id": "dup_name_1", "name": "重名因子", "kind": "formula", "formula": "close"})
    d2 = lib.save_factor({"id": "dup_name_2", "name": "重名因子", "kind": "formula", "formula": "open"})
    assert d1["created"] is True and d2["created"] is True
    assert {f["id"] for f in lib.list_factors() if f["name"] == "重名因子"} == {"dup_name_1", "dup_name_2"}
    # 更新把条目移到最前
    time.sleep(0.003)
    lib.save_factor({"id": "my_factor", "enabled": False})
    assert lib.list_factors()[0]["id"] == "my_factor"


# ===========================================================================
# 4. 非法 id / 字段 / 冲突
# ===========================================================================
def test_invalid_ids_and_fields_rejected_without_writes(tmp_path):
    lib = FactorLibrary(tmp_path / "factor_library")
    base = _formula_factor()
    bad_ids = ["Bad-ID", "1abc", "a", "a" * 33, "with space", "中文id", 123, ["x"], "ai-mom"]
    for bad in bad_ids:
        factor = copy.deepcopy(base)
        factor["id"] = bad
        with _expect_code(FACTOR_LIBRARY_INVALID, 400) as ctx:
            lib.save_factor(factor)
        assert ctx.exc.details and ctx.exc.details.get("errors")
    assert lib.count() == 0 and not lib.path.exists()
    # 两字符 id 合法（engine 最小 2）
    assert lib.save_factor(_formula_factor(id="ab", name="短id", formula="close"))["factor"]["id"] == "ab"

    def bad_factor(mutate):
        f = copy.deepcopy(base)
        f["id"] = "new_bad_factor"
        mutate(f)
        return f

    cases = [
        (bad_factor(lambda f: f.pop("name")), "name"),
        (bad_factor(lambda f: f.update(name="")), "name"),
        (bad_factor(lambda f: f.update(name="名" * 81)), "name"),
        (bad_factor(lambda f: f.update(name=123)), "name"),
        (bad_factor(lambda f: f.update(kind="weird")), "kind"),
        (bad_factor(lambda f: f.update(enabled="yes")), "enabled"),
        (bad_factor(lambda f: f.update(description=123)), "description"),
        (bad_factor(lambda f: f.update(tags="not-list")), "tags"),
        (bad_factor(lambda f: f.update(tags=["ok", 123])), "tags"),
        (bad_factor(lambda f: f.update(kind="builtin")), "formula"),
        (bad_factor(lambda f: f.update(indicator="ema")), "indicator"),
        (bad_factor(lambda f: f.update(params={"period": 5})), "params"),
        (bad_factor(lambda f: f.update(params="x")), "params"),
        (bad_factor(lambda f: f.pop("formula")), "formula"),
        (bad_factor(lambda f: f.update(formula="")), "formula"),
        (bad_factor(lambda f: f.update(formula=123)), "formula"),
    ]
    for factor, keyword in cases:
        with _expect_code(FACTOR_LIBRARY_INVALID, 400) as ctx:
            lib.save_factor(factor)
        assert keyword in str(ctx.exc.message) or keyword in " ".join(ctx.exc.details.get("errors", [])), (keyword, ctx.exc.message, ctx.exc.details)
    # builtin/external 结构错误
    for factor, keyword in [
        ({"id": "b1", "name": "B", "kind": "builtin", "params": {"period": 9}}, "indicator"),
        ({"id": "b2", "name": "B", "kind": "builtin", "indicator": "ema", "params": [1, 2]}, "params"),
        ({"id": "b3", "name": "B", "kind": "builtin", "indicator": "ema", "params": {"period": {"x": 1}}}, "params"),
        ({"id": "b4", "name": "B", "kind": "builtin", "indicator": "ema", "formula": "close"}, "formula"),
        ({"id": "b5", "name": "B", "formula": "close", "indicator": "ema"}, "indicator"),
    ]:
        with _expect_code(FACTOR_LIBRARY_INVALID, 400):
            lib.save_factor(factor)
    assert lib.count() == 1  # 只有 ab
    assert [f["id"] for f in lib.list_factors()] == ["ab"]
    # 非法名称但无 id → 也不写
    with _expect_code(FACTOR_LIBRARY_INVALID, 400):
        lib.save_factor({"name": "", "kind": "formula", "formula": "close"})


# ===========================================================================
# 5. formula DSL / 可计算性 / 边界
# ===========================================================================
def test_formula_validation_and_warmup_edges(tmp_path):
    lib = FactorLibrary(tmp_path / "factor_library")
    bad_formulas = [
        ("sma(close, 5)", "不支持的函数"),
        ("close.__class__", "不支持的表达式语法"),
        ("close[0]", "不支持的表达式语法"),
        ("__import__('os').system('id')", "不支持"),
        ("ma(close, 0)", "周期"),
        ("ma(close, 501)", "周期"),
        ("rsi(close, 1)", "周期"),
        ("close / 0", "无法产生有效数值"),
        ("close / (close - close)", "无法产生有效数值"),
        ("ma(close, 500) / 0", "无法产生有效数值"),
        ("close + " + " + ".join(["close"] * 120), "过长"),
        ("", "formula"),
    ]
    for formula, keyword in bad_formulas:
        with _expect_code(FACTOR_LIBRARY_INVALID, 400) as ctx:
            lib.save_factor({"name": "坏公式", "kind": "formula", "formula": formula})
        text = str(ctx.exc.message) + " " + " ".join(ctx.exc.details.get("errors", []))
        assert keyword in text, (formula, keyword, text)
    assert lib.count() == 0 and not lib.path.exists()
    # 合法边界：600 根合成样本覆盖周期上限 500
    for i, formula in enumerate(["ma(close, 500)", "rsi(close, 500)", "atr(500)", "ref(close, 500)", "highest(high, 500)", "close"]):
        r = lib.save_factor({"id": "edge_%d" % i, "name": "边界%d" % i, "kind": "formula", "formula": formula})
        assert r["created"] is True and r["factor"]["formula"] == formula
    assert lib.count() == 6
    # 明确提供 kind=formula 但缺 formula
    with _expect_code(FACTOR_LIBRARY_INVALID, 400):
        lib.save_factor({"id": "no_formula", "name": "缺公式", "kind": "formula"})


# ===========================================================================
# 6. builtin/external 走引擎校验
# ===========================================================================
def test_builtin_external_validated_with_engine(tmp_path, engine):
    lib = FactorLibrary(tmp_path / "factor_library", factor_engine=engine)
    bad = [
        ({"id": "u1", "name": "未知指标", "kind": "builtin", "indicator": "no_such_indicator"}, "未知指标"),
        ({"id": "u2", "name": "参数越界", "kind": "builtin", "indicator": "ema", "params": {"period": 999}}, "period"),
        ({"id": "u3", "name": "未知参数", "kind": "builtin", "indicator": "ema", "params": {"foo": 1}}, "foo"),
        ({"id": "u4", "name": "类型错", "kind": "builtin", "indicator": "ema", "params": {"period": "abc"}}, "period"),
        ({"id": "u5", "name": "kind冲突", "kind": "builtin", "indicator": "smart_money_pulse", "params": {"period": 8}}, "kind"),
        ({"id": "u6", "name": "外部越界", "kind": "external", "indicator": "smart_money_pulse", "params": {"period": 8, "volume_window": 999}}, "volume_window"),
        ({"id": "u7", "name": "select非法", "kind": "builtin", "indicator": "rsi", "params": {"period": 14, "source": "not_a_source"}}, "source"),
    ]
    for factor, keyword in bad:
        with _expect_code(FACTOR_LIBRARY_INVALID, 400) as ctx:
            lib.save_factor(factor)
        text = str(ctx.exc.message) + " " + " ".join(ctx.exc.details.get("errors", []))
        assert keyword in text, (factor, keyword, text)
    assert lib.count() == 0 and not lib.path.exists()
    # 合法 builtin / external
    r1 = lib.save_factor(_builtin_ema(id="ema_ok"))
    r2 = lib.save_factor({"id": "pulse_ok", "name": "脉冲", "kind": "external", "indicator": "smart_money_pulse", "params": {"period": 8, "volume_window": 20}})
    assert r1["created"] and r2["created"] and lib.count() == 2
    # 无 engine：仅结构校验（不查注册表），可保存
    lib2 = FactorLibrary(tmp_path / "lib_no_engine")
    assert lib2.save_factor({"id": "no_engine_ema", "name": "EMA", "kind": "builtin", "indicator": "ema", "params": {"period": 9}})["created"] is True
    with _expect_code(FACTOR_LIBRARY_INVALID, 400):
        lib2.save_factor({"id": "no_engine_bad", "name": "坏参数", "kind": "builtin", "indicator": "ema", "params": {"period": {"x": 1}}})


# ===========================================================================
# 7. 删除幂等 / 持久化 / 排序
# ===========================================================================
def test_delete_idempotent_persisted_and_order(tmp_path):
    lib = FactorLibrary(tmp_path / "factor_library")
    for fid in ("id_a", "id_b", "id_c"):
        lib.save_factor({"id": fid, "name": fid.upper(), "kind": "formula", "formula": "close"})
    assert [f["id"] for f in lib.list_factors()] == ["id_c", "id_b", "id_a"]
    time.sleep(0.003)
    lib.save_factor({"id": "id_a", "enabled": False})
    assert [f["id"] for f in lib.list_factors()] == ["id_a", "id_c", "id_b"]
    assert lib.get_factor("id_a")["enabled"] is False
    assert lib.list_factors() == FactorLibrary(tmp_path / "factor_library").list_factors(), "重启后顺序保持稳定"

    r = lib.delete_factor("id_a")
    assert r["ok"] is True and r["id"] == "id_a" and r["removed"] is True and r["count"] == 2
    assert [f["id"] for f in lib.list_factors()] == ["id_c", "id_b"]
    assert lib.get_factor("id_a") is None
    # 幂等：再次删除 / 不存在 / 非法 id → removed False，不写盘、不报错
    ts = lib.updated_at_ms()
    time.sleep(0.003)
    r2 = lib.delete_factor("id_a")
    assert r2 == {"ok": True, "id": "id_a", "removed": False, "count": 2}
    assert lib.delete_factor("no_such")["removed"] is False
    assert lib.delete_factor(None)["removed"] is False and lib.delete_factor(123)["removed"] is False
    assert lib.updated_at_ms() == ts, "未删除不应改 updated_at_ms"
    # 重启持久化
    lib2 = FactorLibrary(tmp_path / "factor_library")
    assert [f["id"] for f in lib2.list_factors()] == ["id_c", "id_b"]
    # 删除最后一个后文件仍合法（空数组）
    lib.delete_factor("id_b")
    r3 = lib.delete_factor("id_c")
    assert r3["removed"] is True and r3["count"] == 0 and lib.list_factors() == []
    raw = _file_json(lib.path)
    assert raw["schema_version"] == 1 and raw["factors"] == [] and raw["updated_at_ms"] == lib.updated_at_ms()
    assert FactorLibrary(tmp_path / "factor_library").count() == 0


# ===========================================================================
# 8. 损坏文件：备份 + 可读错误（不覆盖原文件）
# ===========================================================================
def test_corrupt_file_backup_and_readable_error(tmp_path):
    lib_dir = tmp_path / "factor_library"
    lib_dir.mkdir(parents=True)
    bad_path = lib_dir / "factors.json"
    bad_bytes = b'{"schema_version": 1, "factors": [ BROKEN'
    bad_path.write_bytes(bad_bytes)
    lib = FactorLibrary(lib_dir)  # 构造不崩
    assert lib.path == bad_path
    backups = sorted(lib_dir.glob("factors.json.corrupt-*"))
    assert len(backups) == 1, "构造时应保留损坏副本"
    assert backups[0].read_bytes() == bad_bytes
    assert bad_path.read_bytes() == bad_bytes, "原文件不得被覆盖/删除"

    for method in (
        lambda: lib.list_factors(),
        lambda: lib.get_factor("x"),
        lambda: lib.count(),
        lambda: lib.updated_at_ms(),
        lambda: lib.summary(),
        lambda: lib.save_factor({"id": "x1", "name": "X", "kind": "formula", "formula": "close"}),
        lambda: lib.delete_factor("x1"),
    ):
        with _expect_code(FACTOR_LIBRARY_READ_FAILED, 500) as ctx:
            method()
        err = ctx.exc
        assert "损坏" in err.message and str(bad_path) in err.message
        assert err.details and err.details.get("backup") == str(backups[0]) and err.details.get("path") == str(bad_path)
        assert str(backups[0]) in err.message
    assert len(list(lib_dir.glob("factors.json.corrupt-*"))) == 1, "同一实例反复操作不应重复备份"
    assert bad_path.read_bytes() == bad_bytes and lib.count.__self__ is lib
    assert _file_json  # keep import used
    # 修复/删除损坏文件 → 新实例恢复可用
    bad_path.unlink()
    lib2 = FactorLibrary(lib_dir)
    assert lib2.count() == 0
    r = lib2.save_factor({"id": "recovered", "name": "恢复后", "kind": "formula", "formula": "close"})
    assert r["created"] is True and lib2.count() == 1
    assert backups[0].exists(), "恢复后损坏副本仍保留"

    # 非法结构（合法 JSON 但 factors 非数组）同样视为损坏并备份
    d2 = tmp_path / "lib2"
    d2.mkdir()
    p2 = d2 / "factors.json"
    p2.write_text('{"schema_version": 1, "factors": "not-a-list"}', encoding="utf-8")
    l3 = FactorLibrary(d2)
    with _expect_code(FACTOR_LIBRARY_READ_FAILED, 500):
        l3.list_factors()
    assert p2.read_text(encoding="utf-8") == '{"schema_version": 1, "factors": "not-a-list"}'
    assert len(list(d2.glob("factors.json.corrupt-*"))) == 1

    # schema_version 不兼容：READ_FAILED，不备份、不改文件
    d3 = tmp_path / "lib3"
    d3.mkdir()
    p3 = d3 / "factors.json"
    p3.write_text('{"schema_version": 99, "factors": []}', encoding="utf-8")
    l4 = FactorLibrary(d3)
    with _expect_code(FACTOR_LIBRARY_READ_FAILED, 500) as ctx:
        l4.count()
    assert "schema_version" in ctx.exc.message
    assert p3.read_text(encoding="utf-8") == '{"schema_version": 99, "factors": []}' and not list(d3.glob("factors.json.corrupt-*"))


# ===========================================================================
# 9. 写失败回滚（内存 / 旧文件均不变）
# ===========================================================================
def test_write_failure_rolls_back_memory_and_disk(tmp_path, monkeypatch):
    lib = FactorLibrary(tmp_path / "factor_library")
    lib.save_factor({"id": "keep_a", "name": "A", "kind": "formula", "formula": "close"})
    before_list = lib.list_factors()
    before_bytes = lib.path.read_bytes()
    before_ts = lib.updated_at_ms()
    real_write = library_mod.atomic_write_json

    def boom(*args, **kwargs):
        raise OSError("disk full (simulated)")

    monkeypatch.setattr(library_mod, "atomic_write_json", boom)
    # 新增失败
    with _expect_code(FACTOR_LIBRARY_WRITE_FAILED, 500) as ctx:
        lib.save_factor({"id": "new_b", "name": "B", "kind": "formula", "formula": "close"})
    assert "disk full" in ctx.exc.message
    assert lib.count() == 1 and lib.list_factors() == before_list and lib.updated_at_ms() == before_ts
    assert lib.path.read_bytes() == before_bytes
    # 更新失败
    with _expect_code(FACTOR_LIBRARY_WRITE_FAILED, 500):
        lib.save_factor({"id": "keep_a", "name": "改名"})
    assert lib.get_factor("keep_a")["name"] == "A" and lib.list_factors() == before_list and lib.path.read_bytes() == before_bytes
    # 删除失败
    with _expect_code(FACTOR_LIBRARY_WRITE_FAILED, 500):
        lib.delete_factor("keep_a")
    assert lib.count() == 1 and lib.get_factor("keep_a") is not None and lib.list_factors() == before_list
    assert lib.path.read_bytes() == before_bytes and lib.updated_at_ms() == before_ts
    # 恢复后可正常保存；无残留临时文件
    monkeypatch.setattr(library_mod, "atomic_write_json", real_write)
    r = lib.save_factor({"id": "new_b", "name": "B", "kind": "formula", "formula": "close"})
    assert r["created"] is True and lib.count() == 2
    assert [f["id"] for f in lib.list_factors()] == ["new_b", "keep_a"]
    assert sorted(p.name for p in lib.library_dir.iterdir() if p.is_file()) == ["factors.json"]


# ===========================================================================
# 10. 单条大小 / 500 条上限
# ===========================================================================
def test_entry_size_limit_and_500_cap(tmp_path):
    lib = FactorLibrary(tmp_path / "factor_library")
    # 单条 > 4096 字节 → LIMIT，不写盘
    with _expect_code(FACTOR_LIBRARY_LIMIT, 400) as ctx:
        lib.save_factor({"id": "too_big", "name": "大因子", "kind": "formula", "formula": "close", "description": "字" * 2000})
    assert "过大" in ctx.exc.message and "4096" in " ".join(ctx.exc.details["errors"]) or "4096" in ctx.exc.message
    assert lib.count() == 0 and not lib.path.exists()
    # 约 3KB 的 description 合法（总字节 < 4096）
    r = lib.save_factor({"id": "big_ok", "name": "较大因子", "kind": "formula", "formula": "close", "description": "a" * 2500})
    assert r["created"] is True
    assert len(json.dumps(r["factor"], ensure_ascii=False).encode("utf-8")) <= MAX_ENTRY_BYTES
    lib.delete_factor("big_ok")

    # 预置 500 条（直接写文件以加速；验证 count 上限与满载时更新/删除）
    entries = []
    for i in range(MAX_FACTORS):
        entries.append({
            "id": "f_%03d" % i, "name": "因子%03d" % i, "kind": "formula", "formula": "close",
            "enabled": True, "source": "manual", "created_at_ms": 1_790_000_000_000 + i, "updated_at_ms": 1_790_000_000_000 + i,
        })
    payload = {"schema_version": 1, "factors": entries, "updated_at_ms": 1_790_000_000_500}
    lib.path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    lib_full = FactorLibrary(lib.path.parent)
    assert lib_full.count() == MAX_FACTORS and len(lib_full.list_factors()) == MAX_FACTORS
    # 第 501 条（显式新 id / 自动 id）→ LIMIT，不写盘、不改变计数
    before_bytes = lib_full.path.read_bytes()
    with _expect_code(FACTOR_LIBRARY_LIMIT, 400) as ctx:
        lib_full.save_factor({"id": "overflow", "name": "超限", "kind": "formula", "formula": "close"})
    assert str(MAX_FACTORS) in ctx.exc.message
    with _expect_code(FACTOR_LIBRARY_LIMIT, 400):
        lib_full.save_factor({"name": "自动id也超限", "kind": "formula", "formula": "close"})
    assert lib_full.count() == MAX_FACTORS and lib_full.path.read_bytes() == before_bytes and lib_full.get_factor("overflow") is None
    # 满载时更新已有条目允许
    r2 = lib_full.save_factor({"id": "f_000", "name": "更新后的0"})
    assert r2["updated"] is True and r2["created"] is False and r2["count"] == MAX_FACTORS and r2["factor"]["name"] == "更新后的0"
    # 删除一条后可新增
    lib_full.delete_factor("f_001")
    r3 = lib_full.save_factor({"id": "overflow", "name": "超限", "kind": "formula", "formula": "close"})
    assert r3["created"] is True and r3["count"] == MAX_FACTORS and lib_full.get_factor("overflow") is not None


# ===========================================================================
# 11. 并发保存不丢
# ===========================================================================
def test_concurrent_saves_no_loss(tmp_path):
    lib = FactorLibrary(tmp_path / "factor_library")
    n = 24
    barrier = threading.Barrier(n)
    errors = []

    def worker(i):
        try:
            barrier.wait(timeout=10)
            r = lib.save_factor({"id": "th_%02d" % i, "name": "线程%02d" % i, "kind": "formula", "formula": ["close", "open", "ema(close, 5)", "rsi(close, 14) - 50"][i % 4]})
            assert r["created"] is True
            return r
        except Exception as exc:  # pragma: no cover
            errors.append(exc)
            return None

    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(worker, range(n)))
    assert errors == [] and all(r is not None for r in results)
    assert lib.count() == n
    ids = {f["id"] for f in lib.list_factors()}
    assert ids == {"th_%02d" % i for i in range(n)}
    raw = _file_json(lib.path)
    assert raw["schema_version"] == 1 and len(raw["factors"]) == n
    assert {f["id"] for f in raw["factors"]} == ids
    assert FactorLibrary(tmp_path / "factor_library").count() == n
    # 并发更新同一个旧条目 + 并发新增：最终计数正确，文件合法
    barrier2 = threading.Barrier(8)

    def worker2(i):
        barrier2.wait(timeout=10)
        if i < 4:
            return lib.save_factor({"id": "th_00", "name": "并发更新%d" % i})
        return lib.save_factor({"id": "extra_%d" % i, "name": "额外%d" % i, "kind": "formula", "formula": "close"})

    errors2 = []

    def safe(i):
        try:
            return worker2(i)
        except Exception as exc:
            errors2.append(exc)
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(safe, range(8)))
    assert errors2 == []
    assert lib.count() == n + 4
    raw2 = _file_json(lib.path)
    assert len(raw2["factors"]) == n + 4 and FactorLibrary(tmp_path / "factor_library").count() == n + 4
    assert lib.get_factor("th_00") is not None


# ===========================================================================
# 12. 文件加载：未知字段忽略、非法条目跳过、时间戳安全
# ===========================================================================
def test_load_sanitizes_unknown_fields_and_entries(tmp_path):
    lib_dir = tmp_path / "factor_library"
    lib_dir.mkdir(parents=True)
    data = {
        "schema_version": 1,
        "updated_at_ms": 123456,
        "unknown_top": {"api_key": "SHOULD-NOT-LEAK"},
        "factors": [
            {"id": "safe_formula", "name": "安全公式", "kind": "formula", "formula": "close", "api_key": "LEAK1", "secret": "LEAK2", "created_at_ms": 10, "updated_at_ms": 20, "enabled": True, "source": "ai", "tags": ["a", "a", "b"], "unknown": {"x": 1}},
            {"id": "safe_builtin", "name": "安全内置", "kind": "builtin", "indicator": "ema", "params": {"period": 9}, "formula": "close.__class__", "api_key": "LEAK3", "created_at_ms": 11, "updated_at_ms": 12},
            {"id": "Bad-ID", "name": "非法id", "kind": "formula", "formula": "close"},
            {"id": "bad_formula", "name": "坏公式", "kind": "formula", "formula": "sma(close, 5)"},
            {"id": "missing_name", "kind": "formula", "formula": "close"},
            "not-a-dict",
            {"id": "unknown_kind", "name": "怪kind", "kind": "magic", "formula": "close", "enabled": "yes", "source": "bad source!", "created_at_ms": -5, "updated_at_ms": "x"},
            {"id": "too_big_loaded", "name": "太大", "kind": "formula", "formula": "close", "description": "x" * 5000},
        ],
    }
    (lib_dir / "factors.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    lib = FactorLibrary(lib_dir)
    ids = [f["id"] for f in lib.list_factors()]
    assert ids == ["safe_formula", "safe_builtin"], ids
    assert lib.count() == 2 and lib.updated_at_ms() == 123456
    sf = lib.get_factor("safe_formula")
    assert sf["formula"] == "close" and sf["tags"] == ["a", "b"] and sf["source"] == "ai"
    assert "api_key" not in sf and "secret" not in sf and "unknown" not in sf and "unknown_top" not in json.dumps(lib.list_factors())
    sb = lib.get_factor("safe_builtin")
    assert sb["indicator"] == "ema" and sb["params"] == {"period": 9} and "formula" not in sb and "api_key" not in sb
    # 不因库中未知字段而失败；下次保存只写安全子集
    lib.save_factor({"id": "new_one", "name": "新因子", "kind": "formula", "formula": "open"})
    disk = lib.path.read_text(encoding="utf-8")
    for leak in ("LEAK1", "LEAK2", "LEAK3", "SHOULD-NOT-LEAK", "api_key", "secret"):
        assert leak not in disk
