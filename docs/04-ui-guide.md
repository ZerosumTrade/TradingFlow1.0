# 04 · 原生界面与操作指南

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 UI 补记见 §19（含第二轮源码解耦 §19.7）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；UI 补记见 §18。

> 适用版本：TradingFlow · 交易终端 1.0.0（**原生改版重建**：PySide6 / Qt Widgets 原生窗口 + QPainter 自绘图表）。
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；旧“最终重建/已发布”为历史基线，本轮 UI 变化见 §17。
> 产品界面是独立 `TradingFlow.exe` 的原生窗口，**不是浏览器/Web 页面**；不依赖 Chrome/Edge，不加载网络字体/CDN。`--no-open` / `--api` 是无界面自动化 API 模式，**不是产品 UI**。
> 本文所有界面文字以当前代码与 `config/ui.json` 默认值为准；不同窗口尺寸/DPI/配色下布局会自适应。截图见 `docs/images/`（01–48；清单见 [docs/images/README.md](images/README.md)）。

## 1. 启动与首屏

1. 双击 `TradingFlow.exe`（绿色版 `TradingFlow-portable\TradingFlow.exe`；安装版由开始菜单/快捷方式启动）。**直接弹出原生窗口**——不会打开浏览器、不会启动 8765 端口。
2. 首次启动会创建数据目录（绿色版 `<app>\data`，安装版 `%LOCALAPPDATA%\TradingFlow`）、复制配置模板，并自动运行一次当前方案（默认 `mean_reversion`）的 **seed 回测**。稍等片刻，底部「回测报告」出现指标卡与权益曲线（或「运行日志」显示 seed 回测完成）；也可在回测报告点「运行回测」。
3. 默认状态：**实盘模式 + PAPER 模拟盘 + Synthetic 合成行情**。顶栏环境胶囊显示 `PAPER · 模拟盘`；`实盘总开关 · 未武装`；自动交易关闭；当前方案 `mean_reversion`；图表周期 `15m`。
4. 窗口标题：`TradingFlow · 量化终端`；初始窗口取 `config/app.json.window`（默认 1536×900；缺省 1500×900），最小 1180×720；可用「面板 ▾」开关侧栏/底部面板、拖拽 7px 分隔条调整尺寸（自动保存到 `ui.json.layout`），各卡片可用 `⧉` 弹出独立窗口（§2.4）。
5. 关闭窗口即退出：停止定时器/后台轮询/图表/引擎并关闭控制器；不会自动平掉 OKX 持仓或撤单。若窗口未出现，先看 `<data_dir>\logs\fatal.log` 与 `system-*.jsonl`（见 §15）。

> 若你把 `--no-open`/`--api` 加到命令行：程序不弹窗口，只提供 `/api/*`（供测试/脚本）。请勿用它来“看界面”。

## 2. 窗口布局

窗口自上而下：**顶栏** → **K线工具条** → 主工作区（左：行情观察｜中：主图 + 底部 Dock｜右：账户/下单/持仓/委托）→ **底部状态栏**；右下角会出现不阻塞的 toast 提示（约 3.2s，`toast_duration_ms`）。

### 2.1 顶栏（54px）

从左到右：

- **品牌**：`TRADINGFLOW 量化终端` / `QUANT TERMINAL`。
- **模式切换**：`实盘模式` / `回测模式` 分段按钮；回测模式下不产生实盘委托（见 §13）。
- **环境胶囊**：状态点 + 环境文字 + 本机时钟（`HH:MM:SS`）。环境文字取值：
  - `PAPER · 模拟盘`（默认，模拟所 + 合成行情）；
  - `OKX · 模拟盘`（OKX demo）或 `OKX · 实盘`（真实资金，红色文字；OKX 公共只读行情已实测，真实 live 只读已实测（v3.2，未下单）；真实下单未验收）；
  - `回测模式 · 合成研究`。
  状态点：绿色=已连接；橙色=重连中/引擎未运行/适配器错误；灰色=回测。悬停可看详情与上次数据更新时间。
- **自动交易**：文字 + 开关。仅 `实盘模式 + 已武装` 时可用；点击开启会弹 `开启自动交易` 确认（展示方案/手数/标的/反手/限额）；关闭会二次确认。
- **实盘总开关**：按钮文字 `实盘总开关 · 未武装` / `实盘总开关 · 已武装`（红色表示已武装）。未武装时点击 → `开启实盘总开关` 对话框（§6）；已武装时点击 → 确认关闭（同时关闭自动交易）。回测模式下禁用。
- **面板 ▾**：菜单——勾选/取消 `行情观察`、`交易侧栏`、`底部面板`，以及 `重置面板布局`。开关与尺寸会自动写入 `ui.json.layout`。
- **设置**（`S`）、**帮助**（`F1`）。

### 2.2 K线工具条

- 左侧：当前标的（如 `BTC/USDT`）+ 类型徽标（`永续` / `现货` / `交割`；仅行情品种还带 `仅行情` 徽标）+ 行情来源徽标（`PAPER 模拟` / `OKX 模拟盘` / `OKX 实盘` / `回测 · 合成`）。
- **周期**：`1m` `5m` `15m` `1h` `4h` `1d` 分段按钮（默认 15m）。
- **视图**：`K线` / `深度图` 分段按钮（热键 `D`）。
- **叠加开关**：`MA`（MA 周期列表，默认 5/10/20）、`成交量`、`量叠`、`网格`（浅灰虚线网格）——切换即时生效并写回 `ui.json.chart`；量叠把成交量放到主图底部 22%，柱体统一 50% 不透明度。**EMA / BOLL 与副图指标**在 `⚙ 指标` 里设置（不是工具条按钮）。
- **重置视图**：恢复默认缩放（含 K 线高度/Y 轴比例）/平移/Y 偏移并回到最新（同 `R`/双击）。
- **`⧉`**：在独立窗口打开当前图表（§2.4）。
- **`⚙ 指标`**（最右）：打开 `指标设置` 对话框（§4.5）；紧凑模式显示“指标”，1366/1180 窗口下仍可见。悬停 tooltip 显示当前 MA/EMA/BOLL/副图/价格范围摘要。
- 右侧 `chart_status`：数据更新状态/错误提示（悬停看详情）。

### 2.3 底部状态栏（26px）

- 连接状态：`PAPER · 模拟盘 · 已连接` / `OKX … · 已连接` / `回测研究 · 离线合成` / `… · 引擎未运行` / `重连中…`。
- 数据源（如 `数据源 Synthetic 合成研究行情 · 合成`）；当前方案；模式；风控（`风控正常` / `风控熔断`，悬停看回撤/上限/连续亏损）；`仅供研究，不构成投资建议`；`更新 HH:MM:SS`（上次成功读取快照的本机时间）。
- **右下角 API 延迟角标**（footer 最右，来自 snapshot `api_latency_ms` / `api_latency_at_ms` / `api_latency_source` / `api_latency_ok`，真实请求耗时，非固定值）：
  - OKX：`API 延迟 X ms`——≤300 绿 / ≤800 橙 / >800 红（失败/未连接提示相应颜色）；当前网络较慢时可能显示秒级真实值。
  - Paper：`本地模拟 · X ms`（绿，约 0–16ms；tooltip 注明“本地模拟撮合延迟，不代表真实网络延迟”）。
  - 回测：`回测 · 离线`（灰）；无值：`API 延迟 —`。tooltip 显示来源与更新时间。
- 右上/右下 **toast**：操作成功/失败/警告提示（info/success/warn/error），不阻塞；错误详情通常还会弹 `ErrorDialog` 或写入运行日志。

### 2.4 分隔条、可调大小与独立窗口

- **分隔条 7px**（可见手柄）：可拖左侧「行情观察」宽度、右侧「交易侧栏」宽度、中央主图/底部 Dock 的上下高度；尺寸防抖写回 `ui.layout`（`watchlist_width`、`order_panel_width`、`dock_height`），下次启动恢复。范围保护：Watchlist 约 236–520px、OrderPanel 约 316–560px、Dock 约 130–600px。
- **Dock 默认高度 330px**（旧默认 232 自动视为 330）；选「回测报告」且**用户未手动拖过**时自动拉到 **380px**，离开回测报告恢复基准高度；一旦你手动拖动过分隔条，就以你的尺寸为准（不再自动放大）。`面板 ▾` 可切换 Watchlist / 交易侧栏 / 底部面板显示，或 `重置面板布局`。
- **独立窗口**（`⧉` 按钮）：底部四卡（策略因子 / 回测报告 / 深度盘口 / 运行日志）标题行均有 `⧉ 独立窗口`；左侧 Watchlist 标题行、右侧 OrderPanel 标题行、主图工具条也各有 `⧉`。
  - **四卡**：`⧉ 独立窗口` 会为对应页新建独立 `CardWindow`（独立实例，带定时刷新：深度约 900ms/回测 1400ms、日志约 3.5s；主窗口 Dock 不受影响）：回测报告 **1360×880**、策略因子约 1100×720、深度盘口约 1100×780、运行日志约 1100×760。
  - **Watchlist / OrderPanel / Chart**：从主窗口**reparent**（同一个控件，不是复制）：行情观察约 360×820、交易侧栏约 430×880、图表约 1180×780；**v5.2**：图表弹出后主图区自动最小化（`chart_column` 隐藏、dock 占满中心），**不再显示占位提示**（`_chart_placeholder` 不再创建）；关闭后重新挂回 chart 并恢复默认 chart/dock 比例（330；回测 tab 380）；Watchlist/OrderPanel 弹出后自动收起，关闭恢复默认 258/334 并持久化。
  - 再次点击 `⧉` 或菜单会**聚焦已有独立窗口**（不重复开）；关闭独立窗口后：四卡停止刷新定时器（主窗口 Dock 原样保留），Watchlist/OrderPanel/Chart **自动回到主窗口原布局**；关闭独立窗口不影响主程序继续运行；关闭主窗口/退出会一并清理。

## 3. 左侧「行情观察」

- 标题 `行情观察` + 数量徽标；右上 `全部标的 2,135` 按钮（数字来自 `config/instruments.json` 目录总数；点击打开「全部标的」浏览器，§3.1）；`管理收藏` 打开收藏管理对话框；`⧉` 在独立窗口打开（§2.4）。
- 筛选下拉：`全部标的`、`★ 收藏 (N)`、`◆ 分组名`（来自 `favorites.json`）；搜索框 `搜索当前自选（代码 / 名称）`。
- 列表行：星标 ☆/★（点击直接收藏/取消，立即保存）；标的显示名；**类型徽标**（`永续` / `现货` / `交割`；非交易品种另有 `仅行情` 徽标）；最新价与 24h 涨跌幅（绿涨红跌）；右侧 **Sparkline** 缩略图。
- 点击某行：切换当前标的（主图、下单票、深度盘口同步）；选中行高亮。仅行情品种同样可看 K 线/深度图，但下单票全程禁用（§5.2）。
- 底部页脚：`缩略图 3.6s 自动刷新`（真实/OKX）或 `缩略图 3.6s · 模拟行情`（Paper）或 `回测模式 · 合成缩略图`；右侧 `N 标的`；状态点颜色表示适配器连接/回测。
- 空态：`没有匹配的标的 / 试试调整筛选或搜索关键词。`
- 缩略图约每 3.6 秒刷新一次（仅窗口可见时），也可 `F5` 立即刷新；失败时页脚提示“缩略图刷新失败 · 稍后重试”。
- 列表/搜索为空时主图仍保持上次标的（如有）；启动时默认选择第一个标的（`symbols.json` 顺序，通常 BTC-USDT-SWAP）。

### 3.1 全部标的浏览器（`SymbolBrowserDialog`）

入口：左栏 `全部标的 2,135` 按钮。非模态单例对话框（主窗口可继续操作），标题 `全部标的 · TradingFlow`。

- **目录来源**：`config/instruments.json`（`schema=tradingflow.instruments.v1`，OKX 公共 `/api/v5/public/instruments` 快照，`captured_at=2026-12-25`；只读，不含密钥）。共 **2,135** 个产品：**SPOT 现货 1,260 / SWAP 永续 573 / FUTURES 交割 302**；其中 **558 个 USDT 线性永续可交易**。现货、交割、非 USDT 永续、反向永续**仅行情，不支持下单**。目录是公共产品快照，**不受 OKX 私有凭证权限影响**；OKX 公共行情已实测，私有交易未验收。
- **顶部**：标题 `全部标的`；统计行 `永续 573 · 现货 1,260 · 交割 302 · 可交易 558`；来源 `来源 OKX 公共产品（只读）`；搜索框 `搜索 symbol / 币种 / 名称（如 BTC、ETH、永续、USDT）…`；类型筛选 chips：`全部 2,135`、`永续 573`、`现货 1,260`、`交割 302`、`★ 自选 N`；`显示 N` 计数与 `清空筛选`。
- **虚拟化表格**（`QTableView` + 模型/代理，2,135 行不卡顿）：列 `★`、`标的`（显示名 + 代码）、`类型`（类型徽标）、`交易状态`（`可交易` / `仅行情`）、**`最大杠杆`（v4；OKX 公共目录 `max_leverage`，如 BTC 100×、1INCH 20×；tooltip 注明“来自 OKX 标的目录；实际杠杆以 OKX 账户同步为准”）**、`最新价`。搜索匹配 symbol / 币种 / 名称 / 类型 / 说明；筛选与搜索可叠加。空态：`没有匹配的标的` / `还没有自选标的`。
- **激活**：**双击某行**或选中后点 `查看 K 线` → 调 `bridge.activate_symbol(symbol)`：动态激活进 active 列表、加入自选、切换主图/下单票/盘口，并关闭浏览器（激活结果写入 `runtime_state.json` 的 `activated_symbols`，重启后恢复；默认 6 个核心自选不变）。`☆/★` 可直接加入/移出自选（移出不影响其在全部标的中）。
  - Paper 下新激活标的行情为**合成行情**；OKX 下为**真实公共行情**（K 线/盘口/逐笔，公共只读）；非交易标的的 K 线/深度图正常显示，但下单会被禁用（后端 `INSTRUMENT_NOT_TRADABLE` 兜底）。
- 加载失败显示 `无法加载全部标的` + `重试`；`关闭` 只关浏览器，主窗口继续运行。

## 4. 中央主图：K线 与 深度图

### 4.1 K线视图

- **画布**：MT5 Light 白底 + **浅灰虚线网格**（`chart_grid=#D2D8E0`，虚线 `grid_dash=[4,4]`）；**绿涨红跌**（`up=#199C61`、`down=#D94A4F`，影线/实体同色系）；右侧价格轴 + 底部时间轴；最新价线（`chart_last_price=#1F6FD6`）。
- **主图叠加**：**MA**（默认 5/10/20；`MA` 工具条开关）、**EMA**（默认关，12/26）、**BOLL**（默认关，20×2.0）——EMA/BOLL 在 `⚙ 指标` 里开关，均为本地计算；成交量副图（默认高度比例 0.18，涨绿跌红；可切换主图底部 22% 量叠，柱体统一 50% 不透明度）、回测买卖/信号标记（仅回测模式且有对应周期结果时）；`MA`/`成交量`/`量叠`/`网格` 可独立开关；`ui.chart.show_*` 持久化。主图顶部标的/OHLC/MA 数据层可通过标的名右侧同高圆角方形 `+/−` 开关折叠，折叠后仅保留无背景黑色标的名与开关，状态保存到 `ui.chart.header_collapsed`。左侧绘图工具栏新增「吸附」开关与开盘/收盘/最高/最低锚点选择；**吸附仅作用于绘图对象，图表本体不参与**。时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点；新建/移动/缩放图形按锚点吸附，图形 JSON 记录 `snap_anchor`，长按图形可改锚点或关闭该图形吸附。
- **副图指标**：默认 **MACD(12,26,9)**，可切 RSI(14) / KDJ(9,3,3) / ATR(14) / 无；独立 header 显示 `DIF/DEA/柱`、`RSI(14)`、`K/D/J`、`ATR(14)` 数值；RSI 有 30/70 参考线 + 50 中线，MACD 有零轴；随悬停更新；数据不足 `—`。详见 §4.5。
- **K 线高度（Y 轴比例）**：鼠标移到右侧价格轴上滚轮连续调整（见 §4.2）；`price_zoom` 默认 1.0、范围 0.10–4.0；只改纵向价格比例，不改时间跨度/蜡烛宽度/数据。v3 默认 `price_range_mode="locked"`（锁定初始区间）：按打开/重置时默认可见窗口 K 线 high/low + 8% padding 锁定，**平移/时间缩放不改 K 线高度**（新数据只扩展不收缩；`all` 全部数据固定 / `visible` 旧行为可在指标设置切换）。
- **悬停 OHLC**：鼠标移到 K 线时，左上角图例随该 bar 显示 **时间 / 开 / 高 / 低 / 收 / 涨跌（% 与绝对值）/ 振幅 / 成交量** + 已启用指标值（MA/EMA/BOLL）；离开图表回到最新 bar。**未完成 K 线**（live 最后一根 `bar.time+周期>当前` 或 `confirm=0`/`complete=false`）**不显示“收”**，改显示 `未完成 · 形成中` 徽标；回测 K 线全部完成、正常显示。图例与轴文字使用等宽数字字体。
- **数据**：`bridge.klines(symbol, timeframe, limit=ui.chart.history_bars)`；加载中/失败状态在 `chart_status` 或图内提示（失败不会清空已有 K 线，旧响应按序号丢弃）。K 线约 1.2s 刷新（`chart.refresh_ms` 缺省 1200ms，范围 300–10000ms；最后一根可为未收盘）；`F5` 立即刷新。
- **来源标注**：K 线徽标 `Paper 模拟`（Paper 合成行情）/ `实时`（OKX 真实行情）/ `回测`（回测数据源）/ `等待行情`；工具条来源徽标来自环境（`PAPER 模拟` / `OKX 模拟盘` / `OKX 实盘` / `回测 · 合成`）。

### 4.2 连续缩放、XY 平移与重置（核心交互）

| 操作 | 效果 |
|---|---|
| **普通滚轮**（绘图区内，非价格轴） | **连续无级缩放时间跨度**：`bar_spacing` 乘以 `exp(-delta × wheel_zoom_sensitivity)`（默认 0.0016），浮点范围 `3.5–40.0` 像素/根；**无档位、无步进、无吸附/刻度感**；以鼠标所在 K 线为锚点（缩放时鼠标下不动）；HUD 提示“时间跨度连续缩放 · N 根”。v3 默认 `price_range_mode=locked` 下**不改 Y 比例**（K 线高度不变）；`all`（全部数据固定）/`visible`（旧行为）见 §4.2 注。 |
| **`Shift` + 滚轮** | **连续无级调整蜡烛实体宽度**：`candle_width_ratio` 按 `shift_wheel_width_sensitivity`（默认 0.0014）连续变化，范围 `0.10–0.98`；**不改**时间跨度/偏移；HUD 提示“蜡烛实体宽度 · xx%”。在**任意区域（含价格轴）**均优先于其它滚轮行为。 |
| **鼠标在右侧价格轴上滚轮** | **连续无级调整 K 线高度（Y 轴价格比例）**：`price_zoom` 乘以 `exp(delta × price_wheel_sensitivity)`（默认 0.0016），范围 `min_price_zoom=0.10`–`max_price_zoom=4.0`（`1.0` = 该基准上的默认倍率）；**向上滚拉高、向下滚压矮**；以鼠标所在 y 的价格为锚点（该价格位置保持不动）；**不改**时间缩放/蜡烛宽度/拖拽偏移；HUD 提示“K线高度连续缩放 · xx%”。生效区：**右侧价格轴列**（`x ≥ 绘图区右边界`，纵向从图表顶部/图例下方到时间轴上沿；含价格刻度标签、轴列空白及成交量右轴空白）；**不含**绘图区、顶部图例带和底部时间轴。 |
| **左键拖拽** | **同时平移时间（X）与价格（Y）**：左右拖动回看历史（默认 `locked` 下横向拖动**不改 Y 比例**）；**上下拖动价格图**（Y 偏移，`price_shift_px`）；拖拽时鼠标变抓手，松开结束。K 线模式下生效（深度图不拖拽）。 |
| **双击主图** / `R` / 工具条 `重置视图` | 恢复默认 `bar_spacing` / `candle_width_ratio` / `price_zoom=1.0`、`right_offset=0`、`price_shift_px=0`、Y 锚定偏移=0：**回到最新行情并清除 Y 偏移**；HUD“视图已重置 · 回到最新”。 |
| **移动鼠标** | 十字光标、价/时标尺；左上角悬停 OHLC + 涨跌/振幅/成交量/指标值（见 §4.1）；未完成最后一根不显示“收”，显示 `未完成 · 形成中`。 |
| **`F5`** | 刷新快照、K线/盘口、当前 dock 页与缩略图；toast“已刷新行情、方案与界面数据。” |
| **`D`** | 切换 K线 / 深度图。 |

- 视图范围是连续状态，**没有“步进缩放”或“刻度吸附”**；`bar_spacing`、`candle_width_ratio`、`price_zoom`、`right_offset` 都是浮点。
- 缩放参数可在 `ui.json.chart` 调整：`bar_spacing`（10.5）、`min_bar_spacing`（3.5）、`max_bar_spacing`（40.0）、`candle_width_ratio`（0.66）、`min_candle_width_ratio`（0.10）、`max_candle_width_ratio`（0.98）、`wheel_zoom_sensitivity`（0.0016）、`shift_wheel_width_sensitivity`（0.0014）、`right_padding_bars`（4.0）、`price_zoom`（1.0）、`min_price_zoom`（0.10；旧 0.35 自动迁移）、`max_price_zoom`（4.0）、`price_wheel_sensitivity`（0.0016）、**`price_range_mode`（`all`）**。
- **`price_range_mode`**：`locked`（默认，**锁定初始区间**，推荐）= 按打开/重置时**默认可见窗口** K 线的 low/high + **8% padding** 锁定基准 → 横向拖拽 / 时间滚轮缩放不改 Y 比例（同一 K 线高度不变），X 轴仍自由拖动/缩放；仅锁定后新到达/仍在形成的 bar high/low 超出才**扩展**、不收缩（旧历史不触发）；重置/切标的/周期/模式会重新锁定。`all`（**全部数据固定**）= 全部已加载 K 线 low/high + 8% padding（历史极值可能压缩近端 K 线）；`visible`（**可见范围，旧行为**）= 按当前可见 K 线重算 → 平移/时间缩放会改变纵向比例。在 `⚙ 指标` → `指标设置` → `价格范围` 切换（`锁定初始区间（推荐）` / `全部数据固定` / `可见范围（旧行为）`）并应用。`price_zoom` 的 Y 轴滚轮高度缩放、Y 拖拽、双击/`R` 重置均叠加于该基准，语义不变。
- 拖拽/缩放/重置只影响视图，不修改数据；**切换标的、周期或运行模式时图表会重置视图**（恢复默认缩放、K 线高度 `price_zoom` 并回到最新、清 Y 偏移）；回测标记仅在与当前 symbol+timeframe 匹配时绘制。
- **K 线高度缩放**（价格轴滚轮）以鼠标所在价格位置为锚点，内部锚定偏移与拖拽的 `price_shift_px` 分开保存（总纵向偏移 = 拖拽偏移 + 锚定偏移）；它只影响 K 线纵向比例，不改变时间缩放/蜡烛宽度/回测标记数据。
- 深度图模式不响应滚轮缩放（含价格轴 Y 缩放）与拖拽；`price_zoom` 保留当前值，切回 K 线仍生效；`R`/双击仍可重置视图状态（`price_zoom` 回默认；切回 K 线生效）。
- `Shift`+滚轮在价格轴上仍是“蜡烛实体宽度”，不会触发 K 线高度缩放；鼠标在绘图区/底部时间轴/顶部图例带时普通滚轮仍是时间跨度缩放。

### 4.3 深度图（实时盘口深度）

- 切换：工具条 `K线`/`深度图` 或 `D`。深度图模式加载当前标的盘口（`bridge.orderbook(symbol, depth=ui.depth.default_levels)`，默认 **50 档**，范围 1–50）；约每 `ui.depth.refresh_ms`（默认 **800ms**）刷新；加载中/失败在图内提示（失败保留旧数据并稍后重试，`chart_status`/toast 提示）。
- 画面：累计买卖深度曲线/面积（买盘绿、卖盘红，`ui.depth.bid_color/ask_color/bid_fill/ask_fill`）、价格/数量轴、最新价/点差等；标注**来源**（图内徽标）与图例。来源由 `_depth_source()` 判定：
- **`实时盘口`**：`simulated=false` 且非回测 → OKX 真实订单簿（适配器 `GET /api/v5/market/books`）；**OKX 公共只读盘口已实测**（含 SWAP/SPOT/FUTURES），真实 live 只读已实测（v3.2，未下单）；真实下单未验收；
  - **`模拟盘口（Paper）`**：Paper 模拟所返回的模拟盘口（`simulated=true`）；
  - **`回测合成盘口`**：`mode=backtest` 时按最新收盘价用 `synthetic_orderbook()` 合成（`simulated=true, method=synthetic`）。
- 深度图是**当前盘口快照的累计深度**，不是历史 L2 热力、不是逐笔足迹、不重建大单流向；**足迹/热力已整体删除**，没有任何开关或入口。不要用 Paper/回测盘口推断真实流动性。
- 深度图模式下滚轮（含右侧价格轴）不改变 K 线视图或 `price_zoom`；切回 K 线保留之前的 `price_zoom`；`R`/双击可重置。
- 详细盘口档位与逐笔见底部「深度盘口」标签页（§7.3）；自动化模式 `GET /api/orderbook?symbol=&depth=` 是同一数据源。

### 4.4 图表加载与错误

- 状态：`等待数据` → 加载 → `已更新 HH:MM:SS` / `N 根 · 15m` 等；错误时 `chart_status` 显示“图表刷新失败”并（节流）toast；保留旧图，不崩溃。
- 快速切换标的/周期/视图时旧请求会按递增序号丢弃，不会把旧标的数据画到新图。
- 回测模式下 K 线来自回测数据源（默认 `synthetic`）；深度图为合成盘口，盘口页同源标注。
- 图表约 1.2s 刷新（`chart.refresh_ms` 缺省 1200ms；深度图按 `depth.refresh_ms` 默认 800ms）；`F5` 强制刷新当前视图。窗口隐藏/关闭时定时器停止。

### 4.5 本地指标与 `指标设置` 对话框（v3）

- **入口**：K 线画布右上角 / 主图工具条最右 **`⚙ 指标`**（紧凑模式显示“指标”，1366/1180 窗口仍可见）；tooltip 显示当前指标摘要。点击打开 `IndicatorSettingsDialog`（`指标设置`，约 **620×640**、内容可滚动、最小 580×560，`Esc`/`取消` 关闭）。
- **对话框内容**（自上而下）：
  1. **主图叠加**：`MA 均线`（复选框 + `周期` 输入，如 `5,10,20`）、`EMA 指数均线`（复选框 + 周期，如 `12,26`）、`BOLL 布林带`（复选框 + `周期` 5–100 + `标准差倍数` 0.5–4.0，默认 20 / 2.0）＋颜色示意。
  2. **副图指标**：下拉 `MACD` / `RSI` / `KDJ` / `ATR` / `无`（默认 MACD）；对应参数：MACD `快线` 2–100、`慢线` 3–200（**必须大于快线**）、`信号线` 2–50（默认 12/26/9）；RSI 周期 2–100（默认 14）；KDJ RSV/K/D 周期各 2–100（默认 9/3/3）；ATR 周期 2–100（默认 14）；选 `无` 时隐藏副图。
  3. **价格范围（Y 轴）**：`锁定初始区间（推荐）`（`locked`，默认） / `全部数据固定`（`all`） / `可见范围（旧行为）`（`visible`）——含义见 §4.2；切换即时更新下方提示。
  4. **底部按钮**：`恢复默认` / `取消` / `应用` / `应用并关闭`；状态/错误文本条。
- **校验**：MA/EMA 周期用逗号或空格（含全角）分隔，**1–8 个互异整数，2–200**（如 `5,10,20`；重复/超范围/非数字报错）；BOLL 周期 5–100、倍数 0.5–4.0；RSI 周期 2–100；MACD 慢线必须大于快线；KDJ/ATR 周期 2–100。非法输入显示红色错误条，**不关闭窗口、不丢草稿、不写入**。
- **应用/保存**：`应用` 或 `应用并关闭` → 校验 → 合并当前 chart 配置 → `bridge.update_ui({"chart": ...})` 写 `<data_dir>/config/ui.json` 的 `chart` → `chart.apply_ui_config()` 即时重绘。`应用` 后窗口保持打开（可继续调）；`应用并关闭` 保存后关闭；`取消` 不保存已改内容；`恢复默认` 只把控件重置为内置默认（MA 5/10/20、EMA 12/26 关、BOLL 20×2.0 关、副图 MACD 12/26/9、价格范围 锁定初始区间），**仍需点 `应用` 才写入**。失败时显示中文错误（不写入/不丢输入）。
- **副图绘制**：位于成交量副图下方、与主图共享 x 轴与右侧价格轴。`MACD(12,26,9)`：`DIF` / `DEA` 曲线 + `柱`（`DIF−DEA`，红绿，本实现**不乘 2**）+ 零轴；`RSI(14)`：0–100 坐标，30/70 虚线参考线 + 50 中线；`KDJ(9,3,3)`：`K`/`D`/`J` 三线（自适应 0–100 坐标）；`ATR(14)`：ATR 曲线（0 起自适应）。header 显示 名称/参数 + 当前（悬停到某根时为该根，否则最新）数值；不足周期/无数据显示 `—`。
- **本地算法**（纯函数，无网络/无第三方指标服务；OKX 公共 API 只提供 OHLCV）：
  - **MA**：简单移动平均（`period` 根收盘价均值）；**EMA**：以首个 `period` 的 SMA 为种子（TA-Lib 风格），不足周期 `None`；**BOLL**：中轨 SMA，上下轨 = 中轨 ± `mult` × 总体标准差（ddof=0）。
  - **MACD**：`DIF = EMA(fast) − EMA(slow)`，`DEA = EMA(DIF, signal)`，`柱 = DIF − DEA`；**RSI**：Wilder 平滑（不足 `period+1` 根为 `None`；全跌→100、全涨→0、全平→50）；**KDJ**：`RSV=(C−LLV)/(HHV−LLV)×100`，K/D 以前值 50 起按 `(n−1)/n` 平滑，`J=3K−2D`；**ATR**：`TR=max(H−L, |H−Cprev|, |L−Cprev|)`，首值取前 `period` 个 TR 均值，随后 Wilder 平滑。
- **配置键**（`ui.chart`，默认值）：`show_ma=true`、`ma_periods=[5,10,20]`、`show_ema=false`、`ema_periods=[12,26]`、`show_boll=false`、`boll_period=20`、`boll_mult=2.0`、`sub_indicator="macd"`、`rsi_period=14`、`macd_fast=12`、`macd_slow=26`、`macd_signal=9`、`kdj_period=9`、`kdj_k_period=3`、`kdj_d_period=3`、`atr_period=14`、`price_range_mode="locked"`（可选 `all` / `visible`）、`volume_overlay=false`、`header_collapsed=false`。均持久化到 `ui.chart`；缺省/非法值回退默认（`price_range_mode` → `locked`）。
- **范围**：图表指标只用于显示/研究参考，**不参与策略信号、因子工坊、回测引擎或下单**；图表**没有右键菜单**（设置入口只有工具条与 `⚙ 指标`）；切换标的/周期/模式时指标随 K 线重算；除权/缺数据/未完成 K 线会影响数值；不同软件（TA-Lib、TradingView 等）在 EMA 种子、MACD 柱（是否 ×2）、KDJ 平滑、ATR 初始化等细节上可能不同；不构成投资建议。

### 4.6 AI 自定义指标（v4，`AI 自定义指标` 对话框）

- **入口**：`⚙ 指标` → `指标设置` → **`✨ AI 自定义指标…`**（指标设置内入口；对话框约 **720×720**，最小 640×580，可滚动，标题 `AI 自定义指标`；`关闭` 后已添加/启停/删除已生效）。
- **已添加列表**：显示 `已添加 N 个自定义指标（M 个启用）`；每项有名称、`主图叠加`/`副图` 徽标、来源（`AI 生成`/`本地示例（非 AI 生成）`等）、公式、描述、`启用` 复选框、`×` 删除。**启用/停用/删除立即写 `ui.chart.custom_indicators` 并重绘图表**（无需再点应用）。
- **描述并生成**：多行输入（**4–500 字**；`填入示例` 可点 3 个描述）、可选 `名称（可选，≤24 字）`、`AI 生成`（后台异步，不阻塞 UI）、**`本地演示生成（非 AI）`**（无需 Key；关键词规则/模板，`demo=true`、`model=local-demo`、warnings 明确“本地演示生成（非真实 AI 模型）”）、`重新生成` / `取消`。
- **AI 配置**：复用 设置 → 智能体 API（OpenAI 兼容）。未配置时提示去配置；`AI 生成` 会得到 `AI_NOT_CONFIGURED` 指引，**不会用本地结果冒充 AI**；未配置时仍可用本地演示或下方 3 个本地示例（**EMA9 示例（主图）**、**偏离度% 示例（副图）**、**RSI14 示例（副图）**；`source=user`，描述/徽标标“本地示例（非 AI 生成）”）。
- **生成预览**：显示 `预览` 徽标、来源/模型/耗时/生成时间、名称、`主图叠加`/`副图`、描述、warnings、公式列表（名称/表达式，≤3 条）与 `添加到图表`；`添加到图表` 后加入已添加列表并持久化 `ui.chart.custom_indicators`（已加入显示 `已添加`）。
- **公式 DSL（安全白名单，本地计算）**：变量 `open/high/low/close/volume`；函数 `ma(x,n)`、`ema(x,n)`、`rsi(x,n)`/`rsi(n)`、`atr(n)`、`std(x,n)`、`highest(x,n)`、`lowest(x,n)`、`abs(x)`、`max(a,b)`、`min(a,b)`、`ref(x,n)`；仅 `+ - * / %`、一元 `±`、数字、括号；周期必须为**整数字面量**（`ma/ema/std/highest/lowest/atr/ref` 1–500（`ref` 0–500）、`rsi` 2–500）；**v5.1 起支持单个比较（1/0，见 §4.10）；仍禁**属性/下标/lambda/字符串/逻辑/条件/关键字参数/任意代码（`ast` 白名单校验 + 自实现求值，不使用 `eval/exec`）。每指标 1–3 formulas、`expr≤300`、`name≤24`（公式名 1–12 唯一）；`kind=overlay`（主图叠加线）或 `oscillator`（自定义副图）；另有 `id`（3–32 位 `[a-z0-9_]`，缺省自动生成）、`enabled`、`source`（`ai`/`user`）、`created_at_ms`。warmup 不足/除零/非有限输出 `None`→图例 `—`；坏 spec/禁用项静默跳过，不影响内置指标。
- **图表表现**：overlay 用主图价格轴，主图图例新增 `AI 自定义` 行（指标名 + 各公式名/值；hover 跟随、None→`—`）；**不改变 `price_range_mode=locked` 价格基准**。oscillator 在副图区新增**共享紧凑 pane**（内置副图下方；若 `sub_indicator=无` 则在成交量下方；高度约 40–46px，短窗 38–42）；多条公式共用 pane、按可见范围全局 min/max 定标、零轴虚线、header `AI 指标 · 名称(公式 值 …)`、hover 跟随；全 None 显示数据不足；窗口极小会自动隐藏/让出副图。`chart.indicator_snapshot()["custom"]` 返回 `{spec_id: {formula_name: value|None}}`；清空 custom 后布局/图例与旧版一致，切换配置保留视窗/缩放/平移/锁定区间。
- **边界**：自定义指标**仅用于显示/研究参考，不参与策略信号、因子工坊、回测或下单**（与因子 `FactorEngine` 无关）；overlay 只适合价格量纲（RSI/ATR 等请用 oscillator）；多个 oscillator 共用 pane 按全局 min/max 定标，混量纲会压扁小量纲；1536 主窗同时开 overlay+osc 时价格区约 220px；**真实 AI 模型已验证部分路径（v4.1：用户自配模型生成 SMC 结构区块；AI 优化实模已实测通过）**，输出质量因模型而异，需复核；本地演示/示例**不是 AI 输出**。

### 4.7 K 线倒放（v4.2；v5.2 回放控制条头部化 + 指标即时演算）

- **入口**：主图 toolbar（`网格` 与 `重置视图` 之间）**`倒放`** 按钮（`chartReplayBtn`，checkable；倒放中 checked；tooltip 提示；**深度图模式点击提示先切回 K 线**）；`chart.replayStateChanged(bool)` 同步按钮；`chart.toggle_reverse_replay()` 开/关。
- **行为**：开启时快照当前 K 线（初始显示全部），从最新一根起逐步隐藏最近 bar；**1×=600ms/根**，0.5/2/4×=1200/600/300/150ms；**最少保留 12 根**；到最早自动暂停并显示 `已到最早`；暂停/继续；手动单步 `-1`/`+1` 自动暂停；不循环。每步仅切片内存 `_klines`，**不写 bar、不改数据源/回测引擎/策略/下单**；按切片重算内置指标（MA/EMA/BOLL/MACD/RSI/KDJ/ATR）与 AI 自定义指标（无未来函数）；HUD/图例/最新价/时间轴为 cutoff；倒放中价格轴临时 `visible` 自适应，退出恢复原 `locked` 基准/视窗/全量指标/标记。
- **回测标记/live**：回测 B/S 等标记只显示 `time ≤ 当前回放最后一根 time` 的（600→547 时 3/6；`_markers` 不删），退出恢复 6/6；回测 badge/kline_meta 保留；倒放中 live/Paper 新数据仅暂存，退出后落地最新；`reset_view`（`R`/双击）、切 symbol/timeframe/mode、切深度图、`Esc`、`退出倒放` 均恢复全量/指标/视窗/基准/标记。
- **回放控制条（v5.2 头部化）**：位于图表头部、标的物数据右侧（头部预留右侧列，图例自动收窄不重叠）；窄窗（约 <720 或条过宽）→ 图例下方独占一行、右对齐，不遮挡主图/成交量/副图/时间轴；不再贴底浮层。紧凑文案（⏸/▶、◀/▶、1×/2×/4×、退出+状态；≥1500 才完整文字）：`⏸ 暂停`/`▶ 继续`、`◀ 上一步`、`▶ 下一步`、`1×/2×/4×`（当前高亮）、`退出倒放`、状态 `倒放中 · 420 / 600 根 · 12-24 21:45`（暂停 `已暂停`/`已到最早` 文案）；HUD `倒放中 · 回溯 420 / 600 根`。内部对象名：`replayOverlay`、`replayPauseBtn`、`replayStepBackBtn`、`replayStepFwdBtn`、`replaySpeedBtn1/2/4`、`replayExitBtn`、`replayStatusLbl`。
- **公共 API**：`replay_active`、`replay_progress -> (当前显示根数, 总根数)`、`start_reverse_replay(*, speed=1.0)`、`stop_replay()`、`toggle_reverse_replay()`、`pause_replay()`、`resume_replay()`、`step_replay(direction=-1)`、`set_replay_speed(speed)`；只读 `replay_speed`/`replay_paused`。**倒放仅显示/复盘，不改变回测结果/信号/下单，也不是未来预测**。截图 35–36。


### 4.8 K 线全部历史（v4.3，`全部历史` 按钮 / `allHistoryBadge`）

- **入口**：主图 toolbar **`全部历史`**（`chartAllHistoryBtn`，checkable；`网格`/`倒放`/`重置视图` 附近；深度图提示先切回 K 线；加载中 checked；`chart.allHistoryStateChanged` 同步）+ `chart.toggle_all_history()`；公共 API：`all_history_active`、`all_history_progress_text`、`all_history_loading`、`set_all_history(enabled)`、`toggle_all_history()`。
- **请求**：`bridge.klines(sym, tf, "all")`；普通历史上限 2000→**300000**（负数/0 仍 400）；OKX 分页 `get_history_klines`（最新 300 + `/history-candles` after 向更早，每页≤100、升序去重、含最新未收盘；限速≤18–20 req/2s；cancel/progress）；**安全上限 300,000 根**（15m BTC 全量实测 246,456 根；1m/5m 截断最近 30 万（预计约 6–7 分钟，未实跑）；非 OKX all 上限 1 万）；**首次加载可能数分钟**（15m 原始串行估算约 15.7 分钟 → 3.1× 加速；实测并行 **301.278 秒（5 分 01 秒）**；并行策略：有效 target≥8,000 且周期≤1h（1m/5m/15m/1h）时间窗并行，4h/6h/12h/1d 串行；`limit≤1000` 走旧路径；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级））；1d 全量 2552 根 9.933s（串行）；15m 1500 根 4.842s；**图内超时 900s**。
- **行为**：加载中保留旧图 + 右上黄色 `allHistoryBadge` `全部历史加载中… 首次读取 OKX 全量历史可能需数分钟`；完成后蓝色 `全部历史 · N 根 · 起点 YYYY-MM-DD`；加载/全部历史期间暂停 live 周期轮询；`refresh_now` 重拉 all；失败/空/超时自动退出 + 错误显示 + 可重试（晚到旧响应丢弃）；关闭按普通 limit 重拉；`reset_view` **不退出**全部历史（只复位视窗/重算锁定）；切 symbol/timeframe/mode/深度图自动退出并恢复普通范围；**用户 data `history_bars`/`backtest_chart_bars` 可设 1500（新装默认仍 420/600）**；全部历史与倒放/AI 自定义指标/回测标记同用（5000→4200→最少 12→退出恢复 5000，badge 保持）。
- **边界**：全部历史只扩大可加载范围，**不会把 30 万根塞满屏**——默认仍最新窗口约 88 根，可拖拽/滚轮/缩小间距回看；超大历史一次性指标/倒放每步 O(n) 可能较慢；全部历史是历史切片，不是未来预测；回测为 50–16000 根（v4.4；全部历史不改回测范围/引擎）；深度图不支持。截图 38–40。

### 4.9 v5.0 自定义指标中心（社区库 / Pine v6 / JSON / AI）与因子公式页

- **入口**：主图 `指标` → `指标设置` → `自定义指标`：`✨ 自定义指标中心…`、`🌐 社区指标库…`、`</> Pine / JSON 自定义…`；`AICustomIndicatorDialog`（标题 `自定义指标`）3 个 Tab：`AI 生成 / 已添加`、`社区指标库`、`Pine / JSON 编辑器`；`帮助 → 自定义指标`/编辑器/因子公式页均打开 **docs/CUSTOM_INDICATORS_GUIDE.md**。
- **社区指标库**：23 条（16 Pine + 7 JSON；5 类：趋势/动量/波动/量价/通道；`复合` 可筛选但无条目）；搜索（名称/简介/标签）、分类、`刷新`、列表（名称/分类/引擎/简介/标签）、详情（ID/引擎/输入参数/代码预览）、`加入图表`（校验通过→`source:"community"`、`community_id`、id 前缀 `community_` 自动去重）、`复制代码`；只读。
- **Pine / JSON 编辑器**：模式 `Pine Script v6` / `JSON 公式`；模板下拉（Pine：SuperTrend ATR/EMA 金叉/RSI14；JSON：EMA 双线差）；名称/类别；代码区；`校验`（`validate_custom_indicator`）；`从文件导入…`（`.pine`/`.json`；单对象或 `{indicators:[...]}` 批量；`批量 JSON 校验通过后自动加入` 默认勾选）；`加入图表`（校验通过才可点；`source:"user"`、自动 id/去重）；错误区/结果区。
- **AI**：`AI 生成 / 已添加`：描述 4–500 字、名称≤24、`输出格式` `自动`/`Pine Script v6`/`JSON 公式`、`AI 生成`、`本地演示生成（非 AI）`、本地示例（EMA9/偏离度%/RSI14/SuperTrend Pine）；生成→校验（失败修复 1 次）→预览（engine 徽标/模型/耗时/线名）→`添加到图表`；未配置 Key 提示去 `设置 → 智能体 API`。
- **内置 43 + 副图 8**：`指标设置` 主图叠加 MA/EMA/BOLL 不变；副图下拉新增 `CCI`/`Williams %R`/`ROC`/`MFI`/`OBV`/`ADX`/`TRIX`/`动量震荡 AO`（+旧 MACD/RSI/KDJ/ATR）；图表 `TRIX` 标准参数 **12**（内置 `trix` 默认 15，两处独立）；v5.0 图例徽标/副图 header/缺省名/空态通用文案为 **`自定义指标`**（不再写「AI 自定义」，Pine/社区/JSON 通用；spec name/plot 名保留）；完整清单见指南 §6；因子工坊的指标因子下拉为 43 个 builtin。
- **因子工坊第 6 Tab `因子公式`**：左侧名称/分类/说明/公式、`校验`/`预览`（迷你折线）/`保存到因子公式库`/`清空`；卡片：8 张原始数据、运算符、函数模板、社区指标卡片；右侧 `因子公式库` 卡片（载入/加入当前方案/复制/删除）；`FactorEditDialog` 顶部 `从公式库载入…`。详见指南 §8/§9 与 §8 章。
- **K 线缓存/性能**：v5.0 历史 K 线缓存 `<data>/klines_cache/…` 与时间戳增量同步（默认 30s）在后台自动生效；真实本地优先回测 9000×4h×2 冷 26.12s/热 1.40s、16000×15m×1 冷 27.19s/热 4.51s（均 <30s）；4 标的 16k 冷启动约 65s（首次不可能 <30s）；见 01 §16.10、05 §3.17。
- 截图：43-community-indicators、44-pine-supertrend、45-indicator-editor、46-factor-formula-editor、47-factor-formula-library、**48-factor-edit-link**。

### 4.10 v5.1 Pine 官方 SuperTrend / 公式比较 / 因子公式页布局

- **Pine 官方 SuperTrend**：编辑器可用 `[st, dir] = ta.supertrend(factor, atrPeriod)`（`factor` 在前；`direction` **-1=上升、+1=下降**；warmup 前 `atrPeriod-1` 根 st/dir=na；`st` 与社区 `supertrend_atr` 逐值一致）；社区 SuperTrend 模板（显式 ATR bands）仍可用，两者 `st` 逐值一致；官方完整 4 plot 样例/错误见指南 §3.1；`ta.supertrend` 需恰好 2 个不同变量解构（`[st]`/`[a,b,c]`/`[a,b]=close`/`var [..]` 等中文行号报错）。
- **公式比较（v5.1）**：因子公式页公式支持单个 `> >= < <= == !=` → `1.0/0.0`（None 传播；如 `close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close`；可参与算术/嵌套；仍禁 `and/or/not`、链式、三元）；运算符卡片 `>` `<` 可用（`>= <= == !=` 以最终 UI 为准）；上穿/下穿/AND/OR 仍在信号逻辑/图形化关联；FactorEditDialog 提示已更新单个比较（如仍见旧提示，以后端/指南为准）。
- **因子公式页 v5.1 布局**：方案库↔编辑区、编辑区↔公式库分栏可拖动（QSplitter）；名称/分类/说明拆两行；函数卡片 6 列网格自动换行；社区 `SuperTrend` 卡片置顶；运算符卡 12 个 `+ - * / ( ) > < >= <= == !=`；新增 **`保存并添加为因子`**（校验→公式库→加入方案→保存→返回因子定义）/ **`更新当前因子`**（编辑带入，保留 id/启用状态/引用）。
- **因子定义 head 入口（v5.1）**：`addFormulaFactorBtn`（公式因子入口）直接打开 `因子公式` 页空表单（不必先开添加因子弹窗），后续 `保存并添加为因子`。
- **FactorEditDialog ↔ 因子公式页联动（v5.1）**：添加/编辑因子公式模式新增 8 个 K 线原始数据按钮、社区指标下拉（插入 community 模板）、`保存到公式库`、`在因子公式页中打开…`（带入名称/公式/说明）；带入后可继续用完整卡片/社区/真实预览/公式库；新截图 **48-factor-edit-link.png**，46/47 按 v5.1 重拍；**48 图**。
- **测试**：`test_pine_indicators.py` 11（+2）、`test_formula_comparison.py` 4；pytest **515 passed / 92.41s**；T1–T20 788、chart v7 165、studio v5.1 381/381；详见指南 v5.1。

### 4.11 v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）：Pine 字符上限解除 / 回测整页滚动 / SMC 仍不可运行

- **编辑器/引擎**：`PINE_MAX_CODE_LEN=0`（0=不限，原 20,000）；结构上限放宽（逻辑行 20000、inputs 200、vars 5000、语句 20000、节点 200000、嵌套 80）；运行预算 15s；`plot 1–6`、title≤16、name≤24、bars≤20000 不变。旧“代码过长/行数过多/变量过多”校验错误解除。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。
- **回测报告整页 Y 轴滚动 / 小窗（v5.2 第二项，用户反馈）**：整个回测页（头部 + 回测范围/时间控件 + 指标卡 + 图表 + 交易明细）包进**同一个外层 `QScrollArea`（`page_scroll`，覆盖整个 Y 轴）**；去掉内层 `report_scroll`（保留兼容别名 → `page_scroll`）；横向滚动 `AsNeeded`（极窄兜底，不再剪右侧）；`BacktestTab.minimumSizeHint` 60×60；`resizeEvent` 用页面宽度；`_show_empty` 清到顶部、`_render_result(scroll_top)` 回到整页顶部。`main_window.py` 独立回测窗 `CardWindow` 最小 **900×600 → 640×360**（默认 1360×880 不变），可缩到 1071×367 等小窗。
- **实测**：1071×367 header 完整 `(0,0,1061,195)`、`vmax=920→实际608`（不同数据）、`hmax=0`，滚到底可达交易明细；800×420 `hmax=0`；640×400 `hmax=56`（横滚兜底）；独立窗 640×360、缩至 1071×367 成功、整页滚动。**宽度不足（<约 686 内容最小宽，如 640 窗或 1180 主窗的 574 dock）横向滚动条兜底（不裁切/不强压）；1071 宽及正常宽度仅纵向滚动；不回退到强制缩放/裁切。** 无新截图（**48 图不变**）。
- **回测测试**：T18 新增 6 项（默认整页滚动/缩到 1071×367/头部完整无横裁/滚到底到交易表/640 极窄横滚兜底/独立窗 640×360+1071×367）→ **T18 104/104 PASS**；回归 T1 63、T5 23、T11 37、T19 36 全 PASS；**T1–T20 801（T20 35）**；pytest 仍 **550 passed / 103.28s（lead 最终复跑）**；chart 165、studio 381、48 图不变。
- **其它界面**：无新截图（**48 图不变**）；AI 输出 Pine prompt 改为代码长度不限（15s 预算/宽松上限）。测试 `test_pine_indicators.py` 13（+2）；full pytest 当前 550 passed / 103.28s（lead 最终复跑；原 521 全过；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次）；最终构建为准）；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

### 4.12 v5.2 风控设置中心 / 独立窗口自动最小化 / 回放头部化与指标

- **风控设置中心**：`设置 → 风险提示` 改为可编辑（第 7 页，`initial_page=6`；交易侧栏「风控设置」快捷按钮直达）。17 个 `RiskSlider`（`tradingflow/native/risk_settings.py`，滚轮/拖动/键盘、分区色带、刻度、OKX/推荐阈值）+17 数值输入+3 开关+2 枚举下拉=22 项；止损/止盈关闭对应比例禁用；`riskSaveBtn`/`riskLockBtn`/`risk_lock_state_label`/`risk_locked_notice`/`risk_msg_label`。每秒下单上限 **1–30（硬顶 30，默认/推荐 24=80% 余量）**；OKX 单笔 60 次/2 秒≈30 次/秒（官方 2026-12-27 核对；批量/子账户/跟单限额见官方；本地为账户级跨标的 1 秒滑窗保护，不是交易所限速替代，不适用跟单/做市商）；每分钟 1–3600 同时生效。保存 → `config/risk.json` + live `RiskManager.apply_config()` + `backtest_engine.risk_config` 同步（无需重启）；非法 400、锁定改参 409 `RISK_LOCKED`、锁持久化/解锁确认/锁定前自动保存/锁定控件禁用+滚轮失效；主窗徽标/页脚「风控已锁定」；`reset_risk` 锁定期仍可用；主窗「保存并应用」未锁时也保存风控（校验失败整体不保存）。实测：滚轮 24→25→24、输入同步、硬顶 30、关止损禁用、min>max 拒绝不写盘、保存同步、锁/409/重开仍锁/确认解锁、快捷入口、徽标页脚同步。**T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**、**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（521+29；lead 最终复跑）；截图仅 lead 验证（`_v52_risk_settings_*`，不加入 48 图）。
- **独立窗口自动最小化 / 关闭恢复默认**：自选/交易 popout 关闭恢复默认 **258/334** 并持久化（不是旧自定义宽度）；图表独立无占位提示、`chart_column` 隐藏、dock 占满中心；关闭恢复默认 chart/dock（330；回测 tab 380）；`_chart_placeholder` 不再创建；底部四页签独立：dock 折叠 **34px 条**且禁用展开、可多页签同时独立、关闭最后一个恢复默认展开/比例（330/380）和按钮；`_reset_panel_layout` 同步关 dock popouts。**T11 37→44**（+7；更新占位断言）；T1 63/T4 29/T5 23/T7 24/T14 33/T18 104 通过；**T11 44、T18 104、T21 32、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**。
- **回放 UI 头部化**：控制条从底部浮动移到图表头部、标的物数据右侧（头部预留右侧列、图例收窄）；窄窗（约 <720 或条过宽）→ 图例下方独占一行、右对齐，不遮挡主图/成交量/副图/时间轴；不再贴底；紧凑文案（⏸/▶、◀/▶、1×/2×/4×、退出+状态；≥1500 才完整文字）。实测 930×405（1536 主窗）头部右上 price/vol/MACD 完整；1280 主窗（674×261）图例下方一行。
- **回放指标即时演算**：每次前进/回退/自动 tick 重算全部内置（MA/EMA/BOLL/MACD/RSI/KDJ/ATR/CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）；**自动回放中不评估自定义/Pine（暂停/单步/拖动松手后后台重算；自动回放期间 SMC 暂不显示）**；开始时异步向旧方向多取 **300 根预热**（`_REPLAY_WARMUP_BARS=300`、`bridge.klines(limit=n+320)`；只算指标、不显示不计进度；all-history 或 ≥5000 跳过）；上下文=预热 300+可见 `full[:visible]`，O(n) 后只截尾 n 根；**绝不引用当前回放位置之后数据**；退出清预热/恢复全量。T21 回放 14 项通过（上下文长度=300+可见、预热时间早于回放窗口、末值独立重算一致、可见最前一根 MA5 用预热、回退 25 根同步、退出恢复）。**T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12、T11 44、T18 104、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；chart 165、studio 381、48 图不变；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

### 4.13 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：回测权益曲线多空开平点 + 上方多空持仓线段

- **只读**：`EquityCurveWidget` 只读 `result["trades"]`，不改回测/交易数据；`side`（long/short；兼容 buy/sell/中文）、`entry_time/exit_time/entry_price/exit_price/pnl`；忽略未知方向/非法时间/完全在权益时间范围外交易；按 entry_time 排序，**最多 800 笔**；同 bar 多事件/同一时刻开平均支持。
- **事件带**：有交易时权益绘图区**上方**新增 **25px 事件带**（与 plot 间隔 5px；plot.top 30→60），不压权益曲线/回撤区域/最大回撤 badge；**上排绿=多头持仓区间，下排红=空头持仓区间**；每笔 entry→exit 同色圆头粗线（约 4px）+开/平端帽竖线；左侧「多」「空」；图例新增 `多(上) ▲◆`（绿）/`空(下) ▼◆`（红）；窄宽 <760 变 `多 ▲◆`/`空 ▼◆`，不足自动省略。
- **曲线标记**：**多开=绿色实心▲（朝上）**、**空开=红色实心▼（朝下）**、**多平/空平=同方向色实心◆（菱形，白描边+白芯）**；每笔 2 个点（共 2×事件数）；x 按时间线性映射、y 按权益曲线插值；用于看每次多/空开平在权益曲线位置。
- **悬停/tooltip**：hover 开/平 bar 时原浮层（权益/回撤/基准）新增「事件」行：`多开 @ 价格`、`多平 +120.50 USDT`、`空开 @ 价格`、`空平 -35.25 USDT`（同方向色）；其余 bar 不变；原 hover 十字/高亮/最大回撤标注保留；tooltip 说明“蓝线=策略权益；上方色带=多/空持仓区间（绿=多、红=空）；▲/▼=入场、◆=离场；悬停查看事件”。
- **兼容**：无 trades/空 trades/旧结果 → 无事件带、无标记，**plot.top 仍 30**（旧布局不变）；无效 trades 静默跳过；权益曲线/最大回撤/基准/图例原四项不变。
- **悬停健壮性 / 绘制异常处理（v5.2 代码修复）**：修复 `EquityCurveWidget` 既有隐患——有 benchmark 时 `_paint_hover` 使用未定义 `self._y_min/_y_max` → `AttributeError`；`paintEvent` 无 finally 结束 QPainter → `QBackingStore::endPaint() called with active painter` 并可能退出。现：初始化 `_y_min/_y_max/_paint_error`；paint 计算 y 范围后写入；`paintEvent` 实际绘制在 `_paint_equity(painter,event)`，`try/except/finally` **始终 `painter.end()`**；异常清空/记录 `_paint_error` 并退化绘制「权益曲线绘制异常：…」提示，不再泄漏 active painter/崩溃；正常路径无行为变化。回归：T22 合成曲线 + benchmark，hover idx=30 验证 `_paint_error==""` 且 `_y_min/_y_max` 正常；真实回测报告（含基准线）hover 中段无异常、widget 存活。**T22 9→10；T1–T22 842→843（T1–T21 833 + T22 10）；T18 104/104 复跑；pytest 521 不变（GUI 走 T22；`tests/test_backtest.py` 17 passed）**。源码版 `python main.py --data-dir var/source-v52/data` 成功启动保持运行（标题 `TradingFlow · 量化终端`、无 paint 错误、侧栏「风控设置」可见、OKX 实盘/原方案加载正常）。
- **测试**：**T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12 PASS**（合成 2 笔 long+short + 无效项被忽略；`lane.bottom≤plot.top`、`plot.top≥59.5`；像素上排绿/下排红；4 标记=多开▲/多平◆/空开▼/空平◆ 顺序/形状/位置；hover 事件索引 10/30/40/70；浮层事件行；无 trades 旧结果兼容；真实 `BacktestTab.equity_widget` 集成）；T22 约 3.2s；**T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（T1–T20 801 + T21 32 + T22 10）**；pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（最终复跑；原 521 全过）；chart 165、studio 381、48 图不变；验证图 `_v52_equity_trades_synthetic.png`/`_v52_equity_trades_report.png` 仅 lead 验证，不加入；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

### 4.14 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：完整 Pine v6 支持 + K 线绘图对象（SMC 已验证）

- **第 7 项**：新增 `tradingflow/indicators/pine_full.py`（约 5.4k 行；`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`）与 `tradingflow/native/pine_drawings.py`；`pine_engine` 按 `is_extended_pine` 分派（旧子集仍走旧解释器，`ta.supertrend`/元组/公式比较/社区 23 条逐值不变；新完整引擎覆盖 UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置/绘图对象）。
- **完整 Pine**：`type` UDT（嵌套/别名/`.new()`/字段读写）；`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear 等；typed 用户函数（最后表达式返回、读改全局/对象）；`for i=a to b [by]`/`for x in arr`/`while`/break/continue/`switch`（表达式/语句）；`var` 持久（含对象/数组/table/块内 var）；历史 `[n]`（内置+顶层/动态）；三元/命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*、`str.tostring(…,format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、8 位 hex、size/position/label.style/line.style/text/shape/location/format 常量；`input.int/float/bool/string/color`（含 options/group 忽略）。
- **K 线绘图对象**：`label.new`（style_label_down/up/left/right、textcolor、tooltip、`.delete()/set_*`；color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））；`box.new`（bgcolor/border_color/border_width/text/对齐 + get/set/delete）；`line.new`（color/style/width + delete/set）；`table.new/cell/merge_cells`（四角定位/合并/对齐/背景/边框）；`plotshape`（上/下/三角/菱形/圆/方、offset）；`bgcolor`（逐 bar；多个调用合并）；`alertcondition` no-op。只输出未删除对象、按创建顺序；对象可跨 bar 修改。分层渲染：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（背景层；价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；右轴阈值标签在原生轴刻度之后、最新价/悬停标签之前绘制；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；回放按进度裁剪（预热 300 不显示、x≥0、plotshape/bgcolor 长度=可见根数），退出恢复；`_paint_error` 为空。
- **SMC Marks 实测**：`E:\\zhibiao\\SMC_Terminology_marks.pine`（31,085 B/570 行/31,082 字符；© kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine/kind=overlay/**formulas=[]**/inputs **53**（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`；运行 **420 bars 0.59s** → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；**600 bars 0.80s** → 41/6/17/1/2/600；全可视化 420 bars **0.65s** → 36/13/18/2（bg=420）/2。编辑器端到端（T23 真实 Qt）：校验通过（成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` → 真实绘制 SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal/bgcolor；`_paint_error` 为空；移除清缓存；回放无异常。
- **视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底**：① `label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）在锚点旁定位，文字加 **1px 自适应细描边**（亮字→深描边、暗字→浅描边；不是文本框/背景）；其它脚本显式不透明 label 颜色仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。② SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 `background/foreground` 两层：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；box 仅填充，低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）；box 文字移至前景层。③ **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（由 boxes y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；原生轴刻度之后、**最新价/悬停标签之前**；阈值间距 **≥18.5px** 自动避让，优先红/绿供需/溢价折价等彩色阈值、其次中性灰，最多 **10** 个；距最新价标签 **<20px** 跳过防遮；记录 `_pine_axis_tags`；回放随 boxes 同步裁剪/更新）。SMC 默认输入实测右轴出现红/绿/灰阈值（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签正常。**T23 16→21（新增 5 项：boxes 全无 border_color；labels color=na 无 pill + tables 保留；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配/≥2 彩色；阈值标签间距≥18px；避让最新价≥19px）；T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变；T14/T21/T22/T18 不受影响；截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新），不加入 48 图。**
- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**
- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。
- **边界**：V5.5 已支持 `strategy()`、`request.security` 与 `map`；仍不支持 `import/export/library`、`method`、`matrix`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径支持；勿混用）；绘图仅 overlay 主图；plot 1–6 且标题唯一（完整路径不套旧 16 字符上限）；允许 0 plot 纯绘图；15s、bars≤20000、inputs≤200、name≤24；`pivothigh/pivotlow` 严格极值、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、UTC 时间等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；**自定义指标仅显示/研究，不参与策略/回测/下单**。
- **数字**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` **29**；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T22 10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**；`verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`；源码版启动/窗口/风控入口/数据加载已由 lead 验证；截图仅 lead 验证（`_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），不加入 docs；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（2026-12-28 最终重建（v5.2.1））。

### 4.15 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：参考默认 / ⚙ 指标设置 / 独立设置窗口 / K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

### 4.16 v5.2.1（2026-12-28 最终重建；产品 1.0.0）：性能 120fps / 回放进度条 / K 线高度最小 10%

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

### 4.17 v5.2 第 9 轮（2026-12-27；已并入 v5.2.1）：每次下单仓位 / 最大可用仓位% / API 订单模式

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

### 4.18 v5.2.1（2026-12-28 最终重建）：性能 / 画质 / CSV 缓存 + GPU 尝试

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

## 5. 右侧：账户、下单票、持仓与委托

### 5.1 账户区

- **live 模式**（Paper 或 OKX）：`账户权益`（大号数字 USDT）+ 环境徽标（如 `PAPER · 模拟盘`）+ `风控正常`/`风控熔断`；**v4 杠杆**：`杠杆 3×`（OKX 账户实际杠杆；tooltip 含多/空分别值、`同步自 OKX`、最大杠杆、更新时间；未同步时显示默认/`—`）或 Paper `杠杆 5×`（模拟）；**v4.1：点击下单票的 `杠杆 3× · 最大 100×` 徽标打开 `选择杠杆` 弹层（见 §5.3）；账户区 `杠杆 3×` 仅显示同源实际杠杆，不绑定点击**；`可用资金`、`保证金占用`、`风险度`；`浮动盈亏`、`回撤 / 上限`、`账户余额`。发生熔断时出现红色“风控熔断”条与 `解除熔断` 按钮（点击确认后调用 `bridge.reset_risk`；不会平仓/改限额）。
- **回测模式**：`回测研究环境` + `不连接账户` + `回测模式`；提示“回测模式不连接交易账户、不显示余额，也不产生实盘委托。”；显示当前回测摘要（或“尚未运行回测”）与 `查看回测报告 →`；无余额、无下单能力。
- 数值来自 `snapshot`（400ms 轮询 live / 1500ms 回测；`F5` 强制刷新）。

### 5.2 下单票

从上到下：

- 标题 `下单票` + 环境徽标（`PAPER` / `OKX 模拟盘` / `OKX 实盘` 等）+ 武装徽标（`未武装` / `已武装` / `回测 · 不可下单`）；**仅行情品种**另显示 `仅行情` 徽标。
- 标的（如 `BTC/USDT`）+ 类型徽标（`永续` / `现货` / `交割`）+ 合约信息；**v4 杠杆徽标**：OKX 已同步时 `杠杆 3× · 最大 100×`（实际账户杠杆 + 目录最大杠杆；tooltip 含多/空、`同步自 OKX`、更新时间；未同步时 `杠杆 X×（默认）`、Paper `杠杆 5×（模拟）`、回测 `杠杆 — · 回测研究`、仅行情 `仅行情 · 不适用杠杆`）；**v4.1：该徽标可点击（accent 高亮，hover 提示）→ 打开 `选择杠杆` 弹层；点击后当前杠杆高亮，可快捷选择或输入自定义整数**；仅行情时合约行显示 `仅行情 · 不支持合约下单`；`买价 BID` / `点差` / `卖价 ASK`。
- `手数` 数字框（步进 0.01，范围 0.01–500，受品种 `min_lots/lot_step/max_lots` 校验）+ 快捷按钮 `0.5 / 1 / 2 / 5`（来自 `ui.order.quick_lots`，最多显示 5 个）。
- `类型`：`市价` / `限价`。选择 `限价` 时出现 `限价` 数字框（USDT；若尚未填价会自动预填参考价；须 >0，且价格偏离标记价不得超过风控 `max_price_deviation_pct`，默认 1.5%——输入时旁边显示“偏离 x%（上限 1.5%）”，后端最终校验）。
- 预估条：`预估名义 (USDT)`、`预估保证金`、`预估手续费`（按手数/价格/**实际杠杆**/费率本地估算；仅供参考）。**v4**：OKX 账户实际杠杆已同步时，保证金 = 预估名义 ÷ 实际杠杆（tooltip：“OKX 账户实际杠杆，同步自 OKX”）；未同步时按默认回退并提示；Paper 用 5× 模拟；`leverage_map` 更新后立即刷新。
- 操作按钮：`卖出开空`（红）、`买入开多`（绿）；下方 `平多 · N 手` / `平空 · N 手`（显示当前标的对应方向持仓的手数；无持仓显示“无持仓”并禁用）。
- 提示条：
  - 未武装：“实盘总开关未开启：开仓前请先在顶部武装；平仓不受限，仍需二次确认。”
  - 回测：“回测模式仅用于研究，不产生实盘委托；切回实盘模式后可下单。”
  - **仅行情**：“该品种仅提供行情，不支持下单（当前仅支持 USDT 线性永续）。”
  - 引擎未运行：“实盘引擎未运行：…开仓与撤单暂不可用。”
  - 自动交易运行中 / 已武装：“每笔委托均需二次确认；风控与限额由后端实时校验。”
- **开仓条件**：`实盘模式 + 已武装 + 下单票校验通过`；否则 `买入开多`/`卖出开空` 禁用。**平仓**：存在对应方向持仓即可（未武装也允许），仍需确认。
- **仅行情品种**（SPOT / FUTURES / 非 USDT SWAP / 反向永续等；目录共 2,135 个，仅 558 个 USDT 线性永续可交易）：可看 K 线/深度图/盘口，但下单票 `仅行情` 徽标显示，`买入开多`/`卖出开空`/`平多`/`平空`、手数、类型、快捷手数、限价输入**全部禁用**；即使绕过界面，后端（controller / engine / Paper / OKX）也会以 **`INSTRUMENT_NOT_TRADABLE`**（HTTP 400）拒绝；策略线程同样不允许对仅行情品种开仓。
- 预估公式（本地）：名义 = 手数 × `contract_size` × 参考价（市价用最新价，限价用限价）；**保证金 = 名义 / 杠杆**（OKX 用该标的该方向的**账户实际杠杆**，见 §6.7；Paper 5×；未同步回退默认）；手续费 = 名义 × 费率（市价用 taker、限价用 maker）。实际以成交/账户为准。

### 5.3 杠杆悬浮选择（v4.1，`选择杠杆` 弹层）

- **打开**：点击下单票 `杠杆 3× · 最大 100×` 徽标 → 悬浮弹层 `选择杠杆 · BTC/USDT`（约 400px 宽；`Esc`/`取消`/`×`/点弹层外关闭；再次点徽标切换）。**不改变下单票/账户区其它布局**。
- **内容**：`当前 3× · 最大 100×（OKX 账户实际）`；`来源：OKX 账户 · 更新 HH:MM:SS`（多/空不一致显示 `多 X× / 空 Y×`）；`快捷倍数` 按该标的 `max_leverage` 过滤 `[1,2,3,5,10,20,25,50,75,100]`（如 max 20 → `1,2,3,5,10,20`）并保证含最大值，**当前高亮**；`自定义（整数）` 1..max + `确定`；说明 `调整 OKX 账户杠杆（cross，多空同时生效）；Paper 模拟盘固定 5×，不支持逐标的修改；回测不适用。修改杠杆需要交易权限的 API Key（只读 Key 会失败）。`
- **确认**：`bridge.set_symbol_leverage({symbol,leverage})` → controller → engine → OKX **`POST /api/v5/account/set-leverage`**（`cross` 含 long_short 一次请求、不传 posSide、多空同时生效；`isolated+long_short` 分两次；`isolated` net 一次；仅 SWAP 可交易；1..max 整数，非法不发请求）。成功即时更新 `leverage_map`/`leverage_updated_at_ms`，账户区/徽标/保证金预估立即刷新、toast、关弹层。**失败保留弹层 + 内联红色错误、不改 map、可重试/取消**；只读/无交易权限 Key 显示 `修改杠杆需要交易权限的 API Key（当前 Key 可能是只读 / 无交易权限）；请到 设置 → 交易所 API 更换后重试`（脱敏，不泄 key/URL）。
- **环境**：**Paper**：`当前 5×（Paper 模拟盘固定）`、选项/自定义禁用、**不发请求**；**回测**：`当前 — · 回测模式不适用杠杆`、禁用；**仅行情**：不适用杠杆、禁用；OKX 尚未同步：`当前 X×（默认，尚未同步 OKX 实际）`，仍可编辑；成功/失败以 OKX 返回为准。**真实 set-leverage 未执行**（用户当前只读 Key；FakeTransport/FakeBridge + 单测验证）；真实账户改杠杆/真实下单未验收。

### 5.4 二次确认（`确认下单` 对话框）

每笔手动开/平仓（市价/限价、开多/开空/平多/平空）**强制**弹出确认框（设置里不可关闭）：

- 标题 `确认下单 · 买入开多` / `卖出开空` / `平多` / `平空`；环境徽标（`PAPER · 模拟盘` / `OKX 模拟盘` / `OKX 实盘` / 回测）；当前方案。
- 真实资金：红色“真实资金警告：本委托将提交至 OKX 实盘环境并使用真实资金；成交后不可撤销…”；OKX 模拟盘/ Paper 为蓝色提示；回测为警告。
- 委托摘要卡：标的 + 类型徽标（`永续` / `现货` / `交割`）+ 方向徽标；`订单类型`（市价单/限价单）、`手数`、`委托价格`（市价则“市价”）、`参考价格`、`预估名义价值`、`预估保证金`（平仓显示“—（平仓释放）”）、`预估手续费`、`杠杆`。（仅行情品种不会进入确认框——下单入口已禁用。）
- 平仓时提示：“平仓委托：将按当前持仓全量平仓（N 手），成交后释放对应保证金；平仓在未武装时也允许提交。”
- 底部说明“手续费、保证金为估算值…提交后由后端再次执行风控校验。”；`取消` / `确认提交 · 买入开多`（买=绿、卖=红）。
- 点击确认后才会真正调用 `bridge.manual_order({confirm:true, ...})`；失败时在弹窗内显示中文错误（保留弹窗，可重试/取消）；成功关闭并 toast：
  - 已成交：“`开多` 已成交：BTC/USDT 1 手 @ 价格”；
  - 挂单：“委托已提交：…（挂单，可在「委托」中撤单）”。
- 平仓/持仓行 `平仓` 同样走 `确认下单`（`confirm:true`），按当前持仓全量 reduce-only。

### 5.5 持仓 / 委托

- 两个标签：`持仓`（有持仓时显示 `持仓 N`）、`委托`（有挂单时显示 `委托 N`）；点击切换。
- **持仓行**：标的、方向（多/空）、手数、开仓价、标记价、浮动盈亏/盈亏%、杠杆/保证金等；`平仓` 按钮（危险色）→ `确认下单` 全量平仓（未武装也允许）。**OKX 双向持仓（long_short）下同一标的可出现多、空两行**；行内 `平仓` 与下单票 `平多`/`平空` 只平对应方向那一腿，**另一腿保留、不自动平**（§6.5）。
- **委托行**：`限价`/`市价` 徽标、方向/动作、`N 手 @ 价格`、订单号（悬停看状态）、`撤单` 按钮 → 轻确认（`确认撤单`）→ `bridge.cancel_order` → 成功 toast“撤单成功：…”，刷新委托/持仓/账户；失败 toast“撤单失败：…”。
  - 已成交/已撤/被拒订单不在“未成交委托”列表中；最近订单可在“运行日志 → orders”查看。
  - 撤单不要求 armed；但回测模式/引擎未运行时不可撤单。
- 列表刷新来自快照（live 400ms / 回测 1500ms），`F5` 可强制刷新；行按签名比对避免无谓重建（减少闪烁）。
- 无持仓/无委托空态：`暂无持仓` / `暂无委托（限价委托提交后会显示在这里，可随时撤单。）`。

## 6. 实盘总开关、自动交易与风控

### 6.1 开启实盘总开关（武装）

点击顶栏 `实盘总开关 · 未武装` → `开启实盘总开关` 对话框：

- 展示交易适配器、当前环境（如 `PAPER · 模拟盘` / `OKX · 真实资金`）、账户权益、当前方案、单笔最大名义、最大持仓名义、最大回撤上限、“自动交易 默认关闭（需再次确认）”。
- 真实资金环境显示红色警告（“开启总开关后，手动开仓将直接使用真实资金成交…”）；非真实资金（Paper / OKX 模拟盘）显示蓝色“模拟盘 · 不涉及真实资金”提示（正文为 PAPER 模拟盘文案）。
- 真实资金且未设置环境变量时，显示“真实资金环境闸门未满足…当前禁止提交”；环境闸门已满足时显示绿色提示。
- 显示确认短语（默认 `ARM LIVE TRADING`，可点“复制”）；必须**逐字输入**（区分大小写与空格）；只有完全匹配且未被环境闸门阻断时 `确认开启实盘总开关` 才可用 → 调 `bridge.live_master(True, phrase)`。
- 成功：按钮变 `实盘总开关 · 已武装`（红色）；toast“实盘总开关已开启（已武装）· 模拟盘不涉及真实资金；自动交易仍关闭。”或真实资金警告。
- 已武装时再次点击：弹出确认“关闭实盘总开关并停止自动交易”，确认后 `bridge.live_master(False)`；同时关闭自动交易。
- 失败：错误显示在弹窗内（短语错误、环境闸门、引擎未运行、模式不对等），不关闭弹窗。
- 回测模式：按钮禁用；点击/热键都不会打开对话框；toast 提示先切实盘模式。

### 6.2 开启自动交易

- 开关只有在 `实盘模式 + 已武装` 时才可用（否则禁用并悬停提示）。
- 打开开关 → `开启自动交易` 对话框：当前方案、**每次下单仓位（固定手数/固定名义 USDT/可用保证金%/账户权益%；自动订单 市价/限价+滑点保护；最大可用仓位%）**、监控标的、允许反手（`live.strategy.signal_order_lots` 仅旧兼容并随「每次下单手数」保存同步回写）（`allow_reversal`，默认允许并警示“可能自动平仓并反向开仓”）、单笔最大名义、最大持仓名义、最大回撤上限、最大连续亏损；真实资金时红色警告；不满足条件（没有 armed）禁用提交。
- 确认 → `bridge.live_auto(True)` → toast“自动交易已开启 · 将按当前方案信号自动下单（模拟盘）/真实资金环境…请密切监控。”
- 关闭开关 → 确认“关闭后策略信号不再自动下单；已有持仓不受影响，实盘总开关保持当前状态。”→ `bridge.live_auto(False)` → toast“自动交易已关闭；实盘总开关状态保持不变。”
- 关闭实盘总开关会**同时**关闭自动交易；切回测模式也会解除武装并关闭自动交易；重启后均为关闭。
- 自动策略：只在新收盘 bar 评估；启动/切换策略后首轮只观察；`live + armed + auto` 同时成立才发单；先平后反手；全部经风控与限额。**并非保证盈利**。

### 6.3 模式切换

- 顶栏 `实盘模式` / `回测模式`：
  - 切到 `回测模式`：若当前已武装或自动交易开启，会先弹确认（“实盘总开关解除武装、自动交易立即停止、已有持仓不受影响、回测模式不产生实盘委托、行情为合成研究数据”）；否则直接切换。
  - 切换调用 `bridge.set_mode("backtest")`：后端停止 `LiveEngine`、断开适配器、强制 `armed=false`/`auto=false`；回测模式禁止下单/撤单/开总开关/自动交易；账户区显示 `回测研究环境`；K线数据走回测数据源；深度图/盘口显示 `回测合成盘口`；图表显示回测标记（若结果匹配）。
  - 切回 `实盘模式`：新建引擎（默认 Paper），`armed/auto` 恒为关闭；成功 toast“已切换到实盘模式 · 实盘总开关为关闭（未武装），请先确认后武装再开仓。”
  - 切换失败（如 OKX 凭证/网络错误）：弹 `切换模式失败` 错误并保持当前模式（若仍在回测会提示）；界面按最新快照恢复。
- **回测模式下禁止**：`买入开多`/`卖出开空`/`平多`/`平空`/`撤单`/`实盘总开关`/`自动交易` 全部禁用；仍然可以看行情、深度图、回测报告、运行回测、因子工坊。
- 切模式/退出不会撤销 OKX 挂单或平仓；已有 OKX 持仓在切回实盘后由交易所读取显示。

### 6.4 风控与熔断

- 风控参数来自 `config/risk.json`；**v5.2 起 设置 → 风险提示 可编辑**（22 项=17 个 `RiskSlider`+17 数值输入+3 开关+2 枚举下拉；`riskSaveBtn`/`riskLockBtn`；保存热更新 live+backtest、无需重启；锁定持久化/409；详见 §4.12 与 04 `设置` 页）。
- 触发熔断（最大回撤默认 18% 或连续亏损默认 7 笔）：状态栏/账户区显示 `风控熔断`；新开仓被拒（`RISK_HALTED`），平仓/止损仍允许；账户区出现 `解除熔断` 按钮（也可在设置 → 风险提示中重置）。
- 解除/重置：需确认“将解除熔断并清零回撤计数、连续亏损计数与单分钟订单计数；不会平仓，也不会修改风控限额配置。”→ `bridge.reset_risk`（`reset_risk` 带 `confirm:true`）→ 成功 toast。重置只是清状态，不代表风险消失；熔断后是否继续交易由你决定。
- 风控是**下单前估算**：不能防止跳空/滑点、交易所拒单/部分成交、网络延迟；止损/止盈是本地轮询触发 reduce-only 市价单，不是交易所条件单。
- 错误码（界面会显示中文）：`RISK_HALTED`、`RISK_ORDER_NOTIONAL`、`RISK_MIN_NOTIONAL`、`RISK_POSITION_NOTIONAL`、`RISK_RATE_LIMIT`、`RISK_PRICE_DEVIATION`、`RISK_INSUFFICIENT_MARGIN`。

### 6.5 OKX 双向持仓（long_short_mode）与对冲两腿（v3.1）

- **自动识别，无需改 OKX 设置**：`exchanges.json.adapters.okx.pos_mode` 默认 **`"auto"`**。连接后读取 `GET /api/v5/account/config` 的 `posMode`：`net_mode`（单向/买卖模式）与 `long_short_mode`（双向持仓）**均支持**并自动适配。`adapter.pos_mode` 连接后为 `net` / `long_short`；`account_pos_mode` 保留原始 `net_mode` / `long_short_mode`；`health` 新增 `account_pos_mode` / `hedge_mode`（`pos_mode_checked` 亦可见）。连接日志显示 `OKX 账户持仓模式：long_short_mode（双向持仓 / long_short）`（net 为 `net_mode（买卖模式 / net）`）。
- 若旧配置显式写 `pos_mode="net"` 或 `"long_short"` 与账户实际不一致：**以账户实际为准**自动适配并写 warning（“已按账户实际模式自动适配”），**无需用户到 OKX 改设置**；仅**未知 posMode** 抛 `ExchangeNotSupportedError`（仅支持 `net_mode` / `long_short_mode`）。
- **long_short 下单 wire**（每单必传 `posSide`，且**不上送 `reduceOnly`**）：开/加多 `buy+long`；开/加空 `sell+short`；平多 `sell+long`；平空 `buy+short`。未显式给 `position_side` 时适配器按 `side` + `reduce_only` 推导；显式 `position_side` 与方向不一致，或 `reduce_only` 与其不符 → `ExchangeError(code="INVALID_ORDER")`，不发单。**net 模式保持旧行为**：平仓 `reduceOnly:true`、不传 `posSide`。
- **持仓与按钮**：`get_positions()` 可同时返回同标的 `long`、`short` 两条（`side` 由 `posSide` 决定；`qty=abs(pos)*ctVal`；跳过 0 仓）。下单票 `平多` 只平 long 腿、`平空` 只平 short 腿；持仓行 `平仓` 也只平该行方向腿；**另一腿保留、不自动平**。手动 `open_long`/`open_short` 在 hedge 下允许同时持多空（同侧可加仓）；net/Paper 仍单仓、反手先平后开。
- **风控 / 止损止盈**：hedge 开仓传给 `RiskManager` 的 `position_qty` = 该标的**两腿 `abs(qty)` 之和（gross）**（`max_position_notional` 因此按 gross 计）；net 仍为带符号单仓数量。止损/止盈按 `(symbol, side)` 独立判断、独立退避，命中哪条腿只平哪条腿（`_realize_close` 用对应腿），另一腿不受影响；`tradingflow-protective` 退避 key 在 hedge 为 `(symbol, side)`，net 仍为 symbol。
- **策略（hedge）**：`long_exit`/`short_exit` 只平对应腿；`long_entry`/`short_entry` 只开/检查对应腿（**已有同侧跳过、不重复开/加**）；`allow_reversal=true` 时允许反向腿保留并**同时持多空（对冲）**；`false` 时若已有反向腿则跳过新开；`long_entry` 与 `short_entry` 同为真（`conflict`）整体跳过（含离场）；**不自动平另一腿**。net/Paper 旧逻辑不变（单仓；`allow_reversal=true` 反手=先平旧仓再开新仓）。
- **风险**：双向持仓/对冲**不是无风险**——两腿可同时亏损、同时被强平（cross 全仓下亏损可侵蚀整个账户保证金）；手续费、滑点、资金费率（未模拟）可能侵蚀“对冲”；止损/止盈是本地轮询单，可能失效或滑点。真实 **long_short 账户只读识别/读取已实测（v3.2，未下单）；真实下单未验收**（`test_okx.py` 58 + `test_hedge_engine.py` 13 为离线/mock 验证）；请先用 demo/极小资金逐腿核对 OKX 官网持仓与 `平多`/`平空` 只影响对应腿。

### 6.6 网络代理自动识别与共享连接池低延迟（v3.2 / v3.2b）

> v5.2.1 优化新增 `network_transport` 与 `health.network`；auto 路由健康竞速、60s 刷新、故障切换，公共 WS 复用 REST direct/proxy 路由并回退 REST。完整配置/回退/未达标实测见 §17 与 [05 §3.9](05-add-exchange.md#39-网络代理自动识别与共享连接池v32--v32b)。

- **无需在界面配置**：代理配置在 `config/exchanges.json` → `adapters.okx.proxy`，默认 **`"auto"`**（`exchange_settings` 无新 UI 项）。`"direct"`/`"off"` 强制直连；`"http://127.0.0.1:7897"` 或 `"127.0.0.1:7897"` 固定代理（可带 `user:pass`；日志/`health` 只显示脱敏端点）；**不支持 SOCKS5**（`socks*` 会跳过，请用 Clash mixed/HTTP 入站端口）。
- **auto 解析顺序**：显式配置 → 环境变量（`HTTPS_PROXY`/`https_proxy`/`ALL_PROXY`/`HTTP_PROXY`，尊重 `NO_PROXY`）→ Windows 系统代理（HKCU `ProxyEnable/ProxyServer/ProxyOverride`）→ **本机回环常见 HTTP 代理端口探测**（`7897/7890/7891/7899/10809/20171/8080/8888/1080`；`CONNECT openapi.okx.com:443` 返回 200 才采用，来源 `local-auto`）→ **直连**。**无代理环境自动直连，不强制代理**。
- **health/日志**：连接后 `health.proxy` 显示脱敏端点（如 `127.0.0.1:7897` 或 `direct`）、`health.proxy_source` 显示来源（`config` / `env:HTTPS_PROXY` / `system` / `local-auto` / `direct` 等）；`OKX 适配器已连接` 日志带 proxy/source；**不打印代理口令/请求头**。可据此确认是否走了预期代理。
- **低延迟（默认 `UrllibTransport`）**：标准库 `http.client` 池化 **HTTP/1.1 长连接复用**；**线程安全共享连接池**——请求借出空闲连接、完成后归还，同一连接**同时只被一个请求使用**，多条连接可被多线程并行借用；**最多 8 条/目标**；空闲 **40s** 重建；`OkxExchange.connect()` 成功后 **`warmup(count=5)` 并行预热 5 条** CONNECT+TLS 连接（默认 `verify_on_connect=true`），引擎/UI 多线程首轮直接复用。GET/HEAD 遇对端已关闭旧连接安全重试 1 次；**POST 永不自动重试**（下单/撤单不会重复提交）；`disconnect()` 关闭连接池。v5.2.1 起可选公共 WS 复用 REST direct/proxy 路由（自行 CONNECT + socket），失败回退 REST。
- **本机实测（2026-12-26，真实 OKX live 只读探测；自动识别代理 `127.0.0.1:7897` / `local-auto`）**：`connect()` 总耗时 **2.04s**（含 5 条预热；此前单连接探测 1.6s）；**12 个并发请求（6 线程：balance×3、positions×3、tickers、ticker×2、open_orders、klines×2）12/12 成功、0 失败；单请求 189.6–238.3ms；批量 `get_tickers` 6 标的 448.1ms；首轮并发最大 448.1ms、全部 <500ms**（此前每线程各自 TLS 握手首轮 650–750ms 的问题已解决）；`last_latency_ms` 252.5ms；`get_balance` 211.7–367.4ms（均值 244.6ms）；`get_ticker` 199.2–228.1ms（均值 212.9ms）；稳态 **<500ms**；首次建连约 0.6–0.7s 属正常。实际账户 `pos_mode=long_short` **自动识别成功**（573 合约、只读余额/持仓成功，**未下单**）。延迟随网络/代理/时段波动，**不是 SLA**；右下角延迟角标显示当次实测值（OKX ≤300 绿 / ≤800 橙 / >800 红）。
- **验证边界**：`tests/test_transport_proxy.py` 9 passed（含多线程并发/共享池跨线程复用）；v3.2b 时点全量 pytest 271；**v4.6 全量 400 passed**（85.00s）；native shell **743/743 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36）；studio v4.2 **316/316**（+v4 413）；chart v6 all-history 90/90 + 旧 v5 153/153；真实下单未验收；SOCKS5 不支持；首次建连慢于稳态正常；代理/环境变量变化后若想重新解析，可重启程序/重连（`resolve_proxy` 结果由传输层缓存）。

### 6.7 OKX 账户实际杠杆同步（v4）

- **两个杠杆要分清**：`最大杠杆`（`max_leverage`）来自 OKX `instruments` **公共目录**（2,135 个产品；BTC/ETH/SOL/XRP 100×、DOGE/ADA 50×、1INCH 20× 等；`全部标的` 浏览器列 + 下单票 tooltip）；**账户实际杠杆**来自 `GET /api/v5/account/leverage-info?instId=<sym>&mgnMode=cross`（long/short 分别；真实账户只读实测 BTC/ETH/SOL 等核心 **3×**，long/short 均 3×；**未下单**）。
- **同步**：`OkxExchange.get_leverages()`（适配器 30s 缓存、每标的并发 max 4；部分失败仅记 `last_leverage_errors` 并保留旧缓存，全部失败抛映射错误）；`LiveEngine` 启动/激活标的后强制刷新，正常约 **20s** 周期同步（`_LEVERAGE_TTL_SEC`）。成功后 `snapshot.live.leverage_map[symbol] = {long, short, net, leverage, max_leverage, mgn_mode, source:"okx_account", updated_at_ms}`，并有 `snapshot.live.leverage_updated_at_ms`；变化写 `market` 日志“账户杠杆已同步”。**失败保留旧值并告警**，不阻塞启动/交易。
- **UI**：账户区 `杠杆 3×`（tooltip：`OKX 账户实际杠杆 3×（多 3× / 空 3×，同步自 OKX） · 最大 100× · 更新 …`）；下单票 `杠杆 3× · 最大 100×`；**保证金预估 = 预估名义 ÷ 实际杠杆**（tooltip 注明来源）；`leverage_map` 更新即时刷新。未同步显示 `杠杆 X×（默认）`；Paper `杠杆 5×（模拟）`（固定默认、无 `leverage_map`）；回测 `杠杆 — · 回测研究`；仅行情 `仅行情 · 不适用杠杆`。
- **应用范围**：手动开/平仓按该标的该方向实际杠杆（`req.leverage`，平仓沿用目标腿）；策略手数按可用保证金 × 实际杠杆估算；`RiskManager.check_order(... leverage=...)` 按实际杠杆校验保证金；止损/止盈平仓沿用对应腿杠杆。**net/Paper 旧行为不变**：Paper 始终 5×、无 `leverage_map`、`snapshot.live` 旧形状不变；未知标的/无 map/无效值回退 `risk.leverage`；`max_leverage` 缺失时从目录元数据回退。
- **边界**：账户杠杆以 OKX 返回为准，可能因 OKX 调整、同步失败/延迟或切换账户而变化；`leverage_map` 为空/旧值时可能短暂按默认/旧杠杆估算，下单前请在 OKX 核对；真实下单未验收。`max_leverage` 是目录上限、不是建议杠杆；高杠杆放大亏损/强平风险。**v4.1**：点击下单票杠杆徽标 → `选择杠杆` 弹层（§5.3）可设置 OKX 账户杠杆（`POST /account/set-leverage`，cross 多空同时生效）；成功即时更新 `leverage_map`；只读 Key 失败内联提示；**真实 set-leverage 未执行**；Paper 固定 5×。

## 7. 底部 Dock（可收起）

标签：`策略因子` / `回测报告` / `深度盘口` / `运行日志`；各卡标题行带 `⧉ 独立窗口`（§2.4）；右上角 `收起 ▾`/`展开 ▴`（`ui.layout.dock_open` 记忆）；默认打开 `策略因子`（`ui.layout.default_dock_tab`），默认高度 **330px**，选 `回测报告` 时自动 380px（用户拖动后以用户为准，§2.4）。各页只在激活时刷新（深度约 800ms，日志约 3.5s；回测/日志停止轮询不耗资源）。

### 7.1 策略因子

- **当前方案**卡：`当前方案` eyebrow、方案名、描述、周期/标的/标签、`因子工坊` 按钮（`G`）、`运行回测` 按钮（按当前方案异步运行回测并切到 `回测报告`）。
- **因子矩阵**：当前方案各因子（名称/指标/参数/启用状态）；通过 `bridge.scheme` 加载。
- **信号逻辑**：`long_entry/short_entry/long_exit/short_exit` 的条件可读文本（ALL/ANY、因子名、操作符、右值）；空/停用有提示。
- **最新信号**：来自 `snapshot.signals` / `last_signal`（实盘模式策略线程评估）；显示时间、标的、动作（BUY/SELL/EXIT_LONG/EXIT_SHORT/HOLD 等中文映射）、reasons、触发价；回测模式提示“策略线程不运行/回测模式”。
- 回测模式/无信号时显示提示文案；`F5` 刷新。

### 7.2 回测报告

- 顶栏：`BACKTEST REPORT` / `回测报告` / `回测研究` 徽标；`历史结果` 下拉（当前方案的历史回测结果，保留最近 20 条）；**`AI 分析` 按钮**（见下）；`运行回测` 按钮（**只跑回测，不自动切模式**）；元信息（方案、周期、标的、根数、数据源、时间）；`合成演示` 徽标与提示条（`source_is_demo=true` 时）。
- **回测数据源（v4.3）**：报告头 `回测数据源：OKX 实盘行情（同步实盘）`（`btDataSourceLabel`；`btLiveSyncBadge`「● 同步实盘」；合成时 `合成演示数据`）；tooltip：图表与回测自动读取 OKX 公共行情、已收盘 K 线；历史结果按各 result source 切换；旧 synthetic 历史仍标合成；demo badge/note 仅 demo。顶栏 pill `回测模式 · OKX 实盘同步`、页脚/ dock note/ popout 标题/确认框同步；深度图仍为回测模拟盘口。`live.adapter=okx` 时默认自动同步 OKX 公共行情；`backtest.json.source` 可 `"okx"`/`"synthetic"`/`"auto"`；非 OKX 适配器回退 `data_sources.active`。result 有 `source_display_name`；AI prompt/报告/导出按实际 source。`get_backtest_source`/`set_backtest_source`；`bootstrap["backtest_source"]`。
- **v4.6 年化收益 / 多空分别盈利 / 12 张指标卡**：新增 `年化收益` 卡（`+2.07%`，sub `按 365 天/年 · 近 1500 天`；不足 1 天 `—`/`区间不足 1 天`）、`多仓盈利`（`+4,340.86`，sub `多单 28 笔 · 胜率 53.57%`）、`空仓盈利`（`+4,456.09`，sub `空头持仓 30 笔 · 胜率 53.33%`；**空仓=空头持仓 short，不是无持仓**）；指标卡 **8→12 张**：累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费；4×3，1536/1366/1180 不溢出；年化同步 `_update_info`/`full_markdown`/AI prompt/报告元信息/导出/Toast/侧栏摘要；旧结果回退；真实示例 9000×4h、BTC+XAU、OKX、58 笔、+8.7969%、年化 +2.0730%、period 1499.8333 天、多仓 +4,340.86/空仓 +4,456.09；截图 42。
- **v4.5 回测性能（无新截图；41 图不变）**：profile 旧 16k 回测 **84% 耗时是逐条同步日志 I/O**（4,000×4 根 39.7s 中约 33.5s；40,000+ 调用）；①StructuredLogger 64KB 缓冲（≥64 条/0.5s/ERROR 立即 flush；轮转/格式不变；flush()/close() 幂等）→ 16k×4 引擎纯计算 **124.5s→14.9s（8.3×）**；②回测行情缓存（TTL 默认 300s；`backtest.history_cache_ttl_sec` 可调、0 关闭；最多 32 条；按 source/symbol/tf/bars）→ 真实 16k×4 用户新方案 **首跑 88.5s、再次 20.7s（约 8×；缓存命中、无网络）**、174 笔、-3.0553%、无错误；旧 166.7/184.5s 为旧方案参照。**GPU 未启用/未验收**（RTX 2060 6GB；无 CUDA/nvcc/CuPy/PyTorch；PyOpenCL 未成；数学仅小头；未引入 GPU 运行时）。首次取数仍受 OKX 限速（约 68s）；避免并发大回测/全量（共享限速，可 50011）。
- **v5.0 回测本地优先/时间区间**：BacktestTab `回测范围` 新增 `自定义时间区间`（开始/结束时间）、`下载/同步数据`、本地数据状态（`本地数据：…`）；`prepare_backtest_data` 下载/增量同步到本地缓存；`run_backtest(start_time/end_time, data_mode:"local")` 只读本地；区间内已收盘 10–16000 校验；报告 `区间`=所选区间；**仅已收盘 K 线**（剔除最新未完成 bar，`excluded_unfinished_bars`，`bars`=实际已收盘，本地/实时同样过滤，结束可为现在/未来但只算已收盘）；并行 ≤12h（`HISTORY_PARALLEL_MAX_TF_MS=12h`；4h 9000 约 96 请求/标的）；真实本地优先回测 9000×4h×2 冷 **26.12s**/热 **1.40s**（58 笔、+8.7969%）、16000×15m×1 冷 **27.19s**/热 **4.51s**（39 笔、-1.3809%），均 <30s；4 标的 16k 冷启动约 65s（OKX 限速，首次不可能 <30s；真实 16k×4 热未单独实测）；`自定义时间区间`/`下载/同步数据`/`本地数据：…`；仅已收盘自动剔除（9000×4h bars=9000）；range 测试 7 项通过；首次下载受 OKX 限速。
- **v4.4 回测范围**：报告头 `回测范围` 下拉（`btRangeCombo`：`最近 1/3/7/14/30/90/180/365 天` / `16000 根（最大）` / `自定义 K 线数量`）、`K线数量`（`btBarsSpin`，**50–16000 根**，步进 100，后缀“ 根”；`16001` UI clamp 到 16000，后端 `16001` → `INVALID_ARGUMENT`）、`默认`（`btRangeDefaultBtn`，回 600）、提示（`btRangeHint`，如 `预计下次回测: 15m × 16000 根 ≈ 近 166天16小时 · … → … · 历史结果见报告「区间」`）。改根数自动切自定义；`16000` 匹配 `16000 根（最大）`；默认 600 若恰等预设则选匹配预设；运行中禁用；历史/刷新不重置；切方案/周期时预设重算。换算 `bars=clamp(round(days*1440/tf_min),50,16000)`（15m→[96,288,672,1344,2880,8640,16000,16000]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；预设 1/3/7/14/30/90/180/365 天 + `16000 根（最大）`→16000；上限/下限在提示注明）；`run_backtest` payload 加 `bars`（50–16000）；结果 `bars` 一致；报告 `区间` 显示实际起止并补 `· N 根`（历史结果各显实际区间）；引擎/风控/结果格式不变。
- 空态/加载：“正在加载回测结果…”；无结果时“暂无回测结果”，可点 `运行回测`；错误时顶部错误条（可关闭）。
- **8 个指标卡**：累计收益、最大回撤、夏普比率、胜率、利润因子、交易次数、净利润、最终权益（带 tooltip 与正负色）。
- **权益曲线**：`权益曲线` 标题 + “策略权益 · 等权买入持有基准 · 回撤区间”；QPainter 绘制策略曲线、基准、回撤区；鼠标悬停显示数值与时间；图例；空态。**v5.2 第 6 项（有 trades 时）**：绘图区上方新增 25px 事件带（上绿=多头持仓、下红=空头持仓；4px 圆头线段+开/平端帽；左侧「多」「空」；图例 `多(上) ▲◆`/`空(下) ▼◆`，<760 `多 ▲◆`/`空 ▼◆`）；曲线上多开=绿▲、空开=红▼、平仓=同色◆（白边白芯）；hover 增「事件」行；无 trades/旧结果无事件带/标记、plot.top 仍 30；详见 §4.13。
- **交易明细**：`交易明细` + `净盈亏 = 已扣手续费后的平仓盈亏` 提示；13 列：`#`、`标的`、`方向`、`开仓时间`、`开仓价`、`平仓时间`、`平仓价`、`手数`、`净盈亏`、`盈亏%`、`手续费`、`退出原因`、`持仓`；无交易时“暂无交易记录 — 当前回测没有产生任何成交（信号未触发或全部被风控拦截）。”
- 运行回测时进度条/按钮变“回测运行中…”；完成 toast“回测完成 · 总收益 … · 最大回撤 … · N 笔”；失败显示错误条 + toast“回测失败…”。
- `回测报告` 的“运行回测”不改变运行模式；因子工坊的“保存并回测”才会切换回测模式并运行（见 §8）。回测模式下的图表标记来自 `latest_result.markers`（仅匹配 symbol/timeframe 时绘制）。
- **AI 分析（v2）**：点击头部 `AI 分析`（异步、loading `AI 分析中…`，防重复点击，不阻塞界面）→ 调 `bridge.analyze_backtest` 生成中文结构化报告，完成后弹出 **`AI 回测分析报告`**（约 1020×760）：
  - 头部：`AI 生成`、`合成演示数据`（若回测为合成数据）、`缓存结果`（同一 result_id 再次查看）徽标；元信息显示模型、耗时、生成时间、用量等；正文为**安全 Markdown 渲染**（`QTextBrowser.setMarkdown`，移除图片/脚本等；链接不打开外部），可切 `纯文本` 回退；底部 `复制报告`、`保存 Markdown…`（UTF-8 .md）、`关闭`。
  - 内容为中文结构化：结论摘要、收益与风险归因、交易行为、主要问题与改进建议、数据与验证局限；声明“仅基于回测统计，不构成投资建议”。**同一 result_id 有缓存**；重新运行回测生成新 result_id 后再分析。
  - **未配置**（无 API Key）：点击 `AI 分析` 不发请求，弹 `尚未配置智能体 API` 指引（设置 → 智能体 API：Base URL / Model / API Key / 测试连接）；其它错误（请求失败/超时/空响应等）有中文提示、可重试；原回测结果不变。
- **验证范围**：本地 mock HTTP 验证成功/401/超时/未配置路径；**真实模型已验证**（v4.1：用户自配模型成功生成回测 AI 分析；AI 自定义指标 SMC 结构区块；lead 自配服务生成 formula 因子 `量价动量比` 并通过引擎校验/计算）；**AI 优化实模已实测通过**；输出质量因模型而异，需自行复核。配置见 §10「智能体 API」。

### 7.3 深度盘口

- 标题行：标的 + 来源徽标 + 最新价/点差/买卖比 + 更新时间；`卖盘 ASK` 与 `买盘 BID` 两栏（`价格 / 数量 / 累计`，默认 `ui.depth.orderbook_depth=16` 档；卖盘最优在前，买盘最优在前）；买卖比例条 `_RatioBar`；`逐笔成交`（最新在上，`ui.depth.trades_limit=30`）。
- **来源徽标/说明**（`refresh_source_labels()`）：
  - 回测：`回测合成盘口`（来源 回测合成数据（研究））；
  - OKX 且 `simulated=false`：`OKX 实时盘口`（来源 OKX 订单簿 · 模拟盘/真实资金）；
  - 其它：`模拟盘口 · 重建`（来源 PAPER 模拟撮合（Paper 重建盘口，非真实订单簿））。
- 定时器仅在当前标签激活时运行（`ui.depth.refresh_ms`，回测下约 1400ms）；切换标的后立即刷新；`F5`/切回标签会刷新。
- 加载失败：“盘口读取失败：… · 稍后自动重试”；空态“加载盘口…”/“回测模式：按最新收盘价合成 N 档盘口（合成研究数据）。”。
- 数据来源：`bridge.orderbook(symbol, depth=ui.depth.orderbook_depth)` + `bridge.trades(symbol, limit=ui.depth.trades_limit)`；与主图深度图同源，但档位/逐笔数量可不同。
- 注意：`模拟盘口 · 重建` 指 Paper 模拟撮合生成盘口（不是交易所真实订单簿），**不是**历史足迹/热力重建；本版本无足迹/热力。

### 7.4 运行日志

- `运行日志` + 状态（条数/自动刷新）+ 类别筛选 chips：`全部`、`system / market / factors / signals / orders / risk / backtest / errors`（带中文标签与颜色）；约 3.5s 自动刷新（仅激活），`F5` 立即刷新。
- 每行：时间、级别、类别、消息、data 摘要；双击打开 `日志详情`（完整 message 与格式化 data JSON；可选中复制；关闭按钮）。
- 日志来自 `bridge.logs(category, limit=150)`；类别含义见 [01-architecture.md §11](01-architecture.md#11-失败处理与可观测性)。
- 分享日志前请脱敏（可能含交易参数/账户信息；日志不含 API 密钥）；完整文件在 `<data_dir>\logs\`。
- 空态/读取失败提示；日志量大时自动轮转（`app.json.log_max_bytes/log_backup_count`）。

## 8. 策略工坊（`FactorStudioDialog`）

> **v5.1**：Pine 支持 `ta.supertrend`+元组解构；公式支持单个比较（1/0）；因子公式页分栏可拖/名称分类说明拆行/函数 6 列/SuperTrend 卡置顶；详见 §4.10 与指南 v5.1。
>
> **v5.0 新增**：第 6 个 Tab **`因子公式`**（原始数据/函数/社区卡片 + 校验/迷你折线预览 + 保存到公式库/载入/加入当前方案）与 **因子公式库** `data/factor_library/formulas.json`；`FactorEditDialog` 有 `从公式库载入…` 下拉；`community("id","output"?,args...)` 可在 formula 因子中调用 23 条社区指标。完整说明见 **docs/CUSTOM_INDICATORS_GUIDE.md** §8/§9。


入口：`G`，或底部「策略因子」→「策略工坊」。完整操作见 [06-add-factor.md §4](06-add-factor.md#4-策略工坊操作原生-qt-对话框)；以下为界面速览：

- **顶部**：`STRATEGY STUDIO / 策略工坊`、当前方案、编辑徽标、**`AI 优化`（v4）**、`策略实验室`、`关闭`（Esc，未保存会确认）。
- **左侧方案库**：`＋ 新建方案`、`导入方案`、`导出当前`、`设为当前方案`、`删除当前`；方案卡列表（当前方案带 ●；`草稿` 标记）；`N 个方案`；切换/新建/关闭时有未保存修改会确认放弃。
- **编辑区**：
  - 信息卡：名称、ID、周期、启用、描述、标签、标的 chips；
  - `因子定义`：**`✨ AI 生成因子`（v4.1，新增按钮，位于 `＋ 添加因子` 左侧）** 打开 `AI 生成因子` 对话框；`＋ 添加因子` → 编辑因子弹窗（显示名、输出 ID、**因子类型：`指标因子（内置 / 外部）` 或 `自定义公式（DSL） · 可 AI 生成`**、指标/动态参数或 formula 公式、启用；对话框也含 AI 区）；因子卡可编辑/删除/开关；删除被引用因子有提示与清理；
  - `信号逻辑`：`long_entry/short_entry/long_exit/short_exit` 四组；每组 `ALL`/`ANY`；`添加条件`：因子 + 操作符（`> >= < <= cross_above cross_below`）+ 右值（数值/因子）；`高级嵌套` 组显示只读预览与“到 JSON 源码编辑”提示；右上 **`图形化编辑`** 按钮直达 `图形化关联` Tab；
  - `JSON 源码`：带行号；`格式化`、`从源码应用到草稿`（`Ctrl+Enter`）；语法错误显示行列；未应用 JSON 在保存前会询问“应用源码并继续 / 忽略源码修改 / 取消”；
  - **`图形化关联`（v4，第 4 个 Tab；JSON 仍第 3 个）**：左侧因子/指标节点，右侧当前信号条件树；4 个信号按钮 `多头入场`/`空头入场`/`平多`/`平空`（带条件数；可多选）与 `总览`；节点=信号根 → `ALL`/`ANY`/`NOT` 组 → 条件叶子（`left op right`）；连线根→组→叶子、叶子→因子（蓝实线左因子、橙虚线右因子）。**拖因子到叶子**改关联指标；**拖叶子到组/根**改归属（拖到 NOT 组替换唯一子条件）；**双击 ALL/ANY 组/根**切换；节点可自由拖动；工具栏 `＋ 添加条件`、`＋ ALL 组`、`＋ ANY 组`、`＋ NOT 组`、`删除选中`、`自动布局`、`重置视图`。右侧 **Inspector**：叶子（左因子/操作符/右值类型（数值/因子）/数值/右因子）、组（ALL/ANY/NOT）、根（ALL/ANY 包裹或切换）；`应用修改`。支持任意嵌套 all/any/not（>24 层或 >600 节点只读截断），all/any 可空（保存时由既有校验报错），NOT 恒为单条件；未知/非标准条件节点只读并提示到 JSON 源码修改。所有修改实时写 `draft.signals` 并同步信号逻辑/JSON/因子引用/统计/图谱（保留未显示信号键与其它结构）；**保存仍走既有校验/保存流程**，不破坏旧信号卡高级结构提示。
  - 底部：草稿状态、`保存方案`（`Ctrl+S`）、`保存并回测`；校验错误条（可定位）。
- **保存与回测**：`保存方案` = 校验→保存（失败保留草稿）；`保存并回测` = （如已武装/auto 先确认切回测模式会解除武装/关闭 auto）→ 校验→保存→设为当前→切回测模式→运行回测→关闭工坊并刷新回测报告/图表标记。回测失败保留错误，不会静默丢方案。
- **`AI 优化`（v4）**：顶部按钮 → `AI 优化方案` 对话框（约 920×760，最小 760×560）：显示当前草稿方案/ID；可选 `优化目标`（≤500 字）与 `参考最近回测结果`（无结果时提示）；`开始 AI 优化` 调 `bridge.ai_optimize_scheme({scheme, instruction, backtest?})` → 显示摘要、变更列表（对象/字段/原值→新值/理由）、warnings、拟议方案概览/JSON；`应用到草稿` **只合并进当前草稿**（保留 id；不自动保存、不自动回测、不下单），`放弃` 关闭不改。应用后请自行检查，再 `保存方案`/`保存并回测`。AI 返回经后端校验（id 不可改、未知指标/因子/op/参数等拒绝）；未配置 Key 时提示去设置，另有 **`本地演示优化（非 AI）`**（确定性微调，顶部 `本地演示提案（非真实 AI 模型）` 标注）。AI 是建议，不构成投资建议；发送给 AI 的是方案/指标定义/回测摘要，不含 API Key。
- **`AI 生成因子`（v4.1，`FactorEditDialog` AI 模式 / 添加/编辑因子 AI 区）**：`因子定义` Tab `✨ AI 生成因子` → 对话框（约 920×960，`AI FACTOR GENERATOR`，标题 `AI 生成因子`）：描述（**4–500 字**，3 个示例 `动能差值`/`RSI 动量`/`波动率占比` 可点填）、名称（可选≤24）、`AI 生成因子`（复用 设置→智能体 API）、`本地演示生成（非 AI）`（未配置/失败可用，`local-demo` 显著标注）；结果区显示**生成思路（rationale）/警告（warnings）/公式预览**（mock 演示会标注 `演示/模拟数据（非真实模型调用）`）；成功后自动填入名称、输出变量 ID、公式、说明并可手改，`添加因子`/`保存修改` 后才写入草稿。`＋ 添加因子`/编辑因子对话框同样有 AI 区；**只填表、不自动加入/保存/回测**。发送给 AI 的是描述/名称/已有因子 ID，不含凭证；失败/不合规最多修复重试 1 次（`AI_INVALID_FACTOR` 等）；未配置时不会用本地结果冒充 AI。
- **`kind:"formula"` 自定义公式因子**：`{id,name,kind:"formula",formula,description?,enabled,source}`，**无 `indicator`/`params`**；`source` `user`/`ai`/`local-demo`。`formula` 为单行 ≤300 字符，使用与 AI 自定义指标相同的**安全 DSL**（变量 `open/high/low/close/volume`；函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`；`+ - * / %`、一元±、数字、括号；周期整数字面量：1–500、`rsi` 2–500、`ref` 0–500；禁比较/逻辑/属性/下标/lambda/字符串/任意代码），本地校验 + 保存时后端复核；**全部本地计算（不是 OKX 提供计算）**，不调用 `IndicatorService`。参与信号条件、回测、策略/风控、图形化关联与因子卡（`自定义公式` + `AI 生成`/`本地演示` 徽标）；编辑/启停/删除/保存/回测与普通因子一致；旧指标因子流程不变；**AI 优化兼容并保留 formula 因子**。真实模型已验证：用户自配模型生成 AI 自定义指标 SMC 结构区块与回测分析；lead 自配服务生成 `量价动量比` 并通过引擎校验/计算；输出质量因模型而异，需自行复核。
- **`因子库`（v4.2，第 5 个 Tab，位于 `图形化关联` 后）**：文件 `<data>/factor_library/factors.json`（非源码/非云端；最多 500 条、单条≤4096B；原子写；损坏备份 `corrupt-<ts>`）；搜索/刷新/`保存当前方案全部因子到库`/空态/计数；卡片（名称/ID、类型徽标、公式或指标+参数、描述/来源/更新时间/标签）操作 `添加到当前方案`（同 id 同内容→`已在当前方案` 禁用；不同内容→自动唯一后缀；不自动保存方案）、`编辑`（回编辑对话框保存回库，不改当前方案）、`删除`（确认、只删库、幂等）。**AI 生成因子成功自动入库**（demo `local-demo`、真实 `ai`；生成避开库已有 id）；旧方案因子需手动勾选 `同时保存到本地因子库`（`factorSaveToLibraryCb`，新建/AI 默认勾选）或批量保存；库与方案独立。`FactorEditDialog` 也支持库条目编辑。库条目可直接用于信号/图形/回测。
- **图形化关联多选右键（v4.2）**：左侧因子卡片**点击即多选**（Ctrl 兼容；选中高亮+序号；点空白清空；切信号/方案/重建清空；拖因子→叶子仍可用；**仅因子卡片多选，条件叶不支持**）；≥2 因子选中后右键**已选中的卡片** → `设置因子关联`（无边框 `Qt.Tool` + 应用级 eventFilter；`Esc`/外部/取消关闭且不改草稿；右键单因子/无选中只轻提示）。**恰好 2 个**：6 比较 `A 上穿 B`/`下穿`/`>`/`>=`/`<`/`<=` → 叶 `{left:A,op,right:{factor:B}}`；**≥2 个**：`同时满足 (AND)`/`任一满足 (OR)` → `all/any` 组（每叶默认 `{left:fid,op:">",right:0}` 占位阈值，可在 Inspector 逐项改；3 因子无比较）。追加当前信号根（同模式 append/展平，否则子组/包裹；不改其它信号）；应用后选中新节点、刷新信号/JSON/统计/图形边；状态“已追加因子关联…（尚未保存）”；不自动保存、禁用因子不可关联、条件需过 `validate_scheme`。
- **设为当前**：要求已保存、无未保存修改；失败显示原因。**删除保护**：active 方案不可删（`ACTIVE_SCHEME`）、最后一套不可删（`LAST_SCHEME`）。**导出**：默认 `<data_dir>\exports\<id>.tradingflow.json`；**导入**：`.tradingflow.json`/`.json`，id 冲突询问是否覆盖。
- 校验/保存/回测全部走同一 `AppController` 接口；自动化模式等价 API 见 03 §5。

## 9. 收藏管理（`FavoritesDialog`）

- 入口：左侧「行情观察」→ `管理收藏`；或直接点击行内星标 ☆/★ 快速收藏/取消（即时保存）。
- 左侧分组：分组列表（名称 + 标的数量）；`新增分组`、`重命名`、`删除`（会确认；删除后原归属标的一般回到未分组/默认，按弹窗提示）；分组名校验（非空、唯一、长度限制）；`保存收藏` 前可自由编辑。
- 右侧标的：全部 6 个标的；每行星标 ☆/★ + 分组下拉（未分组/各分组）；`N / 6 已收藏`；可按名称筛选/排序（以实际界面为准）。
- `保存收藏` → `bridge.update_favorites` → 成功后刷新左侧筛选/星标并 toast“收藏分组已保存并生效。”；失败显示错误并保留编辑（不丢失草稿）。
- 取消：不保存本次改动；已通过星标即时保存的改动除外。
- 数据：`config/favorites.json`（`groups`/`items`）；自动化 API `GET/PUT /api/favorites`。

## 10. 设置（`SettingsDialog`，`S`）

左侧 **8 页**：`图表` / `交易` / **`交易所 API`** / **`智能体 API`** / `数据与路径` / `热键` / `风险提示` / `关于`；底部按钮 `退出程序`（危险）/ `取消` / `保存并应用`。

1. **图表**：`均线 MA（5 / 10 / 20）`、`成交量副图/量叠`、`浅灰虚线网格`、`K线工作区全屏提醒`复选框（勾选即时/保存后应用到主图）；说明文字（滚轮：缩放时间跨度 · 价格轴上滚轮：调 K 线高度 · Shift+滚轮：调蜡烛实体宽度 · 拖拽：平移时间与价格 · 双击或 R：重置视图）；**`图表显示约定`**（白底+浅灰虚线网格、绿涨红跌、深度图来源说明；v3 增加：点击 K 线右上角 **`⚙ 指标`** 设置 MA/EMA/BOLL、副图 MACD（默认）/RSI/KDJ/ATR 与价格范围（锁定初始区间（推荐）/ 全部数据固定 / 可见范围（旧行为））；指标全部本地计算，不请求第三方；悬停 OHLC，未完成 K 线不显示收盘价、标 `未完成 / 形成中`；**v4：`⚙ 指标` → `指标设置` → `✨ AI 自定义指标…` 用自然语言生成/本地演示/示例，安全公式 DSL 本地计算，仅显示/研究参考、不参与策略/回测/下单**）；默认周期/历史根数。**指标参数不在此页改**（用 `⚙ 指标` 弹窗）。
2. **交易**：`下单前二次确认（强制开启，不可关闭）`（禁用勾选）；说明安全约束；`默认手数（手）`、`默认订单类型`（市价单/限价单）、`快捷手数`（只读展示 0.5/1/2/5）；`交易闸门提示`（未武装开仓禁用、平仓可提、回测切模式复位）。
3. **交易所 API（v2）**：`交易适配器`（`Paper 模拟（内置纸面撮合，无需 API）` / `OKX（公共行情 + 私有交易）`）、`OKX 环境`（`模拟盘 demo（x-simulated-trading）` / `真实盘 live（真实资金）`）、`Base URL（只读）`、`API Key` / `API Secret` / `Passphrase`（密码框；已保存显示掩码，**留空 = 保留已保存值**；不回显明文、不写日志）、`测试连接`（异步；**不保存**、不清空输入；Paper 本地校验 / OKX 私有认证校验）、`保存并应用`。
   - 保存：写入 `<data_dir>\config\secrets.local.json` 的 `okx_demo` / `okx_live` 段（按当前环境），并切换 adapter/environment。切换环境/适配器或输入新凭证时先弹确认框 `保存并应用交易所 API 设置`。
   - **live 模式**：保存后按新配置重启实盘引擎，并**强制解除实盘总开关（未武装）/停止自动交易**；已有持仓不受影响。**回测模式**：仅保存，`applied=False`，切回实盘模式后生效。
   - 环境变量优先（`OKX_DEMO_API_KEY/SECRET/PASSPHRASE`、`OKX_API_KEY/SECRET/PASSPHRASE`）；`*.local.json` 不进源码包/发布包。**Paper 测试连接已实测；设置页 `测试连接` 的真实私有认证未验收（v3.2 直连只读已实测，未下单）**（`test_exchange_connection` 仅 loopback mock 验证签名 / demo header / 错误映射）。
4. **智能体 API（v2，OpenAI 兼容）**：`Base URL`（默认 `https://api.deepseek.com/v1`，请求 `/chat/completions`）、`Model`（默认 `deepseek-chat`）、`API Key`（密码框/掩码/留空保留）、`超时`（5–300 秒）、`温度（可选）`（0–2，默认 0.3）、`测试连接`（异步，不保存/不清空输入）、`保存`。Key 存 `<data_dir>\config\ai.local.json`；环境变量 `TRADINGFLOW_AI_API_KEY` / `TRADINGFLOW_AI_BASE_URL` / `TRADINGFLOW_AI_MODEL` 可覆盖；不回显、不写日志、不进源码包/发布包。**v4/v4.1**：同一配置同时用于回测 `AI 分析`、**`AI 自定义指标`**、**`AI 优化`** 与 **`AI 生成因子`**；未配置时这些入口会提示去本页，并可用显著标注的本地演示/本地示例（非 AI）。**真实模型已验证部分路径**（用户自配模型成功生成 AI 自定义指标 SMC 结构区块与回测分析；lead 自配服务生成 formula 因子 `量价动量比` 并通过引擎校验/计算）；**AI 优化实模已实测通过**；输出质量因模型而异，需自行复核。
5. **数据与路径**：`数据目录`/`配置目录`/`日志目录` 只读文本框 + `打开`（资源管理器）；`行情数据源`（如 Synthetic 合成研究行情）、`数据属性`（合成/本地外部）、`交易适配器`、`当前环境`、`实盘确认短语`、`真实资金闸门`（如 `TRADINGFLOW_LIVE_CONFIRM=YES`）；说明“数据源与适配器由 config/*.json 控制；真实资金需同步设置环境变量闸门”。
6. **热键**：只读表格（按键、功能、说明；来自 `ui.hotkeys`）；提示“热键仅在主窗口且焦点不在输入框时生效；模态对话框期间不触发；修改请编辑 config/ui.json → hotkeys 后重启程序”。
7. **风险提示（v5.2 可编辑）**：11 个数值 `RiskSlider`（滚轮/拖动/键盘、分区色带、OKX/推荐标记）+数字框（每秒下单上限 1–30 默认 24、每分钟 1–3600、单笔/持仓/最小名义、限价偏离、最大回撤、连续亏损、熔断冷却、止损/止盈比例）+3 开关（启用止损/止盈/熔断；关止损/止盈时比例禁用）；`riskSaveBtn`/`riskLockBtn`/`risk_lock_state_label`/`risk_locked_notice`；保存热更新/锁定/解锁确认/重启仍锁；`当前风控状态：正常/熔断中`；`解除熔断 / 重置风控状态`（`reset_risk` 锁定期仍可用）；风险声明。OKX 单笔 60 次/2 秒≈30 次/秒依据；本地每秒上限为账户级跨标的 1 秒滑窗保护，不是交易所限速替代。
8. **关于**：品牌/版本/“原生 Qt 桌面交易终端 · 本地运行”；应用版本、界面框架（PySide6 / Qt 版本）、运行模式、当前方案、数据目录、风险声明；说明“不加载任何 Web 页面或远程界面资源…OKX 公共只读行情已实测、私有交易尚未完成真网验收；AI 真实模型仅部分路径已验证（AI 自定义指标/回测分析/AI 生成 formula 因子），AI 优化实模已实测通过；输出质量因模型而异”。

- **底部 `保存并应用`**：`bridge.update_ui(patch)` 只写回 `chart.show_ma/show_volume/show_grid` 与 `order.confirm_orders/default_lots/default_order_type`（不影响交易所 API / 智能体 API 页）；成功后主窗口即时应用、toast“设置已保存并应用。”；失败显示中文错误。**交易所 API 页**用本页 `保存并应用`，**智能体 API 页**用本页 `保存`；两页的 `测试连接` 都不保存。
- `退出程序`：确认“退出 TradingFlow”（停止引擎与后台任务、关闭窗口；不自动平仓/撤单）→ 退出。关闭窗口本身也会停止引擎。
- 修改配色/布局/深度参数/热键：编辑 `<data_dir>\config\ui.json`（见 §14）；保存后重启最稳妥。

> **v4/v4.1 补充**：**图表**页说明文字已包含 `AI 自定义指标` 入口（`⚙ 指标` → `指标设置` → `✨ AI 自定义指标…`；需 设置→智能体 API；未配置可用本地演示/示例，均非 AI）；**智能体 API** 同时服务回测 `AI 分析`、`AI 自定义指标`、`AI 优化` 与 **`AI 生成因子`**（同一 OpenAI 兼容配置与 Key；不含凭证发送给模型）。`AI 自定义指标` 的启用/停用/删除即时保存，不在本设置页。杠杆同步/选择无新增设置项（`okx` 账户实际杠杆自动同步；可选 `exchanges.json.adapters.okx.leverage_ttl_sec` 默认 30s）；修改账户杠杆需在**下单票杠杆徽标 → 选择杠杆**，且 API Key 需交易权限。

## 11. 帮助（`HelpDialog`，`F1`）

只读 HTML（QTextBrowser）：`快速上手`（看行情/看图/指标与价格范围/模拟交易/自动交易/策略与回测/深度盘口/其它）、`快捷键（来自 ui.hotkeys）`、**`图表指标与悬停`**（本地计算；`⚙ 指标` 位置与默认参数；价格范围 锁定初始区间/全部数据固定/可见范围；悬停 OHLC 与未完成 K 线；**v4：`✨ AI 自定义指标…` 说明——自然语言生成/安全 DSL 本地计算/仅显示不参与策略；未配置时本地演示/示例非 AI**）、`实盘安全闸门`（总开关/真实资金 env/模式切换/风控）、`风险提示`（研究用途/Paper/OKX 未验收）；末尾显示当前数据源与环境。`关闭` 或 Esc。热键/环境值动态取自当前配置。

## 12. 热键

默认（`config/ui.json.hotkeys`；以 `ui.hotkeys` 与 `HOTKEY_META` 为准）：

| 键 | 功能 | 说明 |
|---|---|---|
| `R` | 重置图表视图 | 恢复默认缩放、K 线高度、平移与 Y 偏移，回到最新 |
| `F5` | 刷新数据 | 快照、K线/盘口、当前 dock 页、缩略图、方案 |
| `G` | 打开策略工坊 | `FactorStudioDialog` |
| `D` | 切换 K线 / 深度图 | 同工具条视图切换 |
| `S` | 打开设置 | `SettingsDialog` |
| `F1` | 打开帮助 | `HelpDialog` |
| `F2` | 将K线工作区临时提升到独立无边框全屏窗口（主窗口不全屏） | `ui.hotkeys.toggle_fullscreen=F2`；修复 reparent 旧几何，工作区强制铺满全屏窗口，图表宽高 > 普通模式 1.2 倍；进入时可按设置显示 1.5 秒提示 |
| `←` / `→` | 工作区全屏模式下移动 K 线时间轴 | 长按每 120ms 匀速移动一根；非全屏不响应时间轴方向键 |

- 热键用 `QShortcut(WindowShortcut)` 绑定；**仅主窗口且焦点不在输入框/文本区/数字框时生效**；模态对话框打开时不触发（避免误操作）。
- 下单/撤单/总开关/自动交易**没有热键**；每笔委托都必须走确认框。
- 修改热键：编辑 `<data_dir>\config\ui.json` → `hotkeys`（键名 `reset_view/refresh/open_studio/toggle_depth/open_settings/help`，值为 Qt 键名如 `R`、`F5`、`Ctrl+K`），重启生效；设置与帮助中会显示当前值。
- 界面提示：`Ctrl+S` 在因子工坊保存方案；`Ctrl+Enter` 在 JSON 源码页应用；`Esc` 关闭对话框（未保存会确认）。

## 13. 回测模式 vs 实盘模式（操作层面）

| 方面 | 实盘模式（默认，Paper/OKX） | 回测模式 |
|---|---|---|
| 顶栏环境 | `PAPER · 模拟盘` / `OKX · 模拟盘` / `OKX · 实盘` | `回测模式 · 合成研究` |
| 行情/K线 | 适配器行情（Paper 合成 / OKX） | 回测数据源（默认 synthetic 合成） |
| 深度图/盘口 | OKX 真实盘口 / Paper 模拟盘口 | 回测合成盘口（明确标注） |
| 下单/撤单 | 开仓需 armed；平仓可（仍需确认）；限价可撤 | **全部禁用**（`WRONG_MODE`） |
| 实盘总开关/自动交易 | 可（armed 后 auto 可用） | 禁用（切回测会自动 disarm + auto off） |
| 账户区 | 权益/余额/保证金/持仓/委托 | `回测研究环境`（无余额/无实盘委托；显示回测摘要） |
| 底部 Dock | 策略因子（最新信号）、回测报告、深度盘口、日志 | 同上；策略线程不运行；回测报告/标记可用 |
| 因子工坊「保存并回测」 | 会确认并切到回测模式（解除武装/关闭 auto） | 保持回测，保存→设为当前→回测 |
| 回测报告「运行回测」 | 仅运行回测，**不切模式**；不会自动武装/发单 | 仅运行回测，结果/标记刷新 |

- 模式切换是显式操作，不会自动切回；切回测后要下单必须切回实盘并重新武装。
- 回测模式可安全用于研究（不连接交易账户/不透支资金）；回测结果不构成投资建议。
- `账户/持仓/委托` 与 `深度盘口` 在回测下均为研究/合成数据，不能与真实账户混淆。
- **仅行情品种**（现货 SPOT、交割 FUTURES、非 USDT/反向永续等）在任何模式下都只能看行情：K 线/深度图/盘口正常，但下单票全部禁用并显示 `仅行情`，后端返回 `INSTRUMENT_NOT_TRADABLE`；可交易范围仅 **558 个 USDT 线性永续**。目录共 2,135 个产品，见 §3.1。
- **AI 分析**在实盘/回测模式都可对当前回测结果点击（需先在 设置→智能体 API 配置自己的 key）；不改变模式、不涉及下单，输出仅供研究。

## 14. `ui.json` 配置参考

文件：`<data_dir>\config\ui.json`（首次从模板复制；修改后一般即时/重启生效；`theme` 配色与 `hotkeys` 修改后重启最稳妥）。所有键与默认值（v1.0.0）：

### `theme`（MT5 Light 默认；可在 `ui.theme` 覆盖任意键）

| 键 | 默认 | 说明 |
|---|---|---|
| `name` | `MT5 Light` | 主题名 |
| `bg` / `window` / `panel` / `panel_alt` / `toolbar` | `#EDF0F4` / `#F4F6F8` / `#FFFFFF` / `#F8FAFC` / `#F2F4F7` | 背景与面板 |
| `toolbar_border` / `border` / `border_light` | `#C8D0DA` / `#C7D0DB` / `#E1E6EC` | 边框 |
| `text` / `text_secondary` / `muted` | `#1D2633` / `#465365` / `#7B8797` | 文字 |
| `accent` / `accent_hover` / `accent_soft` | `#1F6FD6` / `#185FBA` / `#E4EFFF` | 强调色 |
| `up` / `down` / `up_soft` / `down_soft` | `#199C61` / `#D94A4F` / `#E8F6EF` / `#FDECEC` | 涨/跌 |
| `warning` / `selection` / `hover` | `#BE7A12` / `#D8E9FF` / `#F0F6FD` | 警告/选中/悬停 |
| `chart_bg` / `chart_grid` / `chart_axis` / `chart_text` / `chart_crosshair` / `chart_last_price` | `#FFFFFF` / `#D2D8E0` / `#697588` / `#283240` / `#7D8899` / `#1F6FD6` | 图表 |
| `ma_colors` | `["#1F6FD6","#D98A1C","#8C5BD6"]` | MA5/10/20 |
| `volume_up` / `volume_down` | `#7BC8A4` / `#E99A9D` | 成交量 |
| `buy` / `sell` | `#159957` / `#D94B4B` | 下单按钮 |
| `font_ui` / `font_mono` | `Microsoft YaHei UI` / `Bahnschrift` | 界面/数字字体（系统缺字体会回退） |

### `layout`

`watchlist_open=true`、`order_panel_open=true`、`dock_open=true`、`watchlist_width=258`、`order_panel_width=334`、**`dock_height=330`**、`default_dock_tab="strategy"`（可选 `strategy/backtest/depth/logs`）。拖拽 7px 分隔条/「面板 ▾」/收起 Dock 会自动写回（约 0.5s 防抖；关闭窗口时同步保存）。
- **v2 尺寸规则**：`dock_height` 缺省=330；旧默认 `232` 自动按 330 处理；其它值视为用户自定义尺寸并优先保留。选 `回测报告` 且用户未手动拖动时自动拉到 380，离开后恢复基准；用户拖动后以用户为准（并写回 `dock_height`）。Watchlist/OrderPanel 宽度同样持久化（约 236–520 / 316–560px）。
- **独立窗口**不使用 `ui.layout` 的显示开关（弹出时不改变 `watchlist_open`/`order_panel_open`/`dock_open` 的保存值；收回时恢复布局；详见 §2.4）。

### `chart`

`default_timeframe="15m"`、`history_bars=420`、`backtest_chart_bars=600`、`bar_spacing=10.5`（3.5–40）、`min_bar_spacing=3.5`、`max_bar_spacing=40.0`、`candle_width_ratio=0.66`（0.10–0.98）、`min_candle_width_ratio=0.10`、`max_candle_width_ratio=0.98`、`wheel_zoom_sensitivity=0.0016`、`shift_wheel_width_sensitivity=0.0014`、`right_padding_bars=4.0`、**`price_zoom=1.0`**（K 线高度/Y 轴比例；重置默认）、**`min_price_zoom=0.10`**、**`max_price_zoom=4.0`**、**`price_wheel_sensitivity=0.0016`**、`show_volume=true`、`volume_height_ratio=0.18`、`volume_overlay=false`、`header_collapsed=false`、`show_ma=true`、`ma_periods=[5,10,20]`、`show_grid=true`、`grid_dash=[4,4]`、`show_last_price_line=true`、`show_trade_markers=true`、`show_signal_markers=true`、`drawing_toolbar_collapsed=false`、`drawing_snap_enabled=false`、`drawing_snap_anchor="close"`、`fullscreen_reminder=true`；`hotkeys.toggle_fullscreen=F2`；可选 `refresh_ms`（K 线刷新缺省 1200ms，范围 300–10000ms，`ui.json` 未写时用缺省）。
**v3 新增键**：**`price_range_mode="locked"`**（`locked` 锁定初始区间（默认）/ `all` 全部数据固定 / `visible` 可见范围旧行为）、**`show_ema=false`**、**`ema_periods=[12,26]`**、**`show_boll=false`**、**`boll_period=20`**、**`boll_mult=2.0`**、**`sub_indicator="macd"`**（`macd`/`rsi`/`kdj`/`atr`/`none`）、**`rsi_period=14`**、**`macd_fast=12`**、**`macd_slow=26`**、**`macd_signal=9`**、**`kdj_period=9`**、**`kdj_k_period=3`**、**`kdj_d_period=3`**、**`atr_period=14`**。由 `⚙ 指标` 弹窗保存并即时应用。
**v4 新增键**：**`custom_indicators=[]`**（AI 自定义指标 spec 列表；由 `⚙ 指标` → `指标设置` → `✨ AI 自定义指标…` 管理；每项 `{id,name,description,kind:"overlay"|"oscillator",formulas:[{name,expr,color?}],enabled,source:"ai"|"user",created_at_ms}`；1–3 公式、`expr≤300`、`name≤24`、周期整数字面量；安全 DSL 本地求值；不参与策略/回测/下单）。`selected` 等其它 `chart` 键保持既有含义。
**v4 杠杆快照字段**（`snapshot.live`，仅 OKX 有数据时出现）：`leverage_map[symbol] = {long, short, net, leverage, max_leverage, mgn_mode, source:"okx_account", updated_at_ms}`、`leverage_updated_at_ms`；Paper 不产生该字段（旧形状不变）。`exchanges.json.adapters.okx` 可选 `leverage_ttl_sec`（默认 30s）；engine `leverage_map` 约 20s 刷新（`_LEVERAGE_TTL_SEC`）。

### `depth`

`default_levels=50`（主图深度图档位，1–50）、`refresh_ms=800`（刷新间隔；主图/盘口页生效）、`orderbook_depth=16`（底部盘口档位）、`trades_limit=30`（逐笔条数）、`bid_color=#199C61`、`ask_color=#D94A4F`、`bid_fill=#DFF2E8`、`ask_fill=#FCE3E3`。

### `order`

`default_order_type="market"`、`default_lots=1.0`、`quick_lots=[0.5,1,2,5]`、`confirm_orders=true`（强制为 true；设置中不可关）。限价以你输入的值为准：切到限价且未填价时自动预填参考价；须 >0，偏离标记价受 `risk.json.max_price_deviation_pct` 限制（默认 1.5%）。

### `hotkeys`

`reset_view="R"`、`refresh="F5"`、`open_studio="G"`、`toggle_depth="D"`、`open_settings="S"`、`help="F1"`。可用 Qt 键名（如 `Ctrl+K`）自定义；修改后重启。设置/帮助中只读显示。

### 其它

`toast_duration_ms=3200`（toast 时长）；旧 `level2` 块不再使用（可删除）。**旧 `app.json` 的 `browser*` / `open_ui_on_start` / `idle_exit_seconds` 已删除**，不再有浏览器启动参数；请勿用旧教程的 `--app` 或 Chrome 参数。

> 建议改 `ui.json` 前先备份；保持合法 JSON（UTF-8、无注释、无尾逗号）；`theme` 中改颜色后重启最稳妥；`chart`/`depth`/`layout` 多数即时生效。改坏后可从 `config_template\`（或 `_internal\config\`）找回默认模板。

## 15. 界面故障排查速查

| 现象 | 排查 |
|---|---|
| 双击 exe 无窗口/闪退 | 看 `<data_dir>\logs\fatal.log`、`system-*.jsonl`、`errors-*.jsonl`；源码模式看 stderr / `--debug`；确认 `_internal\PySide6`（Qt6Core/Gui/Widgets.dll）与 `platforms\qwindows.dll` 存在；重新解压/重装；杀软隔离则恢复；清理 `QT_PLUGIN_PATH`/`QT_QPA_PLATFORM`；更新显卡驱动；必要时装 VC++ x64 运行库 |
| 报 “Could not load the Qt platform plugin windows” | `qwindows.dll` 缺失/被隔离/环境变量指向错；核对 `_internal\PySide6\plugins\platforms\qwindows.dll`；不要手工移动 DLL |
| 打开后“回测报告”加载中/为空 | 首次 seed 回测可能需几秒~几十秒；或点 `运行回测`；看日志 `backtest-*.jsonl`/`errors-*.jsonl` |
| 状态栏“重连中…”/环境点橙色 | 后端轮询失败或适配器错误；看日志；OKX 检查凭证/网络/凭证环境匹配；切回 Paper；不要多实例 |
| `实盘引擎未运行` | OKX 启动失败（缺凭证/网络、未知 `posMode`、账户配置不符等）或适配器未配置；看 `errors-*.jsonl`；切回 Paper 或按 05 排查；切换模式重试 |
| 开仓按钮灰 | 看下单票提示：回测模式/未武装/引擎未运行/手数或限价不合法/无行情；未武装先点 `实盘总开关` 输入短语 |
| 平仓按钮灰 | 当前标的该方向无持仓（“平多 · 无持仓”）；或回测模式；或引擎未运行 |
| 下单报“确认短语不正确/环境闸门” | 实盘总开关弹窗：短语区分大小写/空格；真实资金需 `TRADINGFLOW_LIVE_CONFIRM=YES` 并重启；看错误提示 |
| 限价被拒（偏离 1.5%） | 风控 `max_price_deviation_pct`；改近当前价或调整 `risk.json` 后重启 |
| K线/深度图“图表刷新失败” | 看 `chart_status` tooltip 与 `market-*.jsonl`/`errors-*.jsonl`；`F5` 重试；回测模式检查数据源；Paper/OKX 适配器状态 |
| 深度图/盘口显示“模拟盘口/回测合成” | 正常：Paper/回测就是模拟/合成；OKX 模式且连接成功时才是 `实时盘口`/`OKX 实时盘口`；`D` 切回 K 线 |
| 中文乱码/字体异常 | 系统缺 `Microsoft YaHei UI`/`Bahnschrift` 时自动回退；可改 `ui.json.theme.font_ui/font_mono`；不要删除系统字体 |
| 修改 `ui.json` 后界面异常 | 还原备份/模板；确保合法 JSON；`theme` 配色/RGB 格式正确；重启；看 `fatal.log` |
| 热键无效 | 焦点在输入框/模态框打开时预期不触发；检查 `ui.hotkeys` 与设置中的当前值；改后需重启 |
| 窗口未出现但进程在 | 可能被最小化/多屏位置；Alt+Tab/任务栏；看日志是否有“原生桌面界面已启动”；杀掉进程重开 |
| 界面卡顿/高 CPU | 关闭外部指标重计算/减少标的；看是否深度图/日志刷新；确认没有多实例；更新显卡驱动；高 DPI 缩放可设 `QT_SCALE_FACTOR`（高级） |
| `全部标的 2,135` 打开为空/加载失败 | 确认 `config\instruments.json` 存在（发行包 `_internal\config`；数据目录 `config` 可覆盖）；点 `重试`；看 `errors-*.jsonl`；目录是离线公共快照，不需要 OKX 私有凭证；只读，不会自动修改 |
| 某些标的（现货/交割/非 USDT 永续）买入/卖出/平仓全灰，显示“仅行情” | **正常**：只有 558 个 USDT 线性永续可交易；仅行情品种用于看 K 线/深度图。后端 `INSTRUMENT_NOT_TRADABLE` 兜底；换回 USDT 线性永续即可下单 |
| 点 `AI 分析` 弹“尚未配置智能体 API” | 到 设置 → 智能体 API 填 Base URL（默认 `https://api.deepseek.com/v1`）、Model（`deepseek-chat`）、API Key → `测试连接` → `保存`；未配置时不会发请求。真实模型已验证部分路径（回测分析/AI 自定义指标/formula 因子），需你自己的 key；输出需复核 |
| `AI 分析` 失败/超时/为空 | 弹窗有中文提示，可重试；检查 key、网络、Base URL `/chat/completions` 兼容性、超时（5–300 秒）；回测结果不会被改；看日志（不含 key） |
| AI 自定义指标 → `AI 生成` 提示未配置 | 到 设置 → 智能体 API 配置并保存；未配置时不会把本地结果冒充 AI，可改用 `本地演示生成（非 AI）` 或 3 个本地示例（均明确标注非 AI 生成）。详见 §4.6 |
| AI 自定义指标生成失败/校验失败/超时 | 调整描述（更明确，如“主图叠加 MA5 和 MA20”“副图 RSI14”）、检查 Key/网络/超时；后端对不合规公式最多让模型修复 1 次；仍失败给中文错误（`AI_INVALID_INDICATOR`/`AI_INVALID_RESPONSE`/`AI_TIMEOUT` 等）；不会执行任意代码 |
| 自定义指标不显示 / 显示 `—` / 图例或副图异常 | 确认列表 `启用`、`kind` 正确（价格量纲用主图叠加、RSI/ATR 等用副图）；数据不足 warmup 显示 `—`；多个 oscillator 共用 pane 按全局 min/max 定标（混量纲会压扁）；窗口很矮时会自动隐藏副图；`indicator_snapshot()["custom"]` 可看值；非法/禁用 spec 会静默跳过 |
| `AI 优化` 提示未配置 / 想先体验 | 到 设置→智能体 API；或用 `本地演示优化（非 AI）`（确定性微调，顶部 `本地演示提案（非真实 AI 模型）`）；无最近回测时可不勾选参考回测；AI 优化实模已实测通过（mean_reversion，3.7s，2 changes，`validate_scheme=[]`），输出质量因模型而异 |
| `AI 生成因子` 提示未配置 / 生成失败 / 不自动保存 | 到 设置→智能体 API；未配置可用 `本地演示生成（非 AI）`（固定模板，`local-demo` 徽标/警告）；生成仅填公式表单，`添加因子` 后才进草稿、`保存方案` 才落盘；失败可重试；AI 只生成公式、不执行代码，公式需复核 |
| v5.1 的公式比较 / SuperTrend 官方写法怎么写？ | 公式单个 `> >= < <= == !=` → 1.0/0.0（None 传播；禁 `and/or/not`、链式、三元）；如 `close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close`。Pine：`[st, dir] = ta.supertrend(factor, atrPeriod)`（factor 在前；direction -1=上升/+1=下降；warmup 前 atrPeriod-1 根 na；st 与社区 supertrend_atr 一致）；详见指南 §3.1/§4.1。 |
| formula 因子保存/回测报错 | 公式为单行 ≤300 字符安全 DSL（变量 OHLCV、函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`、周期整数字面量；v5.1 起支持单个比较（1/0）；仍禁逻辑/属性/下标/代码）；`kind:"formula"` 不得带 `indicator`/`params`；看红色错误定位，保存时后端会再校验；warmup 显示 `—`/`None`；详见 §8 与 06 §4.8 |
| 点击杠杆徽标没反应 / 弹层不可用 | OKX 已连接且有 `leverage_map` 或默认杠杆才可编辑；Paper 固定 5×、回测/仅行情禁用；未同步时显示默认/最大并可编辑；弹层 `Esc`/`取消`/点外部关闭；**账户区 `杠杆 3×` 仅显示、不绑定点击，请点下单票 `杠杆 3× · 最大 100×` 徽标（§5.3）** |
| 杠杆设置失败（只读 Key / 权限 / 网络） | 弹层内联红色错误且保留可重试，**不改 `leverage_map`、不假装成功**；只读 Key 需到 设置→交易所 API 换有交易权限的 Key；`cross` 多空同时生效；以 OKX 返回为准。**真实 set-leverage 未执行**（只读 Key；FakeTransport/FakeBridge 验证） |
| 应用 AI 优化后方案没保存 / 被改 id | `应用到草稿` 只改当前草稿（保留 id、不自动保存/回测/下单）；需自行检查后 `保存方案` 或 `保存并回测`；若提案校验失败则草稿不变 |
| 图形化关联拖拽没反应 / 节点不能编辑 | 先选中节点；因子节点拖到叶子改左因子、叶子拖到组/根改归属；ALL/ANY 可双击切换；Inspector 改完点 `应用修改`；非标准高级条件/深层嵌套为只读提示到 JSON 源码；保存仍由既有校验执行 |
| 杠杆显示 `（默认）`/与 OKX 不一致 / 保证金预估异常 | OKX 账户实际杠杆由 `get_leverages()` 约 20s 同步（适配器缓存 30s、启动强制刷新）；失败保留旧值并告警，未同步按默认回退。`最大杠杆` 是公共目录上限，不等于账户实际杠杆；以 OKX 为准；Paper 固定 5×（模拟）；`snapshot.live.leverage_map` 可核对 |
| 因子库为空 / 保存失败 / 找不到 AI 生成的因子 | 因子库 `<data>/factor_library/factors.json`；AI 生成成功后自动入库（真实 `source=ai`、demo `local-demo`）；旧方案因子需勾选 `同时保存到本地因子库` 或点 `保存当前方案全部因子到库`；看红色错误/状态；损坏文件会保留原件并生成 `factors.json.corrupt-<ts>` 备份，修复或移走后再刷新；库上限 500 条/单条≤4096B |
| 从因子库「添加到当前方案」没反应 / ID 冲突 | 同 id 同内容显示 `已在当前方案` 是正常；同 id 不同内容会自动改唯一后缀（卡片提示 `ID 冲突 → 另存为 …`）；添加后仍需 `保存方案`/`保存并回测`（不自动保存）；库与方案独立，删库不影响方案 |
| 图形化关联右键没弹 `设置因子关联` / 3 个因子没有比较 | 需**先多选 ≥2 个因子卡片**（点击卡片；带序号），并在**已选中卡片**上右键；无选中/单因子只轻提示。恰好 2 个才显示 6 比较；≥2 个显示 AND/OR（3 因子无比较）；AND/OR 新叶默认 `> 0`，需在 Inspector 改阈值；条件叶不支持多选；禁用因子不可关联 |
| 回测范围/根数怎么选？为什么报告「区间」和设置不一致？ | `回测范围` 选预设或改 `K线数量`（50–16000）；改根数自动切自定义；运行中禁用；历史/刷新不重置。报告 `区间` 显示**该结果实际区间**（历史结果各显实际区间）；`预计下次回测` 只是下次估算；不同区间/根数结果不可直接比较 |
| 回测 16000 根怎么选？为什么大回测慢/50011？ | v4.4：`K线数量` 50–16000（步进 100）；`回测范围` 增 `最近 90/180/365 天` + `16000 根（最大）`；`16000` 匹配最大预设、`16001` UI clamp 16000、后端 `16001` → `INVALID_ARGUMENT`；默认 600；`16000` 结果/报告 `区间 … · 16000 根`；真实 4 标的 16k 回测 184.5s/330 笔/-5.2851%；首次约 3 分钟、busy bar 正常；1m/5m 较慢；1d 约 2552 根按可用；**不是图表全部历史（300k）**；避免并发多个大回测/全部历史（共享限速，并发可 50011，单任务正常） |
| 回测怎么变快了？用了 GPU 吗？为什么第二次更快？ | v4.5：①StructuredLogger 64KB 缓冲（≥64 条/0.5s/ERROR flush）→ 16k×4 引擎 124.5→14.9s（8.3×）；②回测行情缓存 TTL 300s（`backtest.history_cache_ttl_sec` 可调，0 关闭；最多 32 条；同 source/symbol/tf/bars）→ 真实 16k×4 首跑 88.5s、再次 20.7s（约 8×；缓存命中、无网络）、174 笔、-3.0553%；旧 166.7/184.5s 为旧方案参照；**GPU 未启用/未验收**（RTX 2060 6GB，但无 CUDA/nvcc/CuPy/PyTorch，PyOpenCL 未成），未引入 GPU 运行时；首次取数约 68s 仍受限速；不同 bars 不复用；避免并发大回测/全量（可 50011） |
| 回测为什么要先下载本地 / 时间区间怎么选 / 未完成 K 线怎么算？ | v5.0：BacktestTab 选开始/结束时间 → `下载/同步数据` → 本地数据状态就绪 → 运行（`data_mode:"local"` 只读本地，不发网络；未就绪先同步）；区间已收盘 10–16000 校验；报告 `区间`=所选区间；**仅已收盘 K 线**：自动剔除最新未完成 bar（`excluded_unfinished_bars`；`bars`=实际已收盘；结束选到现在/未来也只算已收盘）；并行 ≤12h；9000×4h 热 <5s/回测 <30s 目标以最终实测为准；首次下载受 OKX 限速；缓存只加速取数不改结果 |
| 年化收益怎么算？为什么显示“—”？“空仓盈利”是指没持仓吗？ | v4.6：几何年化 365 天/年 `((final/initial)^(365/span_days)-1)×100`，`span_days=equity_curve 首尾时间差 ms/86400000`；<1 天不年化显示 `—`；final≤0→-100%；initial≤0/无效→null；旧结果 `result_annualized_return_pct` 回退；**空仓=空头持仓（short）已实现净盈亏，不是无持仓**；`long_profit`/`short_profit` 合计=net_profit，旧结果 `result_long_short_stats` 回退；12 卡顺序见 §7.2；年化同步报告/AI prompt/导出/Toast/侧栏；真实示例 9000×4h/58 笔/+8.7969%/年化 +2.07%；年化是等效外推非承诺 |
| 点「倒放」没反应 / 回测标记少了 / 退出后恢复了吗？ | 深度图模式先切回 K 线；倒放中 toolbar `倒放` checked、回放控制条显示（v5.2 头部）；回测 B/S 标记只显示 `time ≤ cutoff`（如 547/600 时 3/6），**不删除**、退出恢复 6/6；`R`/双击/切 symbol·tf·mode/切深度图/`Esc`/退出倒放均恢复全量/指标/locked 视窗；倒放只读显示，不改数据/回测/策略/下单；v5.2 控制条在图表头部（窄窗图例下方一行）、不再盖副图 |
| 设置 → 交易所 API `测试连接` 失败 | 不会保存；Paper 应本地成功；OKX 检查 demo/live 与 key 类型匹配、API Key/Secret/Passphrase、网络与 OKX 私有 API 权限；`test_exchange_connection` 仅 mock 验证过，设置页 `测试连接` 的真实私有认证未验收（v3.2 直连只读已实测，未下单）；日志不含密钥 |
| 保存交易所 API 后没生效 / 被解除武装 | live 模式保存会重启实盘引擎并**强制解除武装**（需重新武装）；回测模式只保存（`applied=False`），切回实盘模式生效；看状态栏/日志 |
| 右下角延迟显示 `API 延迟 —` / 橙色 / 红色 | `—` = 未连接/回测/无样本；橙色 >300ms、红色 >800ms 或探测失败；v3.2 自动代理+长连接实测稳态通常 <500ms（首次建连 0.6–0.7s 正常），但网络/代理波动时仍可能秒级；Paper 显示 `本地模拟 · X ms`（非真实网络延迟）；看 tooltip 来源与更新时间 |
| 关闭独立窗口后主图不见了 | v5.2：图表独立时主图区自动最小化（不是占位提示）；关闭独立窗口即重新挂回并恢复默认 chart/dock 比例（330；回测 tab 380）；Watchlist/OrderPanel 关闭恢复默认 258/334；`面板 ▾ → 重置面板布局` 同步关闭 dock popouts 并恢复默认 |
| OKX 账户是双向持仓（long_short_mode），会被拒吗？ | **不会**。v3.1 自动识别（`okx.pos_mode="auto"`，以账户 `posMode` 为准），无需去 OKX 改设置；连接日志/`health.account_pos_mode` 可确认；仅未知模式才 `ExchangeNotSupportedError`。详见 §6.5 |
| 同一标的持仓出现多、空两条 / `平多` 会不会把空单也平了？ | 双向持仓（hedge）下正常：long、short 两条腿独立。`平多` 只平多腿、`平空` 只平空腿、持仓行 `平仓` 只平该行方向；**另一腿保留、不自动平**；止损/止盈/策略 exit 也按腿独立 |
| hedge 下持仓名义上限为什么更容易触发？ | 开仓风控 `position_qty` 按**两腿 abs(qty) 之和（gross）**计算，`max_position_notional` 因此按 gross 名义；net/Paper 仍为带符号单仓口径 |
| 策略为何不反手 / 不开反向腿？ | hedge 下 `allow_reversal=true` 时保留反向腿并可同时持多空；`false` 时已有反向腿会跳过新开；`long_entry` 与 `short_entry` 同为真（conflict）整体跳过；`long_exit/short_exit` 只平对应腿；**不会自动平另一腿** |
| OKX 连接慢 / 超时 / 开了 Clash，怎么配置代理？ | 默认 `okx.proxy="auto"`：配置 → 环境变量（尊重 `NO_PROXY`）→ Windows 系统代理 → 本机 HTTP 代理端口（7897 等，`CONNECT` 200 才用）→ 直连；无代理自动直连。`direct`/`off` 强制直连；**不支持 SOCKS5**。看 `health.proxy`/`proxy_source`；本机实测自动识别 7897、稳态 <500ms、首次建连 0.6–0.7s 正常。详见 §6.6 |
| 延迟角标为何变低 / 还会慢吗？ | v3.2 默认 HTTP/1.1 长连接复用（40s 空闲重建）＋自动代理；实测 `get_balance` 均值 244.6ms、`get_ticker` 212.9ms、`last_latency_ms` 252.5ms，稳态 <500ms；首次建连约 0.6–0.7s；网络/代理波动时仍可能变慢，非 SLA；GET 断连重试 1 次、**POST 不重试** |
| 平移/时间缩放时 K 线高度变了 | v3 默认应为 `price_range_mode=locked`（锁定初始区间）：`⚙ 指标` → 价格范围选 `锁定初始区间（推荐）` → 应用；`all`（全部数据固定）/`visible`（旧行为，随可见 K 线重算）按需切换。Y 轴滚轮缩放/Y 拖拽仍会改变高度或偏移（属正常） |
| 副图不显示 / 指标值是 `—` | 确认 `⚙ 指标` 里副图不是“无”、`成交量` 开启、窗口高度足够（很矮时会自动隐藏副图）；指标周期不足（如刚切标的/周期数据少）时显示 `—`；MA/EMA/BOLL 是否开启；查看 `ui.chart` 是否被手改坏 |
| 悬停图例没有“收”/出现 `未完成 · 形成中` | **正常**：当前最后一根 live K 线尚未收盘（`bar.time+周期>当前` 或 `confirm=0`）不显示收盘价；等收盘后或回测模式下会显示“收”。不要用未完成价当收盘价 |
| `指标设置` 保存失败/参数报错 | 看弹窗红色错误（MA/EMA 1–8 个互异整数 2–200；MACD 慢线>快线；BOLL 5–100/0.5–4.0）；修正后再 `应用`；`取消` 不保存；`恢复默认` 后仍需点应用才会写入 `ui.chart`；设置未写入时原图不变 |
| 找不到 `⚙ 指标` | 在主图工具条最右（紧凑模式显示“指标”）；图表弹出独立窗口后独立窗头部只有重置/刷新，请用主窗口工具条（或先收回图表）；`F1` 帮助 → “图表指标与悬停” 有说明 |

> 日志位置：`<data_dir>\logs\`（绿色版 `<app>\data\logs`；安装版 `%LOCALAPPDATA%\TradingFlow\logs`）；日志可能含交易参数，分享前脱敏。**不要**把 `--no-open` 当成“修复窗口”的方式——它本来就不显示界面。

## 16. 截图索引

| 文件 | 画面 |
|---|---|
| `docs/images/01-terminal.png` | 原生主窗口总览（v3：指标/图例、dock 330、类型徽标、延迟角标、`全部标的 2,135`） |
| `docs/images/02-depth-chart.png` | K线 → 实时深度图与来源标注（v3） |
| `docs/images/03-factor-studio.png` | 因子工坊（方案库/因子/信号/JSON） |
| `docs/images/04-backtest-report.png` | 回测报告（v3：AI 分析按钮、指标卡/权益曲线/交易明细） |
| `docs/images/05-order-confirm.png` | 下单二次确认 |
| `docs/images/06-orderbook.png` | 深度盘口（v3：16 档 + 逐笔 + 来源） |
| `docs/images/07-favorites.png` | 收藏管理 |
| `docs/images/08-backtest-mode.png` | 回测模式（v3：禁用下单/提示、延迟角标 `回测 · 离线`、新图表） |
| `docs/images/09-settings.png` | 设置（v3：8 页，含交易所 API / 智能体 API） |
| `docs/images/10-symbol-browser.png` | 全部标的浏览器（2,135；搜索/类型筛选/可交易状态/查看 K 线） |
| `docs/images/11-settings-exchange.png` | 设置 → 交易所 API（Paper/OKX、demo/live、凭证、测试连接、保存并应用） |
| `docs/images/12-settings-ai.png` | 设置 → 智能体 API（Base URL / Model / API Key / 超时 / 温度 / 测试连接） |
| `docs/images/13-ai-analysis.png` | `AI 回测分析报告`（AI 生成 / 合成演示数据徽标、Markdown、复制/保存） |
| `docs/images/14-popout-backtest.png` | 回测报告独立窗口（1360×880；`⧉ 独立窗口` 弹出） |
| `docs/images/15-indicators-settings.png` | `指标设置` 弹窗（MA/EMA/BOLL、副图指标与参数、价格范围） |
| `docs/images/16-indicators-chart.png` | MACD 副图 + 指标图例（悬停 OHLC / MA；含 `未完成 · 形成中` 示例） |
| `docs/images/17-hover-incomplete-ohlc.png` | 悬停未完成 K 线：左上无“收”字段 + `未完成 · 形成中` 徽标 |
| `docs/images/18-ai-optimize.png` | **v4** `AI 优化方案` 提案：摘要/变更表（原值→新值/理由）/warnings（演示 mock 提案已标注） |
| `docs/images/19-graphical-editor.png` | **v4** `图形化关联`：因子节点/ALL 组/条件叶/信号根 + 连线 + Inspector |
| `docs/images/20-graphical-editor-nested.png` | **v4** 图形化关联嵌套编辑态（ALL→ANY→NOT/未保存图谱同步） |
| `docs/images/21-ai-indicator-dialog.png` | **v4** `AI 自定义指标` 对话框：已添加列表/示例/描述/`AI 生成`/`本地演示生成（非 AI）`/未配置提示（本地演示已标注） |
| `docs/images/22-ai-indicator-preview.png` | **v4** 生成预览（名称/主图或副图/公式/警告；本地演示标注非真实 AI） |
| `docs/images/23-custom-indicator-chart.png` | **v4** 主图 AI 自定义 overlay（EMA9 示例）+ 自定义 RSI 副图（`AI 自定义` 图例 / `AI 指标 · 我的 RSI` header） |
| `docs/images/24-leverage-ticket.png` | **v4** OKX 实际杠杆/最大杠杆 UI：账户 `杠杆 3×`、下单票 `杠杆 3× · 最大 100×`、保证金按实际杠杆预估（实际以 OKX 为准） |
| `docs/images/25-symbol-browser-leverage.png` | **v4** 全部标的浏览器 `最大杠杆` 列（BTC 100×；OKX 公共目录） |
| `docs/images/26-ai-factor-dialog.png` | **v4.1** `AI 生成因子` 对话框（920×960）：描述/3 示例、生成结果 rationale+warnings+公式预览、公式因子表单；**mock 演示已标注** |
| `docs/images/27-ai-factor-formula-mode.png` | **v4.1** formula 因子编辑模式：`自定义公式（DSL）`、DSL 校验/说明、可手改后确定（mock 演示已标注） |
| `docs/images/28-ai-factor-graph.png` | **v4.1** 图形化关联中的 formula 因子 `动能差` 节点 + 信号引用 + Inspector（`自定义公式 · 来源：AI 生成`） |
| `docs/images/29-leverage-popup.png` | **v4.1** 点击下单票杠杆徽标 → `选择杠杆 · BTC/USDT` 弹层（当前/最大/来源、快捷倍数、自定义、cross 说明；演示 OKX snapshot UI） |
| `docs/images/30-leverage-popup-error.png` | **v4.1** 只读/无交易权限 Key：弹层内联红色权限错误、保留可重试（演示错误；**真实 set-leverage 未执行**） |
| `docs/images/31-factor-library.png` | **v4.2** 因子库 Tab（搜索/批量保存/3 条库条目/`自定义公式`+`AI 生成`+`已在当前方案`/添加到当前方案/编辑/删除）；**测试夹具截图** |
| `docs/images/32-graph-relation-popup.png` | **v4.2** 图形化关联多选 2 因子后右键 `设置因子关联`：6 比较 + AND/OR + 取消；Inspector 显示已选顺序；**测试夹具截图** |
| `docs/images/33-graph-relation-result.png` | **v4.2** 应用因子关联后的叶节点/连线/信号更新（`RSI(7) 上穿 布林 %B` → `多头入场` 3 条件）；**测试夹具截图** |
| `docs/images/34-backtest-range.png` | **v4.2** 回测报告头 `回测范围 [最近 7 天]`/`K线数量 [672 根]`/`默认`/预计区间；当前结果 672 根/实际 `区间`；顶栏 `倒放`；**真实 MainWindow 合成数据/Paper 夹具** |
| `docs/images/35-chart-replay.png` | **v4.2 时点** 倒放中 420/600 根：HUD `倒放中 · 回溯 420 / 600 根` + 控制条（当时为底部浮层；v5.2 已移头部）；**chart 测试夹具** |
| `docs/images/36-chart-replay-backtest.png` | **v4.2** 回测模式倒放 cutoff 547/600：仅显示已发生 B/S 标记 3/6，`已暂停 · 547 / 600 根 · 12-26 05:30`；退出恢复 6/6；**chart 测试夹具** |
| `docs/images/37-backtest-live-sync.png` | **v4.3** 回测模式 + OKX 实盘同步：顶栏 `回测模式 · OKX 实盘同步`、`回测数据源：OKX 实盘行情（同步实盘）[● 同步实盘]`、`数据源 OKX 实盘行情（同步实盘）`、无合成徽标（真实 OKX 公共行情夹具，200 根/15m、39 笔） |
| `docs/images/38-all-history.png` | **v4.3** 全部历史已加载：`全部历史 · 5000 根 · 起点 2026-11-04` badge（5000 根测试夹具；默认仍最新窗口） |
| `docs/images/39-all-history-loading.png` | **v4.3** 全部历史加载中：旧图保留 + 黄色 `全部历史加载中… 首次读取 OKX 全量历史可能需数分钟` badge（测试夹具） |
| `docs/images/40-all-history-replay.png` | **v4.3** 全部历史 + 倒放同屏：5000→4200、badge 保留、`倒放中 · 回溯 4200 / 5000 根` + 控制条（v4.3 时点截图：当时为浮层；v5.2 已移头部；测试夹具） |
| `docs/images/41-backtest-16000.png` | **v4.4** 回测 16000 根：`K线数量 16000 根`、回测数据源 OKX 实盘同步、报告 `区间 … · 16000 根`、真实 OKX 结果（4 标的/15m 16k 夹具；1536×864） |
| `docs/images/42-annualized-return.png` | **v4.6** 年化收益 + 多空分别盈利：12 张指标卡（新增 `年化收益 +2.07%`、`多仓盈利 +4,340.86`、`空仓盈利 +4,456.09` 及 sub 口径）；真实 OKX 9000×4h、BTC+XAU、58 笔、+8.7969%（1536×864） |
| `docs/images/43-community-indicators.png` | **v5.0** 社区指标库：23 条（16 Pine+7 JSON）/分类/搜索/代码预览/加入图表 |
| `docs/images/44-pine-supertrend.png` | **v5.0** Pine v6 SuperTrend ATR（显式 ATR bands/trend）主图叠加 |
| `docs/images/45-indicator-editor.png` | **v5.0** Pine / JSON 编辑器：模板/校验/导入/批量/加入图表 |
| `docs/images/46-factor-formula-editor.png` | **v5.1 重拍** 因子公式编辑页：QSplitter 分栏、字段两行、函数 6 列、SuperTrend 卡置顶、保存并添加为因子/更新当前因子 |
| `docs/images/47-factor-formula-library.png` | **v5.1 重拍** 因子公式库：卡片/载入/加入当前方案/复制/删除；独立于旧因子库 |
| `docs/images/48-factor-edit-link.png` | **v5.1** 因子编辑弹窗公式模式 ↔ 因子公式页联动：8 原始数据按钮/社区下拉/保存到公式库/在因子公式页中打开…→保存并添加为因子/更新当前因子（880×860） |

说明见 [docs/images/README.md](images/README.md)。截图由维护者在演示环境（Paper + Synthetic；11 交易所设置页为 dummy 凭证）截取，不含真实凭证/敏感信息；不构成投资建议，也不代表 OKX 私有交易/实盘已验收。若图片暂缺，以实际界面与代码为准。

---

**相关文档**：快速上手 [QUICKSTART.md](../QUICKSTART.md)；纯文本 [使用说明.txt](../使用说明.txt)；风险 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)；架构 [01-architecture.md](01-architecture.md)；模块/配置 [02-modules.md](02-modules.md)；因子详细操作 [06-add-factor.md](06-add-factor.md)；OKX [05-add-exchange.md](05-add-exchange.md)。

> **v5.1 最终数字（2026-12-26）**：pytest **515 passed / 92.41s**（lead clean 全量 92.41s；独立复核 95.87s）、native shell **T1–T20 788/788**（T1 63、T16 62、T18 98、T19 36、T20 35；T18 88→98、T20 35；T1–T19 基线 743+10=753）、chart **v7 165/165**（+旧 v6 90/153/130/197/206/100/QA14/17/static217）、studio **v5 225/225**（+旧 v4.2 316/316、v4.1 242/242、v4 413/413）、**47 图**（43–45 shell 22:39、46/47 studio 22:49）。

## 17. V5.2.1 优化计划实施 UI 补记（代码完成，未打包）

> 产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 旧签名产物/旧发布说明未改；**48 图不变**。

### 17.1 离线/陈旧状态

- K 线 payload 新增/透传 `offline`、`stale`、`cache_age_ms`、`last_ok_ms`；控制器离线缓存来源为 `okx_cache`。
- 图表徽标：`offline=true` → **“离线缓存”**；否则 `stale=true` → **“数据延迟”**。`last_ok_ms` 是 epoch 毫秒，按本地当前时间换算年龄；`cache_age_ms` 直接是年龄。
- 后端未给 `stale` 时，超过 `max(5000ms, 3×TF_MS)` 仍未更新也标“数据延迟”；旧 payload 缺字段按兼容逻辑处理。
- 离线/陈旧只影响看盘状态，不伪造账户/订单/持仓，不自动交易；下单与账户仍以 OKX 返回为准。

### 17.2 异步任务与退出

- `bridge.run_async` 的 Qt 信号不再 parent 到控件；owner 销毁通过 weakref + `destroyed` 立即取消回调并清理 pending。
- `pending_async_count()` 返回仍可能回调 UI 的任务数；`shutdown_async(timeout_ms)` 取消回调/清 pending，并可有限等待线程池；主窗口 shutdown 调用，避免关闭后回调已销毁控件。
- Pine 子进程 spawn 后立即登记；25ms `QTimer` 非阻塞握手，超时 12s→3s；失败 `terminate()`+`join()` 后回退线程池。

### 17.3 网络配置与指标

- `config/exchanges.json` → `adapters.okx.network_transport`：`enabled=true`、`route_mode="auto"`、`request_deadline_sec=1.8`、`route_race_timeout_sec=0.45`、`proxy_probe_budget_sec=0.45`、`proxy_refresh_sec=60`、`dns_cache_sec=300`、`force_ipv4=true`、`stale_get_retries=1`、`connect_parallel=true`、`time_sync_samples=3`、`time_sync_interval_sec=600`、`time_offset_threshold_ms=30000`、`ws_dynamic_subscriptions=true`、`rate_limit_enabled=true`。
- `health.network`：`route/source/direct/sample_count/p50_ms/p95_ms/last/transport/adapter/rate_limit`；transport 样本含 `dns_ms/connect_ms/tls_ms/ttfb_ms/total_ms`。
- 回退：`transport_optimizations:false` 或 `network_transport.enabled:false`；`route_mode:"legacy"`；显式 proxy URL 严格代理，只有 `auto` 才竞速。
- **真实网络未达标**：OKX `public/time` 5/5 均 1.8s 超时，P50 1807.913ms/P95 1815.945ms，HTTP code 全 null；`connect_ms≈1799.983ms`，DNS 8.763ms→`169.254.0.2`，TCP443 2002.24ms 超时；auto 仅 direct。**P50≤200/P95≤400 未达标**；先排查 TUN/VPN/路由/DNS，不能放大 deadline。loopback P50 0.298ms/P95 0.525ms。

### 17.4 绘制与清理

- Pine 绘图统一 `_fm`（QFontMetrics）缓存；表格几何按 drawing/theme 缓存，96 单元格 1.3831ms→0.0595ms（23.24×）。
- 删除只写不读的 `_drag_moved`、无效 try/finally/pass；提取 `_indicator_context_sig`；全局锁/告警/live maps 有界。

### 17.5 验证

- **官方 API 对照 / 区域域名**：`api_region=global|us|eea`；美国/澳大利亚 `us.okx.com` / `wsus.okx.com`（demo `wsuspap.okx.com`），欧盟 `eea.okx.com` / `wseea.okx.com`（demo `wseeapap.okx.com`），global 保持 `openapi.okx.com` / `ws.okx.com` / `wspap.okx.com`。显式端点覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持区域/端点/transport 覆盖。WS 8443 已下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求；Key 权限/IP/闲置删除由 OKX 账户侧管理。官方 6 组端点/443 规范化/覆盖/非法 region 测试通过，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：`align_api_clock(samples=3, force=True)` 按发送/接收中点估算偏移，多样本中位数 + MAD 抖动 + RTT；仅有效 `public/time` 样本才标记 synced，失败不冒充，后台失败保留旧偏移。`recv_window_ms` 硬上限 30000ms，时间戳继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量/窗口。新增 3 项测试、相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（1.2s deadline、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在服务器时钟响应前，非补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- pytest **669 passed / 109.58s（0 失败）**；network 112；缓存+回测 114；UI native 15；T14/T21/T23/T24/T25 125/125；T23/T24/T25 复核 60/60；区域/时钟改动前完整 T1–T26 915/915；改动后相关 T4/T15/T21/T23/T24/T25/T26 183/183，0 失败。真实下单/私有交易、set-leverage、安装/卸载仍未验收。

## 18. 策略工坊 v5.3 UI 补记（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

### 18.1 策略工坊与因子编辑器

- `G` / 底部「策略因子」打开**策略工坊**；顶部保留方案库、AI 优化、保存/回测，新增「策略实验室」入口与 Tab。
- 因子编辑器为数值参数显示 `最小/min`、`最大/max`、`步长/step`；勾选后写入 `factor.search_space`。非法范围/步长/候选过多在保存前拒绝；策略实验室共用 `native/strategy_search.py` 展开，避免两套校验。

### 18.2 策略实验室四标签

| 标签 | 操作/结果 |
|---|---|
| 参数寻优 | 选择目标函数、`max_trials`、训练占比、auto/grid/random、种子；后台执行，展示轻量 trials 与 best |
| 前向验证 | 训练集挑选候选，样本外只评估；固定展示训练集 top5；零基准 `robust=null` |
| 组合/多腿回测 | 添加当前/已保存方案、设置正 weight、去重；独立资金回测后汇总；导出 `tradingflow.strategy_portfolio.v1` JSON 绑定 payload/result SHA256 |
| 逐笔/订单流回放 | 载入事件 JSON/文件或 live 事件；后端 normalized events；播放/暂停/上一步/下一步/回到开头/游标/0.25–8× |

### 18.3 AI 自动对照寻优

- 本地 top 候选 → AI 对照提案 → 同 context 回测 → 多轮选择；全局 best 单调，history 记录 round/global best。
- context 锁定 symbols/timeframe/bars/source/range/risk；提案越界拒绝，回测 context 不一致拒绝。
- **不自动保存方案/结果、不下单**；`save_result` 默认 false。

### 18.4 回放与安全

- 真实事件不足返回 `REPLAY_INSUFFICIENT_REAL_EVENTS`，只有显式 `event_source=synthetic` 才合成；UI 不再用 sin 伪造价格。
- 仓位输入 ratio 明确转 `position_size_pct`；normalized events 与 fills 的 event_index 对齐；订单流溢出显式报错。
- 非回环 API 默认拒绝，远程需 `allow_remote=true` + Bearer；Pine capability token + seq 队列。

### 18.5 验证

- pytest **906 passed / 125.38s，0 失败**；策略 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150；性能无实质回退。截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），**48 图不变**。

## 19. TradingFlow V5.5 UI 补记（更名 / Logo / Pine / 绘图 / 多图 / 响应式；未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

### 19.1 更名与 Logo

- 产品/窗口/文档统一为 **TradingFlow**；包目录 `tradingflow/`，环境前缀 `TRADINGFLOW`，exe `TradingFlow.exe`，安装版数据目录 `%LOCALAPPDATA%\TradingFlow`。
- 新数据目录优先；旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 与 `%LOCALAPPDATA%\PolarisQuant` 仅兼容回退。
- 新 Logo 为黑底白色原创上升 K 线趋势（网格 + 5 根白 K + 上升箭头）；资源 `assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`。

### 19.2 Pine V5.5

- `pine_stdlib.py` 273 项：full 117 / partial 117 / unsupported 39；unsupported 明确报错。
- `pine_strategy.py` 支持 strategy entry/order/close/exit/cancel、下一 bar 撮合、佣金/滑点、pyramiding/default_qty、部分平仓、权益/交易/订单/指标/RiskManager。
- `request.security` 多 symbol/HTF/LTF/lookahead/gaps；动态 input、tuple/map、数组动态下标、函数 return。**不是 TradingView 全量 Pine**，边界见 `reports/v5.5/pine-compatibility.md`。

### 19.3 绘图工具

- 趋势/水平/矩形/椭圆/斐波那契/文本框/橡皮/删除/选择；拖拽/移动/缩放、Delete/Esc、双击文本。
- JSON 持久化；颜色/线宽/透明度/填充/线型；用户模板 + 4 内置模板；多品种 overlay（归一化/独立轴、图例开关、共享时间轴）；动态覆盖层不破坏底图缓存。

### 19.4 多图网格/多屏

- 1/2/4 图，独立 symbol/tf，时间/十字光标/指标同步，detach 跨屏窗口，隐藏格停止轮询；watchlist 默认宽度 220、范围 200–204。

### 19.5 响应式

- 覆盖 1366×768 / 1536×864 / 1920×1080 / 1180×720 与 DPR 1.0/1.25/1.5；watchlist 窄行省略、order 纵向滚动、dock/backtest/studio/lab/settings/risk 横纵滚动与固定 footer；修复缩放重叠/遮挡。

### 19.6 验证

- 第二轮源码解耦后全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；V5.5 功能阶段为 Pine 199、绘图/网格/生命周期 132、响应式 69，此前 T1–T26 915/915。

### 19.7 源码解耦（第二轮，2026-12-29）

> 本节为第二轮源码解耦后的最新口径；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP；**48 图不变**（本轮未重新截图/未启动可见桌面程序）。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **UI 行为与既有修复**：本轮按功能拆分源码，不改 UI 文案、objectName、signal、布局数值；除下述 `_open_overlay_dialog` 既有缺陷修复外，不改图表绘制/交互/回放/绘图、多图/多屏、响应式、设置/工坊/实验室/回测/下单面板行为。用户可见界面与交互口径与拆分前一致。
- **涉及的 UI 模块**：`native/chart.py→chart_math.py / chart_drawing_mixin.py`（chart_math：纯数值/格式化/时间/指标序列，无 Qt；chart_drawing_mixin：绘图/叠加 mixin，50 个方法）；`studio.py→studio_helpers/factor_edit_dialog/studio_cards`；`backtest_view.py→backtest_view_helpers/backtest_equity_curve/backtest_ai_dialogs`；`dialogs.py→dialog_common/settings_dialog`；`main_window.py→chart_toolbar/main_window_chrome/main_window_popouts`；`order_panel.py→leverage_popup/order_panel_helpers`；`studio_graph.py→studio_graph_widgets/studio_graph_helpers`；`strategy_lab.py→strategy_lab_panel/strategy_lab_helpers`；`ai_indicator_dialog.py→ai_indicator_helpers`；`dock_tabs.py→dock_strategy_page/dock_depth_page/dock_logs_page`。对话框/卡片/控件类经原模块回导，旧 import 不变。
- **兼容性**：`MainWindow`/`AppController`/`LiveEngine` 的 mixin 不改 public API；`strategy_lab` 末尾延迟注入 `AIAutoOptimizeDialog`；`okx`/`ai_studio` 的 monkeypatch 同步仅影响测试/内部调用，不改变 UI 行为。
- **验证**：compileall 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 293 项；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。界面/布局的最终视觉验收仍以既有 48 图与后续打包后走查为准；本轮未重新截图。
- **风险提示**：`chart.py` 仍约 8.8k 行（绘图已拆出 50 个方法；剩余绘制/渲染/交互/回放/Pine 绘制耦合度高）、`studio.py` 约 4.9k 行（状态机）；后续继续拆分需以黄金截图/行为测试为前提。`__module__` 变化与 monkeypatch 边界见 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md) §16.1。

- **附带修复（叠加对话框）**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。
