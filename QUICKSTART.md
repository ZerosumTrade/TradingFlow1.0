# TradingFlow 快速上手（最终用户版）

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 速览见 §46（含第二轮源码解耦 §46.1）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；v5.3 速览见 §45。

> 版本 1.0.0（**原生改版重建**）· Windows 10/11 x64 · PySide6 原生窗口（不依赖浏览器）
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**，**不打包、不运行程序，最终打包等待指令**。`release/` 旧签名产物与旧发布说明未动；下文旧“最终重建/已发布”为历史基线，不代表本轮已打包。本轮要点见 §44。
> 本软件仅供量化研究与学习，**不构成投资建议**。开始前请至少浏览 [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md) 的“最重要的五句话”。  
> 本版本默认使用 **Paper 模拟交易所 + Synthetic 合成行情**，不涉及真实资金；**OKX 公共只读行情已实测**（2,135 个产品目录、SPOT/SWAP/FUTURES 行情），但 **OKX 真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易未验收**；AI 真实模型仅部分路径已验证（AI 自定义指标/回测分析/formula 因子；AI 优化实模已实测通过；输出质量因模型而异）；**真实 set-leverage 未执行**；安装/卸载在本环境 HKCU 受限**未完成验收**。
>
> **v2 新增**：`全部标的 2,135` 浏览器（仅 558 个 USDT 线性永续可交易，其余仅行情）；设置→**交易所 API** / **智能体 API**；回测报告 **AI 分析**；7px 分隔条 + **独立窗口**；右下角 **API 延迟角标**。详见 §14。
>
> **v3 图表**：默认**锁定初始区间价格范围**（平移/时间缩放不改 K 线高度）；左上角**悬停 OHLC 图例**（未完成 K 线不显示收盘价，标 `未完成 · 形成中`）；**本地指标** MA/EMA/BOLL + 副图 MACD（默认）/RSI/KDJ/ATR，右上角 **`⚙ 指标`** 设置。详见 §15。
>
> **v3.1 OKX 持仓模式**：自动识别 `net_mode`（单向）与 **`long_short_mode`（双向持仓）**（`okx.pos_mode="auto"`，以账户 `posMode` 为准，**无需去 OKX 改设置**）；long_short 每单 `posSide`、不送 `reduceOnly`；可同时持多/空两腿、按腿平仓、gross 风控、策略/止损按腿独立、不自动平另一腿。详见 §16 与 [05 §3.8](docs/05-add-exchange.md#38-okx-双向持仓long_short_mode与对冲两腿v31)。
>
> **v3.2 / v3.2b 网络代理与低延迟**：`okx.proxy` 默认 **`"auto"`**（显式 → 环境变量 → Windows 系统代理 → 本机 HTTP 代理端口 CONNECT 探测 → 直连；无代理自动直连；`direct`/`off` 强制直连；**不支持 SOCKS5**）；**线程安全共享 HTTP/1.1 连接池**（借出/归还；最多 8 条/目标；40s 空闲重建；`connect` 后 warmup 5；GET 断连重试 1 次，**POST 不自动重试**）；真实并发只读 **12/12**、首轮最大 448.1ms、稳态 <500ms；真实 live 只读实测稳态 **<500ms**（`get_balance` 均值 244.6ms、`get_ticker` 212.9ms；首次建连 0.6–0.7s 正常）。详见 §17。

> **v4 AI 工作室 / 杠杆同步**：因子工坊 **AI 优化**（提案/diff/`应用到草稿`，不自动保存/回测）；**图形化关联**第 4 Tab（拖因子/条件、ALL/ANY/NOT、Inspector）；`⚙ 指标`→`指标设置`→`✨ AI 自定义指标…`（自然语言 4–500 字 → 安全公式 DSL 本地计算 → 预览/添加/启停删/`ui.chart.custom_indicators`）；**OKX 账户实际杠杆**（`leverage_map`，按方向用于保证金/风控/策略手数；`最大杠杆` 目录列；真实只读 3×；Paper 仍 5×）。未配置 AI 时用显著标注的**本地演示/本地示例（非 AI）**。详见 §18–§20。
>
> **v4.1 增量**：**AI 生成自定义因子**（`因子定义` → `✨ AI 生成因子`；`＋ 添加因子`/编辑因子也有 AI 区；`kind:"formula"` 安全 DSL 本地计算，参与信号/回测/图形关联；`AI 生成`/`本地演示` 徽标；不自动保存）；**杠杆悬浮选择**（点下单票 `杠杆 3× · 最大 100×` → `选择杠杆` 弹层：快捷倍数/自定义整数 → `POST /account/set-leverage`；cross 多空同时生效；成功即时刷新，只读 Key 内联报错；Paper 固定 5×；**真实 set-leverage 未执行**）。**真实 AI 模型已验证部分路径**（用户自配模型生成 AI 自定义指标 SMC 结构区块/回测分析；lead 自配服务生成 formula 因子 `量价动量比` 并通过引擎校验/计算）；真实下单未验收。详见 §21、§22。
>
> **v4.2 增量**：**本地因子库**（因子工坊第 5 Tab `因子库`；`<data>/factor_library/factors.json`；AI 生成因子自动入库；500 条/单条≤4096B/原子写/损坏备份；搜索、批量保存、添加到当前方案、编辑、删除；库与方案独立）；**图形化关联多选右键**（多选因子 → 右键 `设置因子关联`：6 比较 + AND/OR，追加到当前信号根）；**回测范围**（`回测范围` 预设 + `K线数量` 50–16000 + `默认` + 预计区间；结果 `区间` 显示实际范围）；**K 线倒放**（toolbar `倒放`：600ms/根·1×、0.5/1/2/4×、最少 12 根；暂停/继续/单步/退出 + 回放控制条（v5.2 头部化）；只读显示不改数据/回测/下单；回测标记按 cutoff 隐藏、退出恢复）。真实 AI 优化已实测通过；真实 live 武装/解除武装已实测（只读 Key，**未下真单**）。详见 §23–§26。

> **v4.3 增量**：**回测同步实盘 OKX**（内置数据源 `okx`「OKX 实盘行情（同步实盘）」；`live.adapter=okx` 时回测/回测图默认自动用 OKX 公共行情；显式 `backtest.json.source` 可 `synthetic`/`okx`/`auto`；回测引擎已收盘 K 线、图表含未收盘；`回测数据源` label + `● 同步实盘` 徽标；旧 synthetic 历史仍标合成）；**K 线全部历史**（toolbar `全部历史` → `bridge.klines(sym,tf,"all")`；OKX 分页上限 **300,000 根**；15m 全量实测 **246,456 根**（2019-12-16T06:00Z→2026-12-26 11:45Z，最新未收盘）、1d 2552 根；普通上限 2000→300000；badge 加载中/`全部历史 · N 根 · 起点`；加载中保留旧图/暂停 live；900s；切标的/周期/模式/深度图退出；与倒放/AI 指标/回测标记同用；首次可能数分钟）。真实 OKX 公共行情已实测（未下真实订单）。详见 §27、§28。
> **v4.4 增量**：**回测范围上限 1,000 → 16,000 根**（`K线数量` 50–16000 根、步进 100；`回测范围` 增 `最近 90/180/365 天` + `16000 根（最大）`；`16000` 匹配最大预设、`16001` UI clamp 16000、后端 `16001` → `INVALID_ARGUMENT`；controller 50–16000、engine 10–16000；报告 `区间 … · 16000 根`）；**16k 拉取加速**（并行阈值 20k→8k；16000 根 15m 8 窗×约 2000 根/约 161 次 history 请求；4h/1d 串行）；**真实 16k 4 标的回测**（`mean_reversion`、15m 16000 根、BTC/ETH/SOL/ADA、真实 OKX、184.5s、330 笔、ret -5.2851%、warnings 13）；首次约 3 分钟；1m/5m 较慢；1d 约 2552 根按可用；非 OKX 合成也支持；**不是图表全部历史（300k）/ `backtest_chart_bars` 1500**；避免并发大回测/全量拉取（共享限速，并发可 50011）。详见 §29。

> **v4.5 增量（性能优化，41 图不变）**：Profile：旧 16k 回测 **84% 是逐条同步日志 I/O**；本轮 **①StructuredLogger 64KB 缓冲**（≥64 条/0.5s/ERROR flush；轮转/格式不变）→ 引擎同数据 **124.5s→14.9s（8.3×）**；**②回测行情缓存**（TTL 300s、最多 32 条、按 source/symbol/tf/bars；`backtest.history_cache_ttl_sec` 可调/0 关闭）→ 真实 16k×4 用户新方案 **首跑 88.5s、再次 20.7s（约 8×；无网络）**，174 笔/-3.0553%。**GPU 未启用/未验收**（RTX 2060 6GB 但无 CUDA/nvcc/CuPy/PyTorch；PyOpenCL 未成；数学仅小头；未引入 GPU 运行时）。详见 §30。

> **v4.6 增量（回测输出增强；新增 42 图）**：**年化收益**（几何 365 天/年；<1 天不年化/—；旧结果回退）；**多仓/空仓分别盈利**（`long_profit`/`short_profit`、胜率；**空仓=空头持仓 short，不是无持仓**；合计=net_profit）；报告 **8→12 张指标卡**（新增 年化收益/多仓盈利/空仓盈利；多仓 sub `多单 28 笔 · 胜率 53.57%`、空仓 sub `空头持仓 30 笔 · 胜率 53.33%`）；年化同步报告/AI prompt/导出/Toast/侧栏；真实示例 9000×4h、BTC+XAU、OKX、58 笔、+8.7969%、年化 +2.07%、period 1499.8333 天、多仓 +4,340.86/空仓 +4,456.09；截图 **42**；pytest 400 passed；41→42 图。详见 §31。

> **v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）**：① Pine 字符上限解除/结构放宽/15s；② 回测页整页 Y 轴滚动/小窗（1071×367、独立窗最小 640×360、极窄横滚兜底）；③ 风控设置中心可编辑（22 项=17 滑块+17 数值输入+3 开关+2 枚举下拉；OKX 30 次/秒依据、本地每秒 1–30/推荐 24/硬顶 30；热更新/锁定/409）；④ 独立窗口自动最小化/关闭恢复默认（258/334、330/380、dock 34px）；⑤ 回放控制条头部化+指标即时演算+300 根预热；⑥ 回测权益曲线多空开平点+上方多空持仓事件带（▲▼◆/hover 事件行；T22 10/10）；⑦ **完整 Pine v6 + K 线绘图对象**（`pine_full.py`：UDT/数组/用户函数/循环/switch/`label`·`box`·`line`·`table`·`plotshape`·`bgcolor`；`pine_drawings.py` 原生渲染；旧子集仍走旧解释器）；**SMC Marks 已校验通过（0 错误）、可加入图表并绘制**（31,085 B/570 行；420 bars 0.59s；inputs 53、formulas=[]）；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（+`test_pine_full` 29）；**T23 23/23、T24 19/19、T25 18、T26 12/12、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；T22 10、T21 32、T18 104、T11 44、chart 165、studio 381、**48 图不变**；已最终重建（2026-12-27 第 2 次）；详见 §39 与指南 §2。
>
> **v5.1 增量（Pine/公式 DSL 增强 + 因子编辑联动；新增 48 图）**：**`[st, dir] = ta.supertrend(factor, atrPeriod)`** 官方写法 + 元组解构（v5.1；`direction` -1=上升/+1=下降；warmup `atrPeriod-1` 根 na；`st` 与社区 `supertrend_atr` 逐值一致；`factor` 在前、`atrPeriod` 在后）；**公式 DSL 单个比较** `> >= < <= == !=`→1.0/0.0（None 传播；禁逻辑/链式/三元）；因子公式页布局（分栏可拖、名称/分类/说明拆行、函数 6 列、SuperTrend 卡置顶）；pytest 515 passed / 92.41s、T1–T20 788、chart v7 165、studio v5.1 381/381、**48 图**（46/47 重拍 + 48）；详见指南 v5.1。

> **配套阅读（v5.1）**：[因子 + 自定义指标 10 分钟快速指引](docs/FACTOR_CUSTOM_INDICATOR_QUICKSTART.md) · [完整编写规范](docs/CUSTOM_INDICATORS_GUIDE.md) · [更新日志 v1→v5.1](CHANGELOG.md) · [发行签名说明](docs/RELEASE_SIGNATURE.md)
>
> **v5.0 增量（自定义指标大版本；新增 43–47 图）**：**Pine Script v6 子集** + **JSON 指标** + **社区指标库 23 条**（SuperTrend/ADX-DMI/Ichimoku/PSAR/Keltner/Donchian/TTM/VWAP/StochRSI/TRIX/Aroon/ElderRay/QQE + 7 公式）+ **AI 生成 Pine/JSON**；**内置指标 43 个**、图表副图新增 CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO；**因子公式编辑页**（因子工坊第 6 Tab `因子公式`：原始数据/函数/社区卡片、校验、预览、保存/载入/加入方案）与 **因子公式库** `data/factor_library/formulas.json`（独立于 factors.json；`FactorEditDialog` 快捷载入）；**`community("id","output"?,args...)`** 因子调用社区指标；**历史 K 线本地缓存 + 时间戳增量同步**（`<data>/klines_cache/…`；TTL 30s/增量 gap+2；v5 回测 <30s 目标以最终实测为准）。完整规范见新文件 **[docs/CUSTOM_INDICATORS_GUIDE.md](docs/CUSTOM_INDICATORS_GUIDE.md)**；测试/截图见 §34。详见 §32–§34。

## 1. 选择你的版本

| 文件 | 适合 | 数据目录 |
|---|---|---|
| `TradingFlow-1.0.0-win64-portable.zip`（绿色版，推荐） | 解压即用、不写注册表、可放 U 盘；无需 Python | 解压目录下 `TradingFlow-portable\data\` |
| `TradingFlow-Setup-1.0.0-win64.exe`（安装包） | 开始菜单/桌面快捷方式、卸载入口；**请先在测试机验证** | `%LOCALAPPDATA%\TradingFlow`（默认） |
| `TradingFlow-1.0.0-source.zip`（源码包） | 维护/二次开发/重建（需自备 Python 3.9+；见 §13） | 解压后工程目录的 `var\`（默认） |

两者功能一致。**不要**把绿色版的 `.portable` 标记文件复制到安装版目录，也不要把安装版装到绿色版目录中混用。**不要从非可信渠道下载**；请核对 `release\SHA256SUMS.txt` 与 `release\RELEASE_NOTES-1.0.0.md` 提供的 SHA256。

> 当前构建未经受信任 CA 商业代码签名；**v5.1 发行整理起为 TakyTokoya Release Signing 自签名**（自签名不等于受信任 CA 签名，SmartScreen/未知发布者提示可能仍出现；详见 [CHANGELOG.md](CHANGELOG.md)“发行标识与签名”、[docs/RELEASE_SIGNATURE.md](docs/RELEASE_SIGNATURE.md)）。请确认来源与校验和后再决定是否运行；不要关闭安全软件来运行来源不明的文件。

## 2. 绿色版：解压即用（原生窗口）

1. 把 zip 解压到你有写权限的短路径（建议 `D:\TradingFlow-portable`；避免 `Program Files` 等受保护目录）。解压后应看到 `TradingFlow.exe`、`_internal\`、`docs\`、`examples\`、`config_template\`、`logs\`、`assets\`、`README.md`、`QUICKSTART.md`、`使用说明.txt`、`RISK_DISCLOSURE.md`、`LICENSE.txt`、`.portable`。
2. **双击 `TradingFlow.exe`**。首次启动会在 `TradingFlow-portable\data\` 创建配置/日志/回测结果，并**直接弹出原生桌面窗口**（MT5 Light 白色终端）。
   - **不再自动打开浏览器**，不依赖 Chrome/Edge；窗口运行期间**不监听 8765**。不要按旧教程去浏览器输入 `http://127.0.0.1:8765`。
   - 若没看到窗口，先看 `data\logs\fatal.log` 与 `data\logs\system-*.jsonl` / `errors-*.jsonl`（见 §12）。
3. 首次启动会自动复制配置模板并跑一次当前方案的**种子回测**（默认 `mean_reversion` 布林回归、15m、合成数据演示）。首次打开“回测报告”可能需要等几秒（或点“运行回测”重跑）。演示数据不代表真实收益。
4. 关闭：直接关闭原生窗口（或 设置 → 退出程序）。退出会停止引擎与后台线程；**退出不会自动平掉 OKX 上的持仓/挂单**。可在关闭后到任务管理器确认 `TradingFlow.exe` 已结束。
5. **移动/备份**：整个 `TradingFlow-portable` 目录（含 `data\`）可整体复制迁移。升级时替换程序文件但保留 `data\`；不要覆盖/删除 `data\`，除非已备份。

> **`--no-open` / `--api` 是什么？** 它们是**无界面自动化 API 模式**（仅供测试/脚本/外部集成，不弹窗口、不提供产品 UI）。正常使用请直接双击 exe / 运行 `main.py`，不要加这两个参数。

## 3. 安装版：安装向导（先在测试机验证）

1. 双击 `TradingFlow-Setup-1.0.0-win64.exe`。安装向导为每用户安装（`PrivilegesRequired=lowest`，无需管理员）；可自定义安装路径，默认在 `%LOCALAPPDATA%\Programs\TradingFlow`。
2. 阅读并接受许可/风险提示；可勾选“创建桌面快捷方式”（默认勾选），完成安装；最后可勾选立即启动。开始菜单中会有 `TradingFlow`、`使用说明`、`风险提示`、`卸载 TradingFlow`。
3. 启动后与绿色版相同：**原生窗口**、默认 Paper + 合成行情；数据目录为 `%LOCALAPPDATA%\TradingFlow`（不是安装目录），首次启动创建。
4. 卸载：Windows 设置 → 应用 → 卸载，或开始菜单“卸载 TradingFlow”。**卸载默认不删除 `%LOCALAPPDATA%\TradingFlow` 用户数据**（配置/方案/回测/日志）；如需彻底清理请先备份后手动删除该目录。
5. 升级：运行新版本安装包覆盖安装到同一目录即可；用户数据目录保留。若使用自定义安装目录，升级时注意选择同一目录。

> **安装/卸载验收未完成**：本环境 HKCU 权限受限，Inno 安装/卸载流程无法在本机完成“静默安装→运行→卸载→数据保留”的验收。安装包是否可用请以你的测试机/虚拟机验证为准；绿色版解压即用，是当前更可靠的交付形态。详见 [docs/07-packaging.md](docs/07-packaging.md) §9/§11。

## 4. 第一次进入原生窗口

默认是 **实盘模式** 下的 **Paper 模拟盘**（顶栏环境标识为 `PAPER` 模拟盘；实盘总开关默认“未武装”）。这不是真实资金账户。

你会看到：

- **顶栏**：品牌（TRADINGFLOW 量化终端）、模式切换（实盘模式 / 回测模式）、环境胶囊（PAPER 模拟盘 / OKX 模拟盘 / OKX 实盘 / 回测模式 · 合成研究）+ 连接点 + 时钟、`自动交易` 开关、`实盘总开关`、`面板 ▾`、设置、帮助。
- **主图工具条**：当前标的/类型/来源徽标（非交易品种另有 `仅行情`）、周期、K线/深度图、MA / 成交量 / 网格、重置视图、`⧉` 图表独立窗口、刷新状态；最右 **`⚙ 指标`**（紧凑模式显示“指标”）。
- **左侧「行情观察」**：默认 6 个核心永续（BTC/ETH/SOL/XRP/DOGE/ADA-USDT-SWAP）+ **`全部标的 2,135`** 按钮（搜索/类型筛选/激活，见 §14）、最新价/涨跌幅与 sparkline；搜索当前自选、筛选（全部标的 / ★ 收藏 / 分组）、星标与「管理收藏」、`⧉` 独立窗口。
- **中间主图**：白底 + 浅灰虚线网格、绿涨红跌 K 线；MA（默认 5/10/20）/ EMA / BOLL 叠加、成交量副图 + **副图 MACD（默认）/ RSI / KDJ / ATR**、最新价线、十字光标/价轴/时轴、**左上角悬停 OHLC 图例**、回测标记；上方周期与叠加开关、K线/深度图切换；V5.5 支持「量叠」与顶栏数据层折叠。
- **右侧**：账户（权益/余额/可用/浮盈/保证金/杠杆）、**下单票**（手数、市价/限价、限价、预估名义/保证金/手续费、`买入开多`、`卖出开空`、`平多`、`平空`）、`持仓` / `委托` 标签（含撤单）。
- **底部 Dock**：`策略因子` / `回测报告` / `深度盘口` / `运行日志`（右上角“收起/展开”；默认高 330，回测报告自动 380；各卡 `⧉ 独立窗口`）。
- **底部状态栏最右**：API 延迟角标（OKX `API 延迟 X ms` / Paper `本地模拟 · X ms` / 回测 `回测 · 离线`）。
- **因子工坊**（`G`）、**收藏管理**、**设置**（`S`，**8 页**）、**帮助与快捷键**（`F1`）为原生对话框。

建议第一次这样做（全程 Paper，不涉及真实资金）：

1. 看底部「回测报告」（种子回测）与「策略因子」，理解当前方案与回测结果只是合成演示。
2. 左侧切换标的（或 `全部标的 2,135` → 搜索/筛选 → 双击/`查看 K 线` 激活并加入自选）；绘图区滚轮缩放时间、`Shift`+滚轮调蜡烛宽度、**右侧价格轴上滚轮调 K 线高度**、左键拖拽、双击或 `R` 重置；按 `D` 看深度图并看清来源标注（OKX/Paper/回测）。
   - 悬停 K 线看左上角 OHLC 图例（未完成 K 线不显示收盘价，标 `未完成 · 形成中`）；点右上角 `⚙ 指标` 试开 EMA/BOLL、切副图 RSI/KDJ/ATR、换 `价格范围`（默认 锁定初始区间），点 `应用` 即时重绘。
3. 打开「因子工坊」(`G`) 看方案/因子/条件，再试“运行回测”。
4. 在 Paper 下练习：点「实盘总开关」→ 输入短语（默认 `ARM LIVE TRADING`，以弹窗显示为准）→ 最小手数 `买入开多` → 二次确认 → 持仓 → `平多` → 限价挂单/撤单 → 关闭总开关。**这是模拟资金，但仍请按真实流程练习。**
5. 拖 7px 分隔条调左/右/下尺寸；点卡片/自选/下单/图表的 `⧉` 试独立窗口（关闭自动归位）；看右下角 API 延迟角标（Paper 为本地模拟延迟）。
6. 想试用 AI：`S` → 设置→智能体 API 填写自己的 OpenAI 兼容 Base URL/Model/API Key → 保存 → 回测报告点 `AI 分析` / 指标设置 `AI 自定义指标` / 因子工坊 `AI 优化`、`AI 生成因子`（未配置会指引，不发请求；真实模型已验证部分路径，输出质量因模型而异，需复核）。
7. **不要**在不理解的情况下开启自动交易；默认关闭，开启需 live + armed 并再次确认；启动/切换策略后首轮只观察、不发单；自动策略仅在新收盘 bar 触发。

**默认热键**（`config\ui.json` 的 `hotkeys`；可在设置中只读查看，改热键需编辑 JSON 后重启）：

| 键 | 功能 |
|---|---|
| `R` | 重置图表视图（恢复缩放、K 线高度、平移与 Y 偏移，回到最新） |
| `F5` | 刷新数据（快照、K 线、当前 dock 页、自选缩略图） |
| `G` | 打开因子工坊 |
| `D` | 切换 K线 / 深度图 |
| `S` | 打开设置 |
| `F1` | 打开帮助与快捷键 |
| `F2` | 将K线工作区临时提升到独立无边框全屏窗口（主窗口不全屏）（`ui.hotkeys.toggle_fullscreen`） |
| `←` / `→` | 工作区全屏模式下移动 K 线时间轴（长按每 120ms 一根；非全屏不响应） |

> 热键仅在主窗口且焦点不在输入框时生效；模态对话框打开期间不触发。下单/撤单/总开关没有热键（防止误触）。

详细界面说明见 [docs/04-ui-guide.md](docs/04-ui-guide.md)。

## 5. 看盘：连续缩放、XY 平移与深度图

- **普通滚轮**（鼠标在绘图区内）：连续无级缩放**时间跨度**（指数连续、无档位/步进/吸附；以鼠标位置为锚点）。视图越拉越远/越近都平滑连续。若鼠标位于**右侧价格轴**上，普通滚轮改为调 K 线高度（见下）。
- **`Shift` + 滚轮**：连续无级调整**蜡烛实体宽度**（约 10%–98%），不改时间跨度与偏移；在价格轴上也是这个行为（优先于 Y 轴缩放）。
- **鼠标在右侧价格轴上滚轮**：连续无级调整 **K 线高度（Y 轴价格比例 `price_zoom`）**——把鼠标移到最右侧价格刻度/空白列（不含顶部图例带、底部时间轴和绘图区）滚动：**向上滚拉高 K 线，向下滚压矮**（约 0.10–4.0 倍，HUD 显示“K线高度连续缩放 · xx%”）；以鼠标所在价格位置为锚点，**不影响**时间缩放、蜡烛宽度与拖拽偏移。
- **左键拖拽**：**同时**平移时间（X）与价格（Y）——上下拖动价格图可查看不同价格区间；左右拖动回看历史。Y 偏移只作用于当前视图，不改变数据。**默认 `price_range_mode=locked`（锁定初始区间）**：按打开/重置时默认可见窗口的 high/low + 8% padding 锁定；横向拖拽 / 时间滚轮缩放不改 Y 比例，同一根 K 线高度不变；新数据只扩展不收缩（`all` 全部数据固定 / `visible` 旧行为可在 `⚙ 指标`→价格范围切换）。
- **双击主图**，或按 `R`（或主图重置按钮）：恢复默认缩放、蜡烛宽度与 **K 线高度（`price_zoom=1.0`）**、回到最新行情、清除 Y 偏移。顶部会短暂提示“视图已重置 · 回到最新”。切换标的/周期/运行模式也会重置视图（含 K 线高度）。
- **十字光标 / 悬停 OHLC**：鼠标移到 K 线时显示价格/时间标尺，左上角图例随该 bar 显示 时间 / 开高低收 / 涨跌 / 振幅 / 成交量 / 指标值；离开回到最新。**未完成 K 线不显示“收”**，改显示 `未完成 · 形成中`（live 且 `bar.time+周期>当前` 或 `confirm=0`）；回测 K 线全部完成、正常显示收盘价。
- **指标**：主图 MA（默认开 5/10/20）、EMA（默认关 12/26）、BOLL（默认关 20×2.0）；副图默认 MACD(12,26,9)，可切 RSI(14)/KDJ(9,3,3)/ATR(14)/无；数值随悬停更新、数据不足显示 `—`。全部**本地计算**（OKX 只给 OHLCV，不请求第三方指标接口）；点右上角 **`⚙ 指标`** → `指标设置`（约 620×640，可滚动）修改；`应用` 保存 `ui.chart` 并即时重绘。**这些图表指标不参与策略/回测**。
- **周期**：`1m / 5m / 15m / 1h / 4h / 1d`；切换后按 `ui.chart.history_bars`（默认 420 根）加载，回测/标记随周期匹配。
- **K线 / 深度图**：工具条按钮或 `D`。
  - 深度图显示**当前盘口累计买卖深度**（价格/数量轴、买卖色、档位可配 50、约 800ms 刷新）。来源在图中标注：`实时盘口`（OKX 真实盘口）、`模拟盘口（Paper）`、`回测合成盘口`。
  - 底部「深度盘口」：默认 16 档买卖盘 + 最近 30 笔逐笔（最新在上），来源徽标：`OKX 实时盘口` / `模拟盘口 · 重建` / `回测合成盘口`。
- **没有足迹/热力**：本版本无历史 L2 热力图、逐笔足迹或订单流重建；不要拿 Paper/回测盘口推断真实流动性。OKX 公共只读盘口已实测；真实 live 只读已实测（v3.2，未下单）；真实下单未验收。

## 6. 下单、二次确认与安全闸门（Paper 先练）

1. **武装（开仓前提）**：点顶栏「实盘总开关」→ 弹窗展示适配器/环境/权益/方案/限额/最大回撤 → 输入确认短语（默认 `ARM LIVE TRADING`，区分大小写与空格）→ “确认开启实盘总开关”。环境徽标变为“已武装”。关闭总开关会同时关闭自动交易。
2. **手动下单**：右侧下单票选合约、手数、`市价`/`限价`（限价要填价格，且偏离标记价须在风控上限内，默认 1.5%）；点 `买入开多` / `卖出开空` → **强制二次确认**弹窗（方向、手数、委托价格、参考价、预估名义/保证金/手续费、杠杆、交易环境；真实资金为红色警告）→ “确认提交”。提交后仍由后端校验实盘总开关、风控与限额。
   - 未武装时开仓按钮禁用并提示“开仓前请先在顶部武装；平仓不受限，仍需二次确认”。
   - 平仓：`平多 · N 手` / `平空 · N 手`（或持仓列表“平仓”）→ 二次确认 → reduce-only 按当前持仓全量平仓。**平仓未武装也允许**（降低风险），但仍需确认。
   - 限价挂单出现在「委托」标签，可点「撤单」（轻确认）。
   - 每笔开/平仓都强制二次确认（设置中不可关闭）；预估仅供参考，实际以成交回报/账户为准，市价可能滑点。
3. **自动交易**：仅在实盘模式 + 已武装时可开启；点「自动交易」→ 弹窗展示当前方案、信号手数、监控标的、是否允许反手、单笔/持仓/回撤/连续亏损限额 → 确认。关闭总开关会强制关闭自动交易。首轮评估只观察；只在新收盘 bar 触发；反手 = 先平后开；止损/止盈是本地轮询触发 reduce-only 市价（非交易所条件单），可能失效/滑点。
4. **真实资金闸门（OKX live）**：需额外设置系统环境变量 `TRADINGFLOW_LIVE_CONFIRM=YES` 并重启；否则总开关被拒（`LIVE_ENV_GATE`）。界面显示红色真实资金警告/实盘环境；请先完成只读→模拟盘→极小资金验证，再考虑真实资金。
5. **模式切换**：顶栏切到 `回测模式`（会确认）→ 停止实盘引擎、断开适配器、解除武装、关闭自动交易；回测模式禁止下单/撤单/总开关/自动交易，账户区显示“回测研究环境”。切回实盘 → 新建引擎，armed/auto 恒为关闭（需重新武装）。**切换/退出不会自动平掉 OKX 持仓**。
6. **风控熔断**：达到最大回撤（默认 18%）或连续亏损（默认 7 笔）后熔断：新开仓被拒（`RISK_HALTED`），平仓/止损仍允许；可在设置 → 风险提示（或右侧账户区“解除熔断”）确认后重置。重置只是清状态，不改变风控配置。
7. **紧急停止**：关闭自动交易 → 关闭实盘总开关 → 手动平仓；同时立刻到 OKX 官网/App 撤单/平仓；退出程序；怀疑密钥泄露立刻在 OKX 撤销/轮换 Key。**退出/切换不会撤销交易所挂单或平仓。**

> 详见 [docs/05-add-exchange.md](docs/05-add-exchange.md)、[RISK_DISCLOSURE.md](RISK_DISCLOSURE.md)。

## 7. 策略工坊与回测

1. 按 `G`（或底部「策略因子」→「策略工坊」）打开原生策略工坊。
2. 左侧方案库：切换/新建/导入/导出/设为当前/删除/保存并回测；当前方案与最后一套方案受删除保护。
3. 编辑：方案名/ID/描述/周期/标的；因子增删改（选内置或外部指标、动态参数表单、启用）；四个信号组（long_entry/short_entry/long_exit/short_exit）用 `ALL` / `ANY` 条件行（因子、操作符 `> >= < <= cross_above cross_below`、右值数值或另一因子）。
4. `JSON 源码` 页：直接编辑完整方案 JSON（嵌套 `all/any/not`、复杂条件在此维护）；可格式化/应用；解析错误会提示。
5. 保存/校验：校验因子 id、参数、引用、标的、周期、至少一个入场信号等；失败显示中文错误并保留草稿。`保存并回测` 会保存 → 回测 → 切到回测模式/打开报告（若 live 已武装/auto，会提示解除）。
6. 回测报告（底部「回测报告」）：8 个指标卡（累计收益/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益）、权益曲线（策略/等权买入持有基准/回撤区间；v5.2 多/空开平点+持仓事件带）、交易明细（开平时间/价、手数、净盈亏、盈亏%、手续费、退出原因等）、历史结果下拉、`运行回测`、合成演示徽标；头部 **`AI 分析`** 按钮（需配置 设置→智能体 API；异步、缓存；弹 `AI 回测分析报告`，可复制/保存 Markdown）。
7. 回测只读数据源、无未来函数；默认 600 根合成数据、15m、初始 100000 USDT、费率 0.0005、滑点 2bps。**是简化模型**（无盘口深度/部分成交/资金费率/强平/拒单），不代表真实收益；合成数据/默认方案仅演示。

> 因子 JSON、条件 DSL、外部指标 worker/HTTP、回测调参与未来函数/过拟合详见 [docs/06-add-factor.md](docs/06-add-factor.md)。

## 8. 收藏、设置、帮助与日志

- **收藏**：左侧星标 ☆/★ 直接收藏/取消；「管理收藏」可增删改分组、给标的分配/取消分组、保存；保存后写入 `config\favorites.json` 并立即刷新左侧筛选。删除分组会确认。
- **设置**（`S`，**8 页**）：图表（MA/成交量/量叠/网格、K线工作区全屏提醒复选框，即时生效）、交易（强制二次确认、默认手数、默认订单类型、快捷手数）、**交易所 API**（Paper/OKX、demo/live、掩码凭证、`测试连接`、`保存并应用`）、**智能体 API**（OpenAI 兼容 Base URL/Model/Key/超时/温度、`测试连接`、`保存`）、数据与路径（只读路径+打开）、热键（只读）、风险提示（参数/状态/解除熔断/重置/声明）、关于（版本/PySide6/运行模式/数据目录）。底部 `保存并应用` 只写回 `ui.json` 的图表/交易；交易所 API 与智能体 API 页各自有保存按钮；`退出程序` 停止引擎并退出。
- **帮助**（`F1`）：快速上手、快捷键、安全闸门、风险提示。
- **运行日志**（底部）：按类别筛选（system/market/factors/signals/orders/risk/backtest/errors）；双击看完整 JSON；`F5` 刷新。
- **配色/布局**：修改 `config\ui.json` 的 `theme/layout/chart/depth/order/hotkeys`；MT5 Light 默认白底、浅灰虚线网格、绿涨红跌；改后重启最稳妥。布局宽度/dock 高度（默认 330，回测 380）/自定义尺寸会自动写回 `ui.layout`；7px 分隔条可拖，`面板 ▾ → 重置面板布局` 恢复默认。

## 9. 配置 OKX（只读 / 模拟盘优先）

> **强烈建议先只读、再模拟盘（demo）、最后才考虑极小资金实盘。** OKX **公共只读行情已实测**；**真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易未验收**；以下步骤需要你在自己的网络与账户上逐级验证。详细协议与排错见 [docs/05-add-exchange.md](docs/05-add-exchange.md)。默认仍是 Paper。

### 9.1 准备 API Key（占位，不要照抄成真实值）

- 只读验证：OKX API Key 仅勾选 `Read`，不要 `Trade`、不要 `Withdraw`；建议 IP 白名单。只读 Key 不要用于下单测试。
- 模拟盘（demo）：在 OKX **模拟盘**创建 API Key（与实盘 Key 分开）；需要 `Trade` 权限；不涉及真实资金。
- 实盘（live，**高风险**）：仅在只读 + demo 全部通过后考虑；实盘 Key 只勾 `Trade`、**不要勾 `Withdraw`**；独立小额账户/子账户 + IP 白名单；**不要用主账户/大额资金测试**。

### 9.2 放置凭证（三选一；环境变量优先）

**A（v2 推荐，界面）：** `S` 设置 → **交易所 API** → 选 `交易适配器=OKX`、`OKX 环境=demo/live` → 填 API Key / API Secret / Passphrase（掩码；已保存留空保留）→ 可选 `测试连接`（不保存）→ `保存并应用` → 确认。保存到 `<data_dir>\config\secrets.local.json` 的 `okx_demo` / `okx_live`，并自动切换 adapter/env。live 下保存会**重启实盘引擎并解除武装**；回测模式下仅保存、切回 live 生效。**OKX 真实私有凭证测试连接未验收**（Paper 本地已实测）。

**B. 环境变量（进程级，优先）** —— 从同一个 PowerShell 窗口启动程序：

```powershell
# 模拟盘（demo）
$env:OKX_DEMO_API_KEY = "YOUR_OKX_DEMO_API_KEY"
$env:OKX_DEMO_API_SECRET = "YOUR_OKX_DEMO_API_SECRET"
$env:OKX_DEMO_API_PASSPHRASE = "YOUR_OKX_DEMO_API_PASSPHRASE"
& "D:\TradingFlow-portable\TradingFlow.exe"
```

实盘用 `OKX_API_KEY` / `OKX_API_SECRET` / `OKX_API_PASSPHRASE`；只读 Key 按环境对应命名。环境变量只影响当前会话/进程，不要写入会被提交/分享的脚本。

**C. 文件**：把 `examples\secrets.local.example.json` 复制为：

- 绿色版：`<解压目录>\TradingFlow-portable\data\config\secrets.local.json`
- 安装版：`%LOCALAPPDATA%\TradingFlow\config\secrets.local.json`

填入你的真实值（**绝不要把填好的文件发给别人/上传/提交**）：

```json
{
  "okx_demo": {
    "api_key": "YOUR_OKX_DEMO_API_KEY",
    "api_secret": "YOUR_OKX_DEMO_API_SECRET",
    "passphrase": "YOUR_OKX_DEMO_API_PASSPHRASE"
  }
}
```

（实盘段用 `"okx_live"`；同一文件可两段都放。环境变量优先于文件。）

### 9.3 切换适配器并重启

1. 用设置页保存的会自动切换；若手工配置：关闭程序；编辑数据目录的 `config\live.json`：把 `"adapter": "paper"` 改为 `"adapter": "okx"`。
2. 检查 `config\exchanges.json` 的 `adapters.okx.environment`：模拟盘用 `"demo"`（默认）；只读/实盘用 `"live"`（只读时**不要**武装/开 auto）。
3. **持仓模式无需改**：OKX 账户为 **net（单向/买卖模式）或 long_short（双向持仓）都支持**——`exchanges.json.okx.pos_mode` 默认 `"auto"`，连接后读取 `posMode` 自动识别并适配（配置与实际不一致也以账户为准并记 warning；未知模式才报 `ExchangeNotSupportedError`）。保证金为 **cross（全仓）**；**交易仅支持 558 个 USDT 线性永续**，公共行情可看 SPOT/SWAP/FUTURES 共 2,135 个（其余仅行情、不可下单）。
4. 重启程序 → **原生窗口**顶栏应显示 OKX 环境（模拟盘/实盘）与连接状态；底部“运行日志”可看连接情况；`K线/深度图` 的来源标注应变为 `实时盘口`/`OKX 实时盘口`。连接失败看 `<data_dir>\logs` 与 [docs/05-add-exchange.md](docs/05-add-exchange.md)；**不要反复重试网络**。
5. **只读阶段**：不要开启实盘总开关、不要开自动交易、不要下单/平仓；确认未武装、账户/行情读取正常、日志无密钥。若用只读实盘 Key（`environment=live`），界面显示实盘环境——这只是环境标识，不代表已授权交易；请确认未设置 `TRADINGFLOW_LIVE_CONFIRM` 且未 armed。
6. **模拟盘阶段**：demo 只需确认短语即可武装（无需 env 闸门）。先在未武装时验证开仓被拒，再最小手数开/平/撤；核对 OKX 模拟盘官网的订单与持仓；**不要直接开 auto**；通过后再考虑小仓位 auto。
7. **实盘阶段（高风险）**：设置系统环境变量 `TRADINGFLOW_LIVE_CONFIRM=YES` 并重启（`live.safety` 默认值）；确认界面为实盘环境 + 红色警告；先最小手数手动验证开/平/撤，再考虑极小资金 auto。上线检查表见 05。
8. 切回 Paper：`live.json.adapter` 改回 `"paper"` 重启。OKX 已有持仓不会因切换/退出自动平掉，请到 OKX 官网/App 处理。

> **网络代理**：`exchanges.json.adapters.okx.proxy` 默认 `"auto"`——按 显式配置 → 环境变量（`HTTPS_PROXY` 等，尊重 `NO_PROXY`）→ Windows 系统代理 → 本机常见 HTTP 代理端口（7897/7890/…，`CONNECT` 返回 200 才用）→ 直连；**无代理自动直连**；`proxy="direct"`/`"off"` 强制直连；**不支持 SOCKS5**。`health.proxy`/`proxy_source` 可看脱敏端点与来源（`local-auto` 即本机探测）；本机实测自动识别到 `127.0.0.1:7897`，稳态延迟 <500ms（首次建连约 0.6–0.7s）。详见 §17 与 [05 §3.9](docs/05-add-exchange.md)。

> 再次提醒：**OKX 公共只读行情已实测；v3.2 真实 live 只读已实测（未下单）；真实下单/私有交易未验收**；上述步骤能否成功取决于你的网络、账户设置、OKX 当前 API 行为与凭证权限。任何真实资金操作风险自担；出现订单/持仓不一致时立即停止并在 OKX 官网核对。

## 10. 校验文件与版本

> **V5.5 尚未打包**：以下 `TradingFlow-*` 为未来产物命名示例，当前 `release/` 仍为旧 `PolarisQuant-*` 签名产物；旧产物校验以 `release\SHA256SUMS.txt` 与 `release\RELEASE_NOTES-1.0.0.md` 为准。未来打包完成后再使用下列命令核对新文件：

```powershell
Get-FileHash -Algorithm SHA256 "D:\Downloads\TradingFlow-1.0.0-win64-portable.zip"
Get-FileHash -Algorithm SHA256 "D:\Downloads\TradingFlow-Setup-1.0.0-win64.exe"
Get-FileHash -Algorithm SHA256 "D:\TradingFlow-portable\TradingFlow.exe"
# 与 release\SHA256SUMS.txt 中对应行对照；不一致请勿运行
```

- 查看版本：原生窗口 设置 → 关于（显示版本、PySide6/Qt、运行模式、数据目录）；`tradingflow/version.py` 为 1.0.0。自动化 API 模式可用 `GET /api/health`（原生窗口不监听端口）。
- 发布包中的 `docs\` 含全部中文文档（含 `docs\images\` 截图）；`examples\` 含示例插件/方案（**不会自动加载**）；`config_template\` 是配置模板查看副本（不含密钥）；`logs\` 只是占位说明（实际日志在数据目录 `logs\`）。
- 初始数据：`data\config\*` 从模板首次复制；`data\logs\` 记录运行；`data\factor_library\results\` 存回测结果。
- `--no-open`/`--api` 模式下才可用 `http://127.0.0.1:8765/api/health`；若端口被占用会自动顺延（最多 10 个），源码模式会打印 `TRADINGFLOW_URL=`，冻结版可显式 `--port` 并查看 `logs\system-*.jsonl` 的端口告警。

## 11. 数据目录与备份

| 版本 | 数据目录（配置/方案/回测/日志/插件/凭证） |
|---|---|
| 绿色版 | `<解压目录>\TradingFlow-portable\data\` |
| 安装版 | `%LOCALAPPDATA%\TradingFlow\` |
| 源码运行 | `<项目根>\var\`（可用 `--data-dir` 覆盖） |

- 首次启动只把随包配置模板（`_internal\config`；`config_template\` 为查看副本）复制到数据目录的 `config\`；之后只读写数据目录副本。升级不会覆盖你的配置；想恢复默认：先备份，退出程序，把 `config\` 改名（或删除数据目录中对应文件）再启动。
- 方案：`config\schemes\`；回测结果：`factor_library\results\`；日志：`logs\`；插件：`plugins\`；凭证：`config\secrets.local.json`（可选）；当前方案：`runtime_state.json`。
- 备份：至少备份 `config\`、`factor_library\`、`plugins\`（以及外部指标脚本/数据）。**不要**把含真实凭证的 `secrets.local.json` 备份到共享/云盘/仓库；如已泄露请立即到 OKX 撤销/轮换 Key。
- 卸载安装版不会删除 `%LOCALAPPDATA%\TradingFlow`；绿色版删除整个解压目录即删除其数据（先备份）。
- 不要同时运行多个实例指向同一个 OKX 账户；不要与其它交易机器人共用 API Key/仓位。**同一数据目录不要同时运行原生窗口与 `--no-open` API 进程。**

## 12. 常见问题（FAQ）

**Q：双击 exe 没反应 / 窗口没出现？**  
A：先看数据目录的 `logs\fatal.log`、`logs\system-*.jsonl`、`logs\errors-*.jsonl`（绿色版 `data\logs\`；安装版 `%LOCALAPPDATA%\TradingFlow\logs\`）。常见原因：Qt 平台插件 `platforms\qwindows.dll` 缺失/被杀软隔离、`Qt6Core/Gui/Widgets.dll` 缺失、配置 JSON 损坏、杀软拦截、显卡/远程桌面环境。确认 `_internal\PySide6` 下 DLL 与 `platforms\qwindows.dll` 存在；重新解压/重装；清理无效的 `QT_PLUGIN_PATH`/`QT_QPA_PLATFORM`；更新显卡驱动；必要时安装 VC++ 2015–2022 x64 运行库。源码模式可加 `--debug` 看终端 stderr。

**Q：双击后没有窗口，只看到后台？**  
A：确认不是用 `--no-open`/`--api` 启动——那是无界面自动化 API 模式，不弹窗口。产品界面请直接双击 exe 或运行 `main.py`（不加 `--no-open`）。查看任务管理器是否有 `TradingFlow.exe`。

**Q：浏览器怎么打不开 / 为什么访问 `http://127.0.0.1:8765` 没反应？**  
A：原生窗口**不监听 HTTP 端口**，这是设计（不再有 Web 界面/浏览器）。只有 `--no-open`/`--api` 才启动本地 API；此时根路径也只返回 API-only JSON，不提供网页。不需要浏览器，也不要用 Chrome/Edge 启动参数。

**Q：为什么 `--no-open` 没有界面？**  
A：它是无界面自动化模式（供测试/脚本），只开 `/api/*`，不弹窗。正常使用不要加它。

**Q：首次打开“回测报告”是空的/加载中？**  
A：首次启动会自动跑 seed 回测（合成数据），可能需几秒到几十秒；稍等或在“回测报告”点“运行回测”。若失败看 `logs\errors-*.jsonl`；seed 失败不阻塞启动。

**Q：界面显示“连接中断”/引擎未运行？**  
A：可能是适配器启动失败（OKX 缺凭证/网络不可达）、配置错误或安全软件拦截。看 `logs\errors-*.jsonl`、`logs\system-*.jsonl`；切回 Paper 或检查 OKX 配置/凭证；不要同时启动多个实例。原生窗口不会“自动重连网页”。

**Q：怎么恢复默认配置/演示数据？**  
A：先备份数据目录；退出程序；把数据目录的 `config\` 改名或删除（或整体改名数据目录）再启动，程序会从模板重新补缺（会丢失自定义方案/收藏/回测/日志；Paper 账户每次启动本来就会重置）。不要删除 `_internal\`/程序文件。

**Q：模拟账户重启后钱/持仓变回初始了？**  
A：Paper 是内存模拟所，每次 `connect()` 重置（初始 100000 USDT、5×）。这是设计行为；它不保存模拟持仓。回测结果/方案/收藏/UI 配置会保存。OKX 持仓由交易所保存，重连后仍会读取显示。

**Q：为什么自动交易没下单？**  
A：确认 live + 已武装 + 自动交易都开；策略只在**新收盘 bar**评估，启动/切换后首轮只观察；方案无信号、行情/账户刷新失败、风控拒绝（单笔/持仓/回撤/频率/偏离/保证金）、手数不足、或回测模式下单禁用都会导致不下单。看运行日志的 `signals`/`orders`/`risk`/`errors`。

**Q：下单按钮灰了/提示“请先开启实盘总开关”？**  
A：开仓需要 armed（顶栏“实盘总开关”输入短语，默认 `ARM LIVE TRADING`，以弹窗显示为准）；回测模式下所有下单禁用；OKX 实盘还需 `TRADINGFLOW_LIVE_CONFIRM=YES`（否则总开关也开不了）。平仓不需要 armed，但仍需二次确认。

**Q：限价单被拒“价格偏离超过 1.5%”？**  
A：风控 `max_price_deviation_pct` 默认 1.5%；把限价改到更接近当前价，或在 `config\risk.json` 调整（需重启最稳妥；调整前先理解风险）。市价单不适用该限制但也受其它风控约束。

**Q：K 线/盘口/回测是真实数据吗？**  
A：默认全部是 **Synthetic 合成行情**与 **Paper 模拟撮合**；深度图在 OKX 模式为当前真实盘口（**公共只读已实测；私有交易未验收**），Paper 为模拟盘口，回测为合成盘口。**没有足迹/热力/历史 L2**（已移除）。回测/模拟结果仅演示；不要把 Paper/回测盘口当作真实流动性。

**Q：如何看 OKX 是否连上/用了哪个环境？**  
A：原生窗口顶栏环境标识（PAPER 模拟盘 / OKX 模拟盘 / OKX 实盘）与连接状态；`logs\` 中搜索 OKX 连接记录（不含密钥）；自动化模式下可用 `GET /api/bootstrap` 的 `live` 字段、`GET /api/snapshot` 的 `adapter` 字段。连接失败看 [docs/05-add-exchange.md](docs/05-add-exchange.md) 故障表；本构建环境自身无法连通 OKX。

**Q：支持哪些 OKX 模式/品种？**  
A：**交易**仅支持 558 个 USDT 线性永续（SWAP, linear, USDT 结算）+ cross 全仓；**持仓模式 net（买卖/单向）与 long_short（双向持仓）均支持**，由 `pos_mode="auto"` 读取账户 `posMode` 自动识别/适配（无需去 OKX 改设置；未知模式才报错）。公共行情可看 2,135 个 SPOT/SWAP/FUTURES 产品，其中现货/交割/非 USDT/反向永续仅行情、不可下单（`INSTRUMENT_NOT_TRADABLE`）。不支持逐仓、私有 WS。双向持仓语义见 §16；以 OKX 官方最新要求为准。

**Q：能多账户/多用户/远程访问吗？**  
A：不支持；本软件是单用户本机工具。原生窗口不开端口；`--no-open/--api` 的 HTTP 仅应绑定 127.0.0.1、无登录鉴权，不要暴露公网或在共享/远程桌面环境运行真实资金模式。

**Q：实盘出问题怎么紧急停止？**  
A：界面关闭 auto → 关闭实盘总开关 → 手动平仓；同时立即到 OKX 官网/App 撤单/平仓（不要只依赖本软件）；退出程序；如怀疑密钥泄露，立刻在 OKX 撤销/轮换 API Key。**退出程序不会撤销交易所挂单/平仓。**

**Q：杀软报毒 / SmartScreen 提示？**  
A：未签名 PyInstaller 程序常见误报；核对 SHA256（`release\SHA256SUMS.txt`）与来源；确认可信后再运行；杀软可恢复被隔离的 Qt DLL；不要关闭安全软件来运行不明文件。若 DLL 被隔离，重新解压/重装。

**Q：日志在哪里？**  
A：`<data_dir>\logs\`（`<category>-YYYYMMDD.jsonl` 与 `fatal.log`）；界面底部「运行日志」可按类别筛选。分享前请脱敏（可能含交易参数/账户信息；绝不包含密钥）。

**Q：绿色版和安装版能共存吗？**  
A：可以，但请使用不同数据目录，不要同时连同一个 OKX 账户自动交易；不要混用 `.portable` 标记与安装目录。升级安装版保留 `%LOCALAPPDATA%\TradingFlow`。

**Q：如何卸载/彻底删除？**  
A：安装版：设置→应用→卸载，或开始菜单“卸载 TradingFlow”；卸载不会删除 `%LOCALAPPDATA%\TradingFlow`，如需彻底清理请先备份后手动删除。绿色版：退出程序后删除整个解压目录。不要删除 `.venv`/`.tools`（仅源码构建环境需要，最终用户不会看到）。**安装/卸载在本环境未验收，详见 07。**

更多界面操作见 [docs/04-ui-guide.md](docs/04-ui-guide.md)，架构/模块/扩展/打包见 `docs\` 其余文档；风险全文见 [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md)。最新版本与 SHA256 以 `release\SHA256SUMS.txt`、`release\RELEASE_NOTES-1.0.0.md` 为准。

## 13. 源码包与二次开发

本版本**完整保留源代码**（工程目录 `tradingflow/`、`tradingflow/native/`、`scripts/`、`tests/`、`packaging/` 等），最终 `release\` 额外提供 **`TradingFlow-1.0.0-source.zip`** 源码包，便于日后维护和拓展功能。

- **内容**（zip 顶层目录 `TradingFlow-1.0.0-source/` + `SOURCE_MANIFEST.txt`）：`tradingflow/`（含 `native/` 与 v2 新增 `symbol_browser/card_windows`、`services/{instrument_catalog,exchange_settings,ai_analysis}`、v3 `native/indicator_dialog.py` 与 chart 本地指标、**v4 `indicators/custom_formula.py`、`services/ai_studio.py`、`native/{studio_graph,studio_ai,ai_indicator_dialog}.py`**、**v4.2 `factors/library.py`**、**v4.3 `datasources/okx_source.py`**）、`main.py`、`config/` 模板（含 `instruments.json` 与 v4 `custom_indicators=[]`）、`examples/`、`tests/`（含 `test_v2_backend.py`、`test_hedge_engine.py`、`test_transport_proxy.py`、`test_ai_studio.py`、`test_leverage_sync.py`、`test_formula_factor.py`、**`test_factor_library.py`**、**`test_okx_datasource.py`、`test_backtest_live_sync.py`**）、`scripts/`（构建/校验/冒烟/开发/源码包脚本）、`packaging/`（spec、Inno `.iss`、版本资源、许可、中文语言文件）、`docs/`（01–07 + images **41 张**截图）、`assets/`、`requirements*.txt`、顶层文档等。
- **不包含**：`.venv/`、`.tools/`、`build/`、`dist/`、`release/`、`var/`、`data/`、用户日志、真实/本地密钥（`secrets.local.json`、`*.local.json`、`.env*`；仅保留 `examples/secrets.local.example.json` 示例）、构建缓存/用户数据。
- **解压后运行/测试/重建**（需 Python 3.9+ x64；`PySide6==6.8.3` 等见 `requirements.txt`）：

```powershell
Expand-Archive .\TradingFlow-1.0.0-source.zip -DestinationPath D:\TradingFlow-src
cd D:\TradingFlow-src\TradingFlow-1.0.0-source
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py                    # 原生窗口；数据 var\
.\.venv\Scripts\python.exe -m pytest -q               # 离线测试（351 项；含 v4.1 ai_studio/formula/leverage）
powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1   # 重建绿色版/安装包/源码包
```

- **构建工具需自备**：源码包**不含** Inno Setup 6 安装器/编译器（`.tools\InnoSetup`）与 `.venv`。重建安装包请自行安装 **Inno Setup 6**（`ISCC.exe` 可放 PATH/标准目录或用 `-Iscc <path>` 指定；`scripts\setup_innosetup.ps1` 可准备）；没有 ISCC 时用 `scripts\build_all.ps1 -SkipInstaller` 只出绿色版 + zip + 源码包。
- **二次开发**：先读 [docs/01-architecture.md](docs/01-architecture.md)、[docs/02-modules.md](docs/02-modules.md)、[docs/03-extension-interfaces.md](docs/03-extension-interfaces.md)（适配器/数据源/外部指标/方案协议）；OKX 接入见 [docs/05-add-exchange.md](docs/05-add-exchange.md)；因子/策略见 [docs/06-add-factor.md](docs/06-add-factor.md)；打包见 [docs/07-packaging.md](docs/07-packaging.md)。示例扩展在 `examples/`；源码运行可用 `scripts\dev.ps1`。
- 源码包的大小/哈希以 `release\SHA256SUMS.txt`、`release\RELEASE_NOTES-1.0.0.md` 为准（本文不写死）；源码包与发行版一样**不构成投资建议**，不要将真实密钥或用户数据提交/打包。

## 14. v2 新功能速览（全量标的 / 交易所 API / AI / 独立窗口 / 延迟）

### 14.1 全部标的 2,135（`全部标的 2,135` 按钮）

- 目录来自 `config/instruments.json`（OKX 公共产品快照，`captured_at=2026-12-25`）：**SPOT 1,260 / SWAP 573 / FUTURES 302 = 2,135**；**仅 558 个 USDT 线性永续可交易**，现货/交割/非 USDT/反向永续**仅行情**。
- 左栏 `全部标的 2,135` → `SymbolBrowserDialog`：搜索（symbol/币种/名称/类型；如 `BTC`、`永续`、`USDT`）、类型筛选（`全部 2,135` / `永续 573` / `现货 1,260` / `交割 302` / `★ 自选 N`）、表格 `★ / 标的 / 类型 / 交易状态（可交易 / 仅行情）/ 最新价`；双击或 `查看 K 线` → 激活并加入自选、切换主图/下单票/盘口；`☆/★` 直接收藏/取消。
- 激活结果写 `runtime_state.json.activated_symbols`，重启后恢复；默认 6 个核心自选不变。Paper 新标的为合成行情，OKX 为真实公共行情（公共只读已实测）；目录是公共快照，**不受 OKX 私有凭证权限影响**。
- **仅行情**品种：图表工具条显示类型 + `仅行情` 徽标；下单票显示 `仅行情` 并禁用买入/卖出/平仓/手数/类型；硬绕过后端返回 `INSTRUMENT_NOT_TRADABLE`（400）。想下单请选 USDT 线性永续（例如 `BTC-USDT-SWAP`）。

### 14.2 设置 → 交易所 API（8 页设置之一）

- `交易适配器`：`Paper 模拟（内置纸面撮合，无需 API）` / `OKX（公共行情 + 私有交易）`；`OKX 环境`：`模拟盘 demo（x-simulated-trading）` / `真实盘 live（真实资金）`；`Base URL（只读）`；`API Key` / `API Secret` / `Passphrase`（密码框；已保存显示掩码，**留空保留**；不回显、不写日志）；`测试连接`（异步、不保存）；`保存并应用`（确认）。
- 保存 → `<data_dir>\config\secrets.local.json` 的 `okx_demo`/`okx_live` + 切换 adapter/env；**live 模式重启引擎并强制解除武装**；回测模式 `applied=False` 仅保存、切回生效。环境变量优先（`OKX_DEMO_*` / `OKX_*`）。Paper 测试连接已实测；**设置页 `测试连接` 的真实私有认证未验收（v3.2 直连只读已实测，未下单）**。

### 14.3 设置 → 智能体 API + 回测 `AI 分析`

- 智能体 API：OpenAI 兼容，默认 `Base URL=https://api.deepseek.com/v1`、`Model=deepseek-chat`、`/chat/completions`；可设 `超时`（5–300 秒）、`温度`（0–2）；key 存 `<data_dir>\config\ai.local.json`（`TRADINGFLOW_AI_API_KEY/BASE_URL/MODEL` 可覆盖；不回显/不写日志/不进包）；`测试连接` 不保存，`保存` 单独生效。
- 回测报告头部 `AI 分析`：异步（loading、防重复），按 `result_id` 缓存 → `AI 回测分析报告`（约 1020×760；`AI 生成` / `合成演示数据` / `缓存结果` 徽标，模型/耗时/生成时间/用量；中文结构化：结论摘要、收益风险归因、交易行为、问题与改进、数据局限；Markdown 安全渲染 + 纯文本切换；`复制报告`、`保存 Markdown…`、`关闭`）。
- **未配置**：不发请求，弹“尚未配置智能体 API”并指引 设置→智能体 API；错误/超时/空响应有中文提示、可重试，原回测结果不变。**真实模型已验证（v4.1）**（用户自配模型成功生成回测 AI 分析；mock HTTP 验证成功/401/超时/未配置）；输出质量因模型而异，需复核；AI 输出不构成投资建议。

### 14.4 分隔条、独立窗口与延迟角标

- **7px 分隔条**：拖左 Watchlist / 右 OrderPanel / 下 Dock 高度，自动写回 `ui.layout`；Dock 默认 **330**（旧 232 视为 330）；选 `回测报告` 自动 **380**，手动拖过后以用户为准。`面板 ▾ → 重置面板布局` 恢复默认。
- **`⧉ 独立窗口`**：底部四卡（回测 1360×880；策略因子/深度盘口/运行日志约 1100×720–780）各弹独立 `CardWindow`（主 Dock 保留）；左 Watchlist、右 OrderPanel、主图也从 `⧉` reparent 到独立窗（v5.2：图表独立时主图区自动最小化、无占位条；关闭恢复默认 330/380；自选/交易关闭恢复 258/334），关闭自动回原布局；重复点击聚焦已有窗，关闭独立窗不影响主程序。
- **右下角 API 延迟角标**（footer 最右）：OKX `API 延迟 X ms`（≤300 绿 / ≤800 橙 / >800 红）、Paper `本地模拟 · X ms`（绿，tooltip 注明非真实网络延迟）、回测 `回测 · 离线`（灰）、无值 `API 延迟 —`；来自 snapshot `api_latency_ms/at_ms/source/ok`（真实/本地请求耗时，非固定值；OKX 当前网络慢时可能秒级，Paper 约 0–16ms）；tooltip 有来源/更新时间。
- **截图**：v2 新增 `10-symbol-browser.png`、`11-settings-exchange.png`、`12-settings-ai.png`、`13-ai-analysis.png`、`14-popout-backtest.png`；`01/02/04/06/08/09` 为 v2 新版。v3 新增 `15-indicators-settings.png`、`16-indicators-chart.png`、`17-hover-incomplete-ohlc.png`，并替换 `01`/`08`。**v4 新增 18–25**：`18-ai-optimize.png`、`19-graphical-editor.png`、`20-graphical-editor-nested.png`、`21-ai-indicator-dialog.png`、`22-ai-indicator-preview.png`、`23-custom-indicator-chart.png`、`24-leverage-ticket.png`、`25-symbol-browser-leverage.png`。**v4.1 26–30**：`26-ai-factor-dialog.png`、`27-ai-factor-formula-mode.png`、`28-ai-factor-graph.png`、`29-leverage-popup.png`、`30-leverage-popup-error.png`。**v4.2 31–36**：`31-factor-library.png`、`32-graph-relation-popup.png`、`33-graph-relation-result.png`、`34-backtest-range.png`、`35-chart-replay.png`、`36-chart-replay-backtest.png`；**v4.3 37–40**：`37-backtest-live-sync.png`（真实 OKX 公共行情回测）、`38-all-history.png`、`39-all-history-loading.png`、`40-all-history-replay.png`（测试夹具）；**v4.4 41**：`41-backtest-16000.png`（16000 根真实 OKX 回测）；`01–36` 未变。；**v4.6 42**：`42-annualized-return.png`（年化收益/多空盈利 12 卡，9000×4h 真实 OKX 夹具）；**v5.0 43–47**：`43-community-indicators.png`、`44-pine-supertrend.png`、`45-indicator-editor.png`、`46-factor-formula-editor.png`、`47-factor-formula-library.png`；共 **47 张**。

## 15. v3 图表：价格范围锁定、悬停 OHLC 与本地指标

### 15.1 平移锁定纵向比例（默认）

- `ui.chart.price_range_mode` 默认 **`"locked"`（锁定初始区间，推荐）**：按**打开/重置时默认可见窗口**的 K 线 high/low + **8% padding** 锁定价格范围；**横向拖拽 / 时间滚轮缩放不再重算 Y 比例**（同一根 K 线高度不变）；X 轴仍可自由拖动/缩放；仅锁定后新到达/仍在形成的 bar 超出才扩展（旧历史不触发）；重置/切标的/周期/模式会重新锁定。
- 另两种模式（`⚙ 指标` → `指标设置` → `价格范围` 切换，应用后写入 `ui.chart`）：**`all` 全部数据固定**——全部已加载 K 线的 high/low + 8% padding（历史极值可能压缩近端 K 线）；**`visible` 可见范围（旧行为）**——按当前可见 K 线重新计算，平移/时间缩放会改变 K 线纵向比例。
- Y 轴滚轮高度缩放（`price_zoom`）、Y 方向拖拽（`price_shift_px`）、双击/`R` 重置、`Shift`+滚轮实体宽度等语义**不变**；这些仍叠加在固定基准之上。

### 15.2 悬停 OHLC（左上角图例）

- 鼠标移到任意 K 线：左上角图例随该 bar 更新为 **时间 / 开 / 高 / 低 / 收 / 涨跌（% 与绝对值）/ 振幅 / 成交量** + 当前启用的指标值；鼠标离开后回到最新 bar。
- **未完成 K 线**（live 且最后一根 `bar.time + 周期 > 当前时间`，或数据 `confirm=0` / `complete=false`）：**不显示“收”字段**，改显示 `未完成 · 形成中` 警告徽标（避免把未收盘价当收盘价）；回测 K 线全部完成，正常显示“收”。指标数值不足周期显示 `—`。

### 15.3 本地指标与 `⚙ 指标`

- **本地计算**：MA / EMA / BOLL / MACD / RSI / KDJ / ATR 全部基于 K 线在本地计算；OKX 公共 API 只提供 OHLCV，**不请求第三方指标接口**。
- **主图叠加**：MA 默认开（5/10/20）；EMA 默认关（12/26）；BOLL 默认关（20 周期 × 2.0 倍）。**副图**：默认 MACD(12,26,9)，可切 RSI(14)、KDJ(9,3,3)、ATR(14) 或 无；副图有独立 header/数值（`DIF` / `DEA` / `柱`、`RSI(14)`、`K`/`D`/`J`、`ATR(14)`），RSI 带 30/70 参考线与 50 中线、MACD 带零轴；随悬停更新。
- **入口**：K 线画布右上角 **`⚙ 指标`**（1366/1180 窗口下仍可见）→ `指标设置` 弹窗（约 **620×640**，内容可滚动）：主图 MA/EMA 周期列表、BOLL 周期/倍数、副图品种与参数、价格范围、`恢复默认` / `取消` / `应用` / `应用并关闭`。
- 校验：MA/EMA 周期用逗号或空格分隔，**1–8 个互异整数（2–200）**；MACD 慢线必须大于快线；BOLL 周期 5–100、倍数 0.5–4.0；RSI/KDJ/ATR 周期 2–100；非法输入显示红色错误、不关闭窗口、不丢草稿。`应用` 写 `ui.chart` 并即时重绘（窗口保持打开）；`应用并关闭` 保存后关闭；`取消` 不保存；`恢复默认` 只重置控件，需点应用才写入。
- **新配置键**（`ui.chart`）：`price_range_mode="locked"`、`show_ema=false`、`ema_periods=[12,26]`、`show_boll=false`、`boll_period=20`、`boll_mult=2.0`、`sub_indicator="macd"`、`rsi_period=14`、`macd_fast=12`、`macd_slow=26`、`macd_signal=9`、`kdj_period=9`、`kdj_k_period=3`、`kdj_d_period=3`、`atr_period=14`；另有既有 `show_ma=true`、`ma_periods=[5,10,20]`；V5.5 新增 `volume_overlay=false`、`header_collapsed=false`、`drawing_toolbar_collapsed=false`、`drawing_snap_enabled=false`、`drawing_snap_anchor="close"`、`fullscreen_reminder=true`。设置页「图表」与帮助（`F1`）已同步说明。
- **注意**：这些图表指标仅用于图表显示/研究参考，**不参与策略信号、因子工坊或回测引擎**（策略仍用因子/条件 DSL 与 `FactorEngine`）；不同软件在 EMA 种子、MACD 柱、KDJ/ATR 细节上可能不同；不构成投资建议。

## 16. OKX 双向持仓（long_short_mode）与对冲两腿

> 如果你的 OKX 账户是 **long_short_mode（双向持仓/开平仓）**：**直接用，无需去 OKX 改成单向模式**。`net_mode` 账户与 Paper 行为完全不变。

- **自动识别**：`exchanges.json.okx.pos_mode` 默认 **`"auto"`**。连接时读取 `GET /api/v5/account/config` → `posMode`：`net_mode` → `net`，`long_short_mode` → `long_short`，**两者都支持**；`adapter.pos_mode` 连接后为 `net`/`long_short`；`health` 含 `account_pos_mode` / `hedge_mode`；日志显示 `OKX 账户持仓模式：long_short_mode（双向持仓 / long_short）`。若旧配置显式写了 `net`/`long_short` 与实际不符，**以账户实际为准**自动适配并 warning；**未知模式**才报 `ExchangeNotSupportedError`。
- **下单 wire（long_short）**：每单必传 `posSide`，**不送 `reduceOnly`**：

  | 动作 | `side` | `posSide` |
  |---|---|---|
  | 开/加多 | buy | long |
  | 开/加空 | sell | short |
  | 平多 | sell | long |
  | 平空 | buy | short |

  未显式给 `position_side` 时按 `side`+`reduce_only` 推导；方向与 `posSide` 不一致 → `INVALID_ORDER`（不发单）。net 仍为 `reduceOnly:true`、不传 `posSide`。
- **两腿/风控**：同标的可同时持有 `long`、`short` 两条持仓；`平多` 只平多腿、`平空` 只平空腿，**另一腿保留、不自动平**。hedge 开仓风控 `position_qty` = **两腿 abs(qty) 之和（gross）**；止损/止盈按 `(symbol, side)` 独立，各自退避，只平命中腿。
- **策略（hedge）**：`long_exit`/`short_exit` 只平对应腿；`long_entry`/`short_entry` 只开/检查对应腿（已有同侧跳过）；`allow_reversal=true` 时反向腿保留、可同时持多空（对冲）；`false` 时已有反向腿则跳过新开；`long_entry` 与 `short_entry` 同为真（conflict）整体跳过；**不自动平另一腿**。net/Paper 仍是单仓、反手先平后开。
- **风险**：对冲不是无风险——两腿可同时亏损/被强平（cross 全仓），手续费/滑点/资金费率（未模拟）可能侵蚀对冲；先用 OKX demo 或极小资金逐腿核对；**真实 long_short 账户只读已实测（v3.2，未下单）；真实下单未验收**。

## 17. 网络代理与低延迟（v3.2）

> v5.2.1 优化新增 `adapters.okx.network_transport` 与 `health.network`；auto 路由健康竞速、60s 刷新、故障切换，公共 WS 复用 REST direct/proxy 路由并回退 REST。完整配置、回退与未达标实测见 §44 与 [05 §3.9](docs/05-add-exchange.md#39-网络代理自动识别与共享连接池v32--v32b)。

- **配置**：`config/exchanges.json` → `adapters.okx.proxy`，默认 **`"auto"`**；无新增界面项。可写 `"auto"`、`"direct"`（或 `off`/`none`）、`"http://127.0.0.1:7897"` / `"127.0.0.1:7897"`（可带 `user:pass`，日志/`health` 脱敏）。**不支持 SOCKS5**（请用 Clash mixed/HTTP 入站端口）。
- **auto 顺序**：显式配置 → 环境变量 `HTTPS_PROXY`/`https_proxy`/`ALL_PROXY`/`HTTP_PROXY`（尊重 `NO_PROXY`）→ Windows 系统代理（HKCU Internet Settings `ProxyEnable/ProxyServer/ProxyOverride`）→ 本机回环常见 HTTP 代理端口（**7897/7890/7891/7899/10809/20171/8080/8888/1080**；发送 `CONNECT openapi.okx.com:443` 且返回 200 才采用）→ **直连**。无代理环境自动直连，不强制代理；`socks*` 值跳过。v5.2.1 优化下 direct/代理路由按健康竞速，60s 刷新；显式 proxy URL 严格代理，只有 `auto` 才竞速。
- **长连接 / 共享连接池**：默认 `UrllibTransport` 用标准库 `http.client` HTTP/1.1 `keep-alive`；**线程安全共享池**（借出空闲连接、用完归还；同一连接同时只服务一个请求；最多 **8 条/目标**；空闲 40s 重建）；`connect()` 成功后 `warmup(count=5)` 并行预热 5 条；GET/HEAD/OPTIONS 断连安全重试 1 次；**POST 永不自动重试**；`disconnect()` 关闭全部连接。
- **health/日志**：`health.proxy`（脱敏 `host:port`/`direct`）、`health.proxy_source`（`config`/`env:HTTPS_PROXY`/`system`/`local-auto`/`direct` 等）；连接日志带 proxy/source；不打印口令/请求头。
- **本机 live 只读实测（v3.2/v3.2b）**：自动识别代理 `127.0.0.1:7897`（`local-auto`）；`connect` **2.04s**（含 5 条预热）；`last_latency_ms` 252.5ms；`get_balance` 211.7–367.4ms（均值 244.6ms）；`get_ticker` 199.2–228.1ms（均值 212.9ms）；稳态 **<500ms**；首个建连 0.6–0.7s 正常。**真实并发只读**：6 线程 12 请求（balance/positions/tickers/ticker/open_orders/klines）**12/12 成功、0 失败**；单请求 189.6–238.3ms；批量 `get_tickers` 6 标的 448.1ms；**首轮并发最大 448.1ms、全部 <500ms**。**延迟随网络/代理波动，非 SLA/保证**；真实账户 `pos_mode=long_short` 自动识别成功（573 合约、只读余额/持仓；**未下单**）。
- **测试**：`tests/test_transport_proxy.py` **9 passed**（无代理直连、显式/环境/NO_PROXY、本机 CONNECT 探测、长连接复用、POST 不重试、口令脱敏、**并发线程安全/共享池跨线程复用**）；全量 pytest **400 passed**（85.00s；v3.2b 时点 271）；native shell **743/743 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36；v3 419 回归全过）；studio v4.2 **316/316**（+v4.1 242、v4 413）；chart **v6 all-history 90/90** + 旧 v5 153/153（+旧 v4 130/130）；`test_okx.py` 58、`test_hedge_engine.py` 13、`test_ai_studio.py` 46、`test_formula_factor.py` 6、`test_leverage_sync.py` 28、`test_factor_library.py` 12、`test_okx_datasource.py` 22、`test_backtest_live_sync.py` 9。

## 18. AI 工作室：因子优化与图形化关联（v4）

> AI 复用 设置 → **智能体 API**（OpenAI 兼容）；**真实模型已验证部分路径（v4.1）**：用户自配模型成功生成 AI 自定义指标 SMC 结构区块与回测分析；lead 自配服务生成 formula 因子 `量价动量比` 并通过引擎校验/计算；**AI 优化实模已实测通过**，输出质量因模型而异，需复核。未配置 Key 时 AI 入口会提示去设置，并提供**显著标注的“本地演示/本地示例（非 AI）”**。AI 只是建议，不构成投资建议；发送给 AI 的只有当前草稿/指标定义/回测摘要，**不含 API Key/凭证**。

- **AI 优化（`AI 优化` 按钮 → `AI 优化方案` 对话框，约 920×760）**：
  1. 顶部显示当前方案；可选填 `优化目标`（≤500 字）、勾选 `参考最近回测结果`；
  2. `开始 AI 优化` → `bridge.ai_optimize_scheme({scheme, instruction, backtest?})` → 返回 `proposal.{scheme,summary,changes,warnings}` + `base_scheme_id/model/elapsed_ms/generated_at`；
  3. 查看**摘要**、**变更 diff**（对象/字段/原值→新值/理由）、warnings、拟议方案概览/JSON；
  4. `应用到草稿` **只改当前草稿**（保留方案 id；**不自动保存、不自动回测、不下单**）；随后自行 `保存方案` 或 `保存并回测`；`放弃` 不改草稿。AI 不得改方案 id；未知指标/因子/op、非有限 right、参数越界等会被后端拒绝；失败最多重试 1 次；**v4.1 兼容并保留已有 formula 因子**；
  5. 未配置 Key：提示去 设置→智能体 API；可点 **`本地演示优化（非 AI）`**（`demo:true`，确定性微调；顶部 `本地演示提案（非真实 AI 模型）`，**非真实 AI 输出**）。
- **图形化关联（因子工坊第 4 个 Tab；`因子定义`/`信号逻辑`/`JSON 源码` 仍为第 1–3 个，JSON 仍第 3 个；信号逻辑页 `图形化编辑` 可直达）**：
  - 左侧**因子/指标节点**，右侧条件树：4 个信号根（`多头入场`/`空头入场`/`平多`/`平空`；可多选/`总览`）→ `ALL`/`ANY`/`NOT` 组 → 条件叶子（`left op right`）；叶子→因子连线（蓝实线左因子、橙虚线右因子）。
  - 拖**因子**到叶子改关联指标；拖**叶子**到组/根改归属（拖到 NOT 组替换唯一子条件）；**双击 ALL/ANY** 组/根切换；工具栏 `＋ 添加条件`、`＋ ALL 组`、`＋ ANY 组`、`＋ NOT 组`、`删除选中`、`自动布局`、`重置视图`；右侧 **Inspector** 编辑叶子（左因子/操作符/右值数值或因子）、组（ALL/ANY/NOT）、根（ALL/ANY）；`应用修改`。
  - 所有修改实时写 `draft.signals` 并同步 `信号逻辑`/`JSON 源码`/因子引用与统计/图谱；支持嵌套 `all/any/not`；保留未显示信号与未知结构；>24 层/>600 节点只读截断；非标准节点只读（到 JSON 源码改）；**保存仍走既有校验/保存流程**，不破坏旧信号卡“高级嵌套”提示。

## 19. AI 自定义指标（v4）

- **入口**：`⚙ 指标` → `指标设置` → **`✨ AI 自定义指标…`** → `AI 自定义指标` 对话框（约 720×720，可滚动）。
- **已添加列表**：显示数量/启用数；每项 `启用` 复选框、`×` 删除；**立即写 `ui.chart.custom_indicators` 并重绘图表**；`关闭` 后仍生效。
- **生成**：输入自然语言描述 **4–500 字**（可点 `填入示例`）、可选名称（≤24 字）→ `AI 生成`（后台，不阻塞）→ 预览（名称/主图叠加或副图/描述/公式/warnings）→ `添加到图表`。未配置 AI 时提示去 设置→智能体 API；**不会用本地结果冒充 AI**。
- **本地演示 / 本地示例（非 AI）**：`本地演示生成（非 AI）` 走关键词规则/模板（`demo=true`、`model=local-demo`、warnings/描述显著标注“本地演示生成（非真实 AI 模型）”）；另有 3 个固定本地示例（`EMA9 示例（主图）`、`偏离度% 示例（副图）`、`RSI14 示例（副图）`；`source=user`、非 AI 生成）。
- **安全公式 DSL**（仅本地计算，不执行任意代码）：变量 `open/high/low/close/volume`；函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`；仅 `+ - * / %`、一元 `±`、数字、括号；周期必须是整数字面量（1–500；`rsi` 2–500；`ref` 0–500）；**禁**属性/下标/lambda/字符串/比较/逻辑/条件/关键字参数/任意代码。每指标 **1–3** 条公式、`expr≤300`、`name≤24`（公式名 1–12 唯一）；`kind=overlay`（主图叠加）或 `oscillator`（副图）；warmup/除零/非有限→`None`→`—`；禁用/非法 spec 静默跳过。
- **图表**：overlay 主图图例新增 `AI 自定义` 行（名称 + 各公式值，hover 跟随）；**不改 locked 价格基准**；oscillator 在副图区新增**共享紧凑 pane**（内置副图下方；无内置副图时成交量下方；约 40–46px；全局 min/max 定标、零轴、header `AI 指标 · 名称(公式 值 …)`）；清空 custom 后布局/图例与旧版一致；`indicator_snapshot()["custom"]` 可读值。
- **边界**：仅显示/研究参考，**不参与策略信号、因子工坊、回测或下单**；overlay 只适合价格量纲（RSI/ATR 用 oscillator）；多 oscillator 混量纲会被压扁；1536 主窗同时开 overlay+osc 价格区约 220px；400×240 极小窗会让出内置副图。

## 20. OKX 账户实际杠杆同步（v4）

- **两个杠杆**：`最大杠杆` = OKX 公共目录 `max_leverage`（如 BTC/ETH/SOL/XRP 100×、DOGE/ADA 50×、1INCH 20×；`全部标的` 浏览器 `最大杠杆` 列）；**账户实际杠杆** = `GET /api/v5/account/leverage-info`（long/short 分别；真实账户只读实测核心 3×；**未下单**）。
- **同步**：`OkxExchange.get_leverages()` 30s 缓存、并发 max 4；engine 启动/激活标的强制刷新、约 **20s** 周期同步 → `snapshot.live.leverage_map[symbol] = {long, short, net, leverage, max_leverage, mgn_mode, source:"okx_account", updated_at_ms}` 与 `leverage_updated_at_ms`；**失败保留旧值/告警**，不阻塞交易/启动。
- **应用**：手动开/平仓按方向实际杠杆（`req.leverage`）；策略手数/保证金风控按实际杠杆；账户区 `杠杆 3×`、下单票 `杠杆 3× · 最大 100×`（tooltip 多/空/同步自 OKX/最大/更新时间）；保证金预估 = 名义 ÷ 实际杠杆，更新即时刷新；`最大杠杆` 只是目录上限。
- **不变**：**Paper 固定 5×（模拟）**、无 `leverage_map`、旧 snapshot 形状不变；net 旧行为不变；回测 `杠杆 — · 回测研究`；仅行情 `不适用杠杆`；未知/未同步回退默认并提示；实际杠杆以 OKX 为准，下单前核对。

## 21. AI 生成自定义因子（v4.1，`kind:"formula"`）

- **入口**：因子工坊 → `因子定义` Tab → **`✨ AI 生成因子`**（`＋ 添加因子` 左侧）→ `AI 生成因子` 对话框（约 920×960）；`＋ 添加因子` / 编辑因子对话框也有同一 AI 区。
- **生成**：描述 **4–500 字**（3 示例 `动能差值`/`RSI 动量`/`波动率占比`）、名称可选≤24 → `AI 生成因子`（同一 设置→智能体 API）→ 显示 **生成思路/警告/公式预览** → 自动填入名称、ID、公式、说明；可手改公式后点 `添加因子`/`保存修改`。未配置/失败可用 **`本地演示生成（非 AI）`**（固定模板，`local-demo` 标注）；未配置时不会冒充 AI。**只填表、不自动加入方案/不自动保存/不回测**；点 `添加因子` 才写草稿，仍需 `保存方案`/`保存并回测`。
- **formula 因子**：`{id, name, kind:"formula", formula, description?, enabled, source}`；无 `indicator`/`params`；`source` `user`/`ai`/`local-demo`；`formula` ≤300 字符单行，安全 DSL（变量 `open/high/low/close/volume`；函数 `ma/ema/rsi/atr/std/highest/lowest/abs/max/min/ref`；`+ - * / %`、一元±、数字、括号；周期整数字面量：1–500、`rsi` 2–500、`ref` 0–500；v5.1 起支持单个比较（1/0，见 §35）；仍禁逻辑/属性/下标/lambda/字符串/任意代码）；本地校验 + 保存时后端复核；**全部本地计算，不是 OKX 提供**。
- **联动**：参与信号条件、回测、策略/风控、图形化关联（`自定义公式 · 来源` 显示于 Inspector）、因子卡（`自定义公式` + `AI 生成`/`本地演示` 徽标）、编辑/启停/删除/保存/回测；旧指标因子流程不变；**AI 优化兼容并保留 formula 因子**。
- **真实验证**：用户自配模型成功生成 AI 自定义指标 SMC 结构区块与回测分析；lead 自配 AI 服务生成 `量价动量比`（`(close-ref(close,1))/ref(close,1)*100*volume/ma(volume,20)`）并通过引擎校验/计算；**输出质量因模型而异，需复核/回测/样本外验证**；AI 只生成公式、不执行代码；不构成投资建议。截图 26–28。
- **与图表自定义指标区别**：formula 因子是**策略因子**（参与信号/回测/风控）；`⚙ 指标` 的 AI 自定义指标仅**图表显示**（`ui.chart.custom_indicators`，不参与策略）。两者共用同一安全 DSL，但用途/存储不同。

## 22. 杠杆悬浮选择（v4.1）

- **入口**：点击下单票 **`杠杆 3× · 最大 100×`** 徽标 → `选择杠杆 · BTC/USDT` 弹层（约 400px；`Esc`/`取消`/`×`/点外部关闭；再次点徽标切换）。
- **内容**：`当前 3× · 最大 100×（OKX 账户实际）`；`来源：OKX 账户 · 更新 HH:MM:SS`；快捷倍数 `[1,2,3,5,10,20,25,50,75,100]` 按该标的 `max_leverage` 过滤（如 max 20 → 1,2,3,5,10,20；含最大值）且当前高亮；自定义整数 1..max + `确定`；说明 `cross 多空同时生效 / Paper 固定 5× / 回测不适用 / 需交易权限 API Key`。
- **确认**：`bridge.set_symbol_leverage({symbol,leverage})` → `POST /api/v5/account/set-leverage`；`cross` 含 long_short **一次请求、不传 posSide、多空同时生效**；`isolated+long_short` 分两次；仅 SWAP 可交易、1..max 整数。成功即时更新 `leverage_map`/`leverage_updated_at_ms`、账户区/徽标/保证金预估、toast、关弹层；**失败保留弹层 + 内联错误、不改 map、可重试/取消**。
- **只读 Key**：用户当前 Key 只读；真实点选会显示“修改杠杆需要交易权限的 API Key（当前 Key 可能是只读 / 无交易权限）；请到 设置 → 交易所 API 更换后重试”，不崩、不假装成功；**真实 set-leverage 未执行**（FakeTransport/FakeBridge + 单测验证）。Paper 固定 5×、选项禁用、不发请求；回测/仅行情禁用；未同步时显示默认/最大仍可编辑。`get_leverages` 只读仍 6 核心 long/short 3×；真实改杠杆/真实下单未验收，实际以 OKX 为准；`cross` 改动影响多空与既有仓位，务必谨慎。截图 29–30。

## 23. 本地因子库（v4.2，因子工坊第 5 个 Tab）

- **位置/文件**：因子工坊第 5 个 Tab **`因子库`**（`因子定义`/`信号逻辑`/`JSON 源码`/`图形化关联`/`因子库`；JSON 仍第 3、图形仍第 4）；`<data>/factor_library/factors.json`（与回测 `results/` 同目录互不影响；**非源码、非云端**）；重启保留。库条目 = factor 定义（formula/内置/外部）+ 元数据（`source`/`created_at_ms`/`updated_at_ms`/`tags`/`enabled`）；**最多 500 条、单条≤4096B**；原子写；损坏保留原件并备份 `factors.json.corrupt-<ts>` 后报可读错误；不存密钥/未知字段。
- **入库**：**AI 生成因子（真实/demo）成功后自动入库**（`library_saved`；demo `source=local-demo`、真实 `source=ai`；生成时避开库已有 id）；**旧方案因子不自动入旧库**：在 `因子库` 点 **`保存当前方案全部因子到库`**，或在 `＋ 添加因子`/`编辑因子` 勾选 **`同时保存到本地因子库`**（新建/AI 默认勾选；失败只提示、不阻止加入方案）；AI 生成成功显示“已自动保存到本地因子库”。
- **列表/操作**：搜索（名称/ID/公式/描述）、`刷新`、批量保存、空态/计数；卡片显示名称/类型徽标（`自定义公式`/`内置`/`外部`/`AI 生成`/`本地演示`/`用户自定义`）/公式或指标+参数/描述/来源/更新时间；`添加到当前方案`（同 id 同内容→`已在当前方案` 禁用；同 id 不同内容→自动唯一后缀 `ID 冲突 → 另存为 …`；加入后刷新因子卡/图形/信号/JSON/统计并标 dirty；**不自动保存方案**）；`编辑`（回 `FactorEditDialog` 保存回库，不改当前方案）；`删除`（确认、只删库、不影响方案、幂等）。**库与方案互相独立**：复制进方案后改库不会自动改已保存方案；库条目可直接参与信号/图形/回测。

## 24. 图形化关联：因子多选 + 右键设置关联（v4.2）

- **多选**：`图形化关联` Tab 左侧因子卡片**点击即切换多选**（Ctrl 兼容；选中 accent 高亮 + 序号；点空白清空；拖因子→叶子仍可用）；提示“点击多个因子卡片可同时选中，右键设置因子间关联方式”；切换信号/方案/重建清空。**仅因子卡片可多选，条件叶不支持多选**。
- **悬浮窗**：≥2 因子选中后，在**已选中因子卡片**右键 → **`设置因子关联`**（无边框 `Qt.Tool` + 应用级 eventFilter；`Esc`/外部点击/`取消` 关闭且不改草稿；右键单因子/无选中只轻提示）。标题/已选顺序（**A=先选、B=后选**）/追加到当前信号根条件。
  - 恰好 2 个：6 比较 `A 上穿 B`/`A 下穿 B`/`A > B`/`A ≥ B`/`A < B`/`A ≤ B` → 叶 `{left:A,op,right:{factor:B}}`（`cross_above/cross_below/>/>=/</<=`）。
  - ≥2 个：`同时满足 (AND)` / `任一满足 (OR)` → `{"all":[叶...]}` / `{"any":[叶...]}`；每叶默认 `{"left":f.id,"op":">","right":0}`（**占位阈值，逐项在 Inspector 修改**）；3 因子时只显示 AND/OR。
  - 追加到当前信号根：根为 `all/any` 且同模式→append 叶（展平）；否则 append 子组/包裹；不改其它信号；应用后选中新节点、刷新 draft.signals/JSON/信号卡/统计/图形边；状态“已追加因子关联：…（尚未保存）”；**不自动保存**；禁用因子不可关联；条件需过 `validate_scheme`。截图 32–33。

## 25. 回测范围（v4.2）

- 回测报告头：`回测范围` 下拉（`最近 1/3/7/14/30/90/180/365 天` / `16000 根（最大）` / `自定义 K 线数量`）、`K线数量` **50–16000 根**、`默认`（600）；提示 `预计下次回测: 15m × 600 根 ≈ 近 6 天 6 小时 · … → … · 历史结果见报告「区间」`。改根数自动切自定义；运行中禁用；历史/刷新不重置；切方案/周期时预设重算。
- 换算：`bars=clamp(round(days*1440/tf_min),50,16000)`（15m→[96,288,672,1344,2880,8640,16000,16000]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；预设 1/3/7/14/30/90/180/365 天 + `16000 根（最大）`）；上限/下限提示；未选默认 `config.backtest.bars=600`。
- `run_backtest` payload 加 `bars`；结果 `bars`=所选；报告 `区间` 显示**实际**起止+N 根；历史结果各自显示实际区间，不按当前选择虚报；引擎/风控/结果格式不变；无方案/空结果不崩。**不同区间/根数结果不可直接比较**（样本量与区间不同，易过拟合/选择偏差）。截图 34。

## 26. K 线倒放（v4.2，回测中也可开启）

- 主图 toolbar（`网格` 与 `重置视图` 之间）**`倒放`**（`chartReplayBtn`，checkable）；`chart.replayStateChanged` 同步；深度图模式点击提示先切回 K 线。开启后从当前 K 线快照（初始全部）逐步隐藏最新 bar：**1×=600ms/根**，0.5/2/4×=1200/600/300/150ms；**最少 12 根**；到最早自动暂停 `已到最早`；不循环。
- **回放控制条（v5.2 头部化）**：位于图表头部、标的物数据右侧；窄窗（约 <720 或条过宽）图例下方独占一行、右对齐；不遮挡主图/成交量/副图/时间轴；不再贴底浮层；紧凑文案（≥1500 才完整）：`⏸ 暂停/▶ 继续`、`◀ 上一步`、`▶ 下一步`、`1×/2×/4×`（当前高亮）、`退出倒放`、状态 `倒放中 · 420 / 600 根 · 12-24 21:45`（/已暂停/已到最早）；HUD `倒放中 · 回溯 420 / 600 根`；单步自动暂停。
- **只读显示**：仅内存切片，不写 bar、不改数据源/回测引擎/策略/下单；**指标按回放进度即时重算 + 300 根预热**（全部内置+自定义/Pine，上下文=300+可见，只截尾 n 根，无未来）；价格轴临时 `visible` 自适应，退出恢复 `locked` 基准/视窗/全量指标/标记；回测 B/S 标记只显示 `time ≤ cutoff`（600→547 时 3/6；不删除，退出 6/6 恢复）；live/Paper 更新暂存、退出落地最新；`R`/双击/切 symbol·tf·mode/切深度图/`Esc`/退出均恢复。
- 公共 API：`start_reverse_replay(*,speed=1.0)`/`stop_replay()`/`toggle_reverse_replay()`/`pause_replay()`/`resume_replay()`/`step_replay(direction=-1)`/`set_replay_speed(speed)`；只读 `replay_active`/`replay_progress`/`replay_speed`/`replay_paused`。`v5 replay` 153/153；旧 v4 130/130 等回归全过。截图 35–36。

## 27. 回测同步实盘数据（v4.3，OKX 实盘行情）

- **新增数据源 `okx`**：显示名 `OKX 实盘行情（同步实盘）`，`is_demo=False`；用 OKX **公共行情**（`/market/candles` + `/history-candles` + `/public/instruments`，**无需 API Key、不读/打印 Key**）；复用 `exchanges.json` 的 environment/proxy/端点；`config/data_sources.json` 新增 `okx` 块；`registry.list_sources()` 顺序 synthetic,jsonfile,sqlite,http,okx。
- **默认自动同步**：`live.adapter=okx` 且存在 okx 源 → 回测与回测模式 K 线图默认自动用 OKX 实盘行情（`backtest.json.source` 空 → auto，不再跟随 `data_sources.active=synthetic`）；显式 `backtest.json.source` 可 `"okx"`/`"synthetic"` 优先，`"auto"` 清空恢复自动；非 OKX 适配器（Paper 等）回退 `data_sources.active`（synthetic）。
- **口径**：回测引擎用**已收盘 K 线**（剔除最新未收盘；普通 limit=N 在最新未收盘时最多 N-1 根已收盘（如 16000→15999））；回测图表 `get_realtime`（含未收盘，与实盘图一致）；`end_time` 过滤；成交量按 OKX ctVal 换算（best-effort）。`get_backtest_source()` / `set_backtest_source({"source":"synthetic"|"okx"|"auto"})` / `bootstrap["backtest_source"]`；result 新 `source_display_name`；AI prompt/报告/导出按实际 source。
- **UI**：报告头 `回测数据源：OKX 实盘行情（同步实盘）`（`btDataSourceLabel` + `btLiveSyncBadge`「● 同步实盘」）；合成时为 `合成演示数据`；顶栏 `回测模式 · OKX 实盘同步`、页脚/ dock note/ popout 标题/确认框同步；旧 synthetic 历史仍显示合成；深度图仍为回测模拟盘口。真实回测（200 根/15m）3.18s、15 trades、-0.53%（native-shell 39 trades）；1d 全量 2552 根 9.933s（串行）；真实只读公共 API，未下单。截图 37。

## 28. K 线全部历史（v4.3，`全部历史` / 最高 300,000 根）

- 主图 toolbar **`全部历史`**（`chartAllHistoryBtn`，checkable；深度图提示；加载中 checked；`chart.allHistoryStateChanged`）：向 `bridge.klines(sym,tf,"all")` 请求；普通历史上限 2000→**300000**；OKX `get_history_klines` 分页（最新 300 + `/history-candles` after 向更早，每页≤100、升序去重、含最新未收盘；限速≤18–20 req/2s；cancel/progress）；**安全上限 300,000 根**（15m BTC 实测 246,456 根可全部；1m/5m 截断最近 30 万（预计约 6–7 分钟，未实跑）；非 OKX all 上限 1 万）。
- **状态/行为**：`all_history_active`/`all_history_progress_text`/`all_history_loading`、`set_all_history`/`toggle_all_history`；加载中保留旧图 + 黄色 `allHistoryBadge` `全部历史加载中… 首次读取 OKX 全量历史可能需数分钟`；完成后蓝色 `全部历史 · N 根 · 起点 YYYY-MM-DD`；加载/全部历史期间暂停 live 轮询；`refresh_now` 重拉 all；失败/空/900s 超时自动退出 + 错误可重试；关闭按普通 limit 重拉；`reset_view` 不退出（只复位视窗）；切 symbol/timeframe/mode/深度图自动退出；全部历史下倒放兼容（5000→4200→最少 12→退出恢复 5000）；**不自动把 30 万根塞满屏**（默认最新约 88 根；拖拽/滚轮回看）；超大历史一次性指标/倒放每步 O(n) 较慢；全部历史不是未来预测、不改回测范围（回测仍 50–16000 根）。
- **耗时/边界**：15m 全量原始串行估算约 15.7 分钟 → 3.1× 加速；实测并行 301.278 秒（5 分 01 秒）；并行策略：有效 target≥8,000 且周期≤1h（1m/5m/15m/1h）时间窗并行，4h/6h/12h/1d 串行；`limit≤1000` 走旧路径；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）；1h 全量未实跑（按 16 窗估算约 1 分钟量级）；1d 全量 2552 根（2020-01-01 起）9.933s（串行）；15m 1500 根 4.842s；用户 data 可设 `history_bars`/`backtest_chart_bars` 1500（新装默认 420/600）；图内超时 900s。chart **v6 all-history 90/90**；旧 v5 153 等回归全过。截图 38–40。

## 29. 回测范围 16000 根（v4.4）

- **UI**：`K线数量` **50–16000 根**（步进 100）；`回测范围` 下拉新增 `最近 90/180/365 天`、`16000 根（最大）`（`data=-1`）——保留原 1/3/7/14/30 天与自定义；`默认` 仍 600；`16000` 匹配最大预设，`16001` UI clamp 16000；旧 1001 不再越界；提示 `预计下次回测: 15m × 16000 根 ≈ 近 166天16小时 · … → …`。
- **预设换算**：`bars=clamp(round(days*1440/tf_min),50,16000)`；15m→[96,288,672,1344,2880,8640,16000,16000]；1h→[50,72,168,336,720,2160,4320,8760]；1d→[50,50,50,50,50,90,180,365]；`16000 根（最大）`→16000。1d OKX 约 2552 根按实际可用；非 OKX 合成也支持 16000。
- **后端/引擎**：controller `run_backtest` bars 50–16000；`BacktestEngine.run` 10–16000；`bars=16001` → `INVALID_ARGUMENT`；payload/结果 `bars=16000`，报告 `区间 … · 16000 根`；旧 1001 不再越界。
- **16k 拉取加速**：OKX 全量分页并行阈值 **20,000 → 8,000**（≥8000 且周期≤1h 并行；4h/6h/12h/1d 串行）；16000 根 15m → 8 窗×约 2000 根、约 161 次 history 请求；1m/5m 截断 30 万预计约 6–7 分钟（未实跑）。
- **真实 4 标的 16k 回测**：`mean_reversion`、15m 16000 根、BTC/ETH/SOL/ADA、真实 OKX 公共行情：**184.5 秒**、330 笔交易、ret **-5.2851%**、warnings 13、`bars=16000`、`source=okx`、`is_demo=False`；4 标的数据并行约 70–90s + 引擎约 100s；单标的会快很多；**首次大范围回测约 3 分钟**、busy bar 正常；1m/5m 可能较慢；实际随标的数/周期/网络变化。
- **边界**：这是回测 bars 上限，**不是图表全部历史**（`全部历史` 仍 300k）；回测 16000 与图表 `backtest_chart_bars` 1500 独立（报告覆盖 16000 根；图表显示自身历史窗口，可点全部历史）；**避免并发多个大回测/全量拉取**（共享并行限速；本机并发实测 50011，单任务正常）；样本更长≠更有效。截图 41。

## 30. 回测性能优化（v4.5：日志批处理 + 行情缓存；GPU/多核评估）

- **Profiling**：旧引擎 84% 耗时是逐条同步日志 I/O（4,000×4 根 39.7s 中约 33.5s logger；40,000+ 次 open/stat/flush/close）；数学/信号仅小头。GPU 加速不了此瓶颈；事件循环/风控/撮合须顺序。
- **① 日志缓冲**：`tradingflow/logging.py` 按类别复用句柄、64KB 缓冲；≥64 条或 0.5s 或 ERROR/CRITICAL 立即 flush；`query()/close()`/回测结束强制 flush；轮转/格式/内容不变；`AppController.shutdown` flush+close；新增 `flush()/close()` 幂等。**16k×4 引擎纯计算 124.5s→14.9s（8.3×；duration_ms 123022→13537）**。
- **② 回测行情缓存**：`BacktestEngine._history_cache` 按 `(source,symbol,timeframe,bars)` 缓存已清洗 K 线；**TTL 默认 300s**（`backtest.history_cache_ttl_sec` 可调；0 关闭；最多 32 条）；同范围再次回测**跳过网络**；日志 `回测行情缓存命中：N/M 个标的（TTL 300s，跳过网络取数）`；不同 bars 不复用。
- **真实 16k×4**（用户 `mean_reversion`「布林回归（波动收敛过滤版）」6 因子、15m、BTC/ETH/SOL/ADA、真实 OKX）：**首跑 88.5s**（旧参考 166.7–184.5s，约 2×；engine duration 8.7s）、**再次 20.7s（约 8×；缓存命中、无网络）**；bars=16000、source=okx、is_demo=False、**174 笔**、**-3.0553%**、无错误；首次网络取数仍受 OKX 公共限速（约 68s）。旧 166.7/184.5s 为旧方案/数据参照；174 笔为新方案。
- **GPU/多核评估**：本机 RTX 2060 6GB、驱动 591.86/CUDA 13.1；无 CUDA 工具链/nvcc、无 CuPy/PyTorch；PyOpenCL wheel 安装/驱动初始化未成功；数学仅小头 → GPU/多核收益远小于修日志；**未启用 GPU、未引入 GPU 运行时**，GPU 路径未验收；后续可引入可选 CuPy/OpenCL 算子（预计收益远小于本轮）。
- **限制**：缓存同 source/symbol/tf/bars 且 TTL 内；过期/改 bars/换源重新取数；首次仍受 OKX 限速；回测 16k 与图表 all 300k/`backtest_chart_bars` 1500 独立；避免并发大回测/全量拉取（共享限速，实测并发可 50011）；1m/5m 较慢。新增 `test_logging_buffer.py` 4、`test_backtest_live_sync.py` +1（8→9）；pytest 398；shell 743/chart 90/studio 316 不变；41 图不变。

## 31. 年化收益 + 多仓/空仓分别盈利（v4.6）

- **年化收益**：`annualized_return_pct`、`period_days`；几何 365 天/年：`((final/initial)^(365/span_days)-1)×100`；`span_days=(equity_curve 首尾时间差 ms)/86400000`；**区间<1 天→null/`—`（不年化）**；final≤0→-100%；initial≤0/无效→null；旧结果 `result_annualized_return_pct(result)` 回退。
- **多仓/空仓（空头持仓）**：`long_profit`/`short_profit`（各自方向 trade `pnl` 之和；pnl 已扣手续费；两方向合计=net_profit）、`long_winning_trades`/`short_winning_trades`、`long_win_rate_pct`/`short_win_rate_pct`；旧结果 `result_long_short_stats(result)` 回退；**“空仓”= 空头持仓（short）的已实现净盈亏，不是“无持仓”**。
- **12 张指标卡**：累计收益 / 年化收益 / 多仓盈利 / 空仓盈利 / 最大回撤 / 夏普比率 / 胜率 / 利润因子 / 交易次数 / 净利润 / 最终权益 / 手续费；年化 sub `按 365 天/年 · 近 1500 天`（不足 1 天 `—`/`区间不足 1 天`）；多仓 sub `多单 28 笔 · 胜率 53.57%`；空仓 sub `空头持仓 30 笔 · 胜率 53.33%`；4×3，1536/1366/1180 不溢出。年化同步 `_update_info`/`full_markdown`/AI prompt/报告元信息/导出/Toast/侧栏。
- **真实示例**：`scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX、58 笔、总收益 **+8.7969%**（净 +8,796.95 USDT）、**年化 +2.0730%→+2.07%**、period **1499.8333 天**、多仓 **28 笔 +4,340.86**（53.57%，15 胜）、空仓 **30 笔 +4,456.09**（53.33%，16 胜）；合计=net_profit；旧结果无字段→回退；截图 42。
- **提醒**：年化是等效外推，不是承诺；短区间/极端波动会放大，故 <1 天不年化；旧结果回退依赖 equity_curve 首尾；多/空盈利为已实现净 pnl（不含未平仓/浮动）；空仓≠无持仓；无新源码/测试文件；pytest 400 passed；chart 90/studio 316 不变；41→42 图；verify 42。

## 32. 自定义指标中心（v5.0：Pine v6 / JSON / 社区库 / AI）

- **入口**：主图 `指标` → `指标设置` → `自定义指标`：`✨ 自定义指标中心…`、`🌐 社区指标库…`、`</> Pine / JSON 自定义…`；自定义指标中心 Tab：`AI 生成 / 已添加`、`社区指标库`、`Pine / JSON 编辑器`；`帮助 → 自定义指标`/编辑器/因子公式页均链接完整指引 **docs/CUSTOM_INDICATORS_GUIDE.md**。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。
- **SuperTrend（v5.1）**：官方 `[st, dir] = ta.supertrend(factor, atrPeriod)`（factor 在前；`direction` -1=上升/+1=下降；warmup 前 `atrPeriod-1` 根 st/dir=na；`st` 与社区 `supertrend_atr` 逐值一致）**或**显式 ATR bands+trend；动态 plot 色仍不支持；官方样例/显式代码/错误见指南 §3.1/§3.2。
- **JSON**：普通 formula spec（`name,kind,formulas[1–3]`；DSL 含 `hl2/hlc3/ohlc4`、`community()`）；Pine spec（`engine:"pine",pine_code`）；编辑器 `从文件导入…` 支持 `.pine`/`.json`（单对象或 `{indicators:[...]}` 批量；逐条校验；可勾选通过后自动加入）；AI 生成也输出这两种；详见指南 §4/§7。
- **社区库**：23 条（16 Pine + 7 JSON；5 类：趋势/动量/波动/量价/通道；`复合` 无条目）；搜索/分类/代码预览/`加入图表`（source=community、id 自动去重）/`复制代码`；社区条目可 `community(...)` 调用；全部参数/输出见指南 §5。
- **内置 43 + 副图 8**：副图新增 CCI(20)、Williams %R(14)、ROC(12)、MFI(14)、OBV、ADX(14)、TRIX(12)、AO(5,34)；旧 MACD/RSI/KDJ/ATR 保留；清单见指南 §6。
- **AI**：描述 4–500 字 + 可选名 ≤24；格式 `自动/Pine Script v6/JSON 公式`；生成→校验→失败带错误修复 1 次→预览→`添加到图表`（不自动保存）；未配置 Key 有本地演示/示例（非 AI）；社区/Pine/JSON/AI 仅**显示/研究参考**，不参与策略/回测/下单。

## 33. 因子公式编辑页 / 因子公式库 / community()

- 因子工坊（`G`）Tab：`因子定义 / 信号逻辑 / JSON 源码 / 图形化关联 / 因子库 / 因子公式`（第 6 个）。
- **因子公式页**：名称≤40/分类≤20/说明≤300/公式≤300（可换行）；`校验`、`预览`（当前标的/周期 300 根，迷你折线+统计，无行情回退合成样例并标注）、`保存到因子公式库`、`清空`；卡片：8 张原始数据（OHLCV + `hl2/hlc3/ohlc4`）、函数模板、社区指标卡片（点击插入 `community(...)`）。
- **`community("id","output"?,arg1,...)`**：id 23 条之一；output 省略→第一输出（`community("supertrend_atr",10,3)` 等价带 `"SuperTrend"`）；args 仅数字字面量、按 inputs 顺序、可少不可多、不可超范围；int 必须整数；未知 id/输出/参数错误校验期中文报错，运行期全 None；7 条 JSON 无 inputs 不可传参；示例 `community("supertrend_atr","SuperTrend",10,3)`、`community("supertrend_direction","趋势",10,3)`、`community("adx_dmi","ADX",14)`、`community("rsi_momentum","RSI动量")`；`hl2/hlc3/ohlc4` 可用；详见指南 §8。
- **因子公式库**：`<data>/factor_library/formulas.json`，与旧 `factors.json` 独立；≤200 条、id `fl_`、name≤40、formula≤300、desc≤300、category≤20、tags≤20；原子写/损坏备份 `formulas.json.corrupt-<ts>`；卡片 `载入`/`加入当前方案`（生成 formula 因子并自动保存方案；自动唯一 id/name；不改库）/`复制`/`删除`（只删库）；`FactorEditDialog` 顶部 `从公式库载入…` 快捷填入（不自动保存方案）；两库不自动同步；详见指南 §9。
- 完整例子：`community("supertrend_atr","SuperTrend",10,3)` 保存公式库 → 卡片 `加入当前方案` → 信号逻辑里做 `cross_above` 等条件 → 保存并回测。

## 34. 历史 K 线缓存 / 时间戳增量同步 / 回测本地优先 + 时间区间 / v5 性能

- 文件：`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`（单文件结构含 `schema_version,updated_at_ms,last_sync_ms,first_time,last_time,count,history_complete,bars:[[t,o,h,l,c,v],…]`）。
- 语义：新鲜（`last_time` 覆盖当前未收盘 bar 且距 `last_sync_ms` ≤ `sync_interval_sec`，默认 **30s**）→ **零网络**；过期但覆盖足够（`count>=limit` 或 `history_complete`）→ **只拉近期 `gap+2` 根**并合并（同 time 新值覆盖、未收盘 bar 更新）；首次/更早范围/损坏 → 原分页/并行路径取全量并合并；`history_complete=true` 后 `all` 只读盘 + 至多 1 次近期请求；损坏/版本不符忽略 warning 回退网络；原子写/单飞/单文件≤300000 根/总缓存≤256MB（mtime 淘汰）。
- 配置：`data_sources.klines_cache`（或数据源块）`enabled`（默认 true）、`sync_interval_sec`（默认 30）、`max_bars`（300000）、`max_total_mb`（256）；`data_dir` 空不启用；可选；缓存可删。
- **回测本地优先 + 时间区间（v5.0）**：`BacktestTab` 的 `回测范围` 新增 `自定义时间区间`（开始/结束时间）、`下载/同步数据`、本地数据状态（`本地数据：…`）；`prepare_backtest_data` 先下载/增量同步到 `data/klines_cache/...`，`run_backtest(start_time/end_time, data_mode:"local")` **只读本地**（不发网络；未就绪先同步；区间已收盘 10–16000 校验）；报告 `区间`=所选区间；**仅已收盘 K 线**：自动剔除最新未完成 bar（`excluded_unfinished_bars`；`bars`=实际已收盘；本地/实时同样过滤；结束可为现在/未来但只算已收盘；UI/日志提示）。**并行/性能（v5.0）**：并行范围扩至 **≤12h**（1m/5m/15m/1h/4h/6h/12h；1d 串行；`HISTORY_PARALLEL_MAX_TF_MS=12h`）；缓存命中 0/1 次近期请求；实测 9000×4h×2 冷 **26.12s**/热 **1.40s**（58 笔、+8.7969%）、16000×15m×1 冷 **27.19s**/热 **4.51s**（39 笔、-1.3809%），均 **<30s**；4 标的 16k 冷启动约 65s（OKX 限速，首次不可能 <30s；真实 16k×4 热未单独实测）；首次下载受 OKX 限速（1d 冷数据等需等待）；缓存只加速取数，不改数据/结果/策略；TTL 内非最新、交易以交易所为准。v5 真实本地优先回测 9000×4h×2 冷 26.12s/热 1.40s、16000×15m×1 冷 27.19s/热 4.51s（均 <30s）；4 标的 16k 冷启动约 65s（首次不可能 <30s；真实 16k×4 热未单独实测）；缓存只加速重复取数，不改变数据/策略/回测结果；TTL 内可能非最新，交易以交易所为准。
- **v5.1 最终测试/性能（2026-12-26）**：pytest **515 passed / 92.41s**（lead clean 全量；509+2 Pine+4 comparison）；T1–T20 **788/788**（T18 98、T20 35、T1 63、T16 62、T19 36）；chart **v7 165/165**；studio **v5 225/225**；**47 图**。真实缓存基准：4h 9000×2 冷 21.376s/热 0.100s；15m 16000×1 冷 22.740s/热 0.123s；1d all 冷 18.386s/热 0.027s。真实本地优先回测：9000×4h×2 冷 **26.12s**/热 **1.40s**（58 笔、+8.7969%）；16000×15m×1（XAU）冷 **27.19s**/热 **4.51s**（39 笔、-1.3809%）；均 <30s。**边界**：4 标的 16k 冷启动约 640 次分页、OKX 限速 20 次/2s → 最低约 65s（**首次下载不可能 <30s**）；真实 16k×4 热未单独实测（mock/估算整次 <30s）；仅已收盘（9000×4h bars=9000）；range 测试 `test_backtest_local_range` 7 项通过；首次下载量 12,759 根（9000×4h 两标的）/16,001 根（16k 15m 单标的）。


## 35. v5.1 Pine `ta.supertrend` + 元组解构 / 公式比较 / 因子公式页布局

- **Pine 官方 SuperTrend**：`[st, dir] = ta.supertrend(factor, atrPeriod)`；参数 **`factor` 在前、`atrPeriod` 在后**（`community("supertrend_atr","SuperTrend",10,3)` 顺序是 atrLen,mult，注意相反）；`factor` 可为数值/表达式/input.float，`atrPeriod` 正整数常量/input.int/整数表达式；`direction`：**-1=上升趋势（等价 trend=1）、+1=下降趋势（trend=-1）**；ATR 未就绪（index<atrPeriod-1）st/dir=na；`st` 与显式 ATR bands/社区 `supertrend_atr` 逐值一致；与社区 `supertrend_direction` 在有效区 `direction==-trend`（warmup 为 na vs -1）。必须 2 个不同变量解构；`[a,b]=close`/`[st]`/`[a,b,c]`/`[st,st]`/`var [..]`/`[st,1]`/字符串 factor/10.5 或 0 的 atrPeriod/1 或 3 个参数 → 中文行号错；`x=ta.supertrend(...)` 单变量接收 plot 全 None；解构后可用 `st[1]`/三元/`plot`。官方完整样例（4 plot）见指南 §3.1；320 根夹具实测：前 9 根 None，index9=115.76808491314304，index319=127.38422270997035，有效 311（dir=-1 153、+1 158）。
- **公式比较（v5.1）**：单个 `> >= < <= == !=` 返回 1.0/0.0；任一侧 None→None；`close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close` 可直接作因子；可 `(close>open)*10`/嵌套比较；**禁** `and/or/not`、链式 `a>b>c`、三元；上穿/下穿与 AND/OR 仍写信号逻辑/图形化关联。
- **因子公式页 v5.1**：方案库↔编辑区、编辑区↔公式库分栏可拖动；名称/分类/说明拆两行；函数 6 列网格自动换行；社区 SuperTrend 卡片置顶；`>` `<` 运算符卡可用；FactorEditDialog 公式校验含单个比较（旧提示若仍写“不支持比较”以后端/指南为准）。
- **`＋ 公式因子` 入口（v5.1）**：`因子定义` 标题栏新增 `addFormulaFactorBtn` → 空表单直接进 `因子公式` 页；`保存并添加为因子` 后返回 `因子定义`（tab 0）。
- **FactorEditDialog ↔ 因子公式页联动（v5.1）**：添加/编辑因子公式模式新增 8 个原始数据按钮、社区指标下拉、`保存到公式库`、`在因子公式页中打开…`（带入名称/公式/说明）；公式页新增 **`保存并添加为因子`**（校验→存公式库→加入方案→自动保存→返回因子定义），编辑带入时变 **`更新当前因子`**（保留 id/启用状态/引用）；运算符卡 12 个 `+ - * / ( ) > < >= <= == !=`；新图 **48-factor-edit-link.png**，46/47 重拍。
- **测试/图**：`test_pine_indicators.py` 11、`test_formula_comparison.py` 4；pytest 515 passed / 92.41s；T1–T20 788；chart v7 165；studio v5.1 381/381；**48 图**；verify 48 + `SOURCE_REQUIRED` 增 `test_formula_comparison.py`/新联动测试（packaging 负责）。


- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **解除/放宽（只影响“大小限制”，不扩展语法）**：`PINE_MAX_CODE_LEN=0`（**0=不限，原 20,000**）；`PINE_MAX_LINES=20000`（原 1200）、`PINE_MAX_INPUTS=200`（原 12）、`PINE_MAX_VARS=5000`（原 120）、`PINE_MAX_NODES=200000`（原 5000）、`PINE_MAX_STATEMENTS=20000`（原 600）、`PINE_MAX_DEPTH=80`（原 40）、`PINE_TIME_BUDGET_SEC=15.0`（原 8.0）；`PINE_MAX_PLOTS=6`、title≤16、name≤24、bars≤20000、history≤10000 不变。旧“代码过长/行数过多/变量过多”等限制解除；超时仍可能全 None。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **回测页整页 Y 轴滚动 / 小窗（v5.2 第二项）**：整个回测页（头部+范围/时间控件+指标卡+图表+交易表）包进同一个外层 `QScrollArea`（`page_scroll`，覆盖整个 Y 轴）；内层 `report_scroll` 仅为兼容别名；横向 `AsNeeded`；`BacktestTab.minimumSizeHint` 60×60；`resizeEvent` 用页面宽度；空态/新结果回整页顶部。独立回测窗 `CardWindow` 最小 **900×600 → 640×360**（默认 1360×880 不变）。**实测**：1071×367 header 完整 `(0,0,1061,195)`、`vmax=920→实际608`（不同数据）、`hmax=0`、滚到底到交易明细；800×420 hmax=0；640×400 hmax=56（横滚兜底）；独立窗 640×360、缩 1071×367 成功、整页滚动。**极窄（<约 686 宽，如 640 窗/1180 主窗 574 dock）横滚兜底不裁切；1071 宽及正常宽度仅纵向；不回退强制缩放/裁切。** **T18 新增 6 项 → 104/104；T1–T20 801（T20 35）**；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（lead 最终复跑）、chart 165、studio 381、48 图不变；无新截图。
- **最终验证**：`test_pine_indicators.py` 13 passed（原 11；旧 char-limit 断言改长脚本 >31k/900 变量/>1000 行；新增实际 SMC 文件用例），full pytest 当前 **550 passed / 103.28s**（lead 最终复跑；原 521 全过；521+29；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次）；最终构建为准）；T1–T20 801（T11 44；T18 104；T20 35；T21 32；T22 10；T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0；=T1–T20 801 + T21 32 + T22 10 + T23 23））、studio 381、chart 165、**48 图不变**；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**；详见指南 §2.7/§2.8 与 CHANGELOG `v5.2.1（2026-12-28 最终重建；产品 1.0.0）`。
## 37. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：风控设置中心 / 独立窗口最小化 / 回放头部化与指标

- **风控设置中心（第 3 项）**：`设置 → 风险提示` 可编辑（可滚轮/拖动/键盘的 17 个 `RiskSlider`+17 数值输入+3 开关+2 枚举下拉=22 项；`tradingflow/native/risk_settings.py`）；止损/止盈关闭时比例禁用；`riskSaveBtn`/`riskLockBtn`/`risk_lock_state_label`/`risk_locked_notice`/`risk_msg_label`。OKX 单笔 60 次/2 秒≈30 次/秒（官方 2026-12-27 核对；批量/子账户/跟单限额以官方为准）；本地每秒上限 **1–30、硬顶 30、默认/推荐 24（80% 余量）**，账户级跨标的 1 秒滑窗；每分钟 1–3600；不是交易所限速替代、不适用跟单/做市商。`RiskManager` 有 `max_orders_per_second`/滑窗/`RISK_RATE_LIMIT`/`reduce_only` 豁免/`apply_config`；`snapshot` 增字段；`config/risk.json` 模板 24/locked:false（旧用户缺省 24/未锁）；`tradingflow/risk/schema.py` 校验。API：`GET /api/risk/settings`、`PUT|POST /api/risk/settings`、`POST /api/risk/lock`；Bridge：`get_risk_settings`/`update_risk_settings`/`set_risk_lock`。保存热更新 live+backtest、无需重启；非法 400、锁定改参 409 `RISK_LOCKED`；锁持久化、解锁确认、锁定前自动保存、锁定后滑块/输入/开关/保存禁用+滚轮失效；主窗徽标/页脚「风控已锁定」/「风控正常」；`reset_risk`（解除熔断）锁定仍可用；主窗「保存并应用」未锁时也保存风控（校验失败不保存）；交易侧栏「风控设置」快捷按钮→第 7 页。实测：滚轮 24→25→24、硬顶 30、关止损禁用、min>max 拒绝不写盘、保存同步、锁/409/重开仍锁/确认解锁、快捷入口、徽标页脚。
- **独立窗口最小化/关闭恢复（第 4 项）**：自选/交易侧栏 popout 从 root splitter 移除；关闭恢复默认 **258 / 334** 并持久化（不是旧自定义宽度）；图表独立：无占位提示、`chart_column` 隐藏、dock 占满中心；关闭重新挂回并恢复默认 chart/dock（330；回测 tab 380）；`_chart_placeholder` 不再创建；底部四页签独立：dock 折叠 **34px 条**且禁用展开（关闭前不能展开）、可多页签同时独立、关闭最后一个恢复默认展开/比例（330/380）与按钮；`_reset_panel_layout` 同步关 dock popouts。**T11 37→44**（+7；更新占位断言）；T1 63/T4 29/T5 23/T7 24/T14 33/T18 104 通过。
- **回放 UI 头部化 + 指标即时演算（第 5 项）**：控制条从底部浮层移至**图表头部、标的物数据右侧**（头部预留右侧列，图例收窄；窄窗约 <720/条过宽→图例下方独占一行右对齐；不遮挡主图/成交量/副图/时间轴；紧凑文案 ⏸/▶、◀/▶、1×/2×/4×、退出+状态，≥1500 完整文字）。每次前进/回退/自动 tick 重算全部内置（MA/EMA/BOLL/MACD/RSI/KDJ/ATR/CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）；**自动回放中不评估自定义/Pine（暂停/单步/拖动松手后后台重算；自动回放期间 SMC 暂不显示）**；开始异步多取 **300 根预热**（`_REPLAY_WARMUP_BARS=300`、`bridge.klines(limit=n+320)`；只算指标不显示不计进度；all-history/≥5000 跳过）；上下文=预热 300+可见 `full[:visible]`，O(n) 后只截尾 n 根；**不引用当前回放位置之后数据**；退出清预热/恢复全量。实测 930×405 头部右上 price/vol/MACD 完整；1280 主窗（674×261）图例下方一行；T21 回放 14 项（上下文/预热时间/末值重算/最前一根 MA5/回退 25 根/退出恢复等）通过。
- **测试/状态**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（lead 最终复跑；原 521 全过；521+29：test_risk +3、test_api +1）；**T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12、T11 44/44、T18 104、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（lead 完整回归 833/833 通过）；chart 165、studio 381、48 图不变（风险/回放截图仅 lead 验证，不加入 docs）；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

## 38. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：回测权益曲线多空开平点 + 上方多空持仓线段

- **只读 trades**：`EquityCurveWidget`（`backtest_view.py`）只读 `result["trades"]`，不改回测/交易数据；side 兼容 long/short、buy/sell、中文；忽略未知方向/非法时间/完全在权益时间范围外交易；按 entry_time 排序最多 **800 笔**。
- **事件带**：有交易时权益绘图区上方加 **25px 独立事件带**（间隔 5px；plot.top 30→60），不压权益曲线/回撤/最大回撤 badge；**上排绿=多头持仓区间、下排红=空头持仓区间**；每笔 entry→exit 同色圆头粗线（约 4px）+开/平端帽竖线；左标「多」「空」；图例 `多(上) ▲◆`/`空(下) ▼◆`（<760 宽 `多 ▲◆`/`空 ▼◆`）。**曲线点**：多开=绿▲、空开=红▼、多平/空平=同色◆（白描边+白芯）；每笔 2 点，x 按时间、y 按权益曲线插值。**悬停**开/平 bar 时原浮层增「事件」行（多开 @ 价格、多平 +120.50 USDT、空开 @ 价格、空平 -35.25 USDT，同方向色）；其余 bar/十字/高亮/最大回撤保留；tooltip 说明蓝线=策略权益、上方色带=多/空区间、▲/▼=入场、◆=离场。
- **兼容**：无 trades/空 trades/旧结果 → 无事件带/无标记、plot.top 仍 30（旧布局不变）；无效 trades 静默跳过；权益/最大回撤/基准/图例原四项不变。
- **悬停健壮性 / 绘制异常处理（v5.2 代码修复）**：修复 `EquityCurveWidget` 既有隐患——有 benchmark 时 `_paint_hover` 使用未定义 `self._y_min/_y_max` → `AttributeError`；`paintEvent` 无 finally 结束 QPainter → `QBackingStore::endPaint() called with active painter` 并可能退出。现：初始化 `_y_min/_y_max/_paint_error`；paint 计算 y 范围后写入；`paintEvent` 实际绘制在 `_paint_equity(painter,event)`，`try/except/finally` **始终 `painter.end()`**；异常清空/记录 `_paint_error` 并退化绘制「权益曲线绘制异常：…」提示，不再泄漏 active painter/崩溃；正常路径无行为变化。回归：T22 合成曲线 + benchmark，hover idx=30 验证 `_paint_error==""` 且 `_y_min/_y_max` 正常；真实回测报告（含基准线）hover 中段无异常、widget 存活。**T22 9→10；T1–T22 842→843（T1–T21 833 + T22 10）；T18 104/104 复跑；pytest 521 不变（GUI 走 T22；`tests/test_backtest.py` 17 passed）**。源码版 `python main.py --data-dir var/source-v52/data` 成功启动保持运行（标题 `TradingFlow · 量化终端`、无 paint 错误、侧栏「风控设置」可见、OKX 实盘/原方案加载正常）。
- **数字**：**T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**（合成 2 笔、无效项忽略、事件带在 plot 上、上绿下红像素、4 标记、hover 10/30/40/70、事件行、旧结果兼容、真实 `BacktestTab.equity_widget` 集成）；T22 约 3.2s；**T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=801+32+9）**；pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（最终复跑；原 521 全过）；chart 165、studio 381、**48 图不变**（验证图仅 lead，不加入）；已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准。

## 39. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：完整 Pine v6 + K 线绘图对象（SMC 已验证）

- **第 7 项**：新增 `tradingflow/indicators/pine_full.py`（约 5.4k 行；`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`）与 `tradingflow/native/pine_drawings.py`；`pine_engine` 按 `is_extended_pine` 分派（旧子集仍走旧解释器，`ta.supertrend`/元组/公式比较/社区 23 条逐值不变；新完整引擎覆盖 UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置/绘图对象）。
- **完整 Pine**：`type` UDT（嵌套/别名/`.new()`/字段读写）；`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear 等；typed 用户函数（最后表达式返回、读改全局/对象）；`for i=a to b [by]`/`for x in arr`/`while`/break/continue/`switch`（表达式/语句）；`var` 持久（含对象/数组/table/块内 var）；历史 `[n]`（内置+顶层/动态）；三元/命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*、`str.tostring(…,format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、8 位 hex、size/position/label.style/line.style/text/shape/location/format 常量；`input.int/float/bool/string/color`（含 options/group 忽略）。
- **K 线绘图对象**：`label.new`（style_label_down/up/left/right、textcolor、tooltip、`.delete()/set_*`；color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））；`box.new`（bgcolor/border_color/border_width/text/对齐 + get/set/delete）；`line.new`（color/style/width + delete/set）；`table.new/cell/merge_cells`（四角定位/合并/对齐/背景/边框）；`plotshape`（上/下/三角/菱形/圆/方、offset）；`bgcolor`（逐 bar；多个调用合并）；`alertcondition` no-op。只输出未删除对象、按创建顺序；对象可跨 bar 修改。分层渲染：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（背景层；价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；右轴阈值标签在原生轴刻度之后、最新价/悬停标签之前绘制；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；回放按进度裁剪（预热 300 不显示、x≥0、plotshape/bgcolor 长度=可见根数），退出恢复；`_paint_error` 为空。
- **SMC Marks 实测**：`E:\zhibiao\SMC_Terminology_marks.pine`（31,085 B/570 行/31,082 字符；© kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine/kind=overlay/**formulas=[]**/inputs **53**（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`；运行 **420 bars 0.59s** → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；**600 bars 0.80s** → 41/6/17/1/2/600；全可视化 420 bars **0.65s** → 36/13/18/2（bg=420）/2。编辑器端到端（T23 真实 Qt）：校验通过（成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` → 真实绘制 SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal/bgcolor；`_paint_error` 为空；移除清缓存；回放无异常。
- **视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底**：① `label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）在锚点旁定位，文字加 **1px 自适应细描边**（亮字→深描边、暗字→浅描边；不是文本框/背景）；其它脚本显式不透明 label 颜色仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。② SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 `background/foreground` 两层：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；box 仅填充，低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）；box 文字移至前景层。③ **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（由 boxes y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；原生轴刻度之后、**最新价/悬停标签之前**；阈值间距 **≥18.5px** 自动避让，优先红/绿供需/溢价折价等彩色阈值、其次中性灰，最多 **10** 个；距最新价标签 **<20px** 跳过防遮；记录 `_pine_axis_tags`；回放随 boxes 同步裁剪/更新）。SMC 默认输入实测右轴出现红/绿/灰阈值（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签正常。**T23 16→21（新增 5 项：boxes 全无 border_color；labels color=na 无 pill + tables 保留；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配/≥2 彩色；阈值标签间距≥18px；避让最新价≥19px）；T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变；T14/T21/T22/T18 不受影响；截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新），不加入 48 图。**
- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**
- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。
- **边界**：V5.5 已支持 `strategy()`、`request.security` 与 `map`；仍不支持 `import/export/library`、`method`、`matrix`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径支持；勿混用）；绘图仅 overlay 主图；plot 1–6 且标题唯一（完整路径不套旧 16 字符上限）；允许 0 plot 纯绘图；15s、bars≤20000、inputs≤200、name≤24；`pivothigh/pivotlow` 严格极值、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、UTC 时间等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；**自定义指标仅显示/研究，不参与策略/回测/下单**。
- **数字**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` **29**；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T22 10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**；`verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`；源码版启动/窗口/风控入口/数据加载已由 lead 验证；截图仅 lead 验证（`_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），不加入 docs；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（2026-12-28 最终重建（v5.2.1））。
## 40. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：参考默认 / ⚙ 指标设置 / 设置窗口 / K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

## 41. v5.2.1（2026-12-28 最终重建；产品 1.0.0）：性能 120fps / 回放进度条 / 10% 高度缩放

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

## 42. v5.2 第 9 轮（2026-12-27；已并入 v5.2.1）：每次下单仓位 / 最大可用仓位% / API 订单模式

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

## 43. v5.2.1（2026-12-28 最终重建）：性能 / 画质 / CSV 缓存 + GPU 尝试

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

## 44. V5.2.1 优化计划实施（代码完成，未打包）

> **状态**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。旧 `release/` 签名产物与发布说明保持不动，**48 图不变**。

- **实盘更安全**：切到 live 同模式幂等，重建前停止并 join 旧引擎；异步平仓按最终累计成交量幂等结算，部分成交后撤单也结算。关闭熔断开关后最大回撤不再熔断；正冷却到期且权益高于熔断触发权益后自动解除，`0` 为仅手动。
- **缓存更完整**：per-key 锁保护 full 读改写与 live flush；meta/CSV 不一致或内部有洞时 `history_complete=false` 并保留证据；只读 `load/load_tail(persist=False)` 与 `load_full_live_view` 不写盘；空/不足 fetch 不伪装同步成功；旧 JSON 迁移成功后删除。
- **离线状态更诚实**：K 线 payload 透传 `offline/stale/cache_age_ms/last_ok_ms`；图表显示 **“离线缓存”/“数据延迟”**，离线缓存来源为 `okx_cache`，不会伪造账户或自动交易。
- **区域配置**：`adapters.okx.api_region` 可选 `global|us|eea`，区域端点在 `region_endpoints`；显式 `rest/base_url/ws_public/ws_private` 覆盖优先，非法 region 在联网前报 `INVALID_CONFIG`。
- **网络配置**（`config/exchanges.json` → `adapters.okx.network_transport`）：

  ```json
  {
    "enabled": true,
    "route_mode": "auto",
    "request_deadline_sec": 1.8,
    "route_race_timeout_sec": 0.45,
    "proxy_probe_budget_sec": 0.45,
    "proxy_refresh_sec": 60,
    "dns_cache_sec": 300,
    "force_ipv4": true,
    "stale_get_retries": 1,
    "connect_parallel": true,
    "time_sync_samples": 3,
    "time_sync_interval_sec": 600,
    "time_offset_threshold_ms": 30000,
    "ws_dynamic_subscriptions": true,
    "rate_limit_enabled": true
  }
  ```

  回退：`transport_optimizations:false` 或 `network_transport.enabled:false`；`route_mode:"legacy"`；显式 proxy URL 严格代理，只有 `auto` 才竞速。`health.network` 提供 `route/source/direct/sample_count/p50_ms/p95_ms/last/transport/adapter/rate_limit`。
- **网络实测未达标**：真实 OKX 公共 `public/time` 5/5 均 1.8s 超时，P50 **1807.913ms** / P95 **1815.945ms**，HTTP code 全 null；阻塞在 TCP connect（`connect_ms≈1799.983ms`），DNS 8.763ms 返回 `169.254.0.2`，该 IP TCP 443 2002.24ms 超时；auto 仅发现 direct。**P50≤200 / P95≤400 未达标，不能宣称达标**；先排查 TUN/VPN/路由/DNS，不能放大 deadline 伪装。loopback 基线 P50 0.298ms / P95 0.525ms。
- **异步生命周期**：`run_async` 不再把 Qt 信号 parent 给控件，owner 销毁即取消回调；新增 `shutdown_async(timeout_ms)` / `pending_async_count()`；Pine 子进程失败会 terminate/join 并回退线程池。
- **官方 API 对照 / 区域域名**：`api_region=global|us|eea`；美国/澳大利亚 `us.okx.com` / `wsus.okx.com`（demo `wsuspap.okx.com`），欧盟 `eea.okx.com` / `wseea.okx.com`（demo `wseeapap.okx.com`），global 保持 `openapi.okx.com` / `ws.okx.com` / `wspap.okx.com`。显式 REST/WS 覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持区域/端点/transport 覆盖。WS 8443 已下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳为 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求，Key 权限/IP/闲置删除由 OKX 账户侧管理。新增官方 6 组端点/443 规范化/覆盖/非法 region 测试，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：新增 `OkxExchange.align_api_clock(samples=3, force=True)`，按发送/接收中点估算偏移，多样本中位数 + MAD 抖动 + RTT；返回 `ok/samples/offset_ms/jitter_ms/rtt_ms/last_ok_ms/last_error`。仅有效 `public/time` 样本才标记 synced，失败不冒充；`_maybe_sync_time` 复用该方法，后台失败保留旧偏移。`recv_window_ms` 硬上限 30000ms，时间戳继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量/窗口。新增 3 项测试、相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（1.2s deadline、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在服务器时钟响应前，非补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- **验证**：pytest **669 passed / 109.58s（0 失败）**；network **112 passed**；缓存+回测 **114 passed**；UI native **15 passed**；shell T14/T21/T23/T24/T25 **125/125**；T23/T24/T25 复核 **60/60**；区域/时钟改动前完整 T1–T26 915/915；改动后相关 T4/T15/T21/T23/T24/T25/T26 183/183，0 失败。**不声明新哈希/新大小或已打包**。


---

## 45. 策略工坊 v5.3（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

- **入口/编辑**：`G` 打开**策略工坊**；因子编辑器可为数值参数设置 `min/max/step`，保存到 `factor.search_space` 供策略实验室展开。
- **四个标签**：参数寻优（目标/候选数/训练占比/采样/种子）、前向验证（训练集 top5 样本外评估）、组合/多腿回测（权重独立资金）、逐笔/订单流回放（播放/暂停/上下步/游标/0.25–8×）。
- **AI 自动对照**：本地 top → AI 提案 → 同上下文回测 → 多轮单调最优；context 锁定，**不自动保存/不下单**。
- **API**：`POST /api/strategy/optimize|forward|portfolio|replay|ai-auto`；Bridge 对应 `optimize_strategy`、`forward_validate_strategy`、`run_portfolio_backtest`、`run_event_replay`、`ai_auto_optimize_strategy`；`save_result=false` 默认。
- **安全/正确性**：非回环 API 默认拒绝，远程需 `allow_remote=true` + Bearer；Pine capability token + seq 队列；真实事件不足禁止合成；ratio→pct；top5 内存上限/零基准 robust=null；orderflow 溢出报错；组合去重；导出 `tradingflow.strategy_portfolio.v1` JSON + payload/result SHA256 绑定。
- **解耦/报告**：新增 `contracts/strategy.py`、`services/strategy_service.py`、`services/strategy_ai.py`、`backtest/replay_events.py`、`backtest/portfolio_metrics.py`、`native/strategy_search.py`、`native/ai_errors.py`；报告见 `reports/v5.3-decoupling/`，补丁见 `patches/strategy-lab-v5.3/`。
- **验证**：pytest **906 passed / 125.38s，0 失败**；性能无实质回退（回测 -0.4~-5.1%、寻优 -1.0%、组合持平、回放 -0.5%、hover -3.4%、pan -3.5%；import +1.6~6.8%，绝对 2–12ms）。

---

## 46. TradingFlow V5.5（更名 / Logo / Pine / 绘图 / 多图 / 响应式）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

- **更名**：TradingFlow / `tradingflow` / `TRADINGFLOW`；exe `TradingFlow.exe`，数据目录 `%LOCALAPPDATA%\TradingFlow`。新环境变量 `TRADINGFLOW_DATA_DIR`/`TRADINGFLOW_PORTABLE` 优先；旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 与 `%LOCALAPPDATA%\PolarisQuant` 仅兼容回退。
- **Logo**：黑底白色原创上升 K 线趋势；`assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；`scripts/make_icon.py` 可复现。
- **Pine V5.5**：`pine_stdlib.py` 273 项（full 117 / partial 117 / unsupported 39，unsupported 明确报错）；`pine_strategy.py` 支持 strategy 下单/撤单/部分平仓、下一 bar 撮合、佣金/滑点、pyramiding/default_qty、RiskManager；`request.security` 多 symbol/HTF/LTF/lookahead/gaps；动态 input、tuple/map、数组动态下标、函数 return。**不是 TradingView 全量 Pine**，详见 `reports/v5.5/pine-compatibility.md`。
- **绘图**：趋势/水平/矩形/椭圆/斐波那契/文本框/橡皮/删除/选择，拖拽/移动/缩放/Delete/Esc/双击文本，JSON 持久化，颜色/线宽/透明度/填充/线型，用户模板 + 4 内置模板，多品种 overlay（归一化/独立轴/图例/共享时间轴）。
- **多图/多屏**：1/2/4 图、独立 symbol/tf、时间/十字光标/指标同步、detach 跨屏、隐藏格停轮询；watchlist 默认 220、范围 200–204。
- **响应式**：1366×768 / 1536×864 / 1920×1080 / 1180×720，DPR 1.0/1.25/1.5；窄行省略、纵向滚动、横纵滚动 + 固定 footer，修复重叠遮挡。
- **验证**：第二轮解耦后全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增拆分回归 15 文件 293 项；Pine 199、绘图/网格/生命周期 132、响应式 69（V5.5 功能阶段）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。未来产物使用 TradingFlow 命名，当前未生成。

### 46.1 源码解耦（第二轮，2026-12-29）

> 本节为 V5.5 最新阶段；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 不变；本轮未重新生成源码 ZIP；**48 图不变**。完整报告：[decoupling-round2.md](reports/v5.5/decoupling-round2.md)。

- **总体结果**：16 个核心文件 **62,979 → 37,575 行**（-25,404，-40.3%）；新增 **34 个功能模块**（约 27,052 行）；`tradingflow/` Python 文件 **97 → 131**；全量 pytest **983 → 1,276 passed**。
- **关键拆分**：`chart.py→chart_math.py / chart_drawing_mixin.py`；`studio.py→studio_helpers/factor_edit_dialog/studio_cards`；`pine_full.py→pine_parser/pine_runtime`；`backtest_view.py→backtest_view_helpers/backtest_equity_curve/backtest_ai_dialogs`；`okx.py→okx_transport.py`；`controller.py→controller_klines/controller_market/controller_helpers`（mixin）；`dialogs.py→dialog_common/settings_dialog`；`main_window.py→chart_toolbar/main_window_chrome/main_window_popouts`；`order_panel.py→leverage_popup/order_panel_helpers`；`live/engine.py→engine_helpers/engine_orders`（仅杠杆 mixin，订单核心未改）；`studio_graph.py→studio_graph_widgets/studio_graph_helpers`；`strategy_lab.py→strategy_lab_panel/strategy_lab_helpers`；`ai_indicator_dialog.py→ai_indicator_helpers`；`pine_engine.py→pine_engine_parser`；`ai_studio.py→ai_studio_helpers/ai_studio_prompts`；`dock_tabs.py→dock_strategy_page/dock_depth_page/dock_logs_page`。
- **兼容性**：原模块回导全部旧名字、`__all__` 不变；`AppController`/`MainWindow`/`LiveEngine` mixin 不改 public API；`okx`/`ai_studio` 模块级 `__setattr__` 同步新模块名字，兼容模块级 monkeypatch；`strategy_lab` 延迟注入 `AIAutoOptimizeDialog`；`controller.py` 删除被覆盖的重复无参 `_live_state()` 死方法，保留生效的 `_live_state(key)`。
- **验证**：`compileall tradingflow` 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 **293 项**；14 个重构模块独立 import 全部成功；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；`scripts/verify_dist.py` 必检清单已补 34 个新模块与 15 个新测试。
- **风险/边界**：被移动类/函数 `__module__` 指向新模块；被移动函数从新模块全局解析依赖（`okx`/`ai_studio` 已同步，其它模块现有测试未发现模块级重绑定）；`chart.py`（约 8.8k，绘图已拆出 50 个方法）、`studio.py`（约 4.9k）、`okx.py`（约 3.1k）仍较大；`live/engine.py` 仅保守拆杠杆/纯 helper；无 git 仓库，使用 `.tools/v55_5_pre_decouple` 快照与 AST 对比校验。详见 [RISK_DISCLOSURE.md](RISK_DISCLOSURE.md) §16.1。

- **附带修复**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。

---

**签名：TakyTokoya**
