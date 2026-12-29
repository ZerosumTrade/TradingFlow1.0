"""v4.3 OKX 公共行情数据源（回测同步实盘 + 全部历史分页）离线测试。

覆盖：
* 内置 ``okx`` 数据源注册/descriptor/is_demo/display_name；registry list_sources 含 okx；
* DS get_historical 只返回已收盘（末根未收盘被剔除、limit 拿满）、get_realtime 可含未收盘；
* DS limit 全量识别（None/"all"/"ALL"/"*"/""/0/负数）→ adapter 全量分页；limit 映射（+1/cap 1000/300000）；
* DS 合约规格 best-effort 加载（ctVal 换算 volume；失败回退 symbols meta）与只尝试一次；
* DS 配置优先级（data_sources.sources.okx > exchanges.json adapters.okx；保持 live 端点/proxy）；
* DS 错误映射清晰中文且不泄密；close 幂等；
* OkxExchange.get_history_klines：limit<=1000 旧行为、>1000/全量多页（2500 根）、after 顺序、升序去重、
  max_bars、limit、cancel（Event/callable/预先置位）、progress、限速 sleep（0.11s）、错误；
* BacktestEngine 结果 source_display_name（用 okx 假 transport 跑一次真实回测路径，数据源=okx，非 demo）。

全部离线：FakeTransport / FakeAdapter；无真实网络、无 API Key（公开行情无需凭证）。
"""
from __future__ import annotations

import bisect
import copy
import json
import socket
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

from tradingflow.adapters import ExchangeConnectionError, ExchangeError, ExchangeRateLimitError, OkxExchange
from tradingflow.adapters.okx import HttpResponse
from tradingflow.backtest import BacktestEngine
from tradingflow.datasources import DataSourceError, DataSourceRegistry
from tradingflow.datasources.builtin import BUILTIN_SOURCE_CLASSES, BUILTIN_SOURCE_DESCRIPTIONS
from tradingflow.datasources.okx_source import ALL_HISTORY_MAX_BARS, OkxMarketDataSource

ROOT = Path(__file__).resolve().parents[1]
SYMBOLS = json.loads((ROOT / "config" / "symbols.json").read_text(encoding="utf-8"))["symbols"]
META = {row["symbol"]: row for row in SYMBOLS}
BTC = "BTC-USDT-SWAP"
ETH = "ETH-USDT-SWAP"
B = 1_800_000_000_000  # 15m 对齐的当前周期开盘时间
NOW = B + 30_000  # 当前周期尚未收盘（B + 15m > NOW）
TF15 = 900_000


# ===========================================================================
# 工具：假行情 / 假 transport / 假 adapter
# ===========================================================================
def make_bars(total, *, end_open=B, tf_ms=TF15, start=100.0):
    """生成 total 根升序 bars（dict）；最后一根 open=end_open（默认未收盘）。"""
    out = []
    for i in range(total):
        ts = end_open - (total - 1 - i) * tf_ms
        px = start + i * 0.1
        out.append(
            {
                "time": ts,
                "open": round(px, 2),
                "high": round(px + 0.5, 2),
                "low": round(px - 0.5, 2),
                "close": round(px + 0.2, 2),
                "volume": 10.0 + i,
            }
        )
    return out


def okx_rows(bars, *, tf_ms=TF15, with_volccy=True, contracts=20.0, volccy=7.5, now=NOW):
    """dict bars → OKX candles 行（升序）。volume 字段：张；可选 volCcy（base）。"""
    rows = []
    for b in bars:
        confirm = "1" if int(b["time"]) + tf_ms <= now else "0"
        row = [
            str(int(b["time"])), str(b["open"]), str(b["high"]), str(b["low"]), str(b["close"]),
            str(contracts),
        ]
        if with_volccy:
            row += [str(volccy), "0", confirm]
        rows.append(row)
    return rows


def instruments_payload(ct_overrides=None):
    overrides = ct_overrides or {}
    out = []
    for row in SYMBOLS:
        ct = overrides.get(row["symbol"], row.get("contract_size", 1.0))
        out.append(
            {
                "instId": row["symbol"], "ctVal": str(ct), "ctValCcy": row.get("base", "BTC"),
                "tickSz": str(10 ** (-int(row.get("price_precision", 2)))), "lotSz": "1", "minSz": "1",
                "state": "live", "settleCcy": "USDT", "ctType": "linear",
            }
        )
    return out


class FakeHttp:
    """最小 OKX HTTP FakeTransport：按 path/params 路由；记录调用（线程安全）。"""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.lock = threading.Lock()

    def request(self, method, url, headers=None, body=None, timeout=None):
        parts = urllib.parse.urlsplit(url)
        call = {
            "method": str(method).upper(), "url": url, "path": parts.path, "query": parts.query,
            "params": dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True)),
            "headers": dict(headers or {}), "body": body, "timeout": timeout,
        }
        with self.lock:
            self.calls.append(call)
        out = self.handler(call)
        if isinstance(out, HttpResponse):
            return out
        if isinstance(out, tuple):
            return HttpResponse(int(out[0]), {}, json.dumps(out[1], ensure_ascii=False))
        return HttpResponse(200, {}, json.dumps(out, ensure_ascii=False))

    def calls_to(self, path):
        with self.lock:
            return [c for c in self.calls if c["path"] == path]


def make_market_handler(
    bars,
    *,
    tf_ms=TF15,
    ct_overrides=None,
    instruments_fail=False,
    instruments_error=None,
    with_volccy=True,
    contracts=20.0,
    volccy=7.5,
    fail=None,
):
    """模拟 OKX 公共行情：/public/instruments、/market/candles、/market/history-candles。"""
    rows = okx_rows(bars, tf_ms=tf_ms, with_volccy=with_volccy, contracts=contracts, volccy=volccy)

    def handler(call):
        if fail is not None:
            out = fail(call)
            if out is not None:
                return out
        path = call["path"]
        params = call["params"]
        if path == "/api/v5/public/instruments":
            if instruments_error is not None:
                raise instruments_error
            if instruments_fail:
                return {"code": "50011", "msg": "Too Many Requests", "data": []}
            return {"code": "0", "msg": "", "data": instruments_payload(ct_overrides)}
        if path == "/api/v5/market/candles":
            lim = int(params.get("limit", 100))
            return {"code": "0", "msg": "", "data": list(rows[-lim:])[::-1]}  # 新→旧（OKX 实际顺序）
        if path == "/api/v5/market/history-candles":
            after = int(params.get("after", 0))
            lim = int(params.get("limit", 100))
            earlier = [r for r in rows if int(r[0]) < after]
            return {"code": "0", "msg": "", "data": earlier[-lim:][::-1]}
        return {"code": "51000", "msg": "unexpected path: %s" % path, "data": []}

    return handler


def make_adapter(transport, tmp_path, *, interval=None):
    cfg = {"environment": "demo", "timeout_sec": 3.0}
    if interval is not None:
        cfg["history_page_interval_sec"] = interval
    return OkxExchange(cfg, SYMBOLS, config_dir=tmp_path, transport=transport, clock=lambda: NOW)


class TrackingHttp(FakeHttp):
    """FakeHttp + 并发活跃度统计（验证并行 worker 数 / 回调并发）。"""

    def __init__(self, handler):
        super().__init__(handler)
        self.active = 0
        self.max_active = 0
        self._active_lock = threading.Lock()

    def request(self, method, url, headers=None, body=None, timeout=None):
        with self._active_lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            return super().request(method, url, headers=headers, body=body, timeout=timeout)
        finally:
            with self._active_lock:
                self.active -= 1


def make_window_handler(
    bars,
    *,
    tf_ms=TF15,
    before_inclusive=False,
    after_inclusive=False,
    delay=0.0,
    instruments_fail=True,
    fail_after=None,
    rate_limit_after=None,
):
    """模拟 OKX history-candles 时间窗语义：after=窗尾、before=窗头（严格/包含可切换）。

    全部返回行按 OKX 实际顺序 newest→oldest；可注入延迟（观察并发）、第 N 次 history 调用
    抛超时/返回 50011（验证并行错误传播与快速停止）。
    """
    rows = okx_rows(bars, tf_ms=tf_ms)
    ts_list = [int(r[0]) for r in rows]  # 升序，供 bisect 快速切窗（避免每次扫描 3 万行）
    state = {"history": 0, "lock": threading.Lock()}

    def handler(call):
        path = call["path"]
        params = call["params"]
        if path == "/api/v5/public/instruments":
            if instruments_fail:
                return {"code": "50011", "msg": "Too Many Requests", "data": []}
            return {"code": "0", "msg": "", "data": instruments_payload()}
        if path == "/api/v5/market/history-candles":
            with state["lock"]:
                state["history"] += 1
                nth = state["history"]
            if delay:
                time.sleep(delay)
            if fail_after is not None and nth >= fail_after:
                raise socket.timeout("timed out")
            if rate_limit_after is not None and nth >= rate_limit_after:
                return {"code": "50011", "msg": "Too Many Requests", "data": []}
            after = int(params["after"])
            before = int(params.get("before", 0))
            lim = int(params.get("limit", 100))
            hi_idx = bisect.bisect_right(ts_list, after) if after_inclusive else bisect.bisect_left(ts_list, after)
            lo_idx = bisect.bisect_left(ts_list, before) if before_inclusive else bisect.bisect_right(ts_list, before)
            selected = rows[lo_idx:hi_idx]
            return {"code": "0", "msg": "", "data": selected[-lim:][::-1]}
        if path == "/api/v5/market/candles":
            lim = int(params.get("limit", 100))
            return {"code": "0", "msg": "", "data": list(rows[-lim:])[::-1]}
        return {"code": "51000", "msg": "unexpected path: %s" % path, "data": []}

    return handler


class FakeDsAdapter:
    """轻量假 adapter：记录 DS 对 get_history_klines/get_klines 的调用；可注入异常。"""

    def __init__(self, rows, *, error=None, instrument_error=None):
        self.rows = [dict(r) for r in rows]
        self.error = error
        self.instrument_error = instrument_error
        self.instrument_calls = 0
        self.history_calls = []
        self.klines_calls = []
        self.close_calls = 0

    def get_instruments(self, symbol=None):
        self.instrument_calls += 1
        if self.instrument_error is not None:
            raise self.instrument_error
        return []

    def get_history_klines(self, symbol, timeframe, limit=None, *, max_bars=300000, progress=None, cancel=None):
        self.history_calls.append({"symbol": symbol, "timeframe": timeframe, "limit": limit, "max_bars": max_bars})
        if self.error is not None:
            raise self.error
        rows = [dict(r) for r in self.rows]
        if limit is not None and int(limit) > 0:
            rows = rows[-int(limit):]
        return rows

    def get_klines(self, symbol, timeframe, limit=300):
        self.klines_calls.append({"symbol": symbol, "timeframe": timeframe, "limit": limit})
        if self.error is not None:
            raise self.error
        return [dict(r) for r in self.rows[-int(limit):]]

    def disconnect(self):
        self.close_calls += 1


def make_ds(adapter=None, *, transport=None, symbols=None, clock=lambda: NOW, extra_config=None):
    cfg = {"environment": "demo", "timeout_sec": 3.0, "history_page_interval_sec": 0.0}
    if transport is not None:
        cfg["transport"] = transport
    if extra_config:
        cfg.update(extra_config)
    return OkxMarketDataSource(
        cfg, symbols if symbols is not None else SYMBOLS, data_dir=None, clock=clock, adapter=adapter
    )


# ===========================================================================
# 1. 注册 / 元信息
# ===========================================================================
def test_builtin_registration_and_list_sources():
    assert BUILTIN_SOURCE_CLASSES["okx"] is OkxMarketDataSource
    desc = BUILTIN_SOURCE_DESCRIPTIONS["okx"]
    assert "OKX 公共行情" in desc and "已收盘" in desc and "全部历史" in desc
    assert OkxMarketDataSource.source_id == "okx"
    assert OkxMarketDataSource.display_name == "OKX 实盘行情（同步实盘）"
    assert OkxMarketDataSource.is_demo is False
    assert OkxMarketDataSource.supports_realtime is True
    assert ALL_HISTORY_MAX_BARS == 300_000

    registry = DataSourceRegistry()
    sources = registry.list_sources()
    ids = [item["id"] for item in sources]
    assert ids == ["synthetic", "jsonfile", "sqlite", "http", "okx"]
    okx = next(item for item in sources if item["id"] == "okx")
    assert okx["source_id"] == "okx" and okx["kind"] == "builtin"
    assert okx["display_name"] == "OKX 实盘行情（同步实盘）"
    assert okx["is_demo"] is False and okx["supports_realtime"] is True
    assert "OKX 公共行情" in okx["description"] and "全部历史" in okx["description"]
    assert okx["description"] == desc


def test_registry_creates_okx_source_with_injected_public_transport(tmp_path):
    bars = make_bars(200)
    tr = FakeHttp(make_market_handler(bars))
    registry = DataSourceRegistry()
    ds = registry.create(
        "okx",
        {"transport": tr, "environment": "demo", "history_page_interval_sec": 0.0, "clock": lambda: NOW, "timeout_sec": 3.0},
        symbols=SYMBOLS,
        data_dir=tmp_path,
    )
    try:
        assert isinstance(ds, OkxMarketDataSource)
        assert ds.source_id == "okx" and ds.display_name == "OKX 实盘行情（同步实盘）"
        rows = ds.get_historical(BTC, "15m", limit=50)
        assert len(rows) == 50
        assert all(int(r["time"]) + TF15 <= NOW for r in rows)  # 已收盘
        assert tr.calls_to("/api/v5/public/instruments")  # 首次读取 best-effort 加载规格
        assert not any(c["path"].startswith("/api/v5/account") for c in tr.calls)  # 绝不碰私有接口
        # 公开行情：不带任何 OKX 认证头
        for c in tr.calls:
            assert "OK-ACCESS-KEY" not in c["headers"] and "OK-ACCESS-SIGN" not in c["headers"]
    finally:
        ds.close()


# ===========================================================================
# 2. DS 已收盘语义 / 实时语义（真实 OkxExchange + FakeHttp）
# ===========================================================================
def test_ds_historical_closed_only_and_realtime_semantics():
    bars = make_bars(2500)
    tr = FakeHttp(make_market_handler(bars))
    ds = make_ds(transport=tr)
    try:
        n0 = len(tr.calls)
        hist = ds.get_historical(BTC, "15m", limit=100)
        delta = tr.calls[n0:]
        assert [c["path"] for c in delta] == ["/api/v5/public/instruments", "/api/v5/market/candles"]
        assert delta[-1]["params"] == {"instId": BTC, "bar": "15m", "limit": "101"}  # limit+1 抵消未收盘
        assert len(hist) == 100 and [r["time"] for r in hist] == [B - (100 - i) * TF15 for i in range(100)]
        assert hist[-1]["time"] == B - TF15 and hist[-1]["time"] + TF15 <= NOW  # 最后一根已收盘
        assert all(int(r["time"]) + TF15 <= NOW for r in hist)
        assert all(hist[i]["time"] < hist[i + 1]["time"] for i in range(len(hist) - 1))
        assert set(hist[0].keys()) == {"time", "open", "high", "low", "close", "volume"}
        assert hist[-1]["close"] == pytest.approx(round(100.0 + 2498 * 0.1 + 0.2, 2))  # 倒数第二根（B-tf）

        # limit=300：fetch 301 → candles 300 + history 1（after=最老 300 根的 ts）
        n1 = len(tr.calls)
        hist300 = ds.get_historical(BTC, "15m", limit=300)
        delta = tr.calls[n1:]
        assert [c["path"] for c in delta] == ["/api/v5/market/candles", "/api/v5/market/history-candles"]
        assert delta[0]["params"] == {"instId": BTC, "bar": "15m", "limit": "300"}
        assert delta[1]["params"]["instId"] == BTC and delta[1]["params"]["bar"] == "15m"
        assert delta[1]["params"]["limit"] == "1" and delta[1]["params"]["after"] == str(B - 299 * TF15)
        assert len(hist300) == 300 and hist300[-1]["time"] == B - TF15
        assert all(int(r["time"]) + TF15 <= NOW for r in hist300)

        # limit=1000：请求 adapter 1000（cap 1000）→ 最多 999 根已收盘（文档注明）
        hist1000 = ds.get_historical(BTC, "15m", limit=1000)
        assert len(hist1000) == 999
        assert hist1000[-1]["time"] == B - TF15 and hist1000[0]["time"] == B - 999 * TF15
        assert all(int(r["time"]) + TF15 <= NOW for r in hist1000)

        # realtime：可含未收盘最后一根（与实盘图一致）
        n2 = len(tr.calls)
        rt = ds.get_realtime(BTC, "15m", limit=100)
        delta = tr.calls[n2:]
        assert [c["path"] for c in delta] == ["/api/v5/market/candles"]
        assert delta[0]["params"]["limit"] == "100"
        assert len(rt) == 100 and rt[-1]["time"] == B
        assert rt[-1]["time"] + TF15 > NOW  # 未收盘
        assert rt[-2]["time"] == B - TF15 and rt[-2]["time"] + TF15 <= NOW
        assert all(rt[i]["time"] < rt[i + 1]["time"] for i in range(len(rt) - 1))

        # all：DS 识别 → adapter 全量分页；historical 剔除未收盘、realtime 含未收盘
        rt_all = ds.get_realtime(BTC, "15m", limit="all")
        assert len(rt_all) == 2500 and rt_all[0]["time"] == B - 2499 * TF15 and rt_all[-1]["time"] == B
        assert rt_all[-1]["time"] + TF15 > NOW
        all_hist = ds.get_historical(BTC, "15m", limit="ALL")
        assert len(all_hist) == 2499
        assert all_hist[0]["time"] == B - 2499 * TF15 and all_hist[-1]["time"] == B - TF15
        assert all(int(r["time"]) + TF15 <= NOW for r in all_hist)

        # 规格只加载一次（不是每次读取都打 /public/instruments）
        assert len(tr.calls_to("/api/v5/public/instruments")) == 1
        assert all("OK-ACCESS-KEY" not in c["headers"] for c in tr.calls)
    finally:
        ds.close()


# ===========================================================================
# 3. DS limit 全量识别 / limit 映射 / end_time（FakeAdapter）
# ===========================================================================
def test_ds_all_limit_variants_and_limit_mapping():
    rows = make_bars(30)  # 最后一根 B 未收盘
    fake = FakeDsAdapter(rows)
    ds = make_ds(adapter=fake)
    # ---- all 识别：大小写/星号/空串/0/负数
    for value in (None, "all", "ALL", "*", "", 0, -5, "0", "-1"):
        res = ds.get_historical(BTC, "15m", limit=value)
        last = fake.history_calls[-1]
        assert last["limit"] is None and last["max_bars"] == ALL_HISTORY_MAX_BARS, value
        assert len(res) == 29, value  # 30 根中末根未收盘被剔除
        assert res[-1]["time"] == B - TF15 and res[0]["time"] == B - 29 * TF15
    rt = ds.get_realtime(BTC, "15m", limit="all")
    assert fake.history_calls[-1]["limit"] is None and len(rt) == 30 and rt[-1]["time"] == B
    assert fake.instrument_calls == 1  # 规格只尝试一次

    # ---- 普通 int limit → adapter 请求数量映射（+1 抵消未收盘；≤1000 cap 1000；>1000 走分页）
    for value, expected_call in [
        (1, 2), (50, 51), (300, 301), (999, 1000), (1000, 1000),
        (1001, 1002), (1500, 1501), (ALL_HISTORY_MAX_BARS, ALL_HISTORY_MAX_BARS),
        (ALL_HISTORY_MAX_BARS + 500, ALL_HISTORY_MAX_BARS),
    ]:
        ds.get_historical(BTC, "15m", limit=value)
        last = fake.history_calls[-1]
        assert last["limit"] == expected_call, (value, last["limit"])
        assert last["max_bars"] == ALL_HISTORY_MAX_BARS
    # realtime：不 +1；cap 300000
    for value, expected_call in [(1, 1), (100, 100), (1000, 1000), (1500, 1500), (ALL_HISTORY_MAX_BARS + 1, ALL_HISTORY_MAX_BARS)]:
        ds.get_realtime(BTC, "15m", limit=value)
        assert fake.history_calls[-1]["limit"] == expected_call, value

    # ---- end_time：简单可靠地过滤 bar.time <= end_time（已收盘过滤始终生效）
    fake2 = FakeDsAdapter(rows)
    ds2 = make_ds(adapter=fake2)
    end = rows[10]["time"]
    got = ds2.get_historical(BTC, "15m", limit=None, end_time=end)  # all → 全量后过滤
    assert len(got) == 11 and got[0]["time"] == rows[0]["time"] and got[-1]["time"] == end
    # 普通 limit + end_time：在已抓取的窗口内过滤（end 接近最新时可用）
    end2 = rows[-2]["time"]
    got2 = ds2.get_historical(BTC, "15m", limit=5, end_time=end2)
    assert len(got2) == 5 and got2[-1]["time"] == end2 and all(r["time"] <= end2 for r in got2)
    # end_time=0 之类 → 空
    assert ds2.get_historical(BTC, "15m", limit=None, end_time=0) == []


# ===========================================================================
# 4. 合约规格 best-effort（ctVal 换算 / symbols meta 回退）
# ===========================================================================
def test_ds_instruments_ctval_volume_and_fallback():
    # 场景 A：规格加载成功（BTC ctVal=0.5，故意与 symbols contract_size=2.0 不同）
    bars = make_bars(150)
    tr = FakeHttp(make_market_handler(bars, ct_overrides={BTC: 0.5}, with_volccy=False, contracts=20.0))
    syms = copy.deepcopy(SYMBOLS)
    for row in syms:
        if row["symbol"] == BTC:
            row["contract_size"] = 2.0
    ds = make_ds(transport=tr, symbols=syms)
    try:
        rows = ds.get_historical(BTC, "15m", limit=100)
        assert len(rows) == 100
        # 无 volCcy 行 → volume = 张数(20) × ctVal(0.5) = 10.0（不是 meta 的 2.0 → 40）
        assert all(r["volume"] == pytest.approx(10.0) for r in rows)
        assert len(tr.calls_to("/api/v5/public/instruments")) == 1
    finally:
        ds.close()

    # 场景 B：规格接口失败（50011）→ 静默回退 symbols meta contract_size；只尝试一次
    tr2 = FakeHttp(make_market_handler(bars, instruments_fail=True, with_volccy=False, contracts=20.0))
    ds2 = make_ds(transport=tr2, symbols=syms)
    try:
        rows2 = ds2.get_historical(BTC, "15m", limit=100)
        assert len(rows2) == 100
        assert all(r["volume"] == pytest.approx(40.0) for r in rows2)  # 20 张 × meta 2.0
        assert len(tr2.calls_to("/api/v5/public/instruments")) == 1
        rows2b = ds2.get_historical(BTC, "15m", limit=50)
        assert len(rows2b) == 50
        assert len(tr2.calls_to("/api/v5/public/instruments")) == 1  # 不重复尝试
        assert ds2.health()["instruments_loaded"] is True  # 已尝试（best-effort）
    finally:
        ds2.close()


# ===========================================================================
# 5. 配置优先级（data_sources.sources.okx > exchanges.json adapters.okx）
# ===========================================================================
def test_ds_config_precedence_and_live_endpoint_fallback(tmp_path):
    data_dir = tmp_path / "data"
    cfg_dir = data_dir / "config"
    cfg_dir.mkdir(parents=True)
    exchanges = {
        "default": "paper",
        "adapters": {
            "okx": {
                "environment": "live",
                "endpoints": {
                    "live": {"rest": "https://live.rest.test", "ws_public": "wss://live.ws.test"},
                    "demo": {"rest": "https://demo.rest.test"},
                },
                "proxy": "http://127.0.0.1:7897",
                "timeout_sec": 12,
                "td_mode": "cross",
            }
        },
    }
    (cfg_dir / "exchanges.json").write_text(json.dumps(exchanges), encoding="utf-8")

    # 无 DS config：回退 exchanges.okx（保持 live 环境与 live rest 端点 / proxy / timeout）
    ds = OkxMarketDataSource({}, SYMBOLS, data_dir=data_dir)
    merged = ds._build_adapter_config()
    assert merged["environment"] == "live"
    assert merged["endpoints"]["live"]["rest"] == "https://live.rest.test"
    assert merged["proxy"] == "http://127.0.0.1:7897" and merged["timeout_sec"] == 12
    assert merged["use_websocket"] is False and merged["verify_on_connect"] is False
    env, endpoint = ds._public_env()
    assert env == "live" and endpoint == "https://live.rest.test"
    # 构造 adapter（注入 fake transport，不联网）后 rest_base 使用 live 端点
    tr0 = FakeHttp(make_market_handler(make_bars(10)))
    ds.config["transport"] = tr0
    ad0 = ds._ensure_adapter()
    assert ad0.environment == "live" and ad0.is_real_money is True
    assert ad0.rest_base == "https://live.rest.test"
    ds.close()

    # DS config 显式覆盖：environment demo / rest 自定义 / timeout / proxy=direct
    ds2 = OkxMarketDataSource(
        {"environment": "demo", "rest": "https://override.rest.test", "timeout_sec": 5, "proxy": "direct", "transport": tr0},
        SYMBOLS,
        data_dir=data_dir,
    )
    m2 = ds2._build_adapter_config()
    assert m2["environment"] == "demo" and m2["rest"] == "https://override.rest.test"
    assert m2["timeout_sec"] == 5 and m2["proxy"] == "direct"
    ad2 = ds2._ensure_adapter()
    assert ad2.environment == "demo" and ad2.is_real_money is False
    assert ad2.rest_base == "https://override.rest.test"  # 顶层 rest 覆盖 endpoints
    ds2.close()

    # data_sources 配置只给 environment=live（无 rest）→ 仍用 exchanges 的 live rest
    tr1 = FakeHttp(make_market_handler(make_bars(10)))
    ds3 = OkxMarketDataSource({"environment": "live", "transport": tr1, "timeout_sec": 6}, SYMBOLS, data_dir=data_dir)
    m3 = ds3._build_adapter_config()
    assert m3["environment"] == "live" and m3["endpoints"]["live"]["rest"] == "https://live.rest.test"
    assert m3["timeout_sec"] == 6
    ad3 = ds3._ensure_adapter()
    assert ad3.rest_base == "https://live.rest.test" and ad3.environment == "live"
    ds3.close()

    # 无 exchanges.json → 默认 demo（不联网；不回退仓库 config）
    empty_dir = tmp_path / "empty_data"
    ds4 = OkxMarketDataSource({}, SYMBOLS, data_dir=empty_dir)
    m4 = ds4._build_adapter_config()
    assert m4["environment"] == "demo" and "proxy" not in m4
    assert ds4._public_env()[0] == "demo"
    ds4.close()


# ===========================================================================
# 6. 错误映射 / 参数校验 / close / health
# ===========================================================================
def test_ds_error_mapping_and_invalid_args():
    rows = make_bars(20)
    # 公开行情错误 → DataSourceError（清晰中文；不泄密）
    cases = [
        (ExchangeConnectionError("OKX 网络请求失败或超时，请检查网络连接/代理设置", details={"reason": "timeout"}), "DATA_CONNECTION_ERROR", "OKX 公共行情网络不可用"),
        (ExchangeRateLimitError("OKX 请求过于频繁（50011）", details={"okx_code": "50011"}), "DATA_RATE_LIMITED", "OKX 公共行情请求过于频繁"),
        (ExchangeError("OKX 接口错误（51000）：Parameter error", code="OKX_ERROR", details={"okx_code": "51000"}), "DATA_SOURCE_ERROR", "OKX 公共行情请求失败"),
    ]
    for exc, code, head in cases:
        fake = FakeDsAdapter(rows, error=exc)
        ds = make_ds(adapter=fake)
        with pytest.raises(DataSourceError) as ei:
            ds.get_historical(BTC, "15m", limit=10)
        err = ei.value
        assert err.code == code, (exc, err.code)
        assert head in err.message
        assert (err.details or {}).get("upstream_code") == getattr(exc, "code", "")
        assert "PLACEHOLDER" not in err.message and "LEV_" not in err.message
        assert ds._last_error and "OKX 公共行情" in ds._last_error
        with pytest.raises(DataSourceError):
            ds.get_realtime(BTC, "15m", limit=10)

    # 参数校验（不调用 adapter）
    fake = FakeDsAdapter(rows)
    ds = make_ds(adapter=fake)
    with pytest.raises(DataSourceError) as ei:
        ds.get_historical("", "15m", limit=10)
    assert ei.value.code == "INVALID_SYMBOL"
    with pytest.raises(DataSourceError) as ei:
        ds.get_historical(BTC, "2m", limit=10)
    assert ei.value.code == "INVALID_TIMEFRAME"
    for bad in ("abc", True, {"x": 1}):
        with pytest.raises(DataSourceError) as ei:
            ds.get_historical(BTC, "15m", limit=bad)
        assert ei.value.code == "INVALID_LIMIT", bad
    with pytest.raises(DataSourceError) as ei:
        ds.get_historical(BTC, "15m", limit=10, end_time="abc")
    assert ei.value.code == "INVALID_ARGUMENT"
    assert fake.history_calls == [] and fake.instrument_calls == 0

    # 规格加载失败不影响 K 线读取（best-effort）
    fake2 = FakeDsAdapter(rows, instrument_error=ExchangeConnectionError("规格接口超时"))
    ds2 = make_ds(adapter=fake2)
    got = ds2.get_historical(BTC, "15m", limit=10)
    assert len(got) == 10 and fake2.instrument_calls == 1
    assert all(int(r["time"]) + TF15 <= NOW for r in got)


def test_ds_close_idempotent_health_no_secrets():
    rows = make_bars(20)
    fake = FakeDsAdapter(rows)
    ds = make_ds(adapter=fake)
    assert len(ds.get_historical(BTC, "15m", limit=5)) == 5
    h = ds.health()
    assert h["ok"] is True and h["source_id"] == "okx"
    assert h["display_name"] == "OKX 实盘行情（同步实盘）"
    assert h["is_demo"] is False and h["supports_realtime"] is True
    assert h["adapter"] == "okx_public" and h["instruments_loaded"] is True
    assert h["all_history_max_bars"] == ALL_HISTORY_MAX_BARS
    assert isinstance(h["environment"], str) and h["endpoint"]
    ds.close()
    assert fake.close_calls == 1 and ds._adapter is None and ds._specs_loaded is False
    ds.close()  # 幂等
    assert fake.close_calls == 1
    assert "OK-ACCESS" not in json.dumps(h, ensure_ascii=False)


# ===========================================================================
# 7. OkxExchange.get_history_klines：全量分页
# ===========================================================================
def test_get_history_klines_full_pagination_2500(tmp_path):
    bars = make_bars(2500)
    tr = FakeHttp(make_market_handler(bars))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    progress = []
    ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
    # max_bars=2500（<8000）显式走串行旧路径；全量并行路径见后文 parallel 测试
    out = ex.get_history_klines(BTC, "15m", limit=None, max_bars=2500, progress=lambda n, t: progress.append((n, t)))

    assert len(out) == 2500
    assert [b["time"] for b in out] == [B - (2499 - i) * TF15 for i in range(2500)]
    assert out[-1]["time"] == B  # 返回含最新未收盘（调用方 DS 过滤）；1d/15m 原始接口不剔除
    assert len({b["time"] for b in out}) == 2500  # 去重
    assert all(out[i]["time"] < out[i + 1]["time"] for i in range(len(out) - 1))  # 升序
    assert set(out[0].keys()) == {"time", "open", "high", "low", "close", "volume"}
    assert out[0]["time"] == B - 2499 * TF15

    candles = tr.calls_to("/api/v5/market/candles")
    assert len(candles) == 1 and candles[0]["params"] == {"instId": BTC, "bar": "15m", "limit": "300"}
    hist = tr.calls_to("/api/v5/market/history-candles")
    assert len(hist) == 22  # target=2500：22 页数据到 target 即停（不再多取 1 页空）
    assert all(c["params"]["instId"] == BTC and c["params"]["bar"] == "15m" for c in hist)
    assert all(c["params"]["limit"] == "100" for c in hist)
    afters = [int(c["params"]["after"]) for c in hist]
    assert afters == [B - (299 + 100 * k) * TF15 for k in range(22)]
    assert len(tr.calls) == 23  # 1 candles + 22 history；无 /public/instruments（adapter 直连）
    # 限速：每页（含最后空页）都 sleep 0.11s（≈ ≤18 请求/2s，低于 20/2s）
    assert len(sleeps) == 22 and all(abs(s - 0.11) < 1e-9 for s in sleeps)
    # progress：开始 (0,None) → 最新 300 → 每页累计 → 2500；全量第二参数为 None
    expected_progress = [(0, None), (300, None)] + [(300 + 100 * k, None) for k in range(1, 23)]
    assert progress == expected_progress


def test_get_history_klines_limit_and_max_bars(tmp_path):
    bars = make_bars(2500)

    def run(**kwargs):
        tr = FakeHttp(make_market_handler(bars))
        ex = make_adapter(tr, tmp_path)
        sleeps = []
        progress = []
        ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
        out = ex.get_history_klines(BTC, "15m", progress=lambda n, t: progress.append((n, t)), **kwargs)
        return ex, tr, out, sleeps, progress

    # limit=1500：target 1500 → 300 + 12×100；progress 含 target=1500
    ex, tr, out, sleeps, progress = run(limit=1500)
    assert len(out) == 1500 and out[-1]["time"] == B and out[0]["time"] == B - 1499 * TF15
    hist = tr.calls_to("/api/v5/market/history-candles")
    assert len(hist) == 12 and len(sleeps) == 12
    assert progress[0] == (0, 1500) and progress[-1] == (1500, 1500)
    assert all(t == 1500 for _n, t in progress)
    assert int(hist[0]["params"]["after"]) == B - 299 * TF15
    assert int(hist[-1]["params"]["after"]) == B - 1399 * TF15

    # 全量 + max_bars=1500：target 1500，progress 第二参数 None
    ex, tr, out, sleeps, progress = run(limit=None, max_bars=1500)
    assert len(out) == 1500 and len(tr.calls_to("/api/v5/market/history-candles")) == 12 and len(sleeps) == 12
    assert progress[0] == (0, None) and progress[-1] == (1500, None)

    # limit=5000 但 max_bars=1200 → target 1200（300 + 9×100）
    ex, tr, out, sleeps, progress = run(limit=5000, max_bars=1200)
    assert len(out) == 1200 and len(tr.calls_to("/api/v5/market/history-candles")) == 9 and len(sleeps) == 9
    assert progress[-1] == (1200, 1200)

    # limit 超大但 max_bars=2000 → 2000（300 + 17×100）
    ex, tr, out, sleeps, progress = run(limit=10 ** 7, max_bars=2000)
    assert len(out) == 2000 and len(tr.calls_to("/api/v5/market/history-candles")) == 17
    assert progress[-1] == (2000, 2000)

    # limit=1001 → 第 8 页只要 1 根
    ex, tr, out, sleeps, progress = run(limit=1001)
    hist = tr.calls_to("/api/v5/market/history-candles")
    assert len(out) == 1001 and len(hist) == 8 and len(sleeps) == 8
    assert [c["params"]["limit"] for c in hist] == ["100"] * 7 + ["1"]
    assert int(hist[-1]["params"]["after"]) == B - 999 * TF15

    # limit=0/负数/字符串 "all"/"*" 也走全量
    ex, tr, out, sleeps, progress = run(limit=0, max_bars=2500)
    assert len(out) == 2500 and progress[-1] == (2500, None)
    ex, tr, out, sleeps, progress = run(limit="ALL", max_bars=2500)
    assert len(out) == 2500 and progress[-1] == (2500, None)


def test_get_history_klines_cancel_progress_and_errors(tmp_path):
    bars = make_bars(2500)

    # ---- threading.Event：progress 到 600 时置位 → 返回 600 根（部分）
    tr = FakeHttp(make_market_handler(bars))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
    ev = threading.Event()
    seen = []

    def prog(n, target):
        seen.append((n, target))
        if n >= 600:
            ev.set()

    out = ex.get_history_klines(BTC, "15m", limit=None, max_bars=2500, progress=prog, cancel=ev)
    assert len(out) == 600 and out[-1]["time"] == B and out[0]["time"] == B - 599 * TF15
    assert len(tr.calls_to("/api/v5/market/history-candles")) == 3
    assert len(sleeps) == 3 and all(abs(s - 0.11) < 1e-9 for s in sleeps)
    assert [n for n, _t in seen] == [0, 300, 400, 500, 600]
    assert all(t is None for _n, t in seen)

    # ---- callable cancel：progress 到 400 时 state 置位 → 返回 400 根
    tr2 = FakeHttp(make_market_handler(bars))
    ex2 = make_adapter(tr2, tmp_path)
    ex2._history_sleep = lambda sec: None
    state = {"stop": False}

    def prog2(n, target):
        if n >= 400:
            state["stop"] = True

    out2 = ex2.get_history_klines(
        BTC, "15m", limit=None, max_bars=2500, progress=prog2, cancel=lambda: state["stop"]
    )
    assert len(out2) == 400 and out2[-1]["time"] == B and out2[0]["time"] == B - 399 * TF15
    assert len(tr2.calls_to("/api/v5/market/history-candles")) == 1

    # ---- 预先置位的 Event：立即返回 []，不发任何请求
    tr3 = FakeHttp(make_market_handler(bars))
    ex3 = make_adapter(tr3, tmp_path)
    sleeps3 = []
    ex3._history_sleep = lambda sec: sleeps3.append(sec)
    ev3 = threading.Event()
    ev3.set()
    prog3 = []
    out3 = ex3.get_history_klines(
        BTC, "15m", limit=None, max_bars=2500, progress=lambda n, t: prog3.append((n, t)), cancel=ev3
    )
    assert out3 == [] and tr3.calls == [] and sleeps3 == [] and prog3 == [(0, None)]

    # ---- 错误：非法 limit / 周期 / 空首包
    tr4 = FakeHttp(make_market_handler(bars))
    ex4 = make_adapter(tr4, tmp_path)
    with pytest.raises(ExchangeError) as ei:
        ex4.get_history_klines(BTC, "15m", limit="abc")
    assert ei.value.code == "INVALID_LIMIT"
    with pytest.raises(ExchangeError) as ei:
        ex4.get_history_klines(BTC, "15m", limit=True)
    assert ei.value.code == "INVALID_LIMIT"
    with pytest.raises(ExchangeError) as ei:
        ex4.get_history_klines(BTC, "2m", limit=1500)
    assert ei.value.code == "INVALID_TIMEFRAME"
    assert tr4.calls == []

    tr5 = FakeHttp(make_market_handler([]))  # 首包为空
    ex5 = make_adapter(tr5, tmp_path)
    sleeps5 = []
    ex5._history_sleep = lambda sec: sleeps5.append(sec)
    assert ex5.get_history_klines(BTC, "15m", limit=1500) == []
    assert len(tr5.calls_to("/api/v5/market/candles")) == 1
    assert tr5.calls_to("/api/v5/market/history-candles") == []
    assert sleeps5 == []


def test_get_history_klines_small_limit_keeps_old_get_klines_behavior(tmp_path):
    bars = make_bars(2500)
    tr = FakeHttp(make_market_handler(bars))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    ex._history_sleep = lambda sec: sleeps.append(sec)

    # limit<=1000：直接 get_klines（含未收盘末根；不 sleep；不进新分页逻辑）
    res = ex.get_history_klines(BTC, "15m", limit=420)
    old_calls = len(tr.calls)
    old = ex.get_klines(BTC, "15m", 420)
    assert res == old and len(res) == 420
    assert res[-1]["time"] == B  # adapter 原始结果含未收盘；DS 才剔除
    assert sleeps == []
    paths = [c["path"] for c in tr.calls[:old_calls]]
    assert paths == ["/api/v5/market/candles", "/api/v5/market/history-candles", "/api/v5/market/history-candles"]
    assert [c["params"]["limit"] for c in tr.calls[:old_calls]] == ["300", "100", "20"]
    # 旧 get_klines 上限不变：limit>1000 仍 clamp 1000（不含新分页 1500）
    assert len(ex.get_klines(BTC, "15m", 5000)) == 1000
    assert len(ex.get_klines(BTC, "15m", 100)) == 100
    # 小 limit 走 get_history_klines 也不 sleep
    tr2 = FakeHttp(make_market_handler(bars))
    ex2 = make_adapter(tr2, tmp_path)
    sleeps2 = []
    ex2._history_sleep = lambda sec: sleeps2.append(sec)
    small = ex2.get_history_klines(BTC, "15m", limit=300)
    assert len(small) == 300 and small[-1]["time"] == B and sleeps2 == []
    assert [c["path"] for c in tr2.calls] == ["/api/v5/market/candles"]


# ===========================================================================
# 8. 回测集成：source_display_name + 真实 okx 数据源路径（FakeHttp）
# ===========================================================================
class _HoldFactorEngine:
    def validate_scheme(self, scheme, known_symbols=None):
        return []

    def compute_series(self, scheme, klines):
        return {"close": [float(k["close"]) for k in klines]}

    def evaluate_bar(self, scheme, series, index):
        return {
            "flags": {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False},
            "action": "HOLD", "reasons": [], "conflict": False, "values": {"close": series["close"][index]},
        }


def _bt_risk():
    return {
        "max_order_notional": 1_000_000.0, "max_position_notional": 1_000_000.0, "max_drawdown_pct": 90.0,
        "stop_loss_enabled": False, "stop_loss_pct": 2.0, "take_profit_enabled": False, "take_profit_pct": 4.0,
        "circuit_breaker_enabled": True, "max_consecutive_losses": 99, "max_orders_per_minute": 1000,
        "max_price_deviation_pct": 50.0, "min_order_notional": 5.0, "breaker_cooldown_seconds": 300,
    }


def _bt_cfg():
    return {
        "initial_balance": 10000.0, "fee_rate": 0.0005, "slippage_bps": 2.0, "position_size_pct": 10.0,
        "leverage": 5.0, "bars": 50, "default_timeframe": "15m", "source": None, "max_equity_points": 400,
        "risk_free_rate": 0.0,
    }


def test_backtest_result_source_display_name_with_okx_source(tmp_path):
    bars = make_bars(2500)
    tr = FakeHttp(make_market_handler(bars))
    btc_meta = copy.deepcopy(META[BTC])
    btc_meta.setdefault("inst_type", "SWAP")
    btc_meta.setdefault("tradable", True)
    data_config = {
        "active": "okx",
        "sources": {
            "okx": {
                "transport": tr, "clock": lambda: NOW, "history_page_interval_sec": 0.0,
                "environment": "demo", "timeout_sec": 3.0,
            }
        },
    }
    engine = BacktestEngine(
        DataSourceRegistry(),
        _HoldFactorEngine(),
        _bt_risk(),
        _bt_cfg(),
        data_config,
        [btc_meta],
        logger=None,
        data_dir=tmp_path,
        live_config={"paper": {"leverage": 5.0}},
    )
    scheme = {"id": "okx_bt", "name": "OKX 实盘数据回测", "symbols": [BTC], "timeframe": "15m", "factors": [], "signals": {}}
    result = engine.run(scheme, timeframe="15m", bars=50)

    assert result["source"] == "okx"
    assert result["source_display_name"] == "OKX 实盘行情（同步实盘）"
    assert result["source_is_demo"] is False
    assert result["bars"] == 50 and result["symbols"] == [BTC] and result["timeframe"] == "15m"
    assert result["warnings"] == []
    assert result["trades"] == []  # HOLD 策略无交易
    # 既有字段仍完整
    for key in ("result_id", "scheme_id", "metrics", "equity_curve", "risk", "config", "created_at_ms"):
        assert key in result
    # 数据源路径：只走公开行情（instruments + candles）；DS 的 limit+1=51 拿满 50 根已收盘
    assert tr.calls_to("/api/v5/public/instruments")
    c = tr.calls_to("/api/v5/market/candles")
    assert c and c[0]["params"] == {"instId": BTC, "bar": "15m", "limit": "51"}
    assert not any(x["path"].startswith("/api/v5/account") or x["path"].startswith("/api/v5/trade") for x in tr.calls)


# ===========================================================================
# 9. v4.3.1/v4.4 时间窗并行（target>=8000 且周期<=1h；旧串行路径保持）
# ===========================================================================
def _parallel_run(bars, tmp_path, monkeypatch=False, **kwargs):
    tr = TrackingHttp(make_window_handler(bars, **kwargs.pop("handler_kwargs", {})))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    progress = []
    ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
    out = ex.get_history_klines(
        BTC, "15m", progress=lambda n, t: progress.append((n, t)), **kwargs
    )
    return ex, tr, out, sleeps, progress


def test_get_history_klines_parallel_full_30000_time_windows_throttle(tmp_path):
    bars = make_bars(30_000)
    ex, tr, out, sleeps, progress = _parallel_run(
        bars, tmp_path, limit=None, max_bars=30000, handler_kwargs={"delay": 0.02}
    )
    # 覆盖完整、无漏/无重复、升序；含最新未收盘 bar B
    assert len(out) == 30000
    assert [r["time"] for r in out] == [B - (29999 - i) * TF15 for i in range(30000)]
    assert out[0]["time"] == B - 29999 * TF15 and out[-1]["time"] == B
    assert out[-1]["time"] + TF15 > NOW  # 最新未收盘保留
    assert len({r["time"] for r in out}) == 30000
    assert all(out[i]["time"] < out[i + 1]["time"] for i in range(len(out) - 1))
    assert set(out[0].keys()) == {"time", "open", "high", "low", "close", "volume"}

    # 全部走 history-candles（并行不做初始 300 candles）；每个请求都带 after + before
    assert tr.calls_to("/api/v5/market/candles") == []
    assert tr.calls_to("/api/v5/public/instruments") == []
    calls = tr.calls_to("/api/v5/market/history-candles")
    assert calls and all("after" in c["params"] and "before" in c["params"] for c in calls)
    assert all(c["params"]["limit"] == "100" and c["params"]["bar"] == "15m" for c in calls)
    # 8 个时间窗：before 唯一分组；窗边界连续（相邻窗共享边界 bar → 全局去重）
    windows = {}
    for c in calls:
        windows.setdefault(int(c["params"]["before"]), []).append(int(c["params"]["after"]))
    assert len(windows) == 8
    spans = []
    for before, afters in windows.items():
        assert all(afters[i] > afters[i + 1] for i in range(len(afters) - 1))  # after 向更早递减
        w_lo = before + TF15  # 窗头（before=窗头前 1 根，防排他语义丢边界）
        w_hi = afters[0] - TF15  # 窗尾（after=窗尾后 1 根，防排他语义丢边界）
        spans.append((w_lo, w_hi))
    spans.sort()
    assert spans[0][0] == B - 30000 * TF15
    assert spans[-1][1] == B + TF15  # end_excl = 当前未收盘 bar 的下一根开盘
    for (lo1, hi1), (lo2, hi2) in zip(spans, spans[1:]):
        assert hi1 == lo2  # 时间窗无缝连续

    # 并行度：8 个 worker（test transport 延迟 20ms 以使请求重叠）
    assert tr.max_active >= 2 and tr.max_active <= 8

    # 全局限速：每个 history 请求前一次 sleep(0.11)；调用次数与请求数一致（无逐页双 sleep）
    assert len(sleeps) == len(calls)
    assert all(abs(s - 0.11) < 1e-9 for s in sleeps)
    assert 300 <= len(calls) <= 330  # ~30000/100 + 窗边界重叠页

    # progress：开始 (0,None) → 线程安全汇总（单调不减、≤target）→ 最终 (len,None)
    assert progress[0] == (0, None) and progress[-1] == (30000, None)
    ns = [n for n, _t in progress]
    assert ns == sorted(ns) and all(t is None for _n, t in progress)
    assert 2 <= len(progress) <= len(calls) + 2


def test_get_history_klines_parallel_limit_max_bars_and_serial_threshold(tmp_path):
    bars = make_bars(30_000)
    # 显式 limit=25000（>=8000 → 并行）→ 最后 25000 根（含最新未收盘）
    ex, tr, out, sleeps, progress = _parallel_run(bars, tmp_path, limit=25000)
    assert len(out) == 25000
    assert out[0]["time"] == B - 24999 * TF15 and out[-1]["time"] == B
    assert all("after" in c["params"] and "before" in c["params"] for c in tr.calls_to("/api/v5/market/history-candles"))
    assert progress[0] == (0, 25000) and progress[-1] == (25000, 25000)
    assert all(t == 25000 for _n, t in progress)
    assert len(sleeps) == len(tr.calls_to("/api/v5/market/history-candles"))

    # 全量 + max_bars=20000 → 并行、恰 20000 根；progress target=None
    ex, tr, out, sleeps, progress = _parallel_run(bars, tmp_path, limit=None, max_bars=20000)
    assert len(out) == 20000 and out[0]["time"] == B - 19999 * TF15 and out[-1]["time"] == B
    assert progress[0] == (0, None) and progress[-1] == (20000, None)

    # 显式 limit=30000 但 max_bars=25000 → target=25000（并行）
    ex, tr, out, sleeps, progress = _parallel_run(bars, tmp_path, limit=30000, max_bars=25000)
    assert len(out) == 25000 and progress[-1] == (25000, 25000)

    # 阈值边界（v4.4：8000）：limit=8000 并行；limit=7999 串行（无 before/无初始分窗；仍含最新未收盘）
    ex, tr, out, sleeps, progress = _parallel_run(bars, tmp_path, limit=8000)
    assert len(out) == 8000 and out[0]["time"] == B - 7999 * TF15 and out[-1]["time"] == B
    assert tr.calls_to("/api/v5/market/candles") == []
    assert tr.calls_to("/api/v5/market/history-candles")
    assert all("before" in c["params"] for c in tr.calls_to("/api/v5/market/history-candles"))
    assert progress[-1] == (8000, 8000)

    ex, tr, out, sleeps, progress = _parallel_run(bars, tmp_path, limit=7999)
    assert len(out) == 7999 and out[0]["time"] == B - 7998 * TF15 and out[-1]["time"] == B
    assert len(tr.calls_to("/api/v5/market/candles")) == 1  # 串行旧路径：初始 candles 300
    hist = tr.calls_to("/api/v5/market/history-candles")
    assert hist and all("before" not in c["params"] and "after" in c["params"] for c in hist)
    assert len(sleeps) == len(hist)
    assert progress[0] == (0, 7999) and progress[-1] == (7999, 7999)


def test_get_history_klines_parallel_16000_backtest_scale(tmp_path):
    """v4.4：16000 根回测数据（15m）走时间窗并行 —— 8 窗 × ~2000 根 ≈ 161 请求。"""
    bars = make_bars(30_000)
    # 给 mock HTTP 一点延迟，保证并行窗口线程在重负载机器上也能实际重叠（避免 max_active 偶发为 1）
    ex, tr, out, sleeps, progress = _parallel_run(
        bars, tmp_path, limit=16000, max_bars=300000, handler_kwargs={"delay": 0.01}
    )
    assert len(out) == 16000
    assert [r["time"] for r in out] == [B - (15999 - i) * TF15 for i in range(16000)]
    assert out[-1]["time"] == B and out[-1]["time"] + TF15 > NOW  # 含最新未收盘（DS 再剔除）
    assert len({r["time"] for r in out}) == 16000
    assert tr.calls_to("/api/v5/market/candles") == []
    calls = tr.calls_to("/api/v5/market/history-candles")
    assert calls and all("after" in c["params"] and "before" in c["params"] for c in calls)
    # 16000 → 8 窗（2001/2000 槽位/窗）→ 21+7×20 = 161 页
    before_vals = {int(c["params"]["before"]) for c in calls}
    assert len(before_vals) == 8
    assert 155 <= len(calls) <= 170
    assert len(sleeps) == len(calls) and all(abs(s - 0.11) < 1e-9 for s in sleeps)
    assert tr.max_active >= 2 and tr.max_active <= 8
    assert progress[0] == (0, 16000) and progress[-1] == (16000, 16000)
    assert all(t == 16000 for _n, t in progress)
    ns = [n for n, _t in progress]
    assert ns == sorted(ns)

    # 全量 limit=None + max_bars=16000（如 DS get_realtime(all)/controller all 传 16000）同样 8 窗并行
    ex, tr, out, sleeps, progress = _parallel_run(
        bars, tmp_path, limit=None, max_bars=16000, handler_kwargs={"delay": 0.01}
    )
    assert len(out) == 16000 and out[0]["time"] == B - 15999 * TF15 and out[-1]["time"] == B
    assert len({int(c["params"]["before"]) for c in tr.calls_to("/api/v5/market/history-candles")}) == 8
    assert progress[0] == (0, None) and progress[-1] == (16000, None)


@pytest.mark.parametrize(
    "before_inclusive,after_inclusive",
    [(True, False), (False, True), (True, True)],
)
def test_get_history_klines_parallel_window_inclusive_boundaries_dedupe(
    tmp_path, before_inclusive, after_inclusive
):
    """OKX before/after 包含/排他语义未知 → 窗边界多取 1 根 + 全局去重，任一语义都无漏无重。"""
    bars = make_bars(25_000)
    ex, tr, out, sleeps, progress = _parallel_run(
        bars,
        tmp_path,
        limit=None,
        max_bars=20000,
        handler_kwargs={
            "before_inclusive": before_inclusive,
            "after_inclusive": after_inclusive,
        },
    )
    assert len(out) == 20000
    assert [r["time"] for r in out] == [B - (19999 - i) * TF15 for i in range(20000)]
    assert out[-1]["time"] == B and out[-1]["time"] + TF15 > NOW
    assert len({r["time"] for r in out}) == 20000
    assert progress[-1] == (20000, None)
    hist = tr.calls_to("/api/v5/market/history-candles")
    assert hist and all("before" in c["params"] and "after" in c["params"] for c in hist)
    assert len(sleeps) == len(hist)


def test_get_history_klines_1d_full_stays_serial_not_parallel(tmp_path):
    """1d 即使 target>=8000 也保持原串行（v5.0：4h/6h/12h 已并行；1d 全历史仅约 2552 根，不浪费 16 窗空页）。"""
    day = 86_400_000
    end_open = (NOW // day) * day
    bars = make_bars(2500, end_open=end_open, tf_ms=day)
    tr = TrackingHttp(make_window_handler(bars, tf_ms=day))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    progress = []
    ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
    out = ex.get_history_klines(BTC, "1d", limit=None, progress=lambda n, t: progress.append((n, t)))
    assert len(out) == 2500
    assert out[-1]["time"] == end_open and out[0]["time"] == end_open - 2499 * day
    assert len(tr.calls_to("/api/v5/market/candles")) == 1  # 串行初始 300
    hist = tr.calls_to("/api/v5/market/history-candles")
    assert len(hist) == 23  # 22 数据页 + 1 空页
    assert all("before" not in c["params"] for c in hist)
    assert len(sleeps) == 23 and all(abs(s - 0.11) < 1e-9 for s in sleeps)
    assert progress[0] == (0, None) and progress[-1] == (2500, None)
    assert tr.max_active <= 1  # 串行（无线程并发）


def test_get_history_klines_parallel_4h_9000_scale(tmp_path):
    """v5.0：周期上限扩至 12h → 9000×4h 走时间窗并行（8 窗 × ~12 页），不再 90 页串行。"""
    tf = 4 * 3_600_000
    end_open = (NOW // tf) * tf
    bars = make_bars(9000, end_open=end_open, tf_ms=tf)
    tr = TrackingHttp(make_window_handler(bars, tf_ms=tf, delay=0.01))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    progress = []
    ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
    out = ex.get_history_klines(BTC, "4h", limit=9000, progress=lambda n, t: progress.append((n, t)))
    assert len(out) == 9000
    assert out[-1]["time"] == end_open and out[0]["time"] == end_open - 8999 * tf
    assert len({r["time"] for r in out}) == 9000
    assert tr.calls_to("/api/v5/market/candles") == []
    calls = tr.calls_to("/api/v5/market/history-candles")
    assert calls and all("after" in c["params"] and "before" in c["params"] for c in calls)
    assert len({int(c["params"]["before"]) for c in calls}) == 8  # 9000 → 8 窗
    assert 90 <= len(calls) <= 125  # 8 窗 × ~12 页（串行需 ~90 页/标的）
    assert len(sleeps) == len(calls) and all(abs(s - 0.11) < 1e-9 for s in sleeps)
    assert tr.max_active >= 2 and tr.max_active <= 8
    assert progress[0] == (0, 9000) and progress[-1] == (9000, 9000)


def test_get_history_klines_parallel_cancel_event_and_precancel(tmp_path):
    bars = make_bars(30_000)
    # 预先置位 Event / callable=True → 立即 []、零请求、无 sleep；progress 仅 (0,None)
    tr0 = TrackingHttp(make_window_handler(bars))
    ex0 = make_adapter(tr0, tmp_path)
    ev0 = threading.Event()
    ev0.set()
    seen0 = []
    out0 = ex0.get_history_klines(
        BTC, "15m", limit=None, max_bars=30000, progress=lambda n, t: seen0.append((n, t)), cancel=ev0
    )
    assert out0 == [] and tr0.calls == [] and seen0 == [(0, None)]
    assert ex0.get_history_klines(BTC, "15m", limit=None, max_bars=30000, cancel=lambda: True) == []
    assert tr0.calls == []

    # 运行中置位：progress 到 5000 时 set → 并行 worker 在当前请求后尽快停；返回部分、升序去重
    tr = TrackingHttp(make_window_handler(bars, delay=0.005))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
    ev = threading.Event()
    seen = []

    def prog(n, target):
        seen.append((n, target))
        if n >= 5000:
            ev.set()

    out = ex.get_history_klines(BTC, "15m", limit=None, max_bars=30000, progress=prog, cancel=ev)
    assert 5000 <= len(out) < 30000
    assert len({r["time"] for r in out}) == len(out)
    assert all(out[i]["time"] < out[i + 1]["time"] for i in range(len(out) - 1))
    assert out[-1]["time"] == B  # 已加载的最新端仍完整
    calls = tr.calls_to("/api/v5/market/history-candles")
    assert all("before" in c["params"] for c in calls)
    assert len(calls) < 150  # 远小于全量 ~304 页 → 取消生效
    assert len(calls) <= len(sleeps) <= len(calls) + 8  # 取消可能多 sleep 1 次/worker 后退出
    assert all(abs(s - 0.11) < 1e-9 for s in sleeps)
    assert seen[0] == (0, None) and seen[-1] == (len(out), None)
    ns = [n for n, _t in seen]
    assert ns == sorted(ns)
    assert tr.max_active >= 2


def test_get_history_klines_parallel_error_propagates_and_stops_workers(tmp_path):
    bars = make_bars(30_000)
    # 第 5 次 history 请求网络超时 → 原样映射 ExchangeConnectionError；abort 其余 worker
    tr = TrackingHttp(make_window_handler(bars, delay=0.01, fail_after=5))
    ex = make_adapter(tr, tmp_path)
    sleeps = []
    ex._history_sleep = lambda sec: sleeps.append(round(float(sec), 4))
    with pytest.raises(ExchangeConnectionError):
        ex.get_history_klines(BTC, "15m", limit=None, max_bars=30000)
    calls = tr.calls_to("/api/v5/market/history-candles")
    assert 5 <= len(calls) < 100  # 首错后取消未开始窗口/在途完成后尽快停 → 远小于全量 ~304 页
    assert len(calls) <= len(sleeps) <= len(calls) + 8
    assert all(abs(s - 0.11) < 1e-9 for s in sleeps)
    assert all("before" in c["params"] for c in calls)

    # 第 4 次 history 请求返回 OKX 50011 → ExchangeRateLimitError；同样快速停止、不吞错
    tr2 = TrackingHttp(make_window_handler(bars, delay=0.01, rate_limit_after=4))
    ex2 = make_adapter(tr2, tmp_path)
    sleeps2 = []
    ex2._history_sleep = lambda sec: sleeps2.append(round(float(sec), 4))
    with pytest.raises(ExchangeRateLimitError):
        ex2.get_history_klines(BTC, "15m", limit=None, max_bars=30000)
    calls2 = tr2.calls_to("/api/v5/market/history-candles")
    assert 4 <= len(calls2) < 100
    assert len(calls2) <= len(sleeps2) <= len(calls2) + 8
