"""回测引擎测试：无未来函数、费用/滑点、止损止盈、反手、风控熔断、多标的、结果保存。

全部离线：使用临时 data_dir 下的 jsonfile 数据源（确定性 K 线）与真实
IndicatorService / FactorEngine / RiskManager / FactorRepository / DataSourceRegistry。
脚本化因子引擎只用于精确验证事件顺序与成交价；另有真实因子引擎 + 合成数据源的集成测试。
"""
from __future__ import annotations

import copy
import json
import math
import time
from pathlib import Path

import pytest

from tradingflow.backtest import BacktestEngine, BacktestError, BacktestValidationError
from tradingflow.backtest import metrics as bt_metrics
from tradingflow.config import ConfigStore
from tradingflow.datasources import DataSourceRegistry
from tradingflow.factors import FactorEngine, FactorRepository
from tradingflow.indicators import IndicatorService
from tradingflow.logging import StructuredLogger
from tradingflow.paths import bootstrap_runtime, resolve_paths
from tradingflow.risk import RiskManager

STEP_MS = 5 * 60 * 1000
BASE_T = 1_700_000_100_000  # 任意正毫秒时间戳（UTC）


# ---------------------------------------------------------------------------
# 测试工具
# ---------------------------------------------------------------------------
def kl(rows, *, step=STEP_MS, start=BASE_T):
    """rows: [(open, high, low, close[, volume])] -> K 线列表。"""
    out = []
    for i, row in enumerate(rows):
        o, h, l, c = row[:4]
        v = row[4] if len(row) > 4 else 100.0
        out.append({"time": start + i * step, "open": float(o), "high": float(h), "low": float(l), "close": float(c), "volume": float(v)})
    return out


def pad_rows(rows, n=10, price=100.0):
    rows = list(rows)
    while len(rows) < n:
        rows.append((price, price + 0.5, price - 0.5, price))
    return rows


def default_symbols():
    return [
        {"symbol": "AAA", "contract_size": 1.0, "min_lots": 0.01, "max_lots": 1000, "lot_step": 0.01, "price_precision": 2, "reference_price": 100.0},
        {"symbol": "BBB", "contract_size": 1.0, "min_lots": 0.01, "max_lots": 1000, "lot_step": 0.01, "price_precision": 2, "reference_price": 50.0},
    ]


def default_risk(**overrides):
    cfg = {
        "max_order_notional": 1_000_000_000.0,
        "max_position_notional": 1_000_000_000.0,
        "max_drawdown_pct": 90.0,
        "stop_loss_enabled": False,
        "stop_loss_pct": 2.0,
        "take_profit_enabled": False,
        "take_profit_pct": 4.0,
        "circuit_breaker_enabled": True,
        "max_consecutive_losses": 99,
        "max_orders_per_minute": 1000,
        "max_price_deviation_pct": 50.0,
        "min_order_notional": 5.0,
        "breaker_cooldown_seconds": 300,
    }
    cfg.update(overrides)
    return cfg


def default_bt(**overrides):
    cfg = {
        "initial_balance": 10000.0,
        "fee_rate": 0.0005,
        "slippage_bps": 2.0,
        "position_size_pct": 10.0,
        "leverage": 5.0,
        "bars": 10,
        "default_timeframe": "5m",
        "source": None,
        "max_equity_points": 400,
        "risk_free_rate": 0.0,
    }
    cfg.update(overrides)
    return cfg


def json_data_config():
    return {"active": "jsonfile", "sources": {"jsonfile": {"dir": "market_data", "is_demo": False, "display_name": "测试 JSON 数据源"}}}


class ScriptedFactorEngine:
    """按「评估索引 → flags」脚本返回信号，用于精确验证执行时序。"""

    def __init__(self, signal_map=None, errors=None):
        self.signal_map = {int(k): dict(v) for k, v in (signal_map or {}).items()}
        self.errors = errors
        self.eval_calls = []

    def validate_scheme(self, scheme, known_symbols=None):
        return list(self.errors or [])

    def compute_series(self, scheme, klines):
        return {"close": [float(k["close"]) for k in klines]}

    def evaluate_bar(self, scheme, series, index):
        self.eval_calls.append(int(index))
        flags = {"long_entry": False, "short_entry": False, "long_exit": False, "short_exit": False}
        flags.update(self.signal_map.get(int(index), {}))
        conflict = bool(flags["long_entry"] and flags["short_entry"])
        action = "HOLD"
        if not conflict:
            if flags["long_entry"]:
                action = "BUY"
            elif flags["short_entry"]:
                action = "SELL"
            elif flags["long_exit"]:
                action = "EXIT_LONG"
            elif flags["short_exit"]:
                action = "EXIT_SHORT"
        reasons = [] if action == "HOLD" else ["脚本信号 %s" % action]
        return {"flags": flags, "action": action, "reasons": reasons, "conflict": conflict, "values": {"close": series["close"][index] if 0 <= index < len(series["close"]) else None}}


def build_engine(tmp_path, data, *, factor_engine=None, risk=None, bt=None, symbols=None, allow_reversal=None, timeframe="5m", data_config=None, logger=None):
    """data: {symbol: klines}; 写入 tmp_path/market_data/<symbol>_<tf>.json 并构造引擎。"""
    symbols = symbols or default_symbols()
    data_dir = tmp_path / "data"
    market_dir = data_dir / "market_data"
    market_dir.mkdir(parents=True, exist_ok=True)
    for sym, rows in data.items():
        (market_dir / ("%s_%s.json" % (sym, timeframe))).write_text(json.dumps(rows), encoding="utf-8")
    fe = factor_engine if factor_engine is not None else ScriptedFactorEngine({})
    dsr = DataSourceRegistry(logger=logger)
    engine = BacktestEngine(
        dsr,
        fe,
        risk or default_risk(),
        bt or default_bt(),
        data_config or json_data_config(),
        symbols,
        logger=logger,
        data_dir=data_dir,
        allow_reversal=allow_reversal,
    )
    return engine


def simple_scheme(symbols=("AAA",), timeframe="5m"):
    return {"id": "scripted_test", "name": "脚本测试方案", "symbols": list(symbols), "timeframe": timeframe, "factors": [], "signals": {}}


def scenario(tmp_path, rows, signal_map, *, risk=None, bt=None, symbols=None, allow_reversal=None, extra_data=None):
    # 默认只跑 AAA；多标的测试显式传 symbols=default_symbols()
    symbols = symbols or [default_symbols()[0]]
    data = {"AAA": kl(pad_rows(rows))}
    if any(s["symbol"] == "BBB" for s in symbols):
        data["BBB"] = kl(pad_rows(rows, n=len(data["AAA"]), price=50.0))
    if extra_data:
        data.update(extra_data)
    fe = ScriptedFactorEngine(signal_map)
    engine = build_engine(tmp_path, data, factor_engine=fe, risk=risk, bt=bt, symbols=symbols, allow_reversal=allow_reversal)
    scheme = simple_scheme([s["symbol"] for s in symbols])
    result = engine.run(scheme, bars=len(data["AAA"]))
    return result, data


# ---------------------------------------------------------------------------
# 0. 指标工具
# ---------------------------------------------------------------------------
def test_metric_helpers():
    dd, peak_i, trough_i = bt_metrics.max_drawdown([100.0, 120.0, 90.0, 110.0, 80.0, 100.0])
    assert dd == pytest.approx(33.333333, rel=1e-4)
    assert peak_i == 1
    assert trough_i == 4 or trough_i == 2  # 两个谷：90 与 80，最差在 80
    assert trough_i == 4
    assert bt_metrics.max_drawdown([100, 100, 100]) == (0.0, 0, 0)
    # 曲线下采样：保留首尾与最大回撤附近，数量不超过上限
    curve = [{"time": i * 300000, "equity": 100.0 + (i % 7) - (0 if i < 60 else i - 60), "drawdown_pct": 0.0, "benchmark": 100.0} for i in range(300)]
    out = bt_metrics.downsample_curve(curve, 40)
    assert len(out) <= 40
    assert out[0] == curve[0] and out[-1] == curve[-1]
    assert len(out) == len({p["time"] for p in out})
    assert bt_metrics.downsample_curve(curve[:10], 40) == curve[:10]
    # 无交易指标
    tm = bt_metrics.build_trade_metrics([])
    assert tm["total_trades"] == 0 and tm["profit_factor"] == 0.0 and tm["win_rate_pct"] == 0.0
    tm2 = bt_metrics.build_trade_metrics([{"pnl": 10, "fees": 1, "side": "long", "bars_held": 2}, {"pnl": -5, "fees": 1, "side": "short", "bars_held": 4}])
    assert tm2["winning_trades"] == 1 and tm2["losing_trades"] == 1 and tm2["win_rate_pct"] == 50.0
    assert tm2["profit_factor"] == pytest.approx(2.0)
    assert tm2["avg_trade_pnl"] == pytest.approx(2.5)
    assert tm2["avg_bars_held"] == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# 1. 无未来函数 / 成交时点 / 费用与滑点 / 信号离场
# ---------------------------------------------------------------------------
def test_entry_at_next_open_fees_slippage_and_no_lookahead(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),   # 0
        (100.0, 102.0, 99.0, 101.0),   # 1  eval idx=1 -> long_entry
        (101.0, 103.0, 100.5, 102.0),  # 2  在 open 101 入场（qty 以 1000/101.02 向下取整=9）
        (102.0, 104.0, 101.0, 103.0),  # 3  eval idx=3 -> long_exit
        (103.0, 104.0, 102.0, 103.5),  # 4  在 open 103 离场
        (103.0, 104.0, 102.0, 103.0),
    ]
    result, data = scenario(tmp_path, rows, {1: {"long_entry": True}, 3: {"long_exit": True}})
    bars = data["AAA"]
    assert result["symbols"] == ["AAA"]
    assert result["timeframe"] == "5m"
    assert result["source"] == "jsonfile" and result["source_is_demo"] is False
    assert result["bars"] == 10
    assert len(result["trades"]) == 1
    t = result["trades"][0]
    slip = 2.0 / 10000.0
    expected_entry = 101.0 * (1 + slip)
    expected_exit = 103.0 * (1 - slip)
    qty = 9.0
    entry_fee = expected_entry * qty * 0.0005
    exit_fee = expected_exit * qty * 0.0005
    gross = (expected_exit - expected_entry) * qty
    net = gross - entry_fee - exit_fee
    assert t["side"] == "long"
    assert t["entry_time"] == bars[2]["time"]          # 信号在 bar1 收盘确定，bar2 开盘成交
    assert t["exit_time"] == bars[4]["time"]
    assert t["entry_price"] == pytest.approx(expected_entry, rel=1e-9)
    assert t["exit_price"] == pytest.approx(expected_exit, rel=1e-9)
    assert t["qty"] == pytest.approx(qty)
    assert t["lots"] == pytest.approx(qty)
    assert t["fees"] == pytest.approx(entry_fee + exit_fee, rel=1e-9)
    assert t["pnl"] == pytest.approx(net, rel=1e-9)
    assert t["pnl_pct"] == pytest.approx(net / (expected_entry * qty) * 100, abs=1e-3)
    assert t["exit_reason"] == "signal_exit"
    assert t["bars_held"] == 2
    # 标记：开平仓都加，带 symbol 且时间对齐 bar.time
    assert [(m["action"], m["time"], m["symbol"]) for m in result["markers"]] == [
        ("BUY", bars[2]["time"], "AAA"),
        ("EXIT_LONG", bars[4]["time"], "AAA"),
    ]
    assert result["markers"][0]["price"] == pytest.approx(expected_entry, rel=1e-9)
    assert result["markers"][1]["price"] == pytest.approx(expected_exit, rel=1e-9)
    m = result["metrics"]
    assert m["total_trades"] == 1 and m["winning_trades"] == 1 and m["losing_trades"] == 0
    assert m["win_rate_pct"] == 100.0
    assert m["profit_factor"] == 999.0
    assert m["long_trades"] == 1 and m["short_trades"] == 0
    assert m["avg_bars_held"] == 2.0
    assert m["total_fees"] == pytest.approx(entry_fee + exit_fee, abs=1e-5)
    assert m["final_equity"] == pytest.approx(10000.0 + net, rel=1e-9)
    assert m["net_profit"] == pytest.approx(net, abs=1e-3)
    assert m["total_return_pct"] == pytest.approx(net / 10000.0 * 100, abs=1e-3)
    assert m["risk_halted"] is False and m["halt_reason"] is None
    assert result["equity_curve"][0]["time"] == bars[0]["time"]
    assert result["equity_curve"][-1]["equity"] == pytest.approx(10000.0 + net, rel=1e-6)
    assert 0 <= result["equity_curve"][-1]["drawdown_pct"] < 5
    assert result["config"]["allow_reversal"] is True
    assert result["config"]["fee_rate"] == 0.0005 and result["config"]["slippage_bps"] == 2.0
    assert len(result["risk"]) > 0 and "limits" in result["risk"]
    assert "warnings" in result and isinstance(result["warnings"], list)

    # --- 无未来函数：改变 bar2 的收盘/影线（入场时点之后才可能知道）与后续行情，
    #     入场价/数量/离场价完全不变；入场价只由 bar2 的开盘价决定。
    rows2 = list(rows)
    rows2[2] = (101.0, 180.0, 20.0, 170.0)   # 若用 bar2 收盘/最高价决策会完全不同
    rows2[4] = (103.0, 400.0, 1.0, 390.0)    # 离场在 bar4 开盘，不受其 high/low/close 影响
    rows2[5] = (390.0, 500.0, 1.0, 1.0)
    result2, _ = scenario(tmp_path / "mut", rows2, {1: {"long_entry": True}, 3: {"long_exit": True}})
    t2 = result2["trades"][0]
    assert t2["entry_time"] == t["entry_time"] and t2["exit_time"] == t["exit_time"]
    assert t2["entry_price"] == pytest.approx(t["entry_price"])
    assert t2["exit_price"] == pytest.approx(t["exit_price"])
    assert t2["qty"] == t["qty"]
    assert t2["pnl"] == pytest.approx(t["pnl"])
    # 入场 bar 的 high/low/close 未触发任何额外离场（停止/止盈关闭）
    assert [x["exit_reason"] for x in result2["trades"]] == ["signal_exit"]


def test_end_of_data_closes_positions_and_disabled_stops(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 80.0, 85.0),   # 深度下跌：止损关闭时不应离场
        (84.0, 86.0, 83.0, 85.0),
        (85.0, 86.0, 84.0, 85.0),
        (85.0, 86.0, 84.0, 85.0),
        (85.0, 86.0, 84.0, 85.0),
        (85.0, 86.0, 84.0, 85.0),
        (85.0, 86.0, 84.0, 85.0),
    ]
    result, _ = scenario(tmp_path, rows, {1: {"long_entry": True}}, risk=default_risk(stop_loss_enabled=False, stop_loss_pct=1.0))
    assert len(result["trades"]) == 1
    t = result["trades"][0]
    assert t["exit_reason"] == "end_of_data"
    assert t["exit_time"] == kl(pad_rows(rows))[-1]["time"]
    assert t["exit_price"] == pytest.approx(85.0 * (1 - 0.0002), rel=1e-9)
    assert t["bars_held"] == 7  # 第 2 根入场 → 第 9 根（最后一根）平仓
    assert result["markers"][-1]["action"] == "EXIT_LONG"
    assert result["metrics"]["total_trades"] == 1


# ---------------------------------------------------------------------------
# 2. 止损 / 止盈 / 跳空 / 同 bar 优先级
# ---------------------------------------------------------------------------
def _stop_scenario(tmp_path, name, rows, **risk_overrides):
    return scenario(tmp_path / name, rows, {1: {"long_entry": True}}, risk=default_risk(**risk_overrides), bt=default_bt(fee_rate=0.0, slippage_bps=0.0))


def test_stop_loss_intrabar(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.5, 100.5),  # entry @100；止损价 98，最低 99.5 未触发
        (99.0, 99.5, 97.0, 98.0),     # low 97 <= 98，open 99 > 98 → 98 成交
        (98.0, 99.0, 97.0, 98.5),
    ]
    result, _ = _stop_scenario(tmp_path, "sl", rows, stop_loss_enabled=True, stop_loss_pct=2.0)
    t = result["trades"][0]
    assert t["exit_reason"] == "stop_loss"
    assert t["entry_price"] == 100.0
    assert t["exit_price"] == pytest.approx(98.0)
    assert t["qty"] == 10.0
    assert t["pnl"] == pytest.approx(-20.0)
    assert t["bars_held"] == 1
    assert result["markers"][-1]["action"] == "EXIT_LONG"
    assert result["markers"][-1]["reason"] == "stop_loss"
    assert result["metrics"]["risk_halted"] is False


def test_stop_loss_gap_fills_at_open(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.5, 100.5),  # entry @100
        (96.0, 97.0, 95.0, 96.5),     # 开盘 96 已越过止损 98 → 按 open 96 成交
        (96.0, 97.0, 95.0, 96.5),
    ]
    result, _ = _stop_scenario(tmp_path, "slgap", rows, stop_loss_enabled=True, stop_loss_pct=2.0)
    t = result["trades"][0]
    assert t["exit_reason"] == "stop_loss"
    assert t["exit_price"] == pytest.approx(96.0)
    assert t["pnl"] == pytest.approx(-40.0)


def test_take_profit_intrabar(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 100.5, 99.8, 100.0),  # entry @100；TP 价 101
        (100.0, 102.0, 99.9, 101.5),  # high 102 >= 101 → 101 成交
        (101.0, 102.0, 100.0, 101.0),
    ]
    result, _ = _stop_scenario(tmp_path, "tp", rows, stop_loss_enabled=True, stop_loss_pct=2.0, take_profit_enabled=True, take_profit_pct=1.0)
    t = result["trades"][0]
    assert t["exit_reason"] == "take_profit"
    assert t["exit_price"] == pytest.approx(101.0)
    assert t["pnl"] == pytest.approx(10.0)
    assert result["markers"][-1]["reason"] == "take_profit"
    assert result["metrics"]["winning_trades"] == 1


def test_stop_loss_wins_when_both_hit_same_bar(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 100.5, 99.8, 100.0),  # entry @100
        (100.0, 102.0, 97.0, 100.0),  # high 102 >= TP 101 且 low 97 <= SL 99 → 保守先止损
        (100.0, 101.0, 99.0, 100.0),
    ]
    result, _ = _stop_scenario(tmp_path, "both", rows, stop_loss_enabled=True, stop_loss_pct=1.0, take_profit_enabled=True, take_profit_pct=1.0)
    assert len(result["trades"]) == 1
    t = result["trades"][0]
    assert t["exit_reason"] == "stop_loss"
    assert t["exit_price"] == pytest.approx(99.0)
    assert t["pnl"] == pytest.approx(-10.0)


def test_same_bar_entry_then_stop(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),  # eval idx1 -> long_entry
        (100.0, 100.2, 98.5, 99.2),   # 开盘 100 入场；同 bar low 98.5 <= 止损 99 → 止损
        (99.0, 100.0, 98.0, 99.0),
    ]
    result, _ = _stop_scenario(tmp_path, "samebar", rows, stop_loss_enabled=True, stop_loss_pct=1.0)
    assert len(result["trades"]) == 1
    t = result["trades"][0]
    assert t["entry_time"] == t["exit_time"]
    assert t["bars_held"] == 0
    assert t["exit_reason"] == "stop_loss"
    assert t["exit_price"] == pytest.approx(99.0)
    assert t["pnl"] == pytest.approx(-10.0)
    assert [(m["action"], m["time"]) for m in result["markers"]] == [("BUY", t["entry_time"]), ("EXIT_LONG", t["entry_time"])]


# ---------------------------------------------------------------------------
# 3. 反手 / allow_reversal=False / 风控拒绝反手开仓
# ---------------------------------------------------------------------------
def _reversal_rows():
    return [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),   # eval idx1 -> long_entry
        (100.0, 101.0, 99.5, 100.5),   # 开多 @100
        (101.0, 102.0, 100.0, 101.5),  # eval idx2 -> short_entry：平多@101 并反手开空@101
        (99.0, 99.5, 98.0, 99.0),      # eval idx3 -> short_exit：平空@99
        (99.0, 100.0, 98.0, 99.0),
    ]


def test_reversal_records_two_trades(tmp_path):
    result, _ = scenario(
        tmp_path, _reversal_rows(), {1: {"long_entry": True}, 2: {"short_entry": True}, 3: {"short_exit": True}},
        risk=default_risk(), bt=default_bt(fee_rate=0.0, slippage_bps=0.0), allow_reversal=True,
    )
    assert len(result["trades"]) == 2
    long_t, short_t = result["trades"]
    assert long_t["side"] == "long" and long_t["exit_reason"] == "reverse"
    assert long_t["entry_price"] == 100.0 and long_t["exit_price"] == 101.0
    assert long_t["pnl"] == pytest.approx(10.0) and long_t["bars_held"] == 1
    assert short_t["side"] == "short" and short_t["exit_reason"] == "signal_exit"
    assert short_t["entry_price"] == 101.0 and short_t["exit_price"] == 99.0
    assert short_t["qty"] == 9.0  # 反手开空按当时权益 10010 × 10% / 101 向下取整 = 9
    assert short_t["pnl"] == pytest.approx(18.0) and short_t["bars_held"] == 1
    assert result["metrics"]["final_equity"] == pytest.approx(10028.0)
    assert result["metrics"]["long_trades"] == 1 and result["metrics"]["short_trades"] == 1
    assert [m["action"] for m in result["markers"]] == ["BUY", "EXIT_LONG", "SELL", "EXIT_SHORT"]
    assert [m["time"] for m in result["markers"]] == [kl(_reversal_rows())[2]["time"], kl(_reversal_rows())[3]["time"], kl(_reversal_rows())[3]["time"], kl(_reversal_rows())[4]["time"]]
    # 反手平旧仓的标记 reason 以 reverse 开头
    assert result["markers"][1]["reason"].startswith("reverse")


def test_allow_reversal_false_only_closes(tmp_path):
    result, _ = scenario(
        tmp_path, _reversal_rows(), {1: {"long_entry": True}, 2: {"short_entry": True}, 3: {"short_exit": True}},
        risk=default_risk(), bt=default_bt(fee_rate=0.0, slippage_bps=0.0), allow_reversal=False,
    )
    assert len(result["trades"]) == 1
    t = result["trades"][0]
    assert t["side"] == "long"
    assert t["exit_reason"] == "signal_exit"
    assert t["exit_price"] == 101.0
    assert result["config"]["allow_reversal"] is False
    assert [m["action"] for m in result["markers"]] == ["BUY", "EXIT_LONG"]
    assert result["metrics"]["final_equity"] == pytest.approx(10010.0)
    assert result["metrics"]["short_trades"] == 0


def test_risk_halt_blocks_reversal_reopen(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),   # eval idx1 -> long_entry
        (100.0, 101.0, 99.5, 99.8),    # 开多 @100
        (99.0, 100.0, 98.0, 98.5),     # eval idx2 -> short_entry：平多@99（连亏 1 次 → 熔断），反手开空被 RISK_HALTED 拒绝
        (98.0, 99.0, 97.0, 98.0),
    ]
    result, _ = scenario(
        tmp_path, rows, {1: {"long_entry": True}, 2: {"short_entry": True}},
        risk=default_risk(max_consecutive_losses=1),
        bt=default_bt(fee_rate=0.0, slippage_bps=0.0), allow_reversal=True,
    )
    assert len(result["trades"]) == 1
    t = result["trades"][0]
    assert t["side"] == "long" and t["exit_reason"] == "reverse" and t["pnl"] == pytest.approx(-10.0)
    assert [m["action"] for m in result["markers"]] == ["BUY", "EXIT_LONG"]
    m = result["metrics"]
    assert m["risk_halted"] is True
    assert m["halt_reason"] == "CONSECUTIVE_LOSSES"
    assert result["risk"]["halted"] is True
    assert any("风控" in w for w in result["warnings"])
    assert m["final_equity"] == pytest.approx(9990.0)


# ---------------------------------------------------------------------------
# 4. 风控最大回撤熔断
# ---------------------------------------------------------------------------
def test_max_drawdown_halt_stops_new_entries(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),   # eval idx1 -> long_entry
        (100.0, 100.5, 98.5, 99.0),    # 满仓 100 单位 @100；收盘 99 → 权益 9900，回撤 1% ≥ 阈值 → 熔断
        (99.0, 99.5, 97.5, 98.0),
        (98.0, 99.0, 97.0, 98.0),      # eval idx3 -> long_exit：bar4 开盘平多 @98（允许离场）
        (98.5, 99.0, 97.5, 98.5),      # eval idx4 -> long_entry：已熔断，拒绝开仓
        (98.5, 99.0, 97.5, 98.5),
    ]
    result, _ = scenario(
        tmp_path, rows, {1: {"long_entry": True}, 3: {"long_exit": True}, 4: {"long_entry": True}},
        risk=default_risk(max_drawdown_pct=1.0, stop_loss_enabled=False),
        bt=default_bt(position_size_pct=100.0, fee_rate=0.0, slippage_bps=0.0),
    )
    assert len(result["trades"]) == 1
    t = result["trades"][0]
    assert t["entry_price"] == 100.0 and t["exit_price"] == 98.0
    assert t["exit_reason"] == "signal_exit"
    assert t["pnl"] == pytest.approx(-200.0)
    assert t["bars_held"] == 2
    m = result["metrics"]
    assert m["risk_halted"] is True
    assert m["halt_reason"] == "MAX_DRAWDOWN"
    assert result["risk"]["halted"] is True
    assert m["max_drawdown_pct"] >= 1.0
    assert m["final_equity"] == pytest.approx(9800.0)
    assert any("回撤" in w or "熔断" in w or "风控" in w for w in result["warnings"])
    # 熔断后没有新的开仓标记
    assert [x["action"] for x in result["markers"]] == ["BUY", "EXIT_LONG"]


# ---------------------------------------------------------------------------
# 5. 多标的（共享资金、顺序处理、到期平仓）
# ---------------------------------------------------------------------------
def test_multi_symbol_shared_capital_and_markers(tmp_path):
    rows = [
        (100.0, 101.0, 99.0, 100.0),
        (100.0, 101.0, 99.0, 100.0),   # long_entry（两标的同一 bar）
        (100.0, 101.0, 99.5, 101.0),
        (101.0, 103.0, 100.5, 102.0),
        (102.0, 104.0, 101.5, 103.0),
        (103.0, 105.0, 102.5, 104.0),
        (104.0, 106.0, 103.5, 105.0),
        (105.0, 106.0, 104.5, 105.0),
        (105.0, 105.5, 104.5, 105.0),
        (105.0, 106.0, 104.5, 105.0),  # 最后一根：收盘平仓
    ]
    bbb_rows = [(50.0, 50.5, 49.5, 50.0), (50.0, 50.5, 49.5, 50.0), (50.0, 50.5, 49.5, 50.5), (50.5, 51.5, 50.0, 51.0), (51.0, 52.0, 50.5, 52.0), (52.0, 53.0, 51.5, 53.0), (53.0, 54.0, 52.5, 54.0), (54.0, 54.5, 53.5, 54.0), (54.0, 54.5, 53.5, 54.0), (54.0, 54.5, 53.5, 54.0)]
    data = {"AAA": kl(rows), "BBB": kl(bbb_rows)}
    engine = build_engine(tmp_path, data, factor_engine=ScriptedFactorEngine({1: {"long_entry": True}}), risk=default_risk(), bt=default_bt(), symbols=default_symbols())
    result = engine.run(simple_scheme(["AAA", "BBB"]), bars=10)
    assert result["symbols"] == ["AAA", "BBB"]
    assert len(result["trades"]) == 2
    by_sym = {t["symbol"]: t for t in result["trades"]}
    assert set(by_sym) == {"AAA", "BBB"}
    # 同一时间按 symbols 顺序处理：AAA 先入场
    entry_markers = [m for m in result["markers"] if m["action"] == "BUY"]
    assert [m["symbol"] for m in entry_markers] == ["AAA", "BBB"]
    assert all(m["time"] == data["AAA"][2]["time"] for m in entry_markers)
    # 两标的都按各自权益的 10%（=1000 名义）开仓
    assert by_sym["AAA"]["qty"] == 9.0   # floor(1000 / (100*1.0002)) = 9
    assert by_sym["BBB"]["qty"] == 19.0  # floor(1000 / (50*1.0002)) = 19
    assert by_sym["AAA"]["exit_reason"] == "end_of_data"
    assert by_sym["BBB"]["exit_reason"] == "end_of_data"
    assert by_sym["AAA"]["exit_time"] == data["AAA"][-1]["time"]
    assert by_sym["BBB"]["exit_time"] == data["BBB"][-1]["time"]
    assert by_sym["AAA"]["exit_price"] == pytest.approx(105.0 * (1 - 0.0002), rel=1e-9)
    assert by_sym["BBB"]["exit_price"] == pytest.approx(54.0 * (1 - 0.0002), rel=1e-9)
    assert by_sym["AAA"]["bars_held"] == 7
    assert by_sym["BBB"]["bars_held"] == 7
    m = result["metrics"]
    assert m["total_trades"] == 2 and m["long_trades"] == 2
    total_pnl = sum(t["pnl"] for t in result["trades"])
    assert m["final_equity"] == pytest.approx(10000.0 + total_pnl, abs=1e-3)
    assert m["total_fees"] == pytest.approx(sum(t["fees"] for t in result["trades"]), abs=1e-4)
    # 所有 marker 都有 symbol 且时间对齐 K 线 bar.time
    bar_times = {b["time"] for b in data["AAA"]} | {b["time"] for b in data["BBB"]}
    assert all("symbol" in m and m["symbol"] in ("AAA", "BBB") for m in result["markers"])
    assert all(m["time"] in bar_times for m in result["markers"])
    # 每个 trade 两条 marker
    assert len(result["markers"]) == 2 * len(result["trades"])


# ---------------------------------------------------------------------------
# 6. 校验 / 数据源错误
# ---------------------------------------------------------------------------
def test_validation_and_data_errors(tmp_path):
    data = {"AAA": kl(pad_rows([(100.0, 101.0, 99.0, 100.0)]))}
    # 方案校验失败 → 不产生交易
    eng = build_engine(tmp_path / "bad_scheme", data, factor_engine=ScriptedFactorEngine({}, errors=["信号引用了不存在的因子"]))
    with pytest.raises(BacktestValidationError) as ei:
        eng.run(simple_scheme(["AAA"]), bars=10)
    assert ei.value.code == "SCHEME_INVALID"
    assert "不存在的因子" in " ".join(ei.value.details.get("errors", []))
    # 周期非法
    eng2 = build_engine(tmp_path / "bad_tf", data, factor_engine=ScriptedFactorEngine({}))
    with pytest.raises(BacktestValidationError):
        eng2.run(simple_scheme(["AAA"]), timeframe="2m", bars=10)
    # bars 范围
    for bad_bars in (5, 16001):
        with pytest.raises(BacktestValidationError):
            eng2.run(simple_scheme(["AAA"]), bars=bad_bars)
    # 未知标的（方案 symbols 不在 symbols.json）→ 无可回测标的 / 校验错误
    with pytest.raises(BacktestValidationError):
        eng2.run(simple_scheme(["NOPE"]), bars=10)
    # 数据文件缺失 → DATA_UNAVAILABLE（由 jsonfile DataSourceError DATA_NOT_FOUND 汇总）
    empty_dir = tmp_path / "empty"
    (empty_dir / "data" / "market_data").mkdir(parents=True, exist_ok=True)
    eng3 = BacktestEngine(DataSourceRegistry(), ScriptedFactorEngine({}), default_risk(), default_bt(), json_data_config(), default_symbols(), data_dir=empty_dir / "data")
    with pytest.raises(BacktestError) as ei2:
        eng3.run(simple_scheme(["AAA"]), bars=10)
    assert ei2.value.code == "DATA_UNAVAILABLE"
    assert "AAA" in ei2.value.message


# ---------------------------------------------------------------------------
# v4.6：年化收益 + 多仓/空仓分别盈利（纯函数与旧结果回退）
# ---------------------------------------------------------------------------
def test_annualized_return_pct_formula_and_edges():
    year = 365 * 86400000
    assert bt_metrics.annualized_return_pct(100000.0, 110000.0, year) == pytest.approx(10.0, abs=1e-3)
    assert bt_metrics.annualized_return_pct(100000.0, 121000.0, 2 * year) == pytest.approx(10.0, abs=1e-3)
    assert bt_metrics.annualized_return_pct(100000.0, 90000.0, year) == pytest.approx(-10.0, abs=1e-3)
    # 不足 1 天不年化；零/负区间不计算；初始资金无效不计算；亏光本金 -100%
    assert bt_metrics.annualized_return_pct(100000.0, 101000.0, 3600000) is None
    assert bt_metrics.annualized_return_pct(100000.0, 101000.0, 0) is None
    assert bt_metrics.annualized_return_pct(0.0, 100000.0, year) is None
    assert bt_metrics.annualized_return_pct(100000.0, 0.0, year) == -100.0
    # 与 total_return_pct 口径一致：+8.7969% / 1500 天 → 年化约 +2.06%
    span = 1500 * 86400000
    val = bt_metrics.annualized_return_pct(100000.0, 108796.9469, span)
    assert val is not None and val == pytest.approx(((1.087969469) ** (365.0 / 1500.0) - 1) * 100, abs=0.01)


def test_long_short_profit_metrics_and_old_result_fallback():
    trades = [
        {"side": "long", "pnl": 300.0, "fees": 10.0},
        {"side": "long", "pnl": -100.0, "fees": 5.0},
        {"side": "short", "pnl": 450.0, "fees": 12.0},
        {"side": "short", "pnl": -50.0, "fees": 3.0},
        {"side": "short", "pnl": -25.0, "fees": 2.0},
    ]
    tm = bt_metrics.build_trade_metrics(trades)
    assert tm["long_profit"] == pytest.approx(200.0)
    assert tm["short_profit"] == pytest.approx(375.0)
    assert tm["long_trades"] == 2 and tm["short_trades"] == 3
    assert tm["long_winning_trades"] == 1 and tm["short_winning_trades"] == 1
    assert tm["long_win_rate_pct"] == pytest.approx(50.0)
    assert tm["short_win_rate_pct"] == pytest.approx(33.33, abs=0.01)
    assert tm["long_profit"] + tm["short_profit"] == pytest.approx(575.0)

    # 旧结果（metrics 无新字段）→ 从 trades 回退
    old = {"metrics": {"total_return_pct": 0.575, "total_trades": 5}, "trades": trades}
    ls = bt_metrics.result_long_short_stats(old)
    assert ls["long_profit"] == pytest.approx(200.0) and ls["short_profit"] == pytest.approx(375.0)
    assert ls["long_win_rate_pct"] == pytest.approx(50.0) and ls["short_win_rate_pct"] == pytest.approx(33.33, abs=0.01)
    # 无交易 / 无结果 → 0 值
    assert bt_metrics.result_long_short_stats({"metrics": {}, "trades": []})["long_profit"] == 0.0
    assert bt_metrics.result_long_short_stats(None)["short_profit"] == 0.0

    # 旧结果没有 annualized_return_pct / period_days → 由首尾权益点时间回退
    start_ms, end_ms = 1668686400000, 1798272000000
    old_res = {
        "metrics": {"initial_balance": 100000.0, "final_equity": 108796.9469, "total_return_pct": 8.7969},
        "equity_curve": [{"time": start_ms, "equity": 100000.0}, {"time": end_ms, "equity": 108796.9469}],
    }
    pd = bt_metrics.result_period_days(old_res)
    assert pd == pytest.approx((end_ms - start_ms) / 86400000.0, abs=1e-3)
    ann = bt_metrics.result_annualized_return_pct(old_res)
    assert ann == pytest.approx(((1.087969469) ** (365.0 * 86400000.0 / (end_ms - start_ms)) - 1) * 100, abs=0.01)
    assert ann is not None and 2.0 <= ann <= 2.2
    # 新结果优先读 metrics 字段
    new_res = {"metrics": {"annualized_return_pct": 3.21, "period_days": 10.0}}
    assert bt_metrics.result_annualized_return_pct(new_res) == 3.21
    assert bt_metrics.result_period_days(new_res) == 10.0


# ---------------------------------------------------------------------------
# 7. 真实因子引擎 + 合成数据源 + 仓库落盘（集成）
# ---------------------------------------------------------------------------
@pytest.fixture()
def real_stack(tmp_path):
    paths = resolve_paths(str(tmp_path / "data"))
    bootstrap_runtime(paths)
    config = ConfigStore(paths.config_dir)
    logger = StructuredLogger(paths.logs_dir, "INFO")
    indicators = IndicatorService(
        str(paths.config_dir / "indicators.json"),
        search_dirs=[str(paths.plugins_dir / "indicators"), str(paths.data_dir), str(paths.resource_root), str(paths.app_dir)],
        logger=logger,
    )
    fe = FactorEngine(indicators)
    repo = FactorRepository(paths.schemes_dir, paths.results_dir, logger=logger, engine=fe)
    dsr = DataSourceRegistry(logger=logger)
    engine = BacktestEngine(dsr, fe, config.risk(), config.backtest(), config.data_sources(), config.symbols(), logger=logger, data_dir=paths.data_dir, live_config=config.live())
    yield {"paths": paths, "config": config, "logger": logger, "indicators": indicators, "fe": fe, "repo": repo, "dsr": dsr, "engine": engine}
    try:
        indicators.close()
    except Exception:
        pass


def test_real_factor_engine_integration_and_result_persistence(real_stack):
    st = real_stack
    scheme = st["repo"].get_scheme("mean_reversion")
    tf = scheme["timeframe"]
    symbols = scheme["symbols"][:2]
    bars = 260
    logger = st["logger"]
    result = st["engine"].run(scheme, symbols=symbols, timeframe=tf, bars=bars, source_id="synthetic")
    slip = 2.0 / 10000.0

    # ---- 顶层字段
    for key in ("result_id", "scheme_id", "scheme_name", "created_at", "started_at", "finished_at", "duration_ms", "symbols", "timeframe", "bars", "source", "source_is_demo", "config", "metrics", "equity_curve", "trades", "markers", "risk", "warnings"):
        assert key in result, key
    assert result["result_id"].startswith("bt_")
    assert result["scheme_id"] == "mean_reversion"
    # v5.0：回测仅使用已收盘 K 线，自动剔除最新未完成 bar（合成源 260 根 → 259 根）
    assert result["excluded_unfinished_bars"] == len(symbols)
    assert result["timeframe"] == tf and result["bars"] == bars - 1
    assert result["symbols"] == symbols
    assert result["source"] == "synthetic" and result["source_is_demo"] is True
    assert result["duration_ms"] >= 0 and isinstance(result["warnings"], list)
    for key in ("initial_balance", "fee_rate", "slippage_bps", "position_size_pct", "leverage", "stop_loss_pct", "take_profit_pct", "allow_reversal"):
        assert key in result["config"], key
    metric_keys = ("initial_balance", "final_equity", "net_profit", "total_return_pct", "annualized_return_pct", "period_days", "max_drawdown_pct", "sharpe", "win_rate_pct", "profit_factor", "total_trades", "winning_trades", "losing_trades", "total_fees", "avg_trade_pnl", "avg_bars_held", "long_trades", "short_trades", "long_profit", "short_profit", "long_winning_trades", "short_winning_trades", "long_win_rate_pct", "short_win_rate_pct", "risk_halted", "halt_reason", "benchmark_return_pct")
    for key in metric_keys:
        assert key in result["metrics"], key
    m = result["metrics"]
    initial = float(result["config"]["initial_balance"])
    assert initial == 100000.0
    assert m["initial_balance"] == initial
    assert m["final_equity"] == pytest.approx(initial + m["net_profit"], abs=1e-3)
    assert isinstance(m["risk_halted"], bool)

    # ---- 交易与权益一致性
    trades = result["trades"]
    assert len(trades) == m["total_trades"]
    assert m["winning_trades"] + m["losing_trades"] <= m["total_trades"]
    assert m["long_trades"] + m["short_trades"] == m["total_trades"]
    long_trades = [t for t in trades if t["side"] == "long"]
    short_trades = [t for t in trades if t["side"] == "short"]
    assert m["long_profit"] == pytest.approx(sum(t["pnl"] for t in long_trades), abs=1e-3)
    assert m["short_profit"] == pytest.approx(sum(t["pnl"] for t in short_trades), abs=1e-3)
    assert m["long_profit"] + m["short_profit"] == pytest.approx(m["net_profit"], abs=1e-3)
    assert m["long_winning_trades"] == sum(1 for t in long_trades if t["pnl"] > 0)
    assert m["short_winning_trades"] == sum(1 for t in short_trades if t["pnl"] > 0)
    assert m["long_win_rate_pct"] == pytest.approx((m["long_winning_trades"] / len(long_trades) * 100) if long_trades else 0.0, abs=0.01)
    assert m["short_win_rate_pct"] == pytest.approx((m["short_winning_trades"] / len(short_trades) * 100) if short_trades else 0.0, abs=0.01)
    if trades:
        assert sum(1 for t in trades if t["pnl"] > 0) == m["winning_trades"]
        assert sum(1 for t in trades if t["pnl"] < 0) == m["losing_trades"]
        assert m["win_rate_pct"] == pytest.approx(m["winning_trades"] / m["total_trades"] * 100, abs=0.01)
        assert sum(t["fees"] for t in trades) == pytest.approx(m["total_fees"], abs=1e-3)
        assert sum(t["pnl"] for t in trades) == pytest.approx(m["net_profit"], abs=1e-3)
        for t in trades:
            for key in ("id", "symbol", "side", "entry_time", "exit_time", "entry_price", "exit_price", "qty", "lots", "pnl", "pnl_pct", "fees", "exit_reason", "bars_held"):
                assert key in t, key
            assert t["symbol"] in symbols
            assert t["side"] in ("long", "short")
            assert t["exit_reason"] in ("stop_loss", "take_profit", "reverse", "signal_exit", "end_of_data")
            assert t["exit_time"] >= t["entry_time"]
            assert t["pnl"] == pytest.approx(t["gross_pnl"] - t["fees"], abs=1e-4)
    # profit_factor 规则
    if m["losing_trades"] == 0:
        assert m["profit_factor"] in (0.0, 999.0)
    else:
        wins = sum(t["pnl"] for t in trades if t["pnl"] > 0)
        losses = sum(t["pnl"] for t in trades if t["pnl"] < 0)
        assert m["profit_factor"] == pytest.approx(wins / abs(losses), rel=1e-3)

    # ---- 权益曲线
    curve = result["equity_curve"]
    assert 2 <= len(curve) <= 400
    assert curve[0]["time"] == min(curve[0]["time"], curve[-1]["time"])
    assert all(curve[i]["time"] < curve[i + 1]["time"] for i in range(len(curve) - 1))
    assert curve[-1]["equity"] == pytest.approx(m["final_equity"], abs=1e-3)
    for p in curve:
        assert set(("time", "equity", "drawdown_pct", "benchmark")) <= set(p.keys())
        assert p["drawdown_pct"] >= 0
    assert m["max_drawdown_pct"] >= max(p["drawdown_pct"] for p in curve) - 1e-6
    span_ms = curve[-1]["time"] - curve[0]["time"]
    assert m["period_days"] == pytest.approx(span_ms / 86400000.0, abs=1e-3)
    if span_ms >= 86400000:
        assert m["annualized_return_pct"] == pytest.approx(
            bt_metrics.annualized_return_pct(initial, m["final_equity"], span_ms), abs=1e-3
        )

    # ---- 标记：时间对齐 bar.time，且与 trades 一一对应（每笔开/平各一条）
    assert len(result["markers"]) == 2 * len(trades)
    data_source = st["dsr"].create("synthetic", st["config"].data_sources()["sources"]["synthetic"], symbols=st["config"].symbols(), data_dir=st["paths"].data_dir)
    try:
        # 与引擎同一窗口：引擎按 bars=260 取数后剔除最新未完成 bar（→259 根）；参考序列也取
        # bars+1 根并按最后已收盘时间截断，避免把“最新未完成 bar”算进索引导致窗口整体错位
        # （合成源以当前时间结尾，窗口会随系统时间推进；只取 limit=result["bars"] 会偏一根）。
        cutoff_time = int(result["equity_curve"][-1]["time"])
        klines_by_symbol = {
            sym: [b for b in data_source.get_historical(sym, tf, limit=result["bars"] + 1) if int(b["time"]) <= cutoff_time]
            for sym in symbols
        }
    finally:
        try:
            data_source.close()
        except Exception:
            pass
    all_times = {b["time"] for rows in klines_by_symbol.values() for b in rows}
    index_by_symbol = {sym: {b["time"]: i for i, b in enumerate(rows)} for sym, rows in klines_by_symbol.items()}
    valid_actions = {"BUY", "SELL", "EXIT_LONG", "EXIT_SHORT"}
    for mk in result["markers"]:
        assert set(("time", "price", "action", "reason", "symbol")) <= set(mk.keys())
        assert mk["action"] in valid_actions
        assert mk["symbol"] in symbols
        assert mk["time"] in all_times

    # ---- 无未来函数（真实因子引擎）：
    # 每笔交易的开仓 bar 的前一根评估必须给出对应入场 flag；成交价 = 开仓 bar 的 open × (1±滑点)
    series_by_symbol = {sym: st["fe"].compute_series(scheme, rows) for sym, rows in klines_by_symbol.items()}
    for t in trades:
        sym = t["symbol"]
        rows = klines_by_symbol[sym]
        idx = index_by_symbol[sym][t["entry_time"]]
        assert idx >= 1, "不应在第 0 根 bar 入场"
        entry_flags = st["fe"].evaluate_bar(scheme, series_by_symbol[sym], idx - 1)["flags"]
        if t["side"] == "long":
            assert entry_flags["long_entry"] is True
            assert t["entry_price"] == pytest.approx(rows[idx]["open"] * (1 + slip), rel=1e-9)
        else:
            assert entry_flags["short_entry"] is True
            assert t["entry_price"] == pytest.approx(rows[idx]["open"] * (1 - slip), rel=1e-9)
        # 信号离场：前一根评估必须有对应离场 flag（反手场景则为反向入场 flag）
        if t["exit_reason"] == "signal_exit":
            ex_idx = index_by_symbol[sym][t["exit_time"]]
            ex_flags = st["fe"].evaluate_bar(scheme, series_by_symbol[sym], ex_idx - 1)["flags"]
            key = "long_exit" if t["side"] == "long" else "short_exit"
            assert ex_flags[key] is True

    # ---- 日志：backtest / orders / signals / factors
    assert st["logger"].query("backtest")
    assert st["logger"].query("orders")
    assert st["logger"].query("signals")
    assert st["logger"].query("factors")
    assert any(r.get("message", "").startswith("回测完成") for r in st["logger"].query("backtest"))

    # ---- 结果被仓库保存 / 列表 / latest / get
    saved = st["repo"].save_result("mean_reversion", result)
    assert saved["result_id"] == result["result_id"]
    listed = st["repo"].list_results("mean_reversion")
    assert listed and listed[0]["result_id"] == result["result_id"]
    latest = st["repo"].latest_result("mean_reversion")
    assert latest["result_id"] == result["result_id"]
    assert latest["metrics"]["total_trades"] == m["total_trades"]
    assert st["repo"].get_result("mean_reversion", result["result_id"])["result_id"] == result["result_id"]
    on_disk = st["paths"].results_dir / "mean_reversion" / ("%s.json" % result["result_id"])
    assert on_disk.is_file()
    disk = json.loads(on_disk.read_text(encoding="utf-8"))
    assert disk["result_id"] == result["result_id"] and len(disk["trades"]) == len(trades)
