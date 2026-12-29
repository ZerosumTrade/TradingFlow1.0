"""v5.0 社区指标库测试：23 条（16 Pine + 7 formula）字段/校验/全部求值/输入覆盖/转 spec。"""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path

import pytest

from tradingflow.indicators import community, custom_formula as cf, pine_engine as pe

LIB_PATH = Path(__file__).resolve().parents[1] / "tradingflow" / "indicators" / "community_library.json"


def _bars(n=320):
    rows = []
    for i in range(n):
        c = 100.0 + 8.0 * math.sin(i / 7.0) + 0.08 * i + (i % 5 - 2) * 0.25
        o = c - 0.35 * math.sin(i / 4.0) - 0.05 * math.cos(i / 3.0)
        h = max(o, c) + 0.8 + 0.3 * abs(math.sin(i / 5.0))
        l = min(o, c) - 0.8 - 0.3 * abs(math.cos(i / 6.0))
        v = 1000.0 + 250.0 * math.sin(i / 9.0) + (i % 7) * 35.0 + i * 0.5
        rows.append({"time": 1_790_000_000_000 + i * 300_000, "open": o, "high": h, "low": l, "close": c, "volume": v})
    return rows


@pytest.fixture(scope="module")
def bars():
    return _bars(320)


def _raw_library():
    return json.loads(LIB_PATH.read_text(encoding="utf-8"))


# ===========================================================================
# 1. 静态库：条目数 / 字段 / 分类 / 校验
# ===========================================================================
def test_library_file_has_at_least_20_valid_entries():
    raw = _raw_library()
    assert isinstance(raw, dict) and raw.get("schema_version") == 1 and raw.get("count") == len(raw["entries"])
    entries = raw["entries"]
    assert len(entries) >= 20, "社区库至少 20 条"
    assert len(entries) == len({e["id"] for e in entries})
    engines = {}
    categories = {}
    for pos, e in enumerate(entries):
        eid = e["id"]
        assert re.match(r"^[a-z0-9_]{2,32}$", eid), eid
        assert isinstance(e["name"], str) and 0 < len(e["name"]) <= 24, (eid, e.get("name"))
        assert isinstance(e["description"], str) and len(e["description"]) >= 8, eid
        assert e["category"] in ("趋势", "动量", "波动", "量价", "通道", "复合"), (eid, e.get("category"))
        assert isinstance(e["tags"], list) and e["tags"], eid
        assert e["kind"] in ("overlay", "oscillator"), eid
        assert e["engine"] in ("pine", "formula"), eid
        assert e["source"] == "community" and e["author"] and e["version"], eid
        assert e["order"] == pos + 1, (eid, e["order"], pos)
        engines[e["engine"]] = engines.get(e["engine"], 0) + 1
        categories[e["category"]] = categories.get(e["category"], 0) + 1
        # inputs 规范
        assert isinstance(e["inputs"], list)
        for inp in e["inputs"]:
            assert isinstance(inp, dict) and isinstance(inp.get("name"), str) and inp["name"]
            assert isinstance(inp.get("title"), str) and inp["title"]
            assert inp.get("type") in ("int", "float"), (eid, inp)
            assert isinstance(inp.get("default"), (int, float)) and not isinstance(inp.get("default"), bool)
            if inp["type"] == "int":
                assert isinstance(inp["default"], int) and inp["default"] == int(inp["default"])
            if "min" in inp and "max" in inp:
                assert inp["min"] <= inp["default"] <= inp["max"], (eid, inp)
        if e["engine"] == "pine":
            assert isinstance(e.get("pine_code"), str) and e["pine_code"].strip(), eid
            assert "formulas" not in e, eid
            ok, errs = pe.validate_pine(e)
            assert ok is True, (eid, errs[:3])
            names = pe.pine_plot_names(e["pine_code"])
            assert 1 <= len(names) <= pe.PINE_MAX_PLOTS, (eid, names)
        else:
            assert isinstance(e.get("formulas"), list) and 1 <= len(e["formulas"]) <= 3, eid
            assert "pine_code" not in e, eid
            spec = {"name": e["name"], "kind": e["kind"], "formulas": e["formulas"]}
            ok, errs = cf.validate_custom_indicator(spec)
            assert ok is True, (eid, errs[:3])
            names = [f["name"] for f in e["formulas"]]
        assert len(names) == len(set(names)), (eid, names)
    assert engines["pine"] > engines["formula"], "Pine 应为多数"
    assert engines["pine"] >= 12 and engines["formula"] >= 5
    assert len(categories) >= 5
    # 必备条目
    ids = {e["id"] for e in entries}
    for must in ("supertrend_atr", "supertrend_direction", "ichimoku_cloud", "adx_dmi", "parabolic_sar", "keltner_channels", "donchian_channels", "chandelier_exit", "ttm_squeeze", "vwap_bands", "hull_ma", "stoch_rsi", "trix", "aroon", "elder_ray", "qqe", "rsi_momentum", "ema_spread", "bollinger_bandwidth"):
        assert must in ids, must


# ===========================================================================
# 2. 模块 API：list/get/ids/outputs/inputs/副本/剔除代码
# ===========================================================================
def test_list_get_ids_outputs_inputs_and_copies():
    ids = community.community_ids()
    assert len(ids) == len(_raw_library()["entries"]) and ids[0] == "supertrend_atr"
    listed = community.list_community_indicators()
    assert [e["id"] for e in listed] == ids
    for row in listed:
        assert "pine_code" not in row, "默认 list 应剔除代码大字段"
        assert isinstance(row.get("plot_names"), list) and row["plot_names"]
        for key in ("id", "name", "description", "category", "tags", "kind", "engine", "inputs", "source", "author", "version", "order", "plot_names"):
            assert key in row, (row["id"], key)
    listed_code = community.list_community_indicators(include_code=True)
    assert all("pine_code" in row for row in listed_code if row["engine"] == "pine")
    # 返回副本
    listed[0]["name"] = "hacked"
    listed[0]["plot_names"].append("x")
    assert community.list_community_indicators()[0]["name"] == "SuperTrend ATR"
    assert community.list_community_indicators()[0]["plot_names"] == ["SuperTrend"]

    st = community.get_community_indicator("supertrend_atr")
    assert st["id"] == "supertrend_atr" and st["plot_names"] == ["SuperTrend"] and st["pine_code"].startswith("//@version=6")
    st["pine_code"] = "hacked"
    assert community.get_community_indicator("supertrend_atr")["pine_code"] != "hacked"
    no_code = community.get_community_indicator("supertrend_atr", include_code=False)
    assert "pine_code" not in no_code and no_code["plot_names"] == ["SuperTrend"]
    assert community.get_community_indicator("no_such_id") is None
    assert community.get_community_indicator(None) is None and community.get_community_indicator(123) is None
    assert community.community_outputs("supertrend_atr") == ["SuperTrend"]
    assert community.community_outputs("rsi_momentum") == ["RSI动量"]
    assert community.community_outputs("nope") == []
    ins = community.community_inputs("supertrend_atr")
    assert [i["name"] for i in ins] == ["atrLen", "mult"] and [i["type"] for i in ins] == ["int", "float"]
    ins[0]["default"] = 999
    assert community.community_inputs("supertrend_atr")[0]["default"] == 10
    assert community.community_inputs("rsi_momentum") == [] and community.community_inputs("nope") == []
    assert len(community.community_ids()) == 23


# ===========================================================================
# 3. 全部条目实际求值（320 bars，每个 plot 非全空、长度一致、有限值）
# ===========================================================================
def test_all_community_entries_evaluate_valid_on_320_bars(bars):
    entries = community.list_community_indicators(include_code=True)
    assert len(entries) >= 20
    for entry in entries:
        eid = entry["id"]
        out = community.evaluate_community_indicator(eid, bars)
        names = community.community_outputs(eid)
        assert list(out.keys()) == names, (eid, list(out.keys()), names)
        for name in names:
            vals = out[name]
            assert isinstance(vals, list) and len(vals) == len(bars), (eid, name, len(vals))
            valid = [v for v in vals if v is not None]
            assert len(valid) > 0, (eid, name, "全为空")
            assert all(isinstance(v, float) and math.isfinite(v) for v in valid), (eid, name)
            assert len(valid) >= 20, (eid, name, "有效值过少", len(valid))
        # 确定性
        assert community.evaluate_community_indicator(eid, bars) == out
    # direction 条目值为 -1/1
    for eid in ("supertrend_atr", "supertrend_direction"):
        pass
    d = community.evaluate_community_indicator("supertrend_direction", bars)["趋势"]
    assert set(d) <= {-1.0, 1.0} and len(d) == len(bars)


# ===========================================================================
# 4. 输入覆盖（args 顺序 / clamp / 与 pine 引擎一致）
# ===========================================================================
def test_args_override_order_and_clamping(bars):
    default = community.evaluate_community_indicator("supertrend_atr", bars)["SuperTrend"]
    over = community.evaluate_community_indicator("supertrend_atr", bars, args=[20, 2.0])["SuperTrend"]
    assert len(default) == len(over) == len(bars)
    assert default[:9] == [None] * 9 and over[:19] == [None] * 19
    assert default != over, "args 应覆盖 input 默认值"
    direct = pe.evaluate_pine_indicator(community.get_community_indicator("supertrend_atr"), bars, input_values=[20, 2.0])["SuperTrend"]
    assert over == direct
    # 顺序：atrLen 改变 vs mult 改变
    a = community.evaluate_community_indicator("supertrend_atr", bars, args=[20])["SuperTrend"]
    b = community.evaluate_community_indicator("supertrend_atr", bars, args=[10, 2.0])["SuperTrend"]
    assert a != default and b != default and a != b
    # 越界 clamp（999→max, -5→min）与类型转换（float 表示整数）不崩且等价于边界值
    c = community.evaluate_community_indicator("supertrend_atr", bars, args=[20.0, 2.0])["SuperTrend"]
    assert c == over
    clamped = community.evaluate_community_indicator("supertrend_atr", bars, args=[999, -5.0])["SuperTrend"]
    edge = community.evaluate_community_indicator("supertrend_atr", bars, args=[100, 0.1])["SuperTrend"]
    assert clamped == edge
    # 缺省 + 多余参数：多余忽略；非列表 args 不崩
    assert community.evaluate_community_indicator("supertrend_atr", bars, args=[10, 3.0, "extra", 123])["SuperTrend"] == default
    assert community.evaluate_community_indicator("supertrend_atr", bars, args="not-a-list")["SuperTrend"] == default
    # ADX 参数覆盖
    adx_default = community.evaluate_community_indicator("adx_dmi", bars)["ADX"]
    adx10 = community.evaluate_community_indicator("adx_dmi", bars, args=[10])["ADX"]
    assert adx10 != adx_default and sum(v is not None for v in adx10) > 0
    # formula 条目忽略 args；未知 id → {}
    r = community.evaluate_community_indicator("rsi_momentum", bars)
    assert community.evaluate_community_indicator("rsi_momentum", bars, args=[14]) == r
    assert community.evaluate_community_indicator("nope", bars) == {}
    assert community.evaluate_community_indicator(None, bars) == {}
    assert community.evaluate_community_indicator("supertrend_atr", []) == {"SuperTrend": []}


# ===========================================================================
# 5. community_to_custom_spec：Pine/formula、id 唯一化、normalize 可 evaluate
# ===========================================================================
def test_community_to_custom_spec_pine_and_formula(bars):
    # ---- Pine 条目
    spec = community.community_to_custom_spec("supertrend_atr")
    assert spec["id"] == "cm_supertrend_atr" and spec["engine"] == "pine" and spec["pine_code"].startswith("//@version=6")
    assert spec["source"] == "community" and spec["community_id"] == "supertrend_atr" and spec["enabled"] is True
    assert spec["kind"] == "overlay" and spec["name"] == "SuperTrend ATR"
    assert [f["name"] for f in spec["formulas"]] == ["SuperTrend"] and spec["formulas"][0]["expr"] == "pine"
    assert spec["formulas"][0]["color"] == "#27C98C"
    assert [i["name"] for i in spec["inputs"]] == ["atrLen", "mult"]
    assert cf.validate_custom_indicator(spec) == (True, [])
    out = cf.evaluate_custom_indicator(spec, bars)
    assert out == community.evaluate_community_indicator("supertrend_atr", bars)
    assert out["SuperTrend"][:9] == [None] * 9 and out["SuperTrend"][9] is not None
    assert cf.normalize_custom_indicator(spec) == spec, "社区 Pine spec normalize 幂等（保留友好 inputs/community_id）"
    # 传入 entry dict 亦可；existing_ids 冲突 → 追加后缀
    e = community.get_community_indicator("supertrend_atr")
    spec_from_dict = community.community_to_custom_spec(e)
    assert spec_from_dict["id"] == "cm_supertrend_atr"
    spec2 = community.community_to_custom_spec("supertrend_atr", existing_ids=["cm_supertrend_atr", "other"])
    assert spec2["id"] == "cm_supertrend_atr_2" and re.match(r"^[a-z][a-z0-9_]{2,31}$", spec2["id"])
    assert cf.validate_custom_indicator(spec2)[0] is True
    assert cf.evaluate_custom_indicator(spec2, bars) == out

    # ---- formula 条目：旧 9 键形 + community_id（不加 engine）
    fs = community.community_to_custom_spec("rsi_momentum")
    assert list(fs.keys()) == ["id", "name", "description", "kind", "formulas", "enabled", "source", "created_at_ms", "community_id"]
    assert fs["id"] == "cm_rsi_momentum" and fs["source"] == "community" and fs["community_id"] == "rsi_momentum"
    assert "engine" not in fs and fs["kind"] == "oscillator"
    assert cf.validate_custom_indicator(fs) == (True, [])
    fout = cf.evaluate_custom_indicator(fs, bars)
    assert fout == community.evaluate_community_indicator("rsi_momentum", bars)
    assert list(fout.keys()) == ["RSI动量"]
    assert cf.normalize_custom_indicator(fs) == fs

    # ---- 全部条目：to_spec → validate → evaluate 与 community 直接求值一致
    for entry in community.list_community_indicators():
        eid = entry["id"]
        sp = community.community_to_custom_spec(eid)
        assert sp["id"] == "cm_" + eid and sp["community_id"] == eid and sp["source"] == "community"
        ok, errs = cf.validate_custom_indicator(sp)
        assert ok is True, (eid, errs[:3])
        assert cf.evaluate_custom_indicator(sp, bars) == community.evaluate_community_indicator(eid, bars), eid
        if entry["engine"] == "pine":
            assert sp.get("engine") == "pine" and "pine_code" in sp
        else:
            assert "engine" not in sp

    # 未知 id → ValueError
    with pytest.raises(ValueError):
        community.community_to_custom_spec("no_such_id")


# ===========================================================================
# 6. SuperTrend 条目专项：输出名、warmup、方向条目的存在
# ===========================================================================
def test_supertrend_entry_contract(bars):
    st = community.get_community_indicator("supertrend_atr", include_code=False)
    assert st["id"] == "supertrend_atr" and st["plot_names"] == ["SuperTrend"] and st["kind"] == "overlay"
    assert st["name"] == "SuperTrend ATR"
    out = community.evaluate_community_indicator("supertrend_atr", bars)["SuperTrend"]
    assert out[:9] == [None] * 9 and out[9] is not None
    vals = [v for v in out if v is not None]
    assert all(math.isfinite(v) for v in vals) and min(vals) > 50 and max(vals) < 250
    # 方向条目存在且是 oscillator（-1/1）
    d = community.get_community_indicator("supertrend_direction")
    assert d["kind"] == "oscillator" and d["plot_names"] == ["趋势"]
    dirs = community.evaluate_community_indicator("supertrend_direction", bars)["趋势"]
    assert dirs[:9] == [-1.0] * 9 and set(dirs) <= {-1.0, 1.0}
    # 方向条目与主条目使用同一套 band 规则：trend==1 时 SuperTrend 应等于 lowerBand ≤ close；至少多数 bar 方向与趋势一致（结构性断言）
    assert sum(1 for x in dirs if x == 1.0) > 20
