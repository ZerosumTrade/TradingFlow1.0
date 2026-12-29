# TradingFlow 自定义指标与因子公式编写指引（V5.5；含 Pine strategy）

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 Pine 兼容边界见 §14（含第二轮源码解耦 §14.5）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；Pine capability/seq 与策略实验室边界见 §13。

> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；旧“最终重建/已发布”为历史基线，本轮对指标/公式的影响见 §2.14。

> 适用版本：TradingFlow TradingFlow 交易终端 **v5.1（已发布）/ v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）**（原生 Qt 桌面版）。
> 本文是 **自定义指标（图表显示）**、**因子公式（参与策略/回测）**、**社区指标库** 与 **因子公式库** 的统一编写规范；实际支持范围以 `tradingflow/indicators/pine_engine.py`、`custom_formula.py`、`community_library.json`、`tradingflow/factors/formula_library.py` 与内置 `builtin.py` 为准。
>
> **v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）**：**完整 Pine v6 支持 + K 线绘图对象（第 7 项）**：新增 `tradingflow/indicators/pine_full.py`（UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置与 `label.new`·`box.new`·`line.new`·`table.new/cell/merge_cells`·`plotshape`·`bgcolor` 等）与 `tradingflow/native/pine_drawings.py`（原生 K 线渲染）；`validate_pine` 对扩展脚本分派完整引擎（旧子集仍走旧解释器，`ta.supertrend`+元组/公式比较结果不变）。**SMC Marks**（`E:\zhibiao\SMC_Terminology_marks.pine`，31,085 B / 570 行 / 31,082 字符）现 **校验通过 0 错误**、可加入图表并原生绘制（420 bars 0.59s：labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；600 bars 0.80s：41/6/17/1/2/600；全可视化 420 bars 0.65s：36/13/18/2（bg=420）/2）；`normalize` → engine=pine/kind=overlay/formulas=[]/inputs 53（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`。**仍已最终重建（2026-12-27 第 2 次）**；pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（`test_pine_full.py` 29）；**T23 23/23、T24 19/19、T25 18、T26 12/12、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；chart 165、studio 381、**48 图不变**。详见 §2、§2.6–§2.9 与 CHANGELOG `v5.2.1（2026-12-28 最终重建；产品 1.0.0）`。
>
> **v5.1 增量**：① Pine 引擎支持 Pine 官方 **`ta.supertrend(factor, atrPeriod)` → `(supertrend, direction)`** 与**元组解构** `[st, dir] = ta.supertrend(...)`（§2.3.1/§2.5/§3）；② 公式 DSL 支持**单个比较运算** `> >= < <= == !=`（返回 `1.0/0.0`；任一侧 `None` → `None`；仍禁逻辑/链式/三元，§4.1/§9.1）；③ 因子公式页 v5.1 布局：左右分栏可拖动、名称/分类/说明拆行、函数卡片 6 列网格、社区 SuperTrend 卡片置顶（§9.1）；④ AI prompt 同步支持比较与 SuperTrend 官方写法（§7）。其余同 v5.0。
>
> **先分清三种东西**：
> 1. **图表自定义指标**（`ui.chart.custom_indicators`）——只用于**显示/研究参考**，不参与策略信号、因子引擎、回测或下单；
> 2. **因子 `kind:"formula"`**（写入方案 `factors`）——是**策略因子**，参与信号条件、回测、风控、图形化关联；支持 `community(...)` 调用社区指标；
> 3. **因子公式库**（`<data>/factor_library/formulas.json`）——可复用的公式收藏/草稿库，与因子库 `factors.json` **相互独立**；把公式库条目「加入当前方案」才会成为方案里的 formula 因子。
>
> 所有 K 线/指标计算均为本地确定计算（除 AI 生成/优化需你自配的 OpenAI 兼容服务外）；**不构成投资建议**。AI 生成、社区指标、用户公式均需自行审查、回测与样本外验证。

---

## 1. 概览：五条路径与入口

| 路径 | 使用位置 | 存储 | 是否参与策略/回测 | 说明 |
|---|---|---|---|---|
| 社区指标库（23 条） | 指标设置 → `🌐 社区指标库…`；自定义指标中心 → `社区指标库` Tab | 随包只读 `tradingflow/indicators/community_library.json` | 加入图表后仅显示；作为 `community(...)` 调用时，图表 JSON/因子公式可计算（因子公式才参与策略/回测） | 16 条 Pine v6 + 7 条 JSON；搜索/分类/代码预览/加入图表/复制代码 |
| Pine Script v6（完整支持 + 旧子集兼容） | 自定义指标中心 → `</> Pine / JSON 自定义…` → Pine / JSON 编辑器（引擎选 Pine） | 加入图表后写入 `config/ui.json` 的 `ui.chart.custom_indicators` | 图表显示不参与；`community(...)` 可调用社区条目（社区库仍为 23 条旧子集条目） | 完整 Pine v6 扩展解释器 `pine_full.py`（UDT/数组/用户函数/循环/switch/绘图对象）+ 旧子集引擎；见 §2 |
| JSON 指标文件 | 同上编辑器（引擎选 JSON）或 `从文件导入…` `.json` | 同上 | 同上 | 普通 JSON = `formulas`（formula 引擎）；也支持 Pine spec |
| AI 生成 | 自定义指标中心 → `AI 生成 / 已添加`；`设置 → 智能体 API` | 生成预览→`添加到图表` 后入 `ui.chart.custom_indicators` | 仅显示；不自动保存/不自动回测 | 输出 Pine v6 或 JSON；后端校验 + 失败修复 1 次；未配置 Key 有本地演示/示例（非 AI） |
| 因子公式编辑页 | 因子工坊 → **`因子公式`**（第 6 个 Tab） | 保存到 **`<data>/factor_library/formulas.json`**；加入方案后进入方案 `factors` | **参与**信号/回测/风控 | 原始数据/函数/社区卡片、校验、预览迷你折线、保存/载入/加入方案；见 §9 |

### 1.1 从哪里打开

- 主图工具条右上角 **`指标`**（或 `⚙ 指标`）→ **`指标设置`** 对话框 → **`自定义指标`** 区：
  - `✨ 自定义指标中心…`：完整对话框（`AI 生成 / 已添加`、`社区指标库`、`Pine / JSON 编辑器` 三个 Tab，打开时可指定起始 Tab）；
  - `🌐 社区指标库…`：直接打开社区库 Tab；
  - `</> Pine / JSON 自定义…`：直接打开编辑器 Tab。
- 帮助 → **自定义指标**（打开本指引）；编辑器内也有 `编写指引：docs/CUSTOM_INDICATORS_GUIDE.md` 链接。
- v5.0 图例/副图 header/缺省名/空态等通用文案统一为 **`自定义指标`**（不再用「AI 自定义/AI 指标」；Pine/社区/JSON 通用；spec 自带 name/plot 名保留）；AI 生成/本地演示/社区等来源仍由 `source` 字段、徽标与提示区分。
- 因子工坊（`G`）→ 顶部标签 **`因子定义` / `信号逻辑` / `JSON 源码` / `图形化关联` / `因子库` / `因子公式`**（v5.0 新增第 6 个 Tab）；v5.1 起方案库↔编辑区、编辑区↔公式库分栏可拖动调整，名称/分类/说明拆两行，函数卡片 6 列网格，社区 `SuperTrend` 卡片置顶（§9.1）。

### 1.2 文件与字段清单（开发/排错用）

| 文件 | 作用 |
|---|---|
| `tradingflow/indicators/pine_engine.py` | Pine v6 入口/分派（`validate_pine`、`normalize_pine_indicator`、`evaluate_pine_indicator`、`evaluate_pine_artifacts`、`is_extended_pine`）；旧子集解释器；扩展脚本分派 `pine_full` |
| `tradingflow/indicators/pine_full.py` | **完整 Pine v6 扩展解释器**（约 5.4k 行）：UDT/数组/用户函数/循环/switch/绘图对象；`prepare_full`/`validate_full`/`normalize_full`/`evaluate_full`/`is_extended_script` |
| `tradingflow/native/pine_drawings.py` | **K 线绘图渲染**：label/box/line/table/bgcolor/plotshape 的原生绘制、裁剪、回放重算 |
| `tradingflow/indicators/community.py` + `community_library.json` | 社区指标只读库（23 条）、读取/评估/`community(...)` 解析 |
| `tradingflow/indicators/custom_formula.py` | JSON 公式 DSL（含 v5 `community(...)`、`hl2/hlc3/ohlc4`）与自定义指标 spec 校验/归一化/分派 |
| `tradingflow/indicators/builtin.py` | 内置指标 **43 个**（旧 10 + 新 33；`BUILTIN_SPECS`） |
| `tradingflow/factors/formula_library.py` | 因子公式库 `data/factor_library/formulas.json`（独立于 `factors.json`） |
| `tradingflow/factors/engine.py` / `tradingflow/factors/library.py` | formula 因子计算、`community(...)` 求值、因子库（旧） |
| `tradingflow/native/ai_indicator_dialog.py`、`indicator_dialog.py`、`chart.py` | 自定义指标中心/编辑器/社区库 UI 与图表渲染 |
| `tradingflow/native/studio.py`、`studio_ai.py` | 因子公式编辑页、因子公式库 UI、`FactorEditDialog` 快捷载入 |
| `tests/test_pine_indicators.py`（13 项：旧子集 + `ta.supertrend`/元组）、`tests/test_pine_full.py`（**29 项**：完整 Pine/SMC/绘图）、`test_formula_comparison.py`（4 项）、`test_community_indicators.py`、`test_custom_indicator_v5.py`、`test_builtin_v5.py`、`test_factor_formula_library.py`、`test_factor_community_call.py` | 对应测试（`test_pine_indicators`+`test_pine_full` 合跑 42 passed） |

---

## 2. Pine Script v6：完整支持 + 旧子集兼容

> **v5.2 第 7 项起，Pine 不再只是“子集”**：`pine_engine` 根据 `is_extended_pine` 分派——**旧子集脚本**（`ta.supertrend`+元组、`plot` 表达式类）仍走原解释器，结果逐值不变；**使用 UDT / 数组 / 用户函数 / 循环 / switch / 绘图对象等扩展特性**的脚本走 **`pine_full.py`**（安全解释执行，无 eval/exec、无文件/网络、白名单）。
> 两条路径都受 **15 秒计算预算、bars≤20000、inputs≤200、name≤24** 等保护；绘图对象只在主图（`overlay=true`）渲染。
> **重要路径边界**：完整扩展路径当前**不包含** `ta.supertrend`/元组解构、`method`、`matrix`/`map`、`linefill`/`polyline`、`plotcandle`/`plotbar`、`request.*`、`strategy()`/`library`/`import` 等；**同一脚本混用扩展特性与 `ta.supertrend`/元组会校验报不支持**。只写 `ta.supertrend` + `plot`（及旧子集语法）的脚本继续走旧子集路径，示例见 §3。

### 2.1 入口、模式与兼容

- 自定义指标中心 → `</> Pine / JSON 自定义…` → `Pine / JSON 编辑器`（模式 `Pine Script v6`）或从文件导入 `.pine`；`AI 生成` 的 Pine 候选同样走完整校验。
- `validate_pine(code_or_spec) -> (ok, errors)` 自动分派；`normalize_pine_indicator(spec)` 产出可用于 `ui.chart.custom_indicators` 的 spec（`engine:"pine"`, `pine_code`, `inputs`, `formulas` 等；扩展脚本额外 `has_drawings`、`drawing_kinds`）。
- `evaluate_pine_artifacts(spec_or_code)` → `{series, drawings:{labels,boxes,lines,tables,bgcolor,plotshapes}, meta}`；纯绘图脚本允许 `formulas=[]`。`evaluate_pine_indicator` 为旧 API 兼容：纯绘图 SMC 返回 `{}`（不报错），绘图通过 artifacts 获取并绘制。
- 校验成功标签（编辑器）：如 `SMC Marks · Pine Script v6 · 主图叠加 · plots：— · 绘图：label/box/line/table/bgcolor/plotshape`。
- 旧子集脚本（v5.0/v5.1 社区/示例/AI 生成、`ta.supertrend`、公式比较）继续可用；社区库仍为 23 条旧子集条目、内置 43 不变。`test_pine_indicators.py` 13、`test_pine_full.py` 29 全过。

### 2.2 完整 Pine v6 支持清单

| 能力 | 支持内容（v5.2 第 7 项） |
|---|---|
| 声明/变量 | `[var] [type] name = expr`、`name := expr`、float/int/bool/string/color 类型；`var` 持久（含对象/数组/table/块内 var）；`type Name` UDT（嵌套/别名/字段读写、`Name.new(...)` 位置/命名参数）；`array<box>` 等 typed decl |
| 用户函数 | `f(type arg, ...) =>` + 缩进函数体；最后表达式为返回值；可读全局、改全局数组/对象；支持提前引用（hoisted）；递归深度受限 |
| 控制流 | `if / else if / else`；`for i = a to b [by s]`（含降序）；`for x in arr`；`while`（迭代+时间预算双保护）；`break`/`continue`；`switch` 表达式/语句（带 subject/无 subject；`=>` 表达式或缩进块） |
| 数组 | `array.new<T>()`、`array.from(...)`；`size/get/push/pop/unshift/shift/remove/clear/insert/set/last/first/contains/indexof/copy/join/reverse`；也支持 `array.size(arr)` 命名空间风格 |
| 历史 | 内置 series 与顶层/全局 `var` 的 `[n]`（n 可为循环变量等动态整数）；`ta.sma(close,5)[1]` 等 watch 表达式；块内非 var 局部不保留跨 bar 历史（`var` 局部可） |
| 内置函数 | `ta.atr/pivothigh/pivotlow/crossover/crossunder/cross` + 旧子集 `sma/ema/rma/wma/highest/lowest/highestbars/lowestbars/stdev/change/roc/rsi/cum/tr/barssince/valuewhen`；`math.*`（含 avg/min/max/abs/ceil 等）；`nz/na/int/float/bool/string/color`；`str.tostring(..., format.mintick)`；`timeframe.in_seconds/change/isintraday`；`barstate.islast/isintraday`；`syminfo.mintick` |
| 输入 | `input.int` / `input.float` / `input.bool` / `input.string` / `input.color`（`input.source` 旧子集）；支持 options/group（group 仅忽略）；输入可被社区/调用参数覆盖 |
| 颜色/样式 | `color.*`、`color.new(...)`、`color(na)`、`#RGB`/`#RRGGBB`/`#RRGGBBAA`；`size/position/label.style/line.style/text/shape/location/format` 常量；输出统一大写 `#RRGGBB/#RRGGBBAA`；na/全透明→None |
| plot/输出 | `plot` 1–6 个且标题唯一（完整路径**不套旧 16 字符 plot 标题上限**）；**允许 0 plot 的纯绘图脚本**；`alertcondition` 仅接受不触发（no-op）；绘图对象仅 overlay 主图 |

### 2.3 示例：UDT / 数组 / 函数 / 循环 / switch（示意，均建议先 `校验`）

```pine
//@version=6
indicator("UDT Array Demo", overlay=true)
type Mark
    int idx
    float price

var array<Mark> marks = array.new<Mark>()
score(float x) =>
    x > 0 ? 1 : x < 0 ? -1 : 0

for i = 0 to 2
    marks.push(Mark.new(bar_index - i, close[i]))

if barstate.islast and marks.size() > 0
    m = marks.get(0)
    msg = switch score(close - open)
        1 => "阳线"
        -1 => "阴线"
        => "平盘"
    label.new(m.idx, m.price, msg, style=label.style_label_down, color=color.new(color.blue, 80), textcolor=color.white, size=size.small)
```

```pine
//@version=6
indicator("Box / Line / Table Demo", overlay=true)
if barstate.islast
    box.new(bar_index - 10, high[10], bar_index, low[10], bgcolor=color.new(color.green, 85), border_color=color.green, border_width=1, text="Range", text_color=color.white, text_size=size.small)
    line.new(bar_index - 10, high[10], bar_index, high[10], color=color.red, style=line.style_dashed, width=1)
    t = table.new(position=position.top_right, columns=2, rows=1, bgcolor=color.new(color.black, 20), border_color=color.gray, border_width=1)
    table.cell(t, 0, 0, "Trend", text_color=color.white, text_size=size.small)
    table.cell(t, 1, 0, close >= open ? "Up" : "Down", text_color=color.white, text_size=size.small)
```

> 示例以文档目的为主；实际语法/常量以引擎校验结果为准（错误为中文并尽量带「第 N 行」）。

### 2.4 K 线绘图对象与原生渲染

| 对象 | 创建/修改/删除（代表） | 说明 |
|---|---|---|
| `label` | `label.new(x,y,text, color=…, style=label.style_label_down/up/left/right, textcolor, tooltip, size)`；`.delete()`/`.set_*` | 价格/时间坐标；`color=na` 时改为**纯文字**（无圆角矩形/无背景/无箭头；按 down/up/left/right/center 样式锚点旁定位，1px 自适应细描边保证白底/深色蜡烛可读；不是文本框）；显式不透明 label 颜色的脚本仍保留原药丸底；可带 tooltip |
| `box` | `box.new(... bgcolor,border_color,border_width,text,text_size,text_color,text_halign)`；`get_bottom/top/left/right`、`set_right/top/bottom/bgcolor/border/...`、`delete()` | RGBA 填充/边框/文字；可跨 bar 修改；SMC 的 OB/FVG/Range/Zone 框 |
| `line` | `line.new(x1,y1,x2,y2,color,style,width)`；`.delete()`/`.set_*` | 水平结构线/趋势线；`solid/dashed/dotted` |
| `table` | `table.new(position,columns,rows,bgcolor,border_color,border_width,frame_color,frame_width)`；`table.cell(table,col,row,text,text_color,bgcolor,text_size,text_halign,…)`；`table.merge_cells(start_col,start_row,end_col,end_row)` | 四角定位（如 `top_right`）；Dashboard 表格、合并单元格、对齐/背景/边框 |
| `plotshape` | `plotshape(cond,title,style,location,color,offset,size)` | 上/下/三角/菱形/圆/方；`offset`；按可见 bar 输出长度 |
| `bgcolor` | `bgcolor(color,title)` | 每 bar 背景；多个调用合并为一条逐 bar 数组（后调用非 na 覆盖前者） |
| `alertcondition` | `alertcondition(...)` | 仅接受不触发（no-op） |

- **渲染**：`tradingflow/native/pine_drawings.py` + `chart.py` 集成（`_custom_resolve` Pine 优先 artifacts、`_custom_pine_drawings` 缓存、`_prepare_pine_drawings` 回放裁剪、`_paint_kline` 在蜡烛/指标后、坐标轴前绘制）。标签（无框/无底/无箭头+1px 自适应细描边或显式药丸底）、方框（仅填充/无边框；文字前景）、线段、表格（四角/合并/对齐；浅色卡片背景/边框；SMC top_right Dashboard 在头部预留区）、逐 bar bgcolor、plotshape 均在主图区域内裁剪；单个绘图异常不影响其他。
- **缓存/回放**：`_custom_pine_drawings` 在数据/配置变化/清空时重置，不残留；回放中按进度重算与裁剪（预热 300 根不显示，x≥0；`plotshape`/`bgcolor` 长度=可见根数），退出恢复全量；SMC 回放无异常。
- **删除语义**：只输出结束时仍存活的对象，按创建顺序；`delete()` 的对象不再绘制；对象可跨 bar 修改；`max_labels_count` 等仅解析存元信息，不做 TradingView 式“超出自动删最旧”，只保留宽松安全上限（5000/类）。

**视觉修订（v5.2 第 7 项参考图）**：`label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形/无背景/无箭头，按 label 样式在锚点旁定位，**1px 自适应细描边**（亮字→深描边/暗字→浅描边；不是文本框）；显式不透明 label 颜色仍保留原药丸底；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 **background/foreground**：bgcolor 与 boxes 填充在 **MA/BOLL/蜡烛之前**（价位区在蜡烛下、不染色蜡烛；低 alpha<90 略提亮 ×1.35+8 封顶 235），lines/labels/plotshapes/box 文字/tables 在前景。**右轴阈值**：`pine_axis_levels()` 从 boxes y1/y2 收集（同价去重、取 box bgcolor RGB、优先级=饱和度+有色文字+不透明度）；`_paint_pine_axis_tags()` 在右轴绘制同色阈值标签（alpha 242、按亮度自动白/深色字；原生轴刻度后、**最新价/悬停标签前**；间距 **≥18.5px** 自动避让、优先红/绿彩色、其次中性灰、最多 **10**；距最新价 **<20px** 跳过；记录 `_pine_axis_tags`；回放随 boxes 同步）。T23 16→21（新增 5 项）；**T23 23/23、T24 19/19、T25 18、T26 12/12（8.2s）**；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变。

- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**

- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。

### 2.5 输入类型与 SMC 的 53 个输入

- `input.int` / `input.float` / `input.bool` / `input.string` / `input.color`（以及旧 `input.source`）；支持默认值、minval/maxval/step、options、group（忽略）。
- **SMC Marks 归一化**：`inputs` **53** = int 6 + float 5 + bool 14 + string 6 + color 22；`formulas=[]`（无 plot，纯绘图型）、`has_drawings=true`、`drawing_kinds=['labels','boxes','lines','tables','bgcolor','plotshapes']`。
- `normalize` 对扩展脚本输出 `engine:"pine"`, `kind:"overlay"`, `inputs`, `has_drawings`, `drawing_kinds` 等；`ui.chart.custom_indicators` 保存后可重开。
- 旧子集输入：`input.int/float/bool/source`（≤200），社区按 inputs 顺序用 args 覆盖（仍仅社区库旧条目/公式 `community` 路径）。

### 2.6 SMC Marks 实测（完整支持后，已验证）

- **文件**：`E:\zhibiao\SMC_Terminology_marks.pine`（文件头 © kxngHADES / SMC Marks Free Use License）— **31,085 B / 570 行 / 31,082 字符**；sha256 `354319379319d32c5712ae499748f4f52defb535be9326ae99621fc35fb0465f`。
- **校验**：`validate_pine` **通过（0 错误）** —— 此前 v5.2 第 1 项解除字符上限后仍会在第 252 行 `zones.pop().delete()` 报“不支持的字符 '.'”，第 7 项完整 Pine 引擎后**已解决**。
- **运行**：420 bars **0.59s** → labels **29** / boxes **4** / lines **11** / tables **1** / plotshapes **2** / bgcolor **420**；600 bars **0.80s** → **41 / 6 / 17 / 1 / 2 / 600**；打开全部可视化输入（showOB/FVG/EQ/Day/Week/Fractals/Glossary/TrendBg）420 bars **0.65s** → **36 / 13 / 18 / 2（bg=420）/ 2**。
- **编辑器端到端（T23 真实 Qt）**：粘到「Pine / JSON 编辑器」→ 校验通过（成功标签含 `SMC Marks · Pine Script v6 · 主图叠加 · plots：— · 绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` 保存（engine=pine / 53 inputs）→ 图表真实绘制：行情 K 线/MA/BOLL/MACD 正常 + SMC HH/HL/LH/LL/BMS/CHoCH 等标签、水平结构线、Demand/Supply OB 与 FVG 框（开启时）、Range/Premium/Discount/Equilibrium 区域框与标签、HOD/LOD 等、Trend/Range 仪表盘表格（头部右侧预留区浅色卡片；不遮 K 线）、Fractal plotshape、bgcolor 背景；`_paint_error` 为空；移除指标后绘图缓存清空。
- **回放**：按进度重算/裁剪（预热 300 根不显示、x≥0，plotshape/bgcolor 长度=可见根数），退出恢复；SMC 回放无异常。
- **截图**：lead 验证 `docs/images/screenshots/_pine_smc_window.png`（1536×864 真实窗口）、`_pine_smc_chart.png`、`_pine_smc_replay.png`；**不加入 docs 48 图**。

### 2.7 旧子集兼容（SuperTrend / 公式比较 / 社区 23 条）

- 旧子集仍由原解释器处理：`//@version=6`、`indicator(...)`、`input.int/float/bool/source`、变量/`var`/`:=`、历史 `[n]`、`if/else if/else`、三元、`and/or/not`、比较、算术、元组解构 `[st,dir]=ta.supertrend(...)`（v5.1）、`ta.*`/`math.*`/`nz/na`、`plot` 1–6（title 1–16 唯一，静态颜色；动态色/offset 仍不支持）、`plotshape/plotchar/alertcondition/fill/bgcolor` 旧 no-op 路径等。`test_pine_indicators.py` 13 项、`test_formula_comparison.py` 4 项；`ta.supertrend` 逐值结果不变（§3）。
- 旧子集硬限制（仅旧路径；扩展路径见 §2.8）：代码字符不限（v5.2 第 1 项，`PINE_MAX_CODE_LEN=0`）；逻辑行≤20000、inputs≤200、vars≤5000、语句≤20000、节点≤200000、嵌套≤80、bars≤20000、history≤10000；旧 `plot` ≤6、title≤16。
- 社区库 23 条（16 Pine + 7 JSON）、内置 43、图表副图 12 项（新增 CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）等**其余 v5.0/v5.1 能力不变**。`community(...)` 因子调用/公式 DSL（含单个比较 1.0/0.0）仍按 §4/§8 等；完整 Pine 指标为**图表显示/研究用**，不参与策略/回测/下单。

### 2.8 硬限制与仍不支持（v5.2 完整路径）

| 限制 | 值 |
|---|---|
| 代码长度 | **不限**（v5.2 第 1 项解除原 20,000；`PINE_MAX_CODE_LEN=0`） |
| 计算预算 | **15 秒**（超时/运行错返回退化/空结果；不抛异常到 UI） |
| bars | ≤ **20000**（图表当前切片/合成样例；回放预热 300 不显示） |
| inputs / name / plots | inputs≤**200**；name≤**24**；plot 1–6 且标题唯一（完整路径无旧 16 字符标题上限；允许 0 plot 的纯绘图脚本） |
| 变量/语句/节点/行/嵌套 | vars≤5000、语句≤20000、节点≤200000、逻辑行≤20000、嵌套≤80（宽松保护，极端结构仍校验失败/超时） |
| 绘图对象 | 每类宽松上限约 **5000**；仅 **overlay 主图**；`max_labels_count` 等不自动删旧 |
| 文件/执行 | 无 `eval/exec`、无文件/网络/命令/import；仅白名单内置与脚本自身 UDT/函数 |

**V5.5 边界**：已支持 `strategy()`、`request.security`（多 symbol/HTF/LTF/lookahead/gaps）与 `map`；仍不支持 `library()`、`import`/`export`、`method`、`matrix`、`linefill`/`polyline`、`plotcandle`/`plotbar`、文件/网络访问。**扩展路径不支持 `ta.supertrend`/元组解构**（请用旧子集路径，勿在同一脚本混用扩展特性与 `ta.supertrend`）。已知偏差：`pivothigh/pivotlow` 用严格局部极值；`switch` 语句不支持同行 `=> x := ...` 赋值 arm；块内非 var 局部不保留跨 bar 历史；多个 `bgcolor` 合并为一条逐 bar 数组；时间边界按 UTC bar 时间戳。**不是 TradingView 全量 Pine**，不保证逐值一致；完整 V5.5 清单见 §14 与 `reports/v5.5/pine-compatibility.md`。

### 2.9 验证数字（v5.2 已最终重建（2026-12-27 第 2 次））

- **`tests/test_pine_full.py` 29 项**（SMC 420/600、全可视化、UDT/数组/用户函数/循环/switch、pivots、颜色 alpha、时间/barstate、删除/动态重建、table merge、校验错误行号、name/normalize、旧/新分派、输入覆盖）；`test_pine_indicators.py` **13**（旧子集）；两文件合跑 **42 passed / 7.14s**；`test_custom_indicator_v5`+`test_native_core` **54 passed**。
- 全量 pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` 29；含 4 项风险/API 等；`test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（真实 Qt 编辑器→校验→加入→图表绘制/回放/移除清空；约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（= T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**。
- 旧子集 `ta.supertrend`/公式比较/社区/内置等测试全部通过（`test_pine_indicators` 13、`test_formula_comparison` 4 等）。

### 2.10 第 3 轮：参考默认 / ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K 线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

### 2.11 第 8 轮：性能 120fps / 回放日期轴进度条 / K 线高度最小 10%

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

### 2.12 第 9 轮：每次下单仓位 / 最大可用仓位% / API 订单模式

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

### 2.13 v5.2.1 第 10 轮：性能 / 画质 / CSV 缓存 + GPU 尝试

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

### 2.14 V5.2.1 优化计划实施：异步生命周期 / 缓存数据上下文（代码完成，未打包）

> 产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**。

- **Pine 子进程生命周期**：spawn 后立即登记；父进程用 25ms `QTimer` 非阻塞握手，超时 12s→3s；失败 `terminate()`+`join()` 后回退线程池。关闭图表/窗口时取消异步 UI 回调，避免向已销毁控件投递结果。
- **异步任务 API**：`bridge.run_async` 信号不再 parent owner，owner 销毁通过 weakref + `destroyed` 取消；`shutdown_async(timeout_ms)` / `pending_async_count()` 用于退出清理。
- **指标数据上下文**：load/load_live/view 可返回 `offline/stale/cache_age_ms/last_ok_ms/last_sync_ms`；图表以“离线缓存”/“数据延迟”标识。离线或陈旧数据仍可用于本地复盘，但**不代表实时行情，也不应据此交易**。
- **缓存只读**：`load/load_tail(persist=False)` 不修复 meta、不迁移/删除旧 JSON；`load_full_live_view` 纯内存合并、永不写盘。指标预览/回测只读路径不会因查看而改写缓存。
- **完整性**：CSV/meta 不一致或 `TF_MS` 内部有洞时 `history_complete=false`；`.meta.evidence.json` 最多 4 份。数据不足/有洞时 Pine/社区/公式可能 warmup 或输出 `na/None`，不要用不完整历史验证策略。
- **网络边界**：`network_transport.request_deadline_sec=1.8`、auto 路由竞速、DNS 缓存、并行 connect、统一令牌桶降低应用层开销；但真实 OKX `public/time` 5/5 均 1.8s 超时，P50 1807.913ms/P95 1815.945ms，**P50≤200/P95≤400 未达标**。首次加载/预览可能慢或失败，先排查 TUN/VPN/路由/DNS，不能放大 deadline 伪装。
- **绘制性能**：Pine 绘图统一 `_fm` 缓存，表格几何按 drawing/theme 缓存（96 单元格 1.3831ms→0.0595ms，23.24×）；删除只写不读 `_drag_moved`、无效 try/finally/pass；提取 `_indicator_context_sig`。这些只影响绘制/调度，不改变公式语义。
- **官方 API 对照 / 区域域名**：OKX 新增 `api_region=global|us|eea` 与 `region_endpoints`；美国/澳大利亚 `us.okx.com` / `wsus.okx.com`（demo `wsuspap.okx.com`），欧盟 `eea.okx.com` / `wseea.okx.com`（demo `wseeapap.okx.com`），global 保持原域名。显式端点覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持区域/端点/transport 覆盖。WS 8443 已下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求；Key 权限/IP/闲置删除由 OKX 账户侧管理。官方 6 组端点/443 规范化/覆盖/非法 region 测试通过，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：OKX 新增 `align_api_clock(samples=3, force=True)`，以发送/接收中点估算偏移，多样本中位数 + MAD 抖动 + RTT；仅有效 `public/time` 样本才标记 synced，失败不冒充，后台失败保留旧偏移。`recv_window_ms` 硬上限 30000ms，时间戳继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量/窗口。新增 3 项测试、相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（1.2s deadline、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在服务器时钟响应前，非补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- **验证**：pytest **669 passed / 109.58s（0 失败）**；network 112；缓存+回测 114；UI native 15；T14/T21/T23/T24/T25 125/125；T23/T24/T25 复核 60/60；区域/时钟改动前完整 T1–T26 915/915；改动后相关 T4/T15/T21/T23/T24/T25/T26 183/183，0 失败。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

## 3. SuperTrend 示例（旧子集路径：官方 `ta.supertrend` 与显式 ATR bands）

### 3.1 官方 `ta.supertrend` + 元组解构（旧子集路径；v5.1 起支持）

> 本节代码走**旧子集解释器**（v5.2 完整扩展路径不支持 `ta.supertrend`/元组，见 §2.8）；旧子集脚本继续逐值一致。

```pine
//@version=6
indicator("SuperTrend Official", overlay=true)
factor = input.float(3.0, "ATR 倍数", minval=0.1, maxval=10.0, step=0.1)
atrPeriod = input.int(10, "ATR 周期", minval=1, maxval=100)
[st, dir] = ta.supertrend(factor, atrPeriod)
upTrend = dir < 0 ? st : na
downTrend = dir > 0 ? st : na
plot(st, title="SuperTrend", color=color.green)
plot(dir, title="Direction", color=color.orange)
plot(upTrend, title="UpTrend", color=color.blue)
plot(downTrend, title="DownTrend", color=color.red)
```

- **参数顺序**：`ta.supertrend(factor, atrPeriod)` — **`factor` 在前、`atrPeriod` 在后**（与社区 `supertrend_atr` 的 `inputs` 顺序 `atrLen, mult` 相反；`community("supertrend_atr","SuperTrend",10,3)` 是周期 10、倍数 3，而 `ta.supertrend(3.0, 10)` 是倍数 3.0、周期 10）。
- 可写 `[st, dir] = ta.supertrend(3.0, 10)`（字面量）或 `ta.supertrend(1.5 + 1.5, 10)`（数值表达式）；`factor` 可为 `input.float` 变量、`atrPeriod` 可为 `input.int` 变量（上例）。
- 本例 4 个 plot（`SuperTrend`/`Direction`/`UpTrend`/`DownTrend`，均 ≤16 字且唯一；仍满足 1–6 plot 与静态颜色限制）；`plot(dir)` 在 overlay 主图上显示 ±1 仅为方向示意，若只想看趋势线可删掉 `plot(dir,...)`，或设 `overlay=false` 单独副图看方向。
- **方向语义（Pine 官方）**：`direction = -1` **上升趋势**（等价显式 ATR bands 的 `trend=1`，价格在 SuperTrend 之上）；`direction = +1` **下降趋势**（等价 `trend=-1`）；`upTrend = dir < 0 ? st : na`、`downTrend = dir > 0 ? st : na`。**不要**按“+1=多”理解。
- **ATR warmup**：ATR 未就绪（`index < atrPeriod-1`）时 `superstrend = na`、`direction = na`（UpTrend/DownTrend 也 na）；ATR 首值在 `index = atrPeriod-1`（Wilder ATR，SMA seed）；`atrPeriod=10` 时前 **9 根**无值，第 10 根 index 9 首次有值。
- **逐值对照（320 根合成测试夹具，atrLen=10, mult=3）**：前 9 根 `st/dir` 均 `None`；首值 `index9 = 115.76808491314304`、末值 `index319 = 127.38422270997035`；与显式 ATR bands、与社区 `supertrend_atr` 的 `SuperTrend` **完全一致**；311 个有效 bar 中 `dir=-1` 153 根、`dir=+1` 158 根（仅测试夹具，不是行情预测）。
- **与社区 `supertrend_direction` 的区别**：社区该条目输出显式 `trend`（1=多/-1=空，warmup 保持 -1）；在 `i ≥ atrPeriod-1` 时有 `direction == -trend`（符号相反）；warmup 时 `direction=na` vs 社区 `trend=-1`（仅此处不同）。`st` 与社区 `supertrend_atr` 完全一致。

### 3.2 等价显式 ATR bands 实现（社区 `supertrend_atr` 同款）

以下代码与社区库 `supertrend_atr` 的 Pine 实现**语义一致**，其 `SuperTrend` 与官方 `ta.supertrend` 的 `st` 逐值一致（可在 Pine / JSON 编辑器直接粘贴校验；颜色必须用常量，不能用三元）：

```pine
//@version=6
indicator("SuperTrend ATR", overlay=true)
atrLen = input.int(10, "ATR 周期", minval=1, maxval=100)
mult = input.float(3.0, "ATR 倍数", minval=0.1, maxval=10.0, step=0.1)
mid = (high + low) / 2
atr = ta.atr(atrLen)
var float upperBand = na
var float lowerBand = na
var int trend = -1
basicUpper = mid + mult * atr
basicLower = mid - mult * atr
upperBand := basicUpper < upperBand[1] or close[1] > upperBand[1] ? basicUpper : upperBand[1]
lowerBand := basicLower > lowerBand[1] or close[1] < lowerBand[1] ? basicLower : lowerBand[1]
if not na(atr) and na(upperBand[1])
    upperBand := basicUpper
    lowerBand := basicLower
trend := close > upperBand ? 1 : close < lowerBand ? -1 : trend
supertrend = trend == 1 ? lowerBand : upperBand
plot(supertrend, title="SuperTrend", color=color.green, linewidth=2)
```

**公式解释（与 `pine_engine.py` 的 SuperTrend 参考语义一致；显式实现便于自定义轨道/颜色）**

1. `mid = (high + low) / 2`（等价 `hl2`）；`atr = ta.atr(atrLen)`（Wilder ATR）。
2. `basicUpper = mid + mult * atr`、`basicLower = mid - mult * atr` 是当期基础上下轨。
3. `var float upperBand/lowerBand = na`、`var int trend = -1`：仅首 bar 初始化，之后保留上一 bar 终值。
4. 每根 bar 先按「**轨道只向有利方向移动**」更新：
   - `upperBand := basicUpper < upperBand[1] or close[1] > upperBand[1] ? basicUpper : upperBand[1]`；
   - `lowerBand := basicLower > lowerBand[1] or close[1] < lowerBand[1] ? basicLower : lowerBand[1]`。
5. **ATR warmup**：前 `atrLen-1` 根 `atr` 为 `na`，`basicUpper/basicLower` 也为 `na`；`upperBand/lowerBand/supertrend` 保持 `na`，`trend` 保持 `-1`。**ATR 首次就绪**且 `upperBand[1]` 为 `na` 时，用 `basicUpper/basicLower` 初始化两条轨道（`if not na(atr) and na(upperBand[1])`）。
   - 因此 `atrLen=10` 时，前 **9 根** SuperTrend 为 `na`（第 10 根 index=9 首次有值）；建议图表至少加载 300 根 K 线观察稳定形态。
6. 方向：`close > upperBand` → `trend=1`（多）；`close < lowerBand` → `trend=-1`（空）；否则保持；`supertrend = trend == 1 ? lowerBand : upperBand`。
7. 颜色：`plot` 的 color **只能常量**；上例统一 `color.green`。若要看方向/变色，可：
   - 另用社区条目 `supertrend_direction`（`kind=oscillator`，输出 plot `趋势`，1=多、-1=空）；或
   - 将最后一行改为 `plot(trend, title="趋势", color=color.orange, linewidth=2)` 并设 `overlay=false`（副图）。
8. 作为**因子**调用（§8）：`community("supertrend_atr", "SuperTrend", 10, 3)`；方向：`community("supertrend_direction", "趋势", 10, 3)`。

> 常见错误：`[st] = ta.supertrend(...)`（解构必须 2 个变量）；`[st, dir] = close`（右侧必须 `ta.supertrend`）；`ta.supertrend(10, 3.0)` 参数顺序写反（应为 `factor, atrPeriod`）；把 `direction=+1` 当多头；`x = ta.supertrend(...)` 不解构就 `plot`（全 None）；`plot(..., color=trend==1?color.green:color.red)`（动态颜色不支持）；显式实现中 `basicUpper[1]` 在 `var` 尚未初始化时乱用/忘记 `var` 导致轨道不保留；颜色/字符串用中文引号。

---

## 4. JSON 指标 schema 与文件导入

### 4.1 普通 JSON 公式指标（formula 引擎；兼容 v4）

`custom_formula.normalize_custom_indicator` 的统一输出（旧字段/顺序；普通 spec **不新增 engine 键**）：

```json
{
  "id": "my_ema_diff",
  "name": "EMA 双线差（JSON）",
  "description": "JSON 公式示例：EMA9 − EMA21 差值，副图显示。",
  "kind": "oscillator",
  "formulas": [
    {"name": "EMA9", "expr": "ema(close, 9)"},
    {"name": "EMA21", "expr": "ema(close, 21)"},
    {"name": "DIFF", "expr": "ema(close, 9)-ema(close, 21)"}
  ],
  "enabled": true,
  "source": "user",
  "created_at_ms": 1790000000000
}
```

- `id`：小写字母开头 2–32 位 `[a-z0-9_]`（缺省按 name 生成/去重；导入/添加时自动处理冲突）；
- `name` ≤24 字；`description` ≤500 字；`kind` **必须** `overlay`（主图叠加）或 `oscillator`（副图）；
- `formulas` **1–3 条**；每条 `name` 1–12 字且唯一；`expr` ≤300 字；`color` 可选（`#RRGGBB`）；
- `enabled`、`source`、`created_at_ms` 由 UI/AI 补齐。

**formula DSL（因子/JSON 指标共用）**：变量 `open/high/low/close/volume/hl2/hlc3/ohlc4`；函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`；运算 `+ - * / %`、一元 `±`、数字、括号；周期为整数字面量（`ma/ema/std/highest/lowest` 1–500；`rsi` 2–500；`atr` 1–500；`ref` 0–500）；**比较 `> >= < <= == !=`（v5.1；返回 `1.0/0.0`，任一侧为 `None` → `None`；支持单个比较，如 `close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close`，比较结果可参与算术/嵌套比较）**；**仍禁逻辑 `and/or/not`、链式比较（`a > b > c`）、三元、下标/属性、字符串、关键字参数、赋值、注释/换行**（历史用 `ref(x,n)`，不用 `x[n]`）。因子公式另支持 `community(...)`（见 §8）；`hl2/hlc3/ohlc4` 因子公式亦支持。

### 4.2 Pine 指标 spec

```json
{
  "engine": "pine",
  "name": "SuperTrend ATR",
  "kind": "overlay",
  "description": "ATR 通道趋势跟踪（Pine v6）",
  "pine_code": "//@version=6\nindicator(\"SuperTrend ATR\", overlay=true)\n...\nplot(supertrend, title=\"SuperTrend\", color=color.green)\n"
}
```

- `engine:"pine"` + `pine_code`（`//@version=6` 起）；`kind` 与 `overlay` 对应（`overlay=true`→overlay、`false`→oscillator；保存时 `name/kind` 可用 spec 覆盖）。
- 归一化输出：`id,name,description,kind,engine:"pine",pine_code,formulas:[{name: plot title, expr:"pine", color}],inputs,enabled,source,created_at_ms`（可含 `community_id` 表示从社区加入）；**完整扩展脚本**额外 `has_drawings:true`、`drawing_kinds=[...]`，SMC 纯绘图 `formulas:[]`。
- `evaluate_custom_indicator(spec,bars)` 按 `engine/pine_code` 自动分派到 Pine 或 formula 引擎；Pine 扩展脚本的绘图经 `evaluate_pine_artifacts` 取 `drawings` 原生渲染（纯绘图 `evaluate_pine_indicator` 返回 `{}`）。

### 4.3 文件导入 / 批量

- 编辑器 `从文件导入…` 支持 **`.pine` / `.json` / `.txt`**：
  - `.pine`：作为 Pine 代码填入当前编辑器；
  - `.json`：**单个指标对象**，或 **`{"indicators":[...]}` 批量**（数组元素为上述 JSON/Pine spec）。
- 批量 JSON 会逐条校验；勾选 `批量 JSON 校验通过后自动加入`（默认勾选）时，校验通过的条目加入图表；失败条目不会加入并显示错误。
- 校验入口：`bridge.validate_custom_indicator(payload)` / `controller.validate_custom_indicator`；接受单个 spec 或 `{indicator: spec}`；返回 `{ok, errors, indicator?, engine?, plots?}`（失败不保存）。
- `ui.chart.custom_indicators` 的顺序即「已添加」列表顺序；每个条目独立启用/停用/删除；删除立即写盘并重绘。

> UI 层没有 `placement`/`params` 等额外字段；`kind` 决定主图/副图。图表副图只按 `kind:"oscillator"` 分配显示区；`overlay` 叠加在价格轴上。若把副图量纲（如 RSI）设为 overlay 会压扁价格轴——按指标量纲选 kind。

---

## 5. 社区指标库（23 条，随包只读）

- **入口**：`指标设置` → `🌐 社区指标库…`，或 `自定义指标中心` → **`社区指标库`** Tab。
- **UI**：顶部搜索（名称/简介/标签，如 `SuperTrend`、`RSI`、`波动`）；分类筛选（`全部/趋势/动量/波动/量价/通道/复合`；**库内实际 23 条为 5 类：趋势/动量/波动/量价/通道**，`复合` 为下拉占位、当前无条目）；`刷新`；左侧列表（名称/分类/引擎徽标/简介/标签），右侧详情（名称、ID、引擎、分类、输入参数、输出/代码预览）；按钮 `加入图表`、`复制代码`。状态栏显示 `共 23 条（显示 N 条）`；代码只读。`加入图表` 前会校验；加入时 `source:"community"`、`community_id:<id>`，本地 id 以 `community_` 前缀并自动去重（冲突加 `_2/_3…`）；重复加入相同社区指标会追加后缀并提示。
- **组成**：**16 条 Pine v6 + 7 条 JSON formula**；数据来自随包 `tradingflow/indicators/community_library.json`（只读、本地，不联网）。
- **使用方式**：
  1. 图表显示：社区库 → 选条目 → `加入图表`（写入 `ui.chart.custom_indicators`；`overlay` 叠加/`oscillator` 副图）；
  2. 因子公式：`community("id", "输出名", 参数...)`（见 §8），适合把社区指标加入策略/回测/图形关联/因子公式库；
  3. 复制代码到编辑器，改参数/改代码后再校验（改后即为自己的指标，不再随社区更新）。

### 5.1 条目与输出/参数

> `community(...)` 的 `output` 必须用下表的 **输出名（plot title / formula name）**；省略 `output` 时取第一个输出。参数按 `inputs` 顺序传入。

| # | ID | 名称 | 分类 | 引擎 | 输入（默认值） | 输出 |
|---|---|---|---|---|---|---|
| 1 | `supertrend_atr` | SuperTrend ATR | 趋势 | Pine | `atrLen=10`, `mult=3.0` | `SuperTrend` |
| 2 | `supertrend_direction` | SuperTrend 方向 | 趋势 | Pine | `atrLen=10`, `mult=3.0` | `趋势` |
| 3 | `ichimoku_cloud` | Ichimoku Cloud | 趋势 | Pine | `tenkanLen=9`, `kijunLen=26`, `senkouLen=52` | `转换线`, `基准线`, `先行A`, `先行B` |
| 4 | `adx_dmi` | ADX / DMI | 动量 | Pine | `len=14` | `ADX`, `+DI`, `-DI` |
| 5 | `parabolic_sar` | Parabolic SAR | 趋势 | Pine | `step=0.02`, `inc=0.02`, `maxaf=0.2` | `SAR` |
| 6 | `keltner_channels` | Keltner Channels | 通道 | Pine | `emaLen=20`, `atrLen=10`, `mult=2.0` | `上轨`, `中轨`, `下轨` |
| 7 | `donchian_channels` | Donchian Channels | 通道 | Pine | `len=20` | `上轨`, `中轨`, `下轨` |
| 8 | `chandelier_exit` | Chandelier Exit | 通道 | Pine | `len=22`, `mult=3.0` | `多头止损`, `空头止损` |
| 9 | `ttm_squeeze` | TTM Squeeze | 波动 | Pine | `len=20`, `mult=2.0` | `动量`, `挤压比` |
| 10 | `vwap_bands` | VWAP Bands | 量价 | Pine | `len=20`, `mult=2.0` | `VWAP`, `上轨`, `下轨` |
| 11 | `hull_ma` | Hull MA | 趋势 | Pine | `len=20` | `HMA` |
| 12 | `stoch_rsi` | Stochastic RSI | 动量 | Pine | `rsiLen=14`, `stochLen=14`, `kLen=3`, `dLen=3` | `K`, `D` |
| 13 | `trix` | TRIX | 动量 | Pine | `len=15`, `sigLen=9` | `TRIX`, `信号` |
| 14 | `aroon` | Aroon | 趋势 | Pine | `len=14` | `Aroon Up`, `Aroon Down` |
| 15 | `elder_ray` | Elder Ray | 动量 | Pine | `len=13` | `Bull Power`, `Bear Power` |
| 16 | `qqe` | QQE | 动量 | Pine | `rsiLen=14`, `smooth=5`, `factor=4.236` | `QQE`, `上轨`, `下轨` |
| 17 | `dual_ema_overlay` | 双均线 EMA | 趋势 | JSON | — | `EMA5`, `EMA20` |
| 18 | `ema_spread` | EMA 差 | 动量 | JSON | — | `EMA差` |
| 19 | `rsi_momentum` | RSI 动量 | 动量 | JSON | — | `RSI动量` |
| 20 | `bollinger_bandwidth` | 布林带宽 | 波动 | JSON | — | `带宽` |
| 21 | `atr_percent` | ATR 波动率 | 波动 | JSON | — | `ATR%` |
| 22 | `price_volume_momentum` | 量价动量 | 量价 | JSON | — | `量价动量` |
| 23 | `macd_histogram` | MACD 柱 | 动量 | JSON | — | `MACD柱` |

（完整参数范围/描述/标签见 `community_library.json`；`community_inputs(id)`/`community_outputs(id)` 可查。）

### 5.2 如何贡献社区条目（开发者/源码贡献）

社区库是**随包内置只读 JSON**，应用内不能直接编辑/上传；贡献方式是修改源码副本后重新构建：

1. 编辑 `tradingflow/indicators/community_library.json` → `entries` 数组，新增 `{id,name,kind,engine,category,description,tags,pine_code|formulas,inputs,author,version,order,source:"community"}`；`id` 全库唯一；`kind` overlay/oscillator；`engine` pine/formula；`inputs` 按声明顺序（`name,title,type,default,min,max,step`）；`outputs` 由 Pine 的 `plot(..., title=...)` 或 JSON `formulas[].name` 决定；`order` 控制展示顺序。
2. 若为 Pine：代码必须通过 `validate_pine` + 在 ≥300 根合成 K 线上 `evaluate_pine_indicator` 至少有一个有效值；至少 1 个、至多 6 个 plot；无动态色/循环/自定义函数/未列出函数（见 §2）；SuperTrend 可用官方 `ta.supertrend`+元组解构（v5.1）或显式 ATR bands。
3. 若为 JSON：`formulas` 1–3 条、`name` 1–12 字唯一、`expr` 符合 §4.1；无 `community(...)` 自引用（避免循环）。
4. 跑 `tests/test_community_indicators.py` 等离线测试；更新条目计数/文档（本表/README）；重新打包（`scripts/build_all.ps1` 会做 verify）。
5. 用户自定义的条目请走 **JSON 文件导入 / Pine 编辑器 / 因子公式库**，不要直接改随包文件；直接改程序目录的 `community_library.json` 不会在升级后保留。

---

## 6. 内置指标清单（43 个）与图表副图（新增 8 个）

> `tradingflow/indicators/builtin.py`：**43 个**内置指标（原 10 + 新增 34），可在**因子工坊 → 指标因子**的指标下拉中选用（带参数 schema）；`builtin.py` 的 ID 与 `/api/indicators` 返回一致。**图表副图**另支持 12 项（旧 MACD/RSI/KDJ/ATR + 新 8）。

### 6.1 内置指标（43）

| ID | 名称 | 默认参数 | 含义/用途 |
|---|---|---|---|
| `sma` | SMA 简单移动平均 | `period=20,source=close` | 简单均线/趋势过滤 |
| `ema` | EMA 指数移动平均 | `period=20,source=close` | 指数均线 |
| `rsi` | RSI 相对强弱指数 | `period=14,source=close` | 0–100 超买超卖/动量 |
| `atr` | ATR 平均真实波幅 | `period=14` | 波动率/止损距离 |
| `macd_hist` | MACD 柱 | `fast=12,slow=26,signal=9` | MACD 柱（动量） |
| `bb_percent_b` | 布林 %B | `period=20,mult=2.0` | 价格在布林带内相对位置 |
| `bb_width` | 布林带宽 | `period=20,mult=2.0` | 波动收敛/扩张 |
| `vwap` | VWAP 成交量加权均价 | `period=20` | 量价成本参考 |
| `volume_ratio` | 量比 | `period=20` | 当前量/均量 |
| `roc` | ROC 变动率 | `period=12,source=close` | 价格动量（%） |
| `wma` | WMA 加权移动平均 | `period=20,source=close` | 加权均线 |
| `hma` | HMA Hull 移动平均 | `period=20,source=close` | 低延迟均线 |
| `dema` | DEMA 双指数移动平均 | `period=20,source=close` | 降延迟均线 |
| `tema` | TEMA 三指数移动平均 | `period=20,source=close` | 降延迟均线 |
| `vwma` | VWMA 成交量加权移动平均 | `period=20` | 成交量加权均线 |
| `cci` | CCI 顺势指标 | `period=20` | 典型价偏离（±100 参考） |
| `williams_r` | Williams %R 威廉指标 | `period=14` | -100–0 超买超卖 |
| `stoch_k` | Stochastic %K 随机指标 | `period=14,smooth=3` | 随机指标 K |
| `stoch_d` | Stochastic %D 随机指标 | `period=14,smooth_k=3,smooth_d=3` | 随机指标 D |
| `stoch_rsi` | Stoch RSI 随机相对强弱 | `rsi_period=14,stoch_period=14,smooth=3` | RSI 的随机化 |
| `mfi` | MFI 资金流量指标 | `period=14` | 量价资金强弱 0–100 |
| `obv` | OBV 能量潮 | `smooth=1` | 累计量能方向 |
| `adx` | ADX 平均趋向指数 | `period=14` | 趋势强度 0–100 |
| `plus_di` | +DI 上升方向指标 | `period=14` | 多头方向力度 |
| `minus_di` | -DI 下降方向指标 | `period=14` | 空头方向力度 |
| `trix` | TRIX 三重指数平滑变动率 | `period=15` | 长周期动量（%）；**注：图表副图 `TRIX` 标准参数为 12，内置 `trix` 默认 15（两处独立）** |
| `ao` | AO 动量震荡 | `fast=5,slow=34` | 中价动量差 |
| `cmf` | CMF 蔡金资金流 | `period=20` | 量价资金流 -1–1 |
| `aroon_up` | Aroon Up 阿隆上升 | `period=25` | 新高距今天数（0–100） |
| `aroon_down` | Aroon Down 阿隆下降 | `period=25` | 新低距今天数（0–100） |
| `donchian_upper` | Donchian 上轨 | `period=20` | 通道上轨（最高） |
| `donchian_mid` | Donchian 中轨 | `period=20` | 通道中轨 |
| `donchian_lower` | Donchian 下轨 | `period=20` | 通道下轨（最低） |
| `keltner_upper` | Keltner 上轨 | `period=20,atr_period=10,mult=2.0` | EMA+ATR 上轨 |
| `keltner_mid` | Keltner 中轨 | `period=20,atr_period=10,mult=2.0` | EMA 中轨 |
| `keltner_lower` | Keltner 下轨 | `period=20,atr_period=10,mult=2.0` | EMA-ATR 下轨 |
| `supertrend` | SuperTrend 趋势线 | `period=10,factor=3.0` | 跟踪止损趋势线 |
| `supertrend_dir` | SuperTrend 方向 | `period=10,factor=3.0` | 方向（多/空） |
| `psar` | PSAR 抛物线转向 | `step=0.02,max_step=0.2` | 抛物线止损/转向 |
| `ichimoku_tenkan` | 一目转换线 Tenkan | `period=9` | 一目均衡转换线 |
| `ichimoku_kijun` | 一目基准线 Kijun | `period=26` | 一目均衡基准线 |
| `ichimoku_span_a` | 一目先行带 A | `tenkan=9,kijun=26` | 先行带 A |
| `ichimoku_span_b` | 一目先行带 B | `period=52` | 先行带 B |

> 指标参数与含义以 `builtin.py` 的 `BUILTIN_SPECS` 为准；旧 10 个 ID 完全兼容（`sma/ema/rsi/atr/macd_hist/bb_percent_b/bb_width/vwap/volume_ratio/roc`）。因子工坊的「指标因子」与图表「指标设置」各自有参数，互不影响。

### 6.2 图表副图（新增 8 个）

图表 `指标设置` → `副图` 下拉（`SUB_ORDER`）：`MACD`、`RSI`、`KDJ`、`ATR`、**`CCI`**、**`Williams %R`**、**`ROC`**、**`MFI`**、**`OBV`**、**`ADX`**、**`TRIX`**、**`动量震荡 AO`**、`无`。

| 下拉项 | 内部键 | 参数（默认） | 说明 |
|---|---|---|---|
| CCI | `cci` | 20 | 顺势指标，±100 参考 |
| Williams %R | `williams_r` | 14 | -100–0；-20/-80 参考 |
| ROC | `roc` | 12 | 变动率（%） |
| MFI | `mfi` | 14 | 资金流量 0–100；20/80 参考 |
| OBV | `obv` | 无 | 能量潮（成交量累加） |
| ADX | `adx` | 14 | 趋势强度 0–100；25 参考 |
| TRIX | `trix` | 12 | 三重指数平滑变动率；**与内置 `trix` 默认 15 不同**（图表标准参数 12） |
| 动量震荡 AO | `ao` | 5, 34 | 中价 SMA5 − SMA34 |
| （旧）MACD / RSI / KDJ / ATR | `macd`/`rsi`/`kdj`/`atr` | 见指标设置 | 与旧版一致 |

副图参数在 `指标设置` 窗口固定/可调；仅用于显示/研究参考，不参与策略/回测。社区/Pine/JSON 自定义指标按 `kind` 叠加主图或独立副图（与内置副图可同时存在）。

---

## 7. AI 生成：输出规范、校验与示例

- **入口**：`指标设置` → `✨ 自定义指标中心…` → `AI 生成 / 已添加`；需要 `设置 → 智能体 API`（OpenAI 兼容）已配置；未配置时可用 `本地演示生成（非 AI）` 与本地示例（均显著标注非 AI）。
- **表单**：描述（4–500 字，必填）、名称（可选 ≤24 字）、**输出格式**：`自动`（由 AI 按描述选择）/ `Pine Script v6` / `JSON 公式`；`AI 生成`；示例描述可点击填入。
- **输出契约（系统 prompt 摘要）**：只返回**一个 JSON 对象**（无 Markdown/解释/代码块）；两种候选：
  1. Pine：`{"engine":"pine","name":"…","kind":"overlay|oscillator","description":"…","pine_code":"//@version=6\nindicator(…)\n…"}` — 可使用 §2 完整 Pine v6（UDT/数组/用户函数/循环/switch/绘图对象）及旧子集；不支持项见 §2.8；
  2. JSON：`{"name":"…","kind":"overlay|oscillator","description":"…","formulas":[{"name":"…","expr":"…"}]}` — 仅可使用 §4.1 DSL。
  - 有状态/跟踪/多线（SuperTrend、PSAR、Ichimoku）优先 Pine；**SuperTrend 可用官方 `[st, dir] = ta.supertrend(factor, atrPeriod)`**（或显式 ATR bands）；简单差值/比率/均线用 JSON；v5.1 JSON 公式可含单个比较（返回 1/0；禁逻辑/链式/三元）；禁止 `strategy`/`request`/`security`/循环/自定义函数等。
- **校验与修复**：后端 `validate_custom_indicator`（Pine→`validate_pine`/formula→DSL+600 根合成探针）；**首次失败会带着错误反馈请求模型修复 1 次**（`STUDIO_MAX_ATTEMPTS`）；仍失败返回 `AI_INVALID_INDICATOR`（并给中文错误列表）；非 JSON → `AI_INVALID_RESPONSE`；未配置 → `AI_NOT_CONFIGURED`；超时 → `AI_TIMEOUT`。生成结果不自动保存：需在预览区确认后 `添加到图表`（写 `ui.chart.custom_indicators`、`source:"ai"`、自动唯一 id，已存在同名冲突加后缀）。
- **本地演示/示例**（非 AI）：`本地演示生成（非 AI）` 走确定性模板（SuperTrend Pine、RSI/EMA 等）；本地示例列表含 EMA9、偏离度%、RSI14、SuperTrend Pine 示例；均不联网、不读 Key；标注 `local-demo`/非 AI。
- **Prompt 模板示例**（复制到描述框改参数即可）：
  - `主图叠加一条 ATR(10)×3 的 SuperTrend 趋势线，ATR 未就绪时留空`
  - `副图显示 RSI(14) 相对 50 的偏离，再叠加 EMA(5) 平滑`
  - `主图叠加 EMA9 与 EMA21 双线，并在副图显示 EMA9 − EMA21 的差值`
  - `用 Keltner 通道（EMA20，ATR10，倍数 2）做主图叠加`
- **AI 结果务必人工检查**：模型可能给出不支持的 Pine 语法、错误公式、过拟合/不可用指标；校验只能保证语法/可计算，不保证经济意义/收益；`AI 生成`/`AI 优化` 结果均不构成投资建议。真实 AI 生成自定义指标已验证（含 Pine/JSON）；输出质量因模型而异。

---

## 8. 因子调用社区指标：`community(...)` 语法

> `community(...)` 由 `custom_formula` 公式引擎提供：**因子 `kind:"formula"`、因子公式库、图表 JSON 自定义指标（formulas 引擎）** 均可调用社区库（同一校验/求值引擎）；图表里仅显示/研究参考，**只有因子公式参与策略、信号与回测**。社区库只读、本地、不联网。

```text
community("id")                          // 默认输出 + 默认 inputs
community("id", "output")                // 指定输出
community("id", "output", arg1, arg2, …) // 按 inputs 顺序覆盖参数
```

- 第一个参数：**社区条目 id 字符串**（`supertrend_atr`、`adx_dmi`、`rsi_momentum` 等，见 §5 表；23 条全部可调用）；
- `output`（可选）：**输出名字符串**（Pine 的 plot title / JSON 的 formula name）；省略 → 取**第一个输出**；`community("supertrend_atr", 10, 3)` 与 `community("supertrend_atr", "SuperTrend", 10, 3)` 等价（第二参数为数字时直接视为 `arg1`）；
- 其余参数：**数字字面量**（`int`/`float`/一元负号），按该条目 `inputs` 声明顺序对应；可以少于 inputs 个数（尾部用默认值）；**不能多于** inputs 个数；
  - `int` 必须为整数且在 `min..max`；`float` 在 `min..max`；越界/类型不符 → 校验错误；
  - **只允许字面量**：不能传变量、表达式、函数结果、字符串、布尔；不能关键字参数；
- 返回该输出与当前 bars 等长的 series（`None` 表示 warmup/na）；可在表达式中与 `close`、`hl2`、`hlc3`、`ohlc4`、函数等组合。

**示例**

```text
community("supertrend_atr", "SuperTrend", 10, 3)
community("supertrend_atr", 10, 3)        // 省略输出 → 第一个输出 SuperTrend
community("supertrend_direction", "趋势", 10, 3)
community("adx_dmi", "ADX", 14)
community("rsi_momentum", "RSI动量")
community("atr_percent", "ATR%")
community("ichimoku_cloud", "转换线", 9, 26, 52)
community("macd_histogram", "MACD柱")   // JSON formula 条目无 inputs，不可传 args
close - community("supertrend_atr", "SuperTrend", 10, 3)
hl2 - community("bollinger_bandwidth", "带宽")
community("supertrend_atr", "SuperTrend", 10, 3) < close   // v5.1：单个比较 → 1.0/0.0；warmup 前 9 根 None
```

**错误与限制**

- 未知 id / 未知 output / 参数个数过多 / 非数字字面量 / int 非整数 / 越界 → `validate_formula_expr` 返回中文错误；`FactorEngine.validate_scheme` 会使方案校验失败，**不保存/不运行**；
- 运行期（例如数据不足、社区指标内部异常）→ 该 `formula` 输出全 `None`（不崩溃）；在信号条件中表现为无信号，回测会跳过该段；
- 社区指标内部可能有 warmup（如 SuperTrend 前 `atrLen-1` 根为 na）；请保证数据长度 ≥300 根；
- JSON formula 条目（`dual_ema_overlay`/`ema_spread`/`rsi_momentum`/`bollinger_bandwidth`/`atr_percent`/`price_volume_momentum`/`macd_histogram`）**没有 inputs**，不能传参数（多传会报错）；
- `community(...)` 只能调用随包社区库（只读）；不能调用自定义指标/因子/任意 Python；
- 因子公式长度仍受 **≤300 字符**、AST 节点/深度限制；社区指标的计算成本计入回测时间（16k 根 × 多个社区调用可能较慢；先小样本验证）。

**在因子公式编辑页**：左侧 `社区指标（Pine/JSON；点击卡片插入 community(...) 调用）` 自动列出社区条目；单击卡片按「`id` + 第一输出 + inputs 默认值」插入 `community("id", "output", 默认参数…)`；也可手改输出/参数。`校验` 走 `bridge.validate_factor_formula`；`预览` 走 `bridge.preview_factor_formula`（当前标的/周期，300 根；无行情时回退合成样例并标注）。

---

## 9. 因子公式编辑页 & 因子公式库

### 9.1 因子公式 Tab（因子工坊第 6 个 Tab）

**入口**：`因子工坊` → **`因子公式`**（Tab 顺序：因子定义 / 信号逻辑 / JSON 源码 / 图形化关联 / 因子库 / 因子公式）。页面左侧编辑/原始数据/函数/社区卡片；右侧因子公式库。**v5.1 布局**：方案库↔编辑区、编辑区↔公式库分栏可拖动调整（QSplitter）；名称/分类/说明拆两行显示，窄宽不再挤掉说明；函数卡片改 6 列网格自动换行；社区指标卡片按 `SuperTrend` 置顶排列（其余保持库顺序）。

**左侧编辑区**

| 控件 | 说明 |
|---|---|
| 名称 / 分类 / 说明 | 名称 ≤40 字；分类如 趋势/动量/波动率（≤20）；说明 ≤300 字（可空）；v5.1 起拆两行（名称+分类一行、说明一行） |
| 公式编辑框 | 支持换行（自动合并单行）；≤**300 字符**；占位示例 `community("supertrend_atr", "SuperTrend", 10, 3)` 或 `(ema(close,9)-ema(close,21))/close*100` |
| `校验` | `bridge.validate_factor_formula` → `custom_formula.validate_formula_expr`（含 `community/hl2/hlc3/ohlc4`）；不保存 |
| `预览` | `bridge.preview_factor_formula`（当前标的/周期，bars=300；无行情回退合成样例并标注 `data_source`）→ 迷你折线（最近 ≤80 点）+ 最新/区间/有效点/数据源 |
| `保存到因子公式库` | 严格校验（含 600 根合成探针至少一个有效值）后 Upsert 到 `formulas.json`；返回 `created/updated`；名称/分类/说明/公式一并保存 |
| **`保存并添加为因子`**（v5.1） | 校验 → 存公式库 → 作为 formula 因子加入当前方案（保留名称/说明）→ 自动保存方案 → 返回 `因子定义` 查看；从 `编辑因子` 带入时按钮变为 **`更新当前因子`**（保留 id/启用状态/信号引用） |
| `清空` | 清空编辑区（不影响公式库） |
| `编写指引` | 打开 `docs/CUSTOM_INDICATORS_GUIDE.md` |

**卡片区**（点击插入到公式光标处）：

- **K 线原始数据（8 张）**：`open` 开盘、`high` 最高、`low` 最低、`close` 收盘、`volume` 成交量、`hl2` 均线价 `(H+L)/2`、`hlc3` 典型价 `(H+L+C)/3`、`ohlc4` 均价 `(O+H+L+C)/4`；
- **运算符（v5.1 共 12 个）**：`+ - * / ( ) > < >= <= == !=`（比较卡可用：**单个**比较 `> >= < <= == !=` 返回 `1.0/0.0`，任一侧 `None` → `None`；`and/or/not`、链式比较、三元仍不支持）；上穿/下穿/AND/OR 仍写在「信号逻辑」；
- **函数模板**：`ma(close,20)`、`ema(close,9)`、`rsi(close,14)`、`atr(14)`、`std(close,20)`、`highest(high,20)`、`lowest(low,20)`、`ref(close,1)`、`abs(close)`、`max(close,open)`、`min(close,open)`；v5.1 起 6 列网格、窄宽自动换行；
- **社区指标卡片**：来自社区库 23 条；v5.1 起 `SuperTrend` 相关卡片置顶；点击插入 `community("id","第一输出",默认 inputs…)`；状态显示加载/错误。

> 因子公式与信号逻辑的关系：公式因子产出数值 series；**v5.1 起可直接写单个比较**（如 `close > ma(close,20)` 输出 1/0、`community("supertrend_atr","SuperTrend",10,3) < close`），也可仍作为因子在 `信号逻辑`/`图形化关联` 里做 `>`/`cross_above` 等条件；**逻辑 `and/or/not`、链式比较、三元、上穿/下穿（cross）不在公式 DSL 中**，请在 `信号逻辑`/`图形化关联` 里表达。比较 warmup 任一侧为 None → None（不会变成 0/1）。

**v5.1 FactorEditDialog ↔ 因子公式页联动（添加/编辑因子 → 公式页）**

- `因子定义` → `添加因子`/`编辑因子`（`自定义公式` 模式）现提供：**8 个 K 线原始数据按钮**（open/high/low/close/volume/hl2/hlc3/ohlc4，点击插入公式）、**社区指标下拉**（选中插入 `community("id","输出",默认参数…)` 模板）、**`保存到公式库`**、**`在因子公式页中打开…`**；公式提示已更新为单个比较/禁逻辑链式三元。
- 点 **`在因子公式页中打开…`**：关闭编辑弹窗，把名称/公式/说明带入 `因子公式` 页（可直接用完整 K 线卡片/函数/社区卡片/真实行情预览/公式库）；此时按钮为 **`保存并添加为因子`**（校验 → 保存公式库 → 作为 formula 因子加入当前方案 → 自动保存方案 → 返回 `因子定义`）；若由 `编辑因子` 带入，则按钮变 **`更新当前因子`**，更新当前方案该因子并**保留 id/启用状态/信号引用**，然后返回 `因子定义`。取消/关闭不保存草稿；`清空` 仅清编辑区（不影响库）。
- 原路径仍保留：右侧公式库卡片 `载入`/`加入当前方案`；`FactorEditDialog` 内 `保存到公式库` 只存库、不自动加入方案；`在因子公式页中打开…` 带入后未点 `保存并添加为因子`/`更新当前因子` 前不落盘。
- **因子定义 head 入口（v5.1）**：`因子定义` 页 head 新增 `addFormulaFactorBtn`（公式因子入口）— 直接进入 `因子公式` 页空表单（无需先开添加因子弹窗）；后续 `保存并添加为因子` 流程同上。
- **截图 48**：`48-factor-edit-link.png`（v5.1；因子编辑弹窗公式模式 ↔ 因子公式页联动/新按钮）；46/47 已按 v5.1 布局重拍（1536×864）；共 **48 图**。

### 9.2 因子公式库（`data/factor_library/formulas.json`）

- **位置**：`<data>/factor_library/formulas.json`（`paths.library_dir`），与回测 `results/` 同目录；**独立于** `factor_library/factors.json`（旧因子库）——本模块不读写 `factors.json`；两个库可共存、独立增删；删除公式库条目**不影响**已加入方案的因子。
- **结构**：

```json
{
  "schema_version": 1,
  "updated_at_ms": 1790000000000,
  "formulas": [
    {"id": "fl_supertrend", "name": "SuperTrend 趋势",
     "formula": "community(\"supertrend_atr\", \"SuperTrend\", 10, 3)",
     "description": "SuperTrend 趋势线", "category": "趋势",
     "tags": ["趋势", "ATR"], "source": "manual",
     "created_at_ms": 1790000000000, "updated_at_ms": 1790000000000}
  ]
}
```

- **字段/限制**：`id` 2–32 位 `^[a-z][a-z0-9_]{1,31}$`（缺省 `fl_<slug>`/`fl_<sha1[:8]>`，冲突 `_2…`）；`name` ≤40（缺省 `未命名公式`）；`description` ≤300；`category` ≤20（缺省 `general`）；`tags` ≤20 个、每个 ≤32 字；`formula` ≤300 且通过 `validate_formula_expr` + `evaluate_formula_expr`（600 根合成 K 线至少一个有效值）；最多 **200 条**；列表**最近更新在前**；原子写、线程安全；损坏文件保留原件并复制 `formulas.json.corrupt-<ms>` 备份后报 `FORMULA_LIBRARY_READ_FAILED`；写失败 `FORMULA_LIBRARY_WRITE_FAILED`，内存/旧文件保持；非法 `FORMULA_LIBRARY_INVALID`/`FORMULA_LIBRARY_LIMIT`；不存在 `FORMULA_LIBRARY_NOT_FOUND`（保留）。
- **控制器/桥**：`list_factor_formulas`、`save_factor_formula`、`delete_factor_formula`、`validate_factor_formula`、`preview_factor_formula`；`bridge` 同名；无新增 HTTP API 路由。
- **右侧 `因子公式库` 卡片**（按最近更新）：显示名称/分类/来源/公式摘要/更新时间；按钮：
  - `载入`：填回左侧编辑区（名称/分类/说明/公式；可改后校验/保存）；
  - `加入当前方案`：先 `validate_factor_formula` + 客户端校验；生成 `kind:"formula"` 因子（自动唯一 id/name、`enabled=true`、`source` 归一），追加草稿并**自动保存方案**；不改公式库；若方案同 id 冲突自动改 id；成功后可选继续/回滚（按提示）；
  - `复制`：复制公式文本；`删除`：确认后只从公式库删除（不影响方案）。
- **FactorEditDialog 快捷载入/联动**：因子定义 → 添加/编辑因子（`自定义公式` 模式）顶部 `从公式库载入…` 下拉（`factorFormulaLibCombo`）列出公式库条目；选中后填入公式框（名称/说明可继续改）；**不自动保存方案**；公式框仍可手改；保存时按因子校验规则（含 community/单个比较）复核。v5.1 起另有 8 个原始数据按钮、社区指标下拉、`保存到公式库`、`在因子公式页中打开…`（详见 §9.1 联动）；公式框提示已更新为「比较 > >= < <= == !=（1.0/0.0，任一操作数缺失→None）；支持单个比较；不支持逻辑 `and/or/not`、链式比较、三元、赋值、属性、下标」。
- **与因子库区别**：因子库 `factors.json` 存**完整 factor 定义 + 元数据**（可直接添加当因子）；公式库 `formulas.json` 只存**公式片段**（需加入方案/编辑因子才成为因子）；两者独立，互不自动同步；AI 生成因子自动入的是**因子库**（不是公式库）。

### 9.3 完整示例：把 SuperTrend 加入方案

1. `因子工坊 → 因子公式` → 名称 `SuperTrend 趋势`、分类 `趋势`、说明；
2. 公式：`community("supertrend_atr", "SuperTrend", 10, 3)` → `校验`（通过）→ `预览`（迷你折线，注意 warmup 前段缺值）→ `保存到因子公式库`；
3. **快速路径（v5.1）**：`因子定义 → 添加因子`（`自定义公式`）→ 填公式/选择社区指标 → `在因子公式页中打开…` → 在公式页 `保存并添加为因子`（自动校验/存公式库/加入方案/保存方案，并返回因子定义）；若从 `编辑因子` 带入，则按钮为 `更新当前因子`（保留 id/启用状态/引用）。也可走原路径：右侧卡片 `加入当前方案`（自动生成 formula 因子并保存方案；或先 `载入` 改参数/改公式再保存）；
4. 到 `信号逻辑` 添加条件：`SuperTrend 趋势` `cross_above` 另一因子/数值（或用 `图形化关联` 多选右键设比较/AND/OR）；保存/保存并回测；
5. 回测注意：16k 根回测对每个标的每 bar 都计算社区公式，耗时随调用数与标数增长；先用小范围/单标的验证，再扩大。

---

## 10. 常见错误与排查

| 现象/错误 | 原因与处理 |
|---|---|
| Pine 元组解构报错（`[st]`/`[st,dir,extra]`） | 必须**恰好 2 个不同变量**：`[st, dir] = ta.supertrend(factor, atrPeriod)`（v5.1 已支持；顶层或 `if` 块内；`var [..]` 不支持） |
| Pine `[a, b] = close` 报「右侧必须为 ta.supertrend」 | 元组解构仅支持 `ta.supertrend(...)`；其它元组/数组/解构不支持 |
| Pine `atrPeriod`/`factor`/参数个数报错 | `ta.supertrend(factor, atrPeriod)`：factor 数值/表达式/input.float；atrPeriod 正整数常量/input.int/整数表达式；`10.5`/`0`/字符串 factor/1 或 3 个参数均报错；注意与社区 `community(..., atrLen, mult)` 参数顺序相反 |
| `x = ta.supertrend(...)` 后 `plot(x)` 全 None | 单变量接收得到元组而非 series；必须 `[st, dir] = ta.supertrend(...)` 解构，再用 `st`/`dir` |
| Pine `plot 的 color 仅支持 color.* 常量或 #RGB/#RRGGBB 字符串` | `plot(..., color=cond ? color.green : color.red)` 动态颜色不支持；用固定 `color.green`，或另用 `supertrend_direction`/副图 |
| Pine 报 `代码过长` / `行数过多` / `变量过多`（旧限制） | **v5.2.1（2026-12-28 最终重建；产品 1.0.0）已解除代码字符上限（`PINE_MAX_CODE_LEN=0`）并放宽结构上限**（旧 20,000 字符/1,200 行/120 变量/600 语句/5,000 节点/40 嵌套/8 秒作废）；当前 15s 预算、lines≤20,000、inputs≤200、vars≤5,000、statements≤20,000、nodes≤200,000、depth≤80；超时仍可能全 None |
| SMC Marks / 完整 Pine 校验报错 | v5.2 第 7 项已完整支持（`validate_pine` 通过 0 错误、可加入/绘制，§2.6）；历史：第 1 项仅解除字符上限时曾在第 252 行 `.` 报错——已解决。仍有错请对照 §2.8 不支持项（strategy/request/method/matrix/map/…；扩展路径不支持 ta.supertrend/元组）或看中文行号 |
| Pine `缺少 plot` / title 重复/过长 | 旧子集需 **1–6 个 plot**（title 1–16 且唯一）；完整扩展路径允许 **0 plot 纯绘图脚本**，plot 1–6 且标题唯一（不套旧 16 字符上限）；改短/去重 |
| Pine `第 N 行: …` 语法错 | 检查缩进（4 空格）、`:=` 与 `=`、`if/else if/else`、`var` 类型、字符串引号；逐行对照 §2 |
| Pine 评估结果全 `None`/空图 | 运行超 **15 秒**预算/运行错（返回全 None）；缩小 bars、减少调用；检查 `na` 传播/warmup。**纯绘图 SMC**：`evaluate_pine_indicator` 返回 `{}` 属正常（旧 API 兼容）；绘图看 `evaluate_pine_artifacts().drawings`/图表渲染；检查 `_paint_error` 与 `drawing_kinds` |
| 完整 Pine 绘图不显示/误裁 | 绘图仅 **overlay 主图**；确认 `pine_drawings.py` 渲染、`kind=overlay`、`has_drawings=true`、`drawing_kinds`；单个对象异常隔离不影响其他；移除指标应清 `_custom_pine_drawings` 缓存；回放按进度裁剪/预热 300 不显示；详见 §2.4/§2.6 |
| 完整 Pine 报 `不支持`（strategy/request/method/matrix/map/import/linefill/plotcandle…） | 属 §2.8 明确不支持；改用支持的绘图/数组/UDT/函数结构。扩展路径与 `ta.supertrend`/元组不可混用；只写旧子集（含 ta.supertrend）走旧解释器 |
| `community` 校验失败 | 未知 id/output、参数个数过多、传了变量/表达式/字符串、int 非整数/越界、float 越界；对照 §5 表与 §8；先写 `community("id","output",默认参数…)` |
| 社区指标加入图表失败 | 社区条目校验未通过（如旧模板）；`刷新` 社区库；用 `复制代码` 到编辑器修正后加入；或升级到修复后的版本 |
| JSON 导入报 `JSON 必须为单个指标对象（或 {indicators:[...]} 批量）` | 顶层数组需包成 `{"indicators":[...]}`；检查 UTF-8/逗号/引号 |
| `kind 必须为 overlay 或 oscillator` | 改成二者之一；量纲不匹配（RSI 用 overlay）会压扁价格轴 |
| `formulas` 为空/超过 3 条/name 重复 | 1–3 条；每条 name 1–12 字唯一；expr ≤300 |
| 因子公式报 `不支持的函数: community` / `未知变量: hl2` | 当前为旧版或未保存的旧公式；确认版本 v5.2.1（2026-12-28 最终重建；产品 1.0.0）/v5.1+、重启/更新到新构建；更新后的 `custom_formula` 才支持 |
| 因子公式比较报「比较仅支持单个运算符（a > b）；不支持链式比较」/「不支持的表达式语法: BoolOp」/「不支持的一元运算符」 | v5.1 仅支持**单个** `> >= < <= == !=`（返回 1.0/0.0；None 传播）；`a > b > c` 链式、`and/or/not`、`not (...)`、三元 `?:` 均不支持；拆成多个公式/因子，或用信号逻辑表达 AND/OR |
| 比较结果不是 0/1 而是 None | 任一侧为 warmup/`None`（如 MA20 前 19 根、社区 SuperTrend 前 9 根）→ 整根 None；这是预期行为，不是 0 |
| 因子公式报 `未知社区指标` / `输出不存在` | 输出名须为 plot title / formula name（区分大小写/中文空格）；如 `SuperTrend`、`趋势`、`ADX`、`+DI`、`-DI` |
| 公式库保存失败 `FORMULA_LIBRARY_INVALID`/`LIMIT` | 名称/公式/类别字数超限、公式计算全 None、200 条上限；看 `details.errors`；缩短/修正 |
| 公式库读取错误 `FORMULA_LIBRARY_READ_FAILED` | `formulas.json` 损坏；按提示恢复 `formulas.json.corrupt-<ms>` 备份或删除损坏文件（会新建空库）；不要直接改 `factors.json` |
| 加入方案后没有公式库条目 / 反之 | 二者独立；加入方案不会写入公式库；保存公式库不会自动加入方案 |
| 回测/预览全 None 或很慢 | warmup 不足（≥300 根）、社区公式调用多/16k 根×多标的；先缩小范围；检查表达式长度/节点限制 |

---

## 11. 安全、限制与免责声明

- **安全**：Pine 解释器（旧子集 + 完整 `pine_full`）无 `eval/exec`、无 Python/JS/文件/网络/命令/导入；仅白名单内置 + 脚本自身 UDT/函数；15s 预算/迭代限制；`ta.supertrend` 是内置确定性计算（无外部请求）；完整 Pine 的 `label/box/line/table/plotshape/bgcolor` 仅在原生主图渲染（不执行外部代码）；JSON 公式为安全 AST 白名单求值（比较仅返回 1.0/0.0）；社区库只读随包；AI 生成内容仅作候选，必须校验后才可加入；API Key 仅在 `设置 → 智能体 API` 配置，不在本文/日志/导出中泄露。不要运行来源不明的 Pine/JSON 文件；仍应自行检查公式含义。
- **参与范围**：自定义指标（社区/Pine/JSON/AI，含完整 Pine 的绘图指标）**仅显示/研究参考**，不参与策略、回测、因子、风控、下单；**formula 因子**（含 `community(...)`）参与信号/回测/风控/图形关联，会影响回测与（若用于实盘）交易决策；因子公式库只是存储，不自动加入方案、不自动保存方案（除卡片「加入当前方案」会保存方案）；AI 生成不自动保存/不自动回测。
- **数据/计算边界**：所有计算基于本地已加载 K 线（图表切片/回测 K 线/合成样例）；warmup/数据不足会显示 `na`/None；`community(...)` 运行期错误会输出全 None；Pine **15 秒**预算/20,000 bars 上限（**v5.2 起代码字符数不限**；逻辑行≤20,000、inputs≤200、vars≤5,000、语句≤20,000、节点≤200,000、嵌套≤80；完整 Pine 绘图对象每类约≤5,000、仅 overlay 主图）；单指标最多 6 plot（完整路径可 0 plot 纯绘图）；公式 ≤300 字、因子公式库 ≤200 条；不保证与 TradingView 或其它软件逐值一致（口径以本引擎为准）。
- **社区库/示例**：社区条目是**示例性技术指标**，不构成建议；参数默认值不代表适合所有市场/周期；TTM Squeeze、QQE、Elder Ray 等为近似实现；请自行验证。
- **AI**：输出可能错误、幻觉、不合规或过拟合；校验只保证引擎可计算，不保证合理/可盈利；真实模型调用会产生费用并发送描述/上下文到你所配置的第三方服务；请勿输入敏感信息。
- **回测/投资风险**：历史/合成/Paper 结果不代表未来；更长样本/更多因子/社区指标不等于更有效；必须样本外与多市场验证；AI/社区/自定义指标均不构成投资建议，据此交易风险自担。
- **确认清单**（使用前）：
  - [ ] 我理解图表自定义指标不参与策略/回测/下单；
  - [ ] 我理解因子公式和 `community(...)` 会参与策略/回测，需自行验证；
  - [ ] 我理解社区库/内置/示例/算法实现可能与其它平台有差异；
  - [ ] 我理解公式库与因子库独立，加入方案/保存方案不会自动双向同步；
  - [ ] 我理解 AI 输出需人工复核，且不保证盈利；
  - [ ] 我理解真实下单/set-leverage 仍未验收（v4.x 口径保留）。

---

## 12. 附：K 线本地缓存与回测本地优先（v5.0；与指标数据量/预热相关）

> 自定义指标/Pine/社区公式都在本地已加载 K 线上计算；v5.0 起回测与图表历史可复用本机 K 线缓存，减少重复网络取数；本节只列与指标/公式使用相关的要点，完整数据流见 01 §16.10、04 §7.2、05 §3.17。

- **缓存文件**：`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；结构 `{schema_version,source,symbol,timeframe,updated_at_ms,last_sync_ms,first_time,last_time,count,history_complete,bars:[[t,o,h,l,c,v],…]}`；紧凑 UTF-8 JSON、升序、按 time 去重；单文件 ≤300000 根，总缓存 ≤256MB（按 mtime 淘汰最旧、当前文件除外）；可整目录删除重建。
- **时间戳增量同步**：`last_time` 覆盖当前未收盘 bar 且 `now-last_sync_ms <= sync_interval_sec`（默认 **30s**）→ 直接用本地切片、**零网络**；过期但覆盖够（`count>=limit` 或 `history_complete`）→ 只拉近期 `gap+2` 根（含当前未收盘）按 time 合并（新覆盖同 time、未收盘 bar 更新）；首次/更早范围/损坏 → 原 OKX 分页/并行取全量并合并；全量后 `history_complete=true`，之后 `all` 只读盘 + 至多 1 次近期请求；损坏/版本不符忽略并 warning 回退网络；原子写、进程内单飞；配置 `data_sources.klines_cache`：`enabled`（默认 true）、`sync_interval_sec`（默认 30）、`max_bars`（300000）、`max_total_mb`（256）；`data_dir` 空不启用。
- **回测本地优先 + 时间区间**：BacktestTab 选 `开始时间`/`结束时间` → `下载/同步数据`（`prepare_backtest_data`，下载/增量同步到缓存）→ 本地数据状态就绪 → 运行；`run_backtest(start_time/end_time, data_mode:"local")` **只读本地**（不发网络；未就绪先同步）；区间内已收盘 K 线 **10–16000** 校验；报告 `区间`=所选区间；`bars`=实际已收盘根数。
- **仅已收盘 K 线**：回测自动剔除最新未完成 bar（`excluded_unfinished_bars`；本地缓存/实时源同样过滤；结束时间可选现在/未来，但只使用已收盘 bar）；`bars` 为剔除后的实际已收盘数；UI/日志提示 `已剔除最新未完成 K 线 N 根（回测仅使用已收盘 K 线）`。因此自定义指标/公式在回测中看到的最后一根一定是已收盘 bar，而图表实时显示仍含未收盘 bar（两者最新一根可能不同）。
- **性能**：K 线缓存/增量 + 并行范围扩至 **≤12h**（1m/5m/15m/1h/4h/6h/12h；1d 串行；`HISTORY_PARALLEL_MAX_TF_MS=12h`）；缓存命中 0/1 次近期请求；**实测**：9000×4h×2 冷 26.12s/热 1.40s、16000×15m×1 冷 27.19s/热 4.51s（均 <30s；4 标的 16k 冷启动受 OKX 限速约 65s，首次不可能 <30s；缓存命中后引擎约 12–15s 为 mock/估算，真实 16k×4 热未单独实测）；**首次下载仍受 OKX 公共限速**（1d 冷数据/更早全量需等待）；缓存只加速重复取数，不改变数据/策略/回测结果；TTL 内可能非最新，交易/实盘以交易所为准。
- **对指标/公式的影响**：数据长度不足（warmup）时 Pine/社区/公式输出 `na`/None；回测区间过滤后可能不足 300 根，SuperTrend 等需更大 warmup；`community(...)` 与 Pine 在每根已收盘 bar 上计算，16k×多标的会放大耗时；先用小样本/单标的验证，再扩大；缓存/区间不改变指标公式语义。

---

## 13. 策略工坊 v5.3：Pine 子进程安全与策略实验室（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

### 13.1 Pine capability token 与 seq 队列

- 子进程 spawn 后先进行一次性 capability token 握手；ACK 前**绝不反序列化 pickle**，token 不写日志，失败关闭连接并终止 worker。
- 请求以 `seq → request` 映射进入 deferred 队列，支持乱序完成排空、逐请求超时与失败回退，避免多指标共用单 pending 槽卡住。
- 这降低本地未授权 TCP/反序列化与并发卡住风险，但不改变 Pine 语法/计算边界；仍只运行可信脚本。

### 13.2 策略实验室

- 策略工坊因子编辑器新增 `min/max/step` + `search_space`；`native/strategy_search.py` 与 `contracts/strategy.py` 统一展开/校验。
- 四标签：参数寻优、前向验证、组合/多腿回测、逐笔/订单流回放；AI 自动对照执行本地 top→AI→同上下文回测→多轮单调最优，**不自动保存/下单**。
- 回放使用后端 normalized events；真实事件不足禁止静默合成；ratio→pct；订单流溢出显式报错。组合腿去重并绑定 payload/result SHA256。
- API：`POST /api/strategy/optimize|forward|portfolio|replay|ai-auto`；Bridge：`optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`；`save_result=false` 默认。

### 13.3 验证

- pytest **906 passed / 125.38s，0 失败**；策略 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150；性能无实质回退。
- 报告：`reports/v5.3-decoupling/`；补丁：`patches/strategy-lab-v5.3/`（解耦后 39 文件快照）。真实下单/私有交易、真实 set-leverage、安装/卸载仍未验收。

---

## 14. TradingFlow V5.5 Pine 兼容边界（未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

### 14.1 标准库与 strategy

- `tradingflow/indicators/pine_stdlib.py`：273 项覆盖 **full 117 / partial 117 / unsupported 39**；unsupported 在静态校验期返回中文错误，严格评估也抛错，不静默返回伪数值。
- `tradingflow/indicators/pine_strategy.py`：`strategy()` entry/order/close/exit/cancel、下一 bar 撮合、佣金/tick 滑点、pyramiding/default_qty、部分平仓、撤单、权益曲线、交易/订单列表、绩效指标与 RiskManager。
- **不是 TradingView 全量 Pine 编译器/经纪商模拟器**；完整清单、样例与边界见 [pine-compatibility.md](../reports/v5.5/pine-compatibility.md)。

### 14.2 request.security 与语法增强

- `request.security` 支持离线多 symbol、多周期、动态 symbol/timeframe、`lookahead`/`gaps`；默认 `lookahead_off + gaps_off`，仅使用已确认高周期 bar。
- 动态 input、tuple/map、数组动态下标、函数 `return` 与复杂脚本兼容增强；原有 UDT/循环/绘图/SMC 行为保留。
- 兼容增强不等于消除未来函数；仍须检查 HTF/LTF、lookahead、未收盘 bar 与回放上下文。

### 14.3 绘图/多图/响应式

- 新绘图工具与 JSON 模板、多品种 overlay、1/2/4 图网格、detach 跨屏、隐藏格停轮询；动态覆盖层不破坏底图缓存。
- 响应式覆盖 1366×768/1536×864/1920×1080/1180×720 与 DPR1.0/1.25/1.5；watchlist 默认 220/范围 200–204。

### 14.4 命名与验证

- TradingFlow/tradingflow/TRADINGFLOW；新数据目录 `%LOCALAPPDATA%\TradingFlow`，旧环境变量/目录仅兼容回退；新 Logo 资源见 `assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`。
- 第二轮源码解耦后全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；V5.5 功能阶段为 Pine 199、绘图/网格/生命周期 132、响应式 69，此前 T1–T26 915/915。

### 14.5 源码解耦（第二轮，2026-12-29）与 Pine 模块路径

> 本节为第二轮源码解耦后的最新口径；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP；48 图不变。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **Pine 模块路径**：`tradingflow/indicators/pine_full.py` **6,606 → 652 行**（-90.1%），拆为 `pine_parser.py`（2,891 行：词法/语法/类型分析）与 `pine_runtime.py`（3,144 行：运行时、TA、绘图对象）；`pine_engine.py` **2,368 → 1,420 行**，解析器移至 `pine_engine_parser.py`（1,030 行）。`pine_full.py → pine_parser.py → pine_runtime.py`，parser 不依赖 runtime/full；`pine_engine.py → pine_engine_parser.py`。
- **兼容性**：`pine_full.py`、`pine_engine.py` 回导全部被移动名字，`__all__` 不变；旧 import 路径、Pine 校验/评估入口、自定义指标/因子公式行为均不变。扩展或脚本应继续从原公共模块导入，不要把 `pine_parser`/`pine_runtime`/`pine_engine_parser` 当作新的稳定公共 API。
- **语义不变**：本轮不新增/修改 Pine 语法、标准库覆盖、`strategy()` 撮合、`request.security`、绘图对象或扩展路径限制；`pine_stdlib.py` 273 项（full 117/partial 117/unsupported 39）与 V5.5 已知边界不变。**不是 TradingView 全量 Pine**，完整清单见 [pine-compatibility.md](../reports/v5.5/pine-compatibility.md)。
- **风险/边界**：被移动类/函数 `__module__` 指向新模块；外部若按 `__module__` 做序列化/分派/白名单需复核；被移动函数内部从新模块全局解析依赖，若 monkeypatch 已移动的 parser/runtime helper，应改 patch 其新所属模块并回归；`pine_parser.py`/`pine_runtime.py` 仍较大，继续拆分需兼容性测试前提。
- **验证**：compileall 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 293 项；14 个重构模块独立 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。

- **附带修复（不改变 Pine 语义）**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。

---

### 附：快速参考

- **Pine 最小模板**：`//@version=6` + `indicator("名字", overlay=true)` + `plot(...)`（1–6 个；静态颜色）。
- **JSON 最小模板**：`{"name":"…","kind":"oscillator","formulas":[{"name":"线名","expr":"ema(close,9)-ema(close,21)"}]}`。
- **SuperTrend 调用**：`community("supertrend_atr", "SuperTrend", 10, 3)`；方向 `community("supertrend_direction", "趋势", 10, 3)`。
- **SuperTrend 官方 Pine**：`[st, dir] = ta.supertrend(factor, atrPeriod)`（factor 在前！`direction=-1` 上升、`+1` 下降；warmup 前 `atrPeriod-1` 根 `st/dir=na`）；完整样例见 §3.1。
- **公式比较（v5.1）**：`close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close` → `1.0/0.0`；任一侧 `None` → `None`；禁 `and/or/not`、链式、三元。
- **入口**：`指标` → 自定义指标中心 / 社区指标库 / Pine·JSON 编辑器；`因子工坊` → `因子公式` / `因子定义` 的公式库下拉。
- **指引文件**：`docs/CUSTOM_INDICATORS_GUIDE.md`（本文件；`帮助 → 自定义指标`、编辑器/因子公式页均有链接）。
