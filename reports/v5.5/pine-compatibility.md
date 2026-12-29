# TradingFlow V5.5 Pine Script 兼容性报告

日期：2026-12-29  
范围：`tradingflow/indicators/pine_engine.py`、`pine_full.py`、`pine_presets.py`、
新增 `pine_stdlib.py` / `pine_strategy.py`、相关测试。未修改 native/chart/controller/docs/release。

## 1. 结论

* 标准库覆盖清单共 **273** 项：**full 117**、**partial 117**、**unsupported 39**。
* `unsupported` 函数在静态校验期返回中文 `Pine 标准库 unsupported：...`；严格评估入口也会抛错，不静默返回伪数值。
* `request.security` 支持离线多标的、多周期、动态 symbol/timeframe、`lookahead` / `gaps`；默认 `lookahead_off + gaps_off`，仅使用已确认高周期 bar。
* `strategy()` 支持单标的 bar 级离线撮合：市价/限价/止损单、下一根开盘成交、佣金/tick 滑点、金字塔、default_qty、部分平仓、撤单、权益曲线、交易列表与绩效指标。
* parser/evaluator 增加 map、嵌套泛型、数组动态下标、函数 `return`、tuple、动态 request；保留原有 UDT/循环/绘图/SMC 行为。
* 这是**明确边界的兼容子集**，不是 TradingView 全量 Pine 编译器或经纪商模拟器。

## 2. 标准库覆盖清单

清单由 `pine_stdlib.compatibility_rows()` 自动生成，并与 `pine_full` 静态校验共用同一数据源。

### 2.1 完整函数清单

由 `tradingflow/indicators/pine_stdlib.py` 自动生成；`full` / `partial` / `unsupported` 同时驱动 `pine_full` 的静态校验。

总计 **273** 项：full **117**，partial **117**，unsupported **39**。

| 函数/命名空间 | 等级 | 说明 | 样例 |
|---|---|---|---|
| `array.all` | partial | 谓词函数值暂不支持，校验期明确拒绝；其它集合方法可用 | `array.every(arr, predicate)` |
| `array.avg` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.binary_search_left` | full | V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定 | `array.sort(arr, 1)` |
| `array.binary_search_right` | full | V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定 | `array.sort(arr, 1)` |
| `array.clear` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.contains` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.copy` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.every` | partial | 谓词函数值暂不支持，校验期明确拒绝；其它集合方法可用 | `array.every(arr, predicate)` |
| `array.fill` | full | V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定 | `array.sort(arr, 1)` |
| `array.first` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.from` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.get` | partial | 越界明确报错，不伪造 na；类型检查是轻量静态检查 | `array.set(arr, 0, close)` |
| `array.indexof` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.insert` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.join` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.last` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.max` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.median` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.min` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.mode` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.new` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.new_bool` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_box` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_color` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_float` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_int` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_label` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_line` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_string` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.new_table` | full | typed constructor 的兼容别名 | `array.new_float(0, 0.0)` |
| `array.percentile_linear_interpolation` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.percentile_nearest_rank` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.pop` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.push` | partial | 越界明确报错，不伪造 na；类型检查是轻量静态检查 | `array.set(arr, 0, close)` |
| `array.range` | full | V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定 | `array.sort(arr, 1)` |
| `array.remove` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.reverse` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.set` | partial | 越界明确报错，不伪造 na；类型检查是轻量静态检查 | `array.set(arr, 0, close)` |
| `array.shift` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.size` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.slice` | full | V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定 | `array.sort(arr, 1)` |
| `array.some` | partial | 谓词函数值暂不支持，校验期明确拒绝；其它集合方法可用 | `array.every(arr, predicate)` |
| `array.sort` | full | V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定 | `array.sort(arr, 1)` |
| `array.sort_indices` | full | V5.5 集合扩展；排序/区间索引遵循 Pine 的左闭右开约定 | `array.sort(arr, 1)` |
| `array.stdev` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.sum` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `array.unshift` | full | 对象/数值数组、常用方法与命名空间调用 | `array.push(arr, close)` |
| `array.variance` | full | 忽略 na；空集合返回 na | `array.avg(arr)` |
| `barstate.isconfirmed` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.isdaily` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.isfirst` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.ishistory` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.isintraday` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.islast` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.islastconfirmedhistory` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.ismonthly` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.isnew` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.isrealtime` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `barstate.isweekly` | partial | 离线全量历史语义；realtime 固定 false | `barstate.isconfirmed` |
| `chart.point` | unsupported | V5.5 明确不支持的语言/对象特性 | `chart.point` |
| `color.from_gradient` | partial | new/rgb 已实现；from_gradient 由标量插值实现 | `color.rgb(255, 0, 0)` |
| `color.new` | partial | new/rgb 已实现；from_gradient 由标量插值实现 | `color.rgb(255, 0, 0)` |
| `color.rgb` | partial | new/rgb 已实现；from_gradient 由标量插值实现 | `color.rgb(255, 0, 0)` |
| `drawing.box` | partial | 沿用 V5.2 绘图对象；数量采用宽松安全上限，不自动删除旧对象 | `label.new(bar_index, high, 'H')` |
| `drawing.label` | partial | 沿用 V5.2 绘图对象；数量采用宽松安全上限，不自动删除旧对象 | `label.new(bar_index, high, 'H')` |
| `drawing.line` | partial | 沿用 V5.2 绘图对象；数量采用宽松安全上限，不自动删除旧对象 | `label.new(bar_index, high, 'H')` |
| `drawing.table` | partial | 沿用 V5.2 绘图对象；数量采用宽松安全上限，不自动删除旧对象 | `label.new(bar_index, high, 'H')` |
| `export` | unsupported | V5.5 明确不支持的语言/对象特性 | `export` |
| `import` | unsupported | V5.5 明确不支持的语言/对象特性 | `import` |
| `input.bool` | full | input_values 按声明顺序覆盖；timeframe 返回字符串 | `input.timeframe("D", "HTF")` |
| `input.color` | full | input_values 按声明顺序覆盖；timeframe 返回字符串 | `input.timeframe("D", "HTF")` |
| `input.float` | full | input_values 按声明顺序覆盖；timeframe 返回字符串 | `input.timeframe("D", "HTF")` |
| `input.int` | full | input_values 按声明顺序覆盖；timeframe 返回字符串 | `input.timeframe("D", "HTF")` |
| `input.price` | partial | price 数值/textarea 字符串；symbol 是输入字符串而非 ticker 对象 | `input.symbol("EURUSD", "Symbol")` |
| `input.source` | full | input_values 按声明顺序覆盖；timeframe 返回字符串 | `input.timeframe("D", "HTF")` |
| `input.string` | full | input_values 按声明顺序覆盖；timeframe 返回字符串 | `input.timeframe("D", "HTF")` |
| `input.symbol` | partial | price 数值/textarea 字符串；symbol 是输入字符串而非 ticker 对象 | `input.symbol("EURUSD", "Symbol")` |
| `input.text_area` | partial | price 数值/textarea 字符串；symbol 是输入字符串而非 ticker 对象 | `input.symbol("EURUSD", "Symbol")` |
| `input.timeframe` | full | input_values 按声明顺序覆盖；timeframe 返回字符串 | `input.timeframe("D", "HTF")` |
| `library` | unsupported | V5.5 明确不支持的语言/对象特性 | `library` |
| `linefill` | unsupported | V5.5 明确不支持的语言/对象特性 | `linefill` |
| `map.clear` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.contains` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.copy` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.from` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.get` | partial | 不存在的键 get 返回 na；UDT 身份比较而非深相等 | `map.get(m, key)` |
| `map.keys` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.new` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.put` | partial | 不存在的键 get 返回 na；UDT 身份比较而非深相等 | `map.get(m, key)` |
| `map.remove` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.size` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.update` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `map.values` | full | V5.5 基础 map；键类型为字符串/数值，保留插入顺序 | `map.put(m, sym, close)` |
| `math.abs` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.avg` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.ceil` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.exp` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.floor` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.log` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.log10` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.log2` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.max` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.min` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.pow` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.round` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.sign` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.sqrt` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.sum` | partial | 仅数组/当前可迭代值，不实现 source/length 的整段序列形式 | `math.sum(array.from(1, 2, 3))` |
| `math.todegrees` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `math.toradians` | full | 数值函数；非有限/定义域外返回 na | `math.round(close, 2)` |
| `matrix` | unsupported | V5.5 明确不支持的语言/对象特性 | `matrix` |
| `method` | unsupported | V5.5 明确不支持的语言/对象特性 | `method` |
| `plot.alert` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `plot.alertcondition` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `plot.bgcolor` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `plot.fill` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `plot.plot` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `plot.plotarrow` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `plot.plotchar` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `plot.plotshape` | partial | 序列与基础样式；无交互式设置/完整 display 选项 | `plot(close)` |
| `polyline` | unsupported | V5.5 明确不支持的语言/对象特性 | `polyline` |
| `request.currency_rate` | unsupported | 外部基本面/公司行动数据源未接入，明确拒绝 | `request.economic('US', 'GDP')` |
| `request.dividends` | unsupported | 外部基本面/公司行动数据源未接入，明确拒绝 | `request.economic('US', 'GDP')` |
| `request.earnings` | unsupported | 外部基本面/公司行动数据源未接入，明确拒绝 | `request.economic('US', 'GDP')` |
| `request.economic` | unsupported | 外部基本面/公司行动数据源未接入，明确拒绝 | `request.economic('US', 'GDP')` |
| `request.financial` | unsupported | 外部基本面/公司行动数据源未接入，明确拒绝 | `request.economic('US', 'GDP')` |
| `request.financial_currency` | unsupported | 外部基本面/公司行动数据源未接入，明确拒绝 | `request.economic('US', 'GDP')` |
| `request.security` | partial | 离线多标的/多周期；默认 lookahead_off + gaps_off，仅使用已确认高周期 bar。低周期必须显式提供低周期行情。lookahead_on 允许重绘并给出风险提示。 | `request.security(syminfo.tickerid, "D", close, lookahead=barmerge.lookahead_off)` |
| `request.security_lower_tf` | unsupported | 不返回低周期数组上下文，明确拒绝 | `request.security_lower_tf(syminfo.tickerid)` |
| `request.splits` | unsupported | 外部基本面/公司行动数据源未接入，明确拒绝 | `request.economic('US', 'GDP')` |
| `str.contains` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.endswith` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.format` | partial | 支持 {0}/{1} 顺序占位，不支持完整格式说明符 | `str.format("{0} / {1}", symbol, timeframe.period)` |
| `str.format_time` | partial | 支持常用 UTC 日期/时间格式，不包含交易所时区会话规则 | `str.format_time(time, "yyyy-MM-dd")` |
| `str.length` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.lower` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.repeat` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.replace` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.replace_all` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.split` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.startswith` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.substr` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.substring` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.tonumber` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.tostring` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.trim` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `str.upper` | full | 字符串按 Unicode 字符处理；format.mintick/percent 支持 | `str.tostring(close, format.mintick)` |
| `strategy.both` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.cancel` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.cancel_all` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.close` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.close_all` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.closedtrades` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.commission.cash_per_contract` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.commission.cash_per_order` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.commission.percent` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.entry` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.equity` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.exit` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.fixed` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.grossloss` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.grossprofit` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.initial_capital` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.long` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.losstrades` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.margin_long` | partial | max_drawdown 复用现有 RiskManager；margin 常量已支持，组合风控使用 spec.risk 配置 | `strategy.risk.max_drawdown(10)` |
| `strategy.margin_short` | partial | max_drawdown 复用现有 RiskManager；margin 常量已支持，组合风控使用 spec.risk 配置 | `strategy.risk.max_drawdown(10)` |
| `strategy.max_drawdown` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.netprofit` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.openprofit` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.opentrades` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.order` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.order_cancel` | partial | 单标的离线撮合：默认下一根开盘，佣金/滑点/金字塔/挂单/部分平仓。不是 TradingView 全量经纪商模拟；期末强平并记录 end_of_data。 | `strategy.entry("L", strategy.long, qty=1)` |
| `strategy.percent_of_equity` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.position_avg_price` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.position_size` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `strategy.risk.max_drawdown` | partial | max_drawdown 复用现有 RiskManager；margin 常量已支持，组合风控使用 spec.risk 配置 | `strategy.risk.max_drawdown(10)` |
| `strategy.risk.max_intraday_loss` | unsupported | TradingView 组合风控语义未实现；请使用 spec.risk 的现有 RiskManager 配置 | `strategy.risk.max_position_size(10)` |
| `strategy.risk.max_position_size` | unsupported | TradingView 组合风控语义未实现；请使用 spec.risk 的现有 RiskManager 配置 | `strategy.risk.max_position_size(10)` |
| `strategy.short` | full | 策略常量与订单方向 | `strategy.percent_of_equity` |
| `strategy.wintrades` | partial | 运行时属性返回当前离线账户状态；closedtrades/opentrades 支持最近/指定索引 | `strategy.position_size` |
| `syminfo.basecurrency` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.country` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.currency` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.description` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.exchange` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.minmove` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.mintick` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.pointvalue` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.prefix` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.root` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.session` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.stype` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.ticker` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.tickerid` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.timezone` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `syminfo.type` | partial | 价格/ticker 可确定；多数交易所元数据返回空字符串，pointvalue/minmove 保守为 mintick | `syminfo.tickerid` |
| `ta.accumdist` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.adx` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.alma` | full | V5.5 常用序列扩展 | `ta.vwma(close, 20)` |
| `ta.atr` | partial |  Wilder RMA seed 与现有回测参考一致，非 TV 所有版本逐位相同 | `ta.atr(14)` |
| `ta.barssince` | partial | 空条件/warmup 的 na 细节可能与 TradingView 不同 | `ta.valuewhen(close > open, high)` |
| `ta.bb` | partial | 保留核心函数；复杂绘制/精确 TradingView 版本差异不在承诺范围 | `ta.bb(close, 20, 2)` |
| `ta.cci` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.change` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.cmo` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.correlation` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.covariance` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.cross` | full | 离线确定性序列；pivot 使用严格局部极值 | `ta.pivothigh(high, 5, 5)` |
| `ta.crossover` | full | 离线确定性序列；pivot 使用严格局部极值 | `ta.pivothigh(high, 5, 5)` |
| `ta.crossunder` | full | 离线确定性序列；pivot 使用严格局部极值 | `ta.pivothigh(high, 5, 5)` |
| `ta.cum` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.dmi` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.dx` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.ema` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.falling` | full | V5.5 常用序列扩展 | `ta.vwma(close, 20)` |
| `ta.highest` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.highestbars` | partial | 空条件/warmup 的 na 细节可能与 TradingView 不同 | `ta.valuewhen(close > open, high)` |
| `ta.hlc3` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.intercept` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.linreg` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.lowest` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.lowestbars` | partial | 空条件/warmup 的 na 细节可能与 TradingView 不同 | `ta.valuewhen(close > open, high)` |
| `ta.macd` | partial | 保留核心函数；复杂绘制/精确 TradingView 版本差异不在承诺范围 | `ta.bb(close, 20, 2)` |
| `ta.mfi` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.minus` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.minusdi` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.mom` | full | V5.5 常用序列扩展 | `ta.vwma(close, 20)` |
| `ta.nvi` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.obv` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.pivothigh` | partial | 保留核心函数；复杂绘制/精确 TradingView 版本差异不在承诺范围 | `ta.bb(close, 20, 2)` |
| `ta.pivotlow` | partial | 保留核心函数；复杂绘制/精确 TradingView 版本差异不在承诺范围 | `ta.bb(close, 20, 2)` |
| `ta.plus` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.plusdi` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.psar` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.pvi` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.pvt` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ta.rising` | full | V5.5 常用序列扩展 | `ta.vwma(close, 20)` |
| `ta.rma` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.roc` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.rsi` | partial | 保留核心函数；复杂绘制/精确 TradingView 版本差异不在承诺范围 | `ta.bb(close, 20, 2)` |
| `ta.slope` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.sma` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.stdev` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.stdev_all` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.supertrend` | partial | 旧子集与完整引擎均支持 tuple；暖机/seed 见测试与报告 | `[st, dir] = ta.supertrend(3, 10)` |
| `ta.swma` | full | V5.5 常用序列扩展 | `ta.vwma(close, 20)` |
| `ta.tr` | partial |  Wilder RMA seed 与现有回测参考一致，非 TV 所有版本逐位相同 | `ta.atr(14)` |
| `ta.valuewhen` | partial | 空条件/warmup 的 na 细节可能与 TradingView 不同 | `ta.valuewhen(close > open, high)` |
| `ta.vi` | unsupported | V5.5 未实现该 Wilder/趋势模型，明确拒绝 | `ta.adx(14)` |
| `ta.vwap` | unsupported | 锚点、会话或全样本语义未实现，明确拒绝 | `ta.vwap(hlc3)` |
| `ta.vwma` | full | V5.5 常用序列扩展 | `ta.vwma(close, 20)` |
| `ta.wma` | full | 逐 bar 数值语义；na/长度不足沿用现有引擎约定 | `ta.sma(close, 20)` |
| `ta.wpr` | partial | 仅部分 OHLCV 语义或存在分布初始化差异；需按数值测试使用 | `ta.wpr(14)` |
| `ticker.heikinashi` | partial | 仅作为数据变换标识；必须提供对应本地 request_data | `ticker.heikinashi(syminfo.tickerid)` |
| `ticker.kagi` | unsupported | 合成砖图/KA GI 等需要专门构造器，明确拒绝 | `ticker.renko(syminfo.tickerid)` |
| `ticker.linebreak` | unsupported | 合成砖图/KA GI 等需要专门构造器，明确拒绝 | `ticker.renko(syminfo.tickerid)` |
| `ticker.modify` | partial | new/modify 生成规范 ticker 字符串；不请求真实交易所元数据 | `ticker.new("EURUSD", "FX", "USD")` |
| `ticker.new` | partial | new/modify 生成规范 ticker 字符串；不请求真实交易所元数据 | `ticker.new("EURUSD", "FX", "USD")` |
| `ticker.pointandfigure` | unsupported | 合成砖图/KA GI 等需要专门构造器，明确拒绝 | `ticker.renko(syminfo.tickerid)` |
| `ticker.renko` | unsupported | 合成砖图/KA GI 等需要专门构造器，明确拒绝 | `ticker.renko(syminfo.tickerid)` |
| `timeframe.change` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.in_seconds` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.isdaily` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.isdwm` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.ishours` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.isintraday` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.isminutes` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.ismonthly` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.isseconds` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.isweekly` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.multiplier` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |
| `timeframe.period` | partial | 固定周期按 UTC 边界；月按 30 天近似，交易所会话边界不完整 | `timeframe.in_seconds("60")` |

#### 明确 unsupported 契约

静态校验返回 `第 N 行: Pine 标准库 unsupported：...`。运行时若直接调用未登记/unsupported 函数也会抛出 `PineStrategyError` / 完整 Pine 运行时错误；不会返回伪数值。


## 3. `request.security` 离线语义

### 3.1 数据输入

调用方通过 spec 显式提供本地行情；不联网、不猜测其它标的数据：

```python
spec = {
    "pine_code": pine_code,
    "symbol": "AAA",                 # 当前图表 symbol，可省略
    "request_data": {
        "AAA": {"D": daily_bars, "60": hourly_bars},
        "BBB": {"D": bbb_daily_bars},
    },
}
```

也接受 `spec["markets"]` 别名、`{"AAA": bars}`（按图表周期解释）与列式 OHLCV+time 数据。
所有行情必须包含严格递增的 `time`（毫秒或 Unix 秒）。

### 3.2 时间周期与无未来函数

| 场景 | 行为 |
|---|---|
| 高周期 / 默认 | 仅当 `HTF.time + HTF.period <= chart.time` 时可用；默认向前填充 |
| `lookahead_off` | 同上；历史 bar 不会读取未确认 HTF 数据 |
| `lookahead_on` | HTF 开盘后即可用，包括当前未完成 HTF；输出重绘风险警告 |
| `gaps_off` | 在两次 HTF 更新之间向前填充 |
| `gaps_on` | 仅在 HTF 更新 bar 返回值，其余为 `na` |
| 低周期 | 必须显式提供低周期行情；不能从高周期图表伪造低周期数据 |
| 多 symbol | 多个 `request.security` 可放入 tuple/list 表达式 |
| 动态请求 | symbol/timeframe 可来自 `input.*` 或运行期变量；按当根 bar 值解析 |
| 缺失行情 | 严格评估抛出包含 symbol/timeframe 的错误；不返回伪 `na` |

固定周期按 UTC 边界对齐；周为 UTC 周一，月为 UTC 月，`timeframe.in_seconds("M")` 使用 30 天近似。

### 3.3 样例

```pine
//@version=6
indicator("MTF", overlay=true)
sym = input.symbol("AAA", "Symbol")
tf  = input.timeframe("D", "Higher TF")
[h1, h2] = [request.security(sym, tf, close),
            request.security("BBB", tf, close)]
htf = request.security(sym, tf, ta.sma(close, 5),
                       lookahead=barmerge.lookahead_off,
                       gaps=barmerge.gaps_off)
plot(htf, title="HTF SMA")
```

## 4. Pine `strategy()` 与回测

### 4.1 已实现

* `strategy.entry/order/close/exit/cancel/cancel_all/close_all`；
* 市价单默认**下一根 bar 开盘**成交；`process_orders_on_close=true` 时当根收盘成交；
* 限价/止损挂单、跳空更优价格、同 bar 止损优先、部分平仓、FIFO/LIFO 简单规则；
* `pyramiding`、`default_qty`、`strategy.fixed` / `strategy.percent_of_equity`；
* `commission_type=percent/cash_per_contract/cash_per_order` 与 tick 滑点；
* 复用 `tradingflow.backtest.metrics` 与 `tradingflow.risk.RiskManager`；
* 权益曲线、订单列表、成交标记、已平仓交易、胜率/Profit Factor/回撤/Sharpe/年化收益；
* 可选 `spec["risk"]` 覆盖现有风控限额与熔断；`strategy("...", max_drawdown=...)` 可触发最大回撤熔断。

### 4.2 样例

```pine
//@version=6
strategy("MA Cross", overlay=true, initial_capital=10000, default_qty=1,
         pyramiding=0, commission_type=strategy.commission.percent,
         commission_value=0.1, slippage=1)
fast = ta.sma(close, 5)
slow = ta.sma(close, 20)
if ta.crossover(fast, slow)
    strategy.entry("L", strategy.long)
if ta.crossunder(fast, slow)
    strategy.close("L")
plot(strategy.equity, title="Equity")
```

严格 API：

```python
from tradingflow.indicators.pine_engine import evaluate_pine_strategy
result = evaluate_pine_strategy(spec, bars)
# result: engine/symbol/config/equity_curve/trades/orders/markers/metrics/risk/warnings
```

`pine_full.evaluate_full(...)` 对 strategy 额外返回 `strategy/trades/orders/equity_curve/metrics`；
普通 indicator 返回结构保持不变。

### 4.3 明确偏差

* 单标的、bar 级撮合；不支持多标的组合保证金、tick 级回放、完整 OCA 组、复杂订单生命周期。
* 为得到完整回测结果，期末按最后 close 强平并记录 `end_of_data`；TradingView 本身不自动强平。
* `use_bar_magnifier=false` 时同 bar 止损/止盈同时触发按止损优先；不保证 TradingView 的 intrabar 路径。
* `grossprofit/grossloss` 等部分策略属性使用当前已实现净盈亏近似；精确 TV 属性不在 full 承诺范围。
* 未实现 `strategy.risk.max_position_size` / `max_intraday_loss`，校验期明确 unsupported；请使用 `spec["risk"]`。

## 5. parser / evaluator 升级

* `map<K,V>`：`new/from/get/put/remove/contains/clear/keys/values/copy/update`、方法/命名空间调用、`m[key]`、for-in keys。
* 嵌套泛型：`array<map<string, float>>` 等可解析、校验与求值。
* 数组动态下标、range/sort/slice/统计/百分位/二分等常用扩展。
* 用户函数支持 `return`，tuple/list 解构；`ta.supertrend/macd/bb` 返回 tuple。
* 动态 `request.security` 支持 input/变量 symbol 与 timeframe，并缓存已对齐序列。
* 常用 `ta.*`、`math.*`、`str.*`、`input.*`、`ticker.*` 扩展；未知函数继续明确报错。

## 6. 测试证据

全部离线执行，未启动程序、未打包：

```text
.venv\Scripts\python.exe -m pytest tests\test_pine_indicators.py tests\test_pine_full.py \
  tests\test_pine_v55_stdlib.py tests\test_pine_v55_request.py tests\test_pine_v55_strategy.py -q
75 passed

.venv\Scripts\python.exe -m pytest tests\test_backtest.py tests\test_backtest_live_sync.py \
  tests\test_backtest_local_range.py tests\test_risk.py tests\test_order_sizing.py \
  tests\test_portfolio_metrics.py -q
95 passed

.venv\Scripts\python.exe -m pytest tests\test_builtin_v5.py tests\test_custom_indicator_v5.py \
  tests\test_community_indicators.py -q
29 passed
```

合计 **199 passed**。新增测试覆盖：unsupported 契约、map/嵌套泛型、tuple/return、动态数组下标、
HTF/LTF request、多 symbol、lookahead/gaps、未来数据不变性、下一根开盘成交、费用/滑点、
金字塔、撤单、限价/止损/止盈、部分平仓、期末强平、风控熔断与绩效指标。

## 7. 残余风险

1. TradingView 不同版本的 TA seed、pivot 相等极值、ATR/RMA 初始化可能存在细微数值差异。
2. UTC 周期边界不等于交易所会话边界；月/年使用固定近似，交易所 metadata 多数为空。
3. `request.security` 表达式解释器覆盖常用算术/比较/TA/math；嵌套 request、用户函数、绘图调用明确拒绝。
4. `lookahead_on` 有意允许重绘，不能用于声称无未来函数的历史信号。
5. 策略撮合是确定性离线模型，不模拟真实流动性、订单拒单、保证金强平、tick 级止损路径或全部 TradingView 属性。
6. 旧 `evaluate_full` 非严格模式沿用“失败返回 {}”的历史契约；新 request/strategy 严格入口会抛错，调用方应使用严格入口获取明确诊断。
