"""v4 OKX 账户杠杆同步（离线）测试。

覆盖两部分：
1. ``OkxExchange.get_leverages``：/account/leverage-info 逐标的并发（≤4 线程）、mgnMode=td_mode、
   auth 签名头、long/short/net 映射与 leverage 选择（相同/不同取 max/单边/net）、max_leverage
   （symbols meta / instruments.json 目录）、30s 缓存 + force + TTL、symbols 去重、未知/非 SWAP 省略、
   空 symbols、单标的失败（SOL）不整体失败、全部失败/网络异常抛 mapped error、不泄露密钥。
2. ``LiveEngine``：leverage_map 加载（start / TTL / force / 失败保留旧值 / 新激活标的）、
   ``_leverage_for`` 回退、manual open long/short 使用 per-side 杠杆并进入风控保证金校验、
   策略手数与 req leverage 使用 per-side、策略/保护平仓 req leverage、snapshot.live 字段、
   Paper（无 get_leverages）旧行为与 live 旧形状完全不变。

所有网络均为本地 FakeTransport，无真实外网、无真实凭证（仅 monkeypatch 占位值）。
"""
from __future__ import annotations

import copy
import json
import socket
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

from tradingflow.adapters import (
    ExchangeAuthError,
    ExchangeConnectionError,
    ExchangeError,
    ExchangeRateLimitError,
    OkxExchange,
)
from tradingflow.adapters.okx import HttpResponse, build_iso_timestamp, build_sign
from tradingflow.adapters.paper import PaperExchange
from tradingflow.live.engine import LiveEngine
from tradingflow.live.errors import LiveError

ROOT = Path(__file__).resolve().parents[1]
SYMBOLS = json.loads((ROOT / "config" / "symbols.json").read_text(encoding="utf-8"))["symbols"]
SYMBOL_IDS = [s["symbol"] for s in SYMBOLS]
BTC, ETH, SOL, XRP, DOGE, ADA = (
    "BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP", "XRP-USDT-SWAP", "DOGE-USDT-SWAP", "ADA-USDT-SWAP",
)

NOW_MS = 1_700_000_000_000
LEV_KEY = "lev-demo-key-PLACEHOLDER"
LEV_SECRET = "lev-demo-secret-PLACEHOLDER"
LEV_PASS = "lev-demo-pass-PLACEHOLDER"
DEMO_ENV = {"OKX_DEMO_API_KEY": LEV_KEY, "OKX_DEMO_API_SECRET": LEV_SECRET, "OKX_DEMO_API_PASSPHRASE": LEV_PASS}
LIVE_ENV_NAMES = ("OKX_API_KEY", "OKX_API_SECRET", "OKX_API_PASSPHRASE")


@pytest.fixture(autouse=True)
def _lev_env(monkeypatch):
    for key, value in DEMO_ENV.items():
        monkeypatch.setenv(key, value)
    for key in LIVE_ENV_NAMES:
        monkeypatch.delenv(key, raising=False)


# ===========================================================================
# 1. OKX get_leverages
# ===========================================================================
class LevTransport:
    """线程安全 FakeTransport：按 instId 返回 leverage-info；可注入延迟/异常。"""

    def __init__(self, handler, delay: float = 0.0):
        self.handler = handler
        self.delay = float(delay or 0.0)
        self.calls = []
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.warmups = []
        self.idle = None  # 若设成整数，则暴露 idle_count()/warmup() 供预热测试

    def request(self, method, url, headers=None, body=None, timeout=None):
        parts = urllib.parse.urlsplit(url)
        call = {
            "method": str(method).upper(),
            "url": url,
            "path": parts.path,
            "query": parts.query,
            "params": dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True)),
            "headers": dict(headers or {}),
            "body": body,
            "timeout": timeout,
        }
        with self.lock:
            self.calls.append(call)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            out = self.handler(call)
        finally:
            with self.lock:
                self.active -= 1
        if isinstance(out, BaseException):
            raise out
        if isinstance(out, HttpResponse):
            return out
        if isinstance(out, tuple):
            return HttpResponse(int(out[0]), {}, json.dumps(out[1], ensure_ascii=False))
        return HttpResponse(200, {}, json.dumps(out, ensure_ascii=False))

    # 可选连接池接口（仅预热测试注入 attr）
    def warmup(self, count=0, **kwargs):  # pragma: no cover - 测试中覆盖属性
        self.warmups.append((count, kwargs))
        return count

    def idle_count(self):
        return self.idle if self.idle is not None else 0


def lever_rows(inst, rows, mgn_mode="cross"):
    return [
        {"instId": inst, "mgnMode": mgn_mode, "posSide": ps, "lever": str(lv)}
        for ps, lv in rows
    ]


def table_handler(table, *, fail=None, extra=None):
    """table: symbol→[(posSide, lever), ...]；fail: symbol→payload/异常；extra: symbol→额外行。"""

    def handler(call):
        inst = call["params"].get("instId")
        if not inst:
            return {"code": "50015", "msg": "Parameter instId can not be empty", "data": []}
        if fail and inst in fail:
            f = fail[inst]
            if isinstance(f, BaseException):
                raise f
            return f
        data = lever_rows(inst, table.get(inst, []))
        if extra and inst in extra:
            data = data + list(extra[inst])
        return {"code": "0", "msg": "", "data": data}

    return handler


def make_okx(tmp_path, handler, *, symbols=None, logger=None, delay=0.0, **cfg):
    transport = LevTransport(handler, delay=delay)
    conf = {"environment": "demo", "timeout_sec": 3.0, "td_mode": "cross"}
    conf.update(cfg)
    ex = OkxExchange(
        conf,
        symbols if symbols is not None else SYMBOLS,
        logger=logger,
        config_dir=tmp_path,
        transport=transport,
        clock=lambda: NOW_MS,
    )
    return ex, transport


def set_route_handler(table, set_result):
    """GET leverage-info 用 table；POST set-leverage 用 set_result（callable(call) 或 payload）。"""
    base = table_handler(table)

    def handler(call):
        if call["path"] == "/api/v5/account/set-leverage":
            return set_result(call) if callable(set_result) else set_result
        return base(call)

    return handler


def _enriched_symbols():
    out = []
    for row in SYMBOLS:
        item = dict(row)
        if row["symbol"] == BTC:
            item["max_leverage"] = 100.0
        elif row["symbol"] == ETH:
            item["max_leverage"] = 50.0
        out.append(item)
    return out


def test_get_leverages_mapping_long_short_net_and_selection(tmp_path):
    table = {
        BTC: [("long", 5), ("short", 5)],
        ETH: [("short", 4), ("long", 3)],  # 乱序；另有 isolated 干扰行
        SOL: [("long", 6)],
        XRP: [("net", 2)],
        DOGE: [("long", 2.5), ("short", "bad"), ("short", 0), ("short", -1)],
        ADA: [("long", "0"), ("short", "x")],  # 全部非法 → 该标的失败
    }
    extra = {ETH: lever_rows(ETH, [("long", 20)], mgn_mode="isolated")}
    ex, tr = make_okx(tmp_path, table_handler(table, extra=extra), symbols=_enriched_symbols())
    res = ex.get_leverages()
    # ADA 无效数据 → 省略；其余按请求顺序返回
    assert list(res.keys()) == [BTC, ETH, SOL, XRP, DOGE]
    expected_keys = {"symbol", "long", "short", "net", "leverage", "max_leverage", "mgn_mode", "source", "updated_at_ms"}
    for row in res.values():
        assert set(row.keys()) == expected_keys
        assert row["mgn_mode"] == "cross" and row["source"] == "okx_account"
        assert row["updated_at_ms"] == NOW_MS

    assert res[BTC]["long"] == 5.0 and res[BTC]["short"] == 5.0 and res[BTC]["net"] is None
    assert res[BTC]["leverage"] == 5.0 and res[BTC]["max_leverage"] == 100.0  # meta max_leverage
    # long 3 / short 4 → 各自保留；leverage 取 max=4（isolated 的 20 不参与）
    assert res[ETH]["long"] == 3.0 and res[ETH]["short"] == 4.0
    assert res[ETH]["leverage"] == 4.0 and res[ETH]["max_leverage"] == 50.0
    # 单边缺失 → 用另一边
    assert res[SOL]["long"] == 6.0 and res[SOL]["short"] is None and res[SOL]["leverage"] == 6.0
    # net 模式行
    assert res[XRP]["long"] is None and res[XRP]["short"] is None and res[XRP]["net"] == 2.0
    assert res[XRP]["leverage"] == 2.0
    # 非法 lever 被忽略（short 只剩 None），long 有效
    assert res[DOGE]["long"] == 2.5 and res[DOGE]["short"] is None and res[DOGE]["leverage"] == 2.5

    # 单标的失败不影响整体，但记录 errors
    errs = ex.last_leverage_errors
    assert len(errs) == 1 and errs[0]["symbol"] == ADA
    assert errs[0]["code"] == "OKX_ERROR" and "空或无效" in errs[0]["message"]
    assert errs[0]["okx_code"] == ""

    # 请求构造：6 次 GET、每个都带 instId + mgnMode=cross；从未出现无 instId 的请求
    assert len(tr.calls) == 6
    assert {c["params"]["instId"] for c in tr.calls} == {BTC, ETH, SOL, XRP, DOGE, ADA}
    for c in tr.calls:
        assert c["method"] == "GET" and c["path"] == "/api/v5/account/leverage-info"
        assert c["params"].get("instId") and c["params"].get("mgnMode") == "cross"
        assert c["body"] is None
        h = c["headers"]
        inst = c["params"]["instId"]
        assert h["OK-ACCESS-KEY"] == LEV_KEY
        assert h["OK-ACCESS-PASSPHRASE"] == LEV_PASS
        assert h["OK-ACCESS-TIMESTAMP"] == build_iso_timestamp(NOW_MS)
        assert h["x-simulated-trading"] == "1"
        assert h["Content-Type"] == "application/json"
        expected = build_sign(build_iso_timestamp(NOW_MS), "GET", "/api/v5/account/leverage-info?instId=%s&mgnMode=cross" % inst, "", LEV_SECRET)
        assert h["OK-ACCESS-SIGN"] == expected


def test_get_leverages_cache_force_ttl_dedupe_empty_unknown(tmp_path):
    table = {s: [("long", 3), ("short", 3)] for s in SYMBOL_IDS}
    ex, tr = make_okx(tmp_path, table_handler(table))
    assert ex.get_leverages([]) == {} and len(tr.calls) == 0

    # 去重保序 + 未知标的省略
    res = ex.get_leverages([BTC, BTC, "NOPE-USDT-SWAP", ETH])
    assert list(res.keys()) == [BTC, ETH] and len(tr.calls) == 2
    assert [c["params"]["instId"] for c in tr.calls] == [BTC, ETH]
    assert ex.last_leverage_errors == []

    # 缓存命中（TTL 内、同参数不再请求）
    assert ex.get_leverages([BTC, BTC, ETH]) == res
    assert len(tr.calls) == 2

    # TTL 内新增尚未尝试的标的：只补拉新标的（已缓存的 BTC/ETH 不重复请求）
    res3 = ex.get_leverages([BTC, ETH, SOL])
    assert list(res3.keys()) == [BTC, ETH, SOL]
    assert len(tr.calls) == 3 and tr.calls[-1]["params"]["instId"] == SOL
    # 再补全剩余（XRP/DOGE/ADA 各一次）
    res_all = ex.get_leverages()
    assert list(res_all.keys()) == SYMBOL_IDS and len(tr.calls) == 6
    assert ex.get_leverages() == res_all and len(tr.calls) == 6

    # force 立即刷新（即使缓存新鲜）
    res_force = ex.get_leverages([BTC], force=True)
    assert list(res_force.keys()) == [BTC] and len(tr.calls) == 7
    assert tr.calls[-1]["params"]["instId"] == BTC

    # TTL 过期后按请求标的重新拉取
    ex._leverages_at = time.monotonic() - 31.0
    ex.get_leverages([ETH])
    assert len(tr.calls) == 8 and tr.calls[-1]["params"]["instId"] == ETH

    # 字符串参数也支持
    ex.get_leverages(BTC, force=True)
    assert len(tr.calls) == 9 and tr.calls[-1]["params"]["instId"] == BTC
    # 空列表：不请求、返回 {}（即使有缓存）
    assert ex.get_leverages([]) == {} and len(tr.calls) == 9


def test_get_leverages_partial_failure_sol_then_recover(tmp_path):
    table = {
        BTC: [("long", 5), ("short", 5)], ETH: [("long", 3), ("short", 4)],
        SOL: [("long", 6)], XRP: [("long", 2), ("short", 2)], DOGE: [("long", 1), ("short", 1)], ADA: [("long", 1), ("short", 1)],
    }
    fail = {SOL: {"code": "50015", "msg": "Parameter instId error", "data": []}}
    holder = {"fail": dict(fail)}
    base = table_handler(table)

    def handler(call):
        inst = call["params"].get("instId")
        if inst in holder["fail"]:
            return holder["fail"][inst]
        return base(call)

    ex, tr = make_okx(tmp_path, handler)
    res = ex.get_leverages()
    assert len(res) == 5 and SOL not in res and len(tr.calls) == 6
    errs = ex.last_leverage_errors
    assert len(errs) == 1 and errs[0]["symbol"] == SOL
    assert errs[0]["code"] == "OKX_ERROR" and errs[0]["okx_code"] == "50015"
    # 同一 TTL 内再次调用：不重复打失败的 SOL，也不整体报错；返回已缓存的 5 个
    res2 = ex.get_leverages()
    assert set(res2.keys()) == set(res) and len(tr.calls) == 6
    assert len(ex.last_leverage_errors) == 1
    assert ex.health()["leverages_cached"] == 5 and ex.health()["leverage_errors"] == 1
    # 请求里混入失败的 SOL + 已缓存的 BTC：仍返回 BTC，不整体报错、不重复打 SOL
    res_mix = ex.get_leverages([BTC, SOL])
    assert list(res_mix.keys()) == [BTC] and len(tr.calls) == 6
    assert len(ex.last_leverage_errors) == 1 and ex.last_leverage_errors[0]["symbol"] == SOL

    # 修复 SOL；force 刷新 → 6 个全部成功、errors 清空
    holder["fail"] = {}
    res3 = ex.get_leverages(force=True)
    assert set(res3.keys()) == set(SYMBOL_IDS) and len(tr.calls) == 12
    assert res3[SOL]["long"] == 6.0 and res3[SOL]["short"] is None and res3[SOL]["leverage"] == 6.0
    assert ex.last_leverage_errors == []
    assert ex.health()["leverages_cached"] == 6 and ex.health()["leverage_errors"] == 0

    # 全部成功后某标的再失败（force）：结果省略该标的，但缓存保留旧值（供后续/engine 回退）
    holder["fail"] = {SOL: {"code": "50011", "msg": "Too Many Requests", "data": []}}
    res4 = ex.get_leverages(force=True)
    assert SOL not in res4 and len(res4) == 5
    assert ex._leverages_cache[SOL]["long"] == 6.0  # 旧值仍在缓存
    assert len(ex.last_leverage_errors) == 1 and ex.last_leverage_errors[0]["symbol"] == SOL


def test_get_leverages_all_fail_raises_mapped_error_and_keeps_cache(tmp_path):
    table = {s: [("long", 3), ("short", 3)] for s in SYMBOL_IDS}
    state = {"mode": "ok"}
    base = table_handler(table)

    def handler(call):
        mode = state["mode"]
        if mode == "ok":
            return base(call)
        if mode == "timeout":
            raise socket.timeout("timed out")
        if mode == "rate":
            return {"code": "50011", "msg": "Too Many Requests", "data": []}
        if mode == "empty":
            return {"code": "0", "msg": "", "data": []}
        return {"code": "51001", "msg": "Instrument ID does not exist", "data": []}

    ex, tr = make_okx(tmp_path, handler)
    good = ex.get_leverages()
    assert len(good) == 6 and len(tr.calls) == 6
    cache_before = copy.deepcopy(ex._leverages_cache)
    at_before = ex._leverages_at

    # 全部限频 → ExchangeRateLimitError；不重试；缓存与时间戳不被清空/更新
    state["mode"] = "rate"
    with pytest.raises(ExchangeRateLimitError) as ei:
        ex.get_leverages(force=True)
    assert ei.value.code == "EXCHANGE_RATE_LIMIT"
    assert ei.value.details["okx_code"] == "50011"
    assert len(tr.calls) == 12  # 6 个标的各一次，无重试
    assert len(ex.last_leverage_errors) == 6
    assert {e["symbol"] for e in ex.last_leverage_errors} == set(SYMBOL_IDS)
    assert all(e["code"] == "EXCHANGE_RATE_LIMIT" for e in ex.last_leverage_errors)
    assert ex._leverages_cache == cache_before and ex._leverages_at == at_before

    # 全部网络超时 → ExchangeConnectionError
    state["mode"] = "timeout"
    with pytest.raises(ExchangeConnectionError) as ei:
        ex.get_leverages(force=True)
    assert len(tr.calls) == 18
    assert all(e["code"] == "EXCHANGE_NETWORK_ERROR" for e in ex.last_leverage_errors)
    assert "PLACEHOLDER" not in str(ei.value) and "PLACEHOLDER" not in json.dumps(ei.value.details, ensure_ascii=False, default=str)

    # 全部空/非法数据 → ExchangeError(code=OKX_ERROR)
    state["mode"] = "empty"
    with pytest.raises(ExchangeError) as ei:
        ex.get_leverages(force=True)
    assert ei.value.code == "OKX_ERROR" and "空或无效" in ei.value.message
    assert len(tr.calls) == 24
    assert all(e["code"] == "OKX_ERROR" and e["okx_code"] == "" for e in ex.last_leverage_errors)

    # 全部业务错误码
    state["mode"] = "notfound"
    with pytest.raises(ExchangeError) as ei:
        ex.get_leverages(force=True)
    assert ei.value.code == "OKX_ERROR" and ei.value.details["okx_code"] == "51001"

    # 恢复：force 成功，errors 清空
    state["mode"] = "ok"
    recovered = ex.get_leverages(force=True)
    assert len(recovered) == 6 and ex.last_leverage_errors == []
    assert len(tr.calls) == 36


def test_get_leverages_concurrent_with_max_4_workers(tmp_path):
    table = {s: [("long", 3), ("short", 3)] for s in SYMBOL_IDS}
    ex, tr = make_okx(tmp_path, table_handler(table), delay=0.08)
    t0 = time.perf_counter()
    res = ex.get_leverages()
    elapsed = time.perf_counter() - t0
    assert len(res) == 6 and len(tr.calls) == 6
    # 6 个请求 × 80ms 串行至少 0.48s；4 线程并发约 2 批（~0.16-0.25s）
    assert elapsed < 0.42, "应并发执行（elapsed=%.3fs）" % elapsed
    assert tr.max_active == 4, "max_workers=4 应恰好 4 路并发（实际 %d）" % tr.max_active
    assert all(c["params"].get("instId") for c in tr.calls)


def test_leverage_warmup_uses_idle_pool_and_skips_when_enough(tmp_path):
    table = {s: [("long", 3), ("short", 3)] for s in SYMBOL_IDS}
    ex, tr = make_okx(tmp_path, table_handler(table))
    tr.idle = 1  # 池里只有 1 条空闲；6 个标的 → 需 4 条 → 补预热 3 条
    ex.get_leverages()
    assert len(tr.warmups) == 1 and tr.warmups[0][0] == 3
    assert tr.warmups[0][1].get("host") == "openapi.okx.com"
    assert tr.warmups[0][1].get("port") == 443 and tr.warmups[0][1].get("scheme") == "https"
    # 池里已足够（≥4）→ force 刷新不再预热
    tr.idle = 10
    ex.get_leverages(force=True)
    assert len(tr.warmups) == 1
    # 无 warmup/idle_count 的自定义 transport 不应报错
    ex2, _tr2 = make_okx(tmp_path, table_handler(table))
    _tr2.warmup = None  # 使 getattr(transport, "warmup", None) 不可调用 → 跳过预热
    assert len(ex2.get_leverages()) == 6


def test_get_leverages_max_leverage_meta_catalog_and_register_symbols(tmp_path):
    table = {BTC: [("long", 5), ("short", 5)], ETH: [("long", 3), ("short", 4)], SOL: [("long", 6), ("short", 6)]}
    catalog_path = ROOT / "config" / "instruments.json"
    expected_catalog_sol = 100.0 if catalog_path.is_file() else None
    # 未带 max_leverage 的 core symbols → 目录回退
    ex, _tr = make_okx(tmp_path, table_handler(table))
    res = ex.get_leverages([BTC, ETH, SOL])
    if catalog_path.is_file():
        assert ex._catalog_max_leverage(BTC) == 100.0
        assert res[BTC]["max_leverage"] == 100.0 and res[ETH]["max_leverage"] == 100.0
        assert res[SOL]["max_leverage"] == expected_catalog_sol
    else:
        assert res[BTC]["max_leverage"] is None
    # 带 meta 的 symbols → meta 优先
    ex2, _tr2 = make_okx(tmp_path, table_handler(table), symbols=_enriched_symbols())
    res2 = ex2.get_leverages([BTC, ETH])
    assert res2[BTC]["max_leverage"] == 100.0 and res2[ETH]["max_leverage"] == 50.0
    # 适配器返回的 max_leverage 优先于 meta/catalog
    table3 = {BTC: [("long", 5), ("short", 5)]}
    ex3, _tr3 = make_okx(tmp_path, lambda call: {"code": "0", "msg": "", "data": [{"instId": BTC, "mgnMode": "cross", "posSide": "long", "lever": "5", "maxLever": "88"}, {"instId": BTC, "mgnMode": "cross", "posSide": "short", "lever": "5"}]}, symbols=_enriched_symbols())
    r3 = ex3.get_leverages([BTC])
    assert r3[BTC]["max_leverage"] == 100.0  # adapter 不返回 max_leverage 字段 → meta
    # register_symbols 补充 max_leverage 后强制刷新生效
    ex.register_symbols([{"symbol": BTC, "max_leverage": 77.0}])
    r4 = ex.get_leverages([BTC], force=True)
    assert r4[BTC]["max_leverage"] == 77.0


def test_get_leverages_non_swap_and_unknown_symbols_are_not_requested(tmp_path):
    symbols = list(SYMBOLS) + [
        {"symbol": "BTC-USDT", "inst_type": "SPOT", "tradable": False},
        {"symbol": "ETH-USD_UM_XPERP-310905", "inst_type": "FUTURES", "tradable": False},
    ]
    table = {s: [("long", 3), ("short", 3)] for s in SYMBOL_IDS}
    ex, tr = make_okx(tmp_path, table_handler(table), symbols=symbols)
    res = ex.get_leverages(["BTC-USDT-SWAP", "BTC-USDT", "ETH-USD_UM_XPERP-310905", "NOPE-USDT-SWAP"])
    assert list(res.keys()) == [BTC]
    assert len(tr.calls) == 1 and tr.calls[0]["params"]["instId"] == BTC
    assert ex.last_leverage_errors == []
    # 默认 symbols 只请求 SWAP（SPOT/FUTURES 被跳过）
    res_all = ex.get_leverages()
    assert list(res_all.keys()) == SYMBOL_IDS
    assert all(c["params"]["instId"].endswith("-SWAP") for c in tr.calls)


def test_get_leverages_errors_and_health_do_not_leak_credentials(tmp_path):
    records = []

    class Logger:
        def log(self, category, message, data=None, level="INFO"):
            records.append((category, message, data or {}, level))

    auth_fail = {"code": "50113", "msg": "Invalid Sign", "data": []}
    ex, tr = make_okx(tmp_path, lambda call: auth_fail, logger=Logger())
    with pytest.raises(ExchangeAuthError) as ei:
        ex.get_leverages([BTC])
    assert ei.value.code == "EXCHANGE_AUTH_ERROR" and ei.value.details["okx_code"] == "50113"
    blob = str(ei.value) + json.dumps(ei.value.details, ensure_ascii=False, default=str)
    blob += json.dumps(records, ensure_ascii=False, default=str)
    blob += json.dumps(ex.health(), ensure_ascii=False, default=str)
    for secret in (LEV_KEY, LEV_SECRET, LEV_PASS):
        assert secret not in blob
    assert "OK-ACCESS-SIGN" not in blob and "OK-ACCESS-KEY" not in blob
    assert ex.last_leverage_errors and ex.last_leverage_errors[0]["symbol"] == BTC
    h = ex.health()
    assert h["leverages_cached"] == 0 and h["leverage_errors"] == 1
    assert h["credentials"]["present"] is True
    # 错误对象仍保留 okx_code/okx_msg 便于排查
    assert "Invalid Sign" in ei.value.message


# ===========================================================================
# 2. LiveEngine：leverage_map / 风控 / 手数 / 快照 / Paper 旧行为
# ===========================================================================
SYM = BTC
NOW = 1_790_000_000_000


def _meta(sym=SYM, **over):
    base = {
        "symbol": sym, "display": "BTC/USDT", "base": "BTC", "quote": "USDT", "name": "BTC 永续",
        "inst_type": "SWAP", "contract_size": 1.0, "contract_ccy": "BTC", "price_precision": 2,
        "tick_size": 0.01, "lot_step": 0.01, "min_lots": 0.01, "max_lots": 1000.0,
        "reference_price": 100.0, "volatility": 0.002, "base_volume": 1000.0, "tradable": True,
        "max_leverage": 100.0, "color": "#F0B969", "simulated": False,
    }
    base.update(over)
    return base


def _risk_cfg(**overrides):
    cfg = {
        "max_order_notional": 1_000_000.0,
        "max_position_notional": 1_000_000.0,
        "max_drawdown_pct": 90.0,
        "stop_loss_enabled": False,
        "stop_loss_pct": 2.0,
        "take_profit_enabled": False,
        "take_profit_pct": 3.0,
        "circuit_breaker_enabled": True,
        "max_consecutive_losses": 99,
        "max_orders_per_minute": 1000,
        "max_price_deviation_pct": 50.0,
        "min_order_notional": 5.0,
        "breaker_cooldown_seconds": 300,
        "leverage": 5.0,
    }
    cfg.update(overrides)
    return cfg


def _live_cfg():
    return {
        "paper": {"initial_balance": 100000.0, "leverage": 5.0, "taker_fee_rate": 0.0005, "maker_fee_rate": 0.0002, "time_scale": 0.0, "tick_interval_ms": 500},
        "strategy": {"auto_trading_default": False, "poll_interval_ms": 500, "signal_order_lots": 1.0, "log_factors_every_bar": False, "allow_reversal": True},
    }


class FakeLeverageAdapter:
    """内存假 OKX（hedge/long_short），支持 get_leverages；仅实现引擎用到的方法。"""

    adapter_id = "okx"
    display_name = "OKX 杠杆 Fake"
    environment = "demo"
    is_simulated = False
    is_real_money = False
    supports_websocket = False

    def __init__(self, price=100.0, leverages=None, available=90000.0):
        self.price = float(price)
        self.pos_mode = "long_short"
        self.account_pos_mode = "long_short_mode"
        self.td_mode = "cross"
        self.leverages = copy.deepcopy(
            leverages
            if leverages is not None
            else {SYM: {"symbol": SYM, "long": 7.0, "short": 4.0, "net": None, "leverage": 7.0, "mgn_mode": "cross", "source": "okx_account"}}
        )
        self.leverage_calls = []
        self.leverage_error = None
        self.set_calls = []
        self.set_error = None
        self.positions = []
        self.requests = []
        self.orders = []
        self.open_orders = []
        self.recent_orders = []
        self.balance = 100000.0
        self.equity = 100000.0
        self.available = float(available)
        self.tickers = {
            SYM: {
                "symbol": SYM, "price": self.price, "bid": self.price, "ask": self.price,
                "change_pct_24h": 0.0, "high_24h": self.price, "low_24h": self.price,
                "volume_24h": 1000.0, "ts": NOW, "simulated": False,
            }
        }
        self._seq = 0
        self._connected = False

    # ---- 生命周期 / 账户
    def is_connected(self):
        return bool(self._connected)

    def connect(self):
        self._connected = True

    def disconnect(self):
        self._connected = False

    def server_time_ms(self):
        return NOW

    def register_symbols(self, rows):
        return {"added": [], "updated": [], "count": 1}

    def get_leverages(self, symbols=None, *, force=False):
        self.leverage_calls.append({"symbols": list(symbols or []), "force": bool(force)})
        if self.leverage_error is not None:
            raise self.leverage_error
        want = list(symbols or self.leverages.keys())
        return {s: copy.deepcopy(self.leverages[s]) for s in want if s in self.leverages}

    def set_leverage(self, symbol, leverage, *, mgn_mode=None):
        self.set_calls.append({"symbol": symbol, "leverage": leverage, "mgn_mode": mgn_mode})
        if self.set_error is not None:
            raise self.set_error
        lev = float(leverage)
        row = self.leverages.setdefault(symbol, {"symbol": symbol})
        row.update(
            {
                "long": lev, "short": lev, "leverage": lev,
                "mgn_mode": mgn_mode or "cross", "source": "okx_account", "updated_at_ms": NOW,
            }
        )
        return {
            "ok": True, "symbol": symbol, "long": lev, "short": lev, "net": row.get("net"),
            "leverage": lev, "max_leverage": row.get("max_leverage"), "mgn_mode": mgn_mode or "cross",
            "source": "okx_account", "updated_at_ms": NOW,
        }

    def get_tickers(self, symbols=None):
        return {SYM: dict(self.tickers[SYM])}

    def get_ticker(self, symbol):
        return dict(self.tickers[symbol])

    def get_klines(self, symbol, timeframe, limit=300):
        return []

    def get_orderbook(self, symbol, depth=10):
        return {"symbol": symbol, "asks": [], "bids": [], "ts": NOW, "simulated": False}

    def get_recent_trades(self, symbol, limit=50):
        return []

    def get_balance(self):
        return {
            "balance": self.balance, "equity": self.equity, "available": self.available,
            "margin_used": 0.0, "unrealized_pnl": 0.0, "currency": "USDT", "leverage": 1.0, "simulated": False,
        }

    def get_positions(self):
        return [copy.deepcopy(p) for p in self.positions]

    def get_open_orders(self, symbol=None):
        return list(self.open_orders)

    def get_recent_orders(self, limit=50, symbol=None):
        return list(self.recent_orders)

    def get_order(self, order_id, symbol=None):
        raise ExchangeError("not found", code="ORDER_NOT_FOUND")

    def cancel_order(self, order_id, symbol=None):
        raise ExchangeError("not found", code="ORDER_NOT_FOUND")

    # ---- 内部
    def _row(self, side):
        for p in self.positions:
            if p["symbol"] == SYM and p["side"] == side:
                return p
        return None

    def _mk_row(self, side, qty, price):
        return {
            "symbol": SYM, "side": side, "qty": round(qty, 10), "lots": round(qty, 10),
            "entry_price": price, "mark_price": price, "unrealized_pnl": 0.0, "unrealized_pnl_pct": 0.0,
            "leverage": 5.0, "margin": price * qty / 5.0, "opened_at": NOW, "liquidation_price": None,
            "simulated": False, "contract_size": 1.0,
        }

    def _order(self, request, qty, price, pos_side):
        self._seq += 1
        return {
            "id": "ord_%d" % self._seq, "client_order_id": request.get("client_order_id"),
            "symbol": SYM, "side": request.get("side"), "order_type": request.get("order_type", "market"),
            "qty": round(qty, 10), "lots": round(qty, 10), "price": request.get("price"),
            "filled_qty": round(qty, 10), "avg_price": price, "fee": 0.0, "status": "filled",
            "reduce_only": bool(request.get("reduce_only")), "position_side": pos_side,
            "source": request.get("source", "manual"), "reason": request.get("reason", ""),
            "created_at": NOW, "updated_at": NOW, "simulated": False,
        }

    def place_order(self, request):
        req = dict(request)
        self.requests.append(req)
        side = str(req.get("side") or "").lower()
        qty = float(req.get("qty") or 0.0)
        if qty <= 0:
            raise ExchangeError("qty 必须为正", code="INVALID_QUANTITY")
        price = float(req.get("price") or self.tickers[SYM]["price"])
        reduce_only = bool(req.get("reduce_only"))
        pos_side = req.get("position_side")
        if reduce_only:
            target = str(pos_side or "")
            row = self._row(target)
            if row is None:
                raise ExchangeError("当前没有可平持仓", code="NO_POSITION")
            qty = min(qty, float(row["qty"]))
            row["qty"] = round(float(row["qty"]) - qty, 10)
            row["lots"] = row["qty"]
            if row["qty"] <= 1e-9:
                self.positions.remove(row)
            order = self._order(req, qty, price, target)
        else:
            target = str(pos_side or ("long" if side == "buy" else "short"))
            row = self._row(target)
            if row is None:
                self.positions.append(self._mk_row(target, qty, price))
            else:
                new_qty = round(float(row["qty"]) + qty, 10)
                row["entry_price"] = round((float(row["entry_price"]) * float(row["qty"]) + price * qty) / new_qty, 8)
                row["qty"] = new_qty
                row["lots"] = new_qty
            order = self._order(req, qty, price, target)
        self.orders.append(order)
        self.recent_orders.insert(0, order)
        return dict(order)


def make_engine(adapter, *, symbols=None, risk_overrides=None, auto=False, logger=None):
    symbols = symbols if symbols is not None else [_meta()]
    engine = LiveEngine(
        adapter=adapter,
        symbols=symbols,
        live_config=_live_cfg(),
        risk_config=_risk_cfg(**(risk_overrides or {})),
        factor_engine=None,
        repository=None,
        logger=logger,
        scheme_id="lev_test",
        scheme={"id": "lev_test", "name": "Lev Test", "symbols": [row["symbol"] for row in symbols], "timeframe": "5m"},
    )
    engine._started = True
    engine._stop_event.clear()
    engine.armed = True
    engine.auto_trading = bool(auto)
    engine.account = adapter.get_balance()
    engine.tickers = {SYM: adapter.get_ticker(SYM)}
    engine.risk.start(100000.0)
    return engine


def spy_risk(engine):
    calls = []
    orig = engine.risk.check_order

    def wrapped(request, **kwargs):
        calls.append(
            {
                "request": copy.deepcopy(request),
                "leverage": kwargs.get("leverage"),
                "available": kwargs.get("available"),
                "position_qty": kwargs.get("position_qty"),
                "mark_price": kwargs.get("mark_price"),
            }
        )
        return orig(request, **kwargs)

    engine.risk.check_order = wrapped
    return calls


def rec(flags):
    f = {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False}
    f.update(flags)
    return {"symbol": SYM, "flags": f, "action": "HOLD", "time": NOW, "price": 100.0, "reasons": ["test"], "values": {}}


def open_leg(engine, action, lots=1.0):
    return engine.manual_order({"symbol": SYM, "action": action, "order_type": "market", "lots": lots, "confirm": True})


def _leverages(long_v=7.0, short_v=4.0, leverage=None, **over):
    row = {
        "symbol": SYM, "long": long_v, "short": short_v, "net": None,
        "leverage": (leverage if leverage is not None else max(long_v, short_v)),
        "mgn_mode": "cross", "source": "okx_account", "updated_at_ms": NOW,
    }
    row.update(over)
    return {SYM: row}


# --------------------------------------------------------------------- start / TTL / force / 失败
def test_engine_start_loads_leverage_map_and_snapshot_fields():
    ad = FakeLeverageAdapter(leverages=_leverages(7.0, 4.0))
    engine = LiveEngine(
        adapter=ad,
        symbols=[_meta()],
        live_config=_live_cfg(),
        risk_config=_risk_cfg(),
        logger=None,
        scheme_id="lev_test",
        scheme={"id": "lev_test", "name": "Lev Test", "symbols": [SYM], "timeframe": "5m"},
    )
    engine.start()
    try:
        # start() 里 connect 后/初始缓存阶段 force 拉一次
        assert ad.leverage_calls and ad.leverage_calls[0] == {"symbols": [SYM], "force": True}
        assert set(engine.leverage_map.keys()) == {SYM}
        row = engine.leverage_map[SYM]
        assert row["long"] == 7.0 and row["short"] == 4.0 and row["leverage"] == 7.0
        # adapter 未给 max_leverage → engine 从 symbol_map meta 补 100
        assert row["max_leverage"] == 100.0
        assert row["mgn_mode"] == "cross" and row["source"] == "okx_account"
        assert row["updated_at_ms"] == NOW
        assert engine.leverage_updated_at_ms > 0
        assert engine._leverage_for(SYM, "long") == 7.0
        assert engine._leverage_for(SYM, "short") == 4.0
        assert engine._leverage_for(SYM) == 7.0
        assert engine._leverage_for("UNKNOWN-USDT-SWAP", "long") == 5.0  # 回退 paper leverage

        snap = engine.snapshot()
        # 旧字段不变
        assert snap["mode"] == "live" and snap["live"]["armed"] is False and snap["live"]["auto_trading"] is False
        assert snap["live"]["leverage_map"][SYM]["long"] == 7.0 and snap["live"]["leverage_map"][SYM]["short"] == 4.0
        assert snap["live"]["leverage_updated_at_ms"] == engine.leverage_updated_at_ms
        # 深拷贝：改快照不影响引擎内部
        snap["live"]["leverage_map"][SYM]["long"] = 999.0
        assert engine.leverage_map[SYM]["long"] == 7.0
        # live_state 形状保持不变（API/既有调用方仍按 {armed, auto_trading} 读取）
        assert engine.live_state() == {"armed": False, "auto_trading": False}
        # 启动后的 TTL 内，市场线程/显式非 force 刷新不会立刻再打接口
        n = len(ad.leverage_calls)
        time.sleep(0.05)
        engine._refresh_leverages()
        assert len(ad.leverage_calls) == n
    finally:
        engine.stop()
        assert engine.is_connected() is False


def test_engine_refresh_leverages_ttl_force_failure_keeps_old_and_snapshot_legacy():
    ad = FakeLeverageAdapter(leverages=_leverages(7.0, 4.0))
    engine = make_engine(ad)
    # 未刷新前：map 空、回退 paper 5x、live 旧形状
    assert engine.leverage_map == {} and engine.leverage_updated_at_ms == 0
    assert engine._leverage_for(SYM, "long") == 5.0 and engine._leverage_for(SYM, "short") == 5.0
    assert engine.snapshot()["live"] == {"armed": True, "auto_trading": False}
    assert engine.live_state() == {"armed": True, "auto_trading": False}

    calls = spy_risk(engine)
    assert engine._refresh_leverages(force=True) is True
    assert ad.leverage_calls[-1] == {"symbols": [SYM], "force": True}
    assert engine.leverage_map[SYM]["long"] == 7.0 and engine.leverage_map[SYM]["short"] == 4.0
    assert engine.leverage_map[SYM]["max_leverage"] == 100.0
    ts1 = engine.leverage_updated_at_ms
    assert ts1 > 0

    # TTL 内非 force：不请求、不更新时间
    n = len(ad.leverage_calls)
    assert engine._refresh_leverages() is False and len(ad.leverage_calls) == n
    assert engine.leverage_updated_at_ms == ts1

    # TTL 过期：非 force 刷新，数据更新
    engine._leverage_loaded_at = time.time() - 100.0
    ad.leverages[SYM]["long"] = 9.0
    ad.leverages[SYM]["leverage"] = 9.0
    assert engine._refresh_leverages() is True
    assert len(ad.leverage_calls) == n + 1 and ad.leverage_calls[-1]["force"] is False
    assert engine.leverage_map[SYM]["long"] == 9.0 and engine.leverage_map[SYM]["leverage"] == 9.0

    # 失败（网络/接口异常）：不抛、保留旧 map 与旧时间戳
    old_map = copy.deepcopy(engine.leverage_map)
    old_ts = engine.leverage_updated_at_ms
    ad.leverage_error = ExchangeConnectionError("OKX 杠杆接口超时")
    engine._leverage_loaded_at = time.time() - 100.0
    n = len(ad.leverage_calls)
    assert engine._refresh_leverages() is False
    assert len(ad.leverage_calls) == n + 1
    assert engine.leverage_map == old_map and engine.leverage_updated_at_ms == old_ts
    assert engine._leverage_for(SYM, "long") == 9.0
    # 失败后的 TTL 内不反复重试
    assert engine._refresh_leverages() is False and len(ad.leverage_calls) == n + 1

    # 恢复：force 生效
    ad.leverage_error = None
    ad.leverages[SYM]["long"] = 6.0
    ad.leverages[SYM]["short"] = 6.0
    ad.leverages[SYM]["leverage"] = 6.0
    assert engine._refresh_leverages(force=True) is True
    assert engine.leverage_map[SYM]["long"] == 6.0 and engine.leverage_map[SYM]["short"] == 6.0
    assert engine.leverage_updated_at_ms >= old_ts
    assert engine.snapshot()["live"]["leverage_map"][SYM]["leverage"] == 6.0

    # 适配器返回空（全部失败但未抛）→ 保留旧值，不抛
    ad.leverages = {}
    engine._leverage_loaded_at = time.time() - 100.0
    old_map = copy.deepcopy(engine.leverage_map)
    old_ts = engine.leverage_updated_at_ms
    assert engine._refresh_leverages() is False
    assert engine.leverage_map == old_map and engine.leverage_updated_at_ms == old_ts

    # 适配器返回值里的 max_leverage 优先于 meta（50 < meta 100）
    ad.leverages = {SYM: {"symbol": SYM, "long": 6.0, "short": 4.0, "net": None, "leverage": 6.0, "max_leverage": 50.0}}
    assert engine._refresh_leverages(force=True) is True
    assert engine.leverage_map[SYM]["max_leverage"] == 50.0
    assert calls == []  # 本测试只做刷新，未下单


def test_leverage_for_edge_values_and_fallbacks():
    ad = FakeLeverageAdapter()
    engine = make_engine(ad)
    engine.leverage_map = {
        "ONLY_LONG": {"long": 7.0, "short": None, "net": None, "leverage": 7.0},
        "ONLY_SHORT": {"long": None, "short": 4.0, "net": None, "leverage": 4.0},
        "NET_ONLY": {"long": None, "short": None, "net": 3.0, "leverage": 3.0},
        "BROKEN": {"long": 0, "short": -1, "net": None, "leverage": 0},
        "NO_LEV": {"long": 5.0, "short": 2.0},
    }
    assert engine._leverage_for("ONLY_LONG", "long") == 7.0
    assert engine._leverage_for("ONLY_LONG", "short") == 7.0  # 该方向缺失 → 综合 leverage
    assert engine._leverage_for("ONLY_LONG", "buy") == 7.0 and engine._leverage_for("ONLY_LONG", "sell") == 7.0
    assert engine._leverage_for("ONLY_LONG") == 7.0
    assert engine._leverage_for("ONLY_SHORT", "short") == 4.0
    assert engine._leverage_for("ONLY_SHORT", "long") == 4.0
    assert engine._leverage_for("NET_ONLY", "long") == 3.0
    assert engine._leverage_for("BROKEN", "long") == 5.0  # 无效 → 回退 paper leverage
    assert engine._leverage_for("NO_LEV", "long") == 5.0  # 无综合 leverage → 该方向
    assert engine._leverage_for("NO_LEV", "short") == 2.0
    assert engine._leverage_for("UNKNOWN", "long") == 5.0
    assert engine._leverage_for("", "long") == 5.0


# --------------------------------------------------------------------- manual_order 杠杆/保证金
def test_manual_open_long_uses_long_leverage_for_margin_risk():
    ad = FakeLeverageAdapter(available=20.0)
    engine = make_engine(ad)
    assert engine._refresh_leverages(force=True) is True
    calls = spy_risk(engine)
    r = open_leg(engine, "open_long", 1.0)
    assert r["order"]["status"] == "filled" and r["order"]["position_side"] == "long"
    assert ad.requests[-1]["leverage"] == 7.0
    assert calls[-1]["leverage"] == 7.0 and calls[-1]["available"] == 20.0
    # 名义 100 / 7x = 14.29 ≤ 20 可过；若误用 4x（25 > 20）会被拒 → 通过即证明用了 long=7
    assert calls[-1]["request"]["leverage"] == 7.0

    # 同一 available=20：开空用 short=4 → 100/4=25 > 20 → 风控保证金不足（拒绝，不下单）
    n_req = len(ad.requests)
    with pytest.raises(LiveError) as ei:
        open_leg(engine, "open_short", 1.0)
    assert ei.value.code == "RISK_INSUFFICIENT_MARGIN"
    assert calls[-1]["leverage"] == 4.0
    assert (ei.value.details or {}).get("leverage") == 4.0
    assert len(ad.requests) == n_req  # 未到达适配器
    assert [p["side"] for p in engine.positions] == ["long"]


def test_manual_open_short_uses_short_leverage_and_close_keeps_side_leverage():
    ad = FakeLeverageAdapter(available=30.0)
    engine = make_engine(ad)
    assert engine._refresh_leverages(force=True) is True
    calls = spy_risk(engine)
    # 开空：名义 100 / short=4 → 25 ≤ 30 可过（若误用 long=7 → 14.29 也会过，故用 spy 断言 4）
    r = open_leg(engine, "open_short", 1.0)
    assert r["order"]["status"] == "filled" and r["order"]["position_side"] == "short"
    assert ad.requests[-1]["side"] == "sell" and ad.requests[-1]["leverage"] == 4.0
    assert calls[-1]["leverage"] == 4.0

    # 平空：reduce_only 不需保证金，但 req leverage 仍取目标腿 short=4
    r2 = open_leg(engine, "close_short", 1.0)
    assert r2["order"]["reduce_only"] is True and r2["order"]["position_side"] == "short"
    assert ad.requests[-1]["leverage"] == 4.0 and calls[-1]["leverage"] == 4.0
    assert ad.positions == []

    # 开多 → 平多：使用 long=7
    open_leg(engine, "open_long", 1.0)
    assert ad.requests[-1]["leverage"] == 7.0 and calls[-1]["leverage"] == 7.0
    close = open_leg(engine, "close_long", 1.0)
    assert close["order"]["reduce_only"] is True and close["order"]["position_side"] == "long"
    assert ad.requests[-1]["leverage"] == 7.0 and calls[-1]["leverage"] == 7.0


# --------------------------------------------------------------------- 策略手数 / 平仓 / 保护
def test_strategy_sizing_and_orders_use_per_side_leverage():
    ad = FakeLeverageAdapter(available=5.0)
    engine = make_engine(ad, auto=True)
    assert engine._refresh_leverages(force=True) is True
    calls = spy_risk(engine)

    # 可用 5 USDT、mark 100、cs=1、step=0.01：
    #   long 7x → 5*7*0.998/100 = 0.3493 → 0.34 手；
    #   short 4x → 5*4*0.998/100 = 0.1996 → 0.19 手。
    engine._execute_signal(SYM, rec({"long_entry": True}), {})
    req_long = ad.requests[-1]
    assert req_long["side"] == "buy" and req_long["position_side"] == "long" and req_long["reduce_only"] is False
    assert req_long["qty"] == pytest.approx(0.34, abs=1e-9)
    assert req_long["leverage"] == 7.0 and calls[-1]["leverage"] == 7.0
    assert calls[-1]["request"]["leverage"] == 7.0

    engine._execute_signal(SYM, rec({"short_entry": True}), {})
    req_short = ad.requests[-1]
    assert req_short["side"] == "sell" and req_short["position_side"] == "short" and req_short["reduce_only"] is False
    assert req_short["qty"] == pytest.approx(0.19, abs=1e-9)
    assert req_short["qty"] < req_long["qty"], "4x 的可用保证金手数应少于 7x"
    assert req_short["leverage"] == 4.0 and calls[-1]["leverage"] == 4.0

    # 策略平仓：long_exit → req leverage 7；short_exit → 4
    engine._execute_signal(SYM, rec({"long_exit": True}), {})
    close_long = ad.requests[-1]
    assert close_long["reduce_only"] is True and close_long["position_side"] == "long"
    assert close_long["leverage"] == 7.0 and calls[-1]["leverage"] == 7.0
    engine._execute_signal(SYM, rec({"short_exit": True}), {})
    close_short = ad.requests[-1]
    assert close_short["reduce_only"] is True and close_short["position_side"] == "short"
    assert close_short["leverage"] == 4.0 and calls[-1]["leverage"] == 4.0
    assert ad.positions == []


def test_protective_close_uses_side_leverage():
    ad = FakeLeverageAdapter(available=100000.0)
    engine = make_engine(ad, risk_overrides={"stop_loss_enabled": True, "stop_loss_pct": 2.0, "take_profit_enabled": False})
    assert engine._refresh_leverages(force=True) is True
    calls = spy_risk(engine)
    open_leg(engine, "open_long", 1.0)
    open_leg(engine, "open_short", 1.0)
    assert sorted(p["side"] for p in ad.positions) == ["long", "short"]

    # mark 97：多腿 -3% 触发止损；空腿不触发
    engine.tickers[SYM]["price"] = 97.0
    ad.tickers[SYM]["price"] = 97.0
    calls_before = len(calls)
    engine._protective_cycle()
    assert len(calls) == calls_before + 1
    assert ad.requests[-1]["reduce_only"] is True and ad.requests[-1]["position_side"] == "long"
    assert ad.requests[-1]["leverage"] == 7.0 and calls[-1]["leverage"] == 7.0
    assert [p["side"] for p in ad.positions] == ["short"]

    # mark 104：空腿 +4% 触发止损 → short=4
    engine.tickers[SYM]["price"] = 104.0
    ad.tickers[SYM]["price"] = 104.0
    calls_before = len(calls)
    engine._protective_cycle()
    assert len(calls) == calls_before + 1
    assert ad.requests[-1]["reduce_only"] is True and ad.requests[-1]["position_side"] == "short"
    assert ad.requests[-1]["leverage"] == 4.0 and calls[-1]["leverage"] == 4.0
    assert ad.positions == []


# --------------------------------------------------------------------- Paper 旧行为不变
def test_paper_old_behavior_unchanged_no_leverage_map():
    cfg = {
        "initial_balance": 100000.0, "leverage": 5.0, "taker_fee_rate": 0.0005, "maker_fee_rate": 0.0002,
        "time_scale": 0.0, "tick_interval_ms": 500, "slippage_bps": 0.8, "target_spread_bps": 1.6, "seed": 20261224,
    }
    symbols = [_meta(max_leverage=None)]
    paper = PaperExchange(cfg, symbols)
    assert not hasattr(paper, "get_leverages")
    engine = LiveEngine(
        adapter=paper,
        symbols=symbols,
        live_config=_live_cfg(),
        risk_config=_risk_cfg(),
        logger=None,
        scheme_id="lev_test",
        scheme={"id": "lev_test", "name": "Lev Test", "symbols": [SYM], "timeframe": "5m"},
    )
    engine.start()
    try:
        assert engine.leverage_map == {} and engine.leverage_updated_at_ms == 0
        assert engine._leverage_for(SYM, "long") == 5.0
        assert engine._leverage_for(SYM, "short") == 5.0
        assert engine._leverage_for("UNKNOWN-USDT-SWAP", "long") == 5.0
        assert engine._refresh_leverages(force=True) is False  # 无 get_leverages → no-op
        # live 旧形状：没有 leverage_map / leverage_updated_at_ms
        snap = engine.snapshot()
        assert snap["live"] == {"armed": False, "auto_trading": False}
        assert engine.live_state() == {"armed": False, "auto_trading": False}

        engine.set_armed(True)
        calls = spy_risk(engine)
        r = open_leg(engine, "open_long", 1.0)
        assert r["order"]["status"] == "filled"
        assert calls[-1]["leverage"] == 5.0  # 与改动前一致：paper leverage
        assert r["snapshot"]["live"]["armed"] is True and r["snapshot"]["live"]["auto_trading"] is False
        assert "leverage_map" not in r["snapshot"]["live"]
        assert r["snapshot"]["positions"] and r["snapshot"]["positions"][0]["side"] == "long"
        # Paper 不支持逐标的改杠杆：固定 live.paper.leverage=5×，不修改任何状态
        with pytest.raises(LiveError) as ei:
            engine.set_symbol_leverage({"symbol": SYM, "leverage": 3})
        assert ei.value.code == "LEVERAGE_NOT_SUPPORTED" and ei.value.status == 400
        assert "Paper 模拟盘杠杆由配置 live.paper.leverage 决定" in ei.value.message
        assert "5×" in ei.value.message and "仅 OKX 账户支持切换杠杆" in ei.value.message
        assert engine.leverage_map == {} and engine.leverage_updated_at_ms == 0
    finally:
        engine.stop()


# ===========================================================================
# 3. set_leverage（OKX adapter，v4.1）
# ===========================================================================
def _set_bodies(tr):
    return [json.loads(c["body"]) for c in tr.calls if c["path"] == "/api/v5/account/set-leverage"]


def test_set_leverage_cross_long_short_single_request_payload_and_cache(tmp_path):
    table = {BTC: [("long", 5), ("short", 5)]}
    set_resp = {"code": "0", "msg": "", "data": [{"instId": BTC, "lever": "7", "mgnMode": "cross"}]}
    ex, tr = make_okx(tmp_path, set_route_handler(table, set_resp), symbols=_enriched_symbols(), pos_mode="long_short")
    assert ex.pos_mode == "long_short"
    out = ex.set_leverage(BTC, 7)
    posts = [c for c in tr.calls if c["path"] == "/api/v5/account/set-leverage"]
    assert len(posts) == 1  # cross + long_short：合约层面多空同时生效，只发一次、无 posSide
    call = posts[0]
    assert call["method"] == "POST" and call["query"] == ""
    assert call["url"] == "https://openapi.okx.com/api/v5/account/set-leverage"
    assert json.loads(call["body"]) == {"instId": BTC, "lever": "7", "mgnMode": "cross"}
    assert call["body"] == '{"instId":"BTC-USDT-SWAP","lever":"7","mgnMode":"cross"}'
    for forbidden in ("posSide", "tdMode", "reduceOnly", "pos_side"):
        assert forbidden not in call["body"]
    h = call["headers"]
    assert h["OK-ACCESS-KEY"] == LEV_KEY and h["OK-ACCESS-PASSPHRASE"] == LEV_PASS
    assert h["OK-ACCESS-TIMESTAMP"] == build_iso_timestamp(NOW_MS)
    assert h["OK-ACCESS-SIGN"] == build_sign(build_iso_timestamp(NOW_MS), "POST", "/api/v5/account/set-leverage", call["body"], LEV_SECRET)
    assert h["x-simulated-trading"] == "1" and h["Content-Type"] == "application/json"
    assert out["ok"] is True and out["symbol"] == BTC and out["leverage"] == 7.0
    assert out["long"] == 7.0 and out["short"] == 7.0 and out["net"] is None
    assert out["max_leverage"] == 100.0 and out["mgn_mode"] == "cross" and out["source"] == "okx_account"
    assert out["updated_at_ms"] == NOW_MS
    # 缓存已同步；get_leverages(force=False) 直接命中缓存反映新值（不需要再 GET）
    cached = ex._leverages_cache[BTC]
    assert cached["long"] == 7.0 and cached["short"] == 7.0 and cached["leverage"] == 7.0
    assert cached["mgn_mode"] == "cross" and cached["updated_at_ms"] == NOW_MS
    assert ex._leverages_at_ms == NOW_MS
    gets_before = len([c for c in tr.calls if c["path"] == "/api/v5/account/leverage-info"])
    fresh = ex.get_leverages([BTC])
    assert fresh[BTC]["leverage"] == 7.0 and fresh[BTC]["long"] == 7.0 and fresh[BTC]["short"] == 7.0
    assert gets_before == 0 and len([c for c in tr.calls if c["path"] == "/api/v5/account/leverage-info"]) == 0
    # 再次设置：数字字符串 "5" 可接受；body lever 归一化为整数字符串；旧缓存被覆盖
    out2 = ex.set_leverage(BTC, "5")
    assert out2["leverage"] == 5.0 and out2["long"] == 5.0 and out2["short"] == 5.0
    assert _set_bodies(tr)[-1] == {"instId": BTC, "lever": "5", "mgnMode": "cross"}
    assert ex.get_leverages([BTC])[BTC]["leverage"] == 5.0
    assert ex.last_leverage_errors == []
    # 设置成功后 force 刷新（GET 返回旧 5）以交易所返回为准；这里仅验证缓存可被重新拉取
    ex.get_leverages([BTC], force=True)
    assert len([c for c in tr.calls if c["path"] == "/api/v5/account/leverage-info"]) == 1


def test_set_leverage_net_mode_single_request_and_updates_net(tmp_path):
    table = {BTC: [("net", 2)]}
    ex, tr = make_okx(tmp_path, set_route_handler(table, {"code": "0", "msg": "", "data": []}), symbols=_enriched_symbols())
    ex.pos_mode = "net"
    assert ex.get_leverages([BTC])[BTC]["net"] == 2.0
    out = ex.set_leverage(BTC, 4)
    assert _set_bodies(tr) == [{"instId": BTC, "lever": "4", "mgnMode": "cross"}]
    assert out["leverage"] == 4.0 and out["long"] == 4.0 and out["short"] == 4.0 and out["net"] == 4.0
    cached = ex._leverages_cache[BTC]
    assert cached["net"] == 4.0 and cached["long"] == 4.0 and cached["short"] == 4.0 and cached["leverage"] == 4.0
    assert ex.get_leverages([BTC])[BTC]["net"] == 4.0
    # data 为空也算成功（任务：data 可能为空）
    assert out["ok"] is True and out["source"] == "okx_account"


def test_set_leverage_isolated_long_short_two_requests_and_net_single(tmp_path):
    table = {BTC: [("long", 5), ("short", 4)]}

    def set_fn(call):
        body = json.loads(call["body"])
        return {
            "code": "0", "msg": "",
            "data": [
                {"instId": BTC, "lever": body["lever"], "mgnMode": body["mgnMode"], "posSide": body.get("posSide", "net")}
            ],
        }

    ex, tr = make_okx(tmp_path, set_route_handler(table, set_fn), symbols=_enriched_symbols(), pos_mode="long_short")
    out = ex.set_leverage(BTC, 6, mgn_mode="isolated")
    assert _set_bodies(tr) == [
        {"instId": BTC, "lever": "6", "mgnMode": "isolated", "posSide": "long"},
        {"instId": BTC, "lever": "6", "mgnMode": "isolated", "posSide": "short"},
    ]
    assert out["ok"] is True and out["mgn_mode"] == "isolated"
    assert out["long"] == 6.0 and out["short"] == 6.0 and out["leverage"] == 6.0
    assert ex._leverages_cache[BTC]["mgn_mode"] == "isolated" and ex._leverages_cache[BTC]["leverage"] == 6.0

    # isolated + net 模式 → 单次、无 posSide
    ex2, tr2 = make_okx(tmp_path, set_route_handler(table, {"code": "0", "msg": "", "data": []}), symbols=_enriched_symbols())
    ex2.pos_mode = "net"
    out2 = ex2.set_leverage(BTC, 3, mgn_mode="isolated")
    assert _set_bodies(tr2) == [{"instId": BTC, "lever": "3", "mgnMode": "isolated"}]
    assert out2["mgn_mode"] == "isolated" and out2["net"] == 3.0
    # 非法 mgn_mode → 不发请求
    with pytest.raises(ExchangeError) as ei:
        ex2.set_leverage(BTC, 3, mgn_mode="cash")
    assert ei.value.code == "INVALID_MGN_MODE" and len(_set_bodies(tr2)) == 1


def test_set_leverage_invalid_values_do_not_send_requests(tmp_path):
    table = {BTC: [("long", 5), ("short", 5)], ETH: [("long", 3), ("short", 3)]}
    ex, tr = make_okx(tmp_path, set_route_handler(table, {"code": "0", "msg": "", "data": []}), symbols=_enriched_symbols())
    bad = [0, -1, 1.5, "abc", 101, 100.5, None, True, "", "5.5", float("nan"), float("inf"), 1e9]
    for val in bad:
        with pytest.raises(ExchangeError) as ei:
            ex.set_leverage(BTC, val)
        assert ei.value.code == "INVALID_LEVERAGE", (val, ei.value.code)
        assert ei.value.details["symbol"] == BTC and ei.value.details["max_leverage"] == 100.0
        assert "1..100" in ei.value.message
    # ETH meta max=50：51 非法；50 合法
    with pytest.raises(ExchangeError) as ei:
        ex.set_leverage(ETH, 51)
    assert ei.value.code == "INVALID_LEVERAGE" and ei.value.details["max_leverage"] == 50.0
    assert _set_bodies(tr) == []  # 以上全部未发请求
    # 边界值 1 / max 合法
    assert ex.set_leverage(BTC, 1)["leverage"] == 1.0
    assert ex.set_leverage(BTC, 100)["leverage"] == 100.0
    assert ex.set_leverage(ETH, 50)["leverage"] == 50.0
    assert [b["lever"] for b in _set_bodies(tr)] == ["1", "100", "50"]
    # core symbols（meta 无 max_leverage）→ 目录/默认 100：101 非法
    ex_core, tr_core = make_okx(tmp_path, set_route_handler(table, {"code": "0", "msg": "", "data": []}), symbols=SYMBOLS)
    with pytest.raises(ExchangeError) as ei:
        ex_core.set_leverage(BTC, 101)
    assert ei.value.code == "INVALID_LEVERAGE" and ei.value.details["max_leverage"] == 100.0
    assert _set_bodies(tr_core) == []
    assert ex_core.set_leverage(BTC, 100)["max_leverage"] == 100.0


def test_set_leverage_rejects_unknown_and_non_tradable_symbols(tmp_path):
    symbols = list(SYMBOLS) + [
        {"symbol": "BTC-USDT", "inst_type": "SPOT", "tradable": False},
        {"symbol": "X-USDT-SWAP", "inst_type": "SWAP", "tradable": False},
    ]
    ex, tr = make_okx(tmp_path, set_route_handler({}, {"code": "0", "msg": "", "data": []}), symbols=symbols)
    cases = [
        ("NOPE-USDT-SWAP", 5, "UNKNOWN_SYMBOL"),
        ("BTC-USDT", 5, "INVALID_SYMBOL"),
        ("X-USDT-SWAP", 5, "INSTRUMENT_NOT_TRADABLE"),
        ("", 5, "INVALID_SYMBOL"),
    ]
    for sym, lev, code in cases:
        with pytest.raises(ExchangeError) as ei:
            ex.set_leverage(sym, lev)
        assert ei.value.code == code, (sym, ei.value.code, code)
    assert tr.calls == []  # 未发任何请求（含 GET/POST）


def test_set_leverage_auth_and_error_mapping_no_secret_leak(tmp_path):
    table = {BTC: [("long", 5), ("short", 5)]}
    records = []

    class Logger:
        def log(self, category, message, data=None, level="INFO"):
            records.append((category, message, data or {}, level))

    state = {"resp": {"code": "0", "msg": "", "data": []}, "raise": None}

    def set_fn(call):
        if state["raise"] is not None:
            raise state["raise"]
        return state["resp"]

    ex, tr = make_okx(tmp_path, set_route_handler(table, set_fn), symbols=_enriched_symbols(), logger=Logger())
    ex.get_leverages([BTC])
    at0 = ex._leverages_at
    cache0 = copy.deepcopy(ex._leverages_cache)

    # 权限类：50113/50110/50111 → ExchangeAuthError；不重试；缓存/时间戳不变
    for code in ("50113", "50110", "50111"):
        state["resp"] = {"code": code, "msg": "Invalid Sign", "data": []}
        n_posts = len(_set_bodies(tr))
        with pytest.raises(ExchangeAuthError) as ei:
            ex.set_leverage(BTC, 7)
        assert ei.value.code == "EXCHANGE_AUTH_ERROR" and ei.value.details["okx_code"] == code
        assert len(_set_bodies(tr)) == n_posts + 1
        assert ex._leverages_cache == cache0 and ex._leverages_at == at0
    # data[0].sCode 非 0（顶层 code=0）→ 映射；不更新缓存
    state["resp"] = {"code": "0", "msg": "", "data": [{"instId": BTC, "sCode": "51000", "sMsg": "Parameter lever error"}]}
    with pytest.raises(ExchangeError) as ei:
        ex.set_leverage(BTC, 7)
    assert ei.value.code == "OKX_ERROR" and ei.value.details["okx_code"] == "51000"
    state["resp"] = {"code": "0", "msg": "", "data": [{"sCode": "51008", "sMsg": "Insufficient margin"}]}
    with pytest.raises(ExchangeError) as ei:
        ex.set_leverage(BTC, 7)
    assert ei.value.code == "INSUFFICIENT_MARGIN"
    # 顶层错误码
    state["resp"] = {"code": "50011", "msg": "Too Many Requests", "data": []}
    with pytest.raises(ExchangeRateLimitError):
        ex.set_leverage(BTC, 7)
    state["resp"] = {"code": "51000", "msg": "Parameter error", "data": []}
    with pytest.raises(ExchangeError) as ei:
        ex.set_leverage(BTC, 7)
    assert ei.value.code == "OKX_ERROR" and ei.value.details["okx_code"] == "51000"
    assert ex._leverages_cache == cache0 and ex._leverages_at == at0

    # 网络超时 → ExchangeConnectionError，不重试，缓存不变
    state["raise"] = socket.timeout("timed out")
    n_posts = len(_set_bodies(tr))
    with pytest.raises(ExchangeConnectionError) as ei:
        ex.set_leverage(BTC, 7)
    assert len(_set_bodies(tr)) == n_posts + 1
    assert ex._leverages_cache == cache0 and ex._leverages_at == at0
    blob = json.dumps([str(ei.value), ei.value.details, records, ex.health()], ensure_ascii=False, default=str)
    for secret in (LEV_KEY, LEV_SECRET, LEV_PASS):
        assert secret not in blob
    assert "OK-ACCESS-SIGN" not in blob and "OK-ACCESS-KEY" not in blob

    # data 非数组 → OKX_ERROR；缓存不变
    state["raise"] = None
    state["resp"] = {"code": "0", "msg": "", "data": {"weird": 1}}
    with pytest.raises(ExchangeError) as ei:
        ex.set_leverage(BTC, 7)
    assert ei.value.code == "OKX_ERROR" and "响应格式异常" in ei.value.message
    assert ex._leverages_cache == cache0
    assert ex._leverages_at == at0

    # 恢复成功：缓存更新、errors 清空
    state["resp"] = {"code": "0", "msg": "", "data": []}
    out = ex.set_leverage(BTC, 8)
    assert out["leverage"] == 8.0 and ex.get_leverages([BTC])[BTC]["leverage"] == 8.0
    assert ex.get_leverages([BTC])[BTC]["long"] == 8.0 and ex.get_leverages([BTC])[BTC]["short"] == 8.0
    assert ex.last_leverage_errors == []
    assert ex.health()["leverage_updated_at_ms"] == NOW_MS


def test_set_leverage_requires_credentials_before_network(tmp_path, monkeypatch):
    table = {BTC: [("long", 5), ("short", 5)]}
    ex, tr = make_okx(tmp_path, set_route_handler(table, {"code": "0", "msg": "", "data": []}), symbols=_enriched_symbols())
    for key in DEMO_ENV:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ExchangeAuthError) as ei:
        ex.set_leverage(BTC, 7)
    assert ei.value.code == "CREDENTIALS_MISSING"
    assert all(name in ei.value.message for name in DEMO_ENV)
    assert tr.calls == []  # 校验在联网前；未发任何请求
    # 非法 leverage 先于凭证校验（不发请求；错误为 INVALID_LEVERAGE，不泄漏凭证名以外的信息）
    with pytest.raises(ExchangeError) as ei2:
        ex.set_leverage(BTC, 0)
    assert ei2.value.code == "INVALID_LEVERAGE"
    assert tr.calls == []
    assert LEV_SECRET not in str(ei.value) and LEV_SECRET not in json.dumps(ei.value.details, ensure_ascii=False)


def test_set_leverage_isolated_second_request_failure_keeps_cache(tmp_path):
    table = {BTC: [("long", 5), ("short", 5)]}
    counter = {"n": 0}

    def set_fn(call):
        counter["n"] += 1
        if counter["n"] == 2:
            return {"code": "50011", "msg": "Too Many Requests", "data": []}
        return {"code": "0", "msg": "", "data": [{"instId": BTC, "lever": "7", "mgnMode": "isolated", "posSide": "long"}]}

    ex, tr = make_okx(tmp_path, set_route_handler(table, set_fn), symbols=_enriched_symbols(), pos_mode="long_short")
    ex.get_leverages([BTC])
    cache0 = copy.deepcopy(ex._leverages_cache)
    at0 = ex._leverages_at
    with pytest.raises(ExchangeRateLimitError):
        ex.set_leverage(BTC, 7, mgn_mode="isolated")
    assert len(_set_bodies(tr)) == 2  # long 成功、short 限频 → 整体失败
    assert ex._leverages_cache == cache0 and ex._leverages_at == at0  # 不写入半成品
    assert ex.get_leverages([BTC])[BTC]["leverage"] == 5.0


# ===========================================================================
# 4. set_symbol_leverage（LiveEngine，v4.1）
# ===========================================================================
def _capture_logger(records):
    class _Logger:
        def log(self, category, message, data=None, level="INFO"):
            records.append((category, message, data or {}, level))

    return _Logger()


def test_engine_set_symbol_leverage_success_updates_map_snapshot_and_logs():
    records = []
    ad = FakeLeverageAdapter(leverages=_leverages(7.0, 4.0))
    engine = make_engine(ad, logger=_capture_logger(records))
    assert engine._refresh_leverages(force=True) is True
    assert engine.leverage_map[SYM]["long"] == 7.0 and engine.leverage_map[SYM]["short"] == 4.0
    old_ts = engine.leverage_updated_at_ms
    out = engine.set_symbol_leverage({"symbol": SYM, "leverage": 5})
    assert ad.set_calls == [{"symbol": SYM, "leverage": 5, "mgn_mode": None}]  # 归一化为 int
    assert out["ok"] is True and out["symbol"] == SYM and out["leverage"] == 5.0
    assert out["long"] == 5.0 and out["short"] == 5.0
    assert out["max_leverage"] == 100.0 and out["mgn_mode"] == "cross"
    assert out["leverage_updated_at_ms"] > 0 and out["leverage_updated_at_ms"] >= old_ts
    entry = engine.leverage_map[SYM]
    assert entry["long"] == 5.0 and entry["short"] == 5.0 and entry["leverage"] == 5.0
    assert entry["max_leverage"] == 100.0 and entry["mgn_mode"] == "cross" and entry["source"] == "okx_account"
    assert out["leverage_map"] == entry and out["leverage_map"] is not entry  # 深拷贝
    assert engine.leverage_updated_at_ms == out["leverage_updated_at_ms"]
    assert engine._leverage_for(SYM, "long") == 5.0 and engine._leverage_for(SYM, "short") == 5.0
    snap = engine.snapshot()
    assert snap["live"]["leverage_map"][SYM]["leverage"] == 5.0
    assert snap["live"]["leverage_map"][SYM]["long"] == 5.0 and snap["live"]["leverage_map"][SYM]["short"] == 5.0
    assert snap["live"]["leverage_updated_at_ms"] == engine.leverage_updated_at_ms
    out["leverage_map"]["long"] = 1.0
    assert engine.leverage_map[SYM]["long"] == 5.0
    # 日志：system「标的杠杆已更新」，无密钥
    assert any(cat == "system" and "标的杠杆已更新" in msg for cat, msg, _d, _l in records)
    blob = json.dumps(records, ensure_ascii=False, default=str)
    for secret in (LEV_KEY, LEV_SECRET, LEV_PASS):
        assert secret not in blob
    # 之后的策略/手动下单风控使用新杠杆 5（而非旧 long=7）
    calls = spy_risk(engine)
    open_leg(engine, "open_long", 1.0)
    assert calls[-1]["leverage"] == 5.0 and ad.requests[-1]["leverage"] == 5.0


def test_engine_set_symbol_leverage_validation_and_error_semantics():
    ad = FakeLeverageAdapter(leverages=_leverages(7.0, 4.0))
    engine = make_engine(ad, symbols=[_meta(), _meta("BTC-USDT", inst_type="SPOT", tradable=False, base="BTC")])
    assert engine._refresh_leverages(force=True) is True
    old_map = copy.deepcopy(engine.leverage_map)
    old_ts = engine.leverage_updated_at_ms

    # 引擎未运行
    engine._started = False
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage({"symbol": SYM, "leverage": 5})
    assert ei.value.code == "LIVE_ENGINE_UNAVAILABLE" and ei.value.status == 503
    engine._started = True

    # 未知/未激活/非 tradable/缺 symbol
    for payload, code in [
        ({"symbol": "NOPE-USDT-SWAP", "leverage": 5}, "INVALID_SYMBOL"),
        ({"symbol": "BTC-USDT", "leverage": 5}, "INSTRUMENT_NOT_TRADABLE"),
        ({"leverage": 5}, "INVALID_SYMBOL"),
        ({}, "INVALID_SYMBOL"),
    ]:
        with pytest.raises(LiveError) as ei:
            engine.set_symbol_leverage(payload)
        assert ei.value.code == code, (payload, ei.value.code)
        assert ei.value.status == 400
    assert ad.set_calls == [] and engine.leverage_map == old_map and engine.leverage_updated_at_ms == old_ts

    # 非法杠杆（0/-1/1.5/"abc"/101 超 max/True/None/""/NaN）
    for bad in (0, -1, 1.5, "abc", 101, True, None, "", "5.5", float("nan")):
        with pytest.raises(LiveError) as ei:
            engine.set_symbol_leverage({"symbol": SYM, "leverage": bad})
        assert ei.value.code == "INVALID_LEVERAGE" and ei.value.status == 400, (bad, ei.value.code)
        assert (ei.value.details or {}).get("max_leverage") == 100.0
    assert ad.set_calls == [] and engine.leverage_map == old_map and engine.leverage_updated_at_ms == old_ts

    # 适配器认证/权限错误 → 追加只读/无权限 Key 提示；保留 code/status/details；map 不变
    ad.set_error = ExchangeAuthError("OKX 认证失败（50113）：Invalid Sign", code="EXCHANGE_AUTH_ERROR", details={"okx_code": "50113", "okx_msg": "Invalid Sign"})
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage({"symbol": SYM, "leverage": 5})
    assert ei.value.code == "EXCHANGE_AUTH_ERROR" and ei.value.status == 502
    assert "修改杠杆需要交易权限的 API Key" in ei.value.message and "只读/无权限" in ei.value.message
    assert ei.value.details == {"okx_code": "50113", "okx_msg": "Invalid Sign"}
    assert len(ad.set_calls) == 1
    assert engine.leverage_map == old_map and engine.leverage_updated_at_ms == old_ts

    # 非认证错误：不追加提示；保留映射后的 code/status；map 不变
    ad.set_error = ExchangeError("OKX 接口错误（51000）：Parameter lever error", code="OKX_ERROR", details={"okx_code": "51000"})
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage({"symbol": SYM, "leverage": 5})
    assert ei.value.code == "OKX_ERROR" and ei.value.status == 400
    assert "修改杠杆需要交易权限" not in ei.value.message
    assert ei.value.details == {"okx_code": "51000"}
    ad.set_error = ExchangeRateLimitError("OKX 请求过于频繁（50011）", details={"okx_code": "50011"})
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage({"symbol": SYM, "leverage": 5})
    assert ei.value.code == "EXCHANGE_RATE_LIMIT" and ei.value.status == 429
    assert engine.leverage_map == old_map and engine.leverage_updated_at_ms == old_ts
    assert old_map[SYM]["long"] == 7.0  # 旧值始终保留

    # 恢复成功
    ad.set_error = None
    out = engine.set_symbol_leverage({"symbol": SYM, "leverage": 5})
    assert out["ok"] is True and engine.leverage_map[SYM]["leverage"] == 5.0
    assert engine.leverage_updated_at_ms >= old_ts


def test_engine_set_symbol_leverage_max_from_map_or_meta_and_net_semantics():
    ad = FakeLeverageAdapter(leverages=_leverages(7.0, 4.0))
    engine = make_engine(ad, symbols=[_meta(max_leverage=20.0)])
    assert engine._refresh_leverages(force=True) is True
    assert engine.leverage_map[SYM]["max_leverage"] == 20.0
    with pytest.raises(LiveError) as ei:
        engine.set_symbol_leverage({"symbol": SYM, "leverage": 21})
    assert ei.value.code == "INVALID_LEVERAGE" and (ei.value.details or {}).get("max_leverage") == 20.0
    assert ad.set_calls == []
    out = engine.set_symbol_leverage({"symbol": SYM, "leverage": 20})
    assert out["ok"] is True and out["leverage"] == 20.0 and out["max_leverage"] == 20.0
    assert engine.leverage_map[SYM]["max_leverage"] == 20.0
    assert engine.leverage_map[SYM]["long"] == 20.0 and engine.leverage_map[SYM]["short"] == 20.0

    # 杠杆上限优先取 leverage_map 的 max_leverage（即使 meta 更大）
    ad2 = FakeLeverageAdapter(leverages=_leverages(7.0, 4.0))
    engine2 = make_engine(ad2, symbols=[_meta(max_leverage=100.0)])
    assert engine2._refresh_leverages(force=True) is True
    engine2.leverage_map[SYM]["max_leverage"] = 30.0
    with pytest.raises(LiveError) as ei:
        engine2.set_symbol_leverage({"symbol": SYM, "leverage": 31})
    assert ei.value.code == "INVALID_LEVERAGE" and (ei.value.details or {}).get("max_leverage") == 30.0
    assert ad2.set_calls == []
    out2 = engine2.set_symbol_leverage({"symbol": SYM, "leverage": 30})
    assert out2["ok"] is True and out2["max_leverage"] == 30.0

    # net 模式：set 后 net 同步新值（Fake adapter pos_mode="net"）
    ad3 = FakeLeverageAdapter(leverages=_leverages(7.0, 4.0))
    ad3.pos_mode = "net"
    ad3.account_pos_mode = "net_mode"
    engine3 = make_engine(ad3)
    assert engine3._refresh_leverages(force=True) is True
    out3 = engine3.set_symbol_leverage({"symbol": SYM, "leverage": 3})
    entry3 = engine3.leverage_map[SYM]
    assert out3["ok"] is True and entry3["leverage"] == 3.0
    assert entry3["net"] == 3.0 and entry3["long"] == 3.0 and entry3["short"] == 3.0


def test_live_engine_exchange_error_status_mapping():
    engine = make_engine(FakeLeverageAdapter())
    cases = [
        ("EXCHANGE_NETWORK_ERROR", 502),
        ("EXCHANGE_TIMEOUT", 502),
        ("EXCHANGE_RATE_LIMIT", 429),
        ("ORDER_NOT_FOUND", 404),
        ("INVALID_LEVERAGE", 400),
        ("CREDENTIALS_MISSING", 503),
    ]
    for code, expected in cases:
        err = engine._adapt_exchange_error(ExchangeError("mapped", code=code))
        assert err.code == code and err.status == expected
