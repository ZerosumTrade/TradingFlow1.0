# 07 · 构建、打包与分发

> **当前源码迭代（2026-12-29）**：产品版本 **1.0.0**，发行迭代 **v5.5**；**TradingFlow V5.5 代码完成、未打包，最终打包等待指令**。全工程已更名 TradingFlow/tradingflow/TRADINGFLOW；源码根目录仍为 `polaris-quant`。`release/` 旧签名产物不变；V5.5 构建/验证补记见 §11.23（含第二轮源码解耦 §11.24）。

> **上一阶段源码迭代（2026-12-29，策略工坊 v5.3）**：产品版本 **1.0.0**，发行基线 **v5.2.1**；**策略工坊 v5.3 代码/测试/解耦完成，未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png）**。不打包、不运行程序，最终打包等待指令；验证/报告/补丁位置见 §11.22。

> 适用版本：TradingFlow · 交易终端 1.0.0（**原生改版重建**：PySide6 原生桌面程序，PyInstaller onedir + Inno Setup）。
> **上一阶段源码状态（2026-12-28，V5.2.1 优化计划实施）**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮为 **“V5.2.1 优化计划实施（代码完成，自动化回归中，未打包）”**。按用户指令**不打包、不运行程序，最终打包等待指令**；`release/` 现有签名产物与旧 `RELEASE_NOTES-1.0.0.md` 不要动，不写新哈希/新大小。旧“最终构建/最终重建”为历史基线，本轮验证见 §11.21。
> 旧版 Web 静态资源（`web/`）、浏览器启动、Edge/Chrome 依赖已从构建链路中全部移除；`--no-open`/`--api` 仅作为无界面自动化 API 模式保留。
> 文中命令默认在项目根 `E:\Workcore\polaris-quant` 执行，PowerShell 5.1+ / PowerShell 7 均可（示例以 `pwsh` 为主）。

> **验证状态（先读）**
> - **历史最终构建（2026-12-25）**：`build_all.ps1` exit 0；`verify_dist.py` **4 目标** 0 error / 0 warning；`smoke_test_dist` 58 PASS / 0 FAIL（含原生窗口）；**最终产物文件名、大小与 SHA256 以 `release/SHA256SUMS.txt` 与 `release/RELEASE_NOTES-1.0.0.md` 为准**（见 §11）。
> - **安装/卸载验收未完成**：本环境 HKCU（用户注册表）受限（`RegCreateKeyEx` 错误 5），Inno 安装包无法在本机完成“静默安装 → 原生窗口/API 冒烟 → 卸载 → 数据保留”全流程验收（`test_installer` 79 PASS / 1 FAIL）。**安装包载荷（innounp 解包）与原生/API 冒烟已通过**；安装/卸载/数据保留未验收，请以你的测试机/虚拟机验证为准；绿色版解压即用，不依赖安装流程。
> - **OKX 公共只读行情已实测**（2,135 目录；SPOT/SWAP/FUTURES 行情/盘口/逐笔，无需凭证）；**OKX 真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易未验收**；AI 真实模型已验证部分路径（v4.1：AI 自定义指标 SMC 结构区块/回测 AI 分析/formula 因子 `量价动量比`；AI 优化实模已实测通过；输出质量因模型而异）。冒烟测试只使用 Paper + Synthetic，不联网、不使用真实凭证。相关说明见 [05-add-exchange.md](05-add-exchange.md) 与 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md)。
> - **v2 功能验证（2026-12-26）**：`pytest -q` **244 passed**（旧 232 + `test_v2_backend.py` 12）；全量标的目录 2,135/558、激活持久化、交易所 API（Paper/回测/live mock）、AI mock、延迟字段等见 §11.1；**v2 的最终 build/verify/smoke 结果以 `release/RELEASE_NOTES-1.0.0.md` 与 `SHA256SUMS.txt` 为准**。
> - **v3 图表（2026-12-26）**：默认锁定初始区间价格范围（`price_range_mode=locked`）、悬停 OHLC（未完成 K 线不显示收盘价、`未完成 · 形成中`）、本地指标 MA/EMA/BOLL + 副图 MACD/RSI/KDJ/ATR、`⚙ 指标`→`指标设置`（`indicator_dialog.py`）；`pytest` 仍 **244 passed**；shell **T13 指标设置 59/59** + 旧 **323/323** 回归；**T14 图表 v3 断言已通过**（以 `.tools` 报告为准）；截图 **17 张**（新增 15–17，替换 01/08）；**`verify_dist.py` 的 `EXPECTED_DOC_IMAGES` 需更新到 17 张**（packaging 处理）。最终 build/verify/smoke 以 `release/RELEASE_NOTES-1.0.0.md` 与 `SHA256SUMS.txt` 为准。
> - **v3.1/v3.2（2026-12-26）**：**OKX 双向持仓（long_short_mode）** 自动识别与两腿 hedge（`posSide`、gross 风控、按腿平仓/策略/保护）；**网络代理自动识别**（`okx.proxy="auto"`）+ HTTP/1.1 **长连接复用**、POST 不重试；新增 `test_hedge_engine.py` 13、`test_transport_proxy.py` 9、`test_okx.py` 58；**全量 pytest 271 passed**；native shell **419/419 PASS**（01:29，UI 未改）；真实 live 只读探测通过（自动代理 `127.0.0.1:7897`、真实 long_short 账户自动识别、稳态 <500ms、**未下单**）；**无新增截图（仍 17 张）、无新增依赖**；最终 build/verify/smoke/哈希待 packaging 复跑后写入 `release/RELEASE_NOTES` 与 `SHA256SUMS`。详见 §11.3。

> - **v4（2026-12-26）**：**AI 优化**（提案/diff/`应用到草稿`，不自动保存/回测）；**图形化关联** 第 4 Tab；**AI 自定义指标**（安全公式 DSL 本地计算 → `ui.chart.custom_indicators`）；**OKX 账户实际杠杆同步**（`max_leverage` 目录列 + `get_leverages`→`snapshot.live.leverage_map`；真实只读 3×；Paper 5×）。新增 `custom_formula.py`、`ai_studio.py`、`studio_graph.py`、`studio_ai.py`、`ai_indicator_dialog.py`；测试 `test_ai_studio.py` 39 + `test_leverage_sync.py` 17 → 全量 **327 passed**；截图 **25 张**（v4 新增 18–25）；AI 真实模型 v4 时点未验证（v4.1 已部分验证）；最终构建/verify/smoke/哈希待 packaging 复跑后写入 `release/RELEASE_NOTES` 与 `SHA256SUMS`。
>
> - **v4.1（2026-12-26）**：**AI 生成自定义因子**（`因子定义` `✨ AI 生成因子` + 添加/编辑因子 AI 区；`kind:"formula"` 安全 DSL 本地计算；`AI 生成`/`本地演示`；不自动保存；参与信号/回测/图形关联；AI 优化兼容 formula 因子）；**杠杆悬浮选择**（点击下单票杠杆徽标 → 快捷倍数/自定义整数 → `POST /account/set-leverage`；cross 多空同时生效；成功即时更新 `leverage_map`/保证金；失败内联报错保留弹层；只读 Key 提示交易权限；Paper 5×；**真实 set-leverage 未执行**）。新增 `tests/test_formula_factor.py` 6；`test_ai_studio.py` 46、`test_leverage_sync.py` 28 → 全量 **351 passed**；native shell **615/615**（T1–T17；T17 84）；studio v4.1 **242/242**；chart v5 153/153；**截图 30 张（新增 26–30）**；真实 AI 部分已验证；真实下单/改杠杆未验收。
> - **v4.2（2026-12-26）**：**本地因子库**（第 5 Tab `因子库`；`<data>/factor_library/factors.json`；AI 生成自动入库；搜索/批量保存/添加/编辑/删除；500 条/单条≤4096B/原子写/损坏备份；库与方案独立）；**图形化关联多选右键**（点击卡片多选 → 右键 `设置因子关联`：6 比较 + AND/OR，追加当前信号根）；**回测范围**（`回测范围` 预设 + `K线数量` 50–16000 + 预计区间；结果 `区间` 实际起止+根数）；**K 线倒放**（toolbar `倒放`；600ms/根·1×、0.5/1/2/4×、最少 12 根；暂停/单步/退出 + 浮层；只读显示；回测标记 cutoff/退出恢复；不改数据/回测/下单）。新增 `tradingflow/factors/library.py`、`tests/test_factor_library.py` 12 → 全量 **363 passed**；native shell **674/674**（T1–T18）；studio **316/316**；chart v5 153；**截图 36 张（新增 31–36）**；**真实 AI 优化已实测通过**；**真实 live 武装/解除武装已实测**（只读 Key，**未下任何真实订单**）；真实 set-leverage/真实下单未验收；最终构建/verify/smoke/哈希待 packaging 复跑写入 `release/RELEASE_NOTES` 与 `SHA256SUMS`。
> - **v4.3（2026-12-26）**：**回测同步实盘 OKX 行情**（内置数据源 `okx`「OKX 实盘行情（同步实盘）」；`live.adapter=okx` 时回测/回测图默认自动用 OKX 公共行情；`backtest.json.source` 可 `synthetic`/`okx`/`auto`；回测已收盘 K 线、图表含未收盘；`get_backtest_source/set_backtest_source`、`source_display_name`、`btDataSourceLabel`/`btLiveSyncBadge`「● 同步实盘」；旧 synthetic 历史仍标合成）；**K 线全部历史**（toolbar `全部历史` → `bridge.klines(sym,tf,"all")`；OKX 分页上限 **300,000 根**；15m 全量实测 **246,456 根**（2019-12-16T06:00Z→2026-12-26 11:45Z，最新未收盘）、1d 2552 根；普通上限 2000→300000；badge 加载中/`全部历史 · N 根 · 起点`；加载中保留旧图/暂停 live；**900s** 超时；切标的/周期/模式/深度图退出；与倒放/AI 指标/回测标记同用；首次可能数分钟）。新增 `tradingflow/datasources/okx_source.py`、`tests/test_okx_datasource.py` 22、`tests/test_backtest_live_sync.py` 9 → 全量 **391 passed**；chart **v6 90/90**；studio 316；native shell **712/712**（T1 63、T18 57、T19 36）；**截图 40 张（新增 37–40）**；真实 OKX 公共行情回测/1d 全量/15m 多页已实测（未下单）；真实下单/set-leverage 未验收；最终构建/哈希以 packaging 为准。
> - **v4.4（2026-12-26）**：**回测范围上限 1,000 → 16,000 根**（`K线数量` 50–16000 根/步进 100；`回测范围` 增 `最近 90/180/365 天` + `16000 根（最大）`；默认 600；`16000` 匹配最大预设、`16001` UI clamp 16000、后端/引擎 `16001` → `INVALID_ARGUMENT`；controller 50–16000、engine 10–16000；`bars=16000` 结果/报告 `区间 … · 16000 根`）；**OKX 并行阈值 20,000→8,000**（16000 根 15m → 8 窗×约 2000 根/约 161 次 history 请求；4h/1d 串行）；**真实 16k 4 标的回测**（mean_reversion、15m 16000 根、BTC/ETH/SOL/ADA、真实 OKX、**184.5s**、330 笔、ret -5.2851%、warnings 13）；首次约 3 分钟；1m/5m 较慢；1d 约 2552 根按可用；非 OKX 合成也支持 16000；**回测 16000 与图表 all 300k/`backtest_chart_bars` 1500 独立**；共享限速，避免并发大回测/全部历史（实测并发可 50011）；**截图 41 张（新增 `41-backtest-16000.png`）**；pytest **393**（旧 363 + okx 22 + backtest_sync 8）；native shell **T1–T19 723/723**（T18 68、T19 36、T1 63）；chart v6 90、studio 316 不变；真实下单/set-leverage 仍未验收；最终构建/哈希以 packaging v4.4 为准。
> - **v4.5（2026-12-26，性能优化；无新截图，41 张不变）**：Profile 旧 16k 回测 **84% 耗时为逐条同步日志 I/O**（4,000×4 根 39.7s 中约 33.5s logger；40,000+ 调用）。**①StructuredLogger 64KB 缓冲**（≥64 条/0.5s/ERROR 立即 flush；轮转/格式不变；`flush()/close()` 幂等；shutdown flush+close）→ 16k×4 引擎纯计算 **124.5s→14.9s（8.3×；duration_ms 123022→13537）**；**②回测行情缓存**（`(source,symbol,timeframe,bars)`；TTL 默认 **300s**，`backtest.history_cache_ttl_sec` 可调/0 关闭；最多 32 条；同范围再次回测跳过网络）→ 真实 16k×4（用户新方案 6 因子、15m、BTC/ETH/SOL/ADA、真实 OKX）**首跑 88.5s、再次 20.7s（约 8×）**、174 笔、-3.0553%、无错误；旧 166.7/184.5s 为旧方案参照保留。**GPU 未启用/未验收**（RTX 2060 6GB、驱动 591.86/CUDA 13.1，但无 CUDA/nvcc/CuPy/PyTorch，PyOpenCL 安装/驱动初始化未成功；数学仅小头；事件循环/风控/撮合须顺序；未引入 GPU 运行时）。新增 `tests/test_logging_buffer.py` 4、`test_backtest_live_sync.py` +1（8→9）→ pytest **398 passed / 77.40s**；shell 723、chart 90、studio 316 不变；**41 图不变**；真实下单/set-leverage 仍未验收。
> - **v4.6（2026-12-26）**：**年化收益**（`annualized_return_pct`/`period_days`；几何 365 天/年；`<1 天→null/—`；final≤0→-100%；旧结果回退 `result_annualized_return_pct`）；**多仓/空仓分别盈利**（`long_profit`/`short_profit` 各方向已扣费 pnl 之和，合计=net_profit；`long/short_winning_trades`、`long/short_win_rate_pct`；旧结果 `result_long_short_stats` 回退；**空仓=空头持仓 short，不是无持仓**）；**指标卡 8→12 张**（累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费）；年化同步报告/AI prompt/元信息/导出/Toast/侧栏；真实示例 `scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX、58 笔、**+8.7969%**、年化 **+2.0730%→+2.07%**、period **1499.8333 天**、多仓 28 笔 **+4,340.86**（53.57%）、空仓 30 笔 **+4,456.09**（53.33%）；旧结果回退；**新增 `42-annualized-return.png`（41→42 图）**；`test_backtest.py` +2 → pytest **400 / 85.00s**；T18 **88/88**、全 T1–T19 **743/743**（T1 63、T18 88、T19 36）；chart 90/studio 316 不变；无新源码/测试文件，SOURCE_REQUIRED 不变；verify 42。
> - **v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）**：Pine 字符上限解除/结构放宽/15s；回测页整页滚动/小窗；风控设置中心；独立窗口自动最小化；回放头部化+指标即时演算+300 预热；权益曲线多空开平点+事件带；**完整 Pine v6 支持 + K 线绘图对象（第 7 项）**：`pine_full.py`（UDT/数组/用户函数/循环/switch/绘图对象）+ `pine_drawings.py` 原生渲染；**SMC Marks 校验通过 0 错误、可加入/绘制**（31,085 B/570 行；420 bars 0.59s；inputs 53；formulas=[]）；旧子集仍走旧解释器；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（+`test_pine_full` 29）；**T23 23/23、T24 19/19、T25 18、T26 12/12、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**；T22 10、T21 32、T18 104、T11 44；chart 165、studio 381、**48 图不变**；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**；详见 §11.16。
> - **v5.1（2026-12-26，Pine/公式 DSL 增强 + 因子编辑联动；新增 48 图，47→48）**：**Pine 官方 `ta.supertrend(factor, atrPeriod)` + 元组解构 `[st, dir] = ta.supertrend(...)`**（顶层/if 块；恰好 2 个不同变量；`direction` **-1=上升/+1=下降**；warmup 前 `atrPeriod-1` 根 st/dir=na；`st` 与显式 ATR bands/社区 `supertrend_atr` 逐值一致；`factor` 数值/表达式/input.float，`atrPeriod` 正整数常量/input.int/整数表达式；仍不支持 var [..]/非 supertrend 元组；`x=ta.supertrend(...)` 单变量 plot 全 None）；**公式 DSL 单个比较** `> >= < <= == !=` → 1.0/0.0（None 传播；仍禁 `and/or/not`/链式/三元）；**因子公式页 v5.1 布局**（分栏可拖、名称/分类/说明两行、函数 6 列、社区 SuperTrend 置顶）；AI prompt 同步；**FactorEditDialog ↔ 因子公式页联动**（8 原始数据按钮/社区下拉/`保存到公式库`/`在因子公式页中打开…` → 公式页 **`保存并添加为因子`**/**`更新当前因子`**；运算符卡 12 个）；**`test_pine_indicators.py` 11（+2）、`test_formula_comparison.py` 4**；pytest **515 passed / 92.41s**（lead clean 全量；独立复核 95.87s）、T1–T20 **788（T20 35）**、chart **v7 165**、studio **v5.1 381/381（22.7s）**（+156 联动/布局；旧 v4 413/v4.1 242/v4.2 316 回归；真实联调 EXIT 0）、**48 图**（46/47 按 v5.1 重拍 + 新增 `48-factor-edit-link.png`；43–45 保持）；verify `EXPECTED_DOC_IMAGES` 更新 **47→48**，`SOURCE_REQUIRED` 增 `tests/test_formula_comparison.py`/新联动测试（packaging 更新后复跑）。
> - **v5.0（2026-12-26，自定义指标大版本；42→47 图）**：**自定义指标中心**（`指标` → `✨ 自定义指标中心…`/`🌐 社区指标库…`/`</> Pine / JSON 自定义…`；3 Tab：AI 生成/已添加、社区指标库、Pine / JSON 编辑器；**新指南 `docs/CUSTOM_INDICATORS_GUIDE.md`**）；**Pine Script v6 子集**（`pine_engine.py`；v5.0 时点不支持 `ta.supertrend`/元组解构（v5.1 已支持，见 §11.11）；循环/自定义函数/`request`/`security`/对象数组/动态 plot 色仍不支持；v5.0 时点 8s/20000 字符/6 plot/20000 bars（v5.2 已解除字符上限/放宽结构/15s，见 §11.13）；SuperTrend 用显式 ATR bands/trend；`ta.highestbars/lowestbars` 支持）；**JSON 指标**（formula 8 字段/Pine spec；单对象或 `{indicators:[...]}` 批量导入）；**社区库 23 条**（16 Pine+7 JSON；5 类；只读；`community("id","output"?,args...)`）；**内置指标 43**（旧 10 + 新 33）、**图表副图新增 CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO**；**AI 生成 Pine/JSON**（format auto/pine/json；校验+失败修复 1 次）；**因子公式编辑页**（因子工坊第 6 Tab `因子公式`：8 张原始数据卡+函数/社区卡片+校验+迷你预览+保存/载入/加入方案）与 **因子公式库**（`data/factor_library/formulas.json`，独立于 factors.json；≤200；`fl_` id；`FactorEditDialog` 快捷载入）；**回测本地优先+时间区间+仅已收盘 K 线**（`prepare_backtest_data` / `run_backtest(start_time/end_time, data_mode:"local")`；区间已收盘 10–16000；`excluded_unfinished_bars`；报告区间=所选区间）；**历史 K 线本地缓存+时间戳增量同步**（`<data>/klines_cache/<source>/<symbol>/<timeframe>.csv（+ .meta.json/.meta.bak.json/.live.csv/.live.meta.json；旧 .json 首次懒迁移后删除）`；TTL 30s/gap+2/history_complete/300k/256MB；4h/6h/12h 并行 `HISTORY_PARALLEL_MAX_TF_MS=12h`）；目标 9000×4h 热 <5s/回测 <30s（实测）；**新增截图 43–47**；新增 SOURCE_REQUIRED 11 项（见 §11.10）；pytest **509 passed**、shell **T1–T20 788**、chart **v7 165**、studio **v5 225**；47 图；实测 9000×4h×2 冷 26.12s/热 1.40s、16k×15m×1 冷 27.19s/热 4.51s。

## 1. 三种运行形态

| 形态 | 入口 | 数据目录 | 说明 |
|---|---|---|---|
| 源码运行（开发） | `.venv\Scripts\python.exe main.py` | `<项目根>\var\` | 需 Python 3.9+ 与 `.venv` 依赖（含 PySide6）；默认打开原生窗口 |
| 源码包（发布用） | `release\TradingFlow-1.0.0-source.zip` → 解压后 `TradingFlow-1.0.0-source\` | 解压后工程目录的 `var\` | 供维护/二次开发/重建；不含 `.venv`/`.tools`/构建产物/用户数据；见 §5.1 |
| 绿色版（便携） | `release\TradingFlow-portable\TradingFlow.exe` | `<解压目录>\TradingFlow-portable\data\` | 解压即用，带 `.portable` 标记；无需 Python/管理员权限 |
| 安装版 | `TradingFlow-Setup-1.0.0-win64.exe`（Inno） | `%LOCALAPPDATA%\TradingFlow\` | 每用户安装；安装源为 `release\TradingFlow-installer-src\`（不带 `.portable`） |

- 绿色版与安装版**功能一致**：默认原生窗口（不启动 HTTP）；`--no-open` / `--api` 为无界面自动化 API 模式。
- 源码模式可用 `scripts\dev.ps1` 或直接 `python main.py`；`scripts\dev.ps1 -Headless`（别名 `-Api` / `-NoOpen`）等价于 `main.py --no-open`，只启动 API、不开窗口。
- 目标机（绿色版/安装版）**无需安装 Python、PySide6、浏览器或任何运行时**；全部运行时（Python 解释器、PySide6/Qt 库、Qt 平台插件）都在程序目录中。
- 不要再把 `.portable` 标记复制到安装版目录；安装版不要与绿色版共用同一个可写数据目录（`--data-dir` 可显式隔离）。

## 2. 构建环境与工具

| 组件 | 版本/位置 | 用途 |
|---|---|---|
| Windows | Windows 10/11 x64 | 构建与运行平台（`ArchitecturesAllowed=x64compatible`） |
| Python | 3.9.0（仓库 `.venv`；3.9+ 即可） | 源码运行、测试、构建 |
| PySide6 | **6.8.3**（`requirements.txt`/`requirements-runtime.txt` 固定） | 原生 UI：Qt Widgets + QPainter；开发与打包环境必须与 `.venv` 一致 |
| websockets | 13.1（可选运行时增强） | OKX 公共 ticker WS；缺失/失败自动降级 REST，不影响原生窗口/回测/Paper |
| PyInstaller | 6.11.1 | onedir 打包（windowed，无控制台） |
| pytest | 8.3.4 | 离线单元测试与接口测试 |
| Pillow | 11.0.0 | 仅构建工具（`scripts/make_icon.py`）；运行期不使用，不打入发行包 |
| Inno Setup | 6.7.4（`.tools\InnoSetup\ISCC.exe`；或 `-Iscc`/`ISCC_PATH`/PATH/标准安装目录） | 编译安装包；`packaging\languages\ChineseSimplified.isl` 为中文向导语言 |
| 构建夹具 | `.tools\`（Inno、innounp 等） | 仅构建机使用，不打入发行包 |

安装环境：

```powershell
cd E:\Workcore\polaris-quant
# 仓库通常已带 .venv；如缺失/重建：
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# 可选：校验环境
.\.venv\Scripts\python.exe -c "import PySide6, sys; print(sys.version); print(PySide6.__version__)"
# 期望输出：3.9.x；6.8.3
```

- `requirements.txt` 含完整依赖：`PySide6==6.8.3`、`websockets==13.1`、`pyinstaller==6.11.1`、`pytest==8.3.4`、`Pillow==11.0.0`（以及说明注释）。
- `requirements-runtime.txt` 仅含运行期依赖：`PySide6==6.8.3`、`websockets==13.1`（源码运行最小集；绿色版/安装版已内嵌运行时，不需要安装）。
- **不要排除 PySide6**：旧版 spec 曾把 PySide6 当 Web 版无关依赖排除；原生版必须收集 Qt 运行库与平台插件。若升级 PySide6 版本，请同步重建并验证 `platforms\qwindows.dll` 与 `Qt6Core/Gui/Widgets.dll` 均被收集。
- 构建环境**不联网**：pytest、冒烟、发布校验均离线；构建机只依赖本地 `.venv` 与 `.tools`。需要 Inno 时用 `scripts\setup_innosetup.ps1` 准备或手动安装 Inno Setup 6（脚本不会自动联网下载）。

## 3. 构建命令速查

> **本轮打包暂停**：以下命令仅作为既有构建文档保留；当前用户明确要求**不打包、不运行程序，最终打包等待指令**。在收到新指令前不要执行 `build_all.ps1`、签名、生成 SHA256 或修改 `release/`。

```powershell
cd E:\Workcore\polaris-quant

# --- 开发/测试 ---
.\.venv\Scripts\python.exe -m pytest -q                      # 全部离线测试（v4.1 当前 351 项；以当次输出为准）
.\.venv\Scripts\python.exe -m pytest -q tests\test_extensions.py   # 扩展点：19 passed（本轮实测）
.\.venv\Scripts\python.exe -m pytest -q tests\test_okx.py    # OKX 离线适配器测试（不联网）
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1     # 源码启动原生窗口（默认 var\）
pwsh -File scripts\dev.ps1 -Headless -Port 8765              # 源码启动无界面 API（--no-open）
pwsh -File scripts\dev.ps1 -Api -DataDir E:\Temp\tradingflow-dev # 同上，别名 -Api
pwsh -File scripts\dev.ps1 -DebugLog                         # 源码原生窗口 + DEBUG 日志（-Debug 保留给 PowerShell 公共参数）

# --- 一键发布（pytest → 绿色版/安装源/zip → Inno → 源码包 → verify → SHA256）---
powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1
powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1 -SkipInstaller   # 无 Inno 时只出绿色版+zip+源码包
powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1 -SkipTests       # 跳过 pytest（不建议正式发布时用）

# --- 分步 ---
powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1             # 清理 → PyInstaller → 组装 → verify → zip → SHA
pwsh -File scripts\build_portable.ps1 -SkipZip -SkipVerify                      # 只组装绿色目录/安装源
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1            # 需已有 release\TradingFlow-installer-src 与 ISCC
pwsh -File scripts\build_installer.ps1 -Iscc "D:\Tools\InnoSetup\ISCC.exe"      # 指定 ISCC
pwsh -File scripts\build_installer.ps1 -SkipVerify                              # 跳过安装前校验（不推荐）
pwsh -File scripts\build_source_zip.py                                          # 单独生成 release\TradingFlow-1.0.0-source.zip
pwsh -File scripts\build_source_zip.py --output D:\Temp\TradingFlow-source.zip # 指定输出路径

# --- 校验 / 冒烟 / 安装测试 ---
.\.venv\Scripts\python.exe scripts\verify_dist.py                               # 校验 release 下已有产物
.\.venv\Scripts\python.exe scripts\verify_dist.py release\TradingFlow-portable release\TradingFlow-installer-src
.\.venv\Scripts\python.exe scripts\verify_dist.py release\TradingFlow-1.0.0-win64-portable.zip
.\.venv\Scripts\python.exe scripts\verify_dist.py release\TradingFlow-1.0.0-source.zip
.\.venv\Scripts\python.exe scripts\verify_dist.py --extra-fragment "my_key_prefix" --quiet
powershell -ExecutionPolicy Bypass -File scripts\smoke_test_dist.ps1            # 绿色版：API 冒烟 + 原生窗口启动/关闭
pwsh -File scripts\smoke_test_dist.ps1 -SkipNative                              # 无交互桌面时跳过原生窗口启动
pwsh -File scripts\smoke_test_dist.ps1 -Exe "C:\Temp\Install\TradingFlow.exe"  # 对安装后的 exe 冒烟
powershell -ExecutionPolicy Bypass -File scripts\test_installer.ps1             # 静默安装→冒烟→卸载/数据保留（本环境 HKCU 受限，未通过）
powershell -ExecutionPolicy Bypass -File scripts\test_installer.ps1 -Keep -WaitSec 180

# --- 清理 / 图标 ---
powershell -ExecutionPolicy Bypass -File scripts\clean.ps1                      # 清 build/dist/release 产物；保留 var/.venv/.tools/docs\images
pwsh -File scripts\clean.ps1 -IncludeData                                      # 同时删源码运行数据 var\（先备份）
pwsh -File scripts\clean.ps1 -All                                              # 另清 .pytest_cache 与 __pycache__
.\.venv\Scripts\python.exe scripts\make_icon.py                                # 重新生成 assets 图标（仅改图标脚本时）
```

- `build_all.ps1` 会先跑 `pytest -q`；失败即中止构建。随后依次生成绿色目录、安装源、便携 zip、Inno 安装包、**源码包 `TradingFlow-1.0.0-source.zip`**，运行 `verify_dist.py`（4 个目标：portable + installer-src + 便携 zip + 源码 zip），并生成 `release/SHA256SUMS.txt`（含 zip / Setup / exe / 源码包），最后提示下一步冒烟/安装测试。
- `build_portable.ps1` 会**先清理** `build/`、`dist/`、`release/TradingFlow-portable`、`release/TradingFlow-installer-src` 与旧 zip；用 `-KeepBuild` 可保留 `build/`/`dist/`（PyInstaller 仍 `--clean`）。不要手工删除/覆盖 `release` 中最终产物。
- `clean.ps1` 默认**不删除** `var/`、`.venv`、`.tools`、源码与 `docs/images/`；`-IncludeData`/`-All` 请确认已备份。
- 构建后请保留 `release/RELEASE_NOTES-1.0.0.md` 与 `release/SHA256SUMS.txt` 作为发布说明与校验依据。

## 4. PyInstaller 配置（`packaging\tradingflow.spec`）

**产物**：`dist\TradingFlow\TradingFlow.exe` + `dist\TradingFlow\_internal\`（onedir，`console=False`，`contents_directory="_internal"`）。

| 项 | 说明 |
|---|---|
| 入口 | `main.py`（含 `--indicator-worker` 早退与原生窗口/API 模式分发） |
| 资源（datas） | `config\`、`docs\`、`examples\`、`assets\`（一起打进 `_internal\`；`resource_root = sys._MEIPASS`）。**v2 新增 `config/instruments.json`（2,135 目录）必须随包**；`*.local.json`（`secrets.local.json`/`ai.local.json`）绝不入包。**不再打包 `web\`**，构建脚本与 spec 都会检查 `_internal\web` 不存在 |
| 排除的内部文档 | `docs/contracts.md`、`docs/ui-brief.md`（历史内部契约，不再随包；如已不存在则无影响） |
| 排除的文件 | `secrets.local.json`、`*.local.json`、`.env`、`*.pyc/pyo`、`*.log`、`*.jsonl`、`*.tmp`、`Thumbs.db` 等 |
| 隐藏导入 | `collect_submodules("tradingflow")`（覆盖延迟导入的 `native/`、`indicators.worker` 等）+ `collect_submodules("websockets")` + `PySide6.QtCore`、`PySide6.QtGui`、`PySide6.QtWidgets` |
| Qt 收集 | PySide6 / Qt 运行库、`platforms\qwindows.dll`、样式/图片插件等由 PyInstaller 的 PySide6 hooks 收进 `_internal\PySide6\`；构建脚本会强制检查 `_internal\PySide6`、`Qt6Core.dll`、`Qt6Gui.dll`、`Qt6Widgets.dll`、`qwindows.dll` 存在 |
| 排除的 Qt Addons | 只使用 QtCore/QtGui/QtWidgets；显式排除 WebEngine、WebChannel、WebView、Quick/QML、Qt3D、QtCharts、QtGraphs、Multimedia、Pdf、Sql、NetworkAuth、Svg、OpenGL、PrintSupport 等未使用模块（避免体积膨胀与误打包浏览器内核） |
| 排除的通用依赖 | `tkinter/tcl/tk`、`numpy/pandas/matplotlib/scipy/PIL/cv2`、`torch/tensorflow`、`PyQt5/PyQt6/wx`、`pytest`、`PyInstaller`、`setuptools/pip/wheel`、`IPython/jupyter` 等 |
| 版本/图标 | `assets\tradingflow.ico`、`packaging\version_info.txt`（1.0.0.0） |
| 控制台 | `console=False`：无控制台窗口；未捕获异常写入 `<data_dir>\logs\fatal.log` 并弹 MessageBox |
| 压缩 | `upx=False`；strip 关闭（避免 Qt DLL 被误处理） |

构建脚本在 PyInstaller 之后再次校验 `_internal\config\app.json`、`_internal\config\ui.json`、`_internal\PySide6`，并检查未误打入 `Qt6WebEngine*`/`Qt6Quick*`/`Qt6Qml*`/`Qt63D*`/`Qt6Charts*` 等 Addon。**如果未来原生 UI 引入新 Qt 模块（如 QtSvg），必须同步从 spec 的 `_QT_UNUSED_ADDONS` 移除，否则导入会失败。**

## 5. 发布目录结构

> 以下为 **V5.5 未来构建目录**；当前 `release/` 仍为旧 `PolarisQuant-*` 签名产物，TradingFlow 新产物尚未生成。

构建脚本组装两份目录（`build_portable.ps1` 的 `Assemble-Release`）：

```
release/
├─ TradingFlow-portable/               # 绿色版（解压即用；带 .portable 标记 → 数据写 <app>\data）
│  ├─ TradingFlow.exe                  # 原生窗口可执行文件（windowed）
│  ├─ _internal/                        # Python 运行时 + PySide6/Qt + 资源
│  │  ├─ PySide6/…                      # Qt6Core/Gui/Widgets.dll、platforms\qwindows.dll、styles/images 插件…
│  │  ├─ config/                        # 配置模板（首次启动复制到数据目录）
│  │  ├─ docs/                          # 含 01–07 与 docs/images 截图（README.md + 01..48 PNG）
│  │  ├─ examples/                      # 示例指标/插件/方案/凭证占位（不会自动加载）
│  │  ├─ assets/                        # 图标/品牌图
│  │  └─ base_library.zip 等 Python 运行时
│  ├─ config_template/                  # 模板的方便查看副本（与 _internal\config 同源；不含密钥）
│  ├─ examples/                         # 示例的顶层副本（与 _internal\examples 同源）
│  ├─ docs/                             # 用户文档（01–07、images/）
│  ├─ logs/                             # 占位目录（README.md 说明实际日志在数据目录）
│  ├─ assets/                           # 品牌资源（README 内嵌图使用）
│  ├─ README.md / QUICKSTART.md / 使用说明.txt / RISK_DISCLOSURE.md / LICENSE.txt
│  └─ .portable                         # 便携标记（安装源目录没有此文件）
├─ TradingFlow-installer-src/          # 安装源（不含 .portable → 数据写 %LOCALAPPDATA%\TradingFlow）
├─ TradingFlow-1.0.0-win64-portable.zip
├─ TradingFlow-Setup-1.0.0-win64.exe   # 需 Inno 编译成功；否则以实际 release 为准
├─ TradingFlow-1.0.0-source.zip         # 源码包（源码/配置模板/示例/测试/构建脚本/文档；供维护与二次开发）
├─ TradingFlow-1.0.0-win64-portable.zip.sha256  # 单文件校验（随构建生成）
├─ SHA256SUMS.txt                       # 汇总校验和（zip / setup / exe / 源码包；以它为准）
└─ RELEASE_NOTES-1.0.0.md               # 发布说明（最终哈希/大小/已知限制）
```

- **模板实际来源**：`paths.py` 用 `resource_root/config`（冻结版即 `_internal\config`）作为模板；`config_template/` 是给用户查看/比对的副本。首次启动 `bootstrap_runtime()` 把 `_internal\config` **只补缺、不覆盖**地复制到 `<data_dir>\config`。用户修改的是数据目录里的副本，不是 `_internal\config` 或 `config_template`。
- 绿色版不写注册表；安装版写每用户安装信息（HKCU）与快捷方式（如勾选）。两者数据目录不同；**卸载默认保留 `%LOCALAPPDATA%\TradingFlow`**。
- 发行包中**不应存在**：`secrets.local.json`/`*.local.json`、`.env`、`tests/`、`.tools/`、`.venv/`、`var/`、`data/`、`*.jsonl`、`*.log`、旧 `web/`、旧截图/QA 目录、`docs/contracts.md`、`docs/ui-brief.md`、构建日志与旧版本产物。

### 5.1 源码包（`TradingFlow-1.0.0-source.zip`）

面向“保留源代码，便于日后维护和拓展功能性”：源码包与运行发行包分开，**运行程序不需要源码**。

- **生成**：`scripts\build_source_zip.py`（仅标准库）；`build_all.ps1` 会在安装包之后调用它并纳入 verify 与 `SHA256SUMS.txt`；`verify_dist.py` 校验其白名单/必需项/排除项。
- **顶层目录**：`TradingFlow-1.0.0-source/`，附 `SOURCE_MANIFEST.txt`。
- **包含**：`tradingflow/`（含 `native/` 与 v2 的 `symbol_browser.py`/`card_windows.py`、`services/{instrument_catalog,exchange_settings,ai_analysis}.py`，**v3 的 `indicator_dialog.py` + `chart.py` 本地指标/价格范围实现**，**v4 的 `indicators/custom_formula.py`、`services/ai_studio.py`、`native/{studio_graph,studio_ai,ai_indicator_dialog}.py`**、**v4.1 扩展的 `studio.py`/`order_panel.py`/`factors/engine.py`/`okx.py`/`live/engine.py`**）、`main.py`、`config/`（模板，含 `instruments.json` 与 v3/v4 `ui.chart` 键）、`examples/`、`tests/`（含 `test_v2_backend.py`、`test_hedge_engine.py`、`test_transport_proxy.py`、`test_ai_studio.py`、`test_formula_factor.py`、`test_leverage_sync.py`、`test_factor_library.py`）；**v4.2 的 `factors/library.py`**、`scripts/`（含 `build_source_zip.py` 本身与 dev/build/verify/smoke 等）、`packaging/`（spec / `.iss` / 版本资源 / `LICENSE.txt` / 中文 `.isl`）、`docs/`（01–07 + `images/` README 与 **41 张截图**）、`assets/`、`requirements.txt`、`requirements-runtime.txt`、顶层 README/QUICKSTART/使用说明/RISK_DISCLOSURE、`.github/`、`.gitignore`；**v4.3 新增 `tradingflow/datasources/okx_source.py`、`tests/test_okx_datasource.py`、`tests/test_backtest_live_sync.py`**；**v4.5 新增 `tests/test_logging_buffer.py`（`tradingflow/logging.py` 缓冲写盘）**；**v5.0 新增 `tradingflow/indicators/pine_engine.py`、`community.py`、`community_library.json`、`tradingflow/factors/formula_library.py`、`tradingflow/klines_cache.py`、`docs/CUSTOM_INDICATORS_GUIDE.md` 与 6 个 v5 测试文件**。
- **不包含**：`.venv/`、`.tools/`（含 Inno Setup 6 便携安装器/编译器、innounp）、`build/`、`dist/`、`release/`、`var/`、`data/`、`factor_library/`、`qa/`、`screenshots/`、`*.jsonl`/`*.log`、`__pycache__`/`.pytest_cache`、`secrets.local.json`/`*.local.json`/`.env*`（仅保留 `examples/secrets.local.example.json` 示例）、构建机状态/用户数据。
- **使用**（详见包内 `SOURCE_MANIFEST.txt`）：
  ```powershell
  Expand-Archive .\TradingFlow-1.0.0-source.zip -DestinationPath D:\TradingFlow-src
  cd D:\TradingFlow-src\TradingFlow-1.0.0-source
  python -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -r requirements.txt
  .\.venv\Scripts\python.exe main.py                  # 原生窗口；数据 var\
  .\.venv\Scripts\python.exe -m pytest -q             # 离线测试
  powershell -ExecutionPolicy Bypass -File scripts\build_all.ps1   # 重建绿色版/安装包/源码包
  ```
- **构建工具自备**：源码包**不包含** Inno Setup 6（`.tools\InnoSetup`）与 `.venv`。重建安装包需自行安装 Inno Setup 6（`ISCC.exe` 在 PATH/标准目录，或 `-Iscc <path>`；`scripts\setup_innosetup.ps1` 可准备便携安装器）；无 ISCC 时 `scripts\build_all.ps1 -SkipInstaller` 只出绿色版 + zip + 源码包。`Pillow` 仅 `scripts\make_icon.py` 需要。
- **二次开发**：从 `docs/01-architecture.md`、`02-modules.md`、`03-extension-interfaces.md`（适配器/数据源/外部指标/方案）、`05-add-exchange.md`、`06-add-factor.md`、`07-packaging.md` 入手；示例在 `examples/`；开发命令 `scripts\dev.ps1`。源码包**不包含**最终发布产物（需按 07 重建）。

## 6. Inno Setup 安装包（`packaging\TradingFlow.iss`）

- 安装包名称：`TradingFlow-Setup-1.0.0-win64.exe`；输出目录 `release\`；AppId 固定（升级/卸载识别），**不要随意修改 AppId**。
- 每用户安装：`PrivilegesRequired=lowest`（无需管理员），默认 `{autopf}\TradingFlow`（非管理员映射到 `%LOCALAPPDATA%\Programs\TradingFlow`），可在向导中修改；中文向导（`ChineseSimplified.isl`）；包含许可（`packaging\LICENSE.txt`）；可选桌面快捷方式（默认勾选）。
- 开始菜单：`TradingFlow`、`使用说明`、`风险提示`、`卸载 TradingFlow`；`[Run]` 可勾选安装后启动（静默安装不启动）。
- 安装源 `release\TradingFlow-installer-src` 由 `build_portable.ps1` 组装（不带 `.portable`）；`build_installer.ps1` 会先校验安装源与 ISCC 可用性，再调用 Inno 编译，并校验产物、生成 SHA256。
- 卸载：开始菜单/Windows 设置 → 应用 → 卸载；卸载只移除安装目录、快捷方式与安装目录 `logs` 占位，**保留 `%LOCALAPPDATA%\TradingFlow` 用户数据**（配置/方案/回测/日志/插件）。如要彻底清理需备份后手动删除数据目录。
- **安装/卸载验收未完成**：本环境 HKCU 被拒，`scripts\test_installer.ps1` 无法完成“静默安装 → 原生窗口/API 冒烟 → 卸载 → 用户数据保留”的全流程验证（失败记录与原因见 §11）。**不要把它当作安装包已通过验收的声明**；使用前请在测试机/虚拟机验证。
- 未签名的安装包/exe 会触发 SmartScreen 提示；发布时提供 SHA256 并建议用户核对。不要关闭安全软件运行来源不明的文件。

## 7. 排除清单与发布校验（`scripts\verify_dist.py`）

`verify_dist.py` 是离线、只读、无第三方依赖的校验器，可检查发布目录、便携 zip 与**源码 zip**（`release\TradingFlow-*-source.zip`）；不传参数时自动检查 release 下已有产物（含源码包）：

- **必需项**：`TradingFlow.exe`、`_internal\`、`_internal\PySide6\`、Qt 运行库（`Qt6Core/Gui/Widgets.dll`）与 `qwindows.dll`、`_internal\config\{app,ui}.json` 与 **`config/instruments.json`**（`config_template\instruments.json` 同步）、`config_template\`、`examples\`、`logs\`、`docs\`、`docs\images\`（**41 张**：`01`–`30`，v2 新增 10–14、v3 新增 15–17、v4 新增 18–25、v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41、v4.3 37–40、v4.4 41、v4.2 31–36、v4.3 37–40、v4.4 41）、顶层文档（README/QUICKSTART/使用说明/RISK_DISCLOSURE/LICENSE）等；`portable` 目录必须有 `.portable`，`installer-src` 不得有。
- **禁止项**（运行时发行包）：真实/本地凭证（`secrets.local.json`、`*.local.json`、`.env`）、`.tools/`、`.venv/`、`tests/`、`var/`、`data/`、`*.jsonl`、`*.log`、`*.pyc`、`*.sqlite3`、旧 `web/`/`_internal/web/`、旧截图/QA 目录、未使用的 Qt Addons（WebEngine/Quick/QML/3D/Charts 等）、旧版本产物/旧哈希相关文件等。
- **内容扫描**：对高置信度密钥模式做通用扫描（脚本本身不内置真实 key）；可用 `--extra-fragment`（或环境变量 `TRADINGFLOW_VERIFY_FRAGMENTS`）追加你自己的敏感片段检查；**不要把真实 key 写进脚本/命令历史/文档**。
- **zip 完整性**：CRC 校验、路径穿越检查、单一顶层目录 `TradingFlow-portable/`、`.portable` 标记、必需文件存在。
- **源码包校验（`TradingFlow-*-source.zip`）**：顶层目录 `TradingFlow-1.0.0-source/`；必需源码/脚本/文档（`tradingflow/` 含 v2 `symbol_browser.py`/`card_windows.py`/`services/{instrument_catalog,exchange_settings,ai_analysis}.py`、**v3 `indicator_dialog.py`/`chart.py`**、**v4 `indicators/custom_formula.py`、`services/ai_studio.py`、`native/{studio_graph,studio_ai,ai_indicator_dialog}.py`**、`main.py`、`tests/` 含 `test_v2_backend.py`/`test_hedge_engine.py`/`test_transport_proxy.py`/`test_ai_studio.py`/`test_formula_factor.py`/`test_leverage_sync.py`/`test_factor_library.py`；`tradingflow/factors/library.py`、`scripts/` 含 `build_source_zip.py`、`packaging/`、`docs/` 含 **41 张截图**、`config/instruments.json`、`tradingflow/datasources/okx_source.py`、`tests/test_okx_datasource.py`、`tests/test_backtest_live_sync.py`、`tests/test_logging_buffer.py`、`tradingflow/indicators/pine_engine.py`、`community.py`、`community_library.json`、`tradingflow/factors/formula_library.py`、`tradingflow/klines_cache.py`、`docs/CUSTOM_INDICATORS_GUIDE.md`、`tests/test_pine_indicators.py`、`test_community_indicators.py`、`test_custom_indicator_v5.py`、`test_builtin_v5.py`、`test_factor_formula_library.py`、`test_factor_community_call.py` 等）存在；**禁止** `.venv/`、`.tools/`、`build/`、`dist/`、`release/`、`var/`、`data/`、用户数据/密钥/日志/缓存；`tests/` 在源码包中必需（与发行包相反）。
- 退出码：`0` 通过；`1` 存在问题；`2` 参数/读取异常。`--quiet` 只输出错误/警告与最终结论。

发布前至少执行：

```powershell
.\.venv\Scripts\python.exe scripts\verify_dist.py    # 自动检查 release 下现有产物
# 或明确指定：
.\.venv\Scripts\python.exe scripts\verify_dist.py release\TradingFlow-portable release\TradingFlow-installer-src release\TradingFlow-1.0.0-win64-portable.zip release\TradingFlow-1.0.0-source.zip
```

> 校验通过 ≠ 功能验收通过：仍需 §8 的冒烟与 §9 的安装测试（在可用环境）以及人工桌面验证。

## 8. 冒烟测试（`scripts\smoke_test_dist.py` / `smoke_test_dist.ps1`）

针对**真实绿色版 exe**（默认 `release\TradingFlow-portable\TradingFlow.exe`），不联网、不使用真实凭证、在临时数据目录中运行：

- **A. 无界面自动化 API 模式**（`--no-open --port <随机空闲> --data-dir <临时目录>`）：
  1. 轮询 `/api/health`，校验 `/api/bootstrap`、`/api/snapshot`；
  2. 确认根路径返回 **API-only JSON**（无 Web 页面/静态资源）；`/api/orderflow` 已移除（404）；
  3. 校验 `/api/klines`、`/api/orderbook`、`/api/trades`、`/api/sparklines`、`/api/config/ui`（MT5 主题/ui 配置）；
  4. 运行当前 active 方案的回测（内置指标）；
  5. 直接调用 exe 的 `--indicator-worker`，校验外部 Python 指标 worker（如 `liquidity_pulse`）；
  6. 导入 `examples` 的示例方案并回测；
  7. Paper 安全流程：未 armed 开仓 409 → 输入确认短语武装 → 限价挂单/撤单 → 市价开多 → 持仓 → 平多 → 关闭总开关；
  8. 切换回测/实盘模式并验证安全闸门复位；
  9. `/api/shutdown` 正常退出；校验数据写入临时目录、发布目录未生成 `data/`、无 `secrets.local.json`。
- **B. 原生窗口模式**（默认启动，不带 `--no-open`）：启动真实 exe，确认进程存活、主窗口/“原生桌面界面已启动”日志出现、**不开放 API 端口**；用 Win32 `WM_CLOSE` 关闭窗口，确认进程正常退出（退出码 0）、无 `fatal.log`。若测试环境无交互桌面，可加 `--skip-native` 跳过（交互桌面视觉验证由维护者人工确认）。
- 常用参数（`smoke_test_dist.ps1`）：`-Exe <path>`、`-DataDir <dir>`、`-Timeout 90`、`-NativeTimeout 60`、`-KeepData`、`-SkipNative`。

> 冒烟覆盖的是 **Paper + Synthetic** 路径；**不**覆盖 OKX 私有交易/真实下单、AI 真实模型（v4.1 已另用用户/lead 自配模型验证部分 AI 路径；v3.2 真实 live 只读探测另行实测，未下单），也不覆盖安装/卸载（OKX 公共只读行情另做真实接口实测；v2 目录/设置/AI/延迟由 `test_v2_backend.py`、`.tools` 自测与人工验证覆盖）。结果以当次运行输出为准；如失败，脚本会打印具体 check 与日志路径。

## 9. 安装包验证（`scripts\test_installer.ps1`）

设计流程（在可用的交互式 Windows 环境）：

1. 静默安装到临时目录（每用户；不建快捷方式/不自动启动）；
2. 检查安装文件清单（`TradingFlow.exe`、`_internal\PySide6\…\qwindows.dll`、`_internal\config`、`docs\images` 等）；
3. 启动已安装 exe：`--no-open --port <随机端口> --data-dir <临时目录>`，跑 API/回测/Paper 冒烟；再以默认方式启动原生窗口并关闭；
4. 校验默认数据目录 `%LOCALAPPDATA%\TradingFlow` 的创建与写入；
5. 静默卸载，确认安装目录/快捷方式被移除，**用户数据目录保留**（除非另有约定）。

参数：`-Installer <path>`、`-Keep`、`-WaitSec 180`。

**本环境结论：安装/卸载/数据保留未验收（最终测试 exit 1：79 PASS / 1 FAIL，仅“静默安装退出码为 0”失败）**。Inno 安装日志确认：`RegCreateKeyEx` 失败，错误代码 5（拒绝访问）——无法创建 `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\{B3D1D8B7-1D1E-4C5B-9D4E-7A2A1F6C9B10}_is1` → 安装退出码 4 → 自动回滚；`reg add HKCU\Software\TradingFlowProbe /f` 同样被拒（环境级 HKCU 写入受限，不是安装脚本错误）。

- **安装包载荷（innounp 解包）已冒烟通过**：HKCU 被拒后，`test_installer.ps1` 改用 innounp 解包安装载荷 → 文件清单 PASS（exe / PySide6 / qwindows / Qt6Core-Gui-Widgets / ui.json / docs / config_template / 无 web / 无 `.portable` / 无 secrets）→ 对解包后的 exe 做完整 smoke（含原生窗口启动，约 24s）→ 校验默认数据目录重定向 `%LOCALAPPDATA%\TradingFlow`；这些载荷检查通过（**不代表安装器可用**）。
- 载荷校验模式**不执行卸载**；安装向导流程、卸载程序、快捷方式、HKCU 卸载信息、卸载后数据保留均**尚未实际验证**。脚本以 exit 1 结束并明确“安装/卸载未验收”；**不要声称安装包已经验收通过**。
- 绿色版是当前更可靠的交付形态（解压即用、不写注册表）；即使安装失败，也不影响绿色版的运行与校验。
- 若你的环境允许当前用户写 HKCU，可在测试机/虚拟机重跑 `scripts\test_installer.ps1` 复核静默安装→冒烟→卸载→数据保留，并记录结果与哈希。

## 10. 发布前检查清单（维护者）

- [ ] `tradingflow/version.py` 与 `packaging/version_info.txt`、`packaging/TradingFlow.iss` 的版本一致（当前 1.0.0）。
- [ ] `.venv` 中 `PySide6==6.8.3`；`requirements*.txt` 已固定版本；`pip check` 无冲突。
- [ ] `pytest -q` 全绿（以当次输出为准）；`tests/test_extensions.py` 19 passed；未跳过关键安全用例。
- [ ] 原生 UI 人工走查：启动、K线连续缩放/Shift+滚轮/右侧价格轴滚轮调 K 线高度/XY 拖拽/重置、K线↔深度图、来源标注、下单二次确认、实盘总开关/自动交易/环境闸门、模式切换、因子工坊保存并回测、回测报告、收藏、设置、帮助、日志。
- [ ] 深度图/盘口来源标注实测：OKX 公共只读（真实）、Paper、回测；确认没有足迹/热力入口。
- [ ] `build_all.ps1` 通过；`verify_dist.py` 对 portable / installer-src / 便携 zip / **源码 zip** 全部通过（无密钥/旧 Web/测试/日志）；源码包已生成且排除 `.venv`/`.tools`/`build`/`dist`/`release`/用户数据/密钥。
- [ ] `smoke_test_dist.ps1` 通过（至少 `-SkipNative` 的 API 冒烟；有桌面时含原生窗口启动/关闭）。
- [ ] 安装/卸载：若本环境 HKCU 受限无法验证，**在测试机验证并如实记录**；未验证前不要宣称通过。
- [ ] OKX 验证范围如实声明：公共只读行情已实测；真实 live 只读已实测（v3.2，未下单）；真实下单/私有交易、真实 set-leverage 未验收；AI 真实模型已验证部分路径（AI 自定义指标/回测分析/formula 因子；AI 优化实模已实测通过）；安装/卸载未在本环境验收。
- [ ] `release/SHA256SUMS.txt` 与 `RELEASE_NOTES-1.0.0.md` 已写入最终哈希/大小/已知限制。
- [ ] `docs/images/README.md` 与 **48 张**截图落盘（01–48；v2 10–14、v3 15–17、v4 18–25、v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41、v4.6 42、**v5.0 43–47、v5.1 48**：`43-community-indicators`、`44-pine-supertrend`、`45-indicator-editor`、`46-factor-formula-editor`、`47-factor-formula-library`、`48-factor-edit-link`、`37-backtest-live-sync`、`38-all-history`、`39-all-history-loading`、`40-all-history-replay`、`41-backtest-16000`、`42-annualized-return`）、文件名与文档引用一致；截图脱敏/演示标注（11 dummy 凭证；13/18/21/22/26/27 mock/本地演示；24/29/30 合成 OKX snapshot/模拟权限错误；31–33/35–36/38–40 测试夹具；34 真实 MainWindow 合成/Paper 夹具；37/41 真实 OKX 公共行情夹具；38–40 测试夹具）；v5.0 将 `verify_dist.py.EXPECTED_DOC_IMAGES` 更新为 **47 张**（packaging）（lead 已告知 packaging；构建前核对）。
- [ ] **v5.1 走查**：`[st, dir] = ta.supertrend(factor, atrPeriod)` 官方样例/元组错误/方向（-1 升/+1 降）/warmup 9 根/与显式&社区 `st` 逐值一致/参数顺序；`x=ta.supertrend(...)` plot None；公式单个比较（1/0、None 传播、拒绝逻辑/链式/三元）；运算符卡 12 个；因子公式页 v5.1 布局/新按钮；FactorEditDialog↔公式页联动（8 原始数据/社区下拉/`保存到公式库`/`在因子公式页中打开…`→`保存并添加为因子`/`更新当前因子`）；46/47 重拍+48；515/788/165/381/48。
- [ ] **v5.0 走查**：自定义指标中心 3 Tab / 社区 23 条 / Pine v6 子集（含 SuperTrend 显式 ATR bands、拒绝 `ta.supertrend`/动态色）/ JSON 单对象+`{indicators}` 批量导入 / AI auto·pine·json+修复 1 次 / 内置 43+副图 8；因子公式页原始数据+函数+社区卡片、校验/预览/保存/载入/加入方案、公式库独立于 factors.json；`community(...)` args 字面量/输出/范围/错误；回测本地优先+开始/结束时间+下载同步+本地数据状态、仅已收盘（`excluded_unfinished_bars`）、区间 10–16000；K 线缓存路径/增量/TTL/256MB；4h/6h/12h 并行、9000×4h 热 <5s/回测 <30s 目标；截图 43–47。
- [ ] **v4.6 走查**：年化公式/边界（<1 天→—、final≤0→-100%、invalid→null）；long/short 盈亏/胜率/合计=net_profit、**空仓=空头持仓 short**；旧结果回退（`scheme_1196c9` 旧存）；12 卡顺序与 sub（年化 `按 365 天/年 · 近 1500 天`、多仓 `多单 28 笔 · 胜率 53.57%`、空仓 `空头持仓 30 笔 · 胜率 53.33%`）；1536/1366/1180 不溢出；报告/AI prompt/导出/Toast/侧栏；真实示例 9000×4h、58 笔、+8.7969%、年化 +2.0730%、period 1499.8333 天；截图 42；pytest 400 passed。
- [ ] **v4.5 走查**：`test_logging_buffer.py` 4 + `test_backtest_live_sync.py` 缓存复用 1；`pytest 398/77.40s`；真实 16k×4 首跑 88.5s/再次 20.7s/174 笔/-3.0553%；引擎 124.5→14.9s；日志 64KB/≥64 条/0.5s/ERROR/query/close/轮转不变；缓存 TTL 300s（`history_cache_ttl_sec`/0 关闭/32 条/同 bars/换 bars 不复用/日志命中）；GPU 未启用（无 CUDA/nvcc/CuPy/PyTorch、PyOpenCL 未成）；41 图不变；旧 166.7/184.5s 保留参照。
- [ ] **v4.4 走查**：`K线数量` 50–16000（步进 100）、预设 90/180/365 天 + `16000 根（最大）`、`16000` 匹配最大预设/`16001` UI clamp、后端 `16001` INVALID_ARGUMENT；`16000` 结果 bars/报告 `区间 … · 16000 根`；并行阈值 8000（16000 根 15m 8 窗/约 161 请求；4h/1d 串行）；真实 4 标的 16k 回测 184.5s/330 笔/-5.2851%/warnings 13；1d 约 2552 根按可用；1m/5m 慢；非 OKX 合成 16000；全部历史/ backtest_chart_bars 1500 独立；并发大回测/全量 50011 风险；截图 41。
- [ ] **v4.3 走查**：回测同步实盘 OKX（`btDataSourceLabel`/`btLiveSyncBadge`、顶栏/页脚/ popout、旧 synthetic 历史仍合成、`backtest.json.source` auto/synthetic/okx、Paper 回退 synthetic、深度图仍模拟盘口、AI prompt/报告 source）；全部历史（`chartAllHistoryBtn`、`bridge.klines(...,"all")`、5000/12345/300k 上限、加载中/已加载 badge、保留旧图/暂停 live、900s/失败/空重试、关闭重拉、`reset_view` 保留、切标的周期模式深度图退出、与倒放兼容）；截图 37–40。
- [ ] **v4.2 走查**：`因子库`（AI 生成自动入库、搜索/批量保存/添加/同 id 冲突后缀/编辑/删除/库与方案独立、500/4096/损坏备份/重启保留）；`图形化多选右键`（多选序号、右键仅已选卡片、2 因子 6 比较、3+ AND/OR、占位阈值、追加根、取消不改、未保存提示）；`回测范围`（1/3/7/14/30/90/180/365 + 16000 根（最大）预设换算、50–16000、默认 600、预计区间、结果实际区间、历史不重置、空态）；`倒放`（600ms、0.5/1/2/4×、最少 12、暂停/单步/最早/退出、浮层、回测标记 cutoff 3/6→6/6、指标重算、价格 visible→locked、live 暂存、auto-exit、Esc/深度图）；截图 31–36。
- [ ] **v4.1 走查**：`AI 生成因子`（未配置/本地演示/mock/ rationale+warnings+公式预览/可手改/只填表不自动保存/添加后保存）；`kind:"formula"`（安全 DSL、engine 校验/计算/回测/信号/图形/因子卡 `自定义公式`+`AI 生成`/`本地演示`、旧因子流程不变、AI 优化兼容保留）；`选择杠杆` 弹层（快捷倍数按 max 过滤/自定义整数/当前高亮/只读 Key 内联权限错误/失败保留旧 map/Paper 5× 不发请求/回测与仅行情禁用/成功后即时刷新/真实 set-leverage 未执行）；截图 26–30。
- [ ] **v4 走查**：`AI 优化`（未配置提示/本地演示/提案 diff/应用到草稿保留 id/不保存不回测）；`图形化关联`（第 4 Tab、拖因子/叶子、ALL/ANY/NOT、Inspector、嵌套、实时同步 signals/JSON/统计、保存校验）；`AI 自定义指标`（入口、描述 4–500、AI 未配置指引、本地演示/3 本地示例、预览/添加/启停删/持久化、安全 DSL 拒绝恶意表达式、overlay/oscillator 绘制/图例/悬停、不改 locked）；**杠杆同步**（`get_leverages`/30s 缓存、`leverage_map`/约 20s、真实只读 3×、账户区/下单票/最大杠杆列/保证金、Paper 5×、失败保留旧值）；截图 18–25 更新。
- [ ] **v2 人工/脚本走查**：`全部标的 2,135`（搜索/类型/自选筛选、双击激活并入自选、重启恢复）、非交易标的仅行情且按钮禁用、设置→交易所 API（Paper 测试连接、保存/切换、回测仅保存、live 解除武装）、设置→智能体 API + 回测 `AI 分析`（未配置指引、mock 成功报告、复制/保存）、7px 分隔条 + dock 330/回测 380、各卡 `⧉ 独立窗口`/收回、右下延迟角标（OKX/Paper/回测/无值）；截图 10–14 与 01/02/04/06/08/09 更新。
- [ ] **v3 图表走查**：默认 `price_range_mode=locked` 下横向拖拽/时间滚轮 K 线高度不变（`all` 全部数据固定/`visible` 旧行为可切）；Y 轴滚轮缩放/Y 拖拽/双击重置仍正常；悬停 OHLC 随 bar 更新、未完成最后一根无“收”且标 `未完成 · 形成中`（回测正常）；主图 MA/EMA/BOLL 与副图 MACD/RSI/KDJ/ATR/无、参考线/`—`；`⚙ 指标`→`指标设置` 校验/恢复默认/取消/应用/应用并关闭/持久化；设置图表页与帮助说明；截图 15–17 与 01/08 新版。
- [ ] 文档自查：无旧 Web/浏览器/Edge/Chrome/足迹/热力/orderflow 等残留（“已移除/不依赖浏览器”的否定说明可保留）；命令/路径/版本与最终实现一致。
- [ ] **V5.2.1 优化计划实施状态**：代码完成、自动化回归中、**未打包，最终打包等待指令**；`release/` 旧签名产物/旧发布说明未改；不声明新哈希/新大小；48 图不变。
- [ ] **网络验收诚实**：最终直连三区域 P50 约 1801.8–1811.6ms，确认 DNS 污染 + 直连 TLS/路由拦截，**P50≤200/P95≤400 未达标**；不能放大 deadline 伪装。
- [ ] 未把 `secrets.local.json`、`var/`、`data/`、`.tools/`、内部契约/QA 产物打进发行包；源码包不含 `.venv`/`.tools`/构建产物但包含 `tests/`、`scripts/`、`packaging/`、`docs/` 与 `SOURCE_MANIFEST.txt`。

## 11. 构建验证记录

> **上一轮完整构建（v1，2026-12-25）：`build_all.ps1` exit 0；verify 4 目标 / 0 error / 0 warning；smoke 58 PASS / 0 FAIL；pytest 232 passed。** v2/v3 变更（全量标的目录、交易所/智能体 API + AI 分析、独立窗口/延迟、**v3 价格范围/悬停 OHLC/本地指标与指标设置**、17 张截图）后的**最终构建由 packaging 复跑**；**最终产物、verify/smoke 结果、精确大小与 SHA256 以 `release/RELEASE_NOTES-1.0.0.md` 与 `release/SHA256SUMS.txt` 为准**。下表保留 v1 基线（结构性结论仍适用），v2 功能验证见 §11.1、v3 见 §11.2。本文只写约数，不写死哈希/字节数/耗时。

| 项目 | 结果 | 证据/说明 |
|---|---|---|
| `pytest -q` 离线测试 | **v5.5 第二轮解耦后 1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**（此前与 pytest 并发时曾 914/915，T18 单跑 104/104 后重跑通过） | `build_all.ps1` 内执行；最终输出以当次 `build/pytest.log` 为准；历史版本数字见下方各节 |
| 扩展点 | 通过（19/19） | `tests/test_extensions.py`：外部指标三协议、数据源/适配器插件热加载、配置热重载 |
| OKX 适配器测试 | 离线通过；公共只读已实测；**v3.2 真实 live 只读已实测（未下单）**；**v4 杠杆只读实测 3×（未下单）** | `tests/test_okx.py` **58**（v3.1 +5）、`test_hedge_engine.py` **13**、`test_transport_proxy.py` **9**、`test_leverage_sync.py` **17**；真实公共只读行情已实测（2,135 目录、SPOT/SWAP/FUTURES）；**v3.2 真实 live 只读探测**：自动代理 `127.0.0.1:7897`、真实账户 `pos_mode=long_short` 自动识别、573 合约、只读余额/持仓成功（**未下单**）；**v4 真实账户账户杠杆只读**：6 核心 long/short 均 **3×**（`max_leverage` 目录 100×/50×）；**真实下单/资金流未验收** |
| `build_all.ps1` | **exit 0**（约 1–2 分钟） | pytest → portable/安装源/zip → Inno → 源码包 → verify（4 目标）→ SHA256 全流程成功 |
| PyInstaller（onedir，PySide6） | **成功**（约 15s） | exe 约 **2.4 MB**；`_internal` 约 **77 MB**；`qwindows.dll` 位于 `_internal\PySide6\plugins\platforms\qwindows.dll`；未用 Qt Addons 与非中文翻译已剔除 |
| 绿色版组装 + zip | **成功** | 绿色目录约 **82 MB**（204 文件）；zip 约 **36 MB**；安装源约 **82 MB**（203 文件）；精确字节数/哈希以 `release` 为准 |
| Inno Setup 6.7.4 编译 | **成功**（约 20–30s） | `TradingFlow-Setup-1.0.0-win64.exe` 约 **28 MB**；精确大小/哈希以 `release` 为准 |
| 源码包 | **生成并通过 verify** | `TradingFlow-1.0.0-source.zip`（v2 自测约 3.1 MB/145 文件；v3 增加 `indicator_dialog.py` 与 3 张截图，**约 3.5 MB/约 150 文件**；精确值以 `release` 为准）；含源码/配置模板/示例/测试/构建脚本/文档；排除 `.venv`/`.tools`/构建产物/用户数据/密钥；`tests/` 在源码包中必需；大小/哈希以 `release` 为准 |
| `verify_dist.py` | **v3 构建记录：通过：4 个目标，0 error，0 warning** | portable、installer-src、便携 zip、**源码 zip** 均通过；文本文件内容扫描；Qt 运行库/`qwindows.dll`、MT5 `ui.json`（无 footprint/orderflow）、**v3 构建时 17 张截图**（v2 10–14、v3 15–17；存在 + PNG 文件头 + `_internal/docs` 同步）、无旧 web/截图/QA 目录、无未用 Qt Addons、无密钥/本地配置/日志/pyc；源码包白名单/必需项/排除项检查。**v4.1 已将 `EXPECTED_DOC_IMAGES` 更新为 41 张（01–41，含 26–30）并把 v4/v4.1 新模块/测试加入 `SOURCE_REQUIRED_FILES`（含 `tests/test_formula_factor.py`；本机已核对）；v4.1 构建仍需复跑 verify 4 目标** |
| `smoke_test_dist.py`（经 `.ps1`） | **通过：58 PASS / 0 FAIL**（约 23s） | API：health/bootstrap/snapshot/klines/orderbook/trades/sparklines/config/ui（MT5 Light）、回测、`--indicator-worker` JSONL、liquidity_pulse、示例方案导入/回测、Paper armed/限价挂单/撤单/市价开多/平多/未 armed 拒绝/NO_POSITION、mode 切换、logs、shutdown；根路径 API-only、`/api/orderflow` 404。原生：默认启动 → 日志“原生桌面界面已启动”、Win32 枚举到主窗口、不开放 API 端口、`WM_CLOSE` 后退出码 0、无 `fatal.log`、未在程序目录生成 `data/` |
| `test_installer.ps1` | **exit 1：79 PASS / 1 FAIL**（仅“静默安装退出码为 0”失败） | HKCU `RegCreateKeyEx` 错误 5 拒绝访问 → 安装退出码 4 → 自动回滚；`innounp` 解包载荷：文件清单 PASS、完整 smoke PASS（含原生窗口）、默认 `%LOCALAPPDATA%\TradingFlow` 数据目录重定向 PASS；**卸载/数据保留未执行、未验收** |
| 安装/卸载验收 | **未完成** | 见 §9 与 `RELEASE_NOTES-1.0.0.md` §4；需在有 HKCU 写权限的测试机/虚拟机复核 |
| 文档/截图一致性 | 通过（v1 构建时点）；v2/v3 待最终构建复核 | docs 全树（7 md + images README + v4.1 当前 **30 PNG**；v2/v3/v4/v4.1 新增/更新以最终构建为准）与 release、`_internal/docs`、installer-src、zip 内嵌文件逐文件一致；zip 与 portable 目录逐字节一致 |
| release 清洁度 | 通过 | 最终 verify 前已移除一次直接启动便携 exe 留下的 `data/`；最终 release 无 `data/`、无用户数据；zip 不含 `data/` |

**最终交付哈希与精确大小**：请直接查看 **`release/SHA256SUMS.txt`**（zip / Setup / exe / 源码包 四项）与 **`release/RELEASE_NOTES-1.0.0.md`**；本文不写死哈希/字节数，避免最后一次重建后不一致。校验命令：`Get-FileHash -Algorithm SHA256 <文件>`，与该文件对照；不一致请勿运行。

**体积说明**：相比旧 Web 版，PySide6/Qt 原生版显著增大（Qt6 Core/Gui/Widgets、`qwindows.dll`、样式/图片插件、`opengl32sw.dll` 约 20 MB（无 GPU/远程桌面软件 OpenGL 兜底）及 Python 运行时随包分发）。构建已排除 WebEngine/Quick/QML/Qt3D/Charts/Pdf/Svg/OpenGL/Network/VirtualKeyboard 等未用 Addons 与非中文翻译、tkinter、numpy/pandas/Pillow 等开发/构建依赖与测试文件；最终 `_internal` 约 77 MB、解压约 82 MB、zip 约 36 MB、安装包约 28 MB、源码包约 3–3.5 MB（v2/v3 增加代码、测试与 8 张新截图，精确值以 `release` 为准）。绿色版/安装版无需 Python，因此体积不等于“多装了一个 Python 环境”的额外成本；源码包保留完整工程供维护/扩展。

### 11.1 v2 功能验证（2026-12-26，最终构建前）

- **pytest：244 passed**（旧 232 + `tests/test_v2_backend.py` 12；全套旧测试无回归）。覆盖：目录 2,135/558、搜索/筛选、混合品种、非交易标的 `INSTRUMENT_NOT_TRADABLE`、激活持久化（`runtime_state.activated_symbols`，重启恢复）、favorites 接受目录标的；交易所设置掩码/保存/环境变量优先/Paper 测试连接/回测 `applied=False`/live 切换解除武装/loopback mock 签名；AI prompt/mock 成功/usage/401/超时/`AI_NOT_CONFIGURED`/key 不泄漏；延迟字段（Paper/回测/未连接/OKX）。
- **OKX 公共只读实测**：`openapi.okx.com` 无凭证公共行情成功（`BTC-USDT-SWAP`、`BTC-USDT` 现货、`0G-USD_UM_XPERP-310905`；SPOT 15m K线 5 根/盘口 5 档/逐笔 5 笔）→ 证明 SWAP/SPOT/FUTURES 公共行情链路可用。**v3.2 真实 live 只读探测已实测（未下单）；真实下单/私有交易未验收**；当前网络慢（混合 tickers 可能 ~10s/次），OKX 延迟角标可能秒级（真实值）；Paper 约 0–16ms。
- **AI**：`analyze_backtest` 用本地 mock HTTP 验证成功路径（prompt/返回/usage/401/超时/未配置）；**真实模型已验证（v4.1：用户自配模型成功生成回测 AI 分析；AI 自定义指标 SMC 结构区块、formula 因子 `量价动量比` 亦已实测；AI 优化实模已实测通过）**；未配置路径抛 `AI_NOT_CONFIGURED` 并指引 设置→智能体 API；报告 1020×760、含模型/耗时/生成时间/合成演示数据徽标/复制/保存 Markdown。
- **设置→交易所 API**：Paper 测试连接 ok；保存 Paper `applied=True` 重启且闸门 off；回测模式保存 OKX(demo) `applied=False` 仅保存（掩码 `dumm…3456`、写 `secrets.local.json` 的 `okx_demo`/`okx_live`）；live 保存切换重启引擎并解除武装；`test_exchange_connection` 不保存、不写 secrets；**OKX 真实私有凭证测试未验收**。
- **卡片/独立窗口**：dock 默认 330、选回测报告自动 380（用户拖动后以用户为准）；四卡 `⧉` 独立窗 + Watchlist/OrderPanel/Chart reparent；回测独立窗 1360×880；7px 分隔条；布局写 `ui.layout`；重复点击聚焦已有，关闭回原布局。
- **原生交互自测（脚本，非 pytest）**：chart `run_checks` 206/206、`edge_cases` 100/100、lead interactions 14/14、Y-zoom 17/17；studio AI 71/71 + v1 166/166；**native shell v2：323/323 PASS**（T1 55 / T2–T8 152 / T9 浏览器 36 / T10 API 设置 28 / T11 独立窗拖动 37 / T12 延迟 15）。v2 功能均真联调（Paper/catalog/激活/仅行情/设置保存/独立窗/延迟）。
- **截图（v2）**：新增 `10-symbol-browser.png`、`11-settings-exchange.png`、`12-settings-ai.png`、`13-ai-analysis.png`、`14-popout-backtest.png`；`01/02/04/06/08/09` 替换为 v2 版（dock 330、类型徽标、延迟角标、AI 按钮、新设置页）。v3 新增 15–17 并再次替换 01/08，见 §11.2。

### 11.2 v3 图表功能验证（2026-12-26，最终构建前）

- **pytest 在 v3 时点仍 244 passed**（旧 232 + `test_v2_backend.py` 12；无新增 pytest，无回归）；v3.1/v3.2 新增测试后全量 **271 passed**（见 §11.3）。v3 由 `.tools` 交互自测覆盖：**shell T13 指标设置 59/59** + v2 **323/323** 回归；**T14 图表 v3 真联调断言已通过**；native shell 最终 **419/419 PASS**（01:29；UI 未改）；chart：v3_checks 197/197、run_checks 206/206、edge_cases 100/100、lead QA14 14/14、QA17 17/17；studio AI 71/71 + v1 166/166 不变。
- **价格范围**：默认 `price_range_mode="locked"`（锁定初始区间，推荐）——按打开/重置时默认可见窗口 high/low + 8% padding 锁定；仅锁定后新到达/仍在形成 bar 超出才扩展（旧历史不触发）；横向拖拽/时间滚轮不改 Y 比例、同一 K 线高度不变；`all` 全部数据固定（全部已加载 K 线 high/low + 8%）、`visible` 可见范围（旧行为）；Y 轴滚轮高度缩放 / Y 拖拽 / 双击重置语义不变；X 轴仍可拖动/缩放。测试/QA 断言 `_kline_view()` 的 `base_lo/base_hi/range_mode/base_scale/scale`、`_get_locked_range()`、截图对比同一 K 线高度。
- **本地指标**：MA/EMA/BOLL/MACD/RSI/KDJ/ATR 纯函数本地计算（OKX 公共 API 仅 OHLCV；无第三方指标请求）；默认 MA 5/10/20、EMA 12/26 关、BOLL 20×2.0 关、副图 MACD 12/26/9、RSI 14、KDJ 9/3/3、ATR 14；`indicator_snapshot` 断言数值/`None`；副图 header、参考线（RSI 30/70 + 50；MACD 零轴）与数据不足 `—`。
- **悬停 OHLC / 未完成 K 线**：`_kline_legend_rows(width, hover_idx)` 显示时间/开高低收/涨跌/振幅/量 + 指标；`is_bar_incomplete`：live 最后一根且 `confirm=0` 或 `time+tf>now` 为真 → 无“收”字段 + `未完成 · 形成中`；回测恒为 False；鼠标离开回最新。
- **指标设置**：`IndicatorSettingsDialog`（约 620×640，可滚动）MA/EMA 周期列表、BOLL 周期/倍数、副图品种与参数、价格范围、`恢复默认`/`取消`/`应用`/`应用并关闭`；校验（MA/EMA 1–8 互异 2–200；MACD 慢>快；BOLL 5–100/0.5–4.0；RSI/KDJ/ATR 2–100）、红条错误不关窗、应用即时重绘、`bridge.update_ui` 持久化 `ui.chart`；设置图表页与帮助同步说明。
- **截图 v3**：新增 `15-indicators-settings.png`（指标设置窗）、`16-indicators-chart.png`（MACD 副图 + 指标图例）、`17-hover-incomplete-ohlc.png`（悬停未完成 K 线、无“收”+ 徽标）；替换 `01-terminal.png`、`08-backtest-mode.png` 为 v3 新图；`03/05/07` 沿用、`04` 为带 AI 按钮的最新回测页、`09` 为 8 页设置；总计 **17 张**。`verify_dist.py.EXPECTED_DOC_IMAGES` 须更新为 17 张后最终 verify（packaging 负责）。
- **结论**：v3 功能均已真联调（Paper 数据/本地指标/悬停/设置保存/重绘）；OKX 公共只读实测通过（v3 时点真实 live 只读已实测（v3.2，未下单）；真实下单未验收；v3.2 已补真实 live 只读探测，见 §11.3）；图表指标仅显示/研究参考，不参与策略/回测；AI 真实模型当时未验证（v4.1 已用真实模型验证部分路径）。

### 11.3 v3.1/v3.2/v3.2b 功能验证（2026-12-26，待最终构建）

- **pytest**：v3.1/v3.2 时点 **271 passed**（`test_okx.py` 58、`test_hedge_engine.py` 13、`test_transport_proxy.py` 9；旧 244 +5 +13 +9）；**v4 新增 `test_ai_studio.py` 39、`test_leverage_sync.py` 17 → 全量 327 passed**（90.54s；见 §11.4）。所有 pytest 离线；真实网络探测单独进行。
- **OKX 双向持仓（v3.1）**：`pos_mode="auto"` 自动识别 `net_mode`/`long_short_mode`（显式配置不一致自动适配 + warning；未知模式 `ExchangeNotSupportedError`）；long_short 每单 `posSide`、不上送 `reduceOnly`，四向映射与 `position_side` 推导/`INVALID_ORDER`；`get_positions()` 两腿；手动 `open_long/open_short` 并存、`close_long/close_short`/`平多`/`平空` 只平对应腿；hedge 开仓 `position_qty`=两腿 gross；策略 `long_exit/short_exit` 只平对应腿、`allow_reversal` true 保留反向腿 / false 跳过新开、conflict 整体跳过、不自动平另一腿；protective 按 `(symbol, side)` 独立、只平命中腿；net/Paper 旧逻辑不变。证据：`test_okx.py` 58 + `test_hedge_engine.py` 13 + `.tools` 引擎自测。
- **网络代理与低延迟（v3.2）**：`okx.proxy="auto"`（显式 → 环境变量/`NO_PROXY` → Windows 系统代理 → 本机 HTTP 代理端口 CONNECT 探测 → 直连；`direct`/`off` 强制直连；不支持 SOCKS5；无代理自动直连）；`health.proxy`/`proxy_source` 脱敏；连接日志带 proxy/source；`UrllibTransport` 改 `http.client` HTTP/1.1 **线程安全共享连接池**（借出/归还；最多 8 条/目标；40s 空闲重建；`connect` 后 `warmup(count=5)`；GET/HEAD 断连重试 1 次；**POST 永不重试**；`disconnect()` 关池）；`test_transport_proxy.py` **9 passed**（含并发线程安全/跨线程池复用）。
- **真实 live 只读实测（v3.2/v3.2b）**：本机自动识别代理 `127.0.0.1:7897`（`local-auto`）；`connect` **2.04s**（含 5 条预热；此前 1.6s）；`last_latency_ms` 252.5ms；`get_balance` 211.7–367.4ms（均值 244.6ms）；`get_ticker` 199.2–228.1ms（均值 212.9ms）；**并发只读 6 线程/12 请求 12/12 成功、0 失败；单请求 189.6–238.3ms；批量 `get_tickers` 6 标的 448.1ms；首轮并发最大 448.1ms、全部 <500ms**；稳态 <500ms；首次建连 0.6–0.7s 正常。真实账户 `pos_mode=long_short` 自动识别成功（573 合约、只读余额/持仓；**未下单**）。延迟为单次本机探测，非 SLA；以 `RELEASE_NOTES` 为准。
- **验证边界**：真实下单/资金流未验收；真实 long_short 账户的**只读**识别/读取已实测、**下单**未验收；**AI 真实模型 v4.1/v4.2 已验证部分路径**（AI 自定义指标/回测分析/formula 因子；**AI 优化实模已实测通过**）；**真实 live 武装/解除武装已实测**（只读 Key；未下真实订单）；真实 set-leverage 未执行；安装/卸载未验收；v4 时点 18–25（总 25 张）；**v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41（总 41 张）**、无新增第三方依赖；native shell **743/743 PASS**（T1–T19；T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36；v3 419 回归全过）；studio v4.2 **316/316**（+v4 413）；chart v5 replay **153/153**；最终 build/verify/smoke/哈希待 packaging 复跑并写入 `release/RELEASE_NOTES-1.0.0.md`、`SHA256SUMS.txt`。

### 11.4 v4 功能验证（2026-12-26，待最终构建）

- **pytest**：**327 passed**（90.54s；旧 271 + `test_ai_studio.py` 39 + `test_leverage_sync.py` 17）。`test_ai_studio.py`：自定义公式 DSL 校验/数值/恶意输入拒绝；AI 生成/优化 mock（提示词、修复重试 1 次、未配置、错误映射、非 JSON）；本地演示关键词/确定性；proposal 校验（id 不可改、未知指标/因子/op/非有限 right/参数越界拒绝）、不保存。`test_leverage_sync.py`：long/short/net 映射、缓存/TTL/force、部分/全部失败保留、并发 max 4、`max_leverage` 来源、engine `leverage_map`/TTL/旧 snapshot、手动/策略/protective 按方向杠杆、Paper 不变。
- **真实只读实测（v4 杠杆）**：`GET /api/v5/account/leverage-info` 成功（live 只读）；核心 6 标的（BTC/ETH/SOL/XRP/DOGE/ADA）long/short 均 **3×**；`max_leverage` 目录值 100×/100×/100×/100×/50×/50×；**未下单**；真实下单/杠杆变更未验收。
- **UI 自测（v4 时点）**：native shell **531/531 PASS**（T1–T16；**T15 50、T16 62**；v3 419 回归全过）；studio v4 **413/413 PASS**（+legacy v1 166、v2 71；真实 AppController 集成 probe OK）；chart v5 replay **153/153** + 旧 v4 130/130 + v3 197/197 + run 206/206 + edge 100/100 + QA14 14/14 + QA17 17/17；v4 截图 **25 张**已落盘。
- **截图**：新增 v4 截图 **18–25**：`18-ai-optimize.png`（AI 提案，mock 演示已标注）、`19-graphical-editor.png`、`20-graphical-editor-nested.png`、`21-ai-indicator-dialog.png`、`22-ai-indicator-preview.png`（本地演示已标注）、`23-custom-indicator-chart.png`、`24-leverage-ticket.png`（合成 OKX snapshot UI 演示）、`25-symbol-browser-leverage.png`；01–17 保持 v3.2b 不变；**总 25 张**；`verify_dist.py.EXPECTED_DOC_IMAGES` 已由 lead/packaging 更新为 **25**（含 18–25）；`SOURCE_REQUIRED_FILES` 已补 v4 新模块/测试（`custom_formula.py`、`ai_studio.py`、`studio_graph.py`、`studio_ai.py`、`ai_indicator_dialog.py`、`test_ai_studio.py`、`test_leverage_sync.py`）；`config/ui.json` 新增 `chart.custom_indicators=[]`；`config/instruments.json` 2,135 项含 `max_leverage`。
- **verify v4 准备（packaging 自检）**：`EXPECTED_DOC_IMAGES=25`、`SOURCE_REQUIRED_FILES` 含 v4 新模块/测试、`ui.json.chart.custom_indicators` 类型必检（`price_range_mode != locked` 仅 warn）、`pos_mode=auto`/`proxy=auto` 必检；临时源码包自检约 **166 文件 + `SOURCE_MANIFEST.txt`、4.77 MB（解压 8.69 MB）、135 文本扫描、25 图 → verify 0 error / 0 warn**（最终产物/哈希/大小以 v4 正式构建的 `release/RELEASE_NOTES-1.0.0.md` 与 `SHA256SUMS.txt` 为准）。`preview/`（v4 预览构建目录）不在源码包白名单、不进 release。
- **边界**：v4 时点 AI 真实模型未验证；v4.1 已用用户/lead 自配模型验证部分路径（AI 自定义指标 SMC 结构区块/回测 AI 分析/formula 因子 `量价动量比`）；AI 优化实模已实测通过；本地演示/本地示例均明确标注非 AI；真实下单/真实 set-leverage 未验收；真实账户只读杠杆 3×；自定义指标仅显示/研究参考，不参与策略/回测/下单；formula 因子参与策略/回测，需复核；杠杆以 OKX 实际为准；最终 build/verify/smoke/哈希待 packaging 复跑写入 `release/RELEASE_NOTES-1.0.0.md`、`SHA256SUMS.txt`。

### 11.5 v4.1–v4.6 功能验证（2026-12-26，待最终构建）

- **pytest**：**400 passed**（85.00s；旧 363 + `test_okx_datasource.py` 22 + `test_backtest_live_sync.py` 9 + `test_logging_buffer.py` 4 + `test_backtest.py` 2；分项 AI studio 46、formula 6、leverage 28、factor_library 12、okx_datasource 22、backtest_live_sync 9、logging_buffer 4、test_backtest 2）。`test_ai_studio.py` 新增 AI 生成 formula 因子（mock 成功/修复重试/未配置/错误映射/本地演示/ID 去重/无 chat 无 key 泄漏）与 AI 优化兼容 formula 因子；`test_formula_factor.py`：formula 因子形状/校验错误/求值与自定义指标一致/混合计算/不触碰 `IndicatorService`/端到端回测；`test_leverage_sync.py` 新增 `set_leverage` payload（cross 单请求、isolated+long_short 两次、net）、非法/未知/非 SWAP 拒绝、认证/权限错误映射、engine 成功更新/失败保留/日志/只读语义。
- **真实 AI 验证（v4.1/v4.2）**：用户自配真实模型成功生成 **AI 自定义指标（SMC 结构区块）** 与 **回测 AI 分析**；lead 另用其 AI 服务（临时 data 副本）成功生成 formula 因子 **`量价动量比`**，公式 `(close-ref(close,1))/ref(close,1)*100*volume/ma(volume,20)`，通过引擎校验/计算；**输出质量因模型而异，需复核**；AI 优化实模已实测通过（mean_reversion，3.7s，2 changes，`validate_scheme=[]`）。
- **真实 API（v4.2 本轮）**：真实 AI 优化已实测通过（`mean_reversion`，3.7s，2 changes，`validate_scheme=[]`）；真实 live **武装/解除武装已实测**（`TRADINGFLOW_LIVE_CONFIRM=YES`；只读 Key；`armed=True, auto_trading=False`、`leverage_map` 6；disarm 成功；**未下任何真实订单**）；真实下单仍会被交易所拒绝、未验收；**真实 set-leverage 未执行**（4 次 `EXCHANGE_AUTH_ERROR`，UI 内联权限提示生效）。
- **真实杠杆**：`get_leverages` 只读仍 6 核心 long/short **3×**（`max_leverage` 100×/50×；未下单）；**真实 set-leverage 未执行**（用户当前 Key 只读；真实点选内联权限错误、不假装成功）；以 `FakeTransport`/`FakeBridge` + `test_leverage_sync.py` 验证请求构造/cross 单请求/isolated 两次/成功更新/失败保留/只读错误。用户当前 Key 只读，不要用真实账户测试改杠杆。
- **UI 自测（最终）**：native shell **743/743 PASS**（T1–T19；**T1 63（全部历史按钮 +2）、T15 50、T16 62、T17 84、T18 88、T19 36**；v3 419 回归全过）；studio v4.2 **316/316 PASS**（+v4.1 242、v4 413、legacy v1 166、v2 71；真实 AppController 集成 probe OK）；chart v6 all-history **90/90** + 旧 v5 153/153 + 旧 v4 130/130 + v3 197/197 + run 206/206 + edge 100/100 + QA14 14/14 + QA17 17/17；v5.0 截图 **47 张**已落盘。
- **截图（v4.1 26–30、v4.2 31–36、v4.3 37–40、v4.4 41）**：`26-ai-factor-dialog.png`（AI 生成因子，mock 演示已标注）、`27-ai-factor-formula-mode.png`（formula 编辑模式，mock 已标注）、`28-ai-factor-graph.png`（formula 因子 + 图形关联）、`29-leverage-popup.png`（选择杠杆弹层，合成 snapshot UI 演示）、`30-leverage-popup-error.png`（只读 Key 内联权限错误特写，模拟/演示）；**v4.2 新增** `31-factor-library.png`、`32-graph-relation-popup.png`、`33-graph-relation-result.png`、`34-backtest-range.png`、`35-chart-replay.png`、`36-chart-replay-backtest.png`（31–33/35–36 测试夹具，34 真实 MainWindow 合成/Paper 夹具）；**v4.3 新增** `37-backtest-live-sync.png`（真实 OKX 公共行情夹具，未下单）、`38-all-history.png`、`39-all-history-loading.png`、`40-all-history-replay.png`（5000 根 Fake 测试夹具）；**v4.4 新增** `41-backtest-16000.png`（真实 OKX 16k 回测夹具）、`42-annualized-return.png`（真实 OKX 9000×4h 年化/多空 12 卡）；`01–40` 保持。
- **verify 准备（packaging 自检）**：v5.0 `EXPECTED_DOC_IMAGES` 需更新为 **47**（新增 `43-community-indicators.png`、`44-pine-supertrend.png`、`45-indicator-editor.png`、`46-factor-formula-editor.png`、`47-factor-formula-library.png`；01–42 保持）；`SOURCE_REQUIRED_FILES` 需新增（packaging 更新）：`tradingflow/indicators/pine_engine.py`、`tradingflow/indicators/community.py`、`tradingflow/indicators/community_library.json`、`tradingflow/factors/formula_library.py`、`tradingflow/klines_cache.py`、`tests/test_pine_indicators.py`、`tests/test_community_indicators.py`、`tests/test_custom_indicator_v5.py`、`tests/test_builtin_v5.py`、`tests/test_factor_formula_library.py`、`tests/test_factor_community_call.py`、`docs/CUSTOM_INDICATORS_GUIDE.md`（最终以真实文件为准；保留既有 `test_logging_buffer.py`/`okx_source.py` 等）；最终文件数/大小/verify/smoke 以 packaging v5.0 实测为准（构建前更新 verify 并复跑）。
- **边界**：真实 AI 模型仅部分路径验证，输出质量因模型而异，需复核/回测/样本外验证；**formula 因子为策略因子**（参与信号/回测/风控/图形关联；全部本地计算，不是 OKX 提供），AI 只生成公式、不执行代码；AI 优化实模已实测通过；**真实 set-leverage/真实改杠杆/真实下单未验收**；真实账户只读杠杆 3×；`cross` 改杠杆多空同时生效、影响既有仓位与强平风险；Paper 固定 5×；真实下单前请自行逐级验证。

### 11.6 v4.3 功能验证（2026-12-26，待最终构建）

- **pytest（v4.3 时点）**：**391 passed**（旧 363 + `test_okx_datasource.py` 21 + `test_backtest_live_sync.py` 7）；`test_okx_datasource.py`：内置注册/源列表、OKX 公共数据源、历史已收盘/实时、limit=all、ctVal、配置优先级、错误/脱敏、`get_history_klines` 分页 2500/limit/max/cancel/progress、小 limit 旧行为、source 显示名；`test_backtest_live_sync.py`：OKX 自动同步默认、非 OKX 回退、回测图/回测路由 OKX、all-history 路由/缓存、非 OKX all 上限。
- **Chart**：**v6 all-history 90/90**（v4.3.1 超时 **900s/15 分钟**；limit="all"、5000/12345、加载中/已加载 badge、暂停 live、失败/空/超时/晚到/重试、切 tf/symbol/mode/depth、倒放兼容、420/1500/300000 限制）；旧 v5 153/153、v4 130/130、v3 197/197、run 206/206、edge 100/100、QA14 14/14、QA17 17/17；真实 smoke 通过。
- **Native shell（v4.3 时点）**：**T1–T19 712/712**（T1 63（新增 chartAllHistoryBtn +2）、T15 50、T16 62、T17 84、T18 57、T19 36（回测数据源 36/36）；v4.2 674 回归）；**真实 OKX 回测验收 28/28**（只读公共行情；1536/1366/1180 布局；200 根/15m 3.18s、15 trades、-0.53%；native-shell 另测 39 trades；1d 全量 2552 根 9.933s（串行））；未下单。
- **Studio**：v4.2 **316/316** 不变（+v4.1 242、v4 413、v1 166、v2 71）。
- **截图 40 张（v4.3 时点）**：37-backtest-live-sync（真实 OKX 公共行情夹具）、38-all-history、39-all-history-loading、40-all-history-replay（5000 根 Fake 测试夹具）；01–39 保持。
- **真实边界**：OKX 只读公共行情/回测/1d 全量/15m 分页已实测（**未下真实订单**）；15m 全量实测 246,456 根（2019-12-16T06:00Z→2026-12-26 11:45Z，最新未收盘；16 时间窗/8 workers/2,475 次 history 请求/0 限频；**301.278 秒（5 分 01 秒）**；串行估算约 15.7 分钟 → 3.1× 加速）；真实下单/set-leverage 未验收；无 Key 泄漏；`EXPECTED_DOC_IMAGES=41`、`SOURCE_REQUIRED` 新增强制项；最终 build/verify/smoke/哈希以 packaging v4.3 为准。

### 11.7 v4.4 功能验证（2026-12-26，待最终构建）

- **pytest（v4.4 时点）**：**393 passed**（旧 363 + `test_okx_datasource.py` 22 + `test_backtest_live_sync.py` 8；AI studio 46、formula 6、leverage 28、factor_library 12）。
- **Native shell（v4.4 时点）**：T18 **68/68**（+11）；全 T1–T19 **723/723**（T1 63、T18 68、T19 36；v4.3 712 回归）；真实 OKX 旧 28/28 保留 + **真实 16k 回测 184.5s**（mean_reversion 15m 16000 根 × BTC/ETH/SOL/ADA、330 笔、-5.2851%、warnings 13、bars=16000、source=okx、is_demo=False）；未下单。
- **Chart/Studio**：chart v6 all-history **90/90**（旧 v5 153、v4 130、v3 197、run 206、edge 100、QA14/17）；studio **316/316** 不变。
- **性能**：OKX 并行阈值 8,000（≥8000 且周期≤1h；16000 根 15m → 8 窗×约 2000 根/约 161 次 history 请求；4h/6h/12h/1d 串行）；4 标的 16k 拉取并行约 70–90s + 引擎约 100s = 184.5s；首次约 3 分钟、busy bar 正常；单标的更快；1m/5m 较慢；1d 约 2552 根按可用；非 OKX 合成也支持 16000；共享限速，避免并发大回测/全量拉取（实测并发 50011，单任务正常）。
- **截图 41 张**：新增 `41-backtest-16000.png`（真实 OKX 16k 回测夹具，1536×864）；01–40 保持。
- **边界**：回测 bars 16000 是上限，**不是图表全部历史（300k）**；与 `backtest_chart_bars` 1500 独立；真实下单/set-leverage 未验收；`EXPECTED_DOC_IMAGES=41`（v4.4 时点；v5.0 为 47）；最终以 packaging 为准。

### 11.8 v4.5 功能验证（2026-12-26，待最终构建）

- **pytest（v4.5 时点）**：**398 passed / 77.40s**（旧 393 + `test_logging_buffer.py` 4 + `test_backtest_live_sync.py` 缓存复用 1；共 363 + okx_datasource 22 + backtest_live_sync 9 + logging_buffer 4）。`test_logging_buffer.py`：缓冲 query 刷新、close 小缓冲、轮转、并发不丢不坏。
- **性能**：profile 旧 16k 引擎 84% 为逐条日志 I/O（4,000×4 根 39.7s 中约 33.5s logger；40,000+ 调用）；①StructuredLogger 64KB 缓冲（≥64 条/0.5s/ERROR/CRITICAL 立即 flush；轮转/格式/内容不变；flush()/close() 幂等）→ **16k×4 引擎纯计算 124.5s→14.9s（8.3×；duration_ms 123022→13537；同 FakeDs）**；②回测行情缓存（TTL 300s；`backtest.history_cache_ttl_sec` 可调/0 关闭；最多 32 条；同 source/symbol/tf/bars；同范围再次回测跳过网络；日志命中 N/M）→ 真实 16k×4 用户新方案 **首跑 88.5s、再次 20.7s（约 8×；缓存命中、无网络）**、174 笔、-3.0553%、无错误；首次网络约 68s（OKX 限速）；旧 166.7/184.5s 为旧方案/数据参照保留。
- **GPU/多核评估**：本机 RTX 2060 6GB、驱动 591.86/CUDA 13.1；无 CUDA 工具链/nvcc、无 CuPy/PyTorch；PyOpenCL 安装/驱动初始化未成功；数学/条件仅小头、日志占 84% → GPU/多核收益远小于日志优化；事件循环/风控/撮合须顺序；**未启用 GPU、未引入 GPU 运行时、GPU 路径未验收**；后续可选 CuPy/OpenCL 算子（预计收益远小于本轮）。
- **其他（v4.5 时点）**：native shell **723/723**（T18 68、T19 36、T1 63）、chart **v6 90/90**、studio **316/316** 不变；截图 **41 张不变**（无新图，01–41）；真实 16k 复测 88.5s/20.7s；真实下单/set-leverage 未验收。
- **边界**：缓存同范围/TTL 内有效，换 bars/换源/过期重取；首次取数仍受 OKX 限速；共享限速，避免并发大回测/全部历史（可 50011，单任务正常）；回测 16k 与图表 all 300k/`backtest_chart_bars` 1500 独立；缓存/缓冲不改变数据/逻辑/结果/风控/日志格式；强杀进程仍可能丢最后 <0.5s 缓冲；真实下单/set-leverage 未验收；最终 build/verify/smoke/哈希以 packaging v4.5 为准。

### 11.9 v4.6 功能验证（2026-12-26，待最终构建）

- **功能**：年化收益（`annualized_return_pct`/`period_days`；几何 365 天/年；<1 天→null/—；final≤0→-100%；无效→null；旧结果 `result_annualized_return_pct` 回退）；多仓/空仓分别盈利（`long_profit`/`short_profit` 各方向已扣费 pnl 之和，合计=net_profit；`long/short_winning_trades`、`long/short_win_rate_pct`；旧结果 `result_long_short_stats` 回退；**空仓=空头持仓 short，不是无持仓**）；12 卡（累计收益/年化收益/多仓盈利/空仓盈利/最大回撤/夏普比率/胜率/利润因子/交易次数/净利润/最终权益/手续费）；年化同步 `_update_info`/`full_markdown`/AI prompt/报告元信息/导出/Toast/侧栏摘要；4×3、1536/1366/1180 不溢出。
- **真实示例（`preview_data_v46_final`，用户最新结果）**：`scheme_1196c9` EMA60/200 交叉离场、9000×4h、BTC+XAU、OKX：58 笔、**+8.7969%**（净 +8,796.95 USDT）、年化 **+2.0730%→+2.07%**、period **1499.8333 天**、多仓 28 笔 **+4,340.86**（胜率 53.57%，15 胜）、空仓 30 笔 **+4,456.09**（53.33%，16 胜）；合计=net_profit；该结果旧存无新字段→回退；截图 42 用它。
- **pytest**：**400 passed / 85.00s**（旧 398 + `test_backtest.py` +2；`test_annualized_return_pct_formula_and_edges`、`test_long_short_profit_metrics_and_old_result_fallback`；`test_api`/`test_backtest` metric key 列表与新一致性断言；分项 `test_core/test_backtest/test_okx/test_paper/test_risk` 合计 194）。
- **Native shell / Chart / Studio**：T18 **88/88**（67→88，+20）；全 T1–T19 **743/743**（T1 63、T18 88、T19 36；T19 36、T1 63 不变）；chart v6 90/90、studio 316/316 不变。
- **截图 42 张**：新增 `42-annualized-return.png`（真实 OKX 9000×4h、58 笔、+8.7969%、年化 +2.07%、多仓 +4,340.86/空仓 +4,456.09；1536×864）；01–41 保持。
- **边界**：年化是等效外推非承诺；短区间/极端波动放大，<1 天不年化；旧结果回退依赖 equity_curve；多/空盈利为已实现净 pnl（不含未平仓/浮动）；空仓≠无持仓；无新源码/测试文件（修改 metrics/engine/ai_analysis/backtest_view/order_panel/main_window/tests）；`EXPECTED_DOC_IMAGES=42`、`SOURCE_REQUIRED_FILES` 不变；verify 42；真实下单/set-leverage 未验收；最终 build/verify/smoke/哈希以 packaging v4.6 为准。

### 11.10 v5.0 功能验证（2026-12-26）

- **范围**：Pine v6 子集 + JSON 指标 + 社区指标库 23 条 + AI Pine/JSON + 内置 43 + chart 副图 8（CCI/Williams %R/ROC/MFI/OBV/ADX/TRIX/AO）+ 因子公式编辑页 + 因子公式库（formulas.json）+ `community(...)` + 回测本地优先/时间区间/仅已收盘 + K 线本地缓存/增量同步 + 4h/6h/12h 并行 + 新指南 `docs/CUSTOM_INDICATORS_GUIDE.md`。
- **pytest**：**509 passed**（约 100s；507 + lead 新增 2 项 `test_generate_indicator_pine_format_validation_and_demo`/`test_generate_factor_community_prompt_and_formula`；旧 400；新增 6 个 v5 测试文件与既有更新；92.41s（lead clean 全量；独立复核 95.87s））。
- **原生交互**：native shell **T1–T20 788/788**（T1 63、T16 62、**T18 98**、T19 36、**T20 35**；T18 88→98 +10；T20 35；T1–T19 基线 743）；**chart v7 165/165**（+旧 v6 90/153/130/197/206/100/QA14 14/QA17 17/static 217）；**studio v5.1 381/381**（+旧 v4.2 316/316、v4.1 242/242、v4 413/413；真实 AppController 集成 probe EXIT 0）；**47 图**（43–45 shell 22:39 版；46/47 studio 22:49 版；47b 附加不强制引用）。
- **真实 OKX 缓存基准（lead 22:57，`bench_real_results.json`）**：4h 9000×2 冷 **21.376s**/热 **0.100s**；15m 16000×1 冷 **22.740s**/热 **0.123s**；1d all 冷 **18.386s**/热 **0.027s**；缓存文件约 0.69/0.87/0.14MB。
- **真实本地优先回测端到端（lead，temp backup 副本）**：`scheme_1196c9` 9000×4h×2 标的：冷 **26.12s**（prepare 24.93s+回测 1.19s，engine 727ms）、热 **1.40s**（0.19+1.21）；bars 9000、58 笔、+8.7969%（与旧结果一致；BTC 9000/XAU 3757 混合历史）；<30s 达成。`mean_reversion` 16000×15m×1（XAU）：冷 **27.19s**（22.25+4.93，engine 3756ms）、热 **4.51s**；bars 16000、39 笔、-1.3809%；<30s 达成。
- **性能边界**：4 标的×16k 冷启动约 640 次分页，OKX 公共限速 20 次/2s → 最低约 65s，**首次下载不可能 <30s**；缓存命中后引擎约 12–15s、整次 <30s（mock/估算；真实 16k×4 热未单独实测）；首次下载量 9000×4h 两标的 12,759 根、16k 15m 单标的 16,001 根。
- **仅已收盘**：自动剔除未完成 K 线（`excluded_unfinished_bars`；9000×4h 结果 bars=9000；UI 报告 info；合成 600→599 等测试更新）；时间区间 `自定义时间区间`（改日期自动切换）、`下载/同步数据`、`本地数据：…`；range 10–16000 已收盘校验；真实 range 测试 `test_backtest_local_range` 7 项通过。
- **实现**：`klines_cache.py`、`okx_source.py`（cache/read-only/get_history_range）、`okx.py`（12h 内并行；4h 9000 约 96 请求/标的；`get_history_klines_range`）、controller `prepare_backtest_data`/`run_backtest(start_ms/end_ms,data_mode:"local")`、`BacktestEngine.run(start_ms,end_ms,cache_only)`+未收盘剔除+混合历史短标的处理、`BacktestTab` 新控件（lead）。
- **边界（v5.0 时点；v5.1 已支持 `ta.supertrend`/元组/公式比较，见 §11.11）**：Pine 是子集（v5.0 不支持 `ta.supertrend`/元组解构/循环/自定义函数/`request`/`security`/对象数组/动态 plot 色）；SuperTrend 用显式 ATR bands/trend；社区库只读随包（5 类，无复合条目）；自定义指标仅显示/研究；因子公式/`community(...)` 参与策略/回测；AI 生成需复核、不自动保存/回测/下单；K 线缓存只加速重复取数、TTL 30s 内可能非最新、可删；回测 `data_mode:"local"` 只读本地、首次下载受 OKX 限速；未完成 K 线自动剔除；真实下单/set-leverage 未验收；最终 build/verify/smoke/哈希以 packaging v5.0 为准。
- **verify/SOURCE_REQUIRED 交接**：packaging 更新为 **47 图**并新增（约 14 项）：`tradingflow/indicators/pine_engine.py`、`community.py`、`community_library.json`、`tradingflow/factors/formula_library.py`、`tradingflow/klines_cache.py`、`tests/test_pine_indicators.py`、`test_community_indicators.py`、`test_custom_indicator_v5.py`、`test_builtin_v5.py`、`test_factor_formula_library.py`、`test_factor_community_call.py`、`test_backtest_local_range`（若为独立文件；以真实文件为准）、`docs/CUSTOM_INDICATORS_GUIDE.md`（保留既有 `test_logging_buffer.py`/`okx_source.py` 等）；更新后复跑 verify。

### 11.11 v5.1 功能验证（2026-12-26）

- **Pine `ta.supertrend` + 元组解构**：`[st, dir] = ta.supertrend(factor, atrPeriod)`（顶层/if；2 个不同变量）；`direction` -1=上升（trend=1）/+1=下降（trend=-1）；warmup `atrPeriod-1` 根 st/dir=na；`st` 与显式 ATR bands/社区 `supertrend_atr` 逐值一致；320 根夹具 atrLen=10,mult=3：前 9 根 None、index9=115.76808491314304、index319=127.38422270997035、有效 311（-1:153/+1:158）；`[st]`/`[a,b,c]`/`[a,b]=close`/`[st,st]`/`var [..]`/`[st,1]`/10.5 或 0/字符串 factor/1 或 3 参数 → 中文行号错；`x=ta.supertrend(...)` 单变量 plot 全 None；仍禁非 supertrend 元组/循环/自定义函数/request/security/对象数组/动态色。
- **公式单个比较**：`> >= < <= == !=` → 1.0/0.0；None 传播；`(close>open)*10`、`close > ma(close,20)`、`community("supertrend_atr","SuperTrend",10,3) < close` 可；`and/or/not`/链式/三元/`not` 拒绝；`formula_library`/`studio_ai.formula_client_errors` 同步。
- **`＋ 公式因子` 入口（v5.1）**：`因子定义` 标题栏 `addFormulaFactorBtn` → 空表单进 `因子公式` 页 → `保存并添加为因子` → 返回 tab 0；真实 AppController 全流程通过（弹窗带入 4→5 因子、validate_scheme=True）。
- **因子编辑联动（v5.1）**：FactorEditDialog 公式模式 8 个原始数据按钮、社区指标下拉、`保存到公式库`、`在因子公式页中打开…`；带入后公式页 **`保存并添加为因子`**（校验→存库→加入方案→自动保存→返回因子定义）/ **`更新当前因子`**（保留 id/启用状态/信号引用）；公式页 QSplitter、字段两行、函数 6 列、SuperTrend 卡置顶、运算符卡 12 个 `+ - * / ( ) > < >= <= == !=`；新增截图 **48-factor-edit-link.png**，46/47 按 v5.1 重拍；**48 图**。
- **测试/校验**：pytest **515** + lead 可能新增 1–2 联动测试（约 516）；`test_pine_indicators.py` 11、`test_formula_comparison.py` 4；T1–T20 **788**（T1 63、T16 62、T18 98、T19 36、T20 35；T1–T19 753）；chart v7 **165**；studio **v5.1 381/381（22.7s）**（旧 v4 413/v4.1 242/v4.2 316 回归；真实 AppController v5.1 联调 EXIT 0）；**verify `EXPECTED_DOC_IMAGES` 47→48**；`SOURCE_REQUIRED_FILES` 仅增 `tests/test_formula_comparison.py`（唯一新增 pytest 文件；无新增源码文件）；48 图最终（46 170,706B/23:40:55；47 172,401B/23:40:56；48 84,976B/23:40:59/880×860）。
- **边界**：Pine 仍为子集（v5.1 仅新增 `ta.supertrend`+2 变量元组）；公式仍无逻辑/链式/三元；`direction` 与社区 `supertrend_direction` 有效区符号相反、warmup 不同；`community("supertrend_atr",...,atrLen,mult)` 与 `ta.supertrend(factor,atrPeriod)` 参数顺序相反；`保存并添加为因子`/`更新当前因子` 会保存公式库/方案，`在因子公式页中打开…` 本身不落盘；真实下单/set-leverage 未验收；v5.0 性能/缓存/本地优先回测数字仍有效。

### 11.12 v5.1 发行签名（TakyTokoya Release Signing）

- **文件**：`docs/RELEASE_SIGNATURE.md`（10,035B）、`docs/TakyTokoya-Release-Signing.cer`（1,186B）；`release/TakyTokoya-RELEASE-SIGNATURE.json` / `.txt`（构建生成；覆盖 4 产物 + RELEASE_NOTES + SHA256SUMS + Authenticode 签名者信息的 RSA-PKCS1v1.5-SHA256 清单）；脚本 `scripts/sign_release.ps1`、`finalize_release_signature.ps1`、`verify_release_signature.ps1`、`install_release_certificate.ps1`（可选本机信任、需 YES）；`build_portable.ps1`/`build_installer.ps1`/`build_all.ps1` 已接入（先签 exe→组装/zip；Setup 编译后签；SHA 后生成并校验清单）。
- **证书**：Subject `CN=TakyTokoya Release Signing, O=TakyTokoya, OU=TradingFlow Release, C=CN`；Thumbprint `5DEAEC89CD19A1B2602E6E09AF738A940A622AE2`；SHA256 指纹 `771c5b55f4b7f68c3e6a0ab0c58b51ea8c35e2672dac24d0b0c10263661fd951`；有效期 2026-12-26 ~ 2029-12-26（RSA 3072/SHA256，自签名）；exe+Setup Authenticode（SHA256+DigiCert 时间戳）；版本资源 `CompanyName=TakyTokoya`/`LegalTrademarks=TradingFlow by TakyTokoya`；安装器 `AppPublisher=TakyTokoya`。
- **验证**：`Get-FileHash` 对 `SHA256SUMS.txt`/清单；`Get-AuthenticodeSignature` 核对 Subject/Thumbprint/TimeStamperCertificate（未信任本证书的机器可能 `UnknownError`/`NotTrusted`，不等于未签名）；`scripts\verify_release_signature.ps1` 用 `.cer` 验 RSA-SHA256 清单 + 6 条目哈希 + PE 签名者 + 证书 SHA256 指纹（exit 0）。签名会改变 PE 字节/哈希：**旧 v5.1 哈希与 v5.0c 哈希作废**，以本次 `release/SHA256SUMS.txt`、`release/TakyTokoya-RELEASE-SIGNATURE.json`、`release/RELEASE_NOTES-1.0.0.md` 为准。
- **⚠ 边界**：自签名**不能**保证消除其他机器 SmartScreen/UAC/“未知发布者”提示；要所有用户免提示需公开受信任 CA 代码签名证书（OV/EV+时间戳+信誉）或 Store/受管分发；不能声称“已消除 Windows 安全提示”。可选：本机按说明信任当前用户证书（`install_release_certificate.ps1`；不等于公开 CA、可 `-Uninstall`）；便携版校验后 Unblock/本地运行；勿关安全软件。详见 `docs/RELEASE_SIGNATURE.md` §3–§5。**48 图不变**；docs/CHANGELOG/README/RISK 已链接。

- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **代码变化（lead）**：`pine_engine.py`：`PINE_MAX_CODE_LEN=0`（0=不限；原 20,000）、`LINES=20000`、`INPUTS=200`、`VARS=5000`、`NODES=200000`、`STATEMENTS=20000`、`DEPTH=80`、`TIME_BUDGET=15.0`；`PLOTS=6`、`TITLE=16`、`NAME=24`、`BARS=20000`、`HISTORY=10000` 不变；`ai_studio.py` Pine prompt 改“代码长度不限（15s 预算/宽松结构上限保护）”。
- **SMC / 完整 Pine（v5.2 第 7 项已完整支持）**：SMC Marks 现 `validate_pine` 通过 0 错误、可加入/原生绘制（420 bars 0.59s；labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；inputs 53；formulas=[]）；旧“第 252 行 “.”/不能运行”是 v5.2 第 1 项时点历史，已解决；扩展路径边界见指南 §2.8（不支持 strategy/request/method/matrix/map/import；扩展路径不支持 ta.supertrend/元组；旧子集路径仍支持）；详见指南 §2.6、§3.26（README）/§4.14（04）/§16.15（01）/§28（02）/§11.16（07）/§39（QUICK）/§1.2.2（FACTOR）；边界：仍不支持 strategy/request/import/method/matrix/map/linefill/polyline/plotcandle/plotbar/文件网络；扩展路径不支持 ta.supertrend/元组（旧子集支持）；15s/bars≤20000/绘图仅 overlay/plot≤6（可 0）；完整 Pine 指标仅显示/研究，不参与策略/回测/下单；T23 23、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；48 图不变。

- **回测页整页滚动/小窗（v5.2 第二项）**：`backtest_view.py` 整个回测页（头部 + 回测范围/时间控件 + 指标卡 + 图表 + 交易表）包进外层 `QScrollArea`（`page_scroll`，覆盖整个 Y 轴）；内层 `report_scroll` 仅为兼容别名；横向 `AsNeeded`；`BacktestTab.minimumSizeHint` 60×60；`resizeEvent` 用页面宽度；空态/新结果回整页顶部。`main_window.py` 独立回测窗最小 **900×600→640×360**（默认 1360×880 不变）。实测：1071×367 header 完整 `(0,0,1061,195)`、`vmax=920→实际608`（不同数据）、`hmax=0`、滚到底到交易明细；800×420 `hmax=0`；640×400 `hmax=56`（横滚兜底）；独立窗 640×360、缩 1071×367 成功、整页滚动。**宽度不足（<约 686 内容最小宽，如 640 窗/1180 主窗 574 dock）横滚兜底（不裁切/不强压）；1071 宽及正常宽度仅纵向滚动；不回退强制缩放/裁切。** **T18 新增 6 项（默认整页滚动/1071×367/头部完整无横裁/滚到底到交易表/640 极窄横滚兜底/独立窗 640×360+1071×367）→ 104/104 PASS**；回归 T1 63、T5 23、T11 37、T19 36 全 PASS；**T1–T20 801（T11 44；T18 104；T20 35；T21 32；T22 10；T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0；=T1–T20 801 + T21 32 + T22 10 + T23 23））**；pytest 仍 **550 passed / 103.28s（lead 最终复跑）**；chart 165、studio 381、**48 图不变**；无新截图（lead `docs/images/screenshots/_bt_small_after_top.png` 等仅验证用）。
- **测试/状态**：`test_pine_indicators.py` **13 passed**（原 11；旧 char-limit 断言改长脚本 >31k/900 变量/>1000 行；新增 `test_v52_smc_actual_file_no_longer_blocked_by_character_limit`）；full pytest 当前 **550 passed / 103.28s**（lead 最终复跑；原 521 全过；521+29；v5.2 已最终重建（2026-12-27 第 2 次），已最终重建（2026-12-27 第 2 次）；最终构建为准）；T1–T20 801（T11 44；T18 104；T20 35；T21 32；T22 10；T1–T22 843、T23 23、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0；=T1–T20 801 + T21 32 + T22 10 + T23 23））、studio 381、chart 165、48 图不变；**尚已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（用户还要继续优化其他功能；待后续最终构建再更新哈希/notes/verify）。

### 11.14 v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）风控设置中心 / 独立窗口自动最小化 / 回放 UI+指标

- **风控设置中心（第 3 项）**：`设置 → 风险提示` 可编辑（第 7 页；侧栏「风控设置」快捷按钮 `initial_page=6`）：22 项=17 `RiskSlider`+17 数值输入+3 开关+2 枚举下拉（`tradingflow/native/risk_settings.py`；滚轮/拖动/键盘、分区色带、刻度、OKX/推荐标记）+数字框+3 开关；`riskSaveBtn`/`riskLockBtn`/`risk_lock_state_label`/`risk_locked_notice`/`risk_msg_label`；OKX 单笔 60 次/2 秒≈30 次/秒（官方 2026-12-27 核对；批量/子账户/跟单限额以官方为准）；本地每秒上限账户级跨标的 1 秒滑窗 1–30、硬顶 30、默认/推荐 24；每分钟 1–3600；**不是交易所限速替代，不适用跟单/做市商**。`RiskManager` 新 `max_orders_per_second`/`RISK_RATE_LIMIT`/`reduce_only` 豁免/`apply_config`/snapshot；`risk/schema.py`；`config/risk.json` 增 24/locked:false（旧用户缺省 24/未锁）；API/Bridge 新 3 组接口；保存热更新 live+backtest、无需重启；锁持久化/409/解锁确认/锁定禁用；`reset_risk` 锁定期可用；主窗「保存并应用」未锁时也保存风控。实测：滚轮 24→25→24、输入同步、硬顶 30、关止损禁用、min>max 拒绝不写盘、保存同步、锁/409/重开仍锁/确认解锁、快捷入口、徽标页脚同步。
- **独立窗口（第 4 项）**：`main_window.py` 新 `_popped_dock`/`_dock_popped`/`_on_dock_popout_opened`/`_restore_dock_after_popout`/`_restore_center_after_chart_popout`/`_apply_layout_sizes` 分支/`_on_popout_closed`/`_reset_panel_layout`；自选/交易关闭恢复默认 258/334 并持久化；图表独立无占位条（`_chart_placeholder` 不再创建）、`chart_column` 隐藏、dock 占中心、关闭恢复 330/380；底部页签独立 dock 折叠 34px 禁展开、可多页签同时独立、关闭最后一个恢复默认 330/380；**T11 37→44**（+7；更新占位断言）；T1 63/T4 29/T5 23/T7 24/T14 33/T18 104。
- **回放 UI+指标（第 5 项）**：`chart.py` `replay_rect`/`legend_w`/`legend_right`/`_position_replay_overlay`（头部右侧；窄窗图例下方一行右对齐、不遮挡）、紧凑文案、`_indicator_context_bars`/`_request_replay_warmup`（`_REPLAY_WARMUP_BARS=300`、`bridge.klines(limit=n+320)`）/`_on_replay_warmup_ok`/`_recompute_indicators` 尾截/custom context/尾截；每次前进/回退/自动 tick 重算全部内置+自定义/Pine；300 根旧方向预热只算指标、不显示不计进度（all-history/≥5000 跳过）；上下文=300+可见、只截尾 n 根、绝不引用回放位置之后数据；退出清预热恢复全量；**T21 回放 14 项 → T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12**。实测 930×405 头部右上、price/vol/MACD 完整；1280 主窗（674×261）图例下方一行。
- **测试/状态**：pytest **586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（521+29：`test_risk` +3、`test_api` +1；lead 最终复跑；原 521 全过）；**T21 32/32、T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12、T11 44/44、T18 104、T1–T20 801、T1–T21 833、T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（=801+32+10+16；T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认））；chart 165、studio 381、**48 图不变**（风险/回放截图仅 lead 验证，不加入）；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**。

### 11.15 v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）回测权益曲线多空开平点 + 上方多空持仓线段

- **文件/只读**：`tradingflow/native/backtest_view.py` 的 `EquityCurveWidget`（QPainter 自绘）；只读 `result["trades"]`，不改回测/交易数据；`side` long/short（兼容 buy/sell/中文）、`entry_time/exit_time/entry_price/exit_price/pnl`；忽略未知方向/非法时间/完全在权益时间范围外交易；按 entry_time 排序，**最多 800 笔**；同 bar 多事件/同一时刻开平支持。
- **事件带**：有交易时权益绘图区**上方**新增 **25px 事件带**（与 plot 间隔 5px；plot.top 30→60）；上排绿=多头持仓区间、下排红=空头持仓区间；entry→exit 同色圆头粗线（约 4px）+开/平端帽竖线；左侧「多」「空」；图例 `多(上) ▲◆`/`空(下) ▼◆`（<760 `多 ▲◆`/`空 ▼◆`）；不压权益曲线/回撤区域/最大回撤 badge。
- **曲线标记**：多开=绿色实心▲（朝上）、空开=红色实心▼（朝下）、多平/空平=同方向色实心◆（白描边+白芯）；每笔 2 点=2×事件数；x 按时间线性、y 按权益曲线插值。
- **hover**：开/平 bar 原浮层增「事件」行（多开@价格、多平 +120.50 USDT、空开@价格、空平 -35.25 USDT，同方向色）；其余 bar 不变；十字/高亮/最大回撤标注保留；tooltip 说明蓝线=策略权益、上方色带=多/空区间、▲/▼=入场、◆=离场。
- **兼容/测试**：无 trades/空 trades/旧结果 → 无事件带/无标记、plot.top 仍 30；
- **悬停健壮性 / 绘制异常处理（v5.2 代码修复）**：修复 benchmark hover 使用未定义 `_y_min/_y_max` → `AttributeError`，以及 `paintEvent` 无 finally 结束 QPainter → `QBackingStore::endPaint() called with active painter`/可能退出。现初始化 `_y_min/_y_max/_paint_error`；paint 计算后写入；`paintEvent` 实际绘制在 `_paint_equity(painter,event)`，`try/except/finally` 始终 `painter.end()`；异常清空/记录 `_paint_error` 并退化绘制「权益曲线绘制异常：…」提示，不再泄漏 active painter/崩溃；正常路径无行为变化。回归：T22 合成曲线+benchmark hover idx=30（`_paint_error==""`、`_y_min/_y_max` 正常）；真实报告（含基准线）hover 中段无异常、widget 存活；**T22 9→10；T1–T22 842→843（T1–T21 833+T22 10）**；T18 104/104 复跑；pytest 521 不变；源码版 `python main.py --data-dir var/source-v52/data` 成功启动保持运行（无 paint 错误、侧栏「风控设置」可见、OKX 实盘/原方案加载正常）。
无效 trades 静默跳过；原权益曲线/最大回撤/基准/图例四项不变。**T22 10/10、T23 23/23、T24 19/19、T25 18、T26 12/12 PASS**（合成 2 笔 long+short+无效项忽略；`lane.bottom≤plot.top`、`plot.top≥59.5`；像素上排绿/下排红；4 标记=多开▲/多平◆/空开▼/空平◆ 顺序/形状/位置；hover 10/30/40/70；浮层事件行；旧结果兼容；真实 `BacktestTab.equity_widget` 集成）；T22 约 3.2s；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（最终复跑；原 521 全过）；**T22 10、T1–T22 843、T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=T1–T20 801 + T21 32 + T22 10）**；T18/T21/T22 最新复跑 104/104、32/32、10/10 通过；T1–T21 833/833 失败 0；`tests/test_backtest.py` 17 passed；chart 165、studio 381、**48 图不变**（lead 验证图 `_v52_equity_trades_synthetic.png`/`_v52_equity_trades_report.png` 不加入）；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**。

### 11.16 v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）完整 Pine v6 支持 + K 线绘图对象（第 7 项；SMC 已验证）

- **第 7 项**：新增 `tradingflow/indicators/pine_full.py`（约 5.4k 行；`prepare_full/validate_full/normalize_full/evaluate_full/is_extended_script`）与 `tradingflow/native/pine_drawings.py`；`pine_engine` 按 `is_extended_pine` 分派（旧子集仍走旧解释器，`ta.supertrend`/元组/公式比较/社区 23 条逐值不变；新完整引擎覆盖 UDT/数组/用户函数/for·while/switch/break·continue/typed decl/动态历史/完整内置/绘图对象）。
- **完整 Pine**：`type` UDT（嵌套/别名/`.new()`/字段读写）；`array.new<T>`/`array.from`/size/get/push/pop/unshift/remove/clear 等；typed 用户函数（最后表达式返回、读改全局/对象）；`for i=a to b [by]`/`for x in arr`/`while`/break/continue/`switch`（表达式/语句）；`var` 持久（含对象/数组/table/块内 var）；历史 `[n]`（内置+顶层/动态）；三元/命名参数；`ta.atr/pivothigh/pivotlow/crossover/crossunder`、math.*、`str.tostring(…,format.mintick)`、`timeframe.in_seconds/change/isintraday`、`barstate.islast/isintraday`、`syminfo.mintick`、`color(na)/color.new`、8 位 hex、size/position/label.style/line.style/text/shape/location/format 常量；`input.int/float/bool/string/color`（含 options/group 忽略）。
- **K 线绘图对象**：`label.new`（style_label_down/up/left/right、textcolor、tooltip、`.delete()/set_*`；color=na 纯文字（无框/无底/无箭头，1px 自适应细描边））；`box.new`（bgcolor/border_color/border_width/text/对齐 + get/set/delete）；`line.new`（color/style/width + delete/set）；`table.new/cell/merge_cells`（四角定位/合并/对齐/背景/边框）；`plotshape`（上/下/三角/菱形/圆/方、offset）；`bgcolor`（逐 bar；多个调用合并）；`alertcondition` no-op。只输出未删除对象、按创建顺序；对象可跨 bar 修改。分层渲染：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（背景层；价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；右轴阈值标签在原生轴刻度之后、最新价/悬停标签之前绘制；主图区域裁剪；单个对象异常不影响其他；缓存数据/配置/清空重置；回放按进度裁剪（预热 300 不显示、x≥0、plotshape/bgcolor 长度=可见根数），退出恢复；`_paint_error` 为空。
- **SMC Marks 实测**：`E:\\zhibiao\\SMC_Terminology_marks.pine`（31,085 B/570 行/31,082 字符；© kxngHADES / SMC Marks Free Use License）**`validate_pine` 通过（0 错误）**；`normalize` → engine=pine/kind=overlay/**formulas=[]**/inputs **53**（int6/float5/bool14/string6/color22）/has_drawings=true/drawing_kinds=`labels,boxes,lines,tables,bgcolor,plotshapes`；运行 **420 bars 0.59s** → labels 29/boxes 6/lines 13/tables 1/plotshapes 2/bgcolor 420（全 None）；**600 bars 0.80s** → 41/6/17/1/2/600；全可视化 420 bars **0.65s** → 36/13/18/2（bg=420）/2。编辑器端到端（T23 真实 Qt）：校验通过（成功标签含 `绘图：label/box/line/table/bgcolor/plotshape`）→ 加入图表 → `ui.chart.custom_indicators` → 真实绘制 SMC 标签/结构线/OB/FVG/Range/Premium/Discount/Equilibrium/HOD/LOD/仪表盘表/Fractal/bgcolor；`_paint_error` 为空；移除清缓存；回放无异常。
- **视觉修订（参考图）：无边框价位矩形 / 右轴阈值同色 / K线文本无框无底**：① `label.new(... color=color(na))`（SMC 全部 label）→ **纯文字**：无圆角矩形、无背景、无箭头；按 label 样式（down/up/left/right/center）在锚点旁定位，文字加 **1px 自适应细描边**（亮字→深描边、暗字→浅描边；不是文本框/背景）；其它脚本显式不透明 label 颜色仍保留原药丸底（向后兼容）；表格仍保留**浅色卡片背景**（`panel_alt` + `border_light/border` + 圆角 4；SMC Dashboard 2×4 现移至**头部右侧预留区**，不遮 K 线；底部 glossary 表仍在主图旧定位；彩色单元→本体 up/down + 白字，中性→text/text_secondary）；矩形内文字（Demand OB/FVG）仍显示。② SMC `box.new(border_color=color(na))` 全无边框；`paint_pine_drawings` 拆 `background/foreground` 两层：bgcolor 与 boxes 填充/边框在 **MA/BOLL/蜡烛之前**（价位区在蜡烛之下、不染色蜡烛），lines/labels/plotshapes/box 文字/tables 在前景（蜡烛之上）；box 仅填充，低 alpha 填充略提亮（alpha<90 → ×1.35+8，封顶 235）；box 文字移至前景层。③ **右轴上下阈值同步染色**：新 `pine_drawings.pine_axis_levels()`（由 boxes y1/y2 收集阈值；同价去重；颜色取 box bgcolor RGB；优先级=饱和度+有色文字+不透明度）+ `chart._paint_pine_axis_tags()`：右轴绘制与区域同色阈值标签（alpha 242；按亮度自动白/深色文字；原生轴刻度之后、**最新价/悬停标签之前**；阈值间距 **≥18.5px** 自动避让，优先红/绿供需/溢价折价等彩色阈值、其次中性灰，最多 **10** 个；距最新价标签 **<20px** 跳过防遮；记录 `_pine_axis_tags`；回放随 boxes 同步裁剪/更新）。SMC 默认输入实测右轴出现红/绿/灰阈值（premium/discount/equilibrium/range 等），当前价蓝标签与悬停标签正常。**T23 16→21（新增 5 项：boxes 全无 border_color；labels color=na 无 pill + tables 保留；`_pine_axis_tags` 非空/价格来自 box 上下阈值/颜色 RGB 匹配/≥2 彩色；阈值标签间距≥18px；避让最新价≥19px）；T23 23/23、T24 19/19、T25 18、T26 12/12 PASS（8.2s）；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准） 不变；T14/T21/T22/T18 不受影响；截图 lead 验证（`_pine_smc_window.png`、`_pine_smc_chart.png` 已更新），不加入 48 图。**
- **视觉修订第 2 轮（参考图）：右上角遮挡修复（表格移头部预留区）+ 本体主题配色映射 + 表格浅色卡片**：① 新增 `pine_drawings.pine_table_metrics()`（与绘制共用几何）；`chart._kline_layout` 为 **top_right Pine 表格预留头部右侧列**：`legend_w` 自动收窄、`legend_right` 止于表格左侧、`header_bottom/top` 下移、`price_rect` 从表格下方开始；`layout["pine_table_placements"]` 传给 `_paint_tables`。SMC Dashboard（2×4）现位于**图例右侧的头部卡片区**，不遮 K 线、HH/HL/BMS 标签、Upper/Lower Range/Premium/Equilibrium/Discount 文本、右轴阈值或最新价；宽 930/1536 实测 `table.bottom ≤ price_rect.top`、`table.x ≥ legend_right`；与回放条共存：宽图回放上/表下，窄图（回放换行）表上/回放下，`pine_table_placements` 不重叠；底部表格（glossary 默认关闭）与 top_left 表回退主图内旧定位。② **配色同步程序本体**：`pine_harmonize_color()` 按语义映射（红/粉→`down`，橙/黄→`warning`，绿/青绿→`up`，青/蓝→`accent`，紫/品红→`accent`，中性灰→`muted`/`text_secondary`；保留 alpha）到标签文字、价位矩形填充、结构线、plotshape、bgcolor、矩形内文字、右轴阈值标签、表格文字/单元格；SMC 霓虹色→本体 up/down/accent/warning；右轴阈值 app 色（如 `#D94A4F`/`#199C61`/`#7B8797`），最新价仍 app accent `#1F6FD6`；T23 断言 labels/boxes/axis tags 颜色 ⊆ 本体色板 {up,down,accent,warning,muted,text,text_secondary}。③ **表格浅色卡片**：深色 `#131722/#363a45` 表格 → 浅色 `panel_alt` 卡片 + `border_light/border` 边框 + 圆角 4；彩色单元格（Trend/Positive 等）→ 本体 up/down + 白字；中性文本 → text/text_secondary。其余保留：无边框价位矩形（背景层在蜡烛下、低 alpha 略提亮）、K 线文本纯文字无框无底无箭头+1px 自适应细描边、轴阈值避让（≥18.5px/≤10/距最新价<20px 跳过/最新价优先）、回放同步、移除指标清空、`_paint_error` 空；T14/T21 非 SMC 图不受影响。**T23 21→23（新增：配色同步本体色板；SMC 表格移出主图到头部预留区且不压 `price_rect`/不叠图例）+既有 21 项全过；T23 23/23、T24 19/19、T25 18、T26 12/12（7.4s）；T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）（=833+10+23）；T1–T22 843 不变；pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）（仅 GUI 绘制；test_pine_full 29、test_pine_indicators 13 不变）；chart 165、studio 381、48 图不变；截图 lead 验证 `_pine_smc_window.png` 已更新，不加入 docs。**
- **第 2 轮补充（纯文字标签重叠避让 / 配色阈值微调）**：`pine_drawings._paint_labels` 对稠密行情（如 1500 根 15m）的纯文字标签采用**近期优先（倒序绘制）**；与已绘标签矩形（外扩 2px）重叠的旧标签**自动隐藏**，避免 HH/HL/BMS/CHoCH 等堆叠遮挡。**只影响绘制层**——引擎 drawings 数据（T23 断言的 23 项数量/文本）、悬停事件、导出、回放计算均不变；显式带底色的 label 药丸不走此避让（仍照旧绘制）。`pine_harmonize_color` 绿/青绿→`up` 的上界由 **h<0.47 调为 h<0.50**：SMC `#089981`（bullCol / Trend Positive 表格）→本体 **up 绿 `#199C61`**（不再 accent 蓝）；青/蓝（`#00E5FF` BMS、`#4dd0e1` 等）h≥0.50 仍→accent；其余映射不变（红/粉→down、橙黄→warning、紫/品红→accent、中性→muted/text_secondary）。**T23 仍 23/23（8.4s）、T14 33/33、T21 32/32 复跑通过；T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）、T1–T22 843、pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）、chart 165、studio 381、48 图、T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24 不变。** 源码版最终代码重启验证：OKX 实盘 + SMC Marks 预加载、表格在头部浅色卡片（Trend/Positive 绿）、无框价位区、纯文字标签避让后更干净、右轴红/绿/灰阈值，无 paint/traceback；截图 `_pine_smc_window.png` / `_source_smc_runtime.webp` 已更新（仅 lead 验证，不加入 docs 48 图）。
- **边界**：V5.5 已支持 `strategy()`、`request.security` 与 `map`；仍不支持 `import/export/library`、`method`、`matrix`、`linefill/polyline`、`plotcandle/plotbar`、文件/网络；**扩展路径不支持 `ta.supertrend`/元组解构**（旧子集路径支持；勿混用）；绘图仅 overlay 主图；plot 1–6 且标题唯一（完整路径不套旧 16 字符上限）；允许 0 plot 纯绘图；15s、bars≤20000、inputs≤200、name≤24；`pivothigh/pivotlow` 严格极值、`switch` 赋值 arm、块内非 var 历史、bgcolor 合并、UTC 时间等已知偏差见指南 §2.8；不保证与 TradingView 逐值一致；**自定义指标仅显示/研究，不参与策略/回测/下单**。
- **数字**：**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（此前 521 + `test_pine_full` **29**；`test_pine_indicators` 13、两文件合跑 42 passed/7.14s；`test_custom_indicator_v5`+`test_native_core` 54 passed；`tests/test_backtest.py` 17 passed）；**T23 23/23、T24 19/19、T25 18、T26 12/12**（约 7.1s）；**T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）**（T1–T21 833 + T22 10 + T23 23；**lead 完整回归 T1–T23 866、T24 19、T1–T24 885（lead 完整回归 885/885，失败 0）、T25 18、T26 12、T1–T26 915/915（失败 0，已确认）/866，失败 0**）；T22 10、T21 32、T18 104、T11 44、T20 35、T16 62、T7 24；chart 165、studio 381、**48 图不变**；`verify_dist.py` SOURCE_REQUIRED_FILES 已加 `pine_full.py`、`pine_drawings.py`、`tests/test_pine_full.py`；源码版启动/窗口/风控入口/数据加载已由 lead 验证；截图仅 lead 验证（`_pine_smc_window.png` 1536×864、`_pine_smc_chart.png`、`_pine_smc_replay.png`），不加入 docs；**已最终重建（2026-12-27 第 2 次）；最终产物哈希/大小以 release 的 RELEASE_NOTES/SHA256SUMS 为准**（2026-12-28 最终重建（v5.2.1））。

### 11.17 v5.2.1（2026-12-28 最终重建；产品 1.0.0；含 v5.2 第 1–9 轮 + v5.2.1 第 10 轮性能/画质/CSV 缓存/GPU 尝试）第 3 轮：参考默认 / ⚙ 指标设置 / 独立设置窗口 / K线染色与颜色自定义

- **第 3 轮：参考默认开关 / 仪表盘 ⚙ 指标设置 / 独立设置窗口（输入·样式·可见范围）/ K线染色与颜色自定义**：
  - **参考默认**（新 `tradingflow/indicators/pine_presets.py`，`SMC_PRESET`/`smc_reference_defaults`，映射 SMC 53 输入）：旧 spec 没有 `input_values` → 评估时自动套预设；显式 `input_values` 尊重已保存值。**开**：Show HH/HL/LH/LL、Show BMS/CHoCH（原默认）、Show MBOS/iCHoCH、Show Order Blocks、Max Blocks=5、Show Equal Highs/Lows、Show Trading Range、Show Trend/Range Table；**关**：Show Premium/Discount/Equilibrium、Show FVG、Show HOD/LOD、Show HOW/LOW、Show Fractals、Show Glossary、Confirmed Swing Trend Background、Color Candles（应用级）；其它默认：Label Size=Small、Break Confirmation=Close、Mitigation=Close、Internal Period=5、Market Period=10、EQH/EQL 3/0.1、Table Top Right。与参考图（LuxAlgo SMC）差异：SMC 脚本无 Mode/Style/Color Candles/Strong·Weak High/Low/Internal vs Swing OB 双开关/双 Label Size/OB Filter/MTF；映射：Internal Structure→Show MBOS/iCHoCH、Swing Structure→HH/HL+BMS/CHoCH、Internal OB(5)→Show Order Blocks+Max Blocks 5（脚本单一 OB 开关/swing 突破来源）、EQH/EQL→Show Equal Highs/Lows、PD→Show Premium/Discount/Equilibrium（参考默认关）、FVG→Show FVG（关）、MTF→HOD/HOW（关）、Swings→Fractals（关）、Color Candles→应用级实体染色（关）、Strong/Weak→Show Trading Range 近似保留开。
  - **新默认统计**（`_smc_bars` 预设）：420 bars **0.59s** → labels **29**/boxes **6**/lines **13**/tables 1/plotshapes 2（series 全 false）/bgcolor 420（全 None）；600 bars **0.80s** → **41/6/17/1/2/600**；全可视化（预设+FVG+HOD+HOW+Fractals+Glossary+PD）420 bars **0.65s** → **36/13/18/2（bg=420）/2**。默认标签 HH/HL/BMS/MBOS/EQH/EQL/Upper/Lower Range；默认 boxes 5×Demand OB + Range；默认无 PD/FVG 等；旧 29/4/11、41/4/15、36/11/18 均为旧默认，已替换。`normalize_full` 保留输入 **group/tooltip/inline**（SMC 9 组：Market Structure (Swing)、Internal Structure (Minor)、Current Trading Range、Order Blocks、Imbalance、Liquidity、Session Levels、Fractals、Dashboard；`inputs[0].group` 等）与 **input_values**（53 长度/类型校验）、**color_candles**；metadata 精确断言更新（`test_pine_full` 仍 29 项）。
  - **仪表盘「⚙ 指标设置」→ 独立设置窗**：`chart.py` 新 `customIndicatorsChanged`；`_sync_pine_settings_buttons()` 在头部 top_right 表格左侧建 app 风格 QPushButton「⚙ 指标设置」（`objectName=pineIndicatorSettingsBtn`；tooltip；随窗口/启用状态同步；`_kline_layout()["pine_table_buttons"]`；不压表格/轴）；点击 `_open_pine_indicator_settings(spec_index)` → **`PineIndicatorSettingsDialog`**（新 `tradingflow/native/pine_indicator_settings.py`，约 700 行；顶层 QDialog/`Qt.Window`/**非模态**、`isWindow=True`，标题“指标设置 — SMC Marks”，可与图表同看）。三标签：**输入**（53 项按 9 组卡片；bool CheckBox、int SpinBox、float DoubleSpinBox、string ComboBox/QLineEdit、color ColorControl 色块+`#HEX · alpha%`+↺；tooltip=标题+脚本 tooltip+默认/覆盖；初值=参考默认；颜色默认显示本体映射色如 Bullish `#199C61`/Bearish `#D94A4F`/BMS `#1F6FD6`/HH·HL `#BE7A12`）；**样式**（K线背景染色 Confirmed Swing Trend Background、K线实体染色 Color Candles·应用级、Bullish/Bearish Trend 色+透明度、其他 20 项颜色按组、↺ 单色恢复主题默认；说明 SMC 无 barcolor、TradingFlow 应用级染色）；**可见范围**（enabled 开关、engine/53 输入/绘图对象 kinds/回放裁剪/配色说明/K线实体染色说明；关闭→应用后整条不绘制、⚙ 按钮隐藏；重开恢复）。底部：恢复默认设置（参考预设+默认颜色+enabled=true）、取消、应用（保持开、实时联动）、确定（保存并关闭）；错误不丢输入；Apply → `bridge.update_ui({"chart":{"custom_indicators":...}})` → chart.apply_ui_config → changed/applied/`chart.customIndicatorsChanged`；主窗连接同步。持久化：每次应用写回 `inputs`（含 group/tooltip）、`input_values`（53，含 preset 覆盖）、`color_candles`（true 时）、`enabled`；关闭重开回显（K线染色✓/背景✓/PD✓/Bullish `#7C3AED`/Premium `#A855F733`）；取消不改已保存/已应用。`QColorDialog`（ShowAlphaChannel|DontUseNativeDialog）；**8 位 hex 按 Pine #RRGGBBAA**（非 Qt #AARRGGBB）；**自定义颜色原样显示、绕过本体主题映射**（`custom_colors` 传入 `pine_harmonize_color`；默认色仍映射本体色板），应用于 labels/boxes/lines/plotshapes/bgcolor/box text/右轴阈值/表格单元格，alpha 保留；↺ 单色恢复主题默认、恢复默认设置清空全部自定义覆盖。
  - **K 线染色自定义**：SMC 源码无 `barcolor`/Color Candles，只有 `Confirmed Swing Trend Background`（`bgcolor`；颜色 Bullish/Bearish Trend）→ “K线背景染色”，在输入/样式页改，默认关；TradingFlow 新增**应用级 K线实体染色 Color Candles**（默认关，`chart._pine_candle_tints` 逐 bar 给实体+影线着色；只开实体未开背景时内部临时算 trendBg 但抑制背景层；两者都开=背景+实体都染色；回放按进度裁剪；不改 Pine 源码）。实测 Bullish `#7C3AED`/Bearish `#0EA5E9`/Premium `#A855F733`、PD 开、Color Candles+背景开→蜡烛紫/蓝、背景淡紫、Premium 框/文字/阈值 `#A855F7`；重置默认后还原（蜡烛回涨跌色、背景清空、PD 关闭、OB/EQ/内部结构仍在）。
  - **右轴阈值再优化**：`pine_axis_levels` 优先级加入**区域跨度（大区域优先）**；`_paint_pine_axis_tags` 先选 `custom_colors` 对应阈值（**自定义颜色阈值最高优先**），再非文字大区域（Range/PD/Equilibrium）→ OB/FVG 文字阈值；**同色最多 3 个**、间距 **18.0px**、最多 10、距最新价 <20px 跳过、最新价优先；**自定义颜色阈值优先展示；右轴阈值仍自动避让，个别阈值会被跳过（数据相关，非功能错误）**；默认右轴灰/红/绿；自定义 Premium `#A855F7` 阈值优先展示。
  - **测试/文件**：**T24 19/19（约 12s）**（参考默认实际 artifacts/有效输入、⚙按钮位置/可见/不压表、点击独立非模态窗/三标签、输入页 53/9 组/tooltip/初值/22 颜色、默认主题色、样式默认关、自定义应用+持久化+重算、蜡烛逐 bar 染色、自定义色绕过映射（bgcolor/表格 Trend/PD/右轴 `#A855F7`）、背景+PD+无异常、可见范围、enabled 关→不绘制/按钮隐藏→开恢复、重开回显、恢复默认（清自定义/PD 关/OB·EQ·内部结构在/染色关）、取消不改、无异常）；**T23 23/23、T14 33/33、T21 32/32 复跑**；**T1–T23 866、T1–T22 843、T1–T24 885（=866+19；lead 完整回归 885/885，失败 0）**；T11 44、T18 104、T21 32、T22 10、T20 35、T16 62、T7 24；**pytest 586 passed / 101.62s（本轮全量复跑，0 失败；构建时 build_all 再复跑，以 build/pytest.log 为准）**（29+13+48=**90 passed / 13.39s**）；chart 165、studio 381、**48 图**；新增 `pine_presets.py`、`pine_indicator_settings.py`，`verify_dist.py` SOURCE_REQUIRED 已加；`pine_full.py`/`chart.py`/`main_window.py`/`pine_drawings.py`/tests 更新。源码版重启验证：旧 SMC spec（无 input_values）自动套参考默认；窗口/表格/按钮/独立窗（802×1064、三标签）真实打开；真机截图 `_source_smc_defaults.webp`、`_source_settings_inputs/style/visibility.webp`；T24 截图 `_pine_settings_*`、`_pine_smc_defaults.png`、`_pine_smc_candle_colors.png` 等——**仅 lead 验证，不加入 48 图**。

### 11.18 v5.2.1（2026-12-28 最终重建；产品 1.0.0）第 8 轮：性能 120fps / 回放进度条 / K 线高度最小 10%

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

### 11.19 v5.2 第 9 轮（2026-12-27；已并入 v5.2.1）：每次下单仓位 / 最大可用仓位% / API 订单模式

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

### 11.20 v5.2.1（2026-12-28 最终重建）：性能 / 画质 / CSV 缓存 + GPU 尝试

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

### 11.21 V5.2.1 优化计划实施验证（代码完成，未打包）

- **状态**：产品版本 **1.0.0**，发行迭代 **v5.2.1**；本轮**代码完成、自动化回归中、未打包，最终打包等待指令**。`release/` 现有签名产物与旧 `RELEASE_NOTES-1.0.0.md` 未改；**48 图不变**；不写新哈希/新大小。
- **官方 API 对照 / 区域域名**：`api_region=global|us|eea`；美国/澳大利亚 `us.okx.com` / `wsus.okx.com`（demo `wsuspap.okx.com`），欧盟 `eea.okx.com` / `wseea.okx.com`（demo `wseeapap.okx.com`），global 保持 `openapi.okx.com` / `ws.okx.com` / `wspap.okx.com`。显式端点覆盖优先，非法 region 联网前 `INVALID_CONFIG`；`okx_source` 支持区域/端点/transport 覆盖。WS 8443 公网 2026-10-31、Colo 2026-11-16 下线，所有区域统一 443，旧 `:8443` 自动规范化；REST 时间戳 UTC ISO8601 毫秒、`recv_window_ms=30000` 对应官方 30 秒，对时失败不阻断私有请求；Key 权限/IP/闲置删除由 OKX 账户侧管理。官方 6 组端点/443 规范化/覆盖/非法 region 测试通过，network **112 passed**；区域域名/443 不能替代路由修复。
- **时钟补偿对齐**：新增 `align_api_clock(samples=3, force=True)`，以发送/接收中点估算偏移，多样本中位数 + MAD 抖动 + RTT；仅有效 `public/time` 样本才标记 synced，失败不冒充，后台失败保留旧偏移。`recv_window_ms` 硬上限 30000ms，时间戳继续 UTC ISO8601 毫秒；`health.time_sync` 增加对齐质量/窗口。新增 3 项测试、相关 4 项通过（含 connect 网络失败不重复对时请求）。直连复测（1.2s deadline、2 样本）：global/us/eea 均 `ok=False/samples=0`，P50 约 1196–1204ms、P95 约 1204–1205ms、route=direct；阻塞在服务器时钟响应前，非补偿算法问题。
- **最终直连结论**：1.8s deadline、显式 direct 下 global/us/eea DNS 均返回 `169.254.0.2`，`align_api_clock` 均 `ok=false/samples=0`，P50 约 1801.8–1811.6ms；用 1.1.1.1 干净 DNS 解析到真实 Cloudflare IP（`104.18.43.174` / `172.64.144.82`）后直连 TCP 约 50ms，但带 SNI 的 TLS 均被重置（三区域复现），确认是 **DNS 污染 + 直连 TLS/路由拦截**，不是区域域名或时钟补偿问题；**P50≤200 / P95≤400 仍未达标**。
- **pytest**：本轮最终全量 **669 passed / 109.58s（0 失败）**；network 相关 **112 passed**；缓存+回测 **114 passed**；UI native **15 passed**；shell T14/T21/T23/T24/T25 **125/125**；T23/T24/T25 复核 **60/60**。
- **完整原生回归**：区域/时钟改动前完整 **T1–T26 915/915**；改动后相关 **T4/T15/T21/T23/T24/T25/T26 183/183，0 失败**。
- **网络只读实测**：直连 OKX `public/time` **5/5 均 1.8s 超时**，P50 **1807.913ms** / P95 **1815.945ms**，HTTP code 全 null；`connect_ms≈1799.983ms`；DNS **8.763ms** 返回 `169.254.0.2`，该 IP TCP443 **2002.24ms** 超时；auto 仅发现 direct，无 env/system/local proxy。**P50≤200 / P95≤400 未达标，不能宣称达标**；先排查 TUN/VPN/路由/DNS，不能放大 deadline 伪装。loopback 基线 P50 **0.298ms** / P95 **0.525ms**。
- **实现范围**：实盘模式切换/异步平仓/冷却；缓存 per-key 锁、meta/CSV 证据、只读视图、连续性；控制器 cache key/token/flush；OKX REST/WS transport；UI 离线徽标与异步生命周期；冗余清理。`okx._dedupe_rows/_map_klines` 是否合并以 network agent 最终改动为准，本文不宣称已改。
- **未验收边界**：真实下单/私有交易、真实 set-leverage、安装/卸载仍未验收；网络目标未达标；本轮未打包。

### 11.22 策略工坊 v5.3 验证 / 解耦报告 / 功能补丁（代码/测试/解耦完成，未打包）

> 产品版本 **1.0.0**，发行基线 **v5.2.1**；v5.3 代码/测试/解耦完成，**未打包，截图已完成并反馈（路径 .tools/native/lead/_strategy_*.png），最终打包等待指令**。`release/` 旧签名产物与旧发布说明未改；**48 图不变**。

- **v5.3 阶段全量**：pytest **906 passed / 125.38s，0 失败**；策略专项 204、回测兼容 41、UI helper/native+AI 127、安全/Pine 150。
- **性能结论**：无实质回退。回测 -0.4~-5.1%、寻优 -1.0%、组合持平、回放 -0.5%、hover -3.4%、pan -3.5%；import controller +1.6%、strategy_lab +2.4%、ai_studio +6.8%，绝对增加 2–12ms。
- **审查报告**：[code-review.md](../reports/v5.3-decoupling/code-review.md)（P0/P1/P2 修复与耦合审查）、[baseline.md](../reports/v5.3-decoupling/baseline.md)（解耦前基线）、[comparison.md](../reports/v5.3-decoupling/comparison.md)（同脚本前后对照）。
- **解耦成果**：新增 `contracts/strategy.py`、`services/strategy_service.py`、`services/strategy_ai.py`、`backtest/replay_events.py`、`backtest/portfolio_metrics.py`、`native/strategy_search.py`、`native/ai_errors.py`；controller 减少约 610 行、ai_studio 约 577 行，replay.py -32.5%、portfolio.py -61.8%；`pytest.ini` 隔离 `patches`。
- **功能补丁**：[patches/strategy-lab-v5.3/APPLY.md](../patches/strategy-lab-v5.3/APPLY.md)；解耦后 39 文件快照，`manifest.json` 记录字节/SHA256，`apply_patch.ps1` 可叠加到整理后的源码。本轮未修改该目录。
- **状态边界**：未打包、未启动可见桌面程序；真实窗口截图与最终打包等待后续指令。不要执行构建/签名/写 SHA256，除非用户明确下达打包指令。

### 11.23 TradingFlow V5.5 更名 / 构建命名 / 验证（未打包）
> **V5.5 截图与汇总**：截图已完成并关闭程序，路径 docs/images/screenshots/_v55_main_brand.png、_v55_drawing_tools.png、_v55_grid4.png、_v55_detached_chart.png、_v55_responsive_1366.png；汇总报告 [summary.md](../reports/v5.5/summary.md)。
> **V5.5 图表增量**：工具栏「量叠」可将成交量切换到主图底部 **22%** 叠加；所有成交量柱统一 **50% 不透明度**，避免遮挡 K 线；独立成交量副图默认高度比例 **0.22→0.18**。主图顶部标的/OHLC/MA 数据层可折叠：点击标的名右侧同高圆角方形 **+/−** 开关，折叠后仅保留无背景黑色标的名与开关，扩大价格画布；状态持久化 ui.chart.header_collapsed。配置键：ui.chart.volume_overlay=false、ui.chart.header_collapsed=false。截图：docs/images/screenshots/_chart_volume_separate.png、_chart_volume_overlay.png、_chart_header_collapsed.png、_chart_volume_header_main.png。全量 **pytest 983 passed / 139.91s**；shell **T1/T11/T14/T20/T25 193/193**；T1–T26 仍 **915/915**。
> **V5.5 图表/全屏增量**：绘图悬浮窗改为 **K 线左侧垂直工具栏**；新增折叠按钮，折叠后隐藏工具栏，并在标的物文本左下方显示圆角展开键；状态持久化 ui.chart.drawing_toolbar_collapsed。**F2 仅将 K 线工作区临时提升到独立无边框全屏窗口，主程序主窗口保持正常大小/标题栏，不进入全屏**；工作区原位置显示“K线工作区已全屏 · 按 F2 返回”占位，退出后恢复原 splitter 索引与尺寸。工作区全屏后画面正中央弹出黑底白字提示 **「全屏模式使用F2热键打开或关闭」**，背景 **50% 不透明**、文字 **100%**，**1.5 秒**自动关闭；ui.chart.fullscreen_reminder 控制是否提醒，设置→图表新增复选框；热键 ui.hotkeys.toggle_fullscreen=F2。相关 **34 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_left_toolbar.png、_chart_left_toolbar_collapsed.png、_chart_fullscreen_hint.png、_chart_fullscreen_setting.png。
> **V5.5 图表交互增量**：工作区全屏模式下 **←/→** 控制 K 线时间轴，长按每 **120ms** 匀速移动一根；非全屏不响应时间轴方向键、不弹全屏提醒。进入工作区全屏自动展开绘图工具栏并保持左侧锁定，ui.chart.drawing_toolbar_collapsed=false。绘图新增 **OHLC 吸附**：左侧工具栏「吸附」开关 + 开盘/收盘/最高/最低锚点选择；配置 ui.chart.drawing_snap_enabled、ui.chart.drawing_snap_anchor。新建/移动/缩放图形按锚点吸附；图形 JSON 新增 snap_anchor；画图后长按图形可重新选择开盘/收盘/最高/最低或关闭该图形吸附，并可继续拖动。相关 **38 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_snap_toolbar.png、_chart_snap_drawing.png、_chart_snap_anchor_menu.png。
> **V5.5 全屏范围纠正**：**程序主窗口不再进入全屏，主程序无全屏模式**；F2 只把 **K 线图工作区临时提升到独立无边框全屏窗口**。主窗口保持正常大小/标题栏；工作区原位置显示 **“K线工作区已全屏 · 按 F2 返回”** 占位，退出后恢复原 splitter 索引与尺寸。F2、←/→ 长按 120ms、1.5 秒半透明提醒、绘图工具栏自动展开**仅作用于工作区全屏窗口**；非全屏不弹提醒、不响应方向键。新模块 tradingflow/native/chart_fullscreen.py。workspace fullscreen 相关 **25 passed**；最终全量与 shell 回归已通过。截图：docs/images/screenshots/_chart_workspace_fullscreen_hint.png、_chart_workspace_fullscreen.png、_main_window_normal_after_workspace_fullscreen.png。
> **V5.5 吸附/全屏行为修复**：**吸附仅作用于绘图对象，图表本体不参与吸附**；时间坐标吸附到最近 K 线左侧时间起点或右侧时间终点（按指针位于 K 线中心线左/右判断），价格仍按 OHLC 锚点。工作区全屏不只是切换窗口标志：修复 reparent 后旧几何保留，全屏时强制工作区铺满全屏窗口，图表画布实际放大；新增测试断言图表宽高 **> 普通模式 1.2 倍**，主窗仍非全屏。相关 **19 passed**；全量与 shell 回归待最终确认。截图已重抓：`.tools/native/lead/_chart_workspace_fullscreen*.png`、`_chart_snap_drawing.png`。

> 产品版本 **1.0.0**，发行迭代 **v5.5**；V5.5 代码完成、**未打包，最终打包等待指令**。`release/` 旧签名产物不变；**48 图不变**。源码根目录仍为 `E:\Workcore\polaris-quant`。

- **更名**：TradingFlow/tradingflow/TRADINGFLOW；Python 包/导入、AppId、exe、配置目录、脚本/打包文件/文档同步改名。Inno AppId 为 `{B3D1D8B7-1D1E-4C5B-9D4E-7A2A1F6C9B10}`。
- **数据目录兼容**：新 `%LOCALAPPDATA%\TradingFlow`；`TRADINGFLOW_DATA_DIR`/`TRADINGFLOW_PORTABLE` 优先，旧 `POLARIS_DATA_DIR`/`POLARIS_PORTABLE` 仅兼容回退；新目录不存在且旧 `%LOCALAPPDATA%\PolarisQuant` 存在时继续使用旧目录。
- **新命名产物**：`TradingFlow.exe`、`TradingFlow-<version>-win64-portable.zip`、`TradingFlow-Setup-<version>-win64.exe`、`TradingFlow-<version>-source.zip`、`release/TradingFlow-portable/`、`release/TradingFlow-installer-src/`；打包文件为 `packaging/tradingflow.spec`、`packaging/TradingFlow.iss`。**当前未生成**。
- **Logo**：`assets/tradingflow.png`、`tradingflow.ico`、`tradingflow-mark.png`、`logo.svg`、`favicon.ico`；`scripts/make_icon.py` 可复现。绘图工具/JSON 模板、1/2/4 图/detach 跨屏与四档分辨率/DPR 响应式均需在未来打包后由 `verify_dist.py`/截图流程复核资源与布局。
- **Pine V5.5**：`pine_stdlib.py` 273 项（full 117/partial 117/unsupported 39）；`pine_strategy.py` 离线 strategy 撮合；request.security/动态语法增强；**不是 TradingView 全量 Pine**，见 `reports/v5.5/pine-compatibility.md`。
- **验证**：第二轮源码解耦后全量 **pytest 1,276 passed / 155.06s，0 失败**（拆分前 983；新增 15 个拆分测试文件 293 项）；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915；V5.5 功能阶段为 Pine 199、绘图/网格/生命周期 132、响应式 69，此前 T1–T26 915/915。
- **边界**：未打包、未启动可见桌面程序；不要执行构建/签名/写 SHA256，除非用户明确下达打包指令。旧 release 哈希不适用于未来 TradingFlow 新产物。

### 11.24 源码解耦（第二轮，2026-12-29）与 verify_dist 必检清单

> 本节为第二轮源码解耦后的最新口径；前文 983 passed 为拆分前功能阶段记录。版本仍 **v5.5**，未打包；`release/` 旧签名产物不变；本轮未执行构建/签名，未重新生成源码 ZIP；48 图不变。完整报告：[decoupling-round2.md](../reports/v5.5/decoupling-round2.md)。

- **拆分结果**：16 个核心文件 **62,979 → 37,575 行**（-25,404，-40.3%）；新增 **34 个功能模块**（约 27,052 行，含 docstring/类型/回导）；`tradingflow/` Python 文件 **97 → 131**。总代码行数约 100.3k → 101.9k（+1.6%，来自模块头/`__all__`/回导与兼容层）。
- **verify_dist 必检清单**：`scripts/verify_dist.py` 的源码包/发布必检清单已补充 **34 个新模块**（含 `native/chart_drawing_mixin.py`）与 **15 个新拆分测试文件**（`test_chart_math.py`、`test_studio_split.py`、`test_pine_split.py`、`test_backtest_view_split.py`、`test_dialogs_split.py`、`test_okx_transport_split.py`、`test_order_panel_graph_split.py`、`test_strategy_lab_ai_split.py`、`test_controller_split.py`、`test_main_window_split.py`、`test_pine_engine_split.py`、`test_live_engine_split.py`、`test_dock_tabs_split.py`、`test_ai_studio_split.py`、`test_chart_drawing_split.py`）。本轮未执行 verify；未来打包时若缺少任一必检模块/测试，`verify_dist.py` 应报错，需先修复再发布。
- **源码 ZIP**：本轮**未重新生成**源码 ZIP；未来构建时 `build_source_zip.py`/`build_all.ps1` 应把 34 个新模块、15 个新测试及更新后的文档纳入白名单/清单；当前 `release/` 仍为旧签名产物，旧 SHA256/大小不适用于未来 TradingFlow 新产物。
- **验证**：compileall 通过；全量 pytest **1,276 passed / 155.06s，0 失败**（拆分前 983）；新增 15 个拆分回归测试文件 293 项；14 个重构模块独立子进程 import 全部 rc=0；原生 shell T1–T26（无并发负载重跑）**915/915，0 失败**；此前与全量 pytest 并发的一次全量 shell 曾 914/915（T18 极窄回测页横向滚动布局时序抖动），T18 单独复跑 104/104，重跑完整 T1–T26 为 915/915。
- **风险/边界**：`chart.py`（约 8.8k，绘图已拆出 50 个方法）、`studio.py`（约 4.9k）、`okx.py`（约 3.1k）仍较大；`live/engine.py` 仅保守拆杠杆/纯 helper，订单、平仓、风控、结算、策略循环未改；无 git 仓库，使用 `.tools/v55_5_pre_decouple` 快照与 AST 对比校验；`__module__` 变化与 monkeypatch 边界见 [RISK_DISCLOSURE.md](../RISK_DISCLOSURE.md) §16.1。未打包、未启动可见桌面程序；不要执行构建/签名/写 SHA256，除非用户明确下达打包指令。

- **附带修复（未新增/修改打包产物）**：`chart.py` 的 `_open_overlay_dialog` 原 `add_button.clicked.connect(add)` / `remove_button.clicked.connect(remove)` 引用了不存在的名字（实际嵌套函数为 `add_overlay` / `remove_selected`），打开“叠加”对话框会 `NameError`；已做最小修复并新增打开/添加/删除冒烟测试。

## 12. 常见报错排查

### 12.1 原生窗口无法启动 / 窗口一闪而过

| 现象 | 可能原因 | 处理 |
|---|---|---|
| 双击 exe 无窗口、进程很快退出 | 顶层异常（Qt 插件缺失/导入失败/配置损坏） | 看 `<data_dir>\logs\fatal.log`（绿色版 `data\logs\fatal.log`；安装版 `%LOCALAPPDATA%\TradingFlow\logs\fatal.log`）与 `logs\system-*.jsonl`/`errors-*.jsonl`；源码模式直接看 stderr |
| 报 “Could not load the Qt platform plugin windows” / `qt.qpa.plugin` | `platforms\qwindows.dll` 缺失、被杀软隔离，或 `QT_PLUGIN_PATH` 指向错误目录 | 确认 `_internal\PySide6\plugins\platforms\qwindows.dll`（或构建日志中的实际 `qtRel`）存在；重新解压/重装；清理无效的 `QT_PLUGIN_PATH`/`QT_QPA_PLATFORM` 环境变量；不要手工移动 DLL |
| 缺 `Qt6Core.dll`/`Qt6Gui.dll`/`Qt6Widgets.dll`/`VCRUNTIME140*.dll`/`MSVCP140*.dll` | PySide6 未完整收集/被隔离；系统缺 VC++ 运行库 | 确认 `_internal\PySide6` 与 `_internal` 下 DLL 完整；重新构建/重新解压；必要时安装 Microsoft Visual C++ 2015–2022 x64 运行库（MSVC runtime） |
| 提示缺少 PySide6（源码模式） | `.venv` 未安装/安装不完整 | `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`；确认 `import PySide6` 成功；PySide6 版本 6.8.3 |
| 启动后闪退但无 fatal.log | 窗口被系统/驱动结束、显示环境异常（远程桌面/无 GPU） | 尝试本机桌面、更新显卡驱动；用源码 `python main.py --debug` 看 stderr；在事件查看器查应用错误 |
| 出现 “此应用无法在你的电脑上运行” | 架构不匹配（x64 exe 在 32 位系统/ARM） | 仅支持 Windows 10/11 x64 |
| SmartScreen “Windows 已保护你的电脑” | 未签名 exe/安装包 | 核对 SHA256 与来源可信后选择“更多信息 → 仍要运行”；不要关闭安全软件来运行不明文件 |
| 杀软报毒/删除 DLL | PyInstaller 打包程序常见误报；Qt 插件可能被误隔离 | 加入信任/恢复文件后重新解压；从可信渠道获取并核对哈希；不要从不明来源下载 |
| 安装/卸载失败 | 本环境 HKCU 受限或权限/策略 | 改用绿色版；安装版在测试机验证；不要强改系统权限。安装/卸载未在本环境验收 |

### 12.2 数据目录 / 写入权限

- 绿色版会写 `<解压目录>\TradingFlow-portable\data`；若解压到 `Program Files` 等受保护目录，可能没有写权限 → 解压到 `D:\TradingFlow-portable` 等可写目录。
- 安装版数据在 `%LOCALAPPDATA%\TradingFlow`（不是安装目录）；若该目录被安全软件/重定向/权限策略阻断，看 `fatal.log` 与日志；可用 `--data-dir <可写目录>` 绕过。
- 不要用 `--portable` 指向只读目录；不要同时运行两个实例共用同一数据目录（尤其 Paper/OKX 引擎状态各自独立）。
- 配置文件损坏：先备份；退出程序后删除/改名对应 `<data_dir>\config\*.json` 再启动（模板会补缺）；`config_template`/`_internal\config` 只是模板，修改它们不会影响已有数据目录。

### 12.3 构建 / PyInstaller

- `缺少 _internal\PySide6` 或 `qwindows.dll`：PySide6 未安装/版本不符/hooks 未收集——确认 `.venv` 的 PySide6 6.8.3（`pip show pyside6`）；不要从 spec 的 excludes 排除 PySide6；清理 `build/` 后重跑 `build_portable.ps1`。
- `PyInstaller 未生成 ...TradingFlow.exe`：看 `build\pyinstaller.log` 末尾（缺少模块/语法错误/资源路径）；修复后重跑。
- `缺少 _internal\config\ui.json`：`packaging\tradingflow.spec` 的 datas 是否收集 `config/`；确认 `config\ui.json` 存在且是合法 JSON。
- 误打入 WebEngine/Quick/QML/3D/Charts：检查 `_QT_UNUSED_ADDONS`；构建脚本会直接报错并列出 DLL；不要为了“减少报错”而删掉检查而保留 Addon。
- `collect_submodules('tradingflow') failed`：某子模块导入失败；用源码逐个 import 定位；构建前的 `pytest -q` 也会暴露。
- 构建很慢/占用大：PyInstaller onedir + Qt 属正常；可 `-KeepBuild` 复用部分构建（但仍 `--clean`）；不要在构建时运行杀软全盘扫描。
- 旧 `web\` 目录仍有残留：构建不会打包它；请确认已删除，避免混淆（scripts 会提示）。

### 12.4 Inno Setup / 安装包

- 找不到 ISCC：用 `-Iscc <path>`，或设置 `ISCC_PATH`，或放到 `.tools\InnoSetup\ISCC.exe`，或安装 Inno Setup 6 到标准目录；`setup_innosetup.ps1` 可准备便携安装器（不会自动联网）。
- 编译失败：确认先有 `release\TradingFlow-installer-src`（`build_portable.ps1` 生成）；确认 `packaging\languages\ChineseSimplified.isl` 存在；查看 Inno 输出/日志。
- 静默安装报 HKCU/注册表拒绝：本环境权限限制（见 §9）；换可写 HKCU 的测试机/虚拟机验证，或改用绿色版。
- 卸载后数据是否保留：默认保留 `%LOCALAPPDATA%\TradingFlow`；如要彻底清理，先备份再手动删除（并确认路径）。
- 安装包未签名：SmartScreen 提示属预期；发布时给 SHA256 并确认来源。

### 12.5 运行期 / API 模式

- **界面不监听 8765**：这是设计（原生窗口）；`--no-open`/`--api` 才启动 API。不要因为访问 `http://127.0.0.1:8765` 失败就认为界面异常。
- **API 安全**：默认回环；非回环绑定默认拒绝。远程需 `allow_remote=true` + `api_token`/`TRADINGFLOW_API_TOKEN`，除 health 外要求 Bearer token。
- 端口被占用（仅 API 模式）：默认尝试后续端口（最多 10 个）；源码模式会打印 `TRADINGFLOW_URL=...`；冻结版可显式 `--port` 并检查 `logs/system-*.jsonl` 的端口告警；先请求 `/api/health` 确认。
- `--no-open` 弹窗/没窗口：正常（无界面模式）；`Ctrl+C` 或 `POST /api/shutdown {"confirm":true}` 退出。
- `--indicator-worker`：隐藏参数，由外部指标服务在内部调用；不要用作界面启动参数；调试时直接管道输入 JSON-RPC（见 03/06）。
- 原生窗口关闭后进程仍在：等待引擎线程停止（正常 <数秒）；若卡死可用任务管理器结束 `TradingFlow.exe`，再看 `logs`。退出不会撤销 OKX 挂单/持仓。

## 13. 数据目录、升级与备份

- 升级：绿色版替换程序文件但保留 `data\`；安装版覆盖安装同一目录并保留 `%LOCALAPPDATA%\TradingFlow`；升级前备份 `config\`、`factor_library\`、`plugins\`。
- 迁移：整体复制 `<data_dir>`（绿色版含 `data\`）；不要把含真实密钥的 `secrets.local.json` 放到共享位置；迁移后重新核对环境变量/凭证。
- 卸载：安装版卸载保留用户数据（需手动清理时先备份）；绿色版删除目录即删除其数据；`scripts\clean.ps1 -IncludeData` 会删源码 `var/`（不可恢复）。
- 不要覆盖/删除 `_internal\`、`config_template\` 来“恢复配置”；重置配置请操作数据目录的 `config\`（先备份）。
- 运行期用户数据绝不随包分发：`verify_dist.py` 会拒绝 `data\`、`var\`、`*.jsonl` 等，构建也会清理目标目录。

## 14. 分发注意事项

- **交付物**：`TradingFlow-1.0.0-win64-portable.zip`（推荐）、`TradingFlow-Setup-1.0.0-win64.exe`（若构建并通过你的安装验证）、**`TradingFlow-1.0.0-source.zip`（源码包，供维护/二次开发）**、`SHA256SUMS.txt`（含 zip / Setup / exe / 源码包四项）、`RELEASE_NOTES-1.0.0.md`、文档（随包 `docs\` + 顶层 4 份）、`LICENSE.txt`。
- **校验**：请在发布说明中列出各产物的 SHA256 与大小；用户可用 `Get-FileHash -Algorithm SHA256 <文件>` 对照。**最终哈希以 `release/SHA256SUMS.txt` 为准**，不要使用旧构建/旧版本的哈希。
- **未签名**：exe/安装包未做商业代码签名；SmartScreen/杀软误报属已知限制；请从可信渠道分发并保留校验和。
- **不承诺**：OKX 私有交易/真实资金/真实 set-leverage 验收（公共只读与 v3.2 真实 live 只读已实测；未下单）、AI 真实模型全面验收（v4.1 仅部分路径验证；AI 优化实模已实测通过）、安装/卸载在本环境的验收、任何收益；随包文档与 `RISK_DISCLOSURE.md` 已如实标注。
- **体积**：原生版因 PySide6/Qt 运行时增大；不要为了减体积删除 `platforms\qwindows.dll`、`Qt6Core/Gui/Widgets.dll` 或样式插件，否则窗口无法启动。
- **许可**：见 `packaging\LICENSE.txt`；第三方组件（Python、PySide6/Qt、PyInstaller、websockets、Inno Setup、Pillow（仅构建）等）按各自许可提供，分发时请保留相应声明；不要移除 `LICENSE.txt`。

## 15. 许可与第三方组件

- 本软件按 `packaging\LICENSE.txt` 提供（仅供研究与学习；不构成投资建议；按“现状”提供、不附带担保）。
- 第三方：Python（PSF License）、PySide6 / Qt 6（LGPLv3/GPLv3 等，按 Qt 官方许可；分发时遵守对应义务）、PyInstaller（GPLv2 with bootloader exception）、websockets（BSD-3-Clause）、Pillow（仅构建工具，MIT-CMU）、Inno Setup（仅构建工具，Inno Setup License）。具体版本与许可以各项目官方为准；本仓库不重新分发 Qt 源码。
- 不要把“TradingFlow”品牌、图标或本软件用于误导性宣传（如承诺收益/保本）；详见 `RISK_DISCLOSURE.md` 与 `LICENSE.txt`。
