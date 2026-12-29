# 界面截图说明（docs/images）

本目录存放 TradingFlow · TradingFlow 交易终端（v1.0.0 原生版，**v5.0 界面**）的**真实运行截图**，用于 README、QUICKSTART 与 [04-ui-guide.md](../04-ui-guide.md)。截图由维护者在 Windows 10/11 原生桌面环境（PySide6 / Qt Widgets）中截取，展示 MT5 Light 白底终端；不包含真实 API 凭证、账户敏感信息或真实资金数据。

> 截图是**演示环境**（默认 Paper + Synthetic 合成行情 + 默认方案 `mean_reversion`）下的界面状态，不是收益承诺；`11-settings-exchange` 使用 dummy 凭证，`13-ai-analysis` / **`18-ai-optimize` / `21-ai-indicator-dialog` / `22-ai-indicator-preview` / `26-ai-factor-dialog` / `27-ai-factor-formula-mode`** 为 **mock/本地演示**文本（已标注非真实 AI 模型输出），**`24-leverage-ticket` 为 OKX 实际杠杆/最大杠杆 UI 展示（合成或只读预览；实际以 OKX 为准）**，**`29-leverage-popup` / `30-leverage-popup-error` 为合成 OKX snapshot/模拟权限错误的 UI 演示**。不代表 OKX 私有交易/实盘已验收；v4.1 已用用户/lead 自配真实模型验证部分 AI 路径（AI 自定义指标 SMC 结构区块、回测 AI 分析、formula 因子 `量价动量比`），输出质量因模型而异；AI 优化实模已实测通过。图表指标为本地公式演示，不构成投资建议。详见 [RISK_DISCLOSURE.md](../../RISK_DISCLOSURE.md)。

| 文件 | 画面 | 用于说明 |
|---|---|---|
| `01-terminal.png` | 原生主窗口总览（v3）：顶栏、左侧行情观察与 `全部标的 2,135`、类型徽标、中央 K 线 + MA/BOLL 指标与悬停 OHLC 图例、副图、右侧账户/下单、底部 Dock（330）与延迟角标 | 主界面；MT5 Light 白底、浅灰虚线网格、绿涨红跌、v3 图表指标 |
| `02-depth-chart.png` | 主图切换为**实时深度图**（K线/深度图切换 / `D`，v3） | 累计买卖深度曲线与来源标注（OKX 真实盘口 / Paper 模拟 / 回测合成） |
| `03-factor-studio.png` | **因子工坊**（方案库、因子定义、ALL/ANY 信号条件、JSON 源码） | 因子/方案编辑、动态参数、保存并回测 |
| `04-backtest-report.png` | **回测报告**（BacktestTab，v3）：指标卡、权益曲线、交易明细、头部 **`AI 分析`** 按钮 | 回测结果与风险指标查看、AI 分析入口 |
| `05-order-confirm.png` | **下单二次确认**弹窗（方向/手数/价格/预估名义/保证金/手续费/环境） | 开多/开空/平多/平空的强制确认流程 |
| `06-orderbook.png` | 底部**深度盘口**标签页（v3）：买卖档位 + 逐笔成交 + 来源标注 | 16 档盘口、逐笔与真实/模拟/合成标识 |
| `07-favorites.png` | **收藏管理**弹窗：分组增删改、星标、分组归属 | 自选收藏与分组筛选 |
| `08-backtest-mode.png` | **回测模式**（v3）：顶栏模式标识、下单区域禁用/提示、延迟角标 `回测 · 离线`、v3 新图表 | 回测与实盘的模式隔离（回测禁下单） |
| `09-settings.png` | **设置**弹窗（v3，8 页）：图表/交易/交易所 API/智能体 API/数据与路径/热键/风险提示/关于 | 配置与热键展示、数据路径、风控只读视图、新增 API 设置入口 |
| `10-symbol-browser.png` | **全部标的**浏览器：2,135 个 OKX 产品（永续 573 / 现货 1,260 / 交割 302），搜索、类型筛选、可交易/仅行情标识 | 全量目录发现、加入自选与查看 K 线 |
| `11-settings-exchange.png` | 设置 → **交易所 API**：Paper/OKX、demo/live、凭证掩码输入、测试连接、保存并应用 | 接入 OKX API（本机 `secrets.local.json` 私有文件保存；明文仅存本机、界面掩码、不回显；截图用 dummy 值） |
| `12-settings-ai.png` | 设置 → **智能体 API**：OpenAI 兼容 Base URL / Model / API Key / 超时 / 温度 | 配置回测 AI 分析所用模型接口 |
| `13-ai-analysis.png` | 回测报告 → **AI 回测分析报告**弹窗（演示用 mock 分析文本，已标注非真实模型输出） | AI 分析展示、复制/保存 Markdown、合成数据提示 |
| `14-popout-backtest.png` | **回测报告独立窗口**（1360×880）：完整指标卡、权益曲线、交易明细与 AI 分析入口 | 卡片独立窗口与回测大视图 |
| `15-indicators-settings.png` | **`指标设置`** 弹窗（约 620×640，可滚动）：主图 MA/EMA/BOLL、副图指标与参数、价格范围、恢复默认/取消/应用/应用并关闭 | 本地指标参数设置、价格范围切换（锁定初始区间 / 全部数据固定 / 可见范围） |
| `16-indicators-chart.png` | K 线图启用 **MACD 副图** + 指标图例（悬停 OHLC / MA；含 `未完成 · 形成中` 示例），副图 header 显示 `DIF/DEA/柱` | v3 本地指标、副图与悬停数值 |
| `17-hover-incomplete-ohlc.png` | **悬停未完成 K 线**：左上角无“收”字段，显示 `未完成 · 形成中` 徽标（含 OHLC 其余字段/涨跌/振幅/量） | 未完成最后一根不显示收盘价；回测/已完成 K 线正常显示“收” |
| `18-ai-optimize.png` | **`AI 优化方案` 提案**（v4，演示 mock 提案已标注）：摘要、变更表（对象/字段/原值→新值/理由）、警告、拟议方案概览；`应用到草稿`/`放弃` | AI 因子优化：只提案、不自动保存/回测；mock/本地演示非真实 AI |
| `19-graphical-editor.png` | **`图形化关联`**（v4）：因子/指标节点、信号根、`ALL` 组、条件叶 + 连线（蓝实线左因子/橙虚线右因子）+ Inspector | 图形化编辑因子/指标关联与条件树；第 4 个 Tab |
| `20-graphical-editor-nested.png` | **图形化关联嵌套编辑态**（v4）：`ALL → ANY → NOT`、嵌套条件、草稿未保存（`未保存` 状态）、图谱同步 | 嵌套 all/any/not 与 Inspector/拖拽编辑；保存仍走既有校验 |
| `21-ai-indicator-dialog.png` | **`AI 自定义指标` 对话框**（v4，约 720×720）：已添加列表（启用/删除）、示例描述、名称、`AI 生成`/`本地演示生成（非 AI）`、未配置 AI 指引；演示含本地演示 | 自然语言 → 安全 DSL → 预览/添加/启停删；本地演示标注非真实 AI |
| `22-ai-indicator-preview.png` | **生成预览**（v4）：名称/类型（主图叠加、副图）/来源、公式、warnings、`添加到图表`；**本地演示已标注非真实 AI 模型** | 预览与安全公式；本地演示/示例非 AI 输出 |
| `23-custom-indicator-chart.png` | **自定义指标图表**（v4）：主图 AI 自定义 overlay（EMA9 示例）+ 自定义 RSI 副图；`AI 自定义` 图例与 `AI 指标 · 我的 RSI` header、悬停数值 | 自定义 overlay/oscillator 绘制、图例/header；仅显示不参与策略 |
| `24-leverage-ticket.png` | **OKX 实际杠杆/最大杠杆 UI**（v4）：账户区 `杠杆 3×`、下单票 `杠杆 3× · 最大 100×`、保证金按实际杠杆预估（合成或只读预览；实际以 OKX 为准） | 账户实际杠杆/目录最大杠杆、保证金预估；Paper 5× |
| `25-symbol-browser-leverage.png` | **全部标的浏览器 `最大杠杆` 列**（v4）：如 BTC 100×；来源 OKX 公共目录 | `max_leverage` 公共数据；不是账户实际杠杆 |
| `26-ai-factor-dialog.png` | **`AI 生成因子` 对话框**（v4.1，920×960）：描述/3 示例、生成结果 rationale+warnings+公式预览、公式因子表单；**mock 演示（已标注非真实模型调用）** | AI 生成 formula 因子：只填表、不自动保存；可手改公式 |
| `27-ai-factor-formula-mode.png` | **formula 因子编辑模式**（v4.1，900×760）：`自定义公式（DSL）` 类型、公式 DSL 校验/说明、可手改后确定（mock 演示已标注） | `kind:"formula"` 字段、DSL 约束与本地校验 |
| `28-ai-factor-graph.png` | **formula 因子图形关联**（v4.1，1320×900）：`动能差`（`ai_momentum_diff`）节点 + 信号引用 `<= 0.08` + Inspector 显示 `自定义公式 · 来源：AI 生成` | formula 因子参与图形化关联/信号/回测；草稿未保存提示 |
| `29-leverage-popup.png` | **`选择杠杆` 弹层**（v4.1，全窗 1536×864）：当前/最大/来源、快捷倍数、自定义整数、`确定`/`取消`、cross 多空同时生效/Paper 5×/需交易权限说明（合成 OKX snapshot UI 演示） | 点击下单票杠杆徽标设置账户杠杆；成功即时更新/失败内联错误 |
| `30-leverage-popup-error.png` | **只读 Key 权限错误特写**（v4.1，800×688）：弹层内联红色“修改杠杆需要交易权限的 API Key…请到 设置→交易所 API 更换后重试”；弹层保留可重试（模拟/演示错误） | 失败不改 `leverage_map`、不假装成功；**真实 set-leverage 未执行** |
| `31-factor-library.png` | **因子库 Tab**（v4.2）：搜索/批量保存/3 条库条目（`lib_ema_trend`、`lib_rsi9`、`ai_momentum_diff` `自定义公式`+`AI 生成`+`已在当前方案`）/`添加到当前方案`/编辑/删除；**studio 测试夹具截图** | 本地因子库存储/入库/复用/删除；库与方案独立；AI 生成自动入库 |
| `32-graph-relation-popup.png` | **图形化关联多选 + `设置因子关联`**（v4.2）：多选 RSI(7)、布林 %B(20,2) 后右键悬浮窗——6 种比较 + AND/OR + 取消；Inspector 已选顺序；**studio 测试夹具截图** | 因子间比较/AND/OR 关联；A=先选、B=后选 |
| `33-graph-relation-result.png` | **因子关联结果**（v4.2）：`RSI(7) 上穿 布林 %B(20,2)` 叶/连线/`多头入场` 3 条件；未保存提示；**studio 测试夹具截图** | 关系→条件叶→信号/JSON/图形同步；不自动保存 |
| `34-backtest-range.png` | **回测范围**（v4.2，1536×864）：`回测范围 [最近 7 天]`、`K线数量 [672 根]`、`默认`、预计区间；当前结果 672 根/实际 `区间 12-19 19:00 → 12-26 19:15`；顶栏 `倒放`；**真实 MainWindow 合成数据/Paper 夹具** | 回测范围预设/根数/预计区间/结果实际区间 |
| `35-chart-replay.png` | **K 线倒放中**（v4.2，1000×620）：600→420 根、HUD `倒放中 · 回溯 420 / 600 根`、底部浮层（暂停/上一步/下一步/1×/2×/4×/退出倒放 + 状态时间）；**chart 测试夹具** | 倒放播放/浮层/切片指标/价格轴自适应 |
| `36-chart-replay-backtest.png` | **回测模式倒放 cutoff**（v4.2，1000×620）：547/600 根，仅显示已发生 B/S 标记 3/6，`已暂停 · 547 / 600 根 · 12-26 05:30`；退出恢复 6/6；**chart 测试夹具** | 回测标记按 cutoff 隐藏（不删除）/暂停单步/退出恢复 |
| `37-backtest-live-sync.png` | **回测同步实盘**（v4.3）：OKX 实盘同步徽标/数据源；真实 OKX 公共行情 200 根/15m、39 笔（未下单） | 回测同步实盘/数据源徽标 |
| `38-all-history.png` | **全部历史已加载**（v4.3）：`全部历史 · 5000 根 · 起点 2026-11-04` badge；5000 根测试夹具/Fake | 全部历史加载/切片 |
| `39-all-history-loading.png` | **全部历史加载中**（v4.3）：旧图保留 + 加载中 badge；chart 测试夹具 | 全部历史加载中状态 |
| `40-all-history-replay.png` | **全部历史 + 倒放**（v4.3）：5000→4200 根、HUD 回溯 4200/5000、底部浮层；chart 测试夹具 | 全部历史/倒放兼容 |
| `41-backtest-16000.png` | **回测 16000 根**（v4.4）：`K线数量 16000 根`、OKX 实盘同步、报告 `区间 … · 16000 根`；4 标的 16k 真实 OKX 夹具 | 回测上限 16000/真实 OKX |
| `42-annualized-return.png` | **年化收益与多空盈利**（v4.6）：12 张指标卡——年化 +2.07%、多仓 +4,340.86、空仓 +4,456.09；真实 OKX 9000×4h/BTC+XAU/58 笔 | 年化/多空/12 卡 |
| `43-community-indicators.png` | **社区指标库**（v5.0）：`自定义指标` 对话框 → 社区指标库 Tab；搜索 SuperTrend 2 条、23 条只读库、SuperTrend ATR 详情/Pine 代码、加入图表/复制代码 | 社区库 23 条/搜索分类/代码预览/source=community |
| `44-pine-supertrend.png` | **Pine v6 SuperTrend ATR**（v5.0）：社区/Pine 显式 ATR bands+trend 叠加主图（BTC 15m，图例 `自定义指标 SuperTrend ATR SuperTrend 48,998.6`） | Pine 子集/overlay/SuperTrend/warmup/静态颜色 |
| `45-indicator-editor.png` | **Pine / JSON 编辑器**（v5.0）：模板/校验/从文件导入/批量 JSON/加入图表；社区 SuperTrend 同款代码校验通过 | Pine/JSON 编辑/校验/导入/批量 |
| `46-factor-formula-editor.png` | **因子公式编辑页**（v5.1 重拍，170,706B/23:40:55/1536×864）：因子工坊第 6 Tab；QSplitter 分栏、名称/分类/说明两行、12 运算符卡（含 `>= <= == !=`）、函数 6 列、12 社区卡全可见、`保存并添加为因子`；比较公式 `(close > community(...)) * (close - open) / close * 100` + 真实 OKX 预览（最新 0.1901/区间 -3.1226~5.412/有效 291）、公式库 3 条 | 因子公式/比较/community()/预览/公式库/新按钮 |
| `47-factor-formula-library.png` | **因子公式库**（v5.1 重拍，172,401B/23:40:56/1536×864）：加入方案成功提示、预览保留、4 因子、3 条公式卡片（RSI/均线动能/SuperTrend 趋势偏离）、载入/加入当前方案/复制/删除；与旧因子库独立、与因子编辑联动 | 公式库/加入方案/与因子库独立 |
| `48-factor-edit-link.png` | **因子编辑联动**（v5.1，84,976B/23:40:59/880×860 原生弹窗）：添加/编辑因子弹窗公式模式（8 个 K 线原始数据按钮/24 项社区下拉/`保存到公式库`/`在因子公式页中打开…`/`从公式库载入…`/比较语义提示）↔公式页（`保存并添加为因子`/`更新当前因子`） | 因子编辑↔公式页联动/新按钮 |

## 截图约定

- 截图文件由维护者在最终构建后放入本目录；**不要**用占位图/设计稿替代真实截图。若某个文件暂时缺失，文档链接会失效，但不影响程序运行。
- 所有截图为 1:1 原始比例（1920×1080 或 1536×900 窗口；DPI 缩放可能使其像素尺寸不同）。
- 修改界面文案/配色后，请同步更新截图与本文说明；如截图与当前 `config/ui.json` 默认值不一致，以代码与默认配置为准。
- 截图中不应出现：真实 API Key/Secret/Passphrase、账户号、IP 白名单、聊天/工单内容、含密钥的终端回显、`secrets.local.json` 内容。
- **v2** 新增：`10-symbol-browser.png`（2,135 全部标的，含 558 可交易 / 仅行情）、`11-settings-exchange.png`、`12-settings-ai.png`、`13-ai-analysis.png`（mock 演示，已标注）、`14-popout-backtest.png`（1360×880）。
- **v3** 新增：`15-indicators-settings.png`、`16-indicators-chart.png`、`17-hover-incomplete-ohlc.png`；`01/02/04/06/08/09` 替换为 v3 新版（默认 MACD 副图 / 锁定初始区间 / 未完成无收 / `⚙ 指标` 等；v2 的浏览器/设置/AI/独立窗功能保留）。
- **v4** 新增：`18-ai-optimize.png`、`19-graphical-editor.png`、`20-graphical-editor-nested.png`、`21-ai-indicator-dialog.png`、`22-ai-indicator-preview.png`、`23-custom-indicator-chart.png`、`24-leverage-ticket.png`、`25-symbol-browser-leverage.png`。
- **v4.1** 新增：`26-ai-factor-dialog.png`、`27-ai-factor-formula-mode.png`、`28-ai-factor-graph.png`、`29-leverage-popup.png`、`30-leverage-popup-error.png`。
- **v4.2** 新增：`31-factor-library.png`、`32-graph-relation-popup.png`、`33-graph-relation-result.png`、`34-backtest-range.png`、`35-chart-replay.png`、`36-chart-replay-backtest.png`。
- **v4.3** 新增：`37-backtest-live-sync.png`（真实 OKX 公共行情夹具，未下单）、`38-all-history.png`、`39-all-history-loading.png`、`40-all-history-replay.png`（5000 根 Fake 测试夹具）。
- **v4.4** 新增：`41-backtest-16000.png`（真实 OKX 公共行情 16k 回测夹具）。
- **v4.6** 新增：`42-annualized-return.png`（真实 OKX 9000×4h、12 卡年化/多空）。
- **v5.1** 新增：**`48-factor-edit-link.png`**（因子编辑弹窗公式模式↔因子公式页联动）；**46/47 按 v5.1 新布局重拍**（QSplitter/字段两行/函数 6 列/SuperTrend 置顶/`保存并添加为因子`）；43–45 保持；**共 48 张**（01–48）。`docs/CUSTOM_INDICATORS_GUIDE.md` 更新 v5.1（`ta.supertrend`/元组/公式比较/联动）。
- **v5.0** 新增：`43-community-indicators.png`、`44-pine-supertrend.png`、`45-indicator-editor.png`、`46-factor-formula-editor.png`、`47-factor-formula-library.png`。共 **48 张**（01–48）；`01–36` 保持 v4.2；`37–40` v4.3；`41` v4.4；`42` v4.6；`43–47` v5.0；`48` v5.1（46/47 v5.1 重拍）。31–33/35–36/38–40 为测试夹具截图，34 为真实 MainWindow 合成/Paper 夹具，37 为真实 OKX 公共行情夹具。

## 自行复现截图

1. 源码运行：`cd E:\Workcore\polaris-quant` → `.venv\Scripts\python.exe main.py`（默认数据目录 `var/`，默认 Paper + Synthetic）；或用绿色版 `TradingFlow.exe`（数据目录 `<app>\data`）。
2. 首次启动等待 seed 回测完成（底部“回测报告”出现指标/权益曲线，或“运行日志”显示 seed 回测完成）。
3. 按 [04-ui-guide.md](../04-ui-guide.md) 操作到对应画面；用 Windows 截图工具/`Win+Shift+S` 截取窗口。
4. 保存为本目录上述文件名（PNG，建议保留完整窗口与关键信息，注意脱敏）。

> 截图仅供界面说明，不构成投资建议；实际界面可能因版本、窗口大小、`ui.json` 配色/布局与数据源不同而略有差异。
