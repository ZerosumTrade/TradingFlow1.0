"""TradingFlow V5.5 Pine 标准库覆盖清单、错误契约与离线 request 数据工具。

本模块不执行脚本、不访问网络。覆盖清单是 ``pine_full`` 静态校验的唯一事实来源：
凡标记为 ``unsupported`` 的命名空间函数都会在校验期得到明确错误，不能静默返回
错误数值。等级说明：

* ``full``：常用语义已实现，可通过离线测试校验；
* ``partial``：已实现但存在文档化的边界/精度差异；
* ``unsupported``：校验期拒绝，评估期若绕过校验也会抛出异常。

``request.security`` 只使用调用方显式提供的本地行情（``spec["request_data"]`` /
``spec["markets"]``）。没有数据时绝不联网、不猜测其它标的行情。
"""
from __future__ import annotations

import bisect
import datetime as _datetime
import math
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

PINE_COMPATIBILITY_VERSION = "5.5"
CompatibilityLevel = str  # full | partial | unsupported


def _entry(level: CompatibilityLevel, engine: str, note: str, example: str) -> Dict[str, str]:
    return {"level": level, "engine": engine, "note": note, "example": example}


_CATALOG: Dict[str, Dict[str, str]] = {}


def _add(namespace: str, names: Iterable[str], level: CompatibilityLevel,
         note: str, example: str, engine: str = "pine_full") -> None:
    for name in names.split():
        _CATALOG[namespace + "." + name] = _entry(level, engine, note, example)


# ---- ta：现有数值 TA + V5.5 扩展 -------------------------------------------------
_add("ta", "sma ema rma wma highest lowest highestbars lowestbars stdev change roc rsi cum", "full",
     "逐 bar 数值语义；na/长度不足沿用现有引擎约定", "ta.sma(close, 20)")
_add("ta", "atr tr crossover crossunder cross barssince valuewhen pivothigh pivotlow", "full",
     "离线确定性序列；pivot 使用严格局部极值", "ta.pivothigh(high, 5, 5)")
_add("ta", "supertrend macd bb", "partial",
     "元组返回已支持；TradingView 版本间 seed/相等极值细节可能不同",
     "[st, dir] = ta.supertrend(3.0, 10)")
_add("ta", "vwma alma swma falling rising mom", "full",
     "V5.5 常用序列扩展", "ta.vwma(close, 20)")
_add("ta", "cmo wpr cci mfi obv accumdist nvi pvi pvt", "partial",
     "仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用",
     "ta.wpr(14)")
_add("ta", "adx dmi plusdi minusdi dx psar vi plus vi minus", "unsupported",
     "V5.5 未实现该 Wilder/趋势模型，明确拒绝", "ta.adx(14)")
_add("ta", "vwap hlc3 linreg slope intercept correlation covariance stdev_all", "unsupported",
     "锚点、会话或全样本语义未实现，明确拒绝", "ta.vwap(hlc3)")
_add("ta", "rsi macd bb supertrend pivotlow pivothigh", "partial",
     "保留核心函数；复杂绘制/精确 TradingView 版本差异不在承诺范围", "ta.bb(close, 20, 2)")
_add("ta", "highestbars lowestbars valuewhen barssince", "partial",
     "空条件/warmup 的 na 细节可能与 TradingView 不同", "ta.valuewhen(close > open, high)")
_add("ta", "tr atr", "partial", " Wilder RMA seed 与现有回测参考一致，非 TV 所有版本逐位相同", "ta.atr(14)")

# ---- math / str -----------------------------------------------------------------
_add("math", "abs max min avg sqrt pow round floor ceil log log10 log2 exp sign todegrees toradians", "full",
     "数值函数；非有限/定义域外返回 na", "math.round(close, 2)")
_add("math", "sum", "partial", "仅数组/当前可迭代值，不实现 source/length 的整段序列形式",
     "math.sum(array.from(1, 2, 3))")
_add("str", "tostring length contains startswith endswith lower upper replace replace_all trim substring substr split repeat tonumber", "full",
     "字符串按 Unicode 字符处理；format.mintick/percent 支持", 'str.tostring(close, format.mintick)')
_add("str", "format", "partial", "支持 {0}/{1} 顺序占位，不支持完整格式说明符",
     'str.format("{0} / {1}", symbol, timeframe.period)')
_add("str", "format_time", "partial", "支持常用 UTC 日期/时间格式，不包含交易所时区会话规则",
     'str.format_time(time, "yyyy-MM-dd")')

# ---- array / map ----------------------------------------------------------------
_add("array", "new from size get push pop unshift shift remove clear insert set last first contains indexof copy join reverse", "full",
     "对象/数值数组、常用方法与命名空间调用", "array.push(arr, close)")
_add("array", "slice fill range sort sort_indices binary_search_left binary_search_right", "full",
     "V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定", "array.sort(arr, 1)")
_add("array", "every all some", "partial",
     "谓词函数值暂不支持，校验期明确拒绝；其它集合方法可用", "array.every(arr, predicate)")
_add("array", "avg sum min max median variance stdev percentile_linear_interpolation percentile_nearest_rank mode", "full",
     "忽略 na；空集合返回 na", "array.avg(arr)")
_add("array", "get push set", "partial", "越界明确报错，不伪造 na；类型检查是轻量静态检查", "array.set(arr, 0, close)")
_add("array", "new_float new_int new_bool new_string new_color new_line new_label new_box new_table", "full",
     "typed constructor 的兼容别名", "array.new_float(0, 0.0)")
_add("map", "new from size get put remove contains clear keys values copy update", "full",
     "V5.5 基础 map；键类型为字符串/数值，保留插入顺序", "map.put(m, sym, close)")
_add("map", "get put", "partial", "不存在的键 get 返回 na；UDT 身份比较而非深相等", "map.get(m, key)")

# ---- input / ticker / timeframe / request ---------------------------------------
_add("input", "int float bool string color source timeframe", "full",
     "input_values 按声明顺序覆盖；timeframe 返回字符串", 'input.timeframe("D", "HTF")')
_add("input", "price text_area symbol", "partial", "price 数值/textarea 字符串；symbol 是输入字符串而非 ticker 对象",
     'input.symbol("EURUSD", "Symbol")')
_add("ticker", "new modify", "partial", "new/modify 生成规范 ticker 字符串；不请求真实交易所元数据",
     'ticker.new("EURUSD", "FX", "USD")')
_add("ticker", "heikinashi", "partial", "仅作为数据变换标识；必须提供对应本地 request_data", "ticker.heikinashi(syminfo.tickerid)")
_add("ticker", "renko linebreak kagi pointandfigure", "unsupported",
     "合成砖图/KA GI 等需要专门构造器，明确拒绝", "ticker.renko(syminfo.tickerid)")
_add("timeframe", "in_seconds change isintraday isseconds isminutes ishours isdaily isweekly ismonthly isdwm period multiplier", "partial",
     "固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整",
     'timeframe.in_seconds("60")')
_add("request", "security", "partial",
     "离线多标的/多周期；默认 lookahead_off + gaps_off，仅使用已确认高周期 bar。"
     "低周期必须显式提供低周期行情。lookahead_on 允许重绘并给出风险提示。",
     'request.security(syminfo.tickerid, "D", close, lookahead=barmerge.lookahead_off)')
_add("request", "security_lower_tf", "unsupported", "不返回低周期数组上下文，明确拒绝", "request.security_lower_tf(syminfo.tickerid)")
_add("request", "economic financial financial_currency dividends earnings splits currency_rate", "unsupported",
     "外部基本面/公司行动数据源未接入，明确拒绝", "request.economic('US', 'GDP')")

# ---- strategy / drawing / namespaces -------------------------------------------
_add("strategy", "entry close exit cancel cancel_all close_all order order_cancel", "partial",
     "单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。"
     "不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。",
     'strategy.entry("L", strategy.long, qty=1)')
_add("strategy", "position_size position_avg_price equity initial_capital netprofit grossprofit grossloss max_drawdown openprofit closedtrades opentrades wintrades losstrades", "partial",
     "运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引",
     "strategy.position_size")
_add("strategy", "long short both fixed percent_of_equity commission.percent commission.cash_per_contract commission.cash_per_order", "full",
     "策略常量与订单方向", "strategy.percent_of_equity")
_add("strategy", "risk.max_drawdown margin_long margin_short", "partial",
     "max_drawdown 复用现有 RiskManager；margin 常量已支持，组合风控使用 spec.risk 配置",
     "strategy.risk.max_drawdown(10)")
_add("strategy", "risk.max_position_size risk.max_intraday_loss", "unsupported",
     "TradingView 组合风控语义未实现；请使用 spec.risk 的现有 RiskManager 配置",
     "strategy.risk.max_position_size(10)")
_add("drawing", "label box line table", "partial",
     "沿用 V5.2 绘图对象；数量采用宽松安全上限，不自动删除旧对象",
     "label.new(bar_index, high, 'H')")
_add("plot", "plot plotshape plotchar plotarrow bgcolor fill alertcondition alert", "partial",
     "序列与基础样式；无交互式设置/完整 display 选项", "plot(close)")
_add("color", "new rgb from_gradient", "partial", "new/rgb 已实现；from_gradient 由标量插值实现",
     "color.rgb(255, 0, 0)")
_add("barstate", "islast isfirst isnew isconfirmed isrealtime ishistory isintraday isdaily isweekly ismonthly islastconfirmedhistory", "partial",
     "离线全量历史语义；realtime 固定 false", "barstate.isconfirmed")
_add("syminfo", "mintick ticker tickerid prefix currency basecurrency root description type session timezone pointvalue minmove country exchange stype", "partial",
     "价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick",
     "syminfo.tickerid")
_add("ta", "supertrend", "partial", "旧子集与完整引擎均支持 tuple；暖机/seed 见测试与报告",
     "[st, dir] = ta.supertrend(3, 10)")

# 兼容旧 pine_full 文档中已经拒绝、但仍可能被脚本使用的全局特性。
for _name in ("import", "export", "library", "method", "matrix", "linefill", "polyline", "chart.point"):
    _CATALOG[_name] = _entry("unsupported", "none", "V5.5 明确不支持的语言/对象特性", _name)


def coverage_level(name: str) -> Optional[CompatibilityLevel]:
    item = _CATALOG.get(name)
    return item.get("level") if item else None


def is_supported(name: str) -> bool:
    level = coverage_level(name)
    return level in ("full", "partial")


def unsupported_error(name: str) -> Optional[str]:
    """返回明确的中文 unsupported 错误；支持/未登记返回 None。"""
    level = coverage_level(name)
    if level != "unsupported":
        return None
    item = _CATALOG[name]
    return "Pine 标准库 unsupported：%s（%s）" % (name, item["note"])


def compatibility_rows() -> List[Dict[str, str]]:
    """稳定排序的覆盖清单副本。"""
    return [{"name": name, **_CATALOG[name]} for name in sorted(_CATALOG)]


def compatibility_summary() -> Dict[str, int]:
    out = {"full": 0, "partial": 0, "unsupported": 0}
    for item in _CATALOG.values():
        out[item["level"]] += 1
    out["total"] = len(_CATALOG)
    return out


def render_compatibility_markdown() -> str:
    summary = compatibility_summary()
    lines = [
        "# Pine Script V5.5 标准库覆盖清单",
        "",
        "由 `tradingflow/indicators/pine_stdlib.py` 自动生成；`full` / `partial` / `unsupported` "
        "同时驱动 `pine_full` 的静态校验。",
        "",
        "总计 **%d** 项：full **%d**，partial **%d**，unsupported **%d**。" %
        (summary["total"], summary["full"], summary["partial"], summary["unsupported"]),
        "",
        "| 函数/命名空间 | 等级 | 说明 | 样例 |",
        "|---|---|---|---|",
    ]
    for row in compatibility_rows():
        note = row["note"].replace("|", "\\|")
        example = row["example"].replace("|", "\\|")
        lines.append("| `%s` | %s | %s | `%s` |" % (row["name"], row["level"], note, example))
    lines += [
        "",
        "## 明确 unsupported 契约",
        "",
        "静态校验返回 `第 N 行: Pine 标准库 unsupported：...`。运行时若直接调用未登记/unsupported "
        "函数也会抛出 `PineStrategyError` / 完整 Pine 运行时错误；不会返回伪数值。",
        "",
    ]
    return "\n".join(lines)


# ===========================================================================
# 离线 request.security 数据提供器
# ===========================================================================
class RequestDataError(ValueError):
    """本地行情缺失、周期不合法或无法无未来地对齐。"""


_TF_UNITS = {
    "S": 1.0, "T": 1.0, "SEC": 1.0,
    "D": 86400.0, "W": 604800.0, "M": 2592000.0,
    "H": 3600.0, "": 60.0,
}


def parse_timeframe_seconds(value: Any) -> Optional[float]:
    """Pine timeframe → 秒。支持 1/5/15/30/60/240、S/D/W/M/H；月为 30 天近似。"""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(float(value)) and float(value) > 0 else None
    text = str(value).strip().upper()
    match = re.fullmatch(r"(\d*)([A-Z]*)", text)
    if not match:
        return None
    count = int(match.group(1) or "1")
    unit = match.group(2)
    if unit not in _TF_UNITS or count <= 0:
        return None
    return float(count * _TF_UNITS[unit])


def normalize_timeframe(value: Any) -> str:
    sec = parse_timeframe_seconds(value)
    if sec is None:
        raise RequestDataError("非法 Pine timeframe：%r" % (value,))
    if sec < 60:
        return "%dS" % int(sec)
    if sec < 3600:
        return "%d" % int(sec // 60)
    if sec < 86400:
        return "%d" % int(sec // 3600)
    if sec < 2592000:
        return "%dD" % int(sec // 86400)
    if sec < 31536000:
        return "%dM" % max(1, int(sec // 2592000))
    return "%dY" % max(1, int(sec // 31536000))


def normalize_ohlc(bars: Any) -> Dict[str, List[Optional[float]]]:
    """独立、严格的 OHLCV/time 归一化（ms 时间）。"""
    if bars is None or isinstance(bars, (str, bytes, bytearray)):
        raise RequestDataError("request_data 行情不能为空或是字符串")
    if isinstance(bars, Mapping):
        closes = bars.get("close")
        if not isinstance(closes, (list, tuple)):
            raise RequestDataError("列式行情必须包含 close 列表")
        n = len(closes)
        raw = []
        for i in range(n):
            def col(key: str) -> Any:
                values = bars.get(key)
                return values[i] if isinstance(values, (list, tuple)) and i < len(values) else None
            raw.append({k: col(k) for k in ("open", "high", "low", "close", "volume", "time", "ts", "timestamp")})
    else:
        try:
            seq = list(bars)
        except Exception as exc:
            raise RequestDataError("request_data 行情不是可迭代对象") from exc
        raw = []
        for item in seq:
            if isinstance(item, Mapping):
                raw.append(item)
            elif isinstance(item, (list, tuple)) and len(item) >= 4:
                raw.append({"open": item[0], "high": item[1], "low": item[2], "close": item[3],
                            "volume": item[4] if len(item) > 4 else 0.0,
                            "time": item[5] if len(item) > 5 else None})
            else:
                raise RequestDataError("request_data 行格式必须为 dict 或 [open,high,low,close,volume,time]")

    def number(v: Any) -> Optional[float]:
        if v is None or isinstance(v, bool):
            return None
        try:
            out = float(v)
        except (TypeError, ValueError, OverflowError):
            return None
        return out if math.isfinite(out) else None

    out: Dict[str, List[Optional[float]]] = {k: [] for k in ("open", "high", "low", "close", "volume", "time")}
    for i, row in enumerate(raw):
        close = number(row.get("close"))
        open_ = number(row.get("open"))
        high = number(row.get("high"))
        low = number(row.get("low"))
        volume = number(row.get("volume"))
        if close is None or open_ is None or high is None or low is None:
            raise RequestDataError("request_data 第 %d 行 OHLC 不完整" % i)
        if not (low <= min(open_, close) <= max(open_, close) <= high):
            raise RequestDataError("request_data 第 %d 行 OHLC 关系非法" % i)
        out["open"].append(open_)
        out["high"].append(high)
        out["low"].append(low)
        out["close"].append(close)
        out["volume"].append(volume if volume is not None else 0.0)
        t = row.get("time", row.get("ts", row.get("timestamp")))
        ts = number(t)
        if ts is not None:
            if ts > 1e17:
                ts /= 1e6
            elif ts > 1e14:
                ts /= 1e3
            elif ts < 1e11:
                ts *= 1000.0
        out["time"].append(ts)
    if any(t is None for t in out["time"]):
        raise RequestDataError("request_data 必须提供每行 time（ms 或秒）")
    if any(out["time"][i] <= out["time"][i - 1] for i in range(1, len(out["time"]))):
        raise RequestDataError("request_data time 必须严格递增")
    out["hl2"] = [(h + l) / 2.0 for h, l in zip(out["high"], out["low"])]
    out["hlc3"] = [(h + l + c) / 3.0 for h, l, c in zip(out["high"], out["low"], out["close"])]
    out["ohlc4"] = [(o + h + l + c) / 4.0 for o, h, l, c in zip(out["open"], out["high"], out["low"], out["close"])]
    return out


def _bucket_start(ms: float, seconds: float) -> int:
    if seconds >= 31536000 and seconds % 31536000 == 0:
        dt = _datetime.datetime.fromtimestamp(ms / 1000.0, tz=_datetime.timezone.utc)
        return int(dt.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    if seconds >= 2592000 and seconds % 2592000 == 0:
        dt = _datetime.datetime.fromtimestamp(ms / 1000.0, tz=_datetime.timezone.utc)
        return int(dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    if seconds >= 604800 and seconds % 604800 == 0:
        dt = _datetime.datetime.fromtimestamp(ms / 1000.0, tz=_datetime.timezone.utc)
        day = dt.replace(hour=0, minute=0, second=0, microsecond=0)
        monday = day - _datetime.timedelta(days=day.weekday())
        return int(monday.timestamp() * 1000)
    return int(math.floor(ms / (seconds * 1000.0)) * seconds * 1000.0)


def resample_ohlc(bars: Dict[str, List[Optional[float]]], seconds: float) -> Dict[str, List[Optional[float]]]:
    """把已归一化行情聚合到目标周期；time 为目标 bar 开盘时间。"""
    if seconds <= 0 or not bars.get("close"):
        raise RequestDataError("重采样周期必须为正且行情非空")
    groups: Dict[int, List[int]] = {}
    for i, t in enumerate(bars["time"]):
        groups.setdefault(_bucket_start(float(t or 0.0), seconds), []).append(i)
    keys = sorted(groups)
    out: Dict[str, List[Optional[float]]] = {k: [] for k in ("open", "high", "low", "close", "volume", "time")}
    for key in keys:
        indexes = groups[key]
        out["time"].append(float(key))
        out["open"].append(bars["open"][indexes[0]])
        out["high"].append(max(float(bars["high"][i]) for i in indexes if bars["high"][i] is not None))
        out["low"].append(min(float(bars["low"][i]) for i in indexes if bars["low"][i] is not None))
        out["close"].append(bars["close"][indexes[-1]])
        out["volume"].append(sum(float(bars["volume"][i] or 0.0) for i in indexes))
    out["hl2"] = [(h + l) / 2.0 for h, l in zip(out["high"], out["low"])]
    out["hlc3"] = [(h + l + c) / 3.0 for h, l, c in zip(out["high"], out["low"], out["close"])]
    out["ohlc4"] = [(o + h + l + c) / 4.0 for o, h, l, c in zip(out["open"], out["high"], out["low"], out["close"])]
    return out


def align_series(source: Dict[str, List[Optional[float]]], chart_times: Sequence[float],
                 timeframe_seconds: float, *, lookahead: bool = False, gaps: bool = False) -> Dict[str, List[Optional[float]]]:
    """将已确认的高周期序列对齐到图表时间。

    ``lookahead=False``：仅可用 ``source.time + period <= chart.time`` 的完整 bar；
    ``lookahead=True``：可用开盘时间已到的 bar（包括当前未完成 HTF），调用方必须提示重绘风险；
    ``gaps=False``：向前填充；``gaps=True``：仅在新 HTF bar 起点返回数值，其余 na。
    """
    if not source.get("time"):
        raise RequestDataError("request.security 源行情没有时间序列")
    names = [k for k, values in source.items() if isinstance(values, list) and len(values) == len(source["time"])]
    out: Dict[str, List[Optional[float]]] = {k: [] for k in names}
    last_index: Optional[int] = None
    last_chart_time: Optional[float] = None
    for chart_time in chart_times:
        if lookahead:
            pos = bisect.bisect_right(source["time"], float(chart_time)) - 1
        else:
            # bar 的收盘时间必须不晚于当前图表 bar 时间。
            pos = bisect.bisect_right(source["time"], float(chart_time) - timeframe_seconds * 1000.0) - 1
        if pos < 0:
            index = None
        else:
            index = pos
        is_new = index != last_index
        use = index is not None and (not gaps or is_new)
        for name in names:
            out[name].append(source[name][index] if use else None)
        last_index = index
        last_chart_time = float(chart_time)
    if gaps:
        # gaps_on 在数据区间之前保持 na；gaps_off 的前向填充已由 index 逻辑实现。
        return out
    return out


class PineRequestContext:
    """显式本地行情容器，键格式 ``{symbol: {timeframe: bars}}``。

    也接受 ``{"symbol": bars}``（按图表周期解释），以及 ``{"timeframes": {...}}`` 包装。
    当前图表 symbol 可通过 spec.symbol / spec.ticker 指定；空字符串视为当前图表。
    """

    def __init__(self, chart_bars: Dict[str, List[Optional[float]]], spec: Optional[Mapping[str, Any]] = None) -> None:
        self.chart_bars = chart_bars
        self.chart_times = [float(t) for t in chart_bars.get("time") or []]
        self.chart_seconds = _infer_seconds(self.chart_times)
        self.symbol = str((spec or {}).get("symbol") or (spec or {}).get("ticker") or "")
        raw = (spec or {}).get("request_data")
        if not isinstance(raw, Mapping):
            raw = (spec or {}).get("markets")
        if not isinstance(raw, Mapping):
            raw = {}
        if isinstance(raw.get("timeframes"), Mapping) and len(raw) == 1:
            raw = raw["timeframes"]
        self.raw = raw
        self._normalized: Dict[Tuple[str, str], Dict[str, List[Optional[float]]]] = {}

    def resolve(self, symbol: Any, timeframe: Any = None) -> Tuple[str, float, Dict[str, List[Optional[float]]]]:
        sym = "" if symbol is None else str(symbol).strip()
        if not self.has_external_symbol(sym) and (not sym or sym == str(self.symbol)):
            base = self.chart_bars
            chart_seconds = self.chart_seconds
        else:
            candidates = {sym, sym.replace(":", "_"), sym.split(":")[-1]}
            raw_symbol = next((k for k in self.raw if k in candidates), None)
            if raw_symbol is None:
                raise RequestDataError("request.security 缺少离线标的 %r 的行情（请提供 request_data）" % sym)
            data = self.raw[raw_symbol]
            base = None
            chart_seconds = self.chart_seconds
            if isinstance(data, Mapping):
                # 直接 OHLCV 列式数据，或 {timeframe: bars}
                if isinstance(data.get("close"), (list, tuple)):
                    base = data
                else:
                    tf = normalize_timeframe(timeframe) if timeframe not in (None, "") else None
                    if tf is None:
                        if len(data) == 1:
                            tf = next(iter(data))
                        else:
                            raise RequestDataError("request.security 标的 %s 有多个周期，必须指定 timeframe" % sym)
                    key = next((k for k in data if normalize_timeframe(k) == normalize_timeframe(tf)), None)
                    if key is None:
                        raise RequestDataError("request.security 缺少标的 %s 周期 %s 的离线行情" % (sym, tf))
                    base = data[key]
                    if isinstance(data.get("_seconds"), (int, float)):
                        chart_seconds = float(data["_seconds"])
            else:
                base = data
            if base is None:
                raise RequestDataError("request.security 无法解析标的 %s 的行情" % sym)
        sec = self.chart_seconds if timeframe in (None, "") else parse_timeframe_seconds(timeframe)
        if sec is None:
            raise RequestDataError("request.security 非法 timeframe：%r" % (timeframe,))
        key = (sym, normalize_timeframe(sec))
        if key not in self._normalized:
            normalized = normalize_ohlc(base)
            source_sec = _infer_seconds([float(t) for t in normalized["time"]])
            if sec > source_sec + 1e-9:
                normalized = resample_ohlc(normalized, sec)
            elif sec < source_sec - 1e-9:
                # 不能从低周期数据伪造高周期；也不能从图表高周期伪造未提供的低周期。
                normalized_key = (sym, normalize_timeframe(sec))
                if not isinstance(self.raw.get(sym), Mapping) or not any(
                        normalize_timeframe(k) == normalize_timeframe(sec) for k in self.raw.get(sym, {})
                        if isinstance(k, str) and k != "_seconds"):
                    raise RequestDataError(
                        "request.security 低周期 %s 需要显式离线行情（不能用 %s 图表伪造）" %
                        (normalize_timeframe(sec), normalize_timeframe(source_sec)))
            self._normalized[key] = normalized
        return sym, sec, self._normalized[key]

    def has_external_symbol(self, symbol: Any) -> bool:
        sym = "" if symbol is None else str(symbol).strip()
        candidates = {sym, sym.replace(":", "_"), sym.split(":")[-1]}
        return any(key in candidates for key in self.raw)

    def series(self, symbol: Any, timeframe: Any, expression: str = "close", *,
               lookahead: bool = False, gaps: bool = False) -> Dict[str, List[Optional[float]]]:
        sym, sec, source = self.resolve(symbol, timeframe)
        aligned = align_series(source, self.chart_times, sec, lookahead=lookahead, gaps=gaps)
        if expression == "close" or expression not in aligned:
            expression = "close"
        return {k: aligned.get(k) for k in ("open", "high", "low", "close", "volume", "time", "hl2", "hlc3", "ohlc4")}


def _infer_seconds(times: Sequence[float]) -> float:
    if len(times) >= 2:
        diffs = sorted(times[i] - times[i - 1] for i in range(1, len(times)) if times[i] > times[i - 1])
        if diffs:
            return float(diffs[len(diffs) // 2]) / 1000.0
    return 300.0


__all__ = [
    "PINE_COMPATIBILITY_VERSION", "CompatibilityLevel", "RequestDataError",
    "coverage_level", "is_supported", "unsupported_error", "compatibility_rows",
    "compatibility_summary", "render_compatibility_markdown", "parse_timeframe_seconds",
    "normalize_timeframe", "normalize_ohlc", "resample_ohlc", "align_series", "PineRequestContext",
]
