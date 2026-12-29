"""v5.0 因子公式库（FactorFormulaLibrary）测试。

覆盖：空库/path 形式；保存 {formula} 与完整字段；按 name 生成 id/去重；按 id 更新/局部更新；
最近更新在前；删除幂等；非法公式/字段/ID 校验；最多 200 条；损坏文件备份 + READ_FAILED；
schema_version 不兼容；独立于 factors.json；原子写失败回滚；持久化重载；日志。
全部在 tmp_path 下，绝不触碰真实 data/factor_library。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tradingflow.factors.formula_library import (
    FORMULA_LIBRARY_INVALID,
    FORMULA_LIBRARY_LIMIT,
    FORMULA_LIBRARY_READ_FAILED,
    FORMULA_LIBRARY_WRITE_FAILED,
    MAX_CATEGORY_LEN,
    MAX_DESCRIPTION_LEN,
    MAX_FORMULAS,
    MAX_FORMULA_LEN,
    MAX_NAME_LEN,
    FactorFormulaLibrary,
)
from tradingflow.live.errors import LiveError

ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


def make_lib(tmp_path, name="factor_library", **kw):
    return FactorFormulaLibrary(tmp_path / name, **kw)


def read_disk(lib):
    return json.loads(lib.path.read_text(encoding="utf-8"))


def expect_live_error(exc: pytest.ExceptionInfo, code: str, status: int = 400):
    err = exc.value
    assert isinstance(err, LiveError)
    assert err.code == code, (err.code, err.message)
    assert err.status == status
    assert isinstance(err.message, str) and err.message
    assert isinstance(err.to_dict().get("error"), str)


# ===========================================================================
# 1. 空库 / path 形式
# ===========================================================================
def test_empty_library_and_path_forms(tmp_path):
    lib = make_lib(tmp_path)
    assert lib.path == tmp_path / "factor_library" / "formulas.json"
    assert lib.path.parent.is_dir() and not lib.path.exists()
    assert lib.list_formulas() == [] and lib.count() == 0 and lib.updated_at_ms() == 0
    assert lib.get_formula("fl_none") is None
    summary = lib.summary()
    assert summary["count"] == 0 and summary["path"] == str(lib.path)
    assert summary["max_formulas"] == MAX_FORMULAS == 200
    assert summary["max_formula_len"] == MAX_FORMULA_LEN

    # 直接传 formulas.json 文件路径
    direct = FactorFormulaLibrary(tmp_path / "nested" / "dir" / "formulas.json")
    assert direct.path == tmp_path / "nested" / "dir" / "formulas.json"
    assert direct.path.parent.is_dir()
    # 传 data_dir：<data_dir>/factor_library/formulas.json
    lib_data = FactorFormulaLibrary(data_dir=tmp_path / "data_root")
    assert lib_data.path == tmp_path / "data_root" / "factor_library" / "formulas.json"
    assert lib_data.path.parent.is_dir() and lib_data.list_formulas() == []
    assert not (tmp_path / "data_root" / "factors.json").exists()
    # 需要 path 或 data_dir
    with pytest.raises(ValueError):
        FactorFormulaLibrary()


# ===========================================================================
# 2. 保存 / 持久化 / {formula} 简写
# ===========================================================================
def test_save_formula_only_defaults_and_persistence(tmp_path):
    lib = make_lib(tmp_path)
    out = lib.save_formula({"formula": "ema(close,9)-ema(close,21)"})
    assert set(out.keys()) == {"formula", "created", "count", "updated_at_ms"}
    assert out["created"] is True and out["count"] == 1 and isinstance(out["updated_at_ms"], int)
    f = out["formula"]
    assert set(f.keys()) == {
        "id", "name", "formula", "description", "category", "tags", "source", "created_at_ms", "updated_at_ms",
    }
    assert ID_RE.match(f["id"]) and f["id"].startswith("fl_")
    assert f["name"] == "未命名公式" and f["formula"] == "ema(close,9)-ema(close,21)"
    assert f["description"] == "" and f["category"] == "general" and f["tags"] == []
    assert f["source"] == "manual" and f["created_at_ms"] == f["updated_at_ms"] == out["updated_at_ms"]
    assert out["updated_at_ms"] == lib.updated_at_ms() > 0
    assert lib.count() == 1 and lib.get_formula(f["id"]) == f
    # 磁盘：独立 formulas.json；schema_version=1；原子写后无残留 tmp
    assert lib.path.is_file() and not (lib.path.parent / "factors.json").exists()
    disk = read_disk(lib)
    assert set(disk.keys()) == {"schema_version", "updated_at_ms", "formulas"}
    assert disk["schema_version"] == 1 and disk["updated_at_ms"] == out["updated_at_ms"]
    assert disk["formulas"] == [f] and disk["formulas"][0]["name"] == "未命名公式"
    assert not list(lib.path.parent.glob("*.tmp"))
    # 返回深拷贝，修改不影响库
    out["formula"]["name"] = "被污染"
    assert lib.list_formulas()[0]["name"] == "未命名公式"

    # 重载保持
    lib2 = FactorFormulaLibrary(lib.path)
    assert lib2.list_formulas() == disk["formulas"]
    assert lib2.updated_at_ms() == out["updated_at_ms"]


def test_save_full_metadata_and_name_id_generation_dedupe(tmp_path):
    lib = make_lib(tmp_path)
    out = lib.save_formula(
        {
            "name": "SuperTrend 动量",
            "formula": "ema(close,9)-ema(close,21)",
            "description": "社区 SuperTrend 与均线差",
            "category": "trend",
            "tags": ["趋势", "ema", "趋势", "  "],
            "source": "manual",
        }
    )
    f = out["formula"]
    assert f["id"] == "fl_supertrend"
    assert f["name"] == "SuperTrend 动量" and f["description"] == "社区 SuperTrend 与均线差"
    assert f["category"] == "trend" and f["tags"] == ["趋势", "ema"]
    # 同名再加 → 去重 _2；中文无 ascii → fl_<sha1[:8]>
    id2 = lib.save_formula({"name": "SuperTrend 动量", "formula": "close"})["formula"]["id"]
    assert id2 == "fl_supertrend_2"
    id3 = lib.save_formula({"name": "双均线金叉", "formula": "ema(close,5)-ema(close,20)"})["formula"]["id"]
    assert re.match(r"^fl_[0-9a-f]{8}$", id3), id3
    id4 = lib.save_formula({"name": "My Strategy v2!", "formula": "close"})["formula"]["id"]
    assert id4 == "fl_my_strategy_v2" and len(id4) <= 32
    assert lib.count() == 4
    assert len({f["id"] for f in lib.list_formulas()}) == 4
    # source 白名单化：非法 → manual
    bad_src = lib.save_formula({"name": "src 测试", "formula": "close", "source": "has space/中文"})["formula"]
    assert bad_src["source"] == "manual"


# ===========================================================================
# 3. 更新（按 id）/ 局部更新 / 时间戳 / 排序
# ===========================================================================
def test_update_by_id_partial_preserves_fields_and_ordering(tmp_path):
    lib = make_lib(tmp_path)
    a = lib.save_formula(
        {"name": "A 策略", "formula": "ema(close,9)", "description": "原描述", "category": "trend",
         "tags": ["a", "b"], "source": "ai"}
    )["formula"]
    b = lib.save_formula({"name": "B 策略", "formula": "rsi(close,14)"})["formula"]
    c = lib.save_formula({"name": "C 策略", "formula": "close - ma(close,20)"})["formula"]
    assert [f["id"] for f in lib.list_formulas()] == [c["id"], b["id"], a["id"]]

    upd = lib.save_formula({"id": a["id"], "name": "A 改名", "formula": "ema(close,12)-ema(close,26)"})
    assert upd["created"] is False and upd["count"] == 3
    ua = upd["formula"]
    assert ua["id"] == a["id"] and ua["name"] == "A 改名"
    assert ua["created_at_ms"] == a["created_at_ms"] and ua["updated_at_ms"] > a["updated_at_ms"]
    assert ua["formula"] == "ema(close,12)-ema(close,26)"
    assert ua["description"] == "原描述" and ua["category"] == "trend" and ua["tags"] == ["a", "b"]
    assert ua["source"] == "ai"
    assert upd["updated_at_ms"] == ua["updated_at_ms"] == lib.updated_at_ms()
    assert [f["id"] for f in lib.list_formulas()] == [a["id"], c["id"], b["id"]]  # 最近更新在前
    # 仅改 description（formula 省略 → 保持）
    upd2 = lib.save_formula({"id": a["id"], "description": "新描述", "category": "momentum"})
    assert upd2["created"] is False and upd2["formula"]["formula"] == "ema(close,12)-ema(close,26)"
    assert upd2["formula"]["description"] == "新描述" and upd2["formula"]["category"] == "momentum"
    assert upd2["formula"]["created_at_ms"] == a["created_at_ms"]
    # 显式 id 不存在 → 新建（created True）
    new = lib.save_formula({"id": "my_custom_formula", "formula": "close"})
    assert new["created"] is True and new["formula"]["id"] == "my_custom_formula"
    assert new["formula"]["name"] == "my_custom_formula" and new["count"] == 4
    # 持久化后顺序保持
    reloaded = FactorFormulaLibrary(lib.path)
    assert [f["id"] for f in reloaded.list_formulas()] == [f["id"] for f in lib.list_formulas()]
    assert reloaded.updated_at_ms() == lib.updated_at_ms()


# ===========================================================================
# 4. 删除（幂等）
# ===========================================================================
def test_delete_formula_idempotent_and_persistence(tmp_path):
    lib = make_lib(tmp_path)
    a = lib.save_formula({"formula": "close"})["formula"]
    b = lib.save_formula({"formula": "rsi(close,14)"})["formula"]
    ts0 = lib.updated_at_ms()
    res = lib.delete_formula(a["id"])
    assert res == {"removed": True, "count": 1}
    assert lib.updated_at_ms() > ts0
    assert [f["id"] for f in lib.list_formulas()] == [b["id"]]
    # 再次删除 / 非法 / 不存在 → removed False，不写盘、不改时间戳
    ts1 = lib.updated_at_ms()
    disk1 = lib.path.read_bytes()
    assert lib.delete_formula(a["id"]) == {"removed": False, "count": 1}
    assert lib.delete_formula("no_such_id") == {"removed": False, "count": 1}
    assert lib.delete_formula("") == {"removed": False, "count": 1}
    assert lib.delete_formula(None) == {"removed": False, "count": 1}
    assert lib.delete_formula(123) == {"removed": False, "count": 1}
    assert lib.updated_at_ms() == ts1 and lib.path.read_bytes() == disk1
    # 删最后一条 → 空库（updated_at 仍保留删除时间）
    res2 = lib.delete_formula(b["id"])
    assert res2 == {"removed": True, "count": 0}
    assert lib.list_formulas() == [] and lib.count() == 0
    assert read_disk(lib)["formulas"] == [] and read_disk(lib)["updated_at_ms"] == lib.updated_at_ms()
    again = FactorFormulaLibrary(lib.path)
    assert again.list_formulas() == [] and again.updated_at_ms() == lib.updated_at_ms()
    assert again.delete_formula(b["id"]) == {"removed": False, "count": 0}


# ===========================================================================
# 5. 非法公式 / 字段 / ID 校验
# ===========================================================================
@pytest.mark.parametrize(
    "bad_formula",
    [
        "",
        "   ",
        "ema(close,9",
        "ema(close, 9))",
        "notafunc(close)",
        "ema(close, 0)",
        "ema(close, 501)",
        "close +",
        "unknown_var_xyz + close",
        "close" * 80,  # > MAX_FORMULA_LEN(300)
        None,
        123,
        ["close"],
        {"expr": "close"},
    ],
)
def test_invalid_formula_rejected(tmp_path, bad_formula):
    lib = make_lib(tmp_path)
    with pytest.raises(LiveError) as ei:
        lib.save_formula({"formula": bad_formula})
    expect_live_error(ei, FORMULA_LIBRARY_INVALID, 400)
    assert ei.value.details and ei.value.details.get("errors")
    assert lib.count() == 0 and not lib.path.exists()


def test_invalid_fields_ids_and_limits(tmp_path):
    lib = make_lib(tmp_path)
    # payload 非法
    for bad_payload in (123, ["close"], None, True):
        with pytest.raises(LiveError) as ei:
            lib.save_formula(bad_payload)
        expect_live_error(ei, FORMULA_LIBRARY_INVALID)
    cases = [
        {"formula": "close", "name": "x" * (MAX_NAME_LEN + 1)},
        {"formula": "close", "name": "   "},
        {"formula": "close", "name": 123},
        {"formula": "close", "name": "bad\x00name"},  # 控制字符
        {"formula": "close", "description": "d" * (MAX_DESCRIPTION_LEN + 1)},
        {"formula": "close", "description": 123},
        {"formula": "close", "category": "c" * (MAX_CATEGORY_LEN + 1)},
        {"formula": "close", "category": 123},
        {"formula": "close", "tags": "not-list"},
        {"formula": "close", "tags": ["ok", 123]},
        {"formula": "close", "id": "Bad-ID"},
        {"formula": "close", "id": "1abc"},
        {"formula": "close", "id": "a"},
        {"formula": "close", "id": "a" * 33},
        {"formula": "close", "id": "_abc"},
        {"formula": "close", "id": "abc-def"},
    ]
    for payload in cases:
        with pytest.raises(LiveError) as ei:
            lib.save_formula(payload)
        expect_live_error(ei, FORMULA_LIBRARY_INVALID, 400)
        assert ei.value.details["errors"]
    assert lib.count() == 0 and not lib.path.exists()

    # 边界合法：name=40、description=300、category=20、tags 20 个 / 截断 32、id 2 位
    ok = lib.save_formula(
        {
            "id": "ab",
            "name": "N" * MAX_NAME_LEN,
            "formula": "close",
            "description": "D" * MAX_DESCRIPTION_LEN,
            "category": "C" * MAX_CATEGORY_LEN,
            "tags": ["T" * 40] + ["tag%d" % i for i in range(24)],
        }
    )["formula"]
    assert ok["id"] == "ab" and len(ok["name"]) == MAX_NAME_LEN
    assert len(ok["description"]) == MAX_DESCRIPTION_LEN and len(ok["category"]) == MAX_CATEGORY_LEN
    assert len(ok["tags"]) == 20 and ok["tags"][0] == "T" * 32  # 单个标签截断至 32
    # 更新为不存在 id 也走同样 id 校验
    with pytest.raises(LiveError) as ei:
        lib.save_formula({"id": "BAD ID", "formula": "close"})
    expect_live_error(ei, FORMULA_LIBRARY_INVALID)


# ===========================================================================
# 6. 最多 200 条
# ===========================================================================
def _seed_formulas_file(lib, count):
    formulas = []
    for i in range(count):
        ts = 1_790_000_000_000 + i
        formulas.append(
            {
                "id": "f_%03d" % i,
                "name": "公式 %d" % i,
                "formula": "close",
                "description": "",
                "category": "general",
                "tags": [],
                "source": "manual",
                "created_at_ms": ts,
                "updated_at_ms": ts,
            }
        )
    lib.path.parent.mkdir(parents=True, exist_ok=True)
    lib.path.write_text(
        json.dumps({"schema_version": 1, "updated_at_ms": formulas[-1]["updated_at_ms"], "formulas": formulas}, ensure_ascii=False),
        encoding="utf-8",
    )


def test_max_200_formulas_limit(tmp_path):
    lib = make_lib(tmp_path)
    _seed_formulas_file(lib, MAX_FORMULAS)
    lib2 = FactorFormulaLibrary(lib.path)
    assert lib2.count() == MAX_FORMULAS == 200
    before = lib2.path.read_bytes()
    with pytest.raises(LiveError) as ei:
        lib2.save_formula({"name": "超额公式", "formula": "close"})
    expect_live_error(ei, FORMULA_LIBRARY_LIMIT, 400)
    assert "200" in ei.value.message
    assert lib2.count() == 200 and lib2.path.read_bytes() == before
    # 达到上限时更新已有条目仍允许
    upd = lib2.save_formula({"id": "f_000", "description": "满了也能改"})
    assert upd["created"] is False and upd["count"] == 200
    assert upd["formula"]["description"] == "满了也能改"
    # 删除一条后可再新增
    assert lib2.delete_formula("f_001") == {"removed": True, "count": 199}
    add = lib2.save_formula({"formula": "rsi(close,6)"})
    assert add["created"] is True and add["count"] == 200


# ===========================================================================
# 7. 损坏文件 / 版本不兼容
# ===========================================================================
def test_corrupt_file_backup_and_read_error(tmp_path):
    lib = make_lib(tmp_path)
    lib.path.parent.mkdir(parents=True, exist_ok=True)
    raw = b'{"schema_version": 1, "formulas": [ not-json'
    lib.path.write_bytes(raw)
    lib2 = FactorFormulaLibrary(lib.path)  # 构造不抛
    for op in (lambda: lib2.list_formulas(), lambda: lib2.count(), lambda: lib2.updated_at_ms(),
               lambda: lib2.save_formula({"formula": "close"}), lambda: lib2.delete_formula("x")):
        with pytest.raises(LiveError) as ei:
            op()
        expect_live_error(ei, FORMULA_LIBRARY_READ_FAILED, 500)
        details = ei.value.details or {}
        assert details.get("path") == str(lib.path)
        assert details.get("backup") and Path(details["backup"]).is_file()
        assert Path(details["backup"]).read_bytes() == raw
        assert details.get("reason")
    # 原文件未被覆盖、未覆盖为合法 JSON
    assert lib.path.read_bytes() == raw
    assert not list(lib.path.parent.glob("*.tmp"))
    # 删除损坏文件后新建实例 → 空库
    lib.path.unlink()
    fresh = FactorFormulaLibrary(lib.path)
    assert fresh.list_formulas() == [] and fresh.count() == 0


def test_corrupt_structure_and_schema_version(tmp_path):
    # 顶层结构非法 → 备份 + READ_FAILED
    lib = make_lib(tmp_path, "bad_structure")
    lib.path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps({"schema_version": 1, "formulas": {}}).encode()
    lib.path.write_bytes(raw)
    l2 = FactorFormulaLibrary(lib.path)
    with pytest.raises(LiveError) as ei:
        l2.list_formulas()
    expect_live_error(ei, FORMULA_LIBRARY_READ_FAILED, 500)
    assert Path(ei.value.details["backup"]).is_file() and lib.path.read_bytes() == raw

    # schema_version 不兼容 → READ_FAILED（不备份、不改文件）
    lib3 = make_lib(tmp_path, "bad_version")
    lib3.path.parent.mkdir(parents=True, exist_ok=True)
    raw3 = json.dumps({"schema_version": 2, "formulas": []}).encode()
    lib3.path.write_bytes(raw3)
    l3 = FactorFormulaLibrary(lib3.path)
    with pytest.raises(LiveError) as ei:
        l3.list_formulas()
    expect_live_error(ei, FORMULA_LIBRARY_READ_FAILED, 500)
    assert ei.value.details.get("schema_version") == 2
    assert lib3.path.read_bytes() == raw3
    assert not list(lib3.path.parent.glob("*.corrupt-*"))


def test_loaded_formulas_sanitized_and_ordered(tmp_path):
    lib = make_lib(tmp_path)
    valid_a = {
        "id": "fl_old", "name": "旧", "formula": "close", "description": "d", "category": "c",
        "tags": ["a"], "source": "ai", "created_at_ms": 1000, "updated_at_ms": 2000,
        "unknown": "x", "api_key": "SHOULD_NOT_LOAD",
    }
    valid_b = {
        "id": "fl_new", "name": "新", "formula": "rsi(close,14)", "description": "",
        "category": "general", "tags": [], "source": "manual", "created_at_ms": 3000, "updated_at_ms": 4000,
    }
    items = [
        valid_a,
        {"id": "BAD ID", "formula": "close"},
        {"id": "fl_dup", "formula": "close"},
        {"id": "fl_dup", "formula": "rsi(close,6)"},
        {"id": "fl_empty", "formula": "   "},
        {"id": "fl_long", "formula": "close" * 100},
        "not-a-dict",
        valid_b,
    ]
    raw = {"schema_version": 1, "updated_at_ms": 4000, "formulas": items}
    lib.path.parent.mkdir(parents=True, exist_ok=True)
    lib.path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    l2 = FactorFormulaLibrary(lib.path)
    rows = l2.list_formulas()
    assert [r["id"] for r in rows] == ["fl_new", "fl_old", "fl_dup"]  # updated_at 倒序；非法/重复条目被跳过
    assert [r["id"] for r in rows].count("fl_dup") == 1
    assert next(r for r in rows if r["id"] == "fl_dup")["formula"] == "close"  # 重复 id 取第一条
    old = rows[1]
    assert old["formula"] == "close" and old["tags"] == ["a"] and old["source"] == "ai"
    assert "unknown" not in old and "api_key" not in old and "SHOULD_NOT_LOAD" not in json.dumps(rows)
    assert set(old.keys()) == {"id", "name", "formula", "description", "category", "tags", "source",
                              "created_at_ms", "updated_at_ms"}
    assert l2.updated_at_ms() == 4000 and l2.count() == 3
    # 读取后仍可正常更新
    upd = l2.save_formula({"id": "fl_old", "description": "updated"})
    assert upd["created"] is False and upd["count"] == 3 and upd["formula"]["description"] == "updated"


# ===========================================================================
# 8. 独立于 factors.json
# ===========================================================================
def test_independent_from_factors_json(tmp_path):
    lib_dir = tmp_path / "factor_library"
    lib_dir.mkdir(parents=True)
    factors = lib_dir / "factors.json"
    sentinel = b'{"schema_version": 1, "factors": [{"id": "keep_me", "kind": "formula", "formula": "close"}]}'
    factors.write_bytes(sentinel)
    lib = FactorFormulaLibrary(lib_dir)
    saved = lib.save_formula({"name": "独立测试", "formula": "close"})["formula"]
    assert lib.path == lib_dir / "formulas.json" and lib.path.is_file()
    assert factors.read_bytes() == sentinel  # 不覆盖/不改 factors.json
    disk = read_disk(lib)
    assert [f["id"] for f in disk["formulas"]] == [saved["id"]]
    assert "factors" not in disk
    # factors.json 损坏也不影响公式库
    factors.write_bytes(b"{broken")
    lib2 = FactorFormulaLibrary(lib_dir)
    assert [f["id"] for f in lib2.list_formulas()] == [saved["id"]]
    assert lib2.save_formula({"formula": "rsi(close,6)"})["count"] == 2
    # 删除公式也不触碰 factors.json
    lib2.delete_formula(saved["id"])
    assert factors.read_bytes() == b"{broken"
    # 用 data_dir 构造：不创建 factors.json
    d = tmp_path / "data_root"
    l3 = FactorFormulaLibrary(data_dir=d)
    l3.save_formula({"formula": "close"})
    assert l3.path == d / "factor_library" / "formulas.json" and l3.path.is_file()
    assert not (d / "factors.json").exists() and not (d / "factor_library" / "factors.json").exists()


# ===========================================================================
# 9. 原子写失败回滚 / 日志
# ===========================================================================
def test_atomic_write_failure_preserves_memory_and_disk(tmp_path, monkeypatch):
    lib = make_lib(tmp_path)
    a = lib.save_formula({"name": "A", "formula": "close"})["formula"]
    disk0 = lib.path.read_bytes()
    list0 = lib.list_formulas()
    ts0 = lib.updated_at_ms()

    def boom(*args, **kwargs):
        raise OSError("disk full (simulated)")

    monkeypatch.setattr("tradingflow.factors.formula_library.atomic_write_json", boom)
    with pytest.raises(LiveError) as ei:
        lib.save_formula({"name": "B", "formula": "rsi(close,6)"})
    expect_live_error(ei, FORMULA_LIBRARY_WRITE_FAILED, 500)
    assert lib.list_formulas() == list0 and lib.count() == 1 and lib.updated_at_ms() == ts0
    assert lib.path.read_bytes() == disk0
    # 更新已有条目写失败：内存/磁盘同样不变
    with pytest.raises(LiveError) as ei:
        lib.save_formula({"id": a["id"], "description": "changed"})
    expect_live_error(ei, FORMULA_LIBRARY_WRITE_FAILED, 500)
    assert lib.list_formulas() == list0 and lib.path.read_bytes() == disk0
    # 删除写失败：不删除内存/不改文件
    with pytest.raises(LiveError) as ei:
        lib.delete_formula(a["id"])
    expect_live_error(ei, FORMULA_LIBRARY_WRITE_FAILED, 500)
    assert lib.count() == 1 and lib.path.read_bytes() == disk0
    # 恢复后正常
    monkeypatch.undo()
    b = lib.save_formula({"name": "B", "formula": "rsi(close,6)"})
    assert b["created"] is True and b["count"] == 2
    assert FactorFormulaLibrary(lib.path).count() == 2


def test_logger_messages_no_secret(tmp_path):
    records = []

    class Logger:
        def log(self, category, message, data=None, level="INFO"):
            records.append((category, message, data or {}, level))

    lib = FactorFormulaLibrary(tmp_path / "factor_library", logger=Logger())
    rec = lib.save_formula({"name": "日志公式", "formula": "close"})["formula"]
    lib.delete_formula(rec["id"])
    assert any("公式库已保存" in m and "日志公式" in m for _c, m, _d, _l in records)
    assert any("公式库已删除" in m for _c, m, _d, _l in records)
    blob = json.dumps(records, ensure_ascii=False)
    assert "OK-ACCESS" not in blob and "api_key" not in blob.lower()
