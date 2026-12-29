"""V5.5 离线 request.security：多 symbol/TF、动态参数、lookahead/gaps、无未来函数。"""
from __future__ import annotations

import datetime
import textwrap

import pytest

from tradingflow.indicators import pine_full as pf


def code(text: str) -> str:
    return textwrap.dedent(text).strip() + "\n"


BASE = int(datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc).timestamp() * 1000)
DAY = 86_400_000


def chart_rows():
    # 第一天最后一根 5m、第二天开盘与 +5m；中位周期 5m。
    times = [BASE + DAY - 300_000, BASE + DAY, BASE + DAY + 300_000]
    closes = [100.0, 101.0, 102.0]
    return [{"time": t, "open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 10.0}
            for t, c in zip(times, closes)]


def market_data():
    return {
        "AAA": {"D": [
            {"time": BASE, "open": 90, "high": 105, "low": 89, "close": 100, "volume": 10},
            {"time": BASE + DAY, "open": 100, "high": 110, "low": 95, "close": 108, "volume": 12},
            {"time": BASE + 2 * DAY, "open": 108, "high": 115, "low": 107, "close": 112, "volume": 14},
        ]},
        "BBB": {"D": [
            {"time": BASE, "open": 40, "high": 45, "low": 39, "close": 42, "volume": 20},
            {"time": BASE + DAY, "open": 42, "high": 48, "low": 41, "close": 46, "volume": 22},
            {"time": BASE + 2 * DAY, "open": 46, "high": 50, "low": 45, "close": 49, "volume": 24},
        ]},
    }


def security_script(extra=""):
    return code('''
        //@version=6
        indicator("Request")
        plot(request.security("AAA", "D", close%s), title="R")
    ''' % extra)


def test_higher_timeframe_default_uses_only_confirmed_bars():
    spec = {"pine_code": security_script(), "request_data": market_data()}
    ok, errors = pf.validate_full(spec)
    assert ok is True, errors
    out = pf.evaluate_full(spec, chart_rows(), strict=True)
    # 23:55 尚无已收盘日线；次日 00:00 起只能看到第一个已收盘日线。
    assert out["series"]["R"] == [None, 100.0, 100.0]


def test_lookahead_on_is_explicit_and_warns_about_repainting():
    spec = {"pine_code": security_script(", lookahead=barmerge.lookahead_on"), "request_data": market_data()}
    out = pf.evaluate_full(spec, chart_rows(), strict=True)
    assert out["series"]["R"] == [100.0, 108.0, 108.0]
    assert any("重绘" in warning for warning in out["meta"]["warnings"])


def test_gaps_on_returns_na_between_timeframe_updates():
    spec = {"pine_code": security_script(", gaps=barmerge.gaps_on"), "request_data": market_data()}
    out = pf.evaluate_full(spec, chart_rows(), strict=True)
    # 日线在 UTC 00:00 更新；23:55 无值，00:00 返回已确认的上一日，00:05 为 na。
    assert out["series"]["R"] == [None, 100.0, None]


def test_multiple_symbols_and_expression_tuple():
    script = code('''
        //@version=6
        indicator("Multi")
        [a, b] = [request.security("AAA", "D", close + open), request.security("BBB", "D", close)]
        plot(a + b, title="Sum")
    ''')
    out = pf.evaluate_full({"pine_code": script, "request_data": market_data()}, chart_rows(), strict=True)
    # AAA 第一天 close+open=190，BBB close=42。
    assert out["series"]["Sum"] == [None, 232.0, 232.0]


def test_dynamic_symbol_and_timeframe_inputs():
    script = code('''
        //@version=6
        indicator("Dynamic")
        sym = input.string("AAA", "Symbol", options=["AAA", "BBB"])
        tf = input.timeframe("D", "TF", options=["D", "60"])
        plot(request.security(sym, tf, close), title="R")
    ''')
    spec = {"pine_code": script, "request_data": market_data()}
    assert pf.evaluate_full(spec, chart_rows(), input_values=["BBB", "D"], strict=True)["series"]["R"] == [None, 42.0, 42.0]


def test_request_history_and_ta_of_requested_series():
    script = code('''
        //@version=6
        indicator("RequestTA")
        h = request.security("AAA", "D", close)
        plot(h[1] + ta.sma(h, 2), title="R")
    ''')
    spec = {"pine_code": script, "request_data": market_data()}
    out = pf.evaluate_full(spec, chart_rows(), strict=True)
    # 第一根无历史；后两根 h[1]=100，sma(h,2)=100。
    assert out["series"]["R"] == [None, None, 200.0]


def test_lower_timeframe_requires_and_uses_explicit_local_data():
    chart = [
        {"time": BASE, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 10},
        {"time": BASE + 3_600_000, "open": 100, "high": 103, "low": 99, "close": 102, "volume": 10},
        {"time": BASE + 7_200_000, "open": 102, "high": 104, "low": 101, "close": 103, "volume": 10},
    ]
    lower = [{"time": BASE + i * 300_000, "open": 100 + i, "high": 101 + i,
              "low": 99 + i, "close": 100.5 + i, "volume": 1} for i in range(24)]
    script = security_script().replace('"AAA", "D"', '"AAA", "5"')
    spec = {"pine_code": script, "request_data": {"AAA": {"5": lower}}}
    out = pf.evaluate_full(spec, chart, strict=True)
    # 00:00 还没有已收盘低周期；01:00 可用 00:55 close=101.5；02:00 可用 01:55 close=111.5。
    assert out["series"]["R"] == [None, 111.5, 123.5]
    with pytest.raises(Exception, match="request_data|低周期"):
        pf.evaluate_full(script, chart, strict=True)


def test_missing_symbol_data_is_an_error_not_na():
    script = security_script().replace('"AAA"', '"MISSING"')
    with pytest.raises(Exception, match="MISSING"):
        pf.evaluate_full({"pine_code": script, "request_data": market_data()}, chart_rows(), strict=True)


def test_default_request_is_unchanged_by_future_daily_close():
    data = market_data()
    first = pf.evaluate_full({"pine_code": security_script(), "request_data": data}, chart_rows(), strict=True)
    data["AAA"]["D"][1]["close"] = 10000.0
    data["AAA"]["D"][1]["high"] = 10001.0
    second = pf.evaluate_full({"pine_code": security_script(), "request_data": data}, chart_rows(), strict=True)
    assert first["series"] == second["series"]


def test_current_chart_symbol_request_needs_no_external_market():
    script = code('''
        //@version=6
        indicator("Self")
        plot(request.security(syminfo.tickerid, "", close), title="R")
    ''')
    out = pf.evaluate_full(script, chart_rows(), strict=True)
    assert out["series"]["R"] == [100.0, 101.0, 102.0]
