"""核心引擎单元测试：内置指标、因子引擎、方案仓库。

全部离线、临时目录；不依赖其他 agent 的模块（不导入 backtest/live/api）。
"""
from __future__ import annotations

import copy
import json
import math
import statistics
from pathlib import Path

import pytest

from tradingflow.factors import (
    FACTOR_ID_PATTERN,
    FactorEngine,
    FactorEvaluationError,
    FactorRepository,
    FactorValidationError,
    RepositoryError,
    SCHEME_ID_PATTERN,
    SchemeExistsError,
    SchemeNotFoundError,
    SIGNAL_KEYS,
)
from tradingflow.indicators import BUILTIN_IDS, IndicatorError, IndicatorService
from tradingflow.synthetic import generate_klines
from tradingflow.timeframes import TIMEFRAMES

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
SCHEMES_DIR = CONFIG_DIR / "schemes"
ALL_SYMBOLS = [
    row["symbol"]
    for row in json.loads((CONFIG_DIR / "symbols.json").read_text(encoding="utf-8"))["symbols"]
]


# --------------------------------------------------------------------------- 测试工具
def make_bars(
    closes,
    *,
    opens=None,
    highs=None,
    lows=None,
    volumes=None,
    start=1_700_000_000_000,
    step=60_000,
):
    """构造合法 K 线；未给的 OHLC 用 close 推导。"""
    out = []
    for i, close in enumerate(closes):
        open_ = opens[i] if opens is not None else (closes[i - 1] if i else close)
        high = highs[i] if highs is not None else max(open_, close) + 1.0
        low = lows[i] if lows is not None else min(open_, close) - 1.0
        volume = volumes[i] if volumes is not None else 10.0
        out.append(
            {
                "time": int(start + i * step),
                "open": float(open_),
                "high": float(high),
                "low": float(low),
                "close": float(close),
                "volume": float(volume),
            }
        )
    return out


def load_scheme(name: str):
    return json.loads((SCHEMES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def minimal_scheme(scheme_id: str = "ab", factor_id: str = "ab"):
    return {
        "schema_version": 1,
        "id": scheme_id,
        "name": "边界方案",
        "timeframe": "5m",
        "symbols": ["BTC-USDT-SWAP"],
        "factors": [
            {
                "id": factor_id,
                "name": "A",
                "kind": "builtin",
                "indicator": "sma",
                "params": {"period": 2},
                "enabled": True,
            }
        ],
        "signals": {
            "long_entry": {"all": [{"left": factor_id, "op": ">", "right": 0}]},
        },
    }


def logic_scheme(signals):
    """两个因子 a / b 的轻量方案；evaluate_bar 只读 factors 名称与 signals。"""
    return {
        "id": "logic_test",
        "name": "逻辑测试",
        "timeframe": "5m",
        "symbols": ["BTC-USDT-SWAP"],
        "factors": [
            {
                "id": "a",
                "name": "因子A",
                "kind": "builtin",
                "indicator": "sma",
                "params": {"period": 2},
                "enabled": True,
            },
            {
                "id": "b",
                "name": "因子B",
                "kind": "builtin",
                "indicator": "sma",
                "params": {"period": 3},
                "enabled": True,
            },
        ],
        "signals": signals,
    }


@pytest.fixture()
def indicators(tmp_path):
    config = tmp_path / "indicators.json"
    config.write_text(json.dumps({"external": []}), encoding="utf-8")
    service = IndicatorService(config)
    yield service
    service.close()


@pytest.fixture()
def engine():
    # 使用项目配置（含外部指标 smart_money_pulse），只读；不修改 config/。
    service = IndicatorService(CONFIG_DIR / "indicators.json")
    yield FactorEngine(service)
    service.close()


# =========================================================================== 指标
class TestBuiltinIndicators:
    def test_builtin_catalog_and_copies(self, indicators):
        listed = indicators.list_indicators()
        ids = [item["id"] for item in listed]
        assert ids == BUILTIN_IDS
        # v5.0：内置指标从 10 扩充到 43（新增主流趋势/动量/波动/量价指标）
        assert len(BUILTIN_IDS) == 43
        assert {
            "sma", "ema", "rsi", "atr", "macd_hist", "bb_percent_b",
            "bb_width", "vwap", "volume_ratio", "roc",
        } <= set(ids)
        assert {
            "wma", "hma", "dema", "tema", "vwma", "cci", "williams_r", "stoch_k", "stoch_d",
            "stoch_rsi", "mfi", "obv", "adx", "plus_di", "minus_di", "trix", "ao", "cmf",
            "aroon_up", "aroon_down", "donchian_upper", "donchian_mid", "donchian_lower",
            "keltner_upper", "keltner_mid", "keltner_lower", "supertrend", "supertrend_dir",
            "psar", "ichimoku_tenkan", "ichimoku_kijun", "ichimoku_span_a", "ichimoku_span_b",
        } <= set(ids)
        for item in listed:
            assert item["kind"] == "builtin"
            assert item["name"] and item["description"]
            assert isinstance(item["params"], list) and item["params"]
            for param in item["params"]:
                assert {"name", "label", "type", "default"} <= set(param)
                assert param["type"] in ("int", "float", "select")
        # 返回副本：调用方修改不会污染注册表
        listed[0]["params"][0]["default"] = 999
        assert indicators.get_indicator("sma")["params"][0]["default"] == 20
        assert indicators.get_indicator("does_not_exist") is None
        # 43 个内置指标之外的未知 id 不应被误认
        assert all(item["id"] in BUILTIN_IDS for item in indicators.list_indicators())

    def test_sma_matches_manual_and_sources(self, indicators):
        bars = make_bars(
            [1, 2, 3, 4, 5],
            opens=[0, 1, 2, 3, 4],
            highs=[2, 3, 4, 5, 6],
            lows=[0, 1, 2, 3, 4],
            volumes=[10, 20, 30, 40, 50],
        )
        assert indicators.compute({"indicator": "sma", "params": {"period": 3}}, bars) == [
            None, None, 2.0, 3.0, 4.0,
        ]
        assert indicators.compute({"indicator": "sma", "params": {"period": 2, "source": "high"}}, bars) == [
            None, 2.5, 3.5, 4.5, 5.5,
        ]
        # hl2 = (high+low)/2 = [1,2,3,4,5]；hlc3 = [1,2,3,4,5]；ohlc4 = [0.75,1.75,2.75,3.75,4.75]
        assert indicators.compute({"indicator": "sma", "params": {"period": 2, "source": "hl2"}}, bars) == [
            None, 1.5, 2.5, 3.5, 4.5,
        ]
        assert indicators.compute({"indicator": "sma", "params": {"period": 2, "source": "hlc3"}}, bars) == [
            None, 1.5, 2.5, 3.5, 4.5,
        ]
        assert indicators.compute({"indicator": "sma", "params": {"period": 2, "source": "ohlc4"}}, bars) == [
            None, 1.25, 2.25, 3.25, 4.25,
        ]
        assert indicators.compute({"indicator": "sma", "params": {"period": 2, "source": "volume"}}, bars) == [
            None, 15.0, 25.0, 35.0, 45.0,
        ]
        # 字符串简写也接受（缺省 period=20 → 2 根不够 warmup）
        assert indicators.compute("sma", bars[:2]) == [None, None]
        assert indicators.compute({"indicator": "sma", "params": {"period": 2}}, bars[:2]) == [None, 1.5]

    def test_ema_seed_and_recursion(self, indicators):
        # 手算：period=3 → 种子 (10+11+13)/3；之后 alpha=0.5
        got = indicators.compute(
            {"indicator": "ema", "params": {"period": 3}}, make_bars([10, 11, 13, 12, 14, 16])
        )
        assert got[:2] == [None, None]
        assert got[2] == pytest.approx(34.0 / 3.0)
        assert got[3] == pytest.approx(0.5 * 12 + 0.5 * (34.0 / 3.0))
        assert got[4] == pytest.approx(0.5 * 14 + 0.5 * got[3])
        assert got[5] == pytest.approx(0.5 * 16 + 0.5 * got[4])

    def test_rsi_known_values_and_bounds(self, indicators):
        # +1, -0.5, +1, -0.5；period=3 → idx3 RSI=80；idx4 ≈ 61.5385
        got = indicators.compute(
            {"indicator": "rsi", "params": {"period": 3}},
            make_bars([10, 11, 10.5, 11.5, 11]),
        )
        assert got[:3] == [None, None, None]
        assert got[3] == pytest.approx(80.0)
        assert got[4] == pytest.approx(100.0 - 100.0 / (1.0 + (4.0 / 9.0) / (5.0 / 18.0)))
        up = indicators.compute({"indicator": "rsi", "params": {"period": 14}}, make_bars([float(i) for i in range(1, 30)]))
        assert up[14:] == [100.0] * (len(up) - 14)
        down = indicators.compute({"indicator": "rsi", "params": {"period": 14}}, make_bars([float(i) for i in range(30, 1, -1)]))
        assert down[14:] == [0.0] * (len(down) - 14)
        flat = indicators.compute({"indicator": "rsi", "params": {"period": 5}}, make_bars([7.0] * 12))
        assert flat[5:] == [50.0] * 7
        bars = generate_klines("BTC-USDT-SWAP", "5m", 200, base_price=100.0, volatility=0.02, seed=9)
        rsi = indicators.compute({"indicator": "rsi", "params": {}}, bars)
        values = [v for v in rsi if v is not None]
        assert values and all(0.0 <= v <= 100.0 for v in values)

    def test_atr_known_values(self, indicators):
        bars = make_bars(
            [9, 11, 10, 8],
            opens=[9, 9, 11, 10],
            highs=[10, 12, 11.5, 10.5],
            lows=[8, 9, 9.5, 7],
        )
        # TR = [2, 3, 2, 3.5]；period=2：idx1=2.5，idx2=(2.5+2)/2=2.25，idx3=(2.25+3.5)/2=2.875
        got = indicators.compute({"indicator": "atr", "params": {"period": 2}}, bars)
        assert got[0] is None
        assert got[1] == pytest.approx(2.5)
        assert got[2] == pytest.approx(2.25)
        assert got[3] == pytest.approx(2.875)
        # 真实波幅取 |high-prev_close| 的最大值（跳空）
        gap = make_bars([10, 20, 20], opens=[10, 20, 20], highs=[11, 25, 21], lows=[9, 19, 19])
        tr0 = 2.0
        tr1 = max(6.0, abs(25 - 10), abs(19 - 10))  # 15
        tr2 = max(2.0, abs(21 - 20), abs(19 - 20))  # 2
        atr = indicators.compute({"indicator": "atr", "params": {"period": 2}}, gap)
        assert atr[1] == pytest.approx((tr0 + tr1) / 2.0)
        assert atr[2] == pytest.approx((atr[1] + tr2) / 2.0)

    def test_macd_matches_reference(self, indicators):
        def ref_ema(values, period):
            out = [None] * len(values)
            seed = sum(values[:period]) / period
            out[period - 1] = seed
            alpha = 2.0 / (period + 1.0)
            for i in range(period, len(values)):
                out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
            return out

        closes = [100 + 3 * math.sin(i / 7.0) + i * 0.1 for i in range(70)]
        bars = make_bars(closes)
        fast, slow, signal = 5, 12, 4
        ema_fast = ref_ema(closes, fast)
        ema_slow = ref_ema(closes, slow)
        dif = [None if ema_fast[i] is None or ema_slow[i] is None else ema_fast[i] - ema_slow[i] for i in range(70)]
        dea = [None] * 70
        first = slow - 1
        seed = sum(dif[first : first + signal]) / signal
        dea[first + signal - 1] = seed
        alpha = 2.0 / (signal + 1.0)
        for i in range(first + signal, 70):
            dea[i] = alpha * dif[i] + (1.0 - alpha) * dea[i - 1]
        expected = [None if dif[i] is None or dea[i] is None else dif[i] - dea[i] for i in range(70)]
        got = indicators.compute(
            {"indicator": "macd_hist", "params": {"fast": fast, "slow": slow, "signal": signal}}, bars
        )
        assert len(got) == 70
        assert got[: first + signal - 1] == [None] * (first + signal - 1)
        for g, e in zip(got, expected):
            if e is None:
                assert g is None
            else:
                assert g == pytest.approx(e, abs=1e-12)
        # 常数价格 → warmup 之后全 0；默认 12/26/9 首值在 index 33
        flat = indicators.compute({"indicator": "macd_hist", "params": {}}, make_bars([100.0] * 60))
        assert flat[:33] == [None] * 33
        assert all(abs(v) < 1e-9 for v in flat[33:])

    def test_bollinger_percent_b_and_width(self, indicators):
        bars = make_bars([float(i) for i in range(1, 21)])
        pct = indicators.compute({"indicator": "bb_percent_b", "params": {"period": 5, "mult": 2.0}}, bars)
        width = indicators.compute({"indicator": "bb_width", "params": {"period": 5, "mult": 2.0}}, bars)
        assert pct[:4] == [None] * 4 and width[:4] == [None] * 4
        mean = 3.0
        std = statistics.pstdev([1.0, 2.0, 3.0, 4.0, 5.0])
        assert pct[4] == pytest.approx((5.0 - (mean - 2 * std)) / (4 * std))
        assert width[4] == pytest.approx((4 * std) / mean)
        flat = make_bars([5.0] * 20)
        pct_flat = indicators.compute({"indicator": "bb_percent_b", "params": {"period": 5}}, flat)
        width_flat = indicators.compute({"indicator": "bb_width", "params": {"period": 5}}, flat)
        assert pct_flat[4:] == [0.5] * 16
        assert width_flat[4:] == [0.0] * 16
        # 价格在上轨之上 → %B > 1；下轨之下 → < 0
        spike = make_bars([10.0] * 20 + [30.0])
        spike_pct = indicators.compute({"indicator": "bb_percent_b", "params": {"period": 20, "mult": 2.0}}, spike)
        assert spike_pct[-1] > 1.0

    def test_vwap_rolling_and_cumulative(self, indicators):
        bars = make_bars(
            [10, 20, 30],
            opens=[9, 19, 29],
            highs=[12, 22, 32],
            lows=[8, 18, 28],
            volumes=[1, 2, 3],
        )  # typical = [10, 20, 30]
        rolling = indicators.compute({"indicator": "vwap", "params": {"period": 2}}, bars)
        assert rolling[0] is None
        assert rolling[1] == pytest.approx((10 * 1 + 20 * 2) / 3.0)
        assert rolling[2] == pytest.approx((20 * 2 + 30 * 3) / 5.0)
        cumulative = indicators.compute({"indicator": "vwap", "params": {"period": 0}}, bars)
        assert cumulative[0] == pytest.approx(10.0)
        assert cumulative[1] == pytest.approx((10 * 1 + 20 * 2) / 3.0)
        assert cumulative[2] == pytest.approx((10 * 1 + 20 * 2 + 30 * 3) / 6.0)
        zero = make_bars([10, 20, 30], highs=[12, 22, 32], lows=[8, 18, 28], volumes=[0, 0, 0])
        assert indicators.compute({"indicator": "vwap", "params": {"period": 0}}, zero) == [None, None, None]
        assert indicators.compute({"indicator": "vwap", "params": {"period": 2}}, zero) == [None, None, None]

    def test_volume_ratio_and_roc(self, indicators):
        bars = make_bars([100, 110, 121, 133.1], volumes=[1, 2, 3, 6])
        ratio = indicators.compute({"indicator": "volume_ratio", "params": {"period": 2}}, bars)
        assert ratio[0] is None
        assert ratio[1] == pytest.approx(2 / 1.5)
        assert ratio[2] == pytest.approx(3 / 2.5)
        assert ratio[3] == pytest.approx(6 / 4.5)
        zero = make_bars([1, 2, 3], volumes=[0, 0, 0])
        assert indicators.compute({"indicator": "volume_ratio", "params": {"period": 2}}, zero) == [None, None, None]

        roc1 = indicators.compute({"indicator": "roc", "params": {"period": 1}}, bars)
        assert roc1[0] is None
        assert roc1[1:] == pytest.approx([10.0, 10.0, 10.0])
        roc2 = indicators.compute({"indicator": "roc", "params": {"period": 2}}, bars)
        assert roc2[:2] == [None, None]
        assert roc2[2:] == pytest.approx([21.0, 21.0])
        # source = high
        high_bars = make_bars([1, 2, 3], highs=[200, 220, 242], lows=[1, 2, 3])
        roc_high = indicators.compute({"indicator": "roc", "params": {"period": 1, "source": "high"}}, high_bars)
        assert roc_high[1:] == pytest.approx([10.0, 10.0])

    def test_all_builtins_no_lookahead(self, indicators):
        bars = generate_klines(
            "BTC-USDT-SWAP", "5m", 240, base_price=100.0, volatility=0.012, seed=3, end_time=1_766_586_400_000
        )
        full = {
            indicator_id: indicators.compute({"indicator": indicator_id, "params": {}}, bars)
            for indicator_id in BUILTIN_IDS
        }
        for n in (1, 4, 29, 120, 239):
            prefix = bars[:n]
            for indicator_id in BUILTIN_IDS:
                got = indicators.compute({"indicator": indicator_id, "params": {}}, prefix)
                assert len(got) == n
                assert got == full[indicator_id][:n], f"{indicator_id} 在 prefix={n} 时出现未来函数/非确定性"
        # 空 K 线：全部返回空数组
        for indicator_id in BUILTIN_IDS:
            assert indicators.compute({"indicator": indicator_id, "params": {}}, []) == []

    @pytest.mark.parametrize(
        "indicator_id, params, code",
        [
            ("sma", {"period": 0}, "PARAM_INVALID"),
            ("sma", {"period": 501}, "PARAM_INVALID"),
            ("sma", {"period": 2.5}, "PARAM_INVALID"),
            ("sma", {"period": True}, "PARAM_INVALID"),
            ("sma", {"period": "abc"}, "PARAM_INVALID"),
            ("sma", {"source": "median"}, "PARAM_INVALID"),
            ("sma", {"unknown": 1}, "PARAM_INVALID"),
            ("does_not_exist", {}, "INDICATOR_NOT_FOUND"),
            ("macd_hist", {"fast": 26, "slow": 26}, "PARAM_INVALID"),
            ("macd_hist", {"fast": 30, "slow": 26}, "PARAM_INVALID"),
            ("rsi", {"period": 0}, "PARAM_INVALID"),
            ("atr", {"period": 201}, "PARAM_INVALID"),
            ("bb_percent_b", {"mult": 0.0}, "PARAM_INVALID"),
            ("bb_width", {"period": 1}, "PARAM_INVALID"),
            ("volume_ratio", {"period": 0}, "PARAM_INVALID"),
            ("vwap", {"period": -1}, "PARAM_INVALID"),
        ],
    )
    def test_validate_params_rejects_invalid(self, indicators, indicator_id, params, code):
        with pytest.raises(IndicatorError) as excinfo:
            indicators.validate_params(indicator_id, params)
        assert excinfo.value.code == code
        assert excinfo.value.message
        assert excinfo.value.to_dict()["error"] == code

    def test_validate_params_defaults_and_coercion(self, indicators):
        assert indicators.validate_params("sma", {}) == {"period": 20, "source": "close"}
        assert indicators.validate_params("sma", None) == {"period": 20, "source": "close"}
        assert indicators.validate_params("sma", {"period": "15"}) == {"period": 15, "source": "close"}
        assert indicators.validate_params("sma", {"period": 15.0}) == {"period": 15, "source": "close"}
        assert indicators.validate_params("bb_width", {"mult": "2.5"}) == {"period": 20, "mult": 2.5}
        assert indicators.validate_params("vwap", {"period": 0}) == {"period": 0}
        assert indicators.validate_params("volume_ratio", {"period": 1}) == {"period": 1}
        assert indicators.validate_params("macd_hist", {"fast": "5", "slow": 10.0, "signal": 4}) == {
            "fast": 5, "slow": 10, "signal": 4,
        }
        with pytest.raises(IndicatorError):
            indicators.validate_params("sma", ["period", 5])  # type: ignore[arg-type]
        with pytest.raises(IndicatorError):
            indicators.validate_params("", {})

    def test_compute_rejects_bad_factor_and_klines(self, indicators):
        bars = make_bars([1, 2, 3])
        with pytest.raises(IndicatorError) as excinfo:
            indicators.compute({"indicator": "sma", "kind": "external", "params": {}}, bars)
        assert excinfo.value.code == "INDICATOR_KIND_MISMATCH"
        with pytest.raises(IndicatorError) as excinfo:
            indicators.compute({"indicator": "nope", "params": {}}, bars)
        assert excinfo.value.code == "INDICATOR_NOT_FOUND"
        with pytest.raises(IndicatorError):
            indicators.compute({"params": {}}, bars)  # missing indicator
        with pytest.raises(IndicatorError) as excinfo:
            indicators.compute({"indicator": "sma", "params": {}}, "not-a-list")  # type: ignore[arg-type]
        assert excinfo.value.code == "DATA_INVALID"
        bad = make_bars([1, 2, 3])
        del bad[1]["close"]
        with pytest.raises(IndicatorError) as excinfo:
            indicators.compute({"indicator": "sma", "params": {}}, bad)
        assert excinfo.value.code == "DATA_INVALID"
        nan_bars = make_bars([1, 2, 3])
        nan_bars[2]["high"] = float("nan")
        with pytest.raises(IndicatorError) as excinfo:
            indicators.compute({"indicator": "atr", "params": {"period": 2}}, nan_bars)
        assert excinfo.value.code == "DATA_INVALID"

    def test_config_reload_and_bad_entries(self, tmp_path):
        config = tmp_path / "indicators.json"
        config.write_text(json.dumps({"external": []}), encoding="utf-8")
        service = IndicatorService(config)
        try:
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS
            # 非法条目被跳过且不影响内置指标；同 id 冲突、非法 kind、缺 script 均跳过
            config.write_text(
                json.dumps(
                    {
                        "external": [
                            {"id": "sma", "kind": "http", "url": "http://127.0.0.1:1/x"},
                            {"id": "bad_kind", "kind": "grpc"},
                            {"id": "missing_script", "kind": "python_worker"},
                            {"id": "Bad-Id", "kind": "http", "url": "http://127.0.0.1:1/x"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS
            # 损坏的 JSON：保留上一次成功结果（仍是内置），并记录 last_load_error
            config.write_text("{not valid json", encoding="utf-8")
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS
            assert service.last_load_error()
            # 删除配置 → 内置仍可用
            config.unlink()
            assert [item["id"] for item in service.list_indicators()] == BUILTIN_IDS
            service.refresh()
            assert service.last_load_error() is None
        finally:
            service.close()


# =========================================================================== 因子校验
class TestSchemeValidation:
    def test_shipped_schemes_validate_and_evaluate(self, engine):
        assert engine.validate_scheme(minimal_scheme(), ALL_SYMBOLS) == []
        for name in ("trend_momentum", "mean_reversion", "liquidity_pulse"):
            scheme = load_scheme(name)
            errors = engine.validate_scheme(scheme, ALL_SYMBOLS)
            assert errors == [], f"{name} 校验失败: {errors}"
            bars = generate_klines(
                scheme["symbols"][0],
                scheme["timeframe"],
                120,
                base_price=100.0,
                volatility=0.012,
                seed=5,
                end_time=1_766_586_400_000,
            )
            series = engine.compute_series(scheme, bars)
            expected_ids = [
                factor["id"] for factor in scheme["factors"] if factor.get("enabled", True)
            ]
            assert list(series) == expected_ids
            assert all(len(values) == len(bars) for values in series.values())
            result = engine.evaluate_latest_closed(scheme, bars, symbol=scheme["symbols"][0])
            assert result["index"] == len(bars) - 2
            assert result["symbol"] == scheme["symbols"][0]
            assert result["timeframe"] == scheme["timeframe"]
            assert result["time"] == bars[-2]["time"]
            assert result["price"] == pytest.approx(bars[-2]["close"])
            assert set(result["flags"]) == set(SIGNAL_KEYS)
            assert all(isinstance(value, bool) for value in result["flags"].values())
            assert set(result["values"]) == set(expected_ids)
            assert result["action"] in ("BUY", "SELL", "EXIT_LONG", "EXIT_SHORT", "HOLD")
            assert isinstance(result["conflict"], bool)
            assert isinstance(result["reasons"], list)
            if not any(result["flags"].values()):
                assert result["reasons"] == []
            else:
                assert result["reasons"]
        assert isinstance(engine.indicators.list_indicators(), list)

    def _cases(self):
        def set_disabled(s):
            s["factors"][0]["enabled"] = False

        def no_entries(s):
            s["signals"].pop("long_entry", None)
            s["signals"].pop("short_entry", None)

        def both_all_any(s):
            s["signals"]["long_entry"]["any"] = [{"left": "rsi14", "op": ">", "right": 50}]

        return [
            ("bad scheme id", lambda s: s.update(id="Bad ID"), "id"),
            ("empty name", lambda s: s.update(name="   "), "name"),
            ("bad description", lambda s: s.update(description=123), "description"),
            ("bad timeframe", lambda s: s.update(timeframe="2m"), "timeframe"),
            ("empty symbols", lambda s: s.update(symbols=[]), "symbols"),
            ("unknown symbol", lambda s: s["symbols"].append("FOO-USDT-SWAP"), "未知标的"),
            ("duplicate symbol", lambda s: s["symbols"].append(s["symbols"][0]), "重复"),
            ("bad enabled", lambda s: s.update(enabled="yes"), "enabled"),
            ("bad tags", lambda s: s.update(tags="趋势"), "tags"),
            ("empty factors", lambda s: s.update(factors=[]), "factors"),
            ("bad factor id", lambda s: s["factors"][0].update(id="1bad"), "id"),
            ("duplicate factor id", lambda s: s["factors"][1].update(id="ema_fast"), "重复"),
            ("empty factor name", lambda s: s["factors"][0].update(name=""), "name"),
            ("unknown indicator", lambda s: s["factors"][0].update(indicator="no_such_indicator"), "未知指标"),
            ("kind mismatch", lambda s: s["factors"][0].update(kind="external"), "不一致"),
            ("bad params type", lambda s: s["factors"][0].update(params=[1, 2]), "params"),
            ("bad param value", lambda s: s["factors"][0].update(params={"period": 0}), "参数"),
            ("unknown param", lambda s: s["factors"][0].update(params={"period": 5, "bogus": 1}), "不支持参数"),
            ("disabled factor referenced", set_disabled, "已禁用"),
            ("signals not object", lambda s: s.update(signals=[]), "signals"),
            ("unknown signal key", lambda s: s["signals"].update(extra_signal={"all": []}), "未知信号"),
            ("no entry signal", no_entries, "至少"),
            ("empty signal", lambda s: s["signals"].update(long_exit={}), "不能为空"),
            ("all/any mixed", both_all_any, "多余字段"),
            ("empty all", lambda s: s["signals"]["long_entry"].update(all=[]), "非空数组"),
            ("unknown left factor", lambda s: s["signals"]["long_entry"]["all"][0].update(left="ghost"), "不存在"),
            (
                "unknown right factor",
                lambda s: s["signals"]["long_entry"]["all"][0].update(right={"factor": "ghost"}),
                "不存在",
            ),
            (
                "right factor bad shape",
                lambda s: s["signals"]["long_entry"]["all"][0].update(right={"factor": "ema_slow", "x": 1}),
                "未知字段",
            ),
            ("bad op", lambda s: s["signals"]["long_entry"]["all"][0].update(op="=>"), "op"),
            ("bad right type", lambda s: s["signals"]["long_entry"]["all"][0].update(right="50"), "right"),
            ("missing right", lambda s: s["signals"]["long_entry"]["all"][0].pop("right"), "缺少 right"),
            (
                "extra leaf key",
                lambda s: s["signals"]["long_entry"]["all"][0].update(weight=1),
                "未知字段",
            ),
            ("missing not child", lambda s: s["signals"].update(long_exit={"not": {}}), "非空对象"),
            ("invalid node", lambda s: s["signals"].update(long_exit={"foo": 1}), "条件节点"),
        ]

    def test_validate_scheme_reports_errors(self, engine):
        base = load_scheme("trend_momentum")
        assert engine.validate_scheme(base, ALL_SYMBOLS) == []
        for label, mutate, needle in self._cases():
            scheme = copy.deepcopy(base)
            mutate(scheme)
            errors = engine.validate_scheme(scheme, ALL_SYMBOLS)
            assert isinstance(errors, list) and errors, f"{label}: 应产生错误"
            assert all(isinstance(error, str) and error for error in errors)
            assert any(needle in error for error in errors), f"{label}: 错误中缺少 {needle!r}: {errors}"
        # 未知标的仅在传入 known_symbols 时校验
        scheme = copy.deepcopy(base)
        scheme["symbols"].append("FOO-USDT-SWAP")
        assert engine.validate_scheme(scheme, None) == []
        assert engine.validate_scheme(scheme, ALL_SYMBOLS)

    def test_validate_scheme_id_boundaries(self, engine):
        assert engine.validate_scheme(minimal_scheme("ab", "ab"), None) == []
        for bad_sid in ("a", "A1", "a b", "x" * 49, "-ab", ""):
            errors = engine.validate_scheme(minimal_scheme(bad_sid, "ab"), None)
            assert any("id" in error for error in errors), (bad_sid, errors)
        for bad_fid in ("a", "A1", "1ab", "x" * 33, ""):
            scheme = minimal_scheme("ab", "ab")
            scheme["factors"][0]["id"] = bad_fid
            scheme["signals"]["long_entry"]["all"][0]["left"] = bad_fid
            errors = engine.validate_scheme(scheme, None)
            assert any("id" in error for error in errors), (bad_fid, errors)
        # 因子 kind 缺省 → 按注册表推断，不报错
        scheme = minimal_scheme()
        scheme["factors"][0].pop("kind")
        assert engine.validate_scheme(scheme, None) == []
        # 参数缺省 → 用默认值，不报错
        scheme = minimal_scheme()
        scheme["factors"][0].pop("params")
        assert engine.validate_scheme(scheme, None) == []

    def test_validate_or_raise(self, engine):
        bad = load_scheme("trend_momentum")
        bad["signals"].pop("long_entry")
        bad["signals"].pop("short_entry")
        bad["factors"][0]["indicator"] = "nope"
        with pytest.raises(FactorValidationError) as excinfo:
            engine.validate_or_raise(bad, ALL_SYMBOLS)
        exc = excinfo.value
        assert isinstance(exc, ValueError)
        assert isinstance(exc.errors, list) and len(exc.errors) >= 2
        assert all("nope" in e or "入场" in e or "至少" in e for e in exc.errors)
        assert exc.to_dict()["error"] == "SCHEME_INVALID"
        assert exc.to_dict()["details"]["errors"] == exc.errors
        good = load_scheme("mean_reversion")
        assert engine.validate_or_raise(good, ALL_SYMBOLS) is good


# =========================================================================== 因子评估
class TestFactorEvaluation:
    def test_cross_above_semantics(self, engine):
        scheme = logic_scheme({"long_entry": {"all": [{"left": "a", "op": "cross_above", "right": 10}]}})
        series = {"a": [9.0, 10.0, 11.0, 10.0, 9.0, 11.0], "b": [0.0] * 6}
        flags = [engine.evaluate_bar(scheme, series, i)["flags"]["long_entry"] for i in range(6)]
        # idx0/idx1 不允许交叉；idx2 10→11 上穿；idx5 9→11 上穿；其余 false
        assert flags == [False, False, True, False, False, True]
        result = engine.evaluate_bar(scheme, series, 2)
        assert result["action"] == "BUY"
        assert result["conflict"] is False
        text = "；".join(result["reasons"])
        assert "因子A" in text and "上穿" in text and "10" in text and "11" in text

    def test_cross_below_semantics_and_none(self, engine):
        scheme = logic_scheme({"short_entry": {"all": [{"left": "a", "op": "cross_below", "right": 10}]}})
        series = {"a": [11.0, 10.0, 9.0, 10.0, 11.0], "b": [0.0] * 5}
        flags = [engine.evaluate_bar(scheme, series, i)["flags"]["short_entry"] for i in range(5)]
        assert flags == [False, False, True, False, False]
        result = engine.evaluate_bar(scheme, series, 2)
        assert result["action"] == "SELL"
        assert "下穿" in "；".join(result["reasons"])
        # 任一为 None → 交叉 False（即使当前已越过）
        none_series = {"a": [None, 9.0, None, 11.0], "b": [0.0] * 4}
        flags = [engine.evaluate_bar(scheme, none_series, i)["flags"]["short_entry"] for i in range(4)]
        assert flags == [False, False, False, False]
        # 已有 None 的序列也会正常返回 values（None）
        res = engine.evaluate_bar(scheme, none_series, 0)
        assert res["values"]["a"] is None and res["values"]["b"] == 0.0
        assert res["reasons"] == []

    def test_numeric_operators_and_factor_operand(self, engine):
        for op, expected in ((">", False), (">=", True), ("<", False), ("<=", True)):
            scheme = logic_scheme({"long_entry": {"all": [{"left": "a", "op": op, "right": 10}]}})
            series = {"a": [10.0], "b": [1.0]}
            result = engine.evaluate_bar(scheme, series, 0)
            assert result["flags"]["long_entry"] is expected, op
            if expected:
                assert result["action"] == "BUY"
                assert result["reasons"]
            else:
                assert result["action"] == "HOLD"
                assert result["reasons"] == []
        scheme = logic_scheme(
            {
                "long_entry": {"all": [{"left": "a", "op": ">", "right": {"factor": "b"}}]},
                "short_entry": {"all": [{"left": "a", "op": "<", "right": {"factor": "b"}}]},
            }
        )
        assert engine.evaluate_bar(scheme, {"a": [5.0], "b": [3.0]}, 0)["action"] == "BUY"
        assert engine.evaluate_bar(scheme, {"a": [3.0], "b": [5.0]}, 0)["action"] == "SELL"
        assert engine.evaluate_bar(scheme, {"a": [3.0], "b": [3.0]}, 0)["action"] == "HOLD"
        # 右值是因子但该因子为 None → 条件 False
        assert engine.evaluate_bar(scheme, {"a": [5.0], "b": [None]}, 0)["action"] == "HOLD"
        text = "；".join(engine.evaluate_bar(scheme, {"a": [5.0], "b": [3.0]}, 0)["reasons"])
        assert "因子A" in text and "因子B" in text and "5" in text and "3" in text

    def test_nested_all_any_not(self, engine):
        cond = {
            "all": [
                {"any": [
                    {"left": "a", "op": ">", "right": 10},
                    {"left": "a", "op": "<", "right": -10},
                ]},
                {"not": {"left": "b", "op": ">", "right": 50}},
            ]
        }
        scheme = logic_scheme({"long_entry": cond})
        series = {"a": [11.0, 0.0, 11.0, -11.0], "b": [40.0, 40.0, 60.0, 40.0]}
        flags = [engine.evaluate_bar(scheme, series, i)["flags"]["long_entry"] for i in range(4)]
        assert flags == [True, False, False, True]
        result = engine.evaluate_bar(scheme, series, 0)
        text = "；".join(result["reasons"])
        assert result["action"] == "BUY"
        assert "因子A" in text and "11" in text and "10" in text
        assert "不满足条件" in text and "因子B" in text and "50" in text and "40" in text
        # any 只记录命中的分支
        any_scheme = logic_scheme({"long_entry": {"any": [
            {"left": "a", "op": ">", "right": 10},
            {"left": "b", "op": ">", "right": 10},
        ]}})
        one = "；".join(engine.evaluate_bar(any_scheme, {"a": [11.0], "b": [0.0]}, 0)["reasons"])
        assert "因子A" in one and "因子B" not in one
        both = "；".join(engine.evaluate_bar(any_scheme, {"a": [11.0], "b": [20.0]}, 0)["reasons"])
        assert "因子A" in both and "因子B" in both
        # not(any(...))：子条件全部不成立才为真
        not_any = logic_scheme({"long_entry": {"not": {"any": [
            {"left": "a", "op": ">", "right": 10},
            {"left": "b", "op": ">", "right": 10},
        ]}}})
        assert engine.evaluate_bar(not_any, {"a": [1.0], "b": [2.0]}, 0)["flags"]["long_entry"] is True
        assert "不满足条件" in "；".join(engine.evaluate_bar(not_any, {"a": [1.0], "b": [2.0]}, 0)["reasons"])
        assert "或" in "；".join(engine.evaluate_bar(not_any, {"a": [1.0], "b": [2.0]}, 0)["reasons"])
        res = engine.evaluate_bar(not_any, {"a": [1.0], "b": [20.0]}, 0)
        assert res["flags"]["long_entry"] is False and res["reasons"] == []
        # not(all(...))
        not_all = logic_scheme({"long_entry": {"not": {"all": [
            {"left": "a", "op": ">", "right": 0},
            {"left": "b", "op": ">", "right": 0},
        ]}}})
        assert engine.evaluate_bar(not_all, {"a": [1.0], "b": [-1.0]}, 0)["flags"]["long_entry"] is True
        assert engine.evaluate_bar(not_all, {"a": [1.0], "b": [1.0]}, 0)["flags"]["long_entry"] is False
        # 多层嵌套 not(not(...))
        double_not = logic_scheme({"long_entry": {"not": {"not": {"left": "a", "op": ">", "right": 10}}}})
        assert engine.evaluate_bar(double_not, {"a": [11.0]}, 0)["flags"]["long_entry"] is True
        assert engine.evaluate_bar(double_not, {"a": [9.0]}, 0)["flags"]["long_entry"] is False

    def test_conflict_and_action_priority(self, engine):
        base_signals = {
            "long_entry": {"all": [{"left": "a", "op": ">", "right": 10}]},
            "short_entry": {"all": [{"left": "b", "op": ">", "right": 10}]},
            "long_exit": {"all": [{"left": "a", "op": "<", "right": 5}]},
            "short_exit": {"all": [{"left": "b", "op": "<", "right": 5}]},
        }
        scheme = logic_scheme(base_signals)
        both = engine.evaluate_bar(scheme, {"a": [11.0], "b": [11.0]}, 0)
        assert both["flags"] == {
            "long_entry": True, "short_entry": True, "long_exit": False, "short_exit": False,
        }
        assert both["conflict"] is True
        assert both["action"] == "HOLD"
        assert len(both["reasons"]) == 2
        assert "做多入场" in both["reasons"][0] and "做空入场" in both["reasons"][1]

        assert engine.evaluate_bar(scheme, {"a": [11.0], "b": [10.0]}, 0)["action"] == "BUY"
        assert engine.evaluate_bar(scheme, {"a": [10.0], "b": [11.0]}, 0)["action"] == "SELL"
        assert engine.evaluate_bar(scheme, {"a": [1.0], "b": [10.0]}, 0)["action"] == "EXIT_LONG"
        assert engine.evaluate_bar(scheme, {"a": [10.0], "b": [1.0]}, 0)["action"] == "EXIT_SHORT"
        hold = engine.evaluate_bar(scheme, {"a": [10.0], "b": [10.0]}, 0)
        assert hold["action"] == "HOLD" and hold["reasons"] == [] and hold["conflict"] is False
        # 入场与离场同时成立：action 展示入场优先级（执行仍读 flags）
        mixed = engine.evaluate_bar(scheme, {"a": [11.0], "b": [1.0]}, 0)
        assert mixed["flags"]["long_entry"] and mixed["flags"]["short_exit"]
        assert mixed["action"] == "BUY"

    def test_out_of_range_and_bad_inputs(self, engine):
        scheme = logic_scheme({"long_entry": {"all": [{"left": "a", "op": ">", "right": 10}]}})
        series = {"a": [11.0, 12.0], "b": [0.0, 0.0]}
        for index in (2, 99, -1, True):  # type: ignore[comparison-overlap]
            result = engine.evaluate_bar(scheme, series, index)
            assert result["action"] == "HOLD"
            assert all(value is False for value in result["flags"].values())
            assert result["reasons"] == []
            assert result["values"] == {"a": None, "b": None}
        assert engine.evaluate_bar({}, {}, 0)["action"] == "HOLD"
        assert engine.evaluate_bar(scheme, None, 0)["action"] == "HOLD"  # type: ignore[arg-type]
        # 结构残缺的条件不抛异常，仅按无信号处理
        weird = logic_scheme({"long_entry": {"all": [{"left": "ghost", "op": "???", "right": "x"}]}})
        assert engine.evaluate_bar(weird, series, 0)["action"] == "HOLD"

    def test_values_and_reasons_no_trigger(self, engine):
        scheme = logic_scheme({"long_entry": {"all": [{"left": "a", "op": ">", "right": 100}]}})
        result = engine.evaluate_bar(scheme, {"a": [5.0, 6.0], "b": [1.0, 2.0]}, 1)
        assert result["flags"]["long_entry"] is False
        assert result["reasons"] == []
        assert result["action"] == "HOLD"
        assert result["values"] == {"a": 6.0, "b": 2.0}
        result = engine.evaluate_bar(scheme, {"a": [5.0, None], "b": [1.0, 2.0]}, 1)
        assert result["values"] == {"a": None, "b": 2.0}

    def test_compute_series_skips_disabled(self, engine, indicators):
        scheme = {
            "id": "compute_test",
            "name": "序列测试",
            "timeframe": "5m",
            "symbols": ["BTC-USDT-SWAP"],
            "factors": [
                {"id": "fast", "name": "快", "kind": "builtin", "indicator": "sma", "params": {"period": 3}, "enabled": True},
                {"id": "off", "name": "关", "kind": "builtin", "indicator": "ema", "params": {"period": 5}, "enabled": False},
                {"id": "slow", "name": "慢", "kind": "builtin", "indicator": "rsi", "params": {"period": 5}, "enabled": True},
            ],
            "signals": {"long_entry": {"all": [{"left": "fast", "op": ">", "right": 0}]}},
        }
        bars = make_bars([float(i) for i in range(1, 16)])
        series = engine.compute_series(scheme, bars)
        assert list(series) == ["fast", "slow"]
        assert "off" not in series
        assert series["fast"] == indicators.compute({"indicator": "sma", "params": {"period": 3}}, bars)
        assert series["slow"] == indicators.compute({"indicator": "rsi", "params": {"period": 5}}, bars)
        assert engine.compute_series(scheme, []) == {"fast": [], "slow": []}
        # 禁用因子即使指标不存在也不会被计算/报错（校验会另行报错，但 compute_series 跳过）
        broken = copy.deepcopy(scheme)
        broken["factors"][1]["indicator"] = "no_such_indicator"
        assert list(engine.compute_series(broken, bars)) == ["fast", "slow"]
        # kind 不一致 → FactorValidationError
        mismatch = copy.deepcopy(scheme)
        mismatch["factors"][0]["kind"] = "external"
        with pytest.raises(FactorValidationError):
            engine.compute_series(mismatch, bars)
        # 未知指标（启用因子）→ IndicatorError
        unknown = copy.deepcopy(scheme)
        unknown["factors"][0]["indicator"] = "no_such_indicator"
        with pytest.raises(IndicatorError) as excinfo:
            engine.compute_series(unknown, bars)
        assert excinfo.value.code == "INDICATOR_NOT_FOUND"
        with pytest.raises(FactorValidationError):
            engine.compute_series({"factors": "nope"}, bars)  # type: ignore[arg-type]

    def test_evaluate_latest_closed_fields_and_min_bars(self, engine):
        scheme = logic_scheme({"long_entry": {"all": [{"left": "a", "op": "cross_above", "right": 10}]}})
        # closes 8,12,13,14 → sma2 = [None,10,12.5,13.5]；index=2：10→12.5 上穿 10
        bars = make_bars([8, 12, 13, 14])
        result = engine.evaluate_latest_closed(scheme, bars, symbol="BTC-USDT-SWAP")
        assert result["index"] == 2
        assert result["flags"]["long_entry"] is True
        assert result["action"] == "BUY"
        assert result["time"] == bars[2]["time"]
        assert result["price"] == pytest.approx(13.0)
        assert result["timeframe"] == "5m"
        assert result["symbol"] == "BTC-USDT-SWAP"
        assert result["values"]["a"] == pytest.approx(12.5)
        assert "上穿" in "；".join(result["reasons"])
        for bad in ([], [bars[0]], None, "nope"):
            with pytest.raises(FactorEvaluationError):
                engine.evaluate_latest_closed(scheme, bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                engine.evaluate_latest_closed(scheme, bad)  # type: ignore[arg-type]
        with pytest.raises(FactorValidationError):
            engine.evaluate_latest_closed([], bars)  # type: ignore[arg-type]

    def test_evaluate_latest_closed_symbol_resolution(self, engine):
        scheme = logic_scheme({"long_entry": {"all": [{"left": "a", "op": ">", "right": 0}]}})
        bars = make_bars([8, 12, 13, 14])
        # 显式参数优先
        assert engine.evaluate_latest_closed(scheme, bars, symbol="EXPLICIT")["symbol"] == "EXPLICIT"
        # scheme["symbol"]
        scheme["symbol"] = "ETH-USDT-SWAP"
        assert engine.evaluate_latest_closed(scheme, bars)["symbol"] == "ETH-USDT-SWAP"
        # 显式参数覆盖 scheme["symbol"]
        assert engine.evaluate_latest_closed(scheme, bars, symbol="OVERRIDE")["symbol"] == "OVERRIDE"
        scheme.pop("symbol")
        # kline 行里的 symbol
        bars[2]["symbol"] = "SOL-USDT-SWAP"
        assert engine.evaluate_latest_closed(scheme, bars)["symbol"] == "SOL-USDT-SWAP"
        bars[2].pop("symbol")
        # 单标的 symbols 回退
        assert engine.evaluate_latest_closed(scheme, bars)["symbol"] == "BTC-USDT-SWAP"
        # 多标的且无其他来源 → 回退到方案首个标的（不能凭空猜，但至少是方案内标的）
        scheme["symbols"] = ["BTC-USDT-SWAP", "ETH-USDT-SWAP"]
        assert engine.evaluate_latest_closed(scheme, bars)["symbol"] == "BTC-USDT-SWAP"
        # 完全没有标的来源 → None
        scheme["symbols"] = []
        assert engine.evaluate_latest_closed(scheme, bars)["symbol"] is None

    def test_no_lookahead_signals(self, engine):
        scheme = load_scheme("trend_momentum")
        bars = generate_klines(
            "BTC-USDT-SWAP", "5m", 220, base_price=68000.0, volatility=0.002, seed=11, end_time=1_766_586_400_000
        )
        full = engine.compute_series(scheme, bars)
        prefix = engine.compute_series(scheme, bars[:200])
        for factor_id in full:
            assert prefix[factor_id] == full[factor_id][:200]
        for index in (0, 25, 150, 198):
            assert engine.evaluate_bar(scheme, full, index) == engine.evaluate_bar(scheme, prefix, index)
        latest = engine.evaluate_latest_closed(scheme, bars[:200], symbol="BTC-USDT-SWAP")
        reference = engine.evaluate_bar(scheme, full, 198)
        assert latest["index"] == 198
        assert latest["flags"] == reference["flags"]
        assert latest["action"] == reference["action"]
        assert latest["reasons"] == reference["reasons"]
        assert latest["values"] == reference["values"]


# =========================================================================== 仓库
def _sample_scheme(scheme_id: str = "test_scheme", name: str = "测试方案"):
    scheme = minimal_scheme(scheme_id, "ab")
    scheme["name"] = name
    return scheme


@pytest.fixture()
def repo(tmp_path):
    return FactorRepository(tmp_path / "schemes", tmp_path / "results", max_results_per_scheme=20)


class TestFactorRepository:
    def test_crud_and_summary(self, repo):
        scheme = _sample_scheme()
        stored = repo.save_scheme(scheme)
        assert stored == scheme and stored is not scheme
        listed = repo.list_schemes()
        assert [item["id"] for item in listed] == ["test_scheme"]
        summary = listed[0]
        assert summary["name"] == "测试方案"
        assert summary["factor_count"] == 1
        assert summary["enabled_factor_count"] == 1
        assert summary["signal_count"] == 1
        assert summary["timeframe"] == "5m"
        assert summary["symbols"] == ["BTC-USDT-SWAP"]
        assert "factors" not in summary and "signals" not in summary
        assert summary["latest_metrics"] is None
        assert summary["latest_result_id"] is None
        assert summary["updated_at"].endswith("Z")
        assert isinstance(summary["updated_at_ms"], int) and summary["updated_at_ms"] > 0
        # get 返回副本
        got = repo.get_scheme("test_scheme")
        assert got == scheme
        got["name"] = "被改坏"
        assert repo.get_scheme("test_scheme")["name"] == "测试方案"
        # 多次保存覆盖（文件名即 id）
        scheme["name"] = "改名"
        repo.save_scheme(scheme)
        assert repo.get_scheme("test_scheme")["name"] == "改名"
        assert len(list((repo.schemes_dir).glob("*.json"))) == 1

    def test_id_safety_and_errors(self, repo, tmp_path):
        for bad in ("../evil", "a/b", "Bad", "a", "x" * 49, "", None, 123):
            with pytest.raises((FactorValidationError, ValueError)):
                repo.save_scheme({"id": bad})
        with pytest.raises(FactorValidationError):
            repo.save_scheme("not a dict")  # type: ignore[arg-type]
        with pytest.raises(SchemeNotFoundError):
            repo.get_scheme("missing")
        with pytest.raises(SchemeNotFoundError):
            repo.get_scheme("../evil")
        with pytest.raises(SchemeNotFoundError):
            repo.delete_scheme("missing")
        assert list((tmp_path / "schemes").glob("*.json")) == []

    def test_delete_scheme(self, repo):
        repo.save_scheme(_sample_scheme("first_scheme"))
        repo.save_scheme(_sample_scheme("second_scheme"))
        assert [item["id"] for item in repo.list_schemes()] == ["first_scheme", "second_scheme"]
        assert repo.delete_scheme("first_scheme") is True
        with pytest.raises(SchemeNotFoundError):
            repo.get_scheme("first_scheme")
        assert [item["id"] for item in repo.list_schemes()] == ["second_scheme"]
        with pytest.raises(SchemeNotFoundError):
            repo.delete_scheme("first_scheme")
        assert repo.scheme_exists("second_scheme") is True
        assert repo.scheme_exists("first_scheme") is False

    def test_export_import(self, repo, tmp_path):
        scheme = _sample_scheme("exported_scheme", "导出方案")
        repo.save_scheme(scheme)
        exported = repo.export_scheme("exported_scheme")
        assert exported["format"] == "tradingflow.scheme.v1"
        assert exported["exported_at"].endswith("Z")
        assert exported["scheme"] == scheme
        with pytest.raises(SchemeNotFoundError):
            repo.export_scheme("missing")

        other = FactorRepository(tmp_path / "schemes2", tmp_path / "results2")
        # wrapper 导入
        imported = other.import_scheme(exported)
        assert imported == scheme
        assert other.get_scheme("exported_scheme") == scheme
        # 已存在 → SchemeExistsError
        with pytest.raises(SchemeExistsError) as excinfo:
            other.import_scheme(exported)
        assert excinfo.value.to_dict()["error"] == "SCHEME_EXISTS"
        assert isinstance(excinfo.value, RepositoryError)
        # overwrite=True 覆盖
        changed = copy.deepcopy(scheme)
        changed["name"] = "覆盖后"
        other.import_scheme({"format": "tradingflow.scheme.v1", "exported_at": "x", "scheme": changed}, overwrite=True)
        assert other.get_scheme("exported_scheme")["name"] == "覆盖后"
        # 裸 scheme 导入
        bare = _sample_scheme("bare_scheme", "裸方案")
        other.import_scheme(bare)
        assert other.get_scheme("bare_scheme") == bare
        # 非法导入数据
        for bad in ("nope", [1, 2], {"format": "other.v9", "scheme": bare}, {"format": "tradingflow.scheme.v1"}, {"scheme": "x"}):
            with pytest.raises(RepositoryError):
                other.import_scheme(bad)
        with pytest.raises(FactorValidationError):
            other.import_scheme({"id": "Bad Id"})

    def test_results_save_list_latest_and_summary(self, repo):
        repo.save_scheme(_sample_scheme("res_scheme", "结果方案"))
        results = []
        for i in range(3):
            result = {
                "result_id": f"bt_{i:02d}",
                "scheme_id": "res_scheme",
                "scheme_name": "结果方案",
                "created_at": f"2026-12-2{i}T00:00:00.000Z",
                "started_at": "2026-12-20T00:00:00.000Z",
                "finished_at": "2026-12-20T00:00:01.000Z",
                "duration_ms": 1000 + i,
                "symbols": ["BTC-USDT-SWAP"],
                "timeframe": "5m",
                "bars": 600,
                "source": "synthetic",
                "source_is_demo": True,
                "config": {"initial_balance": 100000.0},
                "metrics": {"total_trades": i, "net_profit": float(i) * 10},
                "equity_curve": [{"time": 1, "equity": 100000.0}],
                "trades": [{"id": "t"}],
                "markers": [{"time": 1, "action": "BUY"}],
                "warnings": ["w1", "w2"],
                "risk": {"halted": False},
            }
            stored = repo.save_result("res_scheme", result)
            assert stored["result_id"] == f"bt_{i:02d}"
            assert stored["scheme_id"] == "res_scheme"
            results.append(result)
        summaries = repo.list_results("res_scheme")
        assert [item["result_id"] for item in summaries] == ["bt_02", "bt_01", "bt_00"]
        first = summaries[0]
        for key in (
            "result_id", "scheme_id", "scheme_name", "created_at", "started_at", "finished_at",
            "duration_ms", "symbols", "timeframe", "bars", "source", "source_is_demo", "config",
            "metrics", "warnings_count", "trade_count", "file",
        ):
            assert key in first, key
        assert "equity_curve" not in first and "trades" not in first and "markers" not in first
        assert "risk" not in first
        assert first["metrics"] == {"total_trades": 2, "net_profit": 20.0}
        assert first["warnings_count"] == 2
        assert first["trade_count"] == 1
        latest = repo.latest_result("res_scheme")
        assert latest == results[2]
        assert latest["equity_curve"] == results[2]["equity_curve"]
        assert repo.get_result("res_scheme", "bt_01") == results[1]
        assert repo.get_result("res_scheme", "nope") is None
        assert repo.get_result("res_scheme", "bt_01") is not latest
        # list_schemes 合并 latest metrics
        summary = repo.list_schemes()[0]
        assert summary["latest_metrics"] == {"total_trades": 2, "net_profit": 20.0}
        assert summary["latest_result_id"] == "bt_02"
        # 空结果 / 未知方案
        assert repo.list_results("missing_scheme") == []
        assert repo.latest_result("missing_scheme") is None
        assert repo.list_results("../evil") == []

    def test_result_defaults_and_pruning(self, tmp_path):
        repo = FactorRepository(tmp_path / "schemes", tmp_path / "results", max_results_per_scheme=3)
        saved = repo.save_result("loose_scheme", {"metrics": {"total_trades": 0}})
        assert saved["result_id"].startswith("bt_")
        assert saved["scheme_id"] == "loose_scheme"
        saved_path = tmp_path / "results" / "loose_scheme" / f"{saved['result_id']}.json"
        assert saved_path.is_file()
        saved_path.unlink()  # 清掉无 created_at 的默认结果，避免受当前 mtime 影响排序
        # 清理：只保留最新 3 份（按 created_at）
        for i in range(6):
            repo.save_result(
                "loose_scheme",
                {
                    "result_id": f"r_{i}",
                    "created_at": f"2026-12-2{i}T10:00:00.000Z",
                    "metrics": {"total_trades": i},
                },
            )
        summaries = repo.list_results("loose_scheme")
        assert len(summaries) == 3
        assert [item["result_id"] for item in summaries] == ["r_5", "r_4", "r_3"]
        files = sorted(path.name for path in (tmp_path / "results" / "loose_scheme").glob("*.json"))
        assert files == ["r_3.json", "r_4.json", "r_5.json"]
        assert repo.latest_result("loose_scheme")["result_id"] == "r_5"
        # 非法 scheme_id 保存结果 → RepositoryError；非 dict → RepositoryError
        with pytest.raises(RepositoryError):
            repo.save_result("../evil", {"result_id": "x"})
        with pytest.raises(RepositoryError):
            repo.save_result("loose_scheme", ["not", "dict"])  # type: ignore[arg-type]
        # 无限保留：max_results_per_scheme=0
        unlimited = FactorRepository(tmp_path / "schemes_u", tmp_path / "results_u", max_results_per_scheme=0)
        for i in range(5):
            unlimited.save_result("s_u", {"result_id": f"u_{i}", "created_at": 1_766_000_000_000 + i})
        assert len(unlimited.list_results("s_u")) == 5
        assert [item["result_id"] for item in unlimited.list_results("s_u")] == ["u_4", "u_3", "u_2", "u_1", "u_0"]

    def test_hot_reload_external_files(self, repo, tmp_path):
        # 外部直接写入方案 → 下一次调用可见
        scheme = _sample_scheme("external_scheme", "外部写入")
        path = tmp_path / "schemes" / "external_scheme.json"
        path.write_text(json.dumps(scheme, ensure_ascii=False), encoding="utf-8")
        assert repo.get_scheme("external_scheme")["name"] == "外部写入"
        assert [item["id"] for item in repo.list_schemes()] == ["external_scheme"]
        # 外部修改（同名文件，不同内容）→ 立即生效
        scheme["name"] = "被外部改名的方案"
        path.write_text(json.dumps(scheme, ensure_ascii=False), encoding="utf-8")
        assert repo.get_scheme("external_scheme")["name"] == "被外部改名的方案"
        summary = repo.list_schemes()[0]
        assert summary["name"] == "被外部改名的方案"
        assert summary["updated_at"].endswith("Z")
        # 外部直接写结果 → list/latest/summary 可见
        results_dir = tmp_path / "results" / "external_scheme"
        results_dir.mkdir(parents=True, exist_ok=True)
        result_path = results_dir / "bt_external.json"
        result_path.write_text(
            json.dumps(
                {
                    "result_id": "bt_external",
                    "scheme_id": "external_scheme",
                    "created_at": "2026-12-24T00:00:00.000Z",
                    "metrics": {"total_return_pct": 1.23},
                    "trades": [1, 2],
                }
            ),
            encoding="utf-8",
        )
        assert repo.latest_result("external_scheme")["result_id"] == "bt_external"
        assert repo.list_results("external_scheme")[0]["metrics"] == {"total_return_pct": 1.23}
        assert repo.list_schemes()[0]["latest_metrics"] == {"total_return_pct": 1.23}
        # 外部修改结果 → latest 更新
        result_path.write_text(
            json.dumps(
                {
                    "result_id": "bt_external",
                    "scheme_id": "external_scheme",
                    "created_at": "2026-12-24T00:00:00.000Z",
                    "metrics": {"total_return_pct": 2.5},
                }
            ),
            encoding="utf-8",
        )
        assert repo.latest_result("external_scheme")["metrics"] == {"total_return_pct": 2.5}
        # 外部删除结果 → 无结果
        result_path.unlink()
        assert repo.latest_result("external_scheme") is None
        assert repo.list_schemes()[0]["latest_metrics"] is None
        # 外部删除方案 → 不可见
        path.unlink()
        with pytest.raises(SchemeNotFoundError):
            repo.get_scheme("external_scheme")
        assert repo.list_schemes() == []

    def test_corrupt_files_are_skipped(self, repo, tmp_path):
        repo.save_scheme(_sample_scheme("good_scheme", "好方案"))
        (tmp_path / "schemes" / "broken.json").write_text("{bad json", encoding="utf-8")
        (tmp_path / "schemes" / "not_object.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")
        assert [item["id"] for item in repo.list_schemes()] == ["good_scheme"]
        assert repo.get_scheme("good_scheme")["name"] == "好方案"
        # 结果目录里的坏文件也被跳过
        results_dir = tmp_path / "results" / "good_scheme"
        results_dir.mkdir(parents=True, exist_ok=True)
        (results_dir / "broken.json").write_text("not json", encoding="utf-8")
        repo.save_result("good_scheme", {"result_id": "good_result", "metrics": {"x": 1}})
        assert [item["result_id"] for item in repo.list_results("good_scheme")] == ["good_result"]
        assert repo.latest_result("good_scheme")["result_id"] == "good_result"

    def test_optional_engine_validation(self, tmp_path, engine):
        repo = FactorRepository(
            tmp_path / "schemes", tmp_path / "results", engine=engine, known_symbols=ALL_SYMBOLS
        )
        valid = load_scheme("trend_momentum")
        repo.save_scheme(valid)
        assert repo.get_scheme("trend_momentum")["name"] == valid["name"]
        invalid = load_scheme("mean_reversion")
        invalid["id"] = "invalid_engine_scheme"
        invalid["signals"]["long_entry"]["all"][0]["left"] = "ghost"
        with pytest.raises(FactorValidationError) as excinfo:
            repo.save_scheme(invalid)
        assert excinfo.value.errors
        assert not (tmp_path / "schemes" / "invalid_engine_scheme.json").exists()
        with pytest.raises(FactorValidationError):
            repo.import_scheme(invalid)
        assert repo.list_schemes()[0]["id"] == "trend_momentum"


def test_patterns_are_exported():
    assert SCHEME_ID_PATTERN.startswith("^") and FACTOR_ID_PATTERN.startswith("^")
    import re

    assert re.match(SCHEME_ID_PATTERN, "liquidity_pulse")
    assert not re.match(FACTOR_ID_PATTERN, "A")
    assert set(SIGNAL_KEYS) == {"long_entry", "short_entry", "long_exit", "short_exit"}
    assert set(TIMEFRAMES) == {"1m", "5m", "15m", "1h", "4h", "1d"}
