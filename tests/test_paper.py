"""Paper 模拟交易所 + 适配器注册表/插件热加载 离线测试。"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tradingflow.adapters import (  # noqa: E402
    ExchangeError,
    ExchangeRegistry,
    OkxExchange,
    PaperExchange,
)
from tradingflow.timeframes import TF_MS, TIMEFRAMES, align_time  # noqa: E402

SYMBOLS = json.loads((ROOT / "config" / "symbols.json").read_text(encoding="utf-8"))["symbols"]
SYMBOL_IDS = [s["symbol"] for s in SYMBOLS]
META = {s["symbol"]: s for s in SYMBOLS}
LIVE = json.loads((ROOT / "config" / "live.json").read_text(encoding="utf-8"))
EXCHANGES = json.loads((ROOT / "config" / "exchanges.json").read_text(encoding="utf-8"))

# 1.8e12 是整小时/5m/15m/1m 对齐点；+30s 使所有周期末根都处于周期中段（有成交量）。
T0 = 1_800_000_030_000
B0 = 1_800_000_000_000  # 1m/5m/15m/1h/4h 对齐的桶起点；T0 = B0 + 30s
BTC = "BTC-USDT-SWAP"
ETH = "ETH-USDT-SWAP"
SOL = "SOL-USDT-SWAP"


class FakeClock:
    def __init__(self, ms: int = T0) -> None:
        self.ms = int(ms)

    def __call__(self) -> int:
        return self.ms

    def advance(self, ms: int) -> int:
        self.ms += int(ms)
        return self.ms


def base_config(**overrides):
    cfg = {
        "initial_balance": 100000.0,
        "leverage": 5.0,
        "taker_fee_rate": 0.0005,
        "maker_fee_rate": 0.0002,
        "time_scale": 1.0,
        "tick_interval_ms": 500,
        "slippage_bps": 0.8,
        "target_spread_bps": 1.6,
        "seed": 20261224,
    }
    cfg.update(overrides)
    return cfg


@pytest.fixture
def make_paper():
    created = []

    def _make(clock=None, auto_connect=True, **overrides):
        clock = clock if clock is not None else FakeClock(T0)
        cfg = base_config(**overrides)
        ex = PaperExchange(cfg, SYMBOLS, clock=clock)
        created.append(ex)
        if auto_connect:
            ex.connect()
        return ex, clock

    yield _make
    for ex in created:
        try:
            ex.disconnect()
        except Exception:
            pass


def prec(symbol):
    return int(META[symbol]["price_precision"])


def cs(symbol):
    return float(META[symbol]["contract_size"])


def advance(ex, clock, ms):
    clock.advance(ms)
    ex._simulate_to(clock.ms)


def wait_until(pred, timeout=3.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(interval)
    return pred()


def near(a, b, tol=1e-6):
    return abs(float(a) - float(b)) <= tol


# ===================================================================== 生命周期/配置
def test_metadata_and_connect_disconnect_lifecycle(make_paper):
    ex, clock = make_paper(auto_connect=False)
    assert ex.adapter_id == "paper"
    assert ex.environment == "simulated"
    assert ex.is_simulated is True and ex.is_real_money is False
    assert ex.is_connected() is False
    assert ex.server_time_ms() == clock.ms
    ex.connect()
    assert ex.is_connected() is True
    health = ex.health()
    assert health["connected"] is True and health["clock_mode"] == "simulated"
    assert health["server_time_ms"] == clock.ms
    assert health["tick_thread_alive"] is True
    assert health["symbols"] == 6
    thread = ex._thread
    assert thread is not None and thread.daemon is True and thread.is_alive()
    # 重复 connect：先停旧线程，再重置状态
    ex.connect()
    assert ex.is_connected() is True
    assert ex._thread is not thread
    time.sleep(0.02)
    assert not thread.is_alive()
    # disconnect 幂等
    ex.disconnect()
    ex.disconnect()
    assert ex.is_connected() is False
    assert ex._thread is None
    assert ex.health()["tick_thread_alive"] is False
    # 断开后仍可读取最后状态
    assert ex.get_ticker(BTC)["price"] > 0


def test_config_merge_variants():
    # 1) 直接 paper 参数
    ex1 = PaperExchange({"initial_balance": 12345.0, "leverage": 3.0}, SYMBOLS)
    assert ex1.initial_balance == 12345.0 and ex1.leverage == 3.0
    # 2) 带 paper 嵌套（live.json 的 paper 块）
    ex2 = PaperExchange({"paper": {"initial_balance": 23456.0, "leverage": 7.0}, "adapter_id": "paper"}, SYMBOLS)
    assert ex2.initial_balance == 23456.0 and ex2.leverage == 7.0
    # 3) 契约推荐：{**live.paper, **exchanges.adapters.paper}
    merged = {**LIVE["paper"], **EXCHANGES["adapters"]["paper"]}
    ex3 = PaperExchange(merged, SYMBOLS)
    assert ex3.initial_balance == LIVE["paper"]["initial_balance"]
    assert ex3.leverage == LIVE["paper"]["leverage"]
    assert ex3.taker_fee_rate == LIVE["paper"]["taker_fee_rate"]
    assert ex3.time_scale == LIVE["paper"]["time_scale"]
    assert ex3.tick_interval_ms == LIVE["paper"]["tick_interval_ms"]
    # 顶层字段覆盖嵌套（adapter 块不应覆盖 live.paper 的数值）
    ex4 = PaperExchange({"paper": {"initial_balance": 1.0}, "initial_balance": 2.0}, SYMBOLS)
    assert ex4.initial_balance == 2.0
    # 未知标的不会崩溃，只是没有该 symbol
    ex5 = PaperExchange({}, [])
    assert ex5.get_tickers() == {}
    with pytest.raises(ExchangeError) as ei:
        ex5.get_ticker(BTC)
    assert ei.value.code == "UNKNOWN_SYMBOL"


def test_symbols_none_or_dict_robustness():
    ex = PaperExchange({}, None)
    assert ex.get_tickers() == {}
    # symbols 顺序即 get_tickers 顺序
    ex2 = PaperExchange({}, list(reversed(SYMBOLS)))
    assert list(ex2.get_tickers().keys()) == list(reversed(SYMBOL_IDS))


# ===================================================================== 行情
def test_ticker_shape_and_spread(make_paper):
    ex, clock = make_paper()
    t = ex.get_ticker(BTC)
    required = {
        "symbol", "price", "bid", "ask", "change_pct_24h", "high_24h", "low_24h",
        "volume_24h", "ts", "simulated",
    }
    assert required.issubset(set(t.keys()))
    assert t["symbol"] == BTC and t["ts"] == clock.ms and t["simulated"] is True
    assert t["price"] == META[BTC]["reference_price"]  # 初始价 = 参考价
    half = LIVE["paper"]["target_spread_bps"] / 2.0 / 10000.0
    assert t["bid"] == round(t["price"] * (1 - half), prec(BTC))
    assert t["ask"] == round(t["price"] * (1 + half), prec(BTC))
    assert 0 < t["bid"] < t["price"] < t["ask"]
    assert t["high_24h"] >= t["price"] >= t["low_24h"]
    assert t["high_24h"] > t["low_24h"]
    assert t["volume_24h"] > 0
    assert -20 < t["change_pct_24h"] < 20
    # 所有配置标的
    tickers = ex.get_tickers()
    assert list(tickers.keys()) == SYMBOL_IDS
    for sym in SYMBOL_IDS:
        tk = tickers[sym]
        assert tk["symbol"] == sym
        assert tk["price"] > 0 and tk["bid"] < tk["price"] < tk["ask"]
        assert 0 < tk["low_24h"] <= tk["price"] <= tk["high_24h"]
        assert tk["low_24h"] < tk["high_24h"]
        assert tk["ts"] == clock.ms and tk["simulated"] is True
        assert tk["volume_24h"] > 0
    # 子集
    subset = ex.get_tickers([ETH, SOL])
    assert list(subset.keys()) == [ETH, SOL]
    with pytest.raises(ExchangeError) as ei:
        ex.get_tickers(["NOPE-USDT-SWAP"])
    assert ei.value.code == "UNKNOWN_SYMBOL"


def test_ticker_24h_stats_consistent_with_1h_klines(make_paper):
    ex, clock = make_paper()
    now = clock.ms
    for sym in SYMBOL_IDS:
        t = ex.get_ticker(sym)
        bars = ex.get_klines(sym, "1h", 30)
        horizon = now - 24 * 3_600_000
        past = [b for b in bars if b["time"] + 3_600_000 <= horizon]
        window = [b for b in bars if b["time"] + 3_600_000 > horizon]
        assert past, "30 根 1h 应覆盖 24h 前"
        open24 = past[-1]["close"]
        expected_high = max([b["high"] for b in window] + [t["price"]])
        expected_low = min([b["low"] for b in window] + [t["price"]])
        expected_vol = round(sum(b["volume"] for b in window), 4)
        assert t["high_24h"] == round(expected_high, prec(sym))
        assert t["low_24h"] == round(expected_low, prec(sym))
        assert near(t["volume_24h"], expected_vol, 1e-3)
        expected_change = round((t["price"] / open24 - 1) * 100, 4)
        assert near(t["change_pct_24h"], expected_change, 1e-3)
        assert t["change_pct_24h"] != 0.0


def test_lazy_history_generation_per_symbol_timeframe(make_paper):
    ex, clock = make_paper()
    assert len(ex._klines) == 0
    k = ex.get_klines(BTC, "1m", 20)
    assert len(k) == 20 and len(ex._klines) == 1
    assert (BTC, "1m") in ex._klines
    assert (BTC, "5m") not in ex._klines
    ex.get_klines(ETH, "5m", 10)
    assert len(ex._klines) == 2
    # 缓存命中：重复请求不会重新生成（对象内容一致）
    assert ex.get_klines(BTC, "1m", 20) == k
    # health 暴露缓存序列数
    assert ex.health()["cached_series"] == 2


def test_klines_all_symbols_and_timeframes(make_paper):
    ex, clock = make_paper()
    for sym in SYMBOL_IDS:
        for tf in TIMEFRAMES:
            bars = ex.get_klines(sym, tf, 60)
            assert len(bars) == 60, (sym, tf)
            assert set(bars[0].keys()) == {"time", "open", "high", "low", "close", "volume"}
            tf_ms = TF_MS[tf]
            for i, bar in enumerate(bars):
                assert bar["time"] == align_time(bar["time"], tf)
                assert bar["high"] >= max(bar["open"], bar["close"])
                assert bar["low"] <= min(bar["open"], bar["close"])
                assert bar["low"] > 0 and bar["volume"] > 0
                assert all(isinstance(bar[k], float) for k in ("open", "high", "low", "close", "volume"))
                if i > 0:
                    assert bar["time"] - bars[i - 1]["time"] == tf_ms
            # 末根 = 当前周期（未收盘），收盘=当前价=ticker.price
            assert bars[-1]["time"] == align_time(clock.ms, tf)
            ticker = ex.get_ticker(sym)
            assert bars[-1]["close"] == ticker["price"]
            assert bars[-1]["high"] >= bars[-1]["close"] >= bars[-1]["low"]
            # 历史连续：每根 open == 上一根 close
            for i in range(1, len(bars)):
                assert bars[i]["open"] == bars[i - 1]["close"], (sym, tf, i)
    # 返回副本：修改不影响缓存
    k1 = ex.get_klines(BTC, "1m", 10)
    k1[-1]["close"] = -123.0
    k1[0]["volume"] = -1.0
    k2 = ex.get_klines(BTC, "1m", 10)
    assert k2[-1]["close"] > 0 and k2[0]["volume"] > 0


def test_history_seed_and_price_levels_reasonable(make_paper):
    for sym in SYMBOL_IDS:
        ex, clock = make_paper()
        ref = META[sym]["reference_price"]
        vol = META[sym]["volatility"]
        bars = ex.get_klines(sym, "1m", 300)
        closes = [b["close"] for b in bars]
        assert min(closes) > ref * 0.6 and max(closes) < ref * 1.45, sym
        assert abs(sum(closes) / len(closes) / ref - 1) < 0.15, sym
        returns = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
        assert max(returns) - min(returns) > 0, sym
        # 1m 历史波动与配置量级相符（合成数据不要求精确）
        stdev = (sum(r * r for r in returns) / len(returns)) ** 0.5
        assert stdev < vol * 3.0, (sym, stdev, vol)
        assert min(b["low"] for b in bars) > 0
        for hourly in (ex.get_klines(sym, "1h", 200),):
            assert min(b["low"] for b in hourly) > ref * 0.55
            assert max(b["high"] for b in hourly) < ref * 1.6
        # 日线不要发散到离谱
        daily = ex.get_klines(sym, "1d", 120)
        assert min(b["low"] for b in daily) > ref * 0.45
        assert max(b["high"] for b in daily) < ref * 2.1
        # 成交量量级与 base_volume 匹配（1m ≈ base_volume * 时间因子）
        median_vol = sorted(b["volume"] for b in bars)[len(bars) // 2]
        assert median_vol > META[sym]["base_volume"] * 0.1
        assert median_vol < META[sym]["base_volume"] * 5.0


def test_klines_growing_limit_is_tail_consistent(make_paper):
    ex, clock = make_paper()
    small = ex.get_klines(BTC, "5m", 40)
    big = ex.get_klines(BTC, "5m", 300)
    assert len(small) == 40 and len(big) == 300
    assert big[-40:] == small
    # limit=1 只返回当前周期根
    one = ex.get_klines(BTC, "5m", 1)
    assert len(one) == 1 and one[0]["time"] == align_time(clock.ms, "5m")
    # limit<=0 → 空；超过 1000 截断为 1000
    assert ex.get_klines(BTC, "1m", 0) == []
    assert len(ex.get_klines(BTC, "1m", 5000)) == 1000
    # 非法参数
    with pytest.raises(ExchangeError) as ei:
        ex.get_klines(BTC, "2m", 10)
    assert ei.value.code == "INVALID_TIMEFRAME"
    with pytest.raises(ExchangeError) as ei:
        ex.get_klines("NOPE-USDT-SWAP", "1m", 10)
    assert ei.value.code == "UNKNOWN_SYMBOL"
    with pytest.raises(ExchangeError) as ei:
        ex.get_klines(BTC, "1m", "abc")
    assert ei.value.code == "INVALID_LIMIT"


def test_history_deterministic_across_instances(make_paper):
    a, _ = make_paper(seed=42)
    b, _ = make_paper(seed=42)
    c, _ = make_paper(seed=43)
    for tf in ("1m", "15m", "1h", "1d"):
        assert a.get_klines(BTC, tf, 80) == b.get_klines(BTC, tf, 80)
    assert a.get_klines(BTC, "1m", 80) != c.get_klines(BTC, "1m", 80)
    # 初始 24h 统计与预置逐笔也确定
    assert a.get_ticker(BTC) == b.get_ticker(BTC)
    assert a.get_recent_trades(BTC, 30) == b.get_recent_trades(BTC, 30)


def test_tick_updates_live_bar_and_ticker_consistency(make_paper):
    ex, clock = make_paper()
    p0 = ex.get_ticker(BTC)["price"]
    k0 = ex.get_klines(BTC, "1m", 60)
    vol0 = k0[-1]["volume"]
    advance(ex, clock, 10_000)  # 20 步；仍在同一 1m 周期（T0+30s → +40s）
    p1 = ex.get_ticker(BTC)["price"]
    k1 = ex.get_klines(BTC, "1m", 60)
    assert p1 != p0
    assert k1[-1]["time"] == k0[-1]["time"] == align_time(clock.ms, "1m")
    assert k1[-1]["close"] == p1
    assert k1[-1]["high"] >= max(p0, p1)
    assert k1[-1]["low"] <= min(p0, p1)
    assert k1[-1]["volume"] > vol0
    assert ex.get_ticker(BTC)["ts"] == clock.ms
    assert ex.health()["tick_count"] == 20
    # 未缓存的周期不会因 tick 被生成
    assert (BTC, "5m") not in ex._klines
    # 每个 ticker 的价格都等于对应 K 线末根收盘
    for sym in SYMBOL_IDS:
        tk = ex.get_ticker(sym)
        bar = ex.get_klines(sym, "1m", 5)[-1]
        assert bar["close"] == tk["price"]


def test_bucket_rollover_appends_and_cross_timeframe_last_close(make_paper):
    ex, clock = make_paper()
    ex.get_klines(BTC, "5m", 10)
    p_before = ex.get_ticker(BTC)["price"]
    k_before = ex.get_klines(BTC, "1m", 10)
    assert k_before[-1]["time"] == B0
    # 走到下一个 1m 周期前的最后一个 500ms 步（t = T0 + 29_500）
    advance(ex, clock, 29_500)
    p59 = ex.get_ticker(BTC)["price"]
    k59 = ex.get_klines(BTC, "1m", 10)
    assert k59[-1]["time"] == B0 and k59[-1]["close"] == p59
    assert p59 != p_before
    # 再走一步，跨过 1m 边界（t = T0 + 30_000）
    advance(ex, clock, 500)
    p60 = ex.get_ticker(BTC)["price"]
    k60 = ex.get_klines(BTC, "1m", 10)
    assert k60[-2]["time"] == B0
    assert k60[-2]["close"] == p59
    assert k60[-1]["time"] == B0 + 60_000
    assert k60[-1]["open"] == p59
    assert k60[-1]["close"] == p60
    assert k60[-1]["high"] >= max(p59, p60) and k60[-1]["low"] <= min(p59, p60)
    assert len(k60) == 10
    # 5m 周期尚未切：末根仍为 T0，但收盘已跟上当前价
    k5 = ex.get_klines(BTC, "5m", 5)
    assert k5[-1]["time"] == B0
    assert k5[-1]["close"] == p60
    # 再走到 5m 边界（T0+30s + 270s = 5m 对齐点 + 0? T0=整5m+30s → 边界在 +270s）
    advance(ex, clock, 270_000)
    p5 = ex.get_ticker(BTC)["price"]
    k5b = ex.get_klines(BTC, "5m", 5)
    assert k5b[-2]["time"] == B0
    assert k5b[-1]["time"] == B0 + 300_000
    assert k5b[-1]["open"] == k5b[-2]["close"]
    assert k5b[-1]["close"] == p5
    for sym in SYMBOL_IDS:
        assert ex.get_klines(sym, "1m", 3)[-1]["close"] == ex.get_ticker(sym)["price"]
        assert ex.get_klines(sym, "5m", 3)[-1]["close"] == ex.get_ticker(sym)["price"]


# ===================================================================== 盘口/逐笔
def test_orderbook_shape_sorting_and_best_prices(make_paper):
    ex, clock = make_paper()
    for sym in SYMBOL_IDS:
        tk = ex.get_ticker(sym)
        ob = ex.get_orderbook(sym, 10)
        assert ob["symbol"] == sym and ob["simulated"] is True and ob["ts"] == clock.ms
        assert len(ob["asks"]) == 10 and len(ob["bids"]) == 10
        ask_prices = [lvl["price"] for lvl in ob["asks"]]
        bid_prices = [lvl["price"] for lvl in ob["bids"]]
        assert ask_prices == sorted(ask_prices) and len(set(ask_prices)) == 10
        assert bid_prices == sorted(bid_prices, reverse=True) and len(set(bid_prices)) == 10
        assert ask_prices[0] == tk["ask"] and bid_prices[0] == tk["bid"]
        assert all(lvl["size"] > 0 for lvl in ob["asks"] + ob["bids"])
        assert all(lvl["price"] > 0 for lvl in ob["asks"] + ob["bids"])
        assert max(bid_prices) < min(ask_prices)
    ob5 = ex.get_orderbook(BTC, 5)
    assert len(ob5["asks"]) == 5 and len(ob5["bids"]) == 5
    ob1 = ex.get_orderbook(BTC, 1)
    assert len(ob1["asks"]) == 1
    with pytest.raises(ExchangeError) as ei:
        ex.get_orderbook("NOPE-USDT-SWAP")
    assert ei.value.code == "UNKNOWN_SYMBOL"


def test_recent_trades_shape_order_and_growth(make_paper):
    ex, clock = make_paper()
    trades = ex.get_recent_trades(BTC, 30)
    assert len(trades) == 30
    required = {"id", "symbol", "price", "size", "side", "ts"}
    assert set(trades[0].keys()) == required
    ids = [t["id"] for t in trades]
    assert len(set(ids)) == 30
    assert all(t["side"] in ("buy", "sell") for t in trades)
    assert all(t["price"] > 0 and t["size"] > 0 for t in trades)
    assert [t["ts"] for t in trades] == sorted(t["ts"] for t in trades)
    assert all(t["ts"] < clock.ms for t in trades)
    assert all(t["symbol"] == BTC for t in trades)
    ref = META[BTC]["reference_price"]
    assert all(abs(t["price"] / ref - 1) < 0.02 for t in trades)
    # 默认/上限
    assert len(ex.get_recent_trades(BTC, 60)) == 60
    assert ex.get_recent_trades(BTC, 0) == []
    # tick 后新增逐笔，时间继续递增
    last_ts = trades[-1]["ts"]
    advance(ex, clock, 10_000)
    newer = ex.get_recent_trades(BTC, 30)
    assert len(newer) == 30
    assert newer[-1]["ts"] > last_ts
    assert [t["ts"] for t in newer] == sorted(t["ts"] for t in newer)
    assert all(t["price"] > 0 for t in newer)
    # 与当前价大致同量级
    px = ex.get_ticker(BTC)["price"]
    assert all(abs(t["price"] / px - 1) < 0.02 for t in newer[-10:])


# ===================================================================== 账户/持仓
def test_market_open_long_accounting(make_paper):
    cfg = base_config(initial_balance=10000.0)
    ex = PaperExchange(cfg, SYMBOLS, clock=FakeClock(T0))
    ex.connect()
    try:
        tk = ex.get_ticker(BTC)
        qty = 0.05
        sym_meta = META[BTC]
        order = ex.place_order(
            {
                "symbol": BTC,
                "side": "buy",
                "order_type": "market",
                "qty": qty,
                "reduce_only": False,
                "client_order_id": "myOrder01",
                "source": "strategy",
                "reason": "unit-test",
            }
        )
        expected_fill = round(tk["ask"] * (1 + cfg["slippage_bps"] / 10000.0), prec(BTC))
        expected_fee = round(expected_fill * qty * cfg["taker_fee_rate"], 10)
        assert order["id"].startswith("paper_") and order["client_order_id"] == "myOrder01"
        assert order["side"] == "buy" and order["order_type"] == "market"
        assert order["qty"] == qty and order["filled_qty"] == qty
        assert order["lots"] == round(qty / sym_meta["contract_size"], 8)
        assert order["price"] is None
        assert order["avg_price"] == expected_fill
        assert order["fee"] == expected_fee
        assert order["status"] == "filled"
        assert order["reduce_only"] is False and order["position_side"] is None
        assert order["source"] == "strategy" and order["reason"] == "unit-test"
        assert order["created_at"] == T0 and order["updated_at"] == T0
        assert order["simulated"] is True and order["realized_pnl"] == 0.0

        bal = ex.get_balance()
        assert bal["currency"] == "USDT" and bal["simulated"] is True
        expected_balance = round(10000.0 - expected_fee, 10)
        assert near(bal["balance"], expected_balance, 1e-8)
        margin = qty * expected_fill / cfg["leverage"]
        upnl = (tk["price"] - expected_fill) * qty
        assert near(bal["margin_used"], margin, 1e-6)
        assert near(bal["unrealized_pnl"], upnl, 1e-6)
        assert near(bal["equity"], expected_balance + upnl, 1e-6)
        assert near(bal["available"], bal["equity"] - margin, 1e-6)
        assert bal["available"] < bal["equity"] and bal["available"] > 0

        positions = ex.get_positions()
        assert len(positions) == 1
        pos = positions[0]
        assert set(pos.keys()) == {
            "symbol", "side", "qty", "lots", "entry_price", "mark_price", "unrealized_pnl",
            "unrealized_pnl_pct", "leverage", "margin", "opened_at", "liquidation_price", "simulated",
        }
        assert pos["symbol"] == BTC and pos["side"] == "long"
        assert pos["qty"] == qty and near(pos["lots"], qty / sym_meta["contract_size"], 1e-8)
        assert pos["entry_price"] == expected_fill and pos["mark_price"] == tk["price"]
        assert near(pos["unrealized_pnl"], upnl, 1e-6)
        assert near(pos["unrealized_pnl_pct"], upnl / margin * 100.0, 1e-3)
        assert pos["leverage"] == cfg["leverage"] and near(pos["margin"], margin, 1e-6)
        assert pos["opened_at"] == T0 and pos["simulated"] is True
        assert 0 < pos["liquidation_price"] < expected_fill

        # 订单可查，字段与返回一致
        again = ex.get_order(order["id"])
        assert again == order
        assert ex.get_order("myOrder01")["id"] == order["id"]  # client_order_id 兜底
        assert ex.get_open_orders() == []
        assert ex.get_recent_orders()[0]["id"] == order["id"]
    finally:
        ex.disconnect()


def test_market_short_add_position_weighted_entry_and_opposite_rejection(make_paper):
    ex, clock = make_paper(initial_balance=100000.0)
    t1 = ex.get_ticker(ETH)
    q1 = 0.2  # ETH ctVal/cs = 0.1
    o1 = ex.place_order({"symbol": ETH, "side": "sell", "order_type": "market", "qty": q1})
    fill1 = round(t1["bid"] * (1 - 0.00008), prec(ETH))
    assert o1["avg_price"] == fill1 and o1["status"] == "filled"
    pos = ex.get_positions()[0]
    assert pos["side"] == "short" and pos["qty"] == q1 and pos["entry_price"] == fill1
    opened_at = pos["opened_at"]
    bal1 = ex.get_balance()

    advance(ex, clock, 5_000)
    t2 = ex.get_ticker(ETH)
    q2 = 0.3
    o2 = ex.place_order({"symbol": ETH, "side": "sell", "order_type": "market", "qty": q2})
    fill2 = round(t2["bid"] * (1 - 0.00008), prec(ETH))
    assert o2["avg_price"] == fill2 and o2["status"] == "filled"
    pos = ex.get_positions()[0]
    assert pos["side"] == "short"
    assert near(pos["qty"], q1 + q2, 1e-9)
    expected_entry = (q1 * fill1 + q2 * fill2) / (q1 + q2)
    assert near(pos["entry_price"], expected_entry, 1e-6)
    assert near(pos["lots"], (q1 + q2) / cs(ETH), 1e-6)
    assert pos["opened_at"] == opened_at
    assert pos["mark_price"] == t2["price"]
    expected_upnl = (expected_entry - t2["price"]) * (q1 + q2)
    assert near(pos["unrealized_pnl"], expected_upnl, 1e-6)
    bal2 = ex.get_balance()
    expected_balance = round(100000.0 - round(fill1 * q1 * 0.0005, 10) - round(fill2 * q2 * 0.0005, 10), 10)
    assert near(bal2["balance"], expected_balance, 1e-8)
    assert near(bal2["margin_used"], (q1 + q2) * expected_entry / 5.0, 1e-6)
    assert near(bal2["equity"], bal2["balance"] + expected_upnl, 1e-6)
    assert near(bal2["available"], bal2["equity"] - bal2["margin_used"], 1e-6)
    assert bal2["balance"] < bal1["balance"]

    # 非 reduce_only 反向开仓拒绝（即使数量小于持仓）
    before = ex.get_positions()[0]
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": ETH, "side": "buy", "order_type": "market", "qty": 0.01})
    assert ei.value.code == "OPPOSITE_POSITION"
    assert "已有反向持仓" in ei.value.message
    assert ex.get_positions()[0] == before
    assert ex.get_balance() == bal2  # 未产生任何费用/余额变化
    # 非 reduce_only 限价反向同样拒绝
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": ETH, "side": "buy", "order_type": "limit", "qty": 0.1, "price": before["mark_price"] * 0.9})
    assert ei.value.code == "OPPOSITE_POSITION"
    assert ex.get_open_orders() == []


def test_reduce_only_close_long_realizes_pnl_and_truncates(make_paper):
    ex, clock = make_paper(initial_balance=10000.0)
    tk = ex.get_ticker(BTC)
    qty = 0.05
    o_open = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": qty})
    entry = o_open["avg_price"]
    fee_open = o_open["fee"]
    advance(ex, clock, 12_000)
    tk2 = ex.get_ticker(BTC)
    bal_before = ex.get_balance()
    # 请求数量大于持仓 → 截断为持仓量
    o_close = ex.place_order(
        {"symbol": BTC, "side": "sell", "order_type": "market", "qty": 9.0, "reduce_only": True, "position_side": "long", "source": "risk_stop", "reason": "stop"}
    )
    fill = round(tk2["bid"] * (1 - 0.00008), prec(BTC))
    realized = (fill - entry) * qty
    fee_close = round(fill * qty * 0.0005, 10)
    assert o_close["qty"] == qty and o_close["filled_qty"] == qty
    assert o_close["avg_price"] == fill and o_close["fee"] == fee_close
    assert o_close["status"] == "filled" and o_close["reduce_only"] is True
    assert o_close["position_side"] == "long"
    assert o_close["source"] == "risk_stop" and o_close["reason"] == "stop"
    assert near(o_close["realized_pnl"], realized, 1e-6)
    assert ex.get_positions() == []
    bal = ex.get_balance()
    assert near(bal["balance"], bal_before["balance"] + realized - fee_close, 1e-6)
    assert bal["margin_used"] == 0 and bal["unrealized_pnl"] == 0
    assert near(bal["equity"], bal["balance"], 1e-9) and near(bal["available"], bal["equity"], 1e-9)
    # 已无持仓 → NO_POSITION（不会改动余额）
    for req in (
        {"side": "sell", "reduce_only": True, "position_side": "long", "qty": 0.01},
        {"side": "buy", "reduce_only": True, "position_side": "short", "qty": 0.01},
        {"side": "sell", "reduce_only": True, "qty": 0.01},
    ):
        with pytest.raises(ExchangeError) as ei:
            ex.place_order({"symbol": BTC, "order_type": "market", **req})
        assert ei.value.code == "NO_POSITION", req
    assert ex.get_balance() == bal
    # 平仓后可以反向开仓
    o_short = ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": qty})
    assert o_short["status"] == "filled"
    assert ex.get_positions()[0]["side"] == "short"


def test_reduce_only_wrong_direction_and_partial_close_position(make_paper):
    ex, clock = make_paper(initial_balance=100000.0)
    qty = 0.1
    o = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": qty})
    entry = o["avg_price"]
    opened_at = ex.get_positions()[0]["opened_at"]
    # 方向错误：持多时用 buy reduce_only（目标 short）/ 或 sell + position_side=short
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01, "reduce_only": True, "position_side": "long"})
    assert ei.value.code == "NO_POSITION"
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.01, "reduce_only": True, "position_side": "short"})
    assert ei.value.code == "NO_POSITION"
    # 部分平仓（reduce_only 卖 0.05）
    advance(ex, clock, 3_000)
    tk = ex.get_ticker(BTC)
    part = ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "long"})
    fill = round(tk["bid"] * (1 - 0.00008), prec(BTC))
    assert part["avg_price"] == fill and near(part["realized_pnl"], (fill - entry) * 0.05, 1e-6)
    pos = ex.get_positions()[0]
    assert near(pos["qty"], 0.05, 1e-9) and pos["entry_price"] == entry and pos["opened_at"] == opened_at
    assert near(pos["margin"], 0.05 * entry / 5.0, 1e-6)
    # close_position 支持部分 lots（BTC cs=0.01 → lots=1 → qty=0.01）
    o2 = ex.close_position(BTC, "long", lots=1.0)
    assert o2["reduce_only"] is True and o2["position_side"] == "long" and o2["side"] == "sell"
    assert near(o2["qty"], 0.01, 1e-9)
    assert near(ex.get_positions()[0]["qty"], 0.04, 1e-9)
    # 默认 close_position 全平
    o3 = ex.close_position(BTC, "long")
    assert near(o3["qty"], 0.04, 1e-9)
    assert ex.get_positions() == []
    with pytest.raises(ExchangeError) as ei:
        ex.close_position(BTC, "long")
    assert ei.value.code == "NO_POSITION"
    # 错误方向的 close_position 也 NO_POSITION
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.02})
    with pytest.raises(ExchangeError) as ei:
        ex.close_position(BTC, "short")
    assert ei.value.code == "NO_POSITION"


def test_insufficient_margin_rejects_without_state_change(make_paper):
    ex, clock = make_paper(initial_balance=1000.0, leverage=5.0)
    before = ex.get_balance()
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 1.0})
    assert ei.value.code == "INSUFFICIENT_MARGIN"
    assert ex.get_balance() == before
    assert ex.get_positions() == [] and ex.get_open_orders() == []
    assert ex.get_recent_orders() == []
    # 限价挂单同样先校验保证金（虽然挂单不冻结保证金）
    price = ex.get_ticker(BTC)["price"]
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 1.0, "price": round(price * 0.9, 1)})
    assert ei.value.code == "INSUFFICIENT_MARGIN"
    assert ex.get_open_orders() == [] and ex.get_balance() == before
    # 小额可开：1000 资金、5 倍杠杆，0.05 BTC × 68250 ≈ 3412 名义 → 保证金 ~683 + fee < 1000
    ok = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ok["status"] == "filled"
    bal = ex.get_balance()
    assert bal["available"] >= 0 and bal["margin_used"] > 0
    # 再开同向保证金不足
    with pytest.raises(ExchangeError) as ei:
        ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    assert ei.value.code == "INSUFFICIENT_MARGIN"
    assert ex.get_positions()[0]["qty"] == 0.05


# ===================================================================== 限价单
def test_limit_order_rests_then_cancel_and_lookup_errors(make_paper):
    ex, clock = make_paper(initial_balance=100000.0)
    tk = ex.get_ticker(BTC)
    price = tk["price"]
    limit_px = round(price * 0.97, prec(BTC))
    assert limit_px < tk["bid"]
    before = ex.get_balance()
    order = ex.place_order(
        {
            "symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.05, "price": limit_px,
            "client_order_id": "limitBuy01", "source": "manual", "reason": "grid",
        }
    )
    assert order["status"] == "open"
    assert order["price"] == limit_px and order["avg_price"] == 0.0
    assert order["filled_qty"] == 0.0 and order["fee"] == 0.0
    assert order["qty"] == 0.05 and order["lots"] == 5.0
    assert order["created_at"] == T0 and order["updated_at"] == T0
    assert order["reduce_only"] is False and order["position_side"] is None
    assert order["source"] == "manual" and order["reason"] == "grid"
    # 不冻结保证金/余额，不产生持仓
    assert ex.get_balance() == before
    assert ex.get_positions() == []
    assert [o["id"] for o in ex.get_open_orders(BTC)] == [order["id"]]
    assert ex.get_open_orders(ETH) == []
    assert ex.get_open_orders("NOPE-USDT-SWAP") == []
    assert ex.get_order(order["id"])["status"] == "open"
    assert ex.get_order("limitBuy01")["id"] == order["id"]
    # 撤单
    canceled = ex.cancel_order(order["id"])
    assert canceled["status"] == "canceled"
    assert ex.get_open_orders() == []
    assert ex.get_order(order["id"])["status"] == "canceled"
    assert ex.get_recent_orders()[0]["status"] == "canceled"
    # 已终态 → ORDER_NOT_CANCELABLE；未知 → ORDER_NOT_FOUND
    with pytest.raises(ExchangeError) as ei:
        ex.cancel_order(order["id"])
    assert ei.value.code == "ORDER_NOT_CANCELABLE"
    with pytest.raises(ExchangeError) as ei:
        ex.cancel_order("paper_does_not_exist")
    assert ei.value.code == "ORDER_NOT_FOUND"
    with pytest.raises(ExchangeError) as ei:
        ex.get_order("paper_does_not_exist")
    assert ei.value.code == "ORDER_NOT_FOUND"
    with pytest.raises(ExchangeError) as ei:
        ex.cancel_order(order["id"], symbol=ETH)
    assert ei.value.code == "ORDER_NOT_CANCELABLE"
    # 按 client_order_id 撤单
    o2 = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02, "price": limit_px, "client_order_id": "limitBuy02"})
    assert ex.cancel_order("limitBuy02")["id"] == o2["id"]
    assert ex.get_open_orders() == []
    # 撤单不改变余额
    assert ex.get_balance() == before


def test_limit_order_immediate_fill_at_better_price(make_paper):
    ex, clock = make_paper(initial_balance=100000.0)
    tk = ex.get_ticker(BTC)
    price = tk["price"]
    buy_limit = round(price * 1.001, prec(BTC))
    assert buy_limit > tk["ask"]
    o = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02, "price": buy_limit})
    assert o["status"] == "filled" and o["price"] == buy_limit
    assert o["avg_price"] == tk["ask"]  # 成交价取更优的 ask（<= limit）
    assert o["avg_price"] <= o["price"]
    assert o["fee"] == round(tk["ask"] * 0.02 * 0.0005, 10)
    assert ex.get_positions()[0]["entry_price"] == tk["ask"]
    assert ex.get_open_orders() == []

    # 卖单：在另一标的（无持仓）下可立即成交的限价卖单 → 开空，成交价取更优 bid
    t2 = ex.get_ticker(ETH)
    sell_limit = round(t2["price"] * 0.999, prec(ETH))
    assert sell_limit < t2["bid"]
    s = ex.place_order({"symbol": ETH, "side": "sell", "order_type": "limit", "qty": 0.2, "price": sell_limit})
    assert s["status"] == "filled"
    assert s["avg_price"] == t2["bid"]  # 更优（>= limit）
    assert s["avg_price"] >= s["price"]
    eth_pos = [p for p in ex.get_positions() if p["symbol"] == ETH][0]
    assert eth_pos["side"] == "short"

    # 限价买单恰好等于 ask 也立即成交
    t3 = ex.get_ticker(SOL)
    eq = ex.place_order({"symbol": SOL, "side": "buy", "order_type": "limit", "qty": 1.0, "price": t3["ask"]})
    assert eq["status"] == "filled" and eq["avg_price"] == t3["ask"]


def test_resting_limit_fills_on_tick_with_maker_fee(make_paper):
    ex, clock = make_paper(initial_balance=100000.0)
    tk = ex.get_ticker(BTC)
    limit_px = round(tk["price"] * 0.97, prec(BTC))
    o = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.05, "price": limit_px})
    assert o["status"] == "open"
    # 直接驱动价格下跌触发挂单（只用于确定性单测；正常由 tick 的 _step_symbol 调用同一逻辑）
    new_price = round(limit_px * 0.99, prec(BTC))
    with ex._lock:
        ex._price[BTC] = new_price
        bid, ask = ex._bid_ask(BTC)
        ex._process_open_orders(BTC, clock.ms)
    assert ask <= limit_px
    expected_fill = round(min(limit_px, ask), prec(BTC))
    filled = ex.get_order(o["id"])
    assert filled["status"] == "filled"
    assert filled["avg_price"] == expected_fill and filled["avg_price"] <= limit_px
    assert filled["filled_qty"] == 0.05
    expected_fee = round(expected_fill * 0.05 * 0.0002, 10)  # 挂单成交按 maker
    assert filled["fee"] == expected_fee
    assert filled["fee"] < round(expected_fill * 0.05 * 0.0005, 10)
    assert filled["updated_at"] == clock.ms
    assert ex.get_open_orders() == []
    pos = ex.get_positions()[0]
    assert pos["entry_price"] == expected_fill and pos["qty"] == 0.05
    assert near(ex.get_balance()["balance"], 100000.0 - expected_fee, 1e-8)


def test_resting_reduce_only_limit_fills_and_closes_position(make_paper):
    ex, clock = make_paper(initial_balance=100000.0)
    o_open = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    entry = o_open["avg_price"]
    advance(ex, clock, 5_000)
    tk = ex.get_ticker(BTC)
    limit_px = round(tk["price"] * 1.05, prec(BTC))
    o = ex.place_order(
        {"symbol": BTC, "side": "sell", "order_type": "limit", "qty": 0.05, "price": limit_px, "reduce_only": True, "position_side": "long"}
    )
    assert o["status"] == "open" and o["reduce_only"] is True and o["position_side"] == "long"
    assert near(ex.get_positions()[0]["qty"], 0.05, 1e-9)
    new_price = round(limit_px * 1.01, prec(BTC))
    with ex._lock:
        ex._price[BTC] = new_price
        bid, ask = ex._bid_ask(BTC)
        ex._process_open_orders(BTC, clock.ms)
    assert bid >= limit_px
    expected_fill = round(max(limit_px, bid), prec(BTC))
    filled = ex.get_order(o["id"])
    assert filled["status"] == "filled" and filled["avg_price"] == expected_fill
    assert filled["fee"] == round(expected_fill * 0.05 * 0.0002, 10)
    realized = (expected_fill - entry) * 0.05
    assert near(filled["realized_pnl"], realized, 1e-6)
    assert ex.get_positions() == []
    assert ex.get_open_orders() == []


def test_limit_order_reduce_only_resting_canceled_when_position_gone(make_paper):
    ex, clock = make_paper(initial_balance=100000.0)
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    tk = ex.get_ticker(BTC)
    limit_px = round(tk["price"] * 1.05, prec(BTC))
    o = ex.place_order({"symbol": BTC, "side": "sell", "order_type": "limit", "qty": 0.05, "price": limit_px, "reduce_only": True, "position_side": "long"})
    assert o["status"] == "open"
    # 以市价 reduce_only 全平，挂单随后被 tick 处理时因无持仓撤销
    ex.place_order({"symbol": BTC, "side": "sell", "order_type": "market", "qty": 0.05, "reduce_only": True, "position_side": "long"})
    assert ex.get_positions() == []
    with ex._lock:
        ex._price[BTC] = round(limit_px * 1.02, prec(BTC))
        ex._process_open_orders(BTC, clock.ms)
    canceled = ex.get_order(o["id"])
    assert canceled["status"] == "canceled" and canceled["cancel_reason"] == "NO_POSITION"
    assert canceled["filled_qty"] == 0.0
    assert ex.get_open_orders() == []


def test_order_fields_complete_on_all_states(make_paper):
    required = {
        "id", "client_order_id", "symbol", "side", "order_type", "qty", "lots", "price",
        "filled_qty", "avg_price", "fee", "status", "reduce_only", "position_side", "source",
        "reason", "created_at", "updated_at", "simulated",
    }
    ex, clock = make_paper(initial_balance=100000.0)
    filled = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.02})
    open_order = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02, "price": round(ex.get_ticker(BTC)["price"] * 0.9, 1)})
    canceled = ex.cancel_order(open_order["id"])
    for o in (filled, open_order, canceled):
        assert required.issubset(set(o.keys())), set(required) - set(o.keys())
        assert o["side"] in ("buy", "sell")
        assert o["order_type"] in ("market", "limit")
        assert o["status"] in ("open", "filled", "canceled", "rejected")
        assert o["source"] in ("manual", "strategy", "risk_stop", "risk_take_profit")
        assert o["position_side"] in (None, "long", "short")
        assert isinstance(o["created_at"], int) and isinstance(o["updated_at"], int)
        assert o["lots"] == round(o["qty"] / cs(o["symbol"]), 8)
        assert o["simulated"] is True
    assert filled["status"] == "filled"
    assert open_order["status"] == "open"
    assert canceled["status"] == "canceled"
    assert open_order["position_side"] is None
    # source 默认 manual
    assert filled["source"] == "manual" and filled["reason"] == ""


# ===================================================================== 时钟 / 重置 / 并发
def test_fake_clock_controls_server_time_and_ticks(make_paper):
    ex, clock = make_paper()
    assert ex.server_time_ms() == T0
    clock.advance(1_234)
    assert ex.server_time_ms() == T0 + 1_234
    # 仅改时钟、不调用 tick：价格与 K 线不会自己变（tick 线程读同一假时钟 → elapsed=0）
    time.sleep(0.05)
    assert ex.get_ticker(BTC)["price"] == META[BTC]["reference_price"]
    assert ex._tick_count == 0
    ex._simulate_to(clock.ms)  # 1234 // 500 = 2 步
    assert ex._tick_count == 2
    assert ex.get_ticker(BTC)["ts"] == clock.ms


def test_real_clock_time_scale_and_thread_updates(make_paper):
    created = []

    def _run():
        cfg = base_config(time_scale=60.0, tick_interval_ms=10, initial_balance=50000.0)
        ex = PaperExchange(cfg, SYMBOLS, clock=None)
        created.append(ex)
        t_before = int(time.time() * 1000)
        ex.connect()
        t1 = ex.server_time_ms()
        assert abs(t1 - t_before) < 2000  # 启动时约等于真实时间
        assert wait_until(lambda: ex.health()["tick_count"] > 0 and ex.get_ticker(BTC)["price"] != META[BTC]["reference_price"], timeout=3.0)
        t2 = ex.server_time_ms()
        elapsed_real = max(1, int(time.time() * 1000) - t_before)
        assert t2 > t1
        assert abs((t2 - t1) - elapsed_real * 60.0) < 3000.0  # 约 60 倍真实时间
        assert ex.health()["tick_thread_alive"] is True
        # disconnect 后价格冻结（不再有 tick）
        ex.disconnect()
        p = ex.get_ticker(BTC)["price"]
        k = ex.get_klines(BTC, "1m", 30)
        assert k[-1]["close"] == p
        time.sleep(0.06)
        assert ex.get_ticker(BTC)["price"] == p
        assert ex.health()["tick_thread_alive"] is False

    try:
        _run()
    finally:
        for ex in created:
            try:
                ex.disconnect()
            except Exception:
                pass


def test_reconnect_resets_state(make_paper):
    ex, clock = make_paper(initial_balance=10000.0)
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.05})
    ex.place_order({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02, "price": round(ex.get_ticker(BTC)["price"] * 0.9, 1)})
    advance(ex, clock, 5_000)
    assert len(ex.get_positions()) == 1 and len(ex.get_open_orders()) == 1
    ex.disconnect()
    clock.advance(60_000)
    ex.connect()
    assert ex.is_connected() is True
    bal = ex.get_balance()
    assert bal["balance"] == 10000.0 and bal["equity"] == 10000.0 and bal["margin_used"] == 0
    assert ex.get_positions() == [] and ex.get_open_orders() == []
    assert ex.get_recent_orders() == []
    assert ex._tick_count == 0
    assert ex.get_ticker(BTC)["price"] == META[BTC]["reference_price"]
    # 历史重新生成：末根=新会话当前价
    k = ex.get_klines(BTC, "1m", 30)
    assert k[-1]["close"] == META[BTC]["reference_price"]
    with pytest.raises(ExchangeError) as ei:
        ex.get_order("paper_00000001")
    assert ei.value.code == "ORDER_NOT_FOUND"
    # 订单序号重置
    o = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0.01})
    assert o["id"] == "paper_00000001"


def test_invalid_requests_raise_typed_errors(make_paper):
    ex, clock = make_paper()
    bad_cases = [
        (None, "INVALID_ORDER"),
        ("not-a-dict", "INVALID_ORDER"),
        ({"side": "buy", "qty": 0.1}, "INVALID_ORDER"),
        ({"symbol": "NOPE-USDT-SWAP", "side": "buy", "qty": 0.1}, "UNKNOWN_SYMBOL"),
        ({"symbol": BTC, "side": "hold", "qty": 0.1}, "INVALID_ORDER"),
        ({"symbol": BTC, "side": "buy", "order_type": "stop", "qty": 0.1}, "INVALID_ORDER"),
        ({"symbol": BTC, "side": "buy", "order_type": "market", "qty": 0}, "INVALID_QUANTITY"),
        ({"symbol": BTC, "side": "buy", "order_type": "market", "qty": -0.1}, "INVALID_QUANTITY"),
        ({"symbol": BTC, "side": "buy", "order_type": "market", "qty": "abc"}, "INVALID_QUANTITY"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02}, "INVALID_PRICE"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02, "price": 0}, "INVALID_PRICE"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02, "price": -5}, "INVALID_PRICE"),
        ({"symbol": BTC, "side": "buy", "order_type": "limit", "qty": 0.02, "price": "x"}, "INVALID_PRICE"),
        ({"symbol": BTC, "side": "buy", "qty": 0.02, "position_side": "flat"}, "INVALID_ORDER"),
    ]
    for req, code in bad_cases:
        with pytest.raises(ExchangeError) as ei:
            ex.place_order(req)
        assert ei.value.code == code, (req, ei.value.code, code)
    assert ex.get_positions() == [] and ex.get_open_orders() == [] and ex.get_recent_orders() == []
    # 支持 lots 作为 qty 的兜底
    o = ex.place_order({"symbol": BTC, "side": "buy", "order_type": "market", "lots": 2.0})
    assert o["qty"] == 0.02 and o["filled_qty"] == 0.02
    # 未知 symbol 的读取
    for fn in (lambda: ex.get_ticker("X"), lambda: ex.get_orderbook("X"), lambda: ex.get_recent_trades("X")):
        with pytest.raises(ExchangeError) as ei:
            fn()
        assert ei.value.code == "UNKNOWN_SYMBOL"


def test_concurrent_reads_and_orders_thread_safety(make_paper):
    created = []

    def _run():
        cfg = base_config(time_scale=30.0, tick_interval_ms=10, initial_balance=200000.0)
        ex = PaperExchange(cfg, SYMBOLS, clock=None)
        created.append(ex)
        ex.connect()
        errors = []
        symbols_and_qty = [(BTC, 0.02), (ETH, 0.2), (SOL, 1.0)]

        def trader(sym, qty):
            try:
                for _ in range(3):
                    ex.place_order({"symbol": sym, "side": "buy", "order_type": "market", "qty": qty})
                    pos = ex.get_positions()
                    assert any(p["symbol"] == sym for p in pos)
                    ex.close_position(sym, "long")
                # 限价挂单 + 撤单
                tk = ex.get_ticker(sym)
                o = ex.place_order({"symbol": sym, "side": "buy", "order_type": "limit", "qty": qty, "price": round(tk["price"] * 0.8, prec(sym))})
                assert o["status"] == "open"
                assert ex.cancel_order(o["id"])["status"] == "canceled"
            except Exception as exc:  # pragma: no cover - 失败时汇总
                errors.append(exc)

        def reader():
            try:
                for _ in range(25):
                    ex.get_tickers()
                    ex.get_klines(BTC, "1m", 40)
                    ex.get_orderbook(ETH, 8)
                    ex.get_recent_trades(SOL, 20)
                    ex.get_balance()
                    ex.get_positions()
                    ex.get_open_orders()
                    ex.health()
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=trader, args=item) for item in symbols_and_qty]
        threads += [threading.Thread(target=reader), threading.Thread(target=reader)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15.0)
            assert not t.is_alive()
        assert errors == []
        # 所有交易线程最终都已平仓，挂单已撤
        assert ex.get_positions() == []
        assert ex.get_open_orders() == []
        bal = ex.get_balance()
        assert bal["available"] >= 0
        assert near(bal["equity"], bal["balance"] + bal["unrealized_pnl"], 1e-6)
        assert near(bal["available"], bal["equity"] - bal["margin_used"], 1e-6)
        # 9 次开仓 + 9 次平仓 + 3 笔限价挂单（撤单不新增订单）= 21 条订单
        assert len(ex.get_recent_orders(100)) == 21
        ex.disconnect()

    try:
        _run()
    finally:
        for ex in created:
            try:
                ex.disconnect()
            except Exception:
                pass


# ===================================================================== 注册表 / 插件
def _plugin_source(display_name="测试插件交易所", version=1, extra_class=False):
    src = f'''
from tradingflow.adapters.base import ExchangeAdapter


class DemoExchange(ExchangeAdapter):
    adapter_id = "demo_plugin"
    display_name = "{display_name}"
    environment = "simulated"
    is_simulated = True
    is_real_money = False
    supports_websocket = False
    description = "插件测试用交易所 v{version}"
    VERSION = {version}

    def __init__(self, config=None, symbols=None, logger=None, data_dir=None):
        super().__init__(config, symbols, logger)
        self.data_dir_seen = data_dir
        self.version = {version}

    def connect(self): self._connected = True
    def disconnect(self): self._connected = False
    def get_ticker(self, symbol): return {{"symbol": symbol, "price": 123.0}}
    def get_klines(self, symbol, timeframe, limit=300): return []
    def get_orderbook(self, symbol, depth=10): return {{"symbol": symbol, "asks": [], "bids": []}}
    def get_balance(self): return {{"balance": 0.0}}
    def get_positions(self): return []
    def place_order(self, request): return {{"id": "x"}}
    def cancel_order(self, order_id, symbol=None): return {{"id": order_id}}
    def get_order(self, order_id, symbol=None): return {{"id": order_id}}
    def get_open_orders(self, symbol=None): return []

'''
    if extra_class:
        src += '''

class AnotherExchange(ExchangeAdapter):
    adapter_id = "demo_plugin_two"
    display_name = "第二个插件"
    def connect(self): pass
    def disconnect(self): pass
    def get_ticker(self, symbol): return {}
    def get_klines(self, symbol, timeframe, limit=300): return []
    def get_orderbook(self, symbol, depth=10): return {}
    def get_balance(self): return {}
    def get_positions(self): return []
    def place_order(self, request): return {}
    def cancel_order(self, order_id, symbol=None): return {}
    def get_order(self, order_id, symbol=None): return {}
    def get_open_orders(self, symbol=None): return []
'''
    return src


class CaptureLogger:
    def __init__(self):
        self.records = []

    def log(self, category, message, data=None, level="INFO"):
        self.records.append((category, message, data or {}, level))


def test_registry_builtin_list_and_create(tmp_path):
    registry = ExchangeRegistry(plugin_dirs=[tmp_path / "empty_plugins"], logger=CaptureLogger(), config_dir=tmp_path / "config", data_dir=tmp_path)
    metas = registry.list_adapters()
    ids = [m["id"] for m in metas]
    assert ids[:2] == ["paper", "okx"]
    paper_meta = metas[0]
    assert paper_meta["kind"] == "builtin" and paper_meta["environment"] == "simulated"
    assert paper_meta["is_simulated"] is True and paper_meta["is_real_money"] is False
    assert paper_meta["display_name"] and paper_meta["description"]
    okx_meta = metas[1]
    assert okx_meta["kind"] == "builtin" and okx_meta["environment"] == "demo"
    assert okx_meta["is_simulated"] is False and okx_meta["is_real_money"] is False
    # 插件为空目录 → 仅内置
    assert ids == ["paper", "okx"]

    # create("paper", 直接 paper 参数)
    ex = registry.create("paper", base_config(initial_balance=4321.0, time_scale=0.0), SYMBOLS)
    assert isinstance(ex, PaperExchange)
    assert ex.initial_balance == 4321.0
    assert ex.is_connected() is False  # create 不自动 connect
    ex.connect()
    try:
        assert ex.get_ticker(BTC)["price"] > 0
    finally:
        ex.disconnect()

    # create("paper", live.paper + adapter 块合并；时钟由配置外注入不支持，仅构造)
    merged = {**LIVE["paper"], **EXCHANGES["adapters"]["paper"]}
    ex2 = registry.create("paper", merged, SYMBOLS)
    assert ex2.initial_balance == LIVE["paper"]["initial_balance"]
    assert ex2.leverage == LIVE["paper"]["leverage"]
    assert ex2.tick_interval_ms == LIVE["paper"]["tick_interval_ms"]

    # create("okx")：注入 config_dir/data_dir；不联网（不 connect）
    okx_cfg = {**EXCHANGES["adapters"]["okx"], "verify_on_connect": False}
    okx = registry.create("okx", okx_cfg, SYMBOLS)
    assert isinstance(okx, OkxExchange)
    assert okx.environment == "demo" and okx.is_real_money is False
    assert okx.config_dir == (tmp_path / "config")
    assert okx.rest_base == "https://openapi.okx.com"

    # 未知适配器
    with pytest.raises(ExchangeError) as ei:
        registry.create("nope", {}, SYMBOLS)
    assert ei.value.code == "ADAPTER_NOT_FOUND"
    # 内置 id 不可被插件覆盖（此处仅验证 create 仍返回内置类）
    assert isinstance(registry.create("paper", {}, SYMBOLS), PaperExchange)


def test_registry_plugin_hot_reload_and_removal(tmp_path):
    plugin_dir = tmp_path / "plugins" / "exchanges"
    plugin_dir.mkdir(parents=True)
    logger = CaptureLogger()
    registry = ExchangeRegistry(plugin_dirs=[tmp_path / "plugins"], logger=logger, data_dir=tmp_path)
    path = plugin_dir / "demo_plugin.py"
    path.write_text(_plugin_source(display_name="测试插件 v1", version=1), encoding="utf-8")
    # 通过父目录 plugins 传入也能扫描 exchanges 子目录
    metas = registry.list_adapters()
    demo = [m for m in metas if m["id"] == "demo_plugin"]
    assert len(demo) == 1
    assert demo[0]["kind"] == "plugin" and demo[0]["display_name"] == "测试插件 v1"
    assert demo[0]["environment"] == "simulated" and demo[0]["is_simulated"] is True
    assert demo[0]["is_real_money"] is False and demo[0]["supports_websocket"] is False
    assert "插件测试" in demo[0]["description"]
    assert [m["id"] for m in metas][:2] == ["paper", "okx"]

    ex = registry.create("demo_plugin", {"hello": "world"}, SYMBOLS, logger=logger)
    assert ex.adapter_id == "demo_plugin" and ex.version == 1
    assert ex.config["hello"] == "world"
    assert ex.symbols == SYMBOLS
    assert ex.data_dir_seen == str(tmp_path)
    ex.connect()
    assert ex.get_ticker(BTC)["price"] == 123.0

    # 修改插件（显示名 + 版本）→ 不重启，list_adapters / create 自动重载
    path.write_text(_plugin_source(display_name="测试插件 v2", version=2), encoding="utf-8")
    bumped = path.stat().st_mtime_ns + 10_000_000
    os.utime(path, ns=(bumped, bumped))
    metas2 = registry.list_adapters()
    demo2 = [m for m in metas2 if m["id"] == "demo_plugin"][0]
    assert demo2["display_name"] == "测试插件 v2"
    ex2 = registry.create("demo_plugin", {}, SYMBOLS)
    assert ex2.version == 2 and ex2.display_name == "测试插件 v2"
    # 旧实例仍是旧代码（新实例才用新类）
    assert ex.version == 1
    # 再改一次，直接用 create 触发自动刷新（不先调 list_adapters）
    path.write_text(_plugin_source(display_name="测试插件 v3", version=3), encoding="utf-8")
    os.utime(path, ns=(bumped + 10_000_000, bumped + 10_000_000))
    ex3 = registry.create("demo_plugin", {}, SYMBOLS)
    assert ex3.version == 3

    # 同文件多适配器类
    path.write_text(_plugin_source(display_name="测试插件 v4", version=4, extra_class=True), encoding="utf-8")
    os.utime(path, ns=(bumped + 20_000_000, bumped + 20_000_000))
    ids = [m["id"] for m in registry.list_adapters()]
    assert "demo_plugin" in ids and "demo_plugin_two" in ids
    ex4 = registry.create("demo_plugin_two", {}, SYMBOLS)
    assert ex4.adapter_id == "demo_plugin_two"

    # 删除文件 → 插件消失；旧实例仍可用
    path.unlink()
    registry.refresh()
    ids = [m["id"] for m in registry.list_adapters()]
    assert "demo_plugin" not in ids and "demo_plugin_two" not in ids
    with pytest.raises(ExchangeError) as ei:
        registry.create("demo_plugin", {}, SYMBOLS)
    assert ei.value.code == "ADAPTER_NOT_FOUND"
    assert ex.get_ticker(BTC)["price"] == 123.0
    assert any("交易所插件" in r[1] for r in logger.records)


def test_registry_broken_plugin_and_reserved_or_duplicate_ids(tmp_path):
    plugin_dir = tmp_path / "plugins" / "exchanges"
    plugin_dir.mkdir(parents=True)
    logger = CaptureLogger()
    registry = ExchangeRegistry(plugin_dirs=[plugin_dir], logger=logger, data_dir=tmp_path)
    # 语法错误插件：不影响内置
    broken = plugin_dir / "broken.py"
    broken.write_text("def oops(:\n    pass\n", encoding="utf-8")
    metas = registry.list_adapters()
    assert [m["id"] for m in metas] == ["paper", "okx"]
    assert any("加载交易所插件失败" in r[1] for r in logger.records)
    # 保留 id / 无 adapter_id 的类被忽略
    bad = plugin_dir / "reserved.py"
    bad.write_text(
        _plugin_source(display_name="冒名", version=9).replace('adapter_id = "demo_plugin"', 'adapter_id = "paper"'),
        encoding="utf-8",
    )
    ids = [m["id"] for m in registry.list_adapters()]
    assert ids == ["paper", "okx"]
    # 合法插件正常加载
    good = plugin_dir / "good.py"
    good.write_text(_plugin_source(display_name="好插件", version=1), encoding="utf-8")
    ids = [m["id"] for m in registry.list_adapters()]
    assert "demo_plugin" in ids
    # 重复 adapter_id：第二个文件被忽略并告警
    dup = plugin_dir / "duplicate.py"
    dup.write_text(_plugin_source(display_name="重复插件", version=2), encoding="utf-8")
    metas = registry.list_adapters()
    demo = [m for m in metas if m["id"] == "demo_plugin"]
    assert len(demo) == 1 and demo[0]["display_name"] == "好插件"
    assert any("重复" in r[1] for r in logger.records)
    # 修复 broken 文件（mtime 变化）→ 恢复加载
    broken.write_text(_plugin_source(display_name="修复插件", version=5).replace('adapter_id = "demo_plugin"', 'adapter_id = "fixed_plugin"'), encoding="utf-8")
    bumped = broken.stat().st_mtime_ns + 10_000_000
    os.utime(broken, ns=(bumped, bumped))
    ids = [m["id"] for m in registry.list_adapters()]
    assert "fixed_plugin" in ids
    # 删除 duplicate.py → demo_plugin 仍由 good.py 提供
    dup.unlink()
    registry.refresh()
    assert [m["display_name"] for m in registry.list_adapters() if m["id"] == "demo_plugin"] == ["好插件"]
    # 空目录 / 不存在的目录不会报错
    r2 = ExchangeRegistry(plugin_dirs=[tmp_path / "no_such_dir"], logger=None)
    assert [m["id"] for m in r2.list_adapters()] == ["paper", "okx"]
    r3 = ExchangeRegistry(plugin_dirs=None, logger=None)
    assert [m["id"] for m in r3.list_adapters()] == ["paper", "okx"]


def test_registry_create_passes_logger_and_handles_plugin_exceptions(tmp_path):
    plugin_dir = tmp_path / "plugins" / "exchanges"
    plugin_dir.mkdir(parents=True)
    src = _plugin_source().replace(
        "        self.version = 1",
        "        self.version = 1\n        if config and config.get('boom'):\n            raise ValueError('secret-ish-boom')",
    )
    (plugin_dir / "demo_plugin.py").write_text(src, encoding="utf-8")
    logger = CaptureLogger()
    registry = ExchangeRegistry(plugin_dirs=[plugin_dir], logger=logger, data_dir=tmp_path)
    ex = registry.create("demo_plugin", {"boom": False}, SYMBOLS, logger=logger)
    assert ex.logger is logger
    with pytest.raises(ExchangeError) as ei:
        registry.create("demo_plugin", {"boom": True}, SYMBOLS, logger=logger)
    assert ei.value.code == "ADAPTER_INIT_FAILED"
    assert "ValueError" in ei.value.message
    assert any(r[1] == "初始化交易所适配器失败" for r in logger.records)
