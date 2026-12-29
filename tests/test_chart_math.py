# -*- coding: utf-8 -*-
"""chart_math 纯函数与 chart 回导兼容回归测试。

覆盖数值/成交量/百分比格式化、刻度生成、时间与行情状态徽标，以及
EMA/BOLL/MACD/RSI/KDJ/ATR/CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO
等内置指标序列；同时确认 ``chart.py`` 对全部被拆出名字的旧访问路径仍可用。
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tradingflow.native import chart_math

ROOT = Path(__file__).resolve().parent.parent

# 从 chart.py 拆到 chart_math.py 的全部函数（顺序与 chart.py 回导块一致）。
MOVED_NAMES = (
    "_add_months",
    "_adx_series",
    "_ao_series",
    "_atr_series",
    "_boll_series",
    "_cci_series",
    "_clamp",
    "_custom_value_decimals",
    "_data_status",
    "_decimals_for_step",
    "_ema_optional",
    "_ema_series",
    "_fmt_clock",
    "_fmt_full_time",
    "_fmt_num",
    "_fmt_pct",
    "_fmt_qty_value",
    "_fmt_signed_num",
    "_fmt_tick_time",
    "_fmt_volume",
    "_kdj_series",
    "_local_midnight_ms",
    "_macd_series",
    "_mfi_series",
    "_nice_ticks",
    "_obv_series",
    "_pine_hex6",
    "_pine_is_extended_item",
    "_roc_series",
    "_rsi_series",
    "_series_at",
    "_tail_n",
    "_ticks_for_step",
    "_to_float",
    "_to_int",
    "_trix_series",
    "_williams_r_series",
)


def _assert_series(actual, expected, rel=1e-9, abs_tol=1e-9):
    """逐项比较指标序列：None 必须对应 None，数值用 approx。"""
    assert len(actual) == len(expected), (len(actual), len(expected))
    for i, (got, want) in enumerate(zip(actual, expected)):
        if want is None:
            assert got is None, f"index {i}: expected None, got {got!r}"
        else:
            assert got == pytest.approx(want, rel=rel, abs=abs_tol), f"index {i}: {got!r} != {want!r}"


# ---------------------------------------------------------------------------
# 模块契约
# ---------------------------------------------------------------------------
def test_all_exports_every_moved_name():
    assert len(chart_math.__all__) == len(set(chart_math.__all__)) == len(MOVED_NAMES)
    assert set(chart_math.__all__) == set(MOVED_NAMES)
    for name in MOVED_NAMES:
        assert callable(getattr(chart_math, name)), name


def test_chart_math_imports_without_qt_or_chart():
    """新模块必须保持无 Qt 依赖、且不导入 chart（避免循环/UI 依赖）。"""
    code = (
        "import sys\n"
        "import tradingflow.native.chart_math as module\n"
        "assert 'PySide6' not in sys.modules, 'chart_math imported PySide6'\n"
        "assert 'tradingflow.native.chart' not in sys.modules, 'chart_math imported chart'\n"
        "assert module._clamp(5, 0, 3) == 3.0\n"
    )
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ---------------------------------------------------------------------------
# 数值转换与格式化
# ---------------------------------------------------------------------------
def test_clamp_and_numeric_conversion():
    assert chart_math._clamp(5, 0, 3) == 3.0
    assert chart_math._clamp(-5, 0, 3) == 0.0
    assert chart_math._clamp(1.5, 0, 3) == 1.5
    assert chart_math._clamp(2, 3, 0) == 2.0  # hi < lo 时自动交换
    assert chart_math._clamp("bad", 7, 9) == 7.0
    assert chart_math._clamp(float("nan"), 7, 9) == 7.0
    assert chart_math._clamp(float("inf"), 7, 9) == 7.0

    assert chart_math._to_float("1.5") == 1.5
    assert chart_math._to_float(None, 2.0) == 2.0
    assert chart_math._to_float(True, 2.0) == 2.0
    assert chart_math._to_float("bad", 2.0) == 2.0
    assert chart_math._to_float(float("nan"), 2.0) == 2.0
    assert chart_math._to_float(float("inf"), 2.0) == 2.0

    assert chart_math._to_int("12") == 12
    assert chart_math._to_int(3.9) == 3
    assert chart_math._to_int("3.9") == 3
    assert chart_math._to_int(None, 7) == 7
    assert chart_math._to_int(True, 7) == 7
    assert chart_math._to_int("bad", 7) == 7


@pytest.mark.parametrize(
    ("value", "prec", "grouping", "expected"),
    [
        (1234.5, 2, True, "1,234.50"),
        (-1234.5, 2, True, "-1,234.50"),
        (1234.5, 2, False, "1234.50"),
        (0, 0, True, "0"),
        (1.23456, 20, False, "1.2345600000"),
        (1.23456, -3, False, "1"),
        (None, 2, True, "—"),
        ("bad", 2, True, "—"),
        (float("nan"), 2, True, "—"),
    ],
)
def test_fmt_num(value, prec, grouping, expected):
    assert chart_math._fmt_num(value, prec, grouping) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0"),
        (None, "0"),
        ("bad", "0"),
        (0.5, "0.5000"),
        (1.5, "1.500"),
        (99.9, "99.900"),
        (123.4, "123.4"),
        (1234, "1,234.0"),
        (-1234, "-1,234.0"),
        (12345, "12.35K"),
        (1234567, "1.23M"),
        (2_500_000_000, "2.50B"),
    ],
)
def test_fmt_volume(value, expected):
    assert chart_math._fmt_volume(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0"),
        (None, "0"),
        (0.001234, "0.001234"),
        (0.1234567, "0.1235"),
        (1.23456, "1.235"),
        (12.3456, "12.346"),
        (123.456, "123.46"),
        (1234, "1,234.0"),
        (12345, "12.35K"),
        (1234567, "1.23M"),
        (2_500_000_000, "2.50B"),
    ],
)
def test_fmt_qty_value(value, expected):
    assert chart_math._fmt_qty_value(value) == expected


def test_fmt_qty_value_with_unit():
    assert chart_math._fmt_qty_value(1234.5, "BTC") == "1,234.5 BTC"
    assert chart_math._fmt_qty_value(0, "BTC") == "0 BTC"
    assert chart_math._fmt_qty_value(12.345) == "12.345"


@pytest.mark.parametrize(
    ("value", "signed", "expected"),
    [
        (0, False, "0.00000%"),
        (0.001, False, "0.00100%"),
        (0.5, False, "0.500%"),
        (1.234, False, "1.23%"),
        (12.345, False, "12.35%"),
        (123.456, False, "123.46%"),
        (-1.234, False, "-1.23%"),
        (None, False, "0.00000%"),
        (1.234, True, "+1.23%"),
        (0, True, "+0.00000%"),
        (-1.234, True, "-1.23%"),
    ],
)
def test_fmt_pct(value, signed, expected):
    assert chart_math._fmt_pct(value, signed) == expected


@pytest.mark.parametrize(
    ("value", "prec", "expected"),
    [
        (104.7, 2, "+104.70"),
        (-14.2, 2, "-14.20"),
        (0, 2, "+0.00"),
        (None, 2, "+0.00"),
        ("bad", 2, "+0.00"),
        (1.23456, 3, "+1.235"),
        (1.23456, 0, "+1"),
        (-1.23456, 1, "-1.2"),
    ],
)
def test_fmt_signed_num(value, prec, expected):
    assert chart_math._fmt_signed_num(value, prec) == expected


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        (None, 0),
        (0, 0),
        (float("nan"), 0),
        (-0.25, 2),
        (1, 0),
        (0.1, 1),
        (0.25, 2),
        (0.01, 2),
        (0.0001, 4),
        (1.5, 1),
        (1 / 3, 6),
    ],
)
def test_decimals_for_step(step, expected):
    assert chart_math._decimals_for_step(step) == expected


# ---------------------------------------------------------------------------
# 刻度
# ---------------------------------------------------------------------------
def test_ticks_for_step():
    assert chart_math._ticks_for_step(0, 1, 0.25) == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert chart_math._ticks_for_step(0.1, 0.3, 0.1) == [0.1, 0.2, 0.3]
    assert chart_math._ticks_for_step(-0.2, 0.2, 0.2) == [-0.2, 0.0, 0.2]
    assert chart_math._ticks_for_step(0, 1, 0) == []
    assert chart_math._ticks_for_step(0, 1, -0.1) == []
    assert chart_math._ticks_for_step(2, 1, 0.5) == []
    assert chart_math._ticks_for_step(0, 1, float("nan")) == []
    assert chart_math._ticks_for_step(0, 1, float("inf")) == []
    assert chart_math._ticks_for_step(0, 100, 0.01) == []  # 超过 400 个刻度，放弃


def test_nice_ticks():
    assert chart_math._nice_ticks(0, 100) == ([0.0, 20.0, 40.0, 60.0, 80.0, 100.0], 20.0)
    assert chart_math._nice_ticks(0, 1) == ([0.0, 0.2, 0.4, 0.6, 0.8, 1.0], 0.2)
    assert chart_math._nice_ticks(12.3, 98.7) == ([20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0], 10.0)
    for lo, hi in ((12.3, 98.7), (-5.0, 3.0), (0.001, 0.009), (1000.0, 1005.0)):
        ticks, step = chart_math._nice_ticks(lo, hi)
        assert step > 0
        assert ticks and all(lo <= t <= hi for t in ticks)
        assert all(b > a for a, b in zip(ticks, ticks[1:]))
    assert chart_math._nice_ticks(5, 5) == ([], 0.0)
    assert chart_math._nice_ticks("a", "b") == ([], 0.0)
    assert chart_math._nice_ticks(float("nan"), 1) == ([], 0.0)


# ---------------------------------------------------------------------------
# 时间、状态徽标与自定义指标辅助
# ---------------------------------------------------------------------------
def test_time_formatters():
    assert chart_math._fmt_clock(0) == "--:--:--"
    assert chart_math._fmt_clock(None) == "--:--:--"
    assert chart_math._fmt_clock(-1) == "--:--:--"
    assert chart_math._fmt_clock("bad") == "--:--:--"
    assert chart_math._fmt_clock(float("nan")) == "--:--:--"

    ms = 1_700_000_000_000
    local = dt.datetime.fromtimestamp(ms / 1000.0)
    assert chart_math._fmt_clock(ms) == local.strftime("%H:%M:%S")
    assert chart_math._fmt_tick_time(ms, True) == local.strftime("%m-%d")
    assert chart_math._fmt_tick_time(ms, False) == local.strftime("%m-%d %H:%M")
    assert chart_math._fmt_full_time(ms, True) == local.strftime("%Y-%m-%d")
    assert chart_math._fmt_full_time(ms, False) == local.strftime("%m-%d %H:%M")

    for fmt in (
        lambda v: chart_math._fmt_tick_time(v, True),
        lambda v: chart_math._fmt_tick_time(v, False),
        lambda v: chart_math._fmt_full_time(v, True),
        lambda v: chart_math._fmt_full_time(v, False),
    ):
        assert fmt(None) == ""
        assert fmt("bad") == ""
        assert fmt(float("nan")) == ""


def test_add_months_and_local_midnight():
    assert chart_math._add_months(dt.date(2024, 1, 31), 1) == dt.date(2024, 2, 1)
    assert chart_math._add_months(dt.date(2024, 12, 15), 1) == dt.date(2025, 1, 1)
    assert chart_math._add_months(dt.date(2024, 3, 15), -3) == dt.date(2023, 12, 1)
    assert chart_math._add_months(dt.date(2024, 5, 20), 0) == dt.date(2024, 5, 1)
    assert chart_math._add_months(dt.date(2024, 1, 15), -15) == dt.date(2022, 10, 1)

    day = dt.date(2024, 2, 29)
    assert chart_math._local_midnight_ms(day) == int(dt.datetime(2024, 2, 29).timestamp() * 1000)


def test_data_status(monkeypatch):
    assert chart_math._data_status({"offline": True}, "live") == ("离线缓存", "warn")
    assert chart_math._data_status({"stale": True}, "live") == ("数据延迟", "warn")
    assert chart_math._data_status({}, "backtest") == ("回测", "backtest")
    assert chart_math._data_status({"mode": "backtest"}, "live") == ("回测", "backtest")
    assert chart_math._data_status({"simulated": True}, "live") == ("Paper 模拟", "paper")
    assert chart_math._data_status({}, "live") == ("实时", "live")

    # 超过 3 根 15m（2,700,000ms）的缓存判为延迟；未超过则保持实时。
    assert chart_math._data_status({"cache_age_ms": 2_000_000}, "live", "15m") == ("实时", "live")
    assert chart_math._data_status({"cache_age_ms": 3_000_000}, "live", "15m") == ("数据延迟", "warn")
    # 无周期信息时使用 5000ms 下限；非法值按 0 处理。
    assert chart_math._data_status({"cache_age_ms": 6000}, "live", "") == ("数据延迟", "warn")
    assert chart_math._data_status({"cache_age_ms": 4000}, "live", "") == ("实时", "live")
    assert chart_math._data_status({"cache_age_ms": "bad"}, "live") == ("实时", "live")
    # offline 优先于 backtest/stale。
    assert chart_math._data_status({"offline": True, "mode": "backtest", "stale": True}, "live") == ("离线缓存", "warn")

    # last_ok_ms 用当前时间换算缓存年龄（固定 time.time 保证确定性）。
    monkeypatch.setattr(chart_math.time, "time", lambda: 1_700_000_000.0)
    assert chart_math._data_status({"last_ok_ms": 1_700_000_000_000 - 60_000}, "live") == ("数据延迟", "warn")
    assert chart_math._data_status({"last_ok_ms": 1_700_000_000_000 - 1000}, "live") == ("实时", "live")


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], 2),
        ([None], 2),
        ([150], 1),
        ([-150], 1),
        ([1.5], 2),
        ([0.05], 3),
        ([0.001], 4),
        ([0.0], 2),
        (["bad", 120], 1),
        ([float("nan"), float("inf")], 2),
    ],
)
def test_custom_value_decimals(values, expected):
    assert chart_math._custom_value_decimals(values) == expected


def test_tail_n_and_series_at():
    assert chart_math._tail_n([1, 2, 3, 4], 2) == [3, 4]
    assert chart_math._tail_n((1, 2, 3), 2) == [2, 3]
    assert chart_math._tail_n([1, 2], 5) == [1, 2]
    assert chart_math._tail_n([1, 2], 0) == []
    assert chart_math._tail_n([1, 2], -1) == []
    assert chart_math._tail_n(None, 2) == []

    series = [None, 1.0, float("nan"), 3.0]
    assert chart_math._series_at(series, 0) is None
    assert chart_math._series_at(series, 1) == 1.0
    assert chart_math._series_at(series, 2) is None
    assert chart_math._series_at(series, 3) == 3.0
    assert chart_math._series_at(series, -1) is None
    assert chart_math._series_at(series, 4) is None
    assert chart_math._series_at(None, 0) is None
    assert chart_math._series_at(["bad"], 0) is None


# ---------------------------------------------------------------------------
# 内置指标序列
# ---------------------------------------------------------------------------
def test_ema_series():
    _assert_series(chart_math._ema_series([1, 2, 3, 4, 5], 3), [None, None, 2.0, 3.0, 4.0])
    _assert_series(chart_math._ema_series([1, 2, 3], 1), [1.0, 2.0, 3.0])
    _assert_series(chart_math._ema_series([1, 2], 5), [None, None])
    _assert_series(chart_math._ema_series([1, 2, 3], 0), [None, None, None])
    _assert_series(chart_math._ema_series([1, 2, 3], "bad"), [None, None, None])


def test_boll_series():
    mid, upper, lower = chart_math._boll_series([1, 2, 3, 4, 5], 3, 2)
    sd = (2.0 / 3.0) ** 0.5  # 窗口 [1,2,3] 的总体标准差
    _assert_series(mid, [None, None, 2.0, 3.0, 4.0])
    _assert_series(upper, [None, None, 2 + 2 * sd, 3 + 2 * sd, 4 + 2 * sd])
    _assert_series(lower, [None, None, 2 - 2 * sd, 3 - 2 * sd, 4 - 2 * sd])

    # 常数序列总体标准差为 0，三轨重合。
    mid, upper, lower = chart_math._boll_series([5, 5, 5], 2, 2)
    _assert_series(mid, [None, 5.0, 5.0])
    _assert_series(upper, [None, 5.0, 5.0])
    _assert_series(lower, [None, 5.0, 5.0])

    for bad in (0, 4):
        mid, upper, lower = chart_math._boll_series([1, 2, 3], bad, 2)
        assert mid == upper == lower == [None, None, None]


def test_macd_series():
    dif, dea, hist = chart_math._macd_series([1, 2, 3, 4, 5, 6, 7, 8], 2, 3, 2)
    _assert_series(dif, [None, None, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5])
    _assert_series(dea, [None, None, None, 0.5, 0.5, 0.5, 0.5, 0.5])
    _assert_series(hist, [None, None, None, 0.0, 0.0, 0.0, 0.0, 0.0])

    # 默认参数：DIF=EMA(fast)-EMA(slow)，DEA=EMA(DIF,signal)，柱=DIF-DEA（不乘 2）。
    closes = [100 + i * 0.7 + (i % 3) * 0.4 for i in range(60)]
    dif, dea, hist = chart_math._macd_series(closes)
    ef = chart_math._ema_series(closes, 12)
    es = chart_math._ema_series(closes, 26)
    for i in range(60):
        if ef[i] is None or es[i] is None:
            assert dif[i] is None
        else:
            assert dif[i] == pytest.approx(ef[i] - es[i])
        if dif[i] is None or dea[i] is None:
            assert hist[i] is None
        else:
            assert hist[i] == pytest.approx(dif[i] - dea[i])
    assert any(v is not None for v in hist)

    for args in ((0, 26, 9), (12, 0, 9), (12, 26, 0)):
        dif, dea, hist = chart_math._macd_series(closes, *args)
        assert dif == dea == hist == [None] * 60


def test_rsi_series():
    _assert_series(chart_math._rsi_series([1, 2, 3, 2, 4], 2), [None, None, 100.0, 50.0, 83.33333333333333])
    _assert_series(chart_math._rsi_series([1, 2, 3, 4], 2), [None, None, 100.0, 100.0])
    _assert_series(chart_math._rsi_series([4, 3, 2, 1], 2), [None, None, 0.0, 0.0])
    _assert_series(chart_math._rsi_series([2, 2, 2, 2], 2), [None, None, 50.0, 50.0])
    # 不足 period+1 根或非法周期时全部 None。
    assert chart_math._rsi_series([1, 2, 3], 3) == [None, None, None]
    assert chart_math._rsi_series([1, 2, 3], 0) == [None, None, None]


def test_kdj_series():
    k, d, j = chart_math._kdj_series([3, 4, 5], [1, 2, 3], [2, 3, 4], 3, 3, 3)
    _assert_series(k, [None, None, 58.33333333333333])
    _assert_series(d, [None, None, 52.77777777777777])
    _assert_series(j, [None, None, 69.44444444444446])

    k, d, j = chart_math._kdj_series([2, 2, 2], [2, 2, 2], [2, 2, 2], 3, 3, 3)
    _assert_series(k, [None, None, 50.0])
    _assert_series(d, [None, None, 50.0])
    _assert_series(j, [None, None, 50.0])

    k, d, j = chart_math._kdj_series([1, 2], [0, 1], [0.5, 1.5], 3, 3, 3)
    assert k == d == j == [None, None]


def test_atr_series():
    _assert_series(chart_math._atr_series([2, 3, 4], [1, 2, 3], [1.5, 2.5, 3.5], 2), [None, 1.25, 1.375])
    assert chart_math._atr_series([2, 3], [1, 2], [1.5, 2.5], 3) == [None, None]
    assert chart_math._atr_series([2, 3, 4], [1, 2, 3], [1.5, 2.5, 3.5], 0) == [None, None, None]


def test_cci_and_williams_r():
    _assert_series(chart_math._cci_series([2, 3, 4], [1, 2, 3], [1.5, 2.5, 3.5], 3), [None, None, 100.0])
    _assert_series(chart_math._cci_series([2, 2, 2], [2, 2, 2], [2, 2, 2], 2), [None, 0.0, 0.0])
    _assert_series(chart_math._williams_r_series([3, 4, 5], [1, 2, 3], [2, 3, 4], 3), [None, None, -25.0])
    _assert_series(chart_math._williams_r_series([2, 2], [2, 2], [2, 2], 2), [None, -50.0])
    assert chart_math._cci_series([1], [1], [1], 2) == [None]
    assert chart_math._williams_r_series([1], [1], [1], 2) == [None]


def test_roc_and_mfi():
    _assert_series(chart_math._roc_series([100, 110, 121], 1), [None, 10.0, 10.0])
    _assert_series(chart_math._roc_series([100, 110, 121], 2), [None, None, 21.0])
    _assert_series(chart_math._roc_series([0, 10], 1), [None, None])

    _assert_series(
        chart_math._mfi_series([2, 3, 4], [1, 2, 3], [1.5, 2.5, 3.5], [10, 10, 10], 2),
        [None, None, 100.0],
    )
    _assert_series(
        chart_math._mfi_series([4, 3, 2], [3, 2, 1], [3.5, 2.5, 1.5], [10, 10, 10], 2),
        [None, None, 0.0],
    )
    _assert_series(
        chart_math._mfi_series([2, 2, 2], [2, 2, 2], [2, 2, 2], [10, 10, 10], 2),
        [None, None, 50.0],
    )


def test_obv_series():
    _assert_series(
        chart_math._obv_series([10, 11, 10, 10, 12], [100, 200, 300, 400, 500]),
        [0.0, 200.0, -100.0, -100.0, 400.0],
    )
    assert chart_math._obv_series([], []) == []


def test_adx_series():
    _assert_series(
        chart_math._adx_series([2, 3, 4, 5], [1, 2, 3, 4], [1.5, 2.5, 3.5, 4.5], 2),
        [None, None, None, 100.0],
    )
    # 不足 2*period 或 period < 2 时全部 None。
    assert chart_math._adx_series([2, 3, 4], [1, 2, 3], [1.5, 2.5, 3.5], 2) == [None, None, None]
    assert chart_math._adx_series([2, 3, 4, 5], [1, 2, 3, 4], [1.5, 2.5, 3.5, 4.5], 1) == [None, None, None, None]

    highs = [10 + i * 0.5 + (i % 4) for i in range(60)]
    lows = [h - 2.0 for h in highs]
    closes = [h - 0.5 for h in highs]
    out = chart_math._adx_series(highs, lows, closes, 14)
    assert out[:27] == [None] * 27  # 首值在 index 2*14-1
    assert out[27] is not None
    assert all(v is None or 0.0 <= v <= 100.0 for v in out)


def test_ema_optional_and_trix():
    _assert_series(chart_math._ema_optional([None, 1, 2, 3, 4], 2), [None, None, 1.5, 2.5, 3.5])
    _assert_series(chart_math._ema_optional([1, 2, 3], 2), [None, 1.5, 2.5])
    assert chart_math._ema_optional([None, 1], 2) == [None, None]

    _assert_series(chart_math._trix_series([100, 110, 121], 1), [None, 10.0, 10.0])
    trix = chart_math._trix_series([float(i) for i in range(1, 41)], 12)
    assert trix[:34] == [None] * 34  # 首值在 index 3*12-2
    assert trix[34] is not None
    assert chart_math._trix_series([1, 2, 3], 0) == [None, None, None]


def test_ao_series():
    _assert_series(chart_math._ao_series([2, 4, 6, 8], [0, 2, 4, 6], 2, 3), [None, None, 1.0, 1.0])
    assert chart_math._ao_series([2, 4, 6, 8], [0, 2, 4, 6], 3, 2) == [None, None, None, None]
    assert chart_math._ao_series([2, 4], [0, 2], 2, 3) == [None, None]


# ---------------------------------------------------------------------------
# Pine 颜色与扩展脚本判断
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("#a1b2c3", "#A1B2C3"),
        ("#A1B2C3", "#A1B2C3"),
        ("#a1b2c3d4", "#A1B2C3"),
        ("#abcd", "#AABBCC"),
        (" #abcd ", "#AABBCC"),
        ("#abc", ""),
        ("red", ""),
        ("#gggggg", ""),
        ("#12345", ""),
        (None, ""),
        ("", ""),
    ],
)
def test_pine_hex6(value, expected):
    assert chart_math._pine_hex6(value) == expected


def test_pine_is_extended_item(monkeypatch):
    class _FakeEngine:
        @staticmethod
        def is_extended_pine(code):
            return code == "extended"

        @staticmethod
        def pine_code_of(item):
            return item.get("code_alias") or ""

    monkeypatch.setattr(chart_math, "_pine_engine", None)
    assert chart_math._pine_is_extended_item({"pine_code": "extended"}) is False

    monkeypatch.setattr(chart_math, "_pine_engine", object())  # 无 is_extended_pine
    assert chart_math._pine_is_extended_item({"pine_code": "extended"}) is False

    monkeypatch.setattr(chart_math, "_pine_engine", _FakeEngine())
    assert chart_math._pine_is_extended_item({"pine_code": "extended"}) is True
    assert chart_math._pine_is_extended_item({"pine_code": "legacy"}) is False
    assert chart_math._pine_is_extended_item({"code_alias": "extended"}) is True
    assert chart_math._pine_is_extended_item({"pine_code": "x", "code_alias": "extended"}) is False
    assert chart_math._pine_is_extended_item({}) is False

    class _BoomEngine:
        @staticmethod
        def is_extended_pine(code):
            raise RuntimeError("boom")

    monkeypatch.setattr(chart_math, "_pine_engine", _BoomEngine())
    assert chart_math._pine_is_extended_item({"pine_code": "extended"}) is False


# ---------------------------------------------------------------------------
# chart.py 回导兼容
# ---------------------------------------------------------------------------
def test_chart_reexports_all_moved_names():
    pytest.importorskip("PySide6")
    from tradingflow.native import chart

    for name in MOVED_NAMES:
        assert getattr(chart, name) is getattr(chart_math, name), name
    assert chart._clamp(5, 0, 3) == 3.0
    assert chart._data_status({"offline": True}, "live") == ("离线缓存", "warn")
    assert chart._ema_series([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]


def test_ui_helpers_and_pine_job_stay_in_chart():
    pytest.importorskip("PySide6")
    from tradingflow.native import chart

    # _DEFAULT_UI / _merge_ui 只保留在 chart.py，不在 chart_math 复制一份。
    assert hasattr(chart, "_DEFAULT_UI")
    assert hasattr(chart, "_merge_ui")
    assert not hasattr(chart_math, "_DEFAULT_UI")
    assert not hasattr(chart_math, "_merge_ui")

    # 完整 Pine 评估工作函数仍留在 chart.py。
    assert hasattr(chart, "_eval_pine_full_job")
    assert not hasattr(chart_math, "_eval_pine_full_job")

    merged = chart._merge_ui({"chart": {"sub_indicator": "rsi"}})
    assert merged["chart"]["sub_indicator"] == "rsi"
    assert merged["chart"]["ma_periods"] == chart._DEFAULT_UI["chart"]["ma_periods"]
    assert merged["chart"]["ma_periods"] is not chart._DEFAULT_UI["chart"]["ma_periods"]
    assert merged["depth"]["bid_color"] == chart._DEFAULT_UI["depth"]["bid_color"]
