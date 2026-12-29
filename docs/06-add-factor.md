# 06 · 因子、指标与策略教程

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 Pine/策略教程见 §6.16（含第二轮源码解耦 §6.17）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；策略实验室教程见 §6.15。

> 适用版本：TradingFlow · 交易终端 1.0.0（**原生改版重建**；因子工坊为 PySide6 原生窗口 `FactorStudioDialog`，不再是 Web 页面）。
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；本轮对回测/调参的影响见 §6.14。
>
> 本文教你：写一个方案 → 用内置或外部指标做因子 → 写条件/嵌套逻辑 → 在**原生因子工坊**里操作 → 回测调参 → 避开未来函数与过拟合。  
> 本文中的收益/交易数示例全部来自**合成演示数据**或仅用于说明阈值形式，**不构成投资建议，也不代表真实收益**。实盘风险见 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)。
>
> **自动化 API 说明**：本文的 `POST /api/...` 命令只在 `--no-open` / `--api` 无界面自动化模式下可用；原生窗口不监听 HTTP。日常编辑/回测请在原生因子工坊与回测报告页完成（功能等价）。

## 1. 先理解四个概念

```
指标 Indicator  ──(参数)──▶  因子 Factor  ──(阈值/比较)──▶  信号 Signal  ──▶  方案 Scheme
（一条数值序列）             （方案内唯一 id）           （long_entry 等）       （可回测/可实盘）
```

- **指标**：一段与 K 线等长的数值序列（如 EMA(9)、RSI(14)、资金脉冲）。内置 10 个 + 可外部接入。
- **因子**：方案里的一个命名输出（如 `ema_fast`、`rsi14`），由“指标 + 参数 + 是否启用”组成；`id` 在方案内唯一，其他条件通过 `left`/`right.factor` 引用它。
- **信号**：对因子做比较/交叉/逻辑组合，得到 4 个布尔标志：`long_entry`、`short_entry`、`long_exit`、`short_exit`。至少有一个入场信号。
- **方案**：因子 + 信号 + 标的/周期/描述等，保存为 JSON；可导入导出，可回测，可在 live 模式被自动策略使用（仅当 armed + auto）。

执行规则（必须记住）：

- 回测用 bar `i-1` 的**已收盘**信号，在 bar `i` 的**开盘价**执行（加滑点/手续费）；不会用当根收盘后才知道的信息去成交当根开盘。实盘只在**新收盘 bar** 上评估，**启动后首轮评估只观察、不发单**。
- 因子 `enabled:false` 不参与计算；信号不得引用禁用或不存在的因子（校验会报错）。
- `flags` 是执行依据，`action` 只是展示；`long_entry` 与 `short_entry` 同时为真时视为冲突，空仓忽略；持多遇到 `short_entry` 且 `allow_reversal=true` 时先平多再开空；`long_exit` 只平多，`short_exit` 只平空。
- 指标 warmup 阶段值为 `null`；`cross_*` 在相邻两根都非空且满足穿越时为真，否则 False。**warmup 不够时不会误触发**，但可能长期没信号。

## 2. 内置指标与阈值示例

内置指标位于 `tradingflow/indicators/builtin.py`；参数范围由 `IndicatorService.validate_params` 校验（越界会在保存/回测前报错）。

| 指标 id | 参数（默认；范围） | 输出含义 | 常见用法（示例，非建议） |
|---|---|---|---|
| `sma` | `period=20`（1–500）、`source="close"` | 简单均线 | 价格在均线上/下；`close` 与 `sma` 比较需 `sma` 作为因子，价格不是因子（可用 `roc`/`bb_percent_b` 等代替，或比较两条均线） |
| `ema` | `period=20`（1–500）、`source="close"` | 指数均线 | 快慢线交叉（`cross_above`/`cross_below`）；趋势过滤 |
| `rsi` | `period=14`（1–200）、`source="close"` | 0–100 | 超买/超卖阈值（如 ≥70 / ≤30）、50 轴方向过滤 |
| `atr` | `period=14`（1–200） | 平均真实波幅（价格单位） | 波动过滤；不同标的 ATR 绝对值不同，阈值需按标的/行情调整（或改看 `bb_width` 相对值） |
| `macd_hist` | `fast=12`（1–200）、`slow=26`（2–300）、`signal=9`（1–200） | MACD 柱（价格单位） | 柱由负转正/正转负；零轴上下 |
| `bb_percent_b` | `period=20`（2–500）、`mult=2.0`（0.1–10） | %B：0=下轨、1=上轨、0.5=中轨 | 均值回归：≤0.1 超卖、≥0.9 超买；突破：上穿 1/下穿 0（注意“轨道”会随行情扩张） |
| `bb_width` | `period=20`（2–500）、`mult=2.0`（0.1–10） | (上轨−下轨)/中轨 | 波动收窄/扩张（挤压突破）；阈值因标的与周期而异 |
| `vwap` | `period=20`（0–1000；0=累计） | 滚动 VWAP（价格单位） | 价格相对 VWAP；与 `sma` 类似，需用其他因子表达“价格在 VWAP 上” |
| `volume_ratio` | `period=20`（1–500） | 当前量 / 均量（含当前根） | 放量确认：≥1.1 / ≥1.5；缩量：≤0.7 |
| `roc` | `period=12`（1–500）、`source="close"` | 变动率（%） | 动量：≥0 / 上穿 0；阈值按周期/标的调整 |

`source` 可选：`close/open/high/low/hl2/hlc3/ohlc4/volume`（`macd_hist`/`atr`/`bb_*`/`volume_ratio` 不使用 `source` 或仅用于 close 计算）。

### 2.1 内置指标示例方案（可直接改成 JSON 导入）

**A. 布林回归（与默认 `mean_reversion` 类似，15m）**：

```json
{
  "id": "my_bb_reversion", "name": "我的布林回归", "timeframe": "15m",
  "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP"],
  "factors": [
    {"id": "bb_pct_b", "name": "布林 %B(20,2)", "kind": "builtin", "indicator": "bb_percent_b", "params": {"period": 20, "mult": 2.0}, "enabled": true},
    {"id": "rsi7", "name": "RSI(7)", "kind": "builtin", "indicator": "rsi", "params": {"period": 7, "source": "close"}, "enabled": true},
    {"id": "vol_ratio", "name": "量比(20)", "kind": "builtin", "indicator": "volume_ratio", "params": {"period": 20}, "enabled": true}
  ],
  "signals": {
    "long_entry":  {"all": [{"left": "bb_pct_b", "op": "<=", "right": 0.08}, {"left": "rsi7", "op": "<=", "right": 32}]},
    "short_entry": {"all": [{"left": "bb_pct_b", "op": ">=", "right": 0.92}, {"left": "rsi7", "op": ">=", "right": 68}]},
    "long_exit":   {"any": [{"left": "bb_pct_b", "op": ">=", "right": 0.50}, {"left": "rsi7", "op": ">=", "right": 55}]},
    "short_exit":  {"any": [{"left": "bb_pct_b", "op": "<=", "right": 0.50}, {"left": "rsi7", "op": "<=", "right": 45}]}
  }
}
```

**B. 趋势跟随（EMA 交叉 + RSI + 量比，5m/15m）**：

```json
{
  "id": "my_ema_trend", "name": "我的 EMA 趋势", "timeframe": "15m",
  "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP"],
  "factors": [
    {"id": "ema_fast", "name": "EMA(9)", "kind": "builtin", "indicator": "ema", "params": {"period": 9}, "enabled": true},
    {"id": "ema_slow", "name": "EMA(21)", "kind": "builtin", "indicator": "ema", "params": {"period": 21}, "enabled": true},
    {"id": "rsi14", "name": "RSI(14)", "kind": "builtin", "indicator": "rsi", "params": {"period": 14}, "enabled": true},
    {"id": "vol_ratio", "name": "量比(20)", "kind": "builtin", "indicator": "volume_ratio", "params": {"period": 20}, "enabled": true}
  ],
  "signals": {
    "long_entry":  {"all": [
      {"left": "ema_fast", "op": "cross_above", "right": {"factor": "ema_slow"}},
      {"left": "rsi14", "op": ">=", "right": 50},
      {"left": "vol_ratio", "op": ">=", "right": 1.05}
    ]},
    "short_entry": {"all": [
      {"left": "ema_fast", "op": "cross_below", "right": {"factor": "ema_slow"}},
      {"left": "rsi14", "op": "<=", "right": 50},
      {"left": "vol_ratio", "op": ">=", "right": 1.05}
    ]},
    "long_exit":  {"any": [{"left": "ema_fast", "op": "cross_below", "right": {"factor": "ema_slow"}}, {"left": "rsi14", "op": "<=", "right": 42}]},
    "short_exit": {"any": [{"left": "ema_fast", "op": "cross_above", "right": {"factor": "ema_slow"}}, {"left": "rsi14", "op": ">=", "right": 58}]}
  }
}
```

**阈值不是魔法数字**：上面只是“可运行的起点”。同样的 32/68、0.08/0.92 在 5m 与 1d、BTC 与 DOGE、合成数据与真实数据上表现可能完全不同；请用独立样本验证，不要只挑“最好看”的参数。

**阈值写法提示**：

- 数值阈值直接写 `"right": 32`；与另一因子比较写 `"right": {"factor": "ema_slow"}`；不要写表达式字符串（如 `"right": "ema_slow*1.01"` 不支持）。
- “价格站上均线”不能直接写 `left: "close"`（`close` 不是因子）。可用两条 EMA 的相对关系、`roc > 0`、`bb_percent_b > 0.5` 来表达；也可以把 `sma` 的 `period` 设为 `1`（`SMA(1)` 等于 `close`）作为“收盘价代理因子”，再与 EMA 比较（例如 `price_proxy > ema20`）；需要原始价格/复杂表达式时写一个外部指标（§5）。
- 交叉类条件比 `>` 更容易产生“刚发生”的信号，但需要至少两根有效值，且会减少交易频率；`>` 是状态条件，会持续为真（在持有时通常由 `long_exit`/反手处理）。
- 阈值太宽会频繁交易，手续费/滑点可能吞掉全部收益；太窄会几乎没有交易（结果里 `total_trades=0` 不代表策略好）。

## 3. 条件 JSON 的嵌套逻辑

### 3.1 语法

- 组合：`{"all":[...]}`（全部真）、`{"any":[...]}`（任一真）、`{"not": cond}`；可任意嵌套。
- 叶子：`{"left":"factor_id","op":">"|">="|"<"|"<="|"cross_above"|"cross_below","right": <number> | {"factor":"factor_id"}}`。
- `signals` 的键只能是 `long_entry / short_entry / long_exit / short_exit`；至少一个入场。
- 信号条件不允许引用不存在或 `enabled:false` 的因子；`left`/`right.factor` 必须是已定义因子 id。

### 3.2 完整嵌套示例

做多：EMA 金叉，且（RSI 在 45–70 或 量比 > 1.2），且不是“RSI 极端超买”，且 `atr14` 不超过某阈值；做空对称：

```json
{
  "long_entry": {
    "all": [
      {"left": "ema_fast", "op": "cross_above", "right": {"factor": "ema_slow"}},
      {"any": [
        {"left": "rsi14", "op": ">=", "right": 45},
        {"left": "vol_ratio", "op": ">", "right": 1.2}
      ]},
      {"not": {"left": "rsi14", "op": ">", "right": 70}}
    ]
  },
  "short_entry": {
    "all": [
      {"left": "ema_fast", "op": "cross_below", "right": {"factor": "ema_slow"}},
      {"any": [
        {"left": "rsi14", "op": "<=", "right": 55},
        {"left": "vol_ratio", "op": ">", "right": 1.2}
      ]},
      {"not": {"left": "rsi14", "op": "<", "right": 30}}
    ]
  },
  "long_exit": {
    "any": [
      {"left": "ema_fast", "op": "cross_below", "right": {"factor": "ema_slow"}},
      {"left": "rsi14", "op": "<=", "right": 42}
    ]
  },
  "short_exit": {
    "any": [
      {"left": "ema_fast", "op": "cross_above", "right": {"factor": "ema_slow"}},
      {"left": "rsi14", "op": ">=", "right": 58}
    ]
  }
}
```

> 上面的 `atr14` 阈值示例（如 `<= 3.5`）在不同标的/周期上没有可比性，故未放入可运行示例；若要过滤波动，建议用相对指标（`bb_width`、`atr/close` 需外部指标）并按标的分别调。**所有阈值都只是示例，不保证有效。**

### 3.3 常见校验错误（原生因子工坊保存/校验时展示；自动化模式 `POST /api/schemes/validate` 返回中文列表）

| 错误信息（示例） | 原因/修复 |
|---|---|
| `方案 id 非法：需为 2–48 位小写字母、数字、下划线或连字符…` | 修改 `id`；不能有空格/大写/中文 |
| `因子 id 非法` / `因子 id 重复` | 改为 `^[a-z][a-z0-9_]{1,31}$` 且唯一 |
| `引用了未知指标：xxx` | 检查 `indicator` 拼写；外部指标需在 `indicators.json` 注册且 id 匹配 |
| `参数非法：…` | 对照 §2 范围；参数类型（int/float/select）与取值域；`select` 的 `source` 值需合法 |
| `kind=... 与指标注册类型不一致` | 内置指标用 `"builtin"`；外部指标用 `"external"`（或传输名），不确定时删掉 `kind` 让引擎推断 |
| `信号引用了停用/不存在的因子` | 启用该因子或改条件；或删除对它的引用 |
| `signals 必须至少包含一个入场条件` / `至少有一个入场` | 添加 `long_entry` 或 `short_entry` |
| `未知标的` | `symbols` 只能使用 `symbols.json` 中的标的 |
| `timeframe 非法` | 仅 `1m/5m/15m/1h/4h/1d` |
| `enabled 必须为布尔值` / `tags 必须是字符串数组` | JSON 类型修正（`true/false` 不能加引号） |

### 3.4 导入/导出与冲突

- 示例：`examples/schemes/example_ema_rsi.json` 是 `{"format":"tradingflow.scheme.v1","exported_at":"...","scheme":{...}}` 包装；导入接口也接受裸 scheme。PowerShell 示例见 `examples/schemes/README.md`。
- 同 `id` 已存在：`overwrite=false` → **409 `SCHEME_EXISTS`**，不修改已有方案；原生界面导入时会提示是否覆盖；确认后覆盖。覆盖前先导出备份。
- 导入后保存到 `<data_dir>/config/schemes/<id>.json`；若它是当前 active 方案，会热重载（以接口返回/界面为准）；若当前 live 且 auto 开启，按安全策略可能关闭 auto，请留意提示。原生界面导入/导出/设为当前/删除保护等入口见 §4。

## 4. 策略工坊操作（原生 Qt 对话框）

> 入口：主窗口热键 `G`，或底部「策略因子」→「策略工坊」。对话框标题 `策略工坊 · TradingFlow`，按 `Esc`/「关闭」退出（有未保存修改会确认）。本版因子工坊是 **PySide6 原生窗口 `FactorStudioDialog`**，不再是 Web 页面；所有改动仍走 `NativeBridge` → `AppController`/`FactorRepository`，与自动化 API 共用同一校验与存储。

### 4.1 界面布局

- **顶部**：`FACTOR STUDIO / 因子工坊`；当前方案（`● 当前方案` + 名称/ID）、编辑中徽标、**`AI 优化`（v4）**、`关闭`。
- **左侧「方案库」**（`N 个方案`）：`＋ 新建方案`、`导入方案`、`导出当前`、`设为当前方案`、`删除当前`；方案卡列表（名称/ID/周期/标的数/因子数/是否当前，`草稿` 状态）；切换前若有未保存修改会确认放弃。
- **编辑区**：
  - 方案信息卡：方案名称（≤80）、方案 ID（`^[a-z0-9][a-z0-9_-]{1,47}$`）、周期下拉（`1m/5m/15m/1h/4h/1d`）、`启用` 复选框、描述、标签（逗号分隔）、标的 chips（6 个永续标的，至少选 1 个）。
  - 四个标签页：`因子定义` / `信号逻辑` / `JSON 源码` / **`图形化关联`（v4，第 4 个；JSON 仍第 3 个）**。
- **底部**：草稿状态（已保存/未保存）、`保存方案`（`Ctrl+S`）、`保存并回测`、状态消息；校验失败时顶部红色错误条列出中文错误并可定位。

### 4.2 因子定义

1. 切到 `因子定义` → 点 `＋ 添加因子`；弹 `编辑因子` 对话框：
   - **v4.1**：`因子定义` Tab 另有 **`✨ AI 生成因子`**（AI 对话框）；`编辑因子`/`添加因子` 对话框含 AI 区（描述 4–500/示例/名称/`AI 生成因子`/`本地演示生成（非 AI）`）；`因子类型` 可选 **`指标因子（内置 / 外部）`** 或 **`自定义公式（DSL） · 可 AI 生成`**（formula 模式见 §4.8）。
   - `显示名`（如“快线 EMA(9)”）、`输出变量 ID`（小写字母开头，2–32 位，方案内唯一；重命名会同步条件中的引用）；
   - `指标` 下拉（内置 10 个 + `indicators.json` 中已注册的外部指标，按内置/外部分组）；选中后显示指标说明与参数表单；
   - 参数 schema 动态表单（`int/float/select`，带 min/max/step/options；越界/非法会提示；不合法时不能提交）；
   - `启用该因子`（`enabled:false` 不参与计算，条件不得引用）。
2. 因子卡显示名称/ID/指标/参数摘要/启用开关；可 `编辑` / `删除`；删除被条件引用的因子会提示并清理引用（或要求先改条件）；修改后草稿标记“未保存”。视觉编辑操作会即时更新 `JSON 源码`（未手动改过 JSON 时）。

### 4.3 信号逻辑（ALL / ANY）

- 四个信号组：`long_entry`、`short_entry`、`long_exit`、`short_exit`；每组可选 `ALL`（全部满足）或 `ANY`（任一满足），至少配置一个入场信号。
- `添加条件` → 条件行：左因子下拉、操作符（`>` `>=` `<` `<=` `cross_above` `cross_below`）、右值类型（数值 / 另一因子）→ 对应输入框。条件行可修改、删除；切换 `ALL/ANY` 不会丢已有条件。
- 条件中引用的因子必须在当前方案中已定义且 `enabled:true`；停用/删除被引用因子会在保存时被校验拒绝 / 由界面提示。
- **高级嵌套**（`not`、`all` 里套 `any` 等）：信号逻辑页会显示 `高级嵌套` 标记与只读预览，并提示到 `JSON 源码` 或 **`图形化关联`（v4）** 编辑；信号逻辑页本身不改写该组条件、保存时原样保留。v4 的图形化关联支持任意嵌套 `all/any/not` 的拖拽/Inspector 编辑，但非标准/无法识别的条件节点仍只读保留（提示到 JSON 源码修改）。
- **v4.1 formula 因子**：条件 `left` 可引用 formula 因子 ID（与其它因子相同）；`right: {"factor": ...}` 也可引用 formula 因子；`cross_*`、阈值等规则不变；formula 因子被引用后参与信号/回测/图形关联；`enabled:false` 仍不得引用。

### 4.4 JSON 源码

- `JSON 源码` 页是完整方案 JSON（带行号编辑，占位“在此编辑完整方案 JSON…”）；支持 `格式化`（2 空格缩进，不改草稿）与 `从源码应用到草稿`（`Ctrl+Enter`；解析 + 基本结构校验后写回表单）。
- 语法错误显示行列号；`JSON 源码` 与表单草稿不一致时会提示“未应用”；保存/保存并回测前若 JSON 有未应用修改，会询问 **应用源码并继续 / 忽略源码修改 / 取消**。
- 嵌套 `all/any/not`、复杂条件、`cross_*`、`right: {"factor": ...}` 等均在此维护；字段约束见 §3 与 [03-extension-interfaces.md](03-extension-interfaces.md) §5。
- 修改 JSON 里的 `id` 不会自动改草稿 ID（以 `id` 字段为准）；`id` 必须符合规则且不能与方案库中其它方案冲突（除非覆盖导入）。

### 4.5 保存、保存并回测、设为当前、删除保护

1. `保存方案`：前端基础校验 → 后端 `validate_scheme` → `save_scheme`。校验失败显示中文错误（草稿保留、不落盘）；保存成功后写 `<data_dir>/config/schemes/<id>.json`、刷新方案库。新建方案保存后会自动设为当前方案（`select_scheme`）。
2. `保存并回测`：
   - 若当前是实盘模式且已武装/自动交易运行，会先确认“会停止实盘引擎并切换到回测模式，实盘总开关与自动交易将复位关闭”；
   - 然后校验 → 保存 → 设为当前 → `set_mode("backtest")` → `run_backtest`（含方案 symbols/timeframe）→ 关闭工坊并通知主窗口刷新；
   - 切回测模式失败或回测失败时会保留错误提示（方案已保存/当前已切回测），可在回测报告重试。**这不会自动恢复之前的 armed/auto。**
3. `设为当前方案`：要求当前方案已保存且无未保存修改；成功后更新 `runtime_state.json`，策略/回测/图表标记跟随刷新。切换当前方案后，实盘自动交易是否需重新开启以后端安全策略与日志/提示为准。
4. `删除当前`：确认“此操作不可撤销”；后端保护：当前 active 方案不可删（`ACTIVE_SCHEME`）、最后一套方案不可删（`LAST_SCHEME`）；失败显示错误，成功后自动载入下一方案/新建草稿。
5. `导出当前`：需已保存且无未保存修改；默认保存到 `<data_dir>/exports/<id>.tradingflow.json`（UTF-8、中文不转义）；也可另存 `.json`。导出为 `{"format":"tradingflow.scheme.v1","exported_at":...,"scheme":{...}}` 包装。
6. `导入方案`：选择 `.tradingflow.json` / `.json`（wrapper 或裸 scheme）；解析错误显示行列号；服务端校验失败显示中文错误列表；若 `id` 已存在（409 `SCHEME_EXISTS`）弹窗询问“是否覆盖已有方案？”——选“是”才 `overwrite=true` 覆盖，选“否”取消；覆盖前建议先导出备份。导入成功后载入编辑并刷新方案库。
7. `＋ 新建方案`：生成默认草稿（EMA9/EMA21/RSI14 + 多空交叉示例，ID/名称可改）；保存前不落盘；切换/关闭前有未保存修改会确认放弃。

> **提示**：保存并回测会切换到回测模式（模式切换会解除武装并关闭自动交易）；方案校验/回测失败不会自动丢弃草稿。因子工坊只是编辑/验证工具；**策略是否有效必须在样本外验证**；默认 `mean_reversion` 是合成数据演示，不等于真实可盈利策略。自动化 API 的等价接口见 03 §5（`POST /api/schemes/validate`、`POST /api/schemes`、`POST /api/schemes/import`、`POST /api/backtest/run` 等；仅 `--no-open/--api` 模式可用）。

### 4.6 AI 优化（v4，仅建议、不自动保存）

- 因子工坊顶部 **`AI 优化`** 打开 `AI 优化方案` 对话框（约 920×760，最小 760×560；`提案不自动保存` 徽标）。显示当前草稿方案/ID；可选 **`优化目标`**（≤500 字；留空由 AI 自行判断）与 **`参考最近回测结果`**（无最近回测时提示可不参考直接优化）。
- `开始 AI 优化` → `bridge.ai_optimize_scheme({scheme, instruction, backtest?})` → 返回 `proposal.{scheme,summary,changes,warnings}`、`base_scheme_id/model/elapsed_ms/generated_at`；界面显示**摘要**、**变更列表**（对象/字段/原值→新值/理由）、**warnings**、拟议方案概览/可折叠 JSON。
- **`应用到草稿`**：只把提案合并进当前草稿（**保留当前方案 id**；不自动保存、不自动回测、不下单；校验失败不改草稿）；之后仍需你自行检查并点 `保存方案` / `保存并回测`。`放弃`/`关闭` 不改草稿。**AI 不得改方案 id**；后端对提案做硬校验（`schema_version=1`、未知指标/因子引用、非法 op、非有限 right、参数越界、signals 结构等拒绝）；输出不合法时最多让模型修复 1 次。
- **未配置 AI**：提示去 设置 → 智能体 API；另有 **`本地演示优化（非 AI）`**（相同 payload + `demo:true`；后端确定性微调 RSI 周期/布林倍数/RSI 阈值，兜底仅加演示标签/说明；界面顶部 `本地演示提案（非真实 AI 模型）`、warnings 标注；**非真实 AI 输出**）。
- 发送给 AI 的是**当前草稿方案快照 + 优化目标（可选）+ 最近回测摘要（可选）**；**不含 API Key/凭证**；AI 仅提供建议，不构成投资建议；应用后请自行重跑回测验证。

### 4.7 图形化关联（v4，第 4 个 Tab）

- 画布左侧为当前方案的 **因子/指标节点**（含名称、因子 ID、指标名），右侧为当前显示的 **信号条件树**：4 个信号根 `long_entry`/`short_entry`/`long_exit`/`short_exit`（按钮：`多头入场`/`空头入场`/`平多`/`平空`，带条件数；可多选；`总览` 同时显示四组）；根 → `ALL`/`ANY`/`NOT` 组 → 条件叶子（`left op right`）；连线根→组→叶子、叶子→因子（**蓝实线**左因子引用、**橙虚线**右因子引用），选中高亮。
- **拖动**：拖**因子节点**到叶子 → 设置该叶子左因子（改关联指标）；拖**叶子**到另一个组/根 → 重新归属（保持其它条件顺序；拖到 NOT 组替换其唯一子条件）；拖到因子节点也可设置左因子；节点可自由拖动，连线跟随。
- **工具栏**：`＋ 添加条件`、`＋ ALL 组`、`＋ ANY 组`、`＋ NOT 组`、`删除选中`、`自动布局`、`重置视图`；**双击 ALL/ANY 组或根**切换组合方式。
- **Inspector（右侧）**：选中叶子 → 左因子、操作符（`>` `>=` `<` `<=` `cross_above` `cross_below`）、右值类型（数值/因子）、数值/右因子，`应用修改`；选中组 → ALL/ANY/NOT；选中根 → ALL/ANY 包裹/切换；选中因子节点 → 只读显示指标/参数/引用次数（增删改到 `因子定义`）。非标准条件节点只读，提示到 `JSON 源码` 修改。
- **一致性与范围**：所有修改构造新 `signals` 后写 `draft.signals`，同步 `信号逻辑`、`JSON 源码`、因子引用/统计与图谱；**保留未显示的其它信号键与未知结构**；支持任意嵌套 `all/any/not`（>24 层或 >600 节点只读截断）；all/any 允许为空（保存时由既有校验报错）；NOT 恒只有一个子条件。**不破坏现有 JSON/保存/校验与旧信号卡“高级嵌套”提示**；保存仍走既有校验/保存流程（`保存方案`/`保存并回测`）。

### 4.8 AI 生成自定义因子（v4.1，`kind:"formula"`）

- **入口**：因子工坊 → `因子定义` Tab 右上 **`✨ AI 生成因子`**（`＋ 添加因子` 左侧）→ `AI 生成因子` 对话框（`FactorEditDialog` AI 模式，约 920×960，`AI FACTOR GENERATOR`）；普通 **`＋ 添加因子` / 编辑因子** 对话框也有同一 AI 区。
- **AI 区**：`因子描述（4–500 字）`（3 个可点击示例：`动能差值` / `RSI 动量` / `波动率占比`）、`名称（可选，≤24）`、`AI 生成因子`（复用 设置→智能体 API 的 OpenAI 兼容配置）、**`本地演示生成（非 AI）`**（未配置/失败可用；`local-demo` 标注）；生成结果展示 **生成思路（rationale）/ 警告（warnings）/ 公式预览**，并自动填入名称、输出变量 ID、公式、说明；可**手改公式**后点 `添加因子`/`保存修改`。**只填表，不自动加入方案/不保存/不自动回测**；未配置 AI 时不会用本地结果冒充 AI；发送给 AI 的是描述/名称/已有因子 ID，不含 Key/凭证。
- **生成 API**：`bridge.ai_generate_factor({description 4–500, name?≤24, existing_factor_ids?, demo?})` → controller `generate_custom_factor` → `ai_studio.generate_factor`；返回 `{ok, factor:{id,name,kind:"formula",formula,description,enabled:true,source:"ai"}, rationale, model, elapsed_ms, generated_at, warnings, demo}`；失败/不合规让模型修复 **1 次**（`AI_INVALID_FACTOR` / `AI_INVALID_RESPONSE` / `AI_NOT_CONFIGURED` / `AI_TIMEOUT` / `AI_REQUEST_FAILED`）；本地演示 `demo:true`、`model=local-demo`、warnings 标注，UI 表单 `source=local-demo`；ID 自动去重（`ai_`/`demo_` 前缀）。
- **因子 JSON（formula）**：`{id, name, kind:"formula", formula, description?, enabled, source}`；`id` 2–32 位（`^[a-z][a-z0-9_]{1,31}$`，唯一）；`name`≤80（AI 建议≤24）；`formula` ≤300 字符单行；`description` ≤500；`source` `user`/`ai`/`local-demo`；**不得提供 `indicator` 或非空 `params`**。旧式 `{kind:"builtin"/"external", indicator, params}` 流程完全不变；`kind` 省略但带非空 `formula` 亦按 formula 识别（推荐显式 `kind:"formula"`）。
- **安全 DSL（与 AI 自定义指标同引擎 `custom_formula.py`；全部本地计算、不是 OKX 提供）**：变量 `open/high/low/close/volume`；函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`；仅 `+ - * / %`、一元 `±`、数字、括号（v5.1 起支持单个比较 `> >= < <= == !=`→1/0，见 §6.13）；周期整数字面量：`ma/ema/std/highest/lowest/atr` 1–500、`rsi` 2–500、`ref` 0–500；**禁**比较/逻辑/属性/下标/lambda/字符串/关键字参数/赋值/任意代码；本地校验 + 保存时后端 `validate_scheme` 复核；warmup/除零/非有限→`None`；输出长度与 K 线对齐。**AI 只生成公式文本，不执行代码**。
- **引擎/回测/图形**：`FactorEngine` 按 `kind=="formula"`（或非空 `formula`）走 formula 分支，`evaluate_formula_expr` 逐 bar 求值，**不调用 `IndicatorService`**；参与信号条件、策略开平/风控、回测、图形化关联（因子节点/拖拽/Inspector 显示 `自定义公式 · 来源`）、因子卡（`自定义公式` + `AI 生成`/`本地演示` 徽标）；可编辑/启停/删除/保存/回测；`AI 优化` 会把既有 formula 因子纳入提示/校验并保留。
- **真实 AI 验证（v4.1）**：用户自配模型成功生成 AI 自定义指标（SMC 结构区块）与回测 AI 分析；lead 自配 AI 服务（临时 data 副本）成功生成 formula 因子 **`量价动量比`**，公式 `(close-ref(close,1))/ref(close,1)*100*volume/ma(volume,20)`，通过引擎校验/计算。**输出质量因模型而异，需自行复核公式、参数、未来函数/过拟合与样本外表现**；AI 是建议、不构成投资建议；AI 优化实模已实测通过。

### 4.9 本地因子库（v4.2，因子工坊第 5 个 Tab）

- **位置**：因子工坊第 **5** 个 Tab `因子库`（`因子定义`/`信号逻辑`/`JSON 源码`/`图形化关联`/`因子库`；JSON 仍第 3、图形仍第 4）；文件 `<data>/factor_library/factors.json`（`paths.library_dir`；与回测 results 同目录互不影响；**非源码、非云端**；重启保留）。
- **入库**：**AI 生成因子（真实/demo）成功后自动入库**（`library_saved`；demo `source=local-demo`、真实 `source=ai`；生成避开库已有 id；失败只 warning）；旧方案因子**不自动入旧库**：`因子库` Tab `保存当前方案全部因子到库`，或 `＋ 添加因子`/`编辑因子` 勾选 **`同时保存到本地因子库`**（`factorSaveToLibraryCb`；新建/AI 默认勾选；失败只提示，不阻止加入方案）。
- **条目/限制**：库条目 = factor 定义（`formula`/`builtin`/`external`：`id,name,kind,formula,description?,indicator?,params?,enabled`）+ `source`/`created_at_ms`/`updated_at_ms`/`tags`；**最多 500 条、单条≤4096B**；原子写；损坏保留原件并备份 `factors.json.corrupt-<ts>` 后报可读错误；不存密钥/未知字段；`id` 缺省 `lib_*`；formula 校验 + 600 根合成 K 线可计算性；builtin/external 用引擎探针。错误 `FACTOR_LIBRARY_INVALID`/`LIMIT`/`READ_FAILED`/`WRITE_FAILED`。
- **UI**：搜索（名称/ID/公式/描述）、`刷新`、批量保存、计数/空态；卡片（名称/ID、`自定义公式`/`内置`/`外部`/`AI 生成`/`本地演示`、公式或指标+参数、描述/来源/更新时间）；`添加到当前方案`（同 id 同内容→`已在当前方案` 禁用；同 id 不同内容→自动唯一后缀；加入后刷新因子卡/图形/信号/JSON/统计并标 dirty；**不自动保存方案**）；`编辑`（回编辑对话框保存回库，不改当前方案）；`删除`（确认、只删库、不影响方案、幂等）。**库与方案互相独立**；库条目可直接用于信号/图形/回测；改库不自动改已保存方案。

### 4.10 图形化关联多选右键（v4.2）

- 图形化关联 Tab 左侧因子卡片**点击即多选**（Ctrl 兼容；高亮+序号；点空白清空；拖因子→叶子仍可用；**仅因子卡片多选，条件叶不支持**）；≥2 因子选中后右键**已选中的因子卡片** → `设置因子关联`（无边框 `Qt.Tool` + 应用级 eventFilter；Esc/外部/取消关闭且不改草稿；右键单因子/无选中只轻提示）。
- **恰好 2 个**：6 比较 `A 上穿 B`→`cross_above`、`A 下穿 B`→`cross_below`、`A>B`/`A≥B`/`A<B`/`A≤B`→`>`/`>=`/`<`/`<=`，生成 `{left:A,op,right:{factor:B}}` 叶（A=先选、B=后选）。
- **≥2 个**：`同时满足 (AND)` / `任一满足 (OR)` → `{"all":[叶...]}` / `{"any":[叶...]}`；每叶默认 `{left:fid,op:">",right:0}`（占位阈值，**逐项在 Inspector 修改**；3 因子时无比较）。
- 追加到当前信号根（同模式 append/展平，否则子组/包裹；不改其它信号）；应用后选中新节点、刷新 draft.signals/JSON/信号卡/统计/图形边；状态“已追加因子关联…（尚未保存）”；**不自动保存**；禁用因子不可关联；需过 `validate_scheme`/`_client_errors`；不破坏旧拖拽/Inspector/JSON。

## 5. 外部 Python worker 完整示例

下面以“滚动 Z-Score 均值回归”指标 `zscore_reversion` 为例，演示从脚本 → 注册 → 方案 → 回测 → 调参的全过程。它只用标准库、严格因果、warmup 返回 `None`。

### 5.1 写脚本

保存为 `<data_dir>/plugins/indicators/zscore_reversion.py`（也可以放 `examples/` 等，只要 `indicators.json` 的 `script` 能解析到；搜索顺序见 03 §4.1）：

```python
# -*- coding: utf-8 -*-
"""滚动 Z-Score 指标：z = (close - SMA(close, period)) / 标准差(close, period)。
严格因果：第 i 个值只使用 klines[i-period+1 .. i]；warmup 返回 None。
仅依赖标准库；不写 stdout；异常由 worker 转成 JSON-RPC error。
"""
import math


def calculate(payload):
    params = payload.get("params") or {}
    klines = payload.get("klines") or []
    try:
        period = int(params.get("period", 20))
    except (TypeError, ValueError):
        raise ValueError("period 必须是整数")
    if period < 2 or period > 500:
        raise ValueError("period 必须在 2–500 之间")
    closes = [float(row["close"]) for row in klines]
    values = [None] * len(closes)
    for i in range(period - 1, len(closes)):
        window = closes[i - period + 1 : i + 1]
        mean = sum(window) / period
        var = sum((x - mean) ** 2 for x in window) / period
        std = math.sqrt(var)
        if std <= 1e-12:
            values[i] = None          # 常数窗口：不产生信号
            continue
        z = (closes[i] - mean) / std
        values[i] = max(-6.0, min(6.0, z))   # 限幅，避免极端值主导
    return {"values": values, "meta": {"period": period, "warmup": period - 1}}
```

### 5.2 在 `indicators.json` 注册

编辑 `<data_dir>/config/indicators.json`，在 `external` 数组追加（保留已有 `smart_money_pulse`）：

```json
{
  "id": "zscore_reversion",
  "name": "Z-Score 均值回归",
  "description": "收盘价相对滚动均值的标准化偏离；极端正值超买、极端负值超卖。",
  "kind": "python_worker",
  "script": "plugins/indicators/zscore_reversion.py",
  "params": [
    {"name": "period", "label": "滚动窗口", "type": "int", "default": 20, "min": 5, "max": 120, "step": 1}
  ],
  "timeout_sec": 8
}
```

- 脚本解析：相对路径会依次尝试 `<data_dir>/plugins/indicators/`、`<data_dir>/`、资源根（源码项目根/冻结包 `_MEIPASS`）、程序目录（exe 旁）以及它们各自的 `plugins/indicators/` 子目录。因此脚本放在 `<data_dir>/plugins/indicators/zscore_reversion.py` 时，`script` 写 `"zscore_reversion.py"` 或 `"plugins/indicators/zscore_reversion.py"` 都能解析；随包的 `examples/indicators/smart_money_pulse.py` 则写 `"examples/indicators/smart_money_pulse.py"`。优先使用相对 `<data_dir>` 的路径，避免绝对路径在换机后失效。
- 保存后指标服务会按 mtime 自动重载；也可重启程序。原生因子工坊的指标下拉应出现 `zscore_reversion`（API 模式 `GET /api/indicators` 亦可核对）。
- 参数 schema 的 `min/max/default` 会用于因子工坊表单和 `validate_params`；`params` 里不要放 `entry_z`（阈值放信号里，或也做成参数并在方案里传）。

### 5.3 方案引用

```json
{
  "id": "my_zscore_reversion",
  "name": "Z-Score 回归（示例）",
  "description": "Z <= -2 做多、>= 2 做空；回到 0 轴离场。阈值仅示例。",
  "timeframe": "15m",
  "symbols": ["BTC-USDT-SWAP", "ETH-USDT-SWAP", "SOL-USDT-SWAP"],
  "factors": [
    {"id": "z20", "name": "Z-Score(20)", "kind": "external", "indicator": "zscore_reversion",
     "params": {"period": 20}, "enabled": true}
  ],
  "signals": {
    "long_entry":  {"all": [{"left": "z20", "op": "<=", "right": -2.0}]},
    "short_entry": {"all": [{"left": "z20", "op": ">=", "right": 2.0}]},
    "long_exit":   {"all": [{"left": "z20", "op": ">=", "right": 0.0}]},
    "short_exit":  {"all": [{"left": "z20", "op": "<=", "right": 0.0}]}
  }
}
```

保存为文件后用因子工坊的「导入方案」导入（API 模式 `POST /api/schemes/import`）；在因子工坊用「保存并回测」或回测报告「运行回测」运行（API 模式 `POST /api/backtest/run`）。**注意**：外部指标每次计算都会起子进程；6 标的 × 多因子 × 600 根时耗时可能明显（每个因子-标的组合一次进程），不要在几千根 × 几十因子上预期秒级完成；可先 1–2 个标的、300–600 根验证，再扩大。`timeout_sec=8` 对纯标准库脚本通常足够；如计算重，可调大并相应减少标的/参数。

### 5.4 直接调试与排错

```powershell
$req = @{
  jsonrpc='2.0'; id='1'; method='calculate'
  params=@{ indicator='zscore_reversion'; params=@{period=20}; symbol='BTC-USDT-SWAP'; timeframe='15m'; klines=@(
    @{time=1766563200000; open=100; high=101; low=99; close=100.5; volume=1000}
  ) }
} | ConvertTo-Json -Depth 10 -Compress
$req | .venv\Scripts\python.exe main.py --indicator-worker "$PWD\var\plugins\indicators\zscore_reversion.py"
```

- 期望得到 JSON-RPC `result.values`，长度等于 `klines`；错误会在 `error.message` 中给出。
- **常见失败**：
  - `values 长度 N 与 K 线长度 M 不一致`：补齐 warmup `None` 或检查截断；
  - `不是有限数字`：`NaN`/`Inf` 不允许 → 返回 `None`；
  - `脚本没有提供 calculate`：函数名/签名错；
  - `脚本不存在`：路径/搜索顺序错；
  - `stdout` 被 `print` 污染：worker 已把 `print` 重定向到 stderr，但不要自己写 stdout；
  - 超时：简化计算/调大 `timeout_sec`/减少标的。
- 冻结版（绿色版/安装版）：适配器会用 `TradingFlow.exe --indicator-worker <script>` 启动；脚本只能用 exe 自带 Python 的标准库，**不能 import numpy/pandas**（除非改用 `command` 指向你本机的 Python 环境，或 `http` 调用独立服务）。`scripts/smoke_test_dist.py` 会直接验证冻结 worker 的 JSONL 往返。

### 5.5 用 `command` 指向自己环境的 Python（可选）

若你需要在指标里用 `numpy`/`pandas`/`ta-lib` 等，最简单是用 `command` 类型而不是 `python_worker`：

```json
{
  "id": "my_numpy_indicator",
  "name": "NumPy 指标（本机环境）",
  "kind": "command",
  "command": ["E:\\Python311\\python.exe", "D:\\quant\\my_indicator_cli.py"],
  "timeout_sec": 15,
  "params": [{"name": "period", "label": "周期", "type": "int", "default": 20, "min": 2, "max": 200, "step": 1}]
}
```

`my_indicator_cli.py` 从 stdin 读一行 JSON-RPC 请求、向 stdout 写一行响应（结构同 §5.4），不要输出其它内容；调试写 stderr。`command` 可以为字符串（按 shell 规则拆分）或数组；字符串中可用 `{script}` 占位符。默认 `cwd` 为项目根，可用 `"cwd"` 指定。注意：路径与依赖由你负责维护；在绿色版/安装版中仍会启动你指定的外部 Python。

### 5.6 HTTP 指标示例

适合独立部署的指标服务。下面是一个**仅用于本地演示**的最小标准库 HTTP 服务（`zscore_http_server.py`）：

```python
# -*- coding: utf-8 -*-
import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "demo-token-change-me"   # 演示用；生产请从环境变量读取并走 HTTPS/内网


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            self.send_response(401); self.end_headers(); return
        n = int(self.headers.get("Content-Length", "0") or 0)
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
            params = req.get("params", {}).get("params", {}) or {}
            period = max(2, int(params.get("period", 20)))
            klines = req.get("params", {}).get("klines", []) or []
            closes = [float(k["close"]) for k in klines]
            values = [None] * len(closes)
            for i in range(period - 1, len(closes)):
                w = closes[i - period + 1:i + 1]
                mean = sum(w) / period
                std = math.sqrt(sum((x - mean) ** 2 for x in w) / period)
                if std > 1e-12:
                    values[i] = max(-6.0, min(6.0, (closes[i] - mean) / std))
            payload = {"jsonrpc": "2.0", "id": req.get("id", "1"), "result": {"values": values}}
        except Exception as exc:
            payload = {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": str(exc)}}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 9000), Handler).serve_forever()
```

启动：`.venv\Scripts\python.exe zscore_http_server.py`。在 `indicators.json.external` 加：

```json
{
  "id": "zscore_http",
  "name": "Z-Score（HTTP）",
  "kind": "http",
  "url": "http://127.0.0.1:9000/indicator",
  "token_env": "MY_INDICATOR_TOKEN",
  "timeout_sec": 10,
  "params": [{"name": "period", "label": "周期", "type": "int", "default": 20, "min": 2, "max": 500, "step": 1}]
}
```

启动 TradingFlow 前设置 `MY_INDICATOR_TOKEN=demo-token-change-me`（不要在 `headers` 里硬编码密钥）。方案因子引用 `"indicator": "zscore_http", "kind": "external"`。**安全提示**：不要把无认证的指标服务暴露到公网；本软件不会替你管理该服务的可用性/安全性。该示例仅演示协议，不是生产级服务。

## 6. 回测调参手册

### 6.1 可调参数（改前备份）

| 位置 | 参数 | 建议 |
|---|---|---|
| 方案 | `timeframe`、`symbols`、因子参数、信号阈值、`allow_reversal`（`live.strategy` 中用于实盘） | 先固定其它变量，一次只改 1–2 个；记录每次改动与结果 |
| `backtest.json` | `initial_balance`、`fee_rate`、`slippage_bps`、`position_size_pct`、`leverage`、`bars`、`default_timeframe`、`source`、`max_equity_points`、`risk_free_rate` | 费用/滑点不要设为 0；真实成本通常更高；`bars` 50–16000，样本太少结论不可靠；可选 `history_cache_ttl_sec`（缺省 300；0 关闭；最多 32 条缓存） |
| `risk.json` | `max_order_notional`、`max_position_notional`、`max_drawdown_pct`、`stop_loss_*`、`take_profit_*`、`max_consecutive_losses`、`max_orders_per_minute`、`max_price_deviation_pct`、`min_order_notional` | 风控是约束不是盈利工具；回测中会被执行（halted 后仅平仓）；参数过紧会“看起来没交易” |
| `data_sources.json` | `active`、`synthetic.seed`、各源路径/URL | 合成数据仅演示；真实研究请切到真实数据源并保持 `source_is_demo=false` 的认知 |
| 外部指标 | `params`、`timeout_sec`、脚本逻辑 | 外部脚本的阈值/窗口也属于调参；记录版本（文件哈希） |

> 修改配置后回测前请确认是否已热重载；涉及数据源/adapter 的启动期配置建议重启。回测结果中的 `config`/`source` 字段会记录本次使用的关键参数，便于对比。

### 6.2 如何看结果（不要只看收益）

回测结果 `metrics` 至少包含：`initial_balance, final_equity, net_profit, total_return_pct, max_drawdown_pct, sharpe, win_rate_pct, profit_factor, total_trades, winning_trades, losing_trades, total_fees, avg_trade_pnl, avg_bars_held, long_trades, short_trades, risk_halted, halt_reason, benchmark_return_pct`。

- **先看交易数**：`total_trades` 太少（如个位数）→ 结论没有统计意义；为 0 → 没触发/被风控拦；看 `markers`/`trades`/`warnings`。
- **看回撤与费用**：`max_drawdown_pct`、`total_fees`、`profit_factor`、`win_rate_pct` 是否与收益匹配；高杠杆/满仓的“高收益”通常伴随大回撤。
- **看风险熔断**：`risk_halted=true` 时策略被停机，后续交易缺失，收益不代表完整周期。
- **对比基准**：`benchmark_return_pct` 是参考（实现为等权买入持有或 0，以结果为准）；跑不赢买入持有的复杂策略没有价值。
- **看样本**：`source_is_demo=true` 或 `source=synthetic` → 仅演示；`bars` 数量、覆盖行情阶段（趋势/震荡/极端）是否代表你关心的环境。
- **看滑点/手续费假设**：默认 `fee_rate=0.0005`、`slippage_bps=2.0`；真实可能更高（尤其小币、市价单、流动性差时）。把这些调高再测一次，看策略是否还“活”。

### 6.3 调参流程建议（降低过拟合）

1. **固定数据切分**：例如前 60–70% 作为样本内调参，后 30–40% 作为样本外验证（TradingFlow 回测按 `bars` 取最近数据；可先用较长样本，再用不同 `bars`/时间段近似，或切到固定 `jsonfile/sqlite` 数据集后分段测试——不要用未来段反复调参）。
2. **一次只改一个维度**：窗口（9/21 vs 12/26）、阈值（32/68 vs 35/65）、止损（1.5/2.0/3.0）、周期（5m/15m/1h）；记录结果表。
3. **看稳健性**：参数在邻域小范围扰动后指标是否崩溃；“最优参数”只在一点上好的通常是过拟合。
4. **多标的/多阶段**：在 BTC/ETH/SOL 与不同行情阶段是否都能解释；不要只看一个标的。
5. **成本敏感性**：把费用/滑点提高 1.5–2 倍，看收益/交易是否快速转负；若是，实盘大概率更差。
6. **上限意识**：`bars` 最大 16000、合成数据周期有限；回测不是仿真器（无盘口深度/部分成交/资金费率/强平），结果必然偏乐观。
7. **记录假设**：把方案 JSON、`config`、数据源与结果 JSON 保存在数据目录（`factor_library/results/`）；写清调参过程，避免“只记得最好的一次”。
8. **默认方案数字**：README/发布说明中如出现 `+3.85%`/118 笔等，是**合成数据、特定 seed/参数、特定版本**下的演示结果，不是对未来的预测，也不应作为你实盘的依据。

### 6.6 回测范围（v4.2，K 线数量/时间范围）

- 回测报告头：`回测范围` 下拉（最近 1/3/7/14/30/90/180/365 天 / `16000 根（最大）` / 自定义 K 线数量）、`K线数量` **50–16000 根**（步进 100）、`默认` 600；`预计下次回测: 15m × 16000 根 ≈ 近 166天16小时 · … → … · 历史结果见报告「区间」`。改根数自动切自定义；运行中禁用；历史/刷新不重置；切方案/周期预设重算。
- 换算：`bars=clamp(round(days*1440/tf_min),50,16000)`（15m→[96,288,672,1344,2880,8640,16000,16000]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；预设 1/3/7/14/30/90/180/365 天 + `16000 根（最大）`→16000；上限/下限注明）；未选默认 `config.backtest.bars=600`。`16001` 后端 → `INVALID_ARGUMENT`；`16000` 结果/报告 `区间 … · 16000 根`；1d OKX 实际约 2,552 根时按可用根数。
- `run_backtest` payload 加 `bars`；结果 `bars` 与所选一致；报告 `区间` 显示**实际**起止并补 `· N 根`（历史各显实际区间，不按当前选择虚报）；引擎/风控/结果格式不变；空态/无方案不崩。
- **调参/验证提醒**：改变区间/根数会改变样本量与行情体制，**不同回测范围的结果不可直接比较**；短样本、挑选特定区间会放大过拟合/选择偏差；比较策略应在相同区间/根数、样本外与多市场状态下验证；`bars` 上限 16000。

### 6.7 v4.3 回测数据源同步实盘 OKX（对回测/调参的影响）

- `live.adapter=okx` 且存在 `okx` 数据源时，回测/回测图默认自动用 OKX 公共行情（`backtest.json.source` 空→auto）；显式 `"synthetic"`/`"okx"` 优先、`"auto"` 恢复自动；Paper 等非 OKX 回退 `data_sources.active`（synthetic）。报告头 `回测数据源：OKX 实盘行情（同步实盘）` + `● 同步实盘` 徽标；旧 synthetic 历史仍标合成；深度图仍回测模拟盘口。
- 回测引擎用**已收盘 K 线**（剔除最新未收盘；普通 limit=N 在最新未收盘时最多 N-1 根已收盘（如 16000→15999））；回测图 `get_realtime` 含当前未收盘（与实盘图一致）；成交量按 ctVal best-effort；`source_display_name`/AI prompt 按实际来源；空/异常回退/旧结果仍可读。
- **调参提醒**：不同数据源（OKX 实盘 vs 合成）不具可比性；OKX 公共历史也可能缺根/延迟/被调整；`bars` 50–16000；全部历史不改变回测范围/引擎；真实历史更长不等于策略有效，仍需样本外/多市场/交易成本验证；全部历史（300k）只用于图表回看，**不改变回测范围/引擎**（回测仍 50–16000 根）。
- 全部历史（`全部历史` 按钮 / `bridge.klines(sym,tf,"all")` / OKX 分页 300k / 900s 超时）见 01 §16.6、04 §4.8、05 §3.13；`test_okx_datasource.py` 22、`test_backtest_live_sync.py` 9、`test_logging_buffer.py` 4；pytest 398；chart v6 90/90。

### 6.8 v4.4 回测 16000 根（更长样本）

- 回测报告头 `K线数量` 50–16000 根（步进 100）；`回测范围` 新增 `最近 90/180/365 天` 与 `16000 根（最大）`；默认 600；`16000` 匹配最大预设、`16001` UI clamp 16000、后端 `16001` → `INVALID_ARGUMENT`；controller 50–16000、engine 10–16000；结果/报告 `区间 … · 16000 根`；1d OKX 约 2552 根按实际可用；非 OKX 合成也支持 16000。
- 15m × 16000 ≈ 近 166天16小时；OKX 并行阈值 8,000（≥8000 且周期≤1h；16000 根 15m → 8 窗×约 2000 根/约 161 次 history 请求）；4h/1d 串行。真实 4 标的（BTC/ETH/SOL/ADA）mean_reversion 15m 16000 根、真实 OKX：**184.5s**、330 笔、ret -5.2851%、warnings 13；首次约 3 分钟、busy bar 正常；单标的更快；1m/5m 较慢。
- **调参提醒**：更长样本（16k）降低偶然性但不等于更有效；避免在同一段历史反复调参导致过拟合；不同数据源/区间/根数不可直接比较；**回测 16000 与图表全部历史 300k / `backtest_chart_bars` 1500 独立**；共享并行限速，避免并发大回测/全量拉取（实测并发可 50011，单任务正常）；样本外/多市场/成本验证仍必要。

### 6.9 v4.5 回测性能（日志缓冲 + 行情缓存；GPU 未启用）

- **为什么变快**：profile 旧引擎 84% 是逐条同步日志 I/O（4,000×4 根 39.7s 中约 33.5s；40,000+ 调用）；数学/条件仅小头。①StructuredLogger 64KB 缓冲（≥64 条/0.5s/ERROR flush；轮转/格式不变）→ 16k×4 引擎 **124.5s→14.9s（8.3×）**；②回测行情缓存 TTL 300s（`backtest.history_cache_ttl_sec` 可调，0 关闭；最多 32 条；同 source/symbol/tf/bars）→ 真实 16k×4 用户新方案 **首跑 88.5s、再次 20.7s（约 8×；无网络）**、174 笔、-3.0553%、无错误；旧 166.7/184.5s 为旧方案参照。
- **调参提醒**：同范围重复回测会命中缓存（TTL 300s），改 bars/换 source 会重取；首次取数仍受 OKX 限速（约 68s）；避免并发大回测/全部历史（共享限速，实测可 50011）；缓存只加速重复数据，不改变数据/逻辑/结果，也不代表策略有效；更长样本/更多标的仍需样本外验证。
- **GPU**：RTX 2060 6GB、驱动 591.86/CUDA 13.1；无 CUDA/nvcc、无 CuPy/PyTorch；PyOpenCL 未成；数学仅小头 → GPU/多核收益远小于修日志；未引入 GPU 运行时；**GPU 未启用/未验收**；后续可选 CuPy/OpenCL（预计收益远小于本轮）。测试：`test_logging_buffer.py` 4、`test_backtest_live_sync.py` 9；pytest 398。

### 6.10 v4.6 年化收益与多空分别盈利（如何解读）

- **年化收益**：几何 365 天/年 `((final/initial)^(365/span_days)-1)×100`，`span_days`=equity_curve 首尾时间差；区间 **<1 天不年化（—）**；final≤0→-100%；无效→null；旧结果用 `result_annualized_return_pct` 回退。年化只是该回测区间的**等效年化速率**——不是承诺/预测；短区间、极端收益会放大年化，应结合回测天数、最大回撤、交易数等一起看；长区间（如 1500 天）年化更稳健。
- **多仓/空仓分别盈利**：`long_profit`/`short_profit` 为对应方向所有 trade `pnl` 之和（pnl 已扣手续费；**两方向合计=net_profit**；无未平仓时）；还有 `long/short_winning_trades`、`long/short_win_rate_pct`；旧结果用 `result_long_short_stats` 从 trades 回退。**“空仓”=空头持仓（short）的已实现净盈亏，不是“无持仓”**——不要读成“空仓等待时赚的钱”；未平仓/浮动盈亏不计入。
- **12 卡**：累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费；真实示例 9000×4h、BTC+XAU、OKX、58 笔、+8.7969%、年化 +2.07%、period 1499.8333 天、多仓 +4,340.86/空仓 +4,456.09；测试 `test_backtest.py` +2；pytest 400 passed；41→42 图。

### 6.11 v5.0 因子公式编辑页、公式库与 community() 调用

- **入口**：因子工坊第 6 Tab **`因子公式`**（K 线原始数据/函数/社区卡片 + 校验/预览 + 因子公式库）；完整规范见 **docs/CUSTOM_INDICATORS_GUIDE.md** §8/§9。
- **公式**：变量 `open/high/low/close/volume/hl2/hlc3/ohlc4`；函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref` 与 `community(...)`；算术 `+ - * / %`、括号、数字；周期整数字面量；**v5.1 支持单个比较 `> >= < <= == !=` → 1.0/0.0（None 传播；可算术/嵌套；仍禁逻辑 `and/or/not`/链式/三元）**；仍不支持下标/属性/字符串/赋值/注释/换行（历史用 `ref`）；≤300 字；`hl2/hlc3/ohlc4` 为 v5 新增。
- **`community("id","output"?,args...)`**：调用 23 条社区指标；output 省略→第一输出（`community("supertrend_atr",10,3)`）；args 仅数字字面量、按 inputs 顺序、可少不可多、int 整数/范围校验；未知 id/输出/参数校验期中文报错，运行期全 None；7 条 JSON 无 inputs 不可传参；示例 `community("supertrend_atr","SuperTrend",10,3)`、`community("adx_dmi","ADX",14)`、`community("rsi_momentum","RSI动量")`。
- **公式库**：`<data>/factor_library/formulas.json`，独立于 `factors.json`；≤200、name≤40、formula≤300、description≤300、category≤20、tags≤20×32；`fl_` id；原子写/损坏备份；卡片载入/加入当前方案（自动保存方案、自动唯一 id/name）/复制/删除；`FactorEditDialog` 快捷载入；两库不自动同步。
- **回测/调参**：`community(...)` 每个标每 bar 都计算；16k 根×多标的/多社区调用会增加耗时；先用小样本/单标的；v5 回测 <30s 目标与 K 线缓存（`<data>/klines_cache/…`，TTL 30s/增量）见 05 §3.17；更长的样本/更多指标仍需样本外验证；因子公式参与信号/回测/风控，需复核。
- **测试**：新增 `test_pine_indicators.py`、`test_community_indicators.py`、`test_custom_indicator_v5.py`、`test_builtin_v5.py`、`test_factor_formula_library.py`、`test_factor_community_call.py` 等（v5.1 最终：pytest **515 passed / 92.41s**（lead clean 全量 92.41s；独立复核 95.87s）、native shell **T1–T20 788/788**（T1 63、T16 62、T18 98、T19 36、T20 35；T18 88→98、T20 35；T1–T19 基线 743+10=753）、chart **v7 165/165**（+旧 v6 90/153/130/197/206/100/QA14/17/static217）、studio **v5 225/225**（+旧 v4.2 316/316、v4.1 242/242、v4 413/413）、**47 图**（43–45 shell 22:39、46/47 studio 22:49））。

### 6.12 v5.0 回测本地优先 / 时间区间 / 仅已收盘 K 线 / 性能

- BacktestTab 选开始/结束时间 → `下载/同步数据` → 本地数据状态就绪 → `运行回测`（`prepare_backtest_data` + `run_backtest(start_time/end_time, data_mode:"local")`；回测只读本地 `data/klines_cache/...`，不发网络）；区间已收盘 10–16000 校验；报告 `区间`=所选区间。
- **仅已收盘 K 线**：自动剔除最新未完成 bar（`excluded_unfinished_bars`；`bars`=实际已收盘数；本地/实时同样过滤；结束可选现在/未来但只算已收盘）；提示/日志。
- **性能（实测）**：本地缓存 + 增量同步（TTL 30s/gap+2/history_complete）；并行 ≤12h（1m/5m/15m/1h/4h/6h/12h；1d 串行）；缓存命中 0/1 次近期请求；真实本地优先回测 9000×4h×2 冷 26.12s/热 1.40s（58 笔 +8.7969%）、16000×15m×1 冷 27.19s/热 4.51s（39 笔 -1.3809%），均 <30s；4 标的 16k 冷启动约 65s（首次不可能 <30s；真实 16k×4 热未单独实测）；首次下载受 OKX 限速/1d 冷数据待等；缓存只加速取数，不改策略/回测/结果；调参仍须样本外验证。
- 详见 05 §3.17、04 §7.2、指南 §12；旧 16k 184.5s/166.7s 等历史参照保留。

### 6.13 v5.1 因子公式比较 / Pine 官方 SuperTrend / 因子公式页布局

- **公式比较（v5.1）**：单个 `> >= < <= == !=` → `1.0/0.0`；任一侧 None→None；`close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close`、`(close>open)*10` 可验证/保存/回测；可参与算术/嵌套；**禁** `and/or/not`、链式 `a>b>c`、三元/`not`；上穿/下穿与 AND/OR 仍写信号逻辑/图形化关联；warmup 比较为 None 不是 0；错误如「比较仅支持单个运算符」「BoolOp」「不支持的一元运算符」需拆公式/改信号逻辑。
- **Pine 官方 SuperTrend（v5.1）**：`[st, dir] = ta.supertrend(factor, atrPeriod)`（factor 在前；direction -1=上升/+1=下降；warmup 前 atrPeriod-1 根 st/dir=na；st 与社区 supertrend_atr/显式 ATR bands 逐值一致；与社区 supertrend_direction 有效区 direction==-trend；warmup 不同）；必 2 个不同变量解构；错误/边界见指南 §2.3.1/§3.1；`x=ta.supertrend(...)` 单变量接收 plot 全 None；仍禁非 supertrend 元组/var [..]/循环/自定义函数/request/security/对象数组/动态色。
- **入口/联动/布局**：`因子定义` 标题栏 `＋ 公式因子`（`addFormulaFactorBtn`，空表单直达公式页）；FactorEditDialog 公式模式 → 8 原始数据按钮/社区下拉/`保存到公式库`/`在因子公式页中打开…`；带入后公式页 `保存并添加为因子`/`更新当前因子`（保留 id/启用状态/引用）；v5.1 分栏可拖/两行/6 列网格/SuperTrend 置顶/12 运算符卡；新图 48，46/47 重拍；
- **测试**：`test_pine_indicators.py` 11、`test_formula_comparison.py` 4；pytest 515 passed / 92.41s、T1–T20 788、chart 165、studio 381/381、48 图；详见指南 v5.1 与 01 §16.11。

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **解除/放宽**：`PINE_MAX_CODE_LEN=0`（0=不限，原 20,000）；`LINES=20000`、`INPUTS=200`、`VARS=5000`、`NODES=200000`、`STATEMENTS=20000`、`DEPTH=80`、`TIME_BUDGET=15s`；`PLOTS=6`、title≤16、name≤24、bars≤20000、history≤10000 不变。旧“代码过长/变量过多”不再阻止校验；**不是完整 Pine**。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **回测报告整页滚动 / 小窗（v5.2 第二项）**：回测页（头部+范围/时间+指标+图表+交易表）整页 Y 轴滚动（外层 `page_scroll`；`report_scroll` 兼容别名）；横向 `AsNeeded`；`BacktestTab.minimumSizeHint` 60×60；独立回测窗最小 900×600→640×360（默认 1360×880）。1071×367 header 完整 `(0,0,1061,195)`、`hmax=0`、可滚到底；640×400 hmax=56 横滚兜底；极窄横滚不裁切/不强制缩放。T18 新增 6 项→104/104；T1–T20 801（T20 35）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（lead 最终复跑）；chart 165、studio 381、48 图不变；无新截图。

- **回放指标（v5.2 第五项）**：回放时每次前进/回退/自动 tick 重算全部内置+自定义/Pine 指标；开始异步预热 300 根旧方向 K 线（`_REPLAY_WARMUP_BARS=300`）；上下文=预热 300+可见、只截尾 n 根、不引用当前回放位置之后数据；退出清预热恢复全量；T21 回放 14 项。回放控制条改图表头部（窄窗图例下方一行、不遮挡），不再贴底浮层。
- **风控设置/独立窗口（v5.2 第 3–4 项）**：设置→风险提示可编辑（22 项=17 滑块+17 数值输入+3 开关+2 枚举下拉；OKX 30 次/秒依据；本地每秒 1–30 推荐 24 硬顶 30；保存热更新/锁定持久化/`reset_risk` 锁定期可用）；独立窗口自动最小化、关闭恢复默认比例（258/334；330/380）；**T21 32、T11 44、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（lead 最终复跑）；48 图不变**。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

### 6.14 V5.2.1 优化计划实施：缓存只读/完整性与回测一致性（代码完成，未打包）

> 产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**。

- **只读本地回测**：`load/load_tail(persist=False)` 不修复 meta、不迁移/删除旧 JSON；`load_full_live_view` 纯内存合并 full+live，永不写盘。cache-only/本地回测不会因查看操作改写缓存文件。
- **完整性更严格**：CSV 可解析但 meta `count/first_time/last_time/csv_bytes` 不一致 → `history_complete=false` 并写 `.meta.evidence.json`（最多 4）；仅完全匹配 backup/legacy 才恢复 `hc=true`。hot/full 按 `TF_MS` 检查内部连续，有洞 `hc=false`；full 缺失可由 hot 恢复 `hc=false` 底稿。
- **同步不伪装**：所有 save 前校验非空、覆盖目标、末根不倒退与连续；空/不足 fetch 不刷新 `last_sync_ms/hc`。`hc=false` 表示历史不完整，不应据此宣称全量样本或直接比较不同区间结果。
- **缓存键分离**：控制器内存 cache key 加入 `all_history`，普通 300k 与 all 分离，非 OKX all 仍 10k；避免普通窗口与全部历史互相覆盖。
- **令牌一致**：live bars 与 `ok_seq` 在同一 per-key 锁内读取，避免旧 bars 配新 token；`_live_tail_target` 受 `max_bars/live_tail_bars`；cold full save 失败保留 hot；flush 缺 full 调 `ensure_full_from_live`；flush 失败不清 `since_flush`。
- **离线字段**：payload/get_klines 透传 `offline/stale/cache_age_ms/last_ok_ms`；离线缓存 `source="okx_cache"`。回测 `DataSourceError` 统一映射；离线缓存只加速取数，不代表数据最新或策略有效。
- **网络影响**：`network_transport.request_deadline_sec=1.8`、auto 路由竞速、DNS 缓存、并行 connect、统一令牌桶降低应用层开销；但真实 OKX `public/time` 5/5 均 1.8s 超时，P50 1807.913ms/P95 1815.945ms，**P50≤200/P95≤400 未达标**。首次/大范围取数仍可能慢或失败，先排查 TUN/VPN/路由/DNS，不能放大 deadline 伪装。
- **实盘边界**：异步平仓按最终累计 `filled_qty` 幂等结算；冷却到期且权益高于熔断触发权益后自动解除。上述机制不改变回测成交假设，也不保证实盘与回测一致。
- **官方 API 对照 / 区域域名**：OKX 新增 `api_region=global|us|eea` 与 `region_endpoints`；美国/澳大利亚 `us.okx.com` / `wsus.okx.com`（demo `wsuspap.okx.com`），欧盟 `eea.okx.com` / `wseea.okx.com`（demo `wseeapap.okx.com`），global 保持原域名。显式端点覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持区域/端点/transport 覆盖。WS 8443 已下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求；Key 权限/IP/闲置删除由 OKX 账户侧管理。官方 6 组端点/443 规范化/覆盖/非法 region 测试通过，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：OKX 新增 `align_api_clock(samples=3, force=True)`，以发送/接收中点估算偏移，多样本中位数 + MAD 抖动 + RTT；仅有效 `public/time` 样本才标记 synced，失败不冒充，后台失败保留旧偏移。`recv_window_ms` 硬上限 30000ms，时间戳继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量/窗口。新增 3 项测试、相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（1.2s deadline、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在服务器时钟响应前，非补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- **验证**：pytest **669 passed / 109.58s（0 失败）**；network 112；缓存+回测 114；UI native 15；T14/T21/T23/T24/T25 125/125；T23/T24/T25 复核 60/60；区域/时钟改动前完整 T1–T26 915/915；改动后相关 T4/T15/T21/T23/T24/T25/T26 183/183，0 失败。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

### 6.15 策略工坊 v5.3：参数寻优 / 前向验证 / 组合 / 回放（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

- **从因子到寻优空间**：策略工坊的因子编辑器为数值参数提供 `min/max/step`，保存到 `factor.search_space`；策略实验室按范围展开候选。API 也可传 `search_space:[{factor_id,param,values}]`。
- **参数寻优**：选择目标函数（总收益/年化/Sharpe/回撤等）、`max_trials`、`train_ratio`、`sampling=auto/grid/random`、`seed`；超过候选上限时自动截断或固定种子无放回采样。轻量 trials 全量保留，完整 result 最多 top5。
- **前向验证**：训练集选候选，样本外只评估；固定展示训练集 top5。零训练基准时相对退化无定义，`robust=null / robustness_defined=false`，保留绝对退化，不能当作稳健。
- **组合/多腿**：各腿按初始资金正 weight 独立回测后汇总，不支持资金转移式再平衡；UI 对重复腿去重，并导出 `tradingflow.strategy_portfolio.v1` JSON，以 payload/result SHA256 绑定当前组合，腿变更后必须重跑才能保存。
- **逐笔/订单流回放**：显式 events 或 live 事件优先；真实不足禁止静默合成，合成需 `event_source=synthetic`。UI 在后端 normalized events 上播放/暂停/上下步/游标/0.25–8× 速度；ratio→pct，fills 绑定 event_index。
- **AI 自动对照**：本地 top → AI 提案 → 同上下文回测 → 多轮单调最优；symbols/timeframe/bars/source/range/risk 锁定，**不自动保存/下单**。
- **API/Bridge**：`POST /api/strategy/optimize|forward|portfolio|replay|ai-auto`；`optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`；`save_result=false` 默认。
- **验证**：pytest **906 passed / 125.38s，0 失败**；策略 204、回测兼容 41；性能无实质回退。寻优/前向/组合/回放均不保证未来收益，仍需样本外、多市场和 Paper/demo 验证。

### 6.16 TradingFlow V5.5：Pine 标准库 / strategy / request.security（未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

- **标准库覆盖**：`tradingflow/indicators/pine_stdlib.py` 273 项，full 117 / partial 117 / unsupported 39；unsupported 在静态校验/评估明确报错。
- **strategy()**：`pine_strategy.py` 支持 entry/order/close/exit/cancel、下一 bar 撮合、佣金/滑点、pyramiding/default_qty、部分平仓、权益曲线、交易/订单列表、绩效指标与 RiskManager。
- **request.security**：多 symbol、HTF/LTF、lookahead/gaps；默认 `lookahead_off + gaps_off`，仅使用已确认高周期 bar。动态 input、tuple/map、数组动态下标、函数 return 与复杂脚本兼容增强。
- **不是 TradingView 全量 Pine**：完整清单/样例/边界见 [pine-compatibility.md](../reports/v5.5/pine-compatibility.md)。strategy 是离线简化撮合，不保证真实成交、资金费、强平、ADL 或经纪商规则一致。
- **命名**：TradingFlow/tradingflow/TRADINGFLOW；新数据目录 `%LOCALAPPDATA%\TradingFlow`，旧环境变量/目录仅兼容回退。新 Logo 资源见 `assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；绘图工具、多图网格/detach 跨屏与响应式只改变研究显示，不改变因子/回测语义。
- **验证**：第二轮源码解耦后全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；Pine 专项 199、绘图/网格/生命周期 132、响应式 69（V5.5 功能阶段）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。仍需样本外、多市场和 Paper/demo 验证。

### 6.17 源码解耦（第二轮，2026-12-29）：Pine / 策略工坊 / AI 相关拆分

> 本节为第二轮源码解耦后的最新口径；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP；48 图不变。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **Pine 解析/运行时分离**：`indicators/pine_full.py` **6,606 → 652 行**（-90.1%），拆为 `pine_parser.py`（2,891 行，词法/语法/类型分析）与 `pine_runtime.py`（3,144 行，运行时/TA/绘图对象）；`pine_engine.py` **2,368 → 1,420 行**，解析器移至 `pine_engine_parser.py`（1,030 行）。`pine_full.py → pine_parser.py → pine_runtime.py`，parser 不依赖 runtime/full；`pine_engine.py → pine_engine_parser.py`。
- **策略工坊/因子编辑**：`studio.py` **8,158 → 4,858 行**，拆出 `studio_helpers.py`（578）、`factor_edit_dialog.py`（1,777）、`studio_cards.py`（1,118）；`strategy_lab.py` **2,141 → 528 行**，拆出 `strategy_lab_panel.py`（1,442）、`strategy_lab_helpers.py`（292）；`ai_indicator_dialog.py` **2,144 → 2,010 行**，拆出 `ai_indicator_helpers.py`（160）；`ai_studio.py` **1,828 → 507 行**，拆出 `ai_studio_helpers.py`（1,341）、`ai_studio_prompts.py`（127）。
- **兼容性**：原模块回导全部被移动名字，`__all__` 不变，旧 import 路径与 `FactorEditDialog`/`FactorStudioDialog`/Pine 入口继续有效；`strategy_lab.py` 末尾延迟注入 `AIAutoOptimizeDialog`；`ai_studio` 模块级 `__setattr__` 将 helper/prompt 名字同步到新模块，`_ISSUED_IDS` 为同一 set 对象。
- **语义不变**：本轮不新增/修改 Pine 语法、标准库覆盖、strategy 撮合、因子计算、AI 提示/解析/校验/演示逻辑；`pine_stdlib.py` 273 项与 V5.5 边界、因子/回测/风控/下单语义均不变。Pine 仍**不是 TradingView 全量 Pine**，详见 [pine-compatibility.md](../reports/v5.5/pine-compatibility.md)。
- **风险/边界**：被移动类/函数 `__module__` 指向新模块；若外部代码按 `__module__` 做序列化/分派需复核；对已移动 helper 的模块级 monkeypatch 应改 patch 新所属模块（`ai_studio` 已做同步兼容）；`studio.py` 仍约 4.9k 行（`FactorStudioDialog` 状态机），继续拆分需行为测试/黄金截图前提。
- **验证**：compileall 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 293 项；14 个重构模块独立 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。仍需样本外、多市场和 Paper/demo 验证。

- **附带修复（不改变 Pine/因子语义）**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。

## 7. 未来函数与过拟合（重点）

### 7.1 TradingFlow 已做的防护

- 回测：bar `i` 的决策用 `i-1` 的已收盘信号、在 `i` 开盘成交；`evaluate_latest_closed` 用倒数第二根（最后一根视为未收盘）；`end_of_data` 平仓；止损/止盈按 high/low 检查并保守处理同 bar 冲突（先止损）。
- 因子：`cross_*` 需要两根有效值；warmup 为 `None`；指标按因果递推（EMA/RSI/ATR 等）实现；`docs`/`tests` 有对应无未来函数测试。
- 实盘：仅新收盘 bar 评估；首次评估只观察；`action` 不直接执行；先平后反手逐笔过风控。
- 外部指标：每次计算传完整 K 线（含最后一根实时 bar）；**由你的脚本保证因果**——框架无法阻止你读取 `klines` 后面元素。

### 7.2 你必须避免的“未来函数”

- 在外部指标里用 `klines[i+1]`、全样本最大/最小值、`sum(klines)/len`（包含未来）做归一化/阈值；
- 用当根 `high/low/close` 决定当根开盘是否入场（回测框架不会；但你的外部信号如果基于未收盘的最后一根就可能“重绘”）；实盘最后一根未收盘，确认数据时以已收盘 bar 为准；
- 用未来才知道的“当日涨跌/新闻/财报/交易所公告”；
- 在回测里用全样本参数网格选“最优”，再报告同一段样本的收益（数据窥探/多重比较）；
- 用未来数据清洗/填充缺失值，或让数据源的 `end_time` 过滤失效；
- 未考虑幸存者偏差/合约换月/交易时间；合成数据里没有真实微观结构，回测更“干净”。

### 7.3 过拟合的信号

- 参数在很小邻域内最优、挪一点就大幅变差；
- 交易次数很少却收益极高；笔笔大赚（可能是未来函数/极端样本）；
- 只在某一个标的/某一小段行情有效；
- 忽略费用/滑点后很好、加上真实成本就亏损；
- 不断根据回测结果“微调”直到曲线好看（样本内过拟合）；
- 逻辑无法用一句话解释，或条件多到像“事后解释”。

### 7.4 上线前的最低验证

- 样本外（未参与调参）至少跑一次；
- 调高费用/滑点再跑一次；
- 多标的/多阶段检查；
- 用 demo 或极小资金手动验证信号/下单/止损行为与回测逻辑一致（本版本公共只读行情已实测、私有交易未验收，见 05）；
- 明确你的最大可承受亏损与停机条件；不要用借来的钱/生活资金；不要把回测收益当作预期收益。

## 8. 常见问题速查

| 现象 | 排查 |
|---|---|
| 保存方案报“校验失败” | 看因子工坊顶部错误条（或 API 模式 `POST /api/schemes/validate`）；常见：因子 id 重复、参数越界、引用禁用因子、没有入场信号、未知标的/指标 |
| 回测 0 笔交易 | 阈值太严/warmup 未过/`cross_*` 从未发生/数据源没数据/风控拦截（`risk_halted` 或名义过小）/外部指标全 None；看 `warnings`、`markers`、日志 |
| 回测 200 但有大量 `warnings` | 外部指标失败/数据异常被记录；看 `errors` 日志与 worker stderr；不要忽略 warnings |
| 回测很慢 | 外部 worker 每次起进程；减少标的/因子/`bars`；用 `http` 或预先计算；避免脚本导入时重计算 |
| 保存并回测后图表没有标记 | 当前图表周期与回测 `timeframe` 不一致/当前未切回测模式/结果无交易；切到匹配周期或回测模式 |
| 因子工坊看不到我的外部指标 | `indicators.json` 未注册/JSON 损坏/`id` 冲突/脚本路径未解析；看因子工坊指标下拉或 API 模式 `GET /api/indicators`、`logs/factors-*.jsonl`；重启后再试 |
| 外部指标报 `EXTERNAL_TIMEOUT` | 调大 `timeout_sec`/简化脚本/减少数据量；检查是否死循环/网络请求（外部指标不应联网） |
| 外部指标报 `EXTERNAL_NOT_FOUND` | 脚本路径；搜索顺序 `data_dir/plugins/indicators → data_dir → resource_root → app_dir`；用绝对路径定位 |
| 修改阈值后没变化 | 是否保存了方案（未保存的只是草稿）？是否回测的是 active 方案？是否回测用了旧结果（`latest`）？重新运行回测（因子工坊「保存并回测」/回测报告「运行回测」/API 模式 `POST /api/backtest/run`） |
| 原生界面改了设置/方案后丢失 | 保存失败会提示并保留/回滚草稿；检查数据目录写权限/磁盘/日志；确认改的是当前数据目录而不是随包模板 |
| 外部指标未出现在因子工坊 | `<data_dir>/config/indicators.json` 未注册/JSON 损坏/`id` 冲突/脚本路径未解析；看因子工坊指标下拉或 `GET /api/indicators`（API 模式）与 `logs/factors-*.jsonl`；重启后再试 |

## 9. 相关文件与命令

| 目的 | 位置/命令 |
|---|---|
| 内置指标 | `tradingflow/indicators/builtin.py`、`docs/02-modules.md §4` |
| 外部指标协议/示例 | `docs/03-extension-interfaces.md §4`、`examples/indicators/smart_money_pulse.py` |
| 默认方案 | `config/schemes/trend_momentum.json`、`mean_reversion.json`、`liquidity_pulse.json` |
| 示例方案与导入 | `examples/schemes/example_ema_rsi.json`、`examples/schemes/README.md` |
| 外部指标配置 | `<data_dir>/config/indicators.json` |
| 回测/风控配置 | `<data_dir>/config/backtest.json`、`risk.json` |
| 运行回测（API） | `POST /api/backtest/run {"scheme_id":"...","timeframe":"15m","bars":600}` |
| 校验方案（API） | `POST /api/schemes/validate`（直接传 scheme） |
| 运行测试 | `.venv\Scripts\python.exe -m pytest -q` |
| 回测 AI 分析（v2） | 回测报告 → `AI 分析`；设置→智能体 API（`ai.local.json`）；详见 04 §7.2 / §10 |

> 最后再次提醒：文中所有阈值、收益、交易数都只是示例；合成数据回测不代表真实市场。请阅读 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)，并对自己的资金决策负责。

## 10. AI 回测分析（v2，可选）

- 因子工坊保存/回测流程不变；回测完成后可在回测报告头部点 **`AI 分析`**，异步生成 `AI 回测分析报告`（约 1020×760；中文结构化：结论摘要、收益与风险归因、交易行为、主要问题与改进建议、数据与验证局限；Markdown 安全渲染、复制/保存 .md、按 `result_id` 缓存）。
- 需先在 `S` → 设置→**智能体 API** 配置 OpenAI 兼容服务（默认 `https://api.deepseek.com/v1`、`deepseek-chat`；key 存 `<data_dir>\config\ai.local.json`，`TRADINGFLOW_AI_API_KEY/BASE_URL/MODEL` 可覆盖；掩码/不回显/不写日志/不进包）。未配置时点击不会发请求，会弹窗指引到设置页。
- AI 只接收回测统计摘要（指标/权益采样/交易摘要/近期样本），不发送密钥/账户/持仓/路径；**真实模型已验证（v4.1**：用户自配模型成功生成回测 AI 分析；mock HTTP 验证成功/401/超时/未配置），输出可能错误、**不构成投资建议**；合成演示数据会带 `合成演示数据` 徽标。重新运行回测生成新 `result_id` 后再分析。
- 修改 prompt/模型配置或排查：`tradingflow/services/ai_analysis.py`（`build_analysis_prompt`、`analyze_backtest`）、`tradingflow/native/backtest_view.py`（`AIAnalysisDialog`）；测试 `tests/test_v2_backend.py`。

## 11. 图表指标（v3）与策略因子的区别

- K 线图上的 **MA / EMA / BOLL / MACD / RSI / KDJ / ATR** 是 **图表显示指标**：由 `tradingflow/native/chart.py` 本地计算（输入为 K 线 OHLCV，不请求第三方指标服务），在 `⚙ 指标` → `指标设置` 里调参，仅用于看盘/研究参考；**不参与策略信号、因子工坊校验、回测引擎或下单**。
- 策略/回测使用的指标来自 **`tradingflow/indicators/` + 因子工坊/方案 (`FactorEngine`)**：内置 10 个指标（sma/ema/rsi/atr/macd_hist/bb_percent_b/bb_width/vwap/volume_ratio/roc）+ 外部指标；两者同名指标（如 EMA、RSI）在实现细节上可能不同（例如图表 EMA 以首周期 SMA 为种子、MACD 柱为 `DIF−DEA` 不乘 2、KDJ 以 50 起平滑、ATR 用 Wilder；策略指标以 `tradingflow/indicators/builtin.py` 为准），**不要混用**。
- 想让策略使用某个指标：按本文 §2–§5 在 `indicators.json` / 因子 / 条件 DSL 中配置；`ui.chart` 的 `show_ema/ema_periods/show_boll/.../sub_indicator` 等只影响图表，不改方案或回测结果。图表 `price_range_mode`（默认 `locked` 锁定初始区间；另有 `all` 全部数据固定、`visible` 可见范围旧行为）只影响显示范围，不影响数据与回测。
- 图表指标全部本地计算：数据来源为 K 线（OKX 公共 API 仅提供 OHLCV）；未完成最后一根 K 线不显示收盘价（`未完成 · 形成中`），其指标值会随行情变化；数据不足显示 `—`。不构成投资建议。
- **v4 AI 自定义指标**：`⚙ 指标` → `指标设置` → `✨ AI 自定义指标…` 生成的**自定义图表指标**同样只用于显示/研究参考；使用独立的安全公式 DSL（`custom_formula.py`；变量 OHLCV、函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`、1–3 公式），**不是** `IndicatorService` 的扩展指标、不参与策略/因子/回测/下单。要写策略指标仍用 §2–§5 的 `indicators.json`/因子/条件 DSL；不要混用两套 DSL/公式实现。
- **v4 AI 因子优化**：`AI 优化` 仅对当前方案生成 `proposal`（摘要/diff/warnings），`应用到草稿` 不自动保存/回测；所有改动仍需经既有 `validate_scheme` 与回测验证；AI 建议不是收益保证/投资建议；未配置 AI 时 `本地演示优化（非 AI）` 为确定性规则，**非真实 AI 输出**。
- **v4.1 formula 因子 vs 图表自定义指标**：两者共用同一安全 DSL 引擎，但 **formula 因子属于策略因子**（`kind:"formula"`，进入方案 `factors`，参与信号/回测/风控/图形关联，需保存方案）；**AI 自定义指标属于图表显示**（`ui.chart.custom_indicators`，仅图表/图例，不参与策略/回测/下单）。不要把 `ui.chart.custom_indicators` 的 spec 写进 `factors`，也不要把 formula 因子写进 `ui.chart.custom_indicators`。**formula 因子与 AI 自定义指标均本地计算，不是 OKX 提供计算**；AI 只生成公式、不执行代码。真实模型已验证（AI 自定义指标 SMC 结构区块/回测分析/formula 因子 `量价动量比`）；输出质量因模型而异，需复核、回测与样本外验证。

> **v5.2 第 7 项视觉修订（2026-12-28 最终重建（v5.2.1））**：SMC `label color=na` 纯文字（无框/无底/无箭头，1px 自适应细描边；显式不透明色仍保留药丸底）；`box` 无边框、区域在蜡烛下（背景层），文字/线/标签/plotshape/表格前景；右轴阈值同色去重、≥18.5px 避让、最多 10、最新价优先（<20px 跳过）、回放同步；表格仍有背景；仍仅图表显示/研究，不参与策略/回测/因子/下单；T23 16→21（21/21、8.2s）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、48 图不变。

> **v5.2 第 7 项视觉修订第 2 轮（2026-12-28 最终重建（v5.2.1））**：SMC Dashboard 从主图右上移至头部右侧预留卡片区（`pine_table_metrics`/`pine_table_placements`、`legend_w` 收窄、`price_rect` 从表下开始；宽图回放上/表下、窄图表上/回放下；不遮 K 线/标签/右轴阈值/最新价）；`pine_harmonize_color()` 映射 SMC 霓虹色→本体 down/warning/up/accent/muted/text_secondary（保留 alpha）；表格浅色 `panel_alt` 卡片+边框+圆角 4、彩色单元 up/down 白字；仍仅图表显示/研究，不参与策略/回测/因子/下单；T23 21→23（23/23、7.4s）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、48 图不变。

> **v5.2 第 7 项视觉修订第 2 轮补充（2026-12-28 最终重建（v5.2.1））**：纯文字标签近期优先（倒序绘制）、与已绘标签矩形（外扩 2px）重叠的旧标签自动隐藏（仅绘制层；引擎/悬停/导出/回放不变；显式药丸不走此避让）；`pine_harmonize_color` up 上界 h<0.47→h<0.50，SMC #089981→本体 up #199C61（青/蓝 h≥0.50 仍 accent）；T23 23/23、T24 19/19、T25 18、T26 12/12（8.4s）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图不变；源码版最终代码重启验证无 paint/traceback（截图仅 lead）。

> **v5.2 第 7 项第 3 轮（2026-12-28 最终重建（v5.2.1））**：新 `pine_presets.py` 参考默认（旧 spec 无 input_values 自动套；开 OB/EQ/内部结构/Table/Range；关 PD/FVG/HOD/HOW/Fractals/Glossary/背景/Color Candles）、`pine_indicator_settings.py` 独立非模态设置窗（输入 53/9 组、样式、可见范围；enabled 联动；恢复默认/应用/确定；持久化 input_values/color_candles/enabled）、K线背景染色+应用级 Color Candles 实体染色（默认关；自定义色 Pine #RRGGBBAA 原样/绕过本体映射；默认色映射本体色板）；右轴阈值自定义颜色优先/大区域优先/同色≤3/间距18/≤10/最新价优先（仍自动避让、自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过）；仍仅图表显示/研究，不参与策略/回测/因子/下单；T24 19/19、T23 23/23、T14 33、T21 32、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（90 passed/13.39s）、chart 165、studio 381、48 图不变；源码版重启/独立窗/截图仅 lead 验证。

- **v5.2 第 8 轮（2026-12-28 最终重建（v5.2.1；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮））性能/回放进度条/10% 缩放**：SMC 完整 Pine 评估移独立子进程（`pine_worker.py`；spawn+127.0.0.1 临时 TCP；首次 ~2.4–3s；主线程 8ms 定时器 max gap 33.8ms/中位 8.0ms（独立探针 H.pump；T25 wait_until 25ms 轮询下 max 31.1ms/中位 25.0ms）；盘中 tick 主线程 <250ms 断言；已收盘 bar 签名未变不复算；同一未完成 bar 最多每 8s 后台刷新）；自动回放中不评估 SMC（暂停/单步/拖动松手后后台重算；自动回放期间 SMC 暂不显示，内置指标仍每步演算）；底图缓存 max 2.64ms（复跑；此前 2.5–3.7ms）、悬停覆盖层约 160–195fps（复跑中位 5.16ms/平均 5.23ms ≈194fps；此前 6.0–6.4ms≈163fps）（≥120fps；全量重绘 20–28ms 约每 1.2s，不是 120fps 但无阻塞）；回放日期轴 20px 可拖进度条（暂停/显示对应根数/不平移/`set_replay_progress`）；K 线高度最小 `min_price_zoom=0.10`（旧 0.35 自动迁移；HUD 10.0%）；T25 18、T26 12/12、T24 19/19、T23 23/23、T14 33/33、T21 32/32；T1–T24 885、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、90 passed/13.39s；chart 165、studio 381、48 图；v5.2.1（2026-12-28 最终重建；产品 1.0.0）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

- **v5.2 第 9 轮（2026-12-28 v5.2.1 最终重建）每次下单仓位 / 最大可用仓位% / API 订单模式**：风控页新增 8 项（`order_size_mode` 4 种：固定手数/固定名义/可用保证金%/账户权益%；lots/notional/available_pct/equity_pct；`max_available_position_pct` 1–100% 默认 100；`auto_order_type` market/limit；`auto_limit_offset_pct` 0.01–5% 默认 0.05%）；总 **22 项 = 17 滑块 + 17 数值输入 + 3 开关 + 2 枚举下拉**。`max_available_position_pct` = 每笔开仓上限（本单名义 ≤ 可用资金×该标的该方向杠杆×%），`max_position_notional` = 已有+本单总上限；所有开仓（手动+自动、市价+限价、net+long_short hedge 两腿）`RiskManager.check_order` 校验，超限 `RISK_POSITION_PCT`（自动缩量/手动拒单；reduce_only 豁免；保证金不足仍优先 `RISK_INSUFFICIENT_MARGIN`）；自动限价保护价：开多 标记×(1+偏移%)、开空 标记×(1−偏移%)，平仓/策略出场/止损止盈始终市价；偏移 ≤ `max_price_deviation_pct`；**保证金模式仍仅 cross（isolated 未启用）；无 post_only/IOC/FOK**；release `risk.json` 当前 `locked=true` → 先在风控页解除锁定并确认；旧 `signal_order_lots` 仅旧兼容+保存同步回写；自动确认框已更新；T26 12/12、T21 32/32、T4 29/29、新 `test_order_sizing.py` 8；T1–T26 915/915（失败 0，已确认）、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（build 复跑以 build/pytest.log 为准）；仅图表/交易风险控制用途，不保证盈利；48 图；第 1 次 v5.2 构建哈希作废，最终以本次 release/SHA256SUMS 为准。

- **v5.2.1 / 第 10 轮（2026-12-28 最终重建）性能/画质/CSV 缓存/GPU 尝试**：DPR 物理像素底图（DPR1.25 为 1163×482；边缘能量 18.00→18.58）；拖拽快预览 avg 2.06ms（SMC off）/3.24ms（on）、松手全量 20.23/27.06ms、hover 3.95–4.53ms（DPR1.25/1518 bars）；拖拽/回放挂起 live；指标懒计算 tick 4.14–4.39ms（旧 35–42ms）；全历史 bisect 0.0037ms（旧 60.1ms）；DPR1.25 下 T25 18/18；CSV 主格式（`.csv`+meta+bak+live，旧 JSON 首次懒迁移 2.3–2.5s 后删除；热文件 86.8KB；hot 刷新 ~15.4ms 旧 4.58s/266MB；全量 load 563–590ms；tail 1500 4.6–5.1ms）；live 本地优先/后台 gap+2/单飞 1.0s、去 1000 截断、修 closed_only/空洞/假完整/hot 全量脱节/prune/max_bars/TTL/DS 尾读；**GPU 仅 `TRADINGFLOW_CHART_GPU=1` opt-in（默认 raster；本机实测更慢，不默认启用；未做 GL 直绘）**；**v5.2.1（2026-12-28 最终重建）覆盖 v5.2 第 1/2 次构建，旧哈希/大小/字节作废，最终以本次 release/SHA256SUMS 与签名清单为准；不写旧值**；release `risk.json` 仍 `locked=true`、SMC 默认关闭（用户原样）；用户 release 数据未写（lead 备份/恢复，首次启动懒迁移 15m JSON）；旧 v5_replay_checks 145/153 为旧脚本未适配（非门禁）；缓存测试 44、pytest 586 passed / 101.62s（本轮全量复跑，0 失败）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T4 29、T21 32、48 图；仅性能/画质/缓存，不改变策略/回测/风控/下单语义；安装/未验收边界照旧。

- **本地缓存离线兜底（lead 首次打包后实测发现；v5.2.1 健壮性修复，计数不变 pytest 586 / T1–T26 915）**：用户当前 `exchanges=okx/demo`、OKX 网络/代理超时 → 实盘引擎启动失败（`engine=None`）；旧 `_load_klines` 直接报“K线加载失败：实盘引擎未运行…”，即使本地有 246k 完整缓存也不给看图。现 controller 新增 `_offline_cached_klines`：**实盘引擎不可用或 OKX 网络请求失败/超时，但本地有缓存 → K 线从本地缓存直接出图**（source=`okx_cache`，显示名 **“OKX 本地缓存（离线）”**；`_load_klines` 离线兜底；日志 `market`：“实盘引擎不可用/网络失败，使用本地 K 线缓存：…”）；**仍保留 OHLC/挂单/交易按钮禁用与错误提示，不伪造账户/不自动交易；不阻塞、零网络**；**无本地缓存时才按旧逻辑报错**。实测（source app，复制用户数据，OKX demo 网络超时）：启动后 `15m.json` 自动迁移为 **15m.csv 13,278,719B（12.66MB）+15m.meta.json/.bak.json +15m.live.csv 86,795B + live meta**，旧 `15m.json` 已删；`market-20261228.jsonl` 连续记录 `offline_cache=true`；图表不再整页失败（使用本地缓存）；后台重复约每 **2.4s**。仅只读显示兜底，不改变账户/交易/风控/回测语义。
