"""V5.5 Pine 标准库覆盖、明确 unsupported、map/数组/函数/TA 扩展测试。"""
from __future__ import annotations

import textwrap

import pytest

from tradingflow.indicators import pine_engine as pe
from tradingflow.indicators import pine_full as pf
from tradingflow.indicators import pine_stdlib as stdlib


def code(text: str) -> str:
    return textwrap.dedent(text).strip() + "\n"


def bars(n=40):
    return [
        {"time": 1_700_000_000_000 + i * 300_000, "open": 100.0 + i,
         "high": 102.0 + i, "low": 98.0 + i, "close": 101.0 + i, "volume": 1000.0 + i}
        for i in range(n)
    ]


def test_catalog_has_all_levels_and_is_deterministic():
    summary = stdlib.compatibility_summary()
    assert summary["total"] == len(stdlib.compatibility_rows())
    assert summary["full"] > 50 and summary["partial"] > 10 and summary["unsupported"] > 10
    assert stdlib.coverage_level("ta.sma") == "full"
    assert stdlib.coverage_level("request.security") == "partial"
    assert stdlib.coverage_level("request.financial") == "unsupported"
    assert "Pine Script V5.5" in stdlib.render_compatibility_markdown()
    assert pe.pine_compatibility_report() == stdlib.render_compatibility_markdown()


@pytest.mark.parametrize("snippet", [
    "plot(ta.adx(14))",
    "plot(ta.vwap(hlc3))",
    "plot(request.financial('US', 'GDP'))",
    "plot(request.security_lower_tf(syminfo.tickerid))",
    "plot(ticker.renko(syminfo.tickerid))",
])
def test_unsupported_standard_library_is_explicit(snippet):
    script = code('''
        //@version=6
        indicator("Unsupported")
        %s
    ''' % snippet)
    ok, errors = pf.validate_full(script)
    assert ok is False
    assert any("unsupported" in error for error in errors), errors
    with pytest.raises(Exception):
        pf.evaluate_full(script, bars(5), strict=True)


def test_unknown_namespace_function_is_not_silently_na():
    script = code('''
        //@version=6
        indicator("Unknown")
        plot(ta.definitely_not_real(close, 5))
    ''')
    ok, errors = pf.validate_full(script)
    assert ok is False and any("不支持" in error for error in errors)


def test_map_namespace_methods_subscript_copy_and_loop():
    script = code('''
        //@version=6
        indicator("Map")
        var map<string, float> values = map.new<string, float>()
        map.put(values, "close", close)
        map.put(values, "open", open)
        map<string, float> copied = values.copy()
        copied.put("close", 7)
        keys = values.keys()
        total = 0.0
        for key in keys
            total += values.get(key)
        plot(values["close"] + copied.get("close") + map.size(values) + total)
    ''')
    ok, errors = pf.validate_full(script)
    assert ok is True, errors
    out = pf.evaluate_full(script, bars(3), strict=True)["series"]["plot1"]
    assert out == [101.0 + 7.0 + 2.0 + 201.0, 102.0 + 7.0 + 2.0 + 203.0, 103.0 + 7.0 + 2.0 + 205.0]


def test_user_function_return_tuple_map_and_dynamic_array_index():
    script = code('''
        //@version=6
        indicator("Tuple")
        f(float x) =>
            [x + 1, x - 1]
        g(float x) =>
            if x > 0
                return x * 2
            return -1
        [a, b] = f(close)
        arr = array.from(10, 20, 30)
        idx = int(bar_index % 3)
        plot(a + b + arr[idx] + g(close))
    ''')
    ok, errors = pf.validate_full(script)
    assert ok is True, errors
    out = pf.evaluate_full(script, bars(3), strict=True)["series"]["plot1"]
    assert out == [414.0, 428.0, 442.0]


def test_array_math_range_sort_slice_and_typed_constructors():
    script = code('''
        //@version=6
        indicator("Arrays")
        var array<float> a = array.new_float()
        array.push(a, 3)
        array.push(a, 1)
        array.push(a, 2)
        array.sort(a, 1)
        sl = array.slice(a, 0, 2)
        r = array.range(0, 5, 2)
        plot(array.avg(a) + array.sum(sl) + array.median(a) + r.size() + array.stdev(a))
    ''')
    ok, errors = pf.validate_full(script)
    assert ok is True, errors
    out = pf.evaluate_full(script, bars(2), strict=True)["series"]["plot1"]
    assert out[0] == pytest.approx(2.0 + 5.0 + 2.0 + 3.0 + (2.0 / 3.0) ** 0.5)


def test_array_of_maps_supports_nested_generic_types():
    script = code('''
        //@version=6
        indicator("Nested")
        var array<map<string, float>> values = array.new<map<string, float>>()
        m = map.new<string, float>()
        map.put(m, "v", close)
        array.push(values, m)
        plot(values.get(0).get("v"))
    ''')
    ok, errors = pf.validate_full(script)
    assert ok is True, errors
    assert pf.evaluate_full(script, bars(2), strict=True)["series"]["plot1"] == [101.0, 101.0]


def test_ta_tuple_extensions_and_common_functions():
    script = code('''
        //@version=6
        indicator("TA55")
        [st, dir] = ta.supertrend(3, 10)
        [macd, signal, hist] = ta.macd(close, 5, 10, 3)
        [basis, upper, lower] = ta.bb(close, 5, 2)
        plot(st, title="ST")
        plot(dir, title="Dir")
        plot(macd + signal + hist, title="MACD")
        plot(upper - lower, title="BB")
        plot(ta.vwma(close, 5) + ta.mom(close, 1) + ta.swma(close), title="Extra")
    ''')
    ok, errors = pf.validate_full(script)
    assert ok is True, errors
    out = pf.evaluate_full(script, bars(30), strict=True)["series"]
    assert out["ST"][:9] == [None] * 9 and out["Dir"][:9] == [None] * 9
    assert out["ST"][9] is not None and out["Dir"][9] in (-1.0, 1.0)
    assert all(v is not None for v in out["Extra"][4:])
    assert all(v >= 0 for v in out["BB"][4:])


def test_string_math_and_timeframe_input_extensions():
    script = code('''
        //@version=6
        indicator("Strings")
        tf = input.timeframe("60", "TF", options=["60", "D"])
        s = str.format("{0}:{1}", str.upper("abc"), str.substring("hello", 1, 4))
        n = str.tonumber("12.5")
        parts = str.split("a,b,c", ",")
        plot(str.length(s) + n + parts.size() + timeframe.in_seconds(tf) + math.log2(8))
    ''')
    ok, errors = pf.validate_full(script)
    assert ok is True, errors
    out = pf.evaluate_full(script, bars(2), strict=True)["series"]["plot1"]
    assert out == [7.0 + 12.5 + 3.0 + 3600.0 + 3.0] * 2
