# 因子 + 自定义指标：10 分钟快速指引（v5.1）

> 面向已经能打开 TradingFlow 的你：**不写代码也能先用起来；想写公式，这里有可直接复制的例子与语义表。**
> 完整规范见 [CUSTOM_INDICATORS_GUIDE.md](CUSTOM_INDICATORS_GUIDE.md)（约 678 行）；本文件只讲“怎么用、先做什么、常见坑”。截图仍为 **48 张**（v5.1 未新增；图见 [images/README.md](images/README.md)）；v5.1 更新日志见 [CHANGELOG.md](../CHANGELOG.md)。

> **v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）**：**完整 Pine v6 + K 线绘图对象已支持**（`pine_full.py`：UDT/数组/用户函数/for·while/switch/break·continue；`label.new`/`box.new`/`line.new`/`table.new/cell/merge_cells`/`plotshape`/`bgcolor`；`pine_drawings.py` 原生主图渲染）；**SMC Marks 现校验通过（0 错误）、可加入图表并绘制**（31,085 B/570 行；inputs 53、formulas=[]；420 bars 0.59s）；旧子集（`ta.supertrend`+元组/公式比较/社区 23 条）仍走旧解释器；**完整 Pine 路径边界**：仍不支持 strategy/request/import/method/matrix/map/文件网络，扩展路径不支持 `ta.supertrend`/元组（勿混用）；绘图仅 overlay 主图、plot≤6（可 0）、15s、bars≤20000。另含字符上限解除、回测整页滚动、风控设置中心、独立窗口最小化、回放头部化+300 预热、权益曲线事件带；**T23 23/T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（+`test_pine_full` 29）；T22 10、T21 32、T18 104、T11 44；chart 165、studio 381、**48 图不变**；已最终重建（2026-12-27 第 2 次）；详见指南 §2 与 §1.2.2。

---

## 0. 一页地图：指标中心、因子工坊、回测怎么串起来

| 你想做什么 | 去哪里 | 产出/存放 | 是否参与策略/回测 |
|---|---|---|---|
| 在 K 线图上**看**一个指标（SuperTrend/RSI/社区指标…） | 主图右上 `指标` → `指标设置` → `自定义指标` → `✨ 自定义指标中心…` / `🌐 社区指标库…` / `</> Pine / JSON 自定义…` | `ui.chart.custom_indicators` | **否**：仅显示/研究参考 |
| 用**社区指标/Pine/JSON 公式**做“因子”（参与信号、回测、风控） | 因子工坊（`G`）→ `因子定义` → `＋ 公式因子` → `因子公式` 页 | 方案 `factors`（`kind:"formula"`）；另可存入因子公式库 | **是** |
| 用**内置指标**做因子（如 ATR、RSI、SuperTrend…） | 因子工坊 → `因子定义` → `＋ 添加因子` → 因子类型选内置指标 | 方案 `factors` | **是** |
| 把常用公式**存起来复用** | 因子工坊 → `因子公式` 页 → `保存到因子公式库` | `<data>/factor_library/formulas.json`（独立于 `factors.json`） | 仅存储；**加入方案后**才参与 |
| 组合买卖条件 | 因子工坊 → `信号逻辑`（ALL/ANY）或 `图形化关联`（多选右键） | 方案 `signals` | **是** |
| 跑历史、看结果 | 因子工坊 `保存并回测` / 回测报告 `运行回测` | 回测结果（本地） | **是**（回测，不涉及真实下单） |
| 回测数据不够快/不够长 | 回测报告 → `回测范围` → `自定义时间区间` → `下载/同步数据` → 本地就绪后运行 | `<data>/klines_cache/…` | 仅数据缓存 |

**一句话流程**：`指标中心` 负责“看”（社区/Pine/JSON/AI 指标，不参与策略）；`因子工坊` 负责“算”（公式因子 / 指标因子 / 社区调用）；`信号逻辑` 负责“何时买/卖”；`回测报告` 负责“历史验证”。**图表指标、公式库、因子库、因子、回测是不同层，不要混淆。**

> 因子工坊顶部标签：`因子定义` / `信号逻辑` / `JSON 源码` / `图形化关联` / `因子库` / **`因子公式`**。

---

## 1. 5 分钟做一个“可看的自定义指标”

> 路径：主图 `指标` → `指标设置` → `自定义指标`。三个按钮分别打开：`✨ 自定义指标中心…`（3 个 Tab）、`🌐 社区指标库…`、`</> Pine / JSON 自定义…`。
> **这些指标只显示，不参与策略、回测或下单。**

### 1.1 社区库加 SuperTrend（30 秒，无需写代码）

1. `指标` → `指标设置` → 自定义指标 → `🌐 社区指标库…`（或 `自定义指标中心…` → `社区指标库` Tab）。
2. 搜索框输入 `SuperTrend`；左侧列表出现 `SuperTrend ATR`（主图/趋势/Pine）与 `SuperTrend 方向`（副图/趋势/Pine）等（社区库共 23 条；默认 5 类：趋势/动量/波动/量价/通道）。
3. 点 `SuperTrend ATR` 看右侧详情/只读输入（默认 `atrLen=10`、`mult=3.0`）/代码预览；点 **`加入图表`**。
4. 关闭窗口：主图叠加绿色 `SuperTrend`；图例出现 `自定义指标 SuperTrend ATR SuperTrend …`。成功提示：`已加载 23 条社区指标 · 搜索/分类筛选 · 加入图表 (source=community)`（对应截图 **44-pine-supertrend** / **43-community-indicators**）。
5. 需要方向/变色：加入 `SuperTrend 方向`（副图，`趋势`，1/-1），或复制代码修改后保存自己的指标（改后不再随社区更新）。

### 1.2 Pine Script v6：官方 `ta.supertrend` 最小可运行例（v5.1）

`</> Pine / JSON 自定义…` → `Pine / JSON 编辑器` Tab → 模式 `Pine Script v6`。直接粘贴：

```pine
//@version=6
indicator("SuperTrend Official", overlay=true)
factor = input.float(3.0, "ATR 倍数", minval=0.1, maxval=10.0, step=0.1)
atrPeriod = input.int(10, "ATR 周期", minval=1, maxval=100)
[st, dir] = ta.supertrend(factor, atrPeriod)
upTrend = dir < 0 ? st : na
downTrend = dir > 0 ? st : na
plot(st, title="SuperTrend", color=color.green)
plot(upTrend, title="UpTrend", color=color.blue)
plot(downTrend, title="DownTrend", color=color.red)
```

点 `校验`（通过）→ `加入图表`。要点：

- **参数顺序**：`ta.supertrend(factor, atrPeriod)` — **倍数在前、周期在后**；社区 `community("supertrend_atr","SuperTrend",10,3)` 是 **周期在前、倍数在后**（10 周期、3 倍）。`[st, dir] = ta.supertrend(3.0, 10)` 与上例等价。
- **方向（Pine 官方）**：`dir = -1` 是**上升趋势**（等价显式 `trend=1`）；`dir = +1` 是**下降趋势**（`trend=-1`）。**不要按“+1=多”理解**；`upTrend = dir < 0 ? st : na`。
- **warmup**：ATR 未就绪（`index < atrPeriod-1`）时 `st/dir` 都是 `na`；`atrPeriod=10` 时**前 9 根无值**，第 10 根（index 9）首次有值；建议加载 ≥300 根 K 线看稳定形态。
- **必须元组解构**：`[st, dir] = …` 恰好 2 个不同变量；`[st]`、`[a,b,c]`、`[a,b]=close`、`[st,st]`、`var [..]`、`[st,1]` 都会报错；`x = ta.supertrend(...)` 单变量接收不报错但 `plot(x)` 全 None。
- **颜色只能常量**：`plot(..., color=cond ? color.green : color.red)` 不支持；用固定颜色或分两条 `plot(upTrend/downTrend)`。
- **不想用官方写法？** 社区 `supertrend_atr` 使用显式 ATR bands（`ta.atr`、`var`、`:=`、三元、`plot`），其 `st` 与 `ta.supertrend` 逐值一致；在社区库 `复制代码` 或见完整指南 §3.2。
- 其它 Pine：`input.int/float/bool/source`、`var`/`:=`、历史 `[n]`、`if/else`、三元、`ta.sma/ema/rma/wma/atr/rsi/highest/lowest/stdev/change/roc/crossover/crossunder/cross/barssince/valuewhen/cum/tr/highestbars/lowestbars`、`math.*`、`nz/na`、`plot` 1–6（title 1–16 唯一）；**不支持** `for/while/switch`、自定义函数 `=>`、`strategy`、`request.*`、`security()`、对象数组、非 `ta.supertrend` 元组解构、动态 plot 色/offset。

> 显式 ATR bands 备注：用 `ta.atr(atrLen)`（Wilder，首值 index `atrLen-1`）→ `basicUpper/Lower = mid ± mult*ATR` → `var` 上下轨 + `trend`；`if not na(atr) and na(upperBand[1])` 初始化；轨道只向有利方向移动；`supertrend = trend==1 ? lowerBand : upperBand`；与官方 `st` 逐值一致。


### 1.2.1 v5.2.1（2026-12-28 最终重建；产品 1.0.0）Pine 大小限制与 SMC 的真实结论

- **解除的只是“代码大小”限制**：代码字符数不限（原 20,000）；逻辑行 20,000（原 1,200）、inputs 200（原 12）、vars 5,000（原 120）、语句 20,000（原 600）、节点 200,000（原 5,000）、嵌套 80（原 40）；运行预算 15 秒（原 8 秒）；plot 1–6、title 1–16、name 1–24、bars 20,000、history 10,000 不变。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

### 1.2.2 v5.2 完整 Pine v6 + K 线绘图对象（SMC 已支持）

- **第 7 项**：新增 `tradingflow/indicators/pine_full.py`（约 5.4k 行；`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`）与 `tradingflow/native/pine_drawings.py`；`pine_engine` 按 `is_extended_pine` 分派（旧子集仍走旧解释器，`ta.supertrend`/元组/公式比较/社区 23 条逐值不变；新完整引擎覆盖 UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置/绘图对象）。
- **完整 Pine**：`type` UDT（嵌套/别名/`.new()`/字段读写）；`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear 等；typed 用户函数（最后表达式返回、读改全局/对象）；`for i=a to b [by]`/`for x in arr`/`while`/break/continue/`switch`（表达式/语句）；`var` 持久（含对象/数组/table/块内 var）；历史 `[n]`（内置+顶层/动态）；三元/命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*、`str.tostring(…,format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、8 位 hex、size/position/label.style/line.style/text/shape/location/format 常量；`input.int/float/bool/string/color`（含 options/group 忽略）。
- **K 线绘图对象**：`label.new`（style_label_down/up/left/right、textcolor、tooltip、`.delete()/set_*`；color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））；`box.new`（bgcolor/border_color/border_width/text/对齐 + get/set/delete）；`line.new`（color/style/width + delete/set）；`table.new/cell/merge_cells`（四角定位/合并/对齐/背景/边框）；`plotshape`（上/下/三角/菱形/圆/方、offset）；`bgcolor`（逐 bar；多个调用合并）；`alertcondition` no-op。只输出未删除对象、按创建顺序；对象可跨 bar 修改。分层渲染：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（背景层；价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；右轴阈值标签在原生轴刻度之后、最新价/悬停标签之前绘制；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；回放按进度裁剪（预热 300 不显示、x≥0、plotshape/bgcolor 长度=可见根数），退出恢复；`_paint_error` 为空。
- **SMC Marks 实测**：`E:\\zhibiao\\SMC_Terminology_marks.pine`（31,085 B/570 行/31,082 字符；© kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine/kind=overlay/**formulas=[]**/inputs **53**（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`；运行 **420 bars 0.59s** → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；**600 bars 0.80s** → 41/6/17/1/2/600；全可视化 420 bars **0.65s** → 36/13/18/2（bg=420）/2。编辑器端到端（T23 真实 Qt）：校验通过（成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` → 真实绘制 SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal/bgcolor；`_paint_error` 为空；移除清缓存；回放无异常。
- **视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底**：① `label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）在锚点旁定位，文字加 **1px 自适应细描边**（亮字→深描边、暗字→浅描边；不是文本框/背景）；其它脚本显式不透明 label 颜色仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。② SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 `background/foreground` 两层：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；box 仅填充，低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）；box 文字移至前景层。③ **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（由 boxes y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；原生轴刻度之后、**最新价/悬停标签之前**；阈值间距 **≥18.5px** 自动避让，优先红/绿供需/溢价折价等彩色阈值、其次中性灰，最多 **10** 个；距最新价标签 **<20px** 跳过防遮；记录 `_pine_axis_tags`；回放随 boxes 同步裁剪/更新）。SMC 默认输入实测右轴出现红/绿/灰阈值（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签正常。**T23 16→21（新增 5 项：boxes 全无 border_color；labels color=na 无 pill + tables 保留；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配/≥2 彩色；阈值标签间距≥18px；避让最新价≥19px）；T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变；T14/T21/T22/T18 不受影响；截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新），不加入 48 图。**
- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**
- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。
- **边界**：仍不支持 `strategy()`、`request.*`/`request.security`、`import/export/library`、`method`、`matrix/map`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径支持；勿混用）；绘图仅 overlay 主图；plot 1–6 且标题唯一（完整路径不套旧 16 字符上限）；允许 0 plot 纯绘图；15s、bars≤20000、inputs≤200、name≤24；`pivothigh/pivotlow` 严格极值、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、UTC 时间等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；**自定义指标仅显示/研究，不参与策略/回测/下单**。
- **数字**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` **29**；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T22 10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**；`verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`；源码版启动/窗口/风控入口/数据加载已由 lead 验证；截图仅 lead 验证（`_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），不加入 docs；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（2026-12-28 最终重建（v5.2.1））。

### 1.2.3 v5.2 第 3 轮：参考默认 / ⚙ 指标设置 / 独立设置窗口 / K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

### 1.2.4 v5.2 第 8 轮：性能 120fps / 回放进度条 / K 线高度最小 10%

- **第 8 轮（性能/120fps + 回放日期轴可拖进度条 + K 线高度最小 10%；v5.2 已最终重建（2026-12-27 第 2 次））**：
  - **卡顿主因**：1518 根真实数据上 SMC 完整 Pine 评估 **2.09–2.3s/次**；实时行情约每 1.2s 最后一根 close/volume 变化 → 主线程同步评估每 1.2s 阻塞 2.3s；另 1500 根时 195 个离屏标签全部夹到左边缘（SMC 绘制 46–63ms；无 SMC 12ms）。
  - **完整 Pine 评估独立子进程**：新 `tradingflow/native/pine_worker.py`（`multiprocessing.get_context("spawn")`；sandbox NamedPipe `WinError 5` → **127.0.0.1 临时端口 TCP（pickle + 4 字节长度）**；父进程 QTimer 25ms 非阻塞轮询；`_eval_pine_full_job` 在子进程做 validate/normalize/输入/预设/Color Candles/评估；父进程只做轻量裁剪/缓存/绘制）；`main.py` 加 `multiprocessing.freeze_support()`；`chart.stop()` 关 worker；启动失败回退线程池。首次子进程+评估 **~2.4–3s**（后续 ~2.3s），期间 8ms 主线程定时器 **max gap 33.8ms / 中位 8.0ms**（独立探针 H.pump）；T25 `wait_until` 25ms 轮询下 **max 31.1ms / 中位 25.0ms**（旧阻塞 2.1–2.3s；线程方案 max 790–1063ms）；盘中 tick 主线程复跑 **40.2ms**（新 bar **42.1ms**；T25 断言 <250ms；SMC 后台 ~2.3s；validate/normalize 也已移入子进程）；新 bar 主线程 <300ms 后后台算完（~2.3s）。
  - **缓存/合帧**：每 spec token 保留最近 6 个数据快照；**已收盘 bar 签名**（last time/confirm/complete + hash(前 n−1 根)）未变时盘中 tick 不再评估 SMC；新 bar/收盘立即后台重算；同一未完成 bar 内最多每 **8s** 后台刷新（`PINE_LIVE_INTRABAR_REFRESH_S=8.0`）；`input_values`/颜色/表设置变更 token 立刻重算；旧回放/切换回来可复用缓存；结果带 data_key/closed_key，过期结果不应用（绝不引用未来）。
  - **回放评估行为（重要变更）**：**自动回放中不评估 SMC**（避免 stale/未来泄漏，让 1×/2×/4× 按 600/300/150ms 节奏流畅前进）；**暂停 / 手动单步 / 拖动进度条松手**后后台按当前进度重算 SMC；退出回放后后台重算恢复。**自动回放期间 SMC 暂不显示，暂停/停住后显示**（诚实边界；内置指标仍每步即时演算）；旧“每步同步重算 SMC/T23 回放”已改（T23 回放改暂停后等 SMC；T23 仍 23/23）。
  - **绘制 120fps**：离屏标签/箱线裁剪；halo 8 向+主字（9 次 drawText）→ **1px 投影+主字（2 次）**；缓存 QFont/QFontMetrics/horizontalAdvance/主题色板/`pine_harmonize_color` 结果；**底图缓存 + 悬停覆盖层**（`_base_cache_pixmap`/`_base_frame_key`；鼠标移动只重绘图例/十字/价格时间标签；非悬停状态变化才整图重建）。实测（1518 根+SMC）：底图缓存命中 **max 2.64ms（复跑；此前 2.5–3.7ms）**；悬停覆盖层 **约 160–195fps（复跑中位 5.16ms/平均 5.23ms ≈194fps；此前 6.0–6.4ms≈163fps）**（≥120fps；T25 断言底图 max <8.33ms、悬停中位 ≤8.33ms）；**全量底图重绘 20–28ms**（仅数据/布局变化时，约每 1.2s 一次；非 120fps 但无阻塞）；**不再出现 2s 级冻结**。
  - **回放日期轴可拖动进度条**：回放时 `_kline_layout` 给时间轴加 **20px 拖拽带**（`replay_bar_h=20`、`replay_scrub_rect`；`time_h=22/24+20`、`plot_bottom` 上移；时间刻度/悬停时间标签在条下方；不回放 `replay_bar_h=0` 恢复原样）。`_paint_replay_scrubber`：轨道（`border_light`）、已回放 accent、剩余浅 accent、圆拖柄（拖动时更大）、右侧 `N / total`。鼠标 press 命中（±4/±2px）→ `_begin_replay_scrub`：暂停自动回放、跳到对应根数、拖柄高亮；move 连续 `_apply_replay_visible(count)`（只重算内置指标；SMC 暂缓）；release → `_finish_replay_scrub`：停在当前进度（暂停）、后台重算 SMC；不触发平移（`_dragging` 不置位）；hover 光标 SizeHor；双击不触发 reset_view。公共 API **`set_replay_progress(count)`**（暂停、显示前 count 根、后台重算 SMC、返回是否变化）；`_replay_count_from_x`（lo=`_replay_min()`，hi=`total`）；`resume_replay` 后自动继续；退出回放移除进度条/恢复时间轴。T25 实测 press 25%→release 62% → **946/1519（±2）**、暂停、无平移；拖柄带 accent 像素；松开后当前进度 SMC labels>0 且 x≥0。
  - **K 线高度最小 10%**：`_price_zoom_bounds` 默认 `min_price_zoom=0.10`（原 0.35）；下限强制 0.10、上限 4.0 不变；**旧配置 0.35 自动迁移 0.10**（`_DEFAULT_UI` 0.10）；滚轮下压极限 `price_zoom=0.10`、HUD `K线高度连续缩放 · 10.0%`；T25 断言默认/旧配置/滚轮极限。
  - **文件/测试/计数**：新 `tradingflow/native/pine_worker.py`；改 `chart.py`/`pine_drawings.py`/`main.py`/`.tools/native/shell/test_shell.py`；**T25 18、T26 12/12**（10% bounds/迁移/HUD；子进程首次评估定时器无冻结；1518 根 195 labels/7 boxes/100 lines；盘中 tick <250ms 无 pending；120fps 底图/悬停帧；新 bar 后台 pending；回放条 20px/位置/像素；拖动 62%/暂停/不平移；拖动后 SMC；`set_replay_progress`；自动回放推进；退出移除/恢复）；**T24 19/19、T23 23/23、T14 33/33、T21 32/32**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**T1–T24 885、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=885+15；已确认 900/900，失败 0）**；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（上一轮最终复跑；T25 复跑以 lead/构建记录为准；`90 passed/13.39s` 保留）；chart 165、studio 381、**48 图**；截图 `_replay_scrubber.png`/`_replay_scrubber_window.png` 仅 lead，不加入 docs。
  - **打包状态**：v5.2.1（2026-12-28 最终重建；产品 1.0.0）（2026-12-27；TakyTokoya 签名版）；`release/RELEASE_NOTES-1.0.0.md` 已更新为 v5.2 最终重建说明；**最终产物文件名/大小/SHA256 以 `release/SHA256SUMS.txt`、`TakyTokoya-RELEASE-SIGNATURE.json`（更正：`TakyTokoya-RELEASE-SIGNATURE.json`）与签名后的实际文件为准；旧 v5.1d 哈希作废；不写旧值/未定值**。

### 1.2.5 v5.2 第 9 轮：每次下单仓位 / 最大可用仓位% / API 订单模式

- **第 9 轮（v5.2；已并入 v5.2.1）：每次下单仓位 / 最大可用仓位% / API 订单模式**：
  - **根因**：自动开仓手数原只读 `live.strategy.signal_order_lots`（无 UI、风控页无仓位设置）；自动交易订单类型硬编码 market；无“最大可用仓位百分比”上限。
  - **风控页新增「每次下单仓位与订单模式」区**（8 项；总 **22 项 = 17 图形滑块 + 17 数值输入 + 3 开关 + 2 枚举下拉**，原 14 项）：`order_size_mode`（4 种：固定手数 / 固定名义 USDT / 可用保证金% / 账户权益%，默认 `lots`）、`order_size_lots`（0.001–1,000,000，默认 1.0）、`order_size_notional`（1–1,000,000 USDT，默认 100）、`order_size_available_pct`（0.1–100%，默认 10）、`order_size_equity_pct`（0.1–100%，默认 10）、`max_available_position_pct`（1–100%，默认 100，带 50/100% 标记）、`auto_order_type`（`market` 市价 / `limit` 限价带滑点保护，默认 market）、`auto_limit_offset_pct`（0.01–5%，默认 0.05%）；下拉联动只启用当前模式数值项；仅 limit 启用偏移项；风控页变长可滚动。
  - **max_available_position_pct 语义**：**本单名义 ≤ 可用资金 × 该标的该方向杠杆 × 此百分比**（**每笔开仓**上限；不是“已有+本单”——后者由 `max_position_notional` 管、continue 生效）；**所有开仓**（手动+自动、市价+限价、net+long_short hedge 两腿逐笔）在 `RiskManager.check_order` 强制校验；超限新错误码 **`RISK_POSITION_PCT`**（details 含 limit/available/leverage/cap_notional/position_notional）；reduce_only 豁免；放在保证金校验之后（`RISK_INSUFFICIENT_MARGIN` 仍优先）；**自动开仓超限自动缩量、手动超限拒单**；`snapshot.risk.limits` 暴露新字段。
  - **自动订单类型**：market / limit（带滑点保护）；自动限价开仓价=**开多 标记价×(1+偏移%)、开空 标记价×(1−偏移%)**（买价略高/卖价略低争取立即成交并封顶滑点）；**自动平仓、策略出场、止损止盈始终市价**；偏移必须 ≤ `max_price_deviation_pct`，否则保存拒绝（“自动限价滑点保护…不能大于限价偏离上限…”）；自动限价未成交则无持仓、不追单。
  - **锁定/持久化/兼容**：均为风控参数（`risk.json` 持久化、受锁定保护；**release 当前 `locked=true` → 先在风控页「解除锁定」并确认后才能修改**；未改用户锁定状态）；解锁后保存即热更新 `RiskManager`/`LiveEngine`；旧 `risk.json` 无新字段 → 默认 lots + 手数回显旧 `live.strategy.signal_order_lots` 实际值；旧配置无 `order_size_lots` 时自动开仓回退 `signal_order_lots`；风控页保存「每次下单手数」同步写回旧 `signal_order_lots`（旧兼容保留）。
  - **API 下单模式口径（诚实）**：市价+限价两种订单类型均接入自动交易（手动原有市价/限价不变）；`net`/`long_short` 持仓模式均自动识别并支持（T26 实测 net/Paper；pytest 覆盖 hedge 两腿/已有持仓/最大持仓 room）；**保证金模式仍仅 cross（全仓），isolated（逐仓）未启用；无 post_only/IOC/FOK**（适配器/风控仅支持 market/limit）；用户“使用 API 提供的所有下单模式”=市价/限价 + net/long_short + 4 种每次下单仓位模式。
  - **自动交易确认框**：显示「每次下单仓位（固定手数 x 手/次｜固定名义 x USDT/次｜可用保证金 x%/次｜账户权益 x%/次；自动订单 市价/限价（滑点保护 x%）；最大可用仓位 x%）」「最大可用仓位 x%（可用资金×杠杆）」「自动交易订单类型」；原“信号手数”行换为“每次下单仓位”。
  - **文件/测试**：`risk/schema.py`（4 模式/2 订单类型/`compute_auto_order_lots`/`describe_order_sizing`/枚举校验）、`risk/manager.py`（新上限/`RISK_POSITION_PCT`）、`live/engine.py`（按模式算手数、限价保护价、平仓市价）、`services/controller.py`（跨字段校验、回显/同步旧 signal_order_lots）、`native/dialogs.py`；新 **`tests/test_order_sizing.py` 8 项**（4 模式/旧回退/上限公式；最大可用仓位 5% 与 max_position 联动；schema 枚举/默认/describe；`RISK_POSITION_PCT` market/limit 按限价/边界等号/reduce_only 豁免/热更新/保证金优先级；Engine 4 模式；自动市价+限价开仓价格与平仓市价；hedge max position room + gross risk）；**T26 12/12**（风控页 8 新项/4 仓位模式+2 订单类型选项、默认值、联动、非法偏移不写盘、保存+热更新、signal_order_lots 同步、snapshot.limits、AutoTradeDialog 文案；Paper 自动交易实测：可用保证金 2% + 限价 0.1% → 14.61 手/0.1461 BTC 限价单成交；最大可用仓位 1% 把 1000 手自动缩到 7.32 手（市价 & 限价均生效，限价=标记×1.001））；**T21 32/32**（22 项/17 滑块/17 spin/3 开关/2 枚举；锁定含下拉禁用）、**T4 29/29**；`test_risk.py`+`test_hedge_engine.py`+`test_leverage_sync.py` 75 passed；**T1–T26 915/915（失败 0，已确认）**；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**；48 图；新截图 `_v52_risk_sizing_unlocked.png` 仅 lead，不加入 docs。
  - **打包状态**：**2026-12-28 最终重建（v5.2.1）（第 9 轮）**，覆盖当天第 1 次 v5.2 构建；第 1 次产物/哈希/字节全部作废；`release/RELEASE_NOTES-1.0.0.md` 已更新；最终文件名/大小/SHA256 以本次 `release/SHA256SUMS.txt` 与签名清单为准。

### 1.2.6 v5.2.1：性能 / 画质 / CSV 缓存 + GPU 尝试

- **v5.2.1 / 第 10 轮：性能 / 画质 / CSV 缓存 + GPU 尝试（2026-12-28 最终重建；产品 1.0.0；覆盖 2026-12-27 的 v5.2 第 1/2 次构建，旧哈希/大小/字节全部作废）**：
  - **根因（实测）**：① `15m.json` **13.77MB / 246,654 bars**；旧 live 每 1.2s 解析整 JSON（~389–1.9s）+ merge + `json.dumps`（~490ms）+ 重写 13.7MB → 旧 refresh **4.58s / 峰值 266MB**（占 GIL/磁盘）；live 路径 `min(limit,1000)` 把 `history_bars=1500` 静默截成 1000（旧 bug）。② 移动 K 线每个 mouse move 都底图失效全量重绘（DPR1 拖拽 avg 29.4ms/max 34.1ms）；live tick 在拖动中主线程 normalize+重算（35–42ms）+全绘；全历史 `_get_locked_range` 每次全扫 246k（44–60ms/次，hover 100–180ms/帧）。③ 桌面 DPR=1.25 时旧 `QPixmap(930×385)` DPR=1 被放大 1.25×→文字/线条发虚、锯齿。④ 每次数据变化算全部 12 个副图（用户只显示 ATR）；base key 含 `server_time_ms` 等易变字段；回放中仍轮询 live；旧 bug（closed_only 少 1 根、空洞/假完整、hot/全量脱节、TTL、prune、all-mode 可超 max_bars）。
  - **画质**：**DPR 物理像素底图** `QPixmap(ceil(w*dpr), ceil(h*dpr))` + `setDevicePixelRatio(dpr)` + `CompositionMode_Source` 1:1 blit；缓存校验含 dpr；DPR 变化/跨屏/尺寸自动重建；DPR1.25 cache **1163×482**（不再 1× 放大）；边缘能量 18.00→18.58；hover overlay 仍逻辑坐标对齐。
  - **拖动/流畅**：**拖拽快预览**（`_begin_drag_preview_base`/`_paint_drag_preview`）：拖动中静态区保留旧底图，price/vol/sub/osc 按 `(Δright_offset×spacing, Δprice_shift_px)` 平移 blit、暴露边条铺底色、不做 Pine/刻度重算；松手立即全量高质量重建；极端/不兼容回退全量。**DPR1.25/1518 bars/真实鼠标事件**：SMC off 拖拽 avg **2.06ms**/P95 2.97/max 3.12（≈486fps）；SMC on **3.24**/3.88/4.01（≈308fps）；松手全量 20.23/27.06ms；full paint 17.28/24.39ms；base hit 1.31/2.05ms；hover avg 4.00/4.53ms、median 3.95/4.53ms（**旧 DPR1 拖拽 29.4ms/full 20.8–22.8ms/hover 5ms**）。**拖拽/回放挂起 live**（拖拽中只记最新 pending payload/seq，`_finish_drag` `_force=True` 应用；`_on_kline_tick` 在 dragging/scrub/replay_active 跳过）；**指标懒计算**（只算当前 `_sub_indicator()`+主图；`_LazySubMap`；`indicator_snapshot` 懒补齐 12 种仍正确）；tick **4.14ms avg/4.20 max**（旧 35–38；SMC on 3.94–4.39ms 旧 42）；snapshot 首次 28.24ms/缓存 0.05ms；**全历史 O(n)**：`bisect_left(_bar_times)` 尾切片 246k **0.0037ms avg/0.0085 max**（旧 60.1ms），`_kline_view` 0.019ms；246k 缓存命中 hover `grab()` 2.9ms、full paint 10.3ms；base key 去 `server_time_ms`/HUD；`_exit_replay` 清 scrub 标志、回放停轮询、`_drag_to` 复用 layout；`_paint_bgcolor` 全 None 提前 return/先裁剪；`_clamp_view` 优化。
  - **GPU 尝试（诚实）**：实现 **QOpenGLWidget + QPainter** 路径，环境变量 **`TRADINGFLOW_CHART_GPU=1`** 开启（默认 0/未设=优化后 raster；无 `ui.chart` 开关；导入/绘制失败自动回退不崩）；本机 AMD Radeon OpenGL 4.6 实测 **GPU 反而更慢**（full 21.7–27.7ms、base hit 5.35–7.21ms、hover median 7.97–11.22ms、drag 8.59–12.87ms；raster 17.28/1.31/3.95/2.06）→ **默认 raster**，GPU 仅保留 opt-in 实验；未做 GL 直绘/纹理缓存；清晰度/尺寸正确。
  - **CSV 缓存 + 本地优先增量**：主格式 `<tf>.csv`（`time,open,high,low,close,volume`）+ 小 `.meta.json` + `.meta.bak.json`；原子写；旧 JSON **首次懒迁移**（~2.3–2.5s 一次性；成功后删除旧 JSON，避免 2× 磁盘；CSV 损坏只在 legacy 不比损坏 CSV 新时才回退，否则不覆盖→None→网络重拉；meta 丢/坏从 bak 恢复/按 count 推断 hc）。**尾部读取 `load_tail`**（seek/分块只解析最后 N 行）；live 用**热尾缓存 `<tf>.live.csv`**（~1564 行/86.8KB，≤5000，limit+64）——刷新只写小热文件、**绝不重写 246k 全量**；全量仅每 64 新 bar 或 300s 有新增才后台 flush（~0.6s daemon；live 不等）。**live 本地优先**：hot→全量 tail seed→冷启动；立即返回本地缓存、后台单飞/节流 1.0s 只 `get_klines(gap+2)` 增量；网络慢/失败仍用本地；下一轮拿更新；**去掉 1000 截断**（1500/2000 原样；热缓存 ≤5000；>5000 回退全量）；all-history/backtest 读前 `merge_live_into_full`、hot 定期 flush、DS fresh 尾读。**旧 bug 修复**：>1000 根 gap 分块填洞并校验衔接（不衔接非 all 标 `history_complete=False`；all 重新完整补齐；不再假完整/空洞）；`closed_only` 少 1 根（limit+1 补拉；DS fresh tail +2）；prune 按 `(parent,tf)` 组整体淘汰（csv/meta/bak/live/旧 json 同组）；`read_klines_cached` 尊重 `max_bars`；`_load_klines` TTL=1.5s 且 payload 完成时取 cached_at、live 内存用 ok_seq 令牌失效；`okx_source` 非 all/无 end_time/fresh 走 `load_tail`。
  - **实测（TEMP 拷贝 246k；用户 release 未写）**：CSV 全量 load **563–590ms**（旧 JSON 1.17–1.9s）；save 620–636ms（旧 2.2s）；旧 JSON 首次迁移 2.3–2.5s；tail 1500=4.6–5.1ms、2000=6.3ms、5000=14.5ms；live load(1564)=4.3ms、save=12.7ms；热文件 **86.8KB**（原 13.77MB）；live 本地优先 1500：tail seed 29.1ms/hot 7.7ms/内存 TTL 0.0ms；后台只 `get_klines(2)`；DS `get_historical(1500)` 冷 26.5ms/fresh 尾读 5.7ms（旧全量 ~530ms）；**旧 live refresh 4.58s/峰值 266MB → 新 hot 刷新 ~15.4ms**。
  - **版本/关于**：`RELEASE_NAME="v5.2.1"`；关于页显示“版本 1.0.0（发行迭代 v5.2.1）”+“发行迭代 v5.2.1”；产品版本仍 **1.0.0**，artifact 文件名仍 `TradingFlow-1.0.0-*` / Setup 1.0.0。
  - **测试/计数**：缓存测试 `test_klines_cache.py` **20** + `test_kline_cache_integration.py` **24** = **44**；`test_backtest_local_range`/`test_backtest_live_sync` 适配 CSV/live；`test_order_sizing.py` 8 已含；**pytest 预期 586 passed**（上轮 558/102.64s；lead 全量复跑中，构建时 build_all 再复跑以 `build/pytest.log` 为准）；**T25 增 3 项→18**（指标懒计算 tick<30ms+snapshot 全字段、DPR 物理尺寸/DPR、拖拽每帧 avg<16ms/max<35ms）；T26 12；**T1–T26 预期 915 = T1–T24 885 + T25 18 + T26 12**（全量回归中）；T25 在 **QT_SCALE_FACTOR=1.25** 下单独 **18/18**；T14/T21/T23/T25/T26 DPR1.25 通过；T4 29、T21 32；旧 v5_replay_checks 145/153（旧脚本未适配，非门禁）。证据仅 lead：`_v521_blur_before_chart_dpr.png`、`_v521_crisp_after_chart_dpr.png`、`_v521_crisp_after_pair.png`、`_v521_perf_raster_final.log` 等，不加入 48 图。
  - **本地缓存离线兜底（lead 首次打包后实测发现；v5.2.1 健壮性修复，计数不变 pytest 586 / T1–T26 915）**：用户当前 `exchanges=okx/demo`、OKX 网络/代理超时 → 实盘引擎启动失败（`engine=None`）；旧 `_load_klines` 直接报“K线加载失败：实盘引擎未运行…”，即使本地有 246k 完整缓存也不给看图。现 controller 新增 `_offline_cached_klines`：**实盘引擎不可用或 OKX 网络请求失败/超时，但本地有缓存 → K 线从本地缓存直接出图**（source=`okx_cache`，显示名 **“OKX 本地缓存（离线）”**；`_load_klines` 离线兜底；日志 `market`：“实盘引擎不可用/网络失败，使用本地 K 线缓存：…”）；**仍保留 OHLC/挂单/交易按钮禁用与错误提示，不伪造账户/不自动交易；不阻塞、零网络**；**无本地缓存时才按旧逻辑报错**。实测（source app，复制用户数据，OKX demo 网络超时）：启动后 `15m.json` 自动迁移为 **15m.csv 13,278,719B（12.66MB）+15m.meta.json/.bak.json +15m.live.csv 86,795B + live meta**，旧 `15m.json` 已删；`market-20261228.jsonl` 连续记录 `offline_cache=true`；图表不再整页失败（使用本地缓存）；后台重复约每 **2.4s**。仅只读显示兜底，不改变账户/交易/风控/回测语义。
  - **状态/边界**：**v5.2.1（2026-12-28 最终重建）**；用户 release 数据未写（lead 备份/恢复；首次启动懒迁移其 15m JSON 后删旧文件）；release `risk.json` 仍 `locked=true`、SMC 默认关闭（用户原样）；GPU 默认关闭；48 图不变；最终哈希/大小/字节以本次 `release/SHA256SUMS.txt` 与签名清单为准。

### 1.3 JSON 公式指标（不写 Pine 的轻量选择）

`Pine / JSON 编辑器` → 模式 `JSON 公式`（或 `从文件导入…` 选 `.json`）：

```json
{
  "name": "EMA 双线差（JSON）",
  "kind": "oscillator",
  "description": "EMA9 − EMA21 差值，副图显示。",
  "formulas": [
    {"name": "EMA9", "expr": "ema(close, 9)"},
    {"name": "EMA21", "expr": "ema(close, 21)"},
    {"name": "DIFF", "expr": "ema(close, 9)-ema(close, 21)"}
  ]
}
```

- `kind`：`overlay`（主图叠加）或 `oscillator`（副图）；`formulas` **1–3 条**，每条 `name` 1–12 字且唯一，`expr` ≤300 字；`name` ≤24 字、`description` ≤500 字。
- 文件导入支持 `.pine` / `.json`；JSON 支持**单个指标对象**或 `{"indicators":[...]}` **批量**（逐条校验，可勾选“批量 JSON 校验通过后自动加入”）。
- 同一个 DSL 支持 `hl2/hlc3/ohlc4`、`community(...)` 与单个比较（见 §3）；例：`{"name":"站上MA20","kind":"oscillator","formulas":[{"name":"站上MA20","expr":"close > ma(close,20)"}]}` → 输出 1.0/0.0。

### 1.4 AI 生成指标（需在 `设置 → 智能体 API` 配 Key）

1. `指标设置` → `✨ 自定义指标中心…` → `AI 生成 / 已添加` Tab。
2. 描述 4–500 字（可点示例填入），名称可选（≤24 字），**输出格式**：`自动` / `Pine Script v6` / `JSON 公式`。
3. `AI 生成` → 后端校验（`validate_custom_indicator`）→ 首次失败带错误反馈**修复 1 次** → 预览（名称/引擎/耗时/线名）→ `添加到图表`（`source:"ai"`、自动 id）。
4. 未配置 Key：`本地演示生成（非 AI）` 与本地示例（EMA9/偏离度%/RSI14/SuperTrend Pine）仍可用，且明确标注非 AI。**AI 结果不自动保存、不自动回测，必须人工复核。**

---

## 2. 5 分钟做一个“参与回测的因子”

### 2.1 最快路径：`因子定义` → `＋ 公式因子`（v5.1）

1. 打开因子工坊（`G`）→ `因子定义` Tab → 标题栏 **`＋ 公式因子`**（`addFormulaFactorBtn`）→ 直接进入 `因子公式` 页的**空表单**。
2. 填 **名称**（≤40 字）/ **分类**（≤20，如 `趋势`）/ **说明**（≤300，可空）/ **公式**（≤300 字符；可换行，保存时自动合并单行）。
3. 点 `校验`：通过后点 `预览` → 迷你折线（最近 ≤80 点）+ 最新/区间/有效点/数据源；预览用**当前标的/周期、300 根**（真实 OKX 行情；无行情时回退合成样例并明确标注）。可先看 `数据源：真实行情 · OKX`。
4. 点 **`保存并添加为因子`**：校验 → 保存到因子公式库 → 作为 `kind:"formula"` 因子加入当前方案（保留名称/说明）→ 自动保存方案 → 自动返回 `因子定义` 页（tab 0）。
5. 到 `信号逻辑` 给这个因子加条件（如 `上穿` / `>` 阈值）→ `保存并回测`。也可以在 `因子定义` 看到新因子卡片；`图形化关联` 里它同样可用。

**卡片区（点击插入光标处）**：
- **8 张 K 线原始数据**：`open`、`high`、`low`、`close`、`volume`、`hl2`（(H+L)/2）、`hlc3`（(H+L+C)/3）、`ohlc4`（(O+H+L+C)/4）；
- **12 个运算符卡**：`+ - * / ( ) > < >= <= == !=`；
- **11 个函数模板**：`ma`、`ema`、`rsi`、`atr`、`std`、`highest`、`lowest`、`ref`、`abs`、`max`、`min`；
- **社区指标卡**：社区库 23 条（SuperTrend 置顶）；点击插入 `community("id","第一输出",默认 inputs…)`。

> `因子公式` 页已是 v5.1 大修：左侧方案库 ↔ 编辑区、编辑区 ↔ 公式库的 **QSplitter 可拖**；名称/分类/说明拆两行；函数卡片 6 列网格；社区 SuperTrend 置顶；右上仍可 `刷新`、`保存方案`、`保存并回测`。

### 2.2 从 `＋ 添加因子` / `编辑因子` 弹窗进入（联动路径）

1. `因子定义` → `＋ 添加因子`（或选中已有因子点 `编辑因子`）。
2. 因子类型选 **`自定义公式（DSL）· 可 AI 生成`**：弹窗内也有 **8 个 K 线原始数据按钮**、**社区指标下拉**（24 项：占位 + 23 条，选中即插入 community 模板）、`从公式库载入…`、**`保存到公式库`**、**`在因子公式页中打开…`**。
3. 点 **`在因子公式页中打开…`**：弹窗关闭，把**名称/公式/说明**带入 `因子公式` 页（可用完整 K 线卡片/函数/社区卡片/真实预览/公式库）。此时主按钮是 **`保存并添加为因子`**（若从 `编辑因子` 带入，则变 **`更新当前因子`**，保留原 id / 启用状态 / 信号引用）。
4. 校验/预览后点 `保存并添加为因子`（或 `更新当前因子`）→ 自动保存公式库/方案并返回 `因子定义`（tab 0）。真实联调已验证：弹窗→公式页→预填→保存并添加→因子 4→5、`validate_scheme=True`。
5. 也可只点 `保存到公式库`（只存库、不加入方案）；`在因子公式页中打开…` 本身**不落盘**；`取消`/关闭不保存。

> 编辑已有因子：`更新当前因子` 会更新当前方案中的该因子（保留 id/启用状态/引用）；若只想改公式库，用 `保存到公式库` 或右侧库卡片的 `载入/复制/删除`。

### 2.3 `＋ 添加因子` 指标因子（不写公式，用内置指标）

1. `因子定义` → `＋ 添加因子` → 因子类型选内置指标（**43 个**，如 `EMA`、`RSI`、`ATR`、`SuperTrend 趋势线`、`ADX`、`Keltner`、`Ichimoku` 等）→ 填名称/参数（默认值按指标 schema）。
2. `确定` 后因子加入方案草稿；点 `保存方案`（或 `保存并回测`）。指标因子的计算由内置引擎完成，参与信号/回测/风控；与图表“指标设置”的显示参数互不影响。

### 2.4 写信号条件

- `信号逻辑` Tab：选 `ALL`（全部满足）或 `ANY`（任一满足）；每行选 `左因子` + `操作符`（上穿/下穿/>/>=/</<= 等）+ `右值/右因子`；保存/回测前会校验。
- `图形化关联` Tab：点击因子卡片多选（带序号）→ 在已选卡片右键 `设置因子关联`：恰好 2 个→6 种比较；≥2 个→AND/OR 组；追加当前信号根，可改阈值/撤销。
- 例：因子 `SuperTrend 趋势`（`community("supertrend_atr","SuperTrend",10,3)`）→ 条件 `上穿` 或 `> close`？注意右值只能是数值/因子；若想“价格站上 SuperTrend”，可另建因子 `close` 或直接用公式 `(close > community(...)) * (close - open) / close * 100` 做比较因子。
- 公式本身也能写单个比较（1.0/0.0），适合做“布尔因子”；但 **AND/OR、上穿/下穿仍应在信号逻辑/图形化关联里表达**。

### 2.5 回测

- `因子工坊` 底部 `保存并回测`（或 `保存方案` → `回测报告` → `运行回测`）。
- 顶部/报告选 `回测范围`：预设、`自定义 K 线数量`（50–16000）或 **`自定义时间区间`**（开始/结束时间）；先 `下载/同步数据`（本地缓存状态 `本地数据：…`）再运行；回测只使用**已收盘 K 线**（自动剔除最新未完成 bar）。
- 看指标卡（12 张，含年化/多仓/空仓）、权益曲线、交易明细；`AI 分析` 可选（需配置智能体 API）。**回测/Paper 不等于真实资金结果**。

---

## 3. 可复制公式速查

```text
close > ma(close, 20)
(close > community("supertrend_atr", "SuperTrend", 10, 3)) * (close - open) / close * 100
community("supertrend_atr", "SuperTrend", 10, 3) - close
(ema(close, 9) - ema(close, 21)) / close * 100
```

- 第 1 条：单个比较 → 1.0/0.0；收盘在 MA20 上方为 1，下方为 0；前 19 根（MA warmup）为 `None`。
- 第 2 条：先判断价格在 SuperTrend 上方（1/0），再乘以“实体涨幅%”；前 9 根（SuperTrend warmup）整段为 `None`；可作为副图“多头动能”因子。
- 第 3 条：SuperTrend 与收盘的差值（方向/偏离）；前 9 根 None。
- 第 4 条：EMA9 与 EMA21 差值占收盘的百分比（趋势动能）；全段有值。

更多可复制示例：

```text
community("supertrend_direction", "趋势", 10, 3)                // 1=上升、-1=下降；warmup=-1；与 Pine dir 符号相反
community("adx_dmi", "ADX", 14)                                 // 趋势强度 0–100
community("rsi_momentum", "RSI动量")                            // RSI(14)-50
community("bollinger_bandwidth", "带宽")                        // JSON 条目：无 inputs，不能传参数
(ema(close, 9) - ema(close, 21)) / close * 100                  // 均线动能%
close > community("supertrend_atr", "SuperTrend", 10, 3)        // 价格在 SuperTrend 上方（1/0）
```

> 比较返回 `1.0/0.0`；**任一操作数缺失（warmup/None）→ 整根 None**（不会变成 0）。`and/or/not`、链式 `a > b > c`、三元 `cond ? a : b`、`not(...)` 均不支持；需多条条件请写多个公式/因子或用信号逻辑。

---

## 4. 公式语法与语义表

### 4.1 变量、函数、周期

| 类别 | 可用项 | 说明 |
|---|---|---|
| 变量 | `open`, `high`, `low`, `close`, `volume`, `hl2`, `hlc3`, `ohlc4` | `hl2=(H+L)/2`、`hlc3=(H+L+C)/3`、`ohlc4=(O+H+L+C)/4`；Pine 内置同样可用 |
| 函数 | `ma(x,n)`, `ema(x,n)`, `rsi(x,n)`（或 `rsi(n)`）, `atr(n)`, `std(x,n)`, `highest(x,n)`, `lowest(x,n)`, `ref(x,n)`, `abs(x)`, `max(a,b)`, `min(a,b)` | 共 11 个；`ref(x,n)` 向前 n 根（历史引用，n=0 当前） |
| 周期 | 整数常量：`ma/ema/std/highest/lowest` 1–500；`rsi` 2–500；`atr` 1–500；`ref` 0–500 | 不能写 `close`、`2.5`、`2+3` 作为周期 |
| 社区 | `community("id","output"?,args...)` | 23 条均可；args 见 §4.3 |

### 4.2 运算符与比较

| 类别 | 支持 | 结果/说明 |
|---|---|---|
| 算术 | `+ - * / %`、一元 `+ -`、括号、数字 | `/` 或 `%` 右 0 → None；非有限 → None |
| 比较 | **单个** `> >= < <= == !=` | **1.0 / 0.0**；任一侧 None → None；比较可参与算术/嵌套，如 `(close > open) * 10` |
| 逻辑/链式/三元 | `and`, `or`, `not`、`a > b > c`、`cond ? a : b` | **不支持**（验证期报错）；AND/OR 与上穿/下穿请用信号逻辑/图形化关联 |
| 其它 | 属性、下标、字符串、关键字参数、赋值、注释、`**`、`//` | 不支持；历史用 `ref(x,n)`，不是 `close[n]` |
| 长度 | 公式 ≤ **300 字符**；因子名 ≤ **40 字**；公式库 name≤40、desc≤300、category≤20 | 因子公式卡/编辑器会提示 |

### 4.3 `community(...)` 参数与输出

```text
community("id")                              // 默认输出 + 默认 inputs
community("id", "output")                    // 指定输出
community("id", "output", arg1, arg2, …)     // 按 inputs 顺序覆盖
community("supertrend_atr", 10, 3)           // 省略 output → 第一输出 SuperTrend
```

- **id**：见社区库 23 条（`supertrend_atr`、`supertrend_direction`、`ichimoku_cloud`、`adx_dmi`、`parabolic_sar`、`keltner_channels`、`donchian_channels`、`chandelier_exit`、`ttm_squeeze`、`vwap_bands`、`hull_ma`、`stoch_rsi`、`trix`、`aroon`、`elder_ray`、`qqe`；JSON：`dual_ema_overlay`、`ema_spread`、`rsi_momentum`、`bollinger_bandwidth`、`atr_percent`、`price_volume_momentum`、`macd_histogram`）。
- **output** 必须是 plot title / formula name（区分大小写/空格）：如 `SuperTrend`、`趋势`、`ADX`、`+DI`、`-DI`、`转换线`、`上轨`、`RSI动量`；省略 output → 取第一输出。
- **args**：只允许**数字字面量**（int/float/一元负号）；按条目 `inputs` 顺序；**可少不可多**（少→用默认值）；`int` 必须整数且在 `min..max`；`float` 在范围；变量/表达式/字符串/布尔 → 校验报错；运行期异常/数据不足 → 该式全 None。
- **参数顺序注意**：`community("supertrend_atr","SuperTrend",10,3)` = **atrLen=10, mult=3**；而 `ta.supertrend(3.0, 10)` = **factor=3.0, atrPeriod=10**（相反）。
- **无 inputs 的 7 条 JSON**：`dual_ema_overlay`、`ema_spread`、`rsi_momentum`、`bollinger_bandwidth`、`atr_percent`、`price_volume_momentum`、`macd_histogram` — 不能传 args（传了报错）。
- **SuperTrend 方向**：`supertrend_direction` 输出 `趋势`（1=上升、-1=下降，warmup=-1）；Pine `ta.supertrend` 的 `dir`（-1=上升、+1=下降，warmup=na）与其有效区符号相反；`st` 与社区 `supertrend_atr` 逐值一致。

### 4.4 因子公式库（`data/factor_library/formulas.json`）

- 与旧因子库 `factors.json` **独立**、与方案独立；保存公式库 ≠ 加入方案；`保存并添加为因子`/`加入当前方案` 才会成为因子并保存方案；删库不影响已加入方案因子；两库不自动同步。
- 字段：`id`（2–32 位 `^[a-z][a-z0-9_]{1,31}$`；缺省 `fl_<slug>`/hash，冲突 `_2…`）、`name`≤40、`formula`≤300（保存时严格校验+600 根合成探针至少 1 有效值）、`description`≤300、`category`≤20、`tags`≤20 个×≤32 字、`source` 默认 manual；**最多 200 条**；最近更新在前；原子写；损坏文件保留原件并备份 `formulas.json.corrupt-<ms>`。
- 卡片：`载入`、`加入当前方案`（原路径；自动保存方案）、`复制`、`删除`（仅删库）。

---

## 5. 常见错误与排查（10 条）

| 现象 / 报错 | 原因与处理 |
|---|---|
| Pine 报 `元组解构需要 2 个变量` 或 `不支持的表达式起始符号 '['` | 写了 `[st]` / `[a,b,c]` / 旧版写法；必须 `[st, dir] = ta.supertrend(factor, atrPeriod)`（v5.1）。`var [..]`、`[st,1]`、`[st,st]`、`[a,b]=close` 也不支持 |
| `x = ta.supertrend(3.0, 10)` 后 `plot(x)` 全 None | 单变量接收得到的是元组不是 series；必须解构为 `st/dir` 再用 |
| 把 `direction=+1` 当多头 / `community("supertrend_direction")` 方向反了 | Pine `dir=-1` 才是上升；社区 `趋势` 输出 1=上升、-1=下降（符号相反）；/`supertrend_atr` 与 `ta.supertrend` 参数顺序也相反 |
| Pine `plot 的 color 仅支持 color.* 常量或 #RGB/#RRGGBB 字符串` | 不支持 `color=cond ? color.green : color.red` 动态色（也不支持 offset）；用固定颜色或两个 plot（上/下趋势） |
| 公式报「比较仅支持单个运算符」「BoolOp」「不支持的一元运算符」 | 只支持**单个** `> >= < <= == !=`（1/0，None 传播）；`a>b>c`、`and/or/not`、`not(...)`、三元都不支持 → 拆公式/因子或用信号逻辑 |
| 比较/公式结果一片 `None` | warmup 不足：MA(20) 前 19 根、SuperTrend 前 9 根（atrPeriod-1）、社区指标尚未就绪；这是 None 传播不是 0；请加载 ≥300 根或缩短 warmup |
| `community` 校验失败（未知 id/输出、参数过多、int 非整数/越界、传了变量或字符串） | 对照社区库 id + **输出名**；args 只能数字字面量、按 inputs 顺序、可少不可多；7 条 JSON 条目无 inputs 不能传参 |
| Pine 旧限制报 `代码过长` / `行数过多` / `变量过多` | **v5.2.1（2026-12-28 最终重建；产品 1.0.0）已解除代码字符上限并放宽结构上限**（原 20,000 字符/1,200 行/120 变量/600 语句/5,000 节点/40 嵌套/8 秒作废；现 15s、lines≤20,000、inputs≤200、vars≤5,000、statements≤20,000、nodes≤200,000、depth≤80）；超 15s 预算仍可能全 None |
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。
| 名称/长度超限（如 name 40、公式 300、公式库 200 条） | 因子名≤40；公式≤300；公式库 name≤40/desc≤300/category≤20/tags≤20×32/≤200 条；因子公式库提示 `FORMULA_LIBRARY_INVALID`/`LIMIT` |
| `保存到公式库` 成功但方案没变 / 加入方案后库里没有 | 两者独立：`保存到公式库` 仅存库；要成为因子用 `保存并添加为因子` 或右侧 `加入当前方案`；`更新当前因子` 会保留 id/启用/信号引用 |
| `FORMULA_LIBRARY_READ_FAILED`（公式库损坏） | 保留原件并备份 `formulas.json.corrupt-<ms>`；修复/删除损坏文件后重启新建空库；不要手改 `factors.json`。Pine/JSON 导入格式错也检查 UTF-8 与 `{"indicators":[...]}` |

---

## 6. 本地缓存 / 回测 local-first / 时间区间 / 仅已收盘 / 30 秒性能

- **缓存位置**：`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；TTL 默认 **30s** 内零网络；过期只拉近期 `gap+2` 根合并（新覆盖同 time、未收盘 bar 更新）；首次/更早范围走原分页/并行；全量后 `history_complete=true`；损坏/版本不符 warning 回退网络；原子写/单飞；单文件≤300000 根、总≤256MB。可删缓存重建；配置 `data_sources.klines_cache`（enabled/sync_interval_sec/max_bars/max_total_mb）。
- **回测本地优先**：`回测范围` 可选 **`自定义时间区间`**（直接改开始/结束时间会自动切到该模式）；点 **`下载/同步数据`** 补齐所需 K 线（`prepare_backtest_data`）→ 本地数据状态 `本地数据：…` → 运行（`data_mode:"local"` 只读本地，不发网络）；区间已收盘 **10–16000** 根校验；报告 `区间`=所选区间。
- **仅已收盘**：自动剔除最新未完成 K 线（`excluded_unfinished_bars`；`bars`=实际已收盘）；9000×4h 结果 `bars=9000`；结束时间可选现在/未来，但只算已收盘；UI/日志会提示。
- **性能（真实实测）**：缓存基准 4h 9000×2 冷 21.376s/热 0.100s；15m 16000×1 冷 22.740s/热 0.123s；1d all 冷 18.386s/热 0.027s。真实本地优先回测：`scheme_1196c9` 9000×4h×2 **冷 26.12s/热 1.40s**（58 笔、+8.7969%）；`mean_reversion` 16000×15m×1 **冷 27.19s/热 4.51s**（39 笔、-1.3809%）；**均 <30s**。
- **边界**：4 标的×16k 冷启动约 640 次分页，OKX 公共限速 20 次/2s → 最低约 **65s**，**首次下载不可能 <30s**；缓存命中后引擎约 12–15s、整次 <30s（mock/估算；真实 16k×4 热未单独实测）；首次下载受 OKX 限速，1d 冷数据等需等待；缓存只加速取数，不改变数据/策略/结果；TTL 内可能非最新，交易以交易所为准。缓存/区间不改变指标公式语义（warmup 仍按实际 bars 计算）。

---

## 7. 接下来读什么

- **完整规范**：[CUSTOM_INDICATORS_GUIDE.md](CUSTOM_INDICATORS_GUIDE.md)（完整 Pine v6/旧子集/官方 SuperTrend/JSON schema/社区 23 条/内置 43/AI/`community()`/公式页与公式库/错误排查/K 线缓存）。
- **界面操作与截图说明**：[04-ui-guide.md](04-ui-guide.md) · [images/README.md](images/README.md)（48 图；46/47/48 为 v5.1 新图）。
- **因子/指标/回测教程**：[06-add-factor.md](06-add-factor.md) · [05-add-exchange.md](05-add-exchange.md)（OKX 与数据源）· [07-packaging.md](07-packaging.md)（构建与验证）。
- **版本与签名**：[CHANGELOG.md](../CHANGELOG.md)（v1→v5.1、发行标识/自签名限制）· [README.md](../README.md) · [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)（风险提示）。
- **v5.1 验证数字（当时记录）**：pytest 515 passed/92.41s；native shell T1–T20 788/788（T20 35）；chart v7 165/165；studio v5.1 381/381；48 图；详见 `docs/07-packaging.md` §11.11 与 `release/RELEASE_NOTES-1.0.0.md`。

> 免责声明：本指引中的指标、公式、社区条目、AI 生成结果与回测数字均为**研究/教学参考**，不构成投资建议；自定义指标仅显示，不参与策略/回测/下单；因子公式/`community(...)` 参与策略/回测/风控，可能导致亏损；真实下单/资金流/set-leverage/安装卸载未验收；请自行样本外验证并阅读 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)。

**签名：TakyTokoya**
